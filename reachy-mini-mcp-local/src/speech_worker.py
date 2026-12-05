"""Local speech worker: Vietnamese Zipformer speech-to-text + Piper text-to-speech, both via sherpa-onnx.

Started by server.py as a child process using the small env at <deskmate>/env_speech (sherpa-onnx
1.12.40 only, no PyTorch). Models: robot/models (recognizer) and tts_models (Piper voices).
Protocol: one JSON object per line on stdin, one JSON reply per line on stdout.
    {"op": "stt", "wav": "/path/in.wav"}              -> {"text": "..."}
    {"op": "listen", "ssh": "pollen@robot", "max_s": 20, "end_silence_s": 1.5, "start_timeout_s": 8}
                                                       -> {"text": "...", "reason": "silence|max|no_speech", "seconds": 3.2, ...}
       records from the robot's microphone until the person stops talking, then transcribes. (A test can give
       {"wav": path} instead of "ssh".) The audio stays in memory and is dropped when the reply is sent.
    {"op": "tts", "text": "...", "out": "/path.wav"}  -> {"path": "/path.wav", "rate": 22050}
Everything runs on this machine. No audio or text leaves it.
"""
import array
import json
import math
import os
import re
import subprocess
import sys
import wave
from pathlib import Path

ROOT = Path(os.environ.get("DESKMATE_ROOT", Path(__file__).resolve().parents[2]))
ASR = ROOT / "robot" / "models" / "sherpa-onnx-zipformer-vi-30M-int8-2026-02-09"
VOICES = {
    "vi": ROOT / "tts_models" / "vi" / "vits-piper-vi_VN-vais1000-medium",
    "en": ROOT / "tts_models" / "en" / "vits-piper-en_US-lessac-medium",
}
SPEED = 0.9
# How loud the robot's voice is. Piper's output averages about -17 dBFS while talking, which is quiet on the robot's
# small speaker even at volume 100. The voice is raised to this average level (dBFS, while talking) and a soft limiter
# keeps the peaks from clipping. Raise it for louder speech (more limiting, so more distortion); lower it if harsh.
VOICE_TARGET_DBFS = float(os.environ.get("REACHY_VOICE_DBFS", "-12"))
MAX_GAIN = 6.0                    # never raise by more than about 15 dB
LIMIT = 0.95                      # peaks end up below this fraction of full scale

_real_stdout = sys.stdout
sys.stdout = sys.stderr          # model loading prints; keep stdout clean for the protocol

import sherpa_onnx as so  # noqa: E402

VIET = re.compile(r"[àáạảãâầấậẩẫăằắặẳẵèéẹẻẽêềếệểễìíịỉĩòóọỏõôồốộổỗơờớợởỡùúụủũưừứựửữỳýỵỷỹđ]", re.I)


def guess_lang(text: str) -> str:
    return "vi" if VIET.search(text) else "en"


def load_asr():
    return so.OfflineRecognizer.from_transducer(
        encoder=str(ASR / "encoder.int8.onnx"), decoder=str(ASR / "decoder.onnx"),
        joiner=str(ASR / "joiner.int8.onnx"), tokens=str(ASR / "tokens.txt"),
        num_threads=2, sample_rate=16000, feature_dim=80, decoding_method="greedy_search")


def load_voice(d: Path):
    onnx = next(d.glob("*.onnx"))
    return so.OfflineTts(so.OfflineTtsConfig(model=so.OfflineTtsModelConfig(
        vits=so.OfflineTtsVitsModelConfig(model=str(onnx), tokens=str(d / "tokens.txt"),
                                          data_dir=str(d / "espeak-ng-data")), num_threads=2)))


def read_wav16k(path: str) -> list:
    with wave.open(path) as w:
        n, sr, ch, width = w.getnframes(), w.getframerate(), w.getnchannels(), w.getsampwidth()
        if width != 2:
            raise ValueError(f"need 16-bit audio, got {8 * width}-bit")
        raw = array.array("h")
        raw.frombytes(w.readframes(n))
    mono = raw[::ch] if ch > 1 else raw
    x = [v / 32768.0 for v in mono]
    if sr != 16000 and x:
        step = sr / 16000
        x = [x[min(len(x) - 1, int(i * step))] for i in range(int(len(x) / step))]
    return x


VAD_MODEL = ROOT / "robot" / "models" / "silero_vad.onnx"
FRAME = 512                       # samples per voice-detector frame (32 ms at 16 kHz)


def make_vad():
    return so.VoiceActivityDetector(so.VadModelConfig(
        silero_vad=so.SileroVadModelConfig(model=str(VAD_MODEL), threshold=0.5, min_silence_duration=0.1,
                                           min_speech_duration=0.05, window_size=FRAME),
        sample_rate=16000, num_threads=1), buffer_size_in_seconds=30)


class _Mic:
    """Raw 16 kHz mono 16-bit audio from the robot over ssh, or from a wav file in tests."""

    def __init__(self, req, max_s):
        self.proc, self.pending = None, array.array("h")
        if req.get("wav"):
            self.pending = array.array("h", [int(v * 32767) for v in read_wav16k(req["wav"])])
        else:
            cmd = f"arecord -D plughw:0 -f S16_LE -r 16000 -c 1 -t raw -d {int(max_s) + 3} 2>/dev/null"
            self.proc = subprocess.Popen(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", req["ssh"], cmd],
                                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)

    def frame(self):
        """The next FRAME samples, or None at the end."""
        if self.proc is not None:
            while len(self.pending) < FRAME:
                chunk = self.proc.stdout.read1(2048)
                if not chunk:
                    return None
                self.pending.frombytes(chunk[: len(chunk) // 2 * 2])
        if len(self.pending) < FRAME:
            return None
        out, self.pending = self.pending[:FRAME], self.pending[FRAME:]
        return out

    def close(self):
        if self.proc is not None:
            self.proc.kill()
            self.proc.wait()


def op_listen(req, asr):
    """Wait for speech, keep recording until it has ended, transcribe. Nothing is written to disk."""
    max_s = float(req.get("max_s", 20))
    end_s = float(req.get("end_silence_s", 1.5))          # people over 60 speak slowly: wait before deciding they finished
    start_timeout = float(req.get("start_timeout_s", 8))
    vad, mic = make_vad(), _Mic(req, max_s)
    preroll, speech, started, quiet, total, reason = [], [], False, 0.0, 0.0, "max"
    peak, last_voiced = 0, 0
    try:
        while True:
            f = mic.frame()
            if f is None:
                reason = "silence" if started else "no_speech"
                break
            total += FRAME / 16000
            vad.accept_waveform([v / 32768.0 for v in f])
            is_speech = vad.is_speech_detected()
            while not vad.empty():
                vad.pop()
            if not started:
                preroll.append(f)
                preroll = preroll[-10:]                   # keep 0.3 s before the first word
                if is_speech:
                    started, speech, quiet = True, list(preroll), 0.0
                    last_voiced = len(speech)
                elif total >= start_timeout:
                    reason = "no_speech"
                    break
            else:
                speech.append(f)
                quiet = 0.0 if is_speech else quiet + FRAME / 16000
                if is_speech:
                    last_voiced = len(speech)
                if quiet >= end_s:
                    reason = "silence"
                    break
            if total >= max_s:
                reason = "max" if started else "no_speech"
                break
    finally:
        mic.close()
    speech = speech[: last_voiced + 10]               # drop the quiet at the end (it makes the recognizer invent words)
    seconds = round(len(speech) * FRAME / 16000, 2)
    if not started:
        return {"text": "", "reason": reason, "seconds": 0.0, "heard_speech": False}
    x = [v / 32768.0 for fr in speech for v in fr]
    peak = max(abs(v) for v in x)
    st = asr.create_stream()
    st.accept_waveform(16000, x)
    asr.decode_stream(st)
    return {"text": sentence_case(st.result.text), "reason": reason, "seconds": seconds, "heard_speech": True,
            "peak": round(peak, 3)}


def louder(samples: array.array) -> array.array:
    """Raise the average level of speech to VOICE_TARGET_DBFS and soft-limit the peaks (int16 in, int16 out)."""
    voiced = [abs(v) for v in samples if abs(v) > 600]
    if not voiced:
        return samples
    rms = math.sqrt(sum(v * v for v in voiced) / len(voiced)) / 32768.0
    gain = max(1.0, min(MAX_GAIN, (10 ** (VOICE_TARGET_DBFS / 20)) / rms))
    return array.array("h", [int(32767 * LIMIT * math.tanh(v * gain / (32768.0 * LIMIT))) for v in samples])


def sentence_case(text: str) -> str:
    text = text.strip().lower()
    return text[:1].upper() + text[1:]


def main():
    asr, voices = load_asr(), {}
    print(json.dumps({"ready": True}), file=_real_stdout, flush=True)
    for line in sys.stdin:
        try:
            req = json.loads(line)
            if req["op"] == "stt":
                x = read_wav16k(req["wav"])
                text = ""
                if len(x) > 4800:                      # ignore clips shorter than 0.3 s
                    s = asr.create_stream()
                    s.accept_waveform(16000, x)
                    asr.decode_stream(s)
                    text = sentence_case(s.result.text)
                reply = {"text": text}
            elif req["op"] == "listen":
                reply = op_listen(req, asr)
            elif req["op"] == "tts":
                pieces, rate = array.array("h"), 22050
                for sent in re.split(r"(?<=[.!?。])\s+", req["text"]):
                    if not sent.strip():
                        continue
                    lang = guess_lang(sent)
                    if lang not in voices:
                        voices[lang] = load_voice(VOICES[lang])
                    a = voices[lang].generate(sent, sid=0, speed=SPEED)
                    rate = a.sample_rate
                    pieces.extend(int(max(-1.0, min(1.0, v)) * 32767) for v in a.samples)
                    pieces.extend([0] * int(rate * 0.15))
                if not pieces:
                    pieces.append(0)
                pieces = louder(pieces)
                with wave.open(req["out"], "wb") as w:
                    w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate)
                    w.writeframes(pieces.tobytes())
                reply = {"path": req["out"], "rate": rate}
            else:
                reply = {"error": f"unknown op {req['op']}"}
        except Exception as e:  # keep the worker alive
            reply = {"error": f"{type(e).__name__}: {e}"}
        print(json.dumps(reply), file=_real_stdout, flush=True)


if __name__ == "__main__":
    main()
