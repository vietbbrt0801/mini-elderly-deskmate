#!/usr/bin/env python3
"""The hands-free voice loop: say "chuột bạch" (config.WAKE_WORD), then your request; the robot answers aloud.

    env_reachy/bin/python robot/voice_loop.py            (Ctrl+C to stop)
    env_reachy/bin/python robot/voice_loop.py --debug-heard   (also print what it makes of every short phrase, to tune
                                                              the wake phrase's spellings; terminal only, never saved)

What happens: the robot's microphone is streamed to this computer over ssh (through the robot's shared input, so the robot's
own software and face tracking keep running). A voice detector and a Vietnamese recognizer run here, on this computer. When
the whole utterance is the wake phrase, one antenna swings while the robot listens; when you stop talking (1.5 s
of quiet) the request goes to Claude (brain.py), and the answer is spoken on the robot's speaker. The microphone is ignored
while the robot talks, and the conversation stays open for a few seconds for a follow-up. Saying "tạm biệt" ends it.
Audio is kept in memory only while it is being processed. The words of a request (not audio) are sent to Claude.

Runs on this computer for now, so the computer must be on and on the robot's network. Everything in it is written so it can
later run on the robot itself.
"""
import argparse
import io
import math
import subprocess
import sys
import threading
import time
import urllib.request
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "robot"))
sys.path.append(str(ROOT / "env_speech" / "lib" / "python3.12" / "site-packages"))   # sherpa-onnx (the small speech env)

import numpy as np  # noqa: E402

import config  # noqa: E402
from brain import Brain  # noqa: E402
from cues import Cues, http_antennas  # noqa: E402
from listen_loop import FRAME, Events, ListenLoop  # noqa: E402
from tracking import FaceTracking, http_switch  # noqa: E402
from wakeword import WakeMatcher, strip_marks, words  # noqa: E402

ASR_DIR = ROOT / "robot" / "models" / "sherpa-onnx-zipformer-vi-30M-int8-2026-02-09"
VAD_MODEL = ROOT / "robot" / "models" / "silero_vad.onnx"
VOICE_DIR = ROOT / "tts_models" / "vi" / "vits-piper-vi_VN-vais1000-medium"
SPEED = 0.9


# ---- the pieces that need the models ----------------------------------------------------------

def load_models():
    import sherpa_onnx as so
    asr = so.OfflineRecognizer.from_transducer(
        encoder=str(ASR_DIR / "encoder.int8.onnx"), decoder=str(ASR_DIR / "decoder.onnx"),
        joiner=str(ASR_DIR / "joiner.int8.onnx"), tokens=str(ASR_DIR / "tokens.txt"),
        num_threads=2, sample_rate=16000, feature_dim=80, decoding_method="greedy_search")
    vad = so.VoiceActivityDetector(so.VadModelConfig(
        silero_vad=so.SileroVadModelConfig(model=str(VAD_MODEL), threshold=0.5, min_silence_duration=0.1,
                                           min_speech_duration=0.05, window_size=FRAME),
        sample_rate=16000, num_threads=1), buffer_size_in_seconds=30)
    tts = so.OfflineTts(so.OfflineTtsConfig(model=so.OfflineTtsModelConfig(vits=so.OfflineTtsVitsModelConfig(
        model=str(next(VOICE_DIR.glob("*.onnx"))), tokens=str(VOICE_DIR / "tokens.txt"),
        data_dir=str(VOICE_DIR / "espeak-ng-data")), num_threads=2)))
    return asr, vad, tts


class Recognizer:
    def __init__(self, asr):
        self.asr = asr

    def __call__(self, audio: np.ndarray) -> str:
        s = self.asr.create_stream()
        s.accept_waveform(16000, audio.tolist())
        self.asr.decode_stream(s)
        return s.result.text.strip().lower()


class Detector:
    """Per-frame 'is this speech?' from the Silero voice detector."""

    def __init__(self, vad):
        self.vad = vad

    def __call__(self, frame: np.ndarray) -> bool:
        self.vad.accept_waveform(frame.tolist())
        speech = self.vad.is_speech_detected()
        while not self.vad.empty():
            self.vad.pop()
        return bool(speech)

    def reset(self):
        self.vad.reset()


# ---- the robot's microphone and speaker --------------------------------------------------------

class RobotMic:
    """16 kHz mono audio from the robot over ssh, as FRAME-sized float arrays. Reconnects if the link or the robot's
    audio device drops (it has done that on this robot)."""

    def __init__(self, host, log=print, popen=subprocess.Popen):
        self.host, self.log, self.popen = host, log, popen
        self.stopped = False
        self.proc = None

    def frames(self):
        while not self.stopped:
            cmd = "arecord -D plug:reachymini_audio_src -f S16_LE -r 16000 -c 1 -t raw 2>/dev/null"
            self.proc = self.popen(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", "-o", "ServerAliveInterval=5",
                                    f"pollen@{self.host}", cmd], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                   stdin=subprocess.DEVNULL)
            buf = b""
            while not self.stopped:
                chunk = self.proc.stdout.read1(2048)
                if not chunk:
                    break
                buf += chunk
                while len(buf) >= FRAME * 2:
                    yield np.frombuffer(buf[:FRAME * 2], dtype="<i2").astype(np.float32) / 32768.0
                    buf = buf[FRAME * 2:]
            if not self.stopped:
                self.log("[mic] the robot's microphone stream ended; reconnecting in 3 s")
                time.sleep(3)

    def stop(self):
        self.stopped = True
        if self.proc is not None:
            try:
                self.proc.kill()
            except OSError:
                pass


def louder(x: np.ndarray, target_dbfs=config.VOICE_DBFS, max_gain=6.0, limit=0.95) -> np.ndarray:
    """Raise the average level of speech to target_dbfs and soft-limit the peaks (floats in, floats out)."""
    voiced = np.abs(x[np.abs(x) > 600 / 32768.0])
    if voiced.size == 0:
        return x
    gain = float(np.clip(10 ** (target_dbfs / 20) / np.sqrt(np.mean(voiced ** 2)), 1.0, max_gain))
    return (limit * np.tanh(x * gain / limit)).astype(np.float32)


class RobotSpeaker:
    def __init__(self, tts, host, log=print, sleep=time.sleep):
        self.tts, self.api, self.log, self.sleep = tts, f"http://{host}:8000/api", log, sleep

    def synth(self, text: str):
        """(wav bytes, seconds) for a Vietnamese text: sentence by sentence, then made louder."""
        import re
        pieces, rate = [], 22050
        for sent in re.split(r"(?<=[.!?。])\s+", text):
            if sent.strip():
                a = self.tts.generate(sent, sid=0, speed=SPEED)
                rate = a.sample_rate
                pieces += [np.asarray(a.samples, np.float32), np.zeros(int(rate * 0.15), np.float32)]
        x = louder(np.concatenate(pieces)) if pieces else np.zeros(1, np.float32)
        return self.wav(x, rate)

    @staticmethod
    def wav(x: np.ndarray, rate: int):
        pcm = (x * 32767).astype("<i2")
        buf = io.BytesIO()
        with wave.open(buf, "wb") as w:
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate); w.writeframes(pcm.tobytes())
        return buf.getvalue(), len(pcm) / rate

    def _json(self, path, body=None, timeout=10):
        req = urllib.request.Request(self.api + path, None if body is None else __import__("json").dumps(body).encode(),
                                     {"Content-Type": "application/json"} if body is not None else {},
                                     method="GET" if body is None else "POST")
        return __import__("json").loads(urllib.request.urlopen(req, timeout=timeout).read() or "null")

    def ensure_volume(self):
        try:
            if (self._json("/volume/current").get("volume") or 0) < config.SPEAKER_VOLUME:
                self._json("/volume/set", {"volume": config.SPEAKER_VOLUME})
        except Exception as e:
            self.log(f"[speaker] could not check the volume: {type(e).__name__}")

    def say(self, text: str) -> float:
        """Speak on the robot and wait until it has finished. Returns the length in seconds."""
        return self._play(*self.synth(text))

    def play_pcm(self, pcm: bytes, rate: int) -> float:
        """Speak audio that is already made (16-bit mono, e.g. from Gemini Live), made louder like our own voice."""
        x = louder(np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768.0)
        return self._play(*self.wav(x, rate))

    def _play(self, wav: bytes, seconds: float) -> float:
        self.ensure_volume()
        boundary = "----deskmate" + str(time.time_ns())
        body = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"voice_loop.wav\"\r\n"
                f"Content-Type: audio/wav\r\n\r\n").encode() + wav + f"\r\n--{boundary}--\r\n".encode()
        req = urllib.request.Request(self.api + "/media/sounds/upload", body,
                                     {"Content-Type": f"multipart/form-data; boundary={boundary}"})
        urllib.request.urlopen(req, timeout=20).read()
        self._json("/media/play_sound", {"file": "voice_loop.wav"})
        self.sleep(seconds + 0.5)
        return seconds


# ---- putting it together -------------------------------------------------------------------------

def log_line(*parts):
    """Print at once. When the output goes to a file, plain print() is buffered and lines appear minutes late."""
    print(*parts, flush=True)


def normalised(text: str) -> str:
    return " ".join(strip_marks(w) for w in words(text))


def is_goodbye(text: str, phrases=None) -> bool:
    t = normalised(text)
    return any(normalised(p) in t for p in (phrases or config.GOODBYE) if normalised(p))


class VoiceLoop:
    def __init__(self, mic, recognize, detect, speaker, brain, cues, tracking, matcher, log=log_line, debug=False,
                 tail_s=0.6, reset_detector=lambda: None, live=None, wake=None):
        self.wake = wake                              # trained detector (oww.py): decides the wake phrase while idle
        self.mic, self.speaker, self.brain, self.cues, self.tracking = mic, speaker, brain, cues, tracking
        self.live, self._last_audio = live, None          # live: replies made by Gemini Live from the person's audio
        self.log, self.debug, self.tail_s, self.reset_detector = log, debug, tail_s, reset_detector
        self.recognize = recognize
        self.threads = []
        events = Events(on_wake=self._woke, on_request=self._request, on_idle=self._idle)
        self.loop = ListenLoop(matcher, detect, self._transcribe, tracking.wrap(cues.wrap(events)))

    # what the listening loop calls
    def _transcribe(self, audio):
        if self.wake is not None and self.loop.state == "IDLE":
            score = self.wake.score(audio)
            if self.debug:
                self.log(f"[wake score] {score:.2f} (needs {self.wake.threshold:.2f})")
            return self.wake.word if score >= self.wake.threshold else ""
        text = self.recognize(audio)
        self._last_audio = audio                      # kept in memory only, for the Live model; replaced by the next segment
        if self.debug and self.loop.state == "IDLE":
            self.log(f"[heard] {text!r}")           # terminal only, to tune the wake phrase's spellings
        return text

    def _woke(self, remainder):
        self.log(f"{time.strftime('%H:%M:%S')} wake phrase heard: listening")

    def _request(self, text):
        self.log(f"{time.strftime('%H:%M:%S')} you said: {text}")
        t = threading.Thread(target=self._answer, args=(text, self._last_audio), daemon=True)   # the mic keeps being read
        self.threads.append(t)
        t.start()

    def _idle(self):
        self.log(f"{time.strftime('%H:%M:%S')} conversation over; waiting for the wake phrase")
        self.brain.forget()
        if self.live:
            self.live.forget()

    # the robot starts the conversation
    def initiate(self, text=None):
        """Speak first. With no text, Claude writes a greeting for the time of day. The conversation stays open for the
        answer (no wake phrase needed). Returns at once; the speaking happens on its own thread."""
        t = threading.Thread(target=self._initiate, args=(text,), daemon=True)
        self.threads.append(t)
        t.start()
        return t

    def _initiate(self, text):
        self.loop.pause(True)
        try:
            self.loop.begin_conversation()            # antenna swing (and camera, with consent), then open for the answer
            if text and text.strip():                 # a fixed line (a reminder) is read exactly, by our own voice
                opener = text.strip()
                self.brain.note_robot(opener)
                self.log(f"{time.strftime('%H:%M:%S')} robot starts: {opener}")
                self.speaker.say(opener)
            elif not self._live_opener():
                opener = self.brain.opener()
                self.log(f"{time.strftime('%H:%M:%S')} robot starts: {opener}")
                self.speaker.say(opener)
        except Exception as e:
            self.log(f"[voice loop] could not start a conversation: {type(e).__name__}: {e}")
        finally:
            time.sleep(self.tail_s)
            self.reset_detector()
            self.loop.pause(False)
            if self.loop.state == "ACTIVE":
                self.cues.listening()

    def _live_opener(self) -> bool:
        if not self.live:
            return False
        try:
            r = self.live.ask_text(self.brain.opener_prompt()[1])
            self.log(f"{time.strftime('%H:%M:%S')} robot starts (live): {r.said}")
            self.brain.note_robot(r.said or "(lời chào)")
            self.speaker.play_pcm(r.pcm, r.rate)
            return True
        except Exception as e:
            self.log(f"[live] could not greet, using the fallback: {type(e).__name__}: {e}")
            return False

    def _live_answer(self, audio) -> bool:
        if not self.live or audio is None:
            return False
        try:
            r = self.live.ask_audio(audio)
            self.log(f"{time.strftime('%H:%M:%S')} robot says (live): {r.said}   [it heard: {r.heard}]")
            self.speaker.play_pcm(r.pcm, r.rate)
            return True
        except Exception as e:
            self.log(f"[live] could not answer, using the fallback: {type(e).__name__}: {e}")
            return False

    # one turn
    def _answer(self, text, audio=None):
        self.loop.pause(True)                         # do not hear the robot's own voice
        try:
            if is_goodbye(text):
                self.speaker.say("Tạm biệt bạn nhé. Khi cần cứ gọi mình.")
                self.log(f"{time.strftime('%H:%M:%S')} goodbye")
                return
            if self._live_answer(audio):
                return
            reply = self.brain.reply(text)
            self.log(f"{time.strftime('%H:%M:%S')} robot says: {reply}")
            self.speaker.say(reply)
        except Exception as e:                        # a failure must never leave the robot deaf
            self.log(f"[voice loop] could not answer: {type(e).__name__}: {e}")
        finally:
            time.sleep(self.tail_s)
            self.reset_detector()
            self.loop.pause(False)
            if is_goodbye(text):
                self.loop.end_conversation()
            elif self.loop.state == "ACTIVE":
                self.cues.listening()                 # listening again for a follow-up

    def run(self):
        self.log("voice loop running: say the wake phrase, or have the robot start it (Ctrl+C or kill to stop)")
        try:
            for frame in self.mic.frames():
                self.loop.feed(frame)
        except KeyboardInterrupt:
            pass
        finally:
            self.stop()

    def stop(self):
        self.mic.stop()
        self.cues.rest()
        self.tracking.stop()


class Control:
    """A tiny local-only web interface so something else on this computer (a schedule, a reminder, a command) can make the
    robot start a conversation:   curl -X POST localhost:8790/initiate -d '{"text": "Đến giờ uống thuốc rồi ạ."}'
    Without "text", Claude writes the greeting. It answers only to this computer (127.0.0.1)."""

    def __init__(self, voice, port=8790):
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        import json as _json

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                if self.path != "/initiate":
                    self.send_response(404); self.end_headers(); return
                try:
                    body = _json.loads(self.rfile.read(min(int(self.headers.get("Content-Length") or 0), 2000)) or b"{}")
                except ValueError:
                    self.send_response(400); self.end_headers(); return
                voice.initiate(str(body.get("text") or "") or None)
                self.send_response(200); self.send_header("Content-Type", "application/json"); self.end_headers()
                self.wfile.write(b'{"ok": true}')
        self.server = ThreadingHTTPServer(("127.0.0.1", port), H)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def start(self):
        self.thread.start()
        return self

    def stop(self):
        self.server.shutdown()
        self.server.server_close()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--host", default=config.ROBOT_HOST)
    ap.add_argument("--debug-heard", action="store_true", help="print every short phrase heard while waiting for the wake phrase")
    ap.add_argument("--control-port", type=int, default=8790, help="local port to make the robot start a conversation (0 = off)")
    ap.add_argument("--greet", nargs="?", const="", default=None, metavar="TEXT",
                    help="start a conversation as soon as the loop is ready (with TEXT, or a greeting Claude writes)")
    ap.add_argument("--no-live", action="store_true", help="do not use Gemini Live (replies by LLM_BACKEND and the Piper voice)")
    ap.add_argument("--no-llm", action="store_true", help="do not ask Claude: the robot repeats what it heard")
    ap.add_argument("--sim", action="store_true", help="simulator: the daemon on localhost, this Mac's microphone and speakers")
    a = ap.parse_args()
    if a.sim:
        a.host = "localhost"
        sys.modules.setdefault("voice_loop", sys.modules[__name__])
        from mac_audio import MacMic, MacSpeaker
    api = f"http://{a.host}:8000/api"
    print("loading the speech models...", flush=True)
    asr, vad, tts = load_models()
    detector = Detector(vad)
    brain = Brain(config.LLM_BACKEND, config.LLM_MODEL, log=log_line)
    if a.no_llm:
        brain.reply = lambda text: f"Mình nghe bạn nói: {text}"
    live = None
    if config.LIVE and not a.no_live and not a.no_llm:
        from gemini_live import GeminiLive, load_key
        from brain import SYSTEM
        key = load_key()
        if key:
            live = GeminiLive(key, config.LIVE_MODEL, SYSTEM.replace("Lời người dùng được máy nhận dạng nên đôi khi sai: nếu câu nghe vô nghĩa, hãy nhẹ nhàng hỏi lại. ", "Nghe kỹ giọng người cao tuổi (nói chậm, có thể nhỏ); nếu không nghe rõ, hãy nhẹ nhàng hỏi lại. "),
                              config.LIVE_VOICE, log=log_line)
        else:
            print("GEMINI_API_KEY is empty: falling back to LLM_BACKEND and the Piper voice", flush=True)
    matcher = WakeMatcher(config.WAKE_WORD, aliases=config.WAKE_ALIASES)
    wake = None
    import oww
    if oww.MODEL.exists():
        wake = oww.Detector()
        if wake.word != config.WAKE_WORD:
            print(f"the trained detector is for '{wake.word}', not '{config.WAKE_WORD}': not using it", flush=True)
            wake = None
    print("wake phrase detected by: " + ("the trained openWakeWord-feature detector" if wake else "the speech recognizer"), flush=True)
    mic = MacMic(log=log_line) if a.sim else RobotMic(a.host, log=log_line)
    speaker = MacSpeaker(tts, log=log_line) if a.sim else RobotSpeaker(tts, a.host, log=log_line)
    loop = VoiceLoop(mic, Recognizer(asr), detector, speaker, brain,
                     Cues(*http_antennas(api), log=log_line),
                     FaceTracking(*http_switch(api, config.TRACKING_WEIGHT), consent=lambda: bool(config.CAMERA_CONSENT), log=log_line),
                     matcher, log=log_line, debug=a.debug_heard, reset_detector=detector.reset, live=live, wake=wake)
    signal_names = f"wake phrase '{config.WAKE_WORD}'" + (f" (also accepts {config.WAKE_ALIASES})" if config.WAKE_ALIASES else "")
    print(f"ready: {signal_names}; answers from {'nothing (echo mode)' if a.no_llm else config.LIVE_MODEL if live else config.LLM_BACKEND}", flush=True)
    import signal
    signal.signal(signal.SIGTERM, lambda *_: (_ for _ in ()).throw(KeyboardInterrupt()))     # `kill` shuts down cleanly too
    signal.signal(signal.SIGINT, signal.default_int_handler)                                 # background jobs ignore it otherwise
    control = Control(loop, a.control_port).start() if a.control_port else None
    if a.greet is not None:
        loop.initiate(a.greet or None)
    try:
        loop.run()
    finally:
        if control:
            control.stop()


if __name__ == "__main__":
    main()
