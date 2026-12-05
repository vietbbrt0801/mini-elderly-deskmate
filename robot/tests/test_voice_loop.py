import os, sys, threading, time, unittest
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import voice_loop as vl
from cues import Cues
from listen_loop import FRAME, FRAME_S
from tracking import FaceTracking
from wakeword import WakeMatcher


def tone(seconds, level=0.5):
    return [np.full(FRAME, level, np.float32) for _ in range(int(seconds / FRAME_S))]


class FakeMic:
    def __init__(self, frames): self.f, self.stopped = frames, False
    def frames(self): yield from self.f
    def stop(self): self.stopped = True


class FakeSpeaker:
    def __init__(self, gate=None, fail=False): self.said, self.gate, self.fail = [], gate, fail
    def say(self, text):
        self.said.append(text)
        if self.gate: self.gate.wait(5)
        if self.fail: raise OSError("daemon down")
        return 1.0


class FakeBrain:
    def __init__(self): self.asked, self.forgot, self.noted = [], 0, []
    def reply(self, text): self.asked.append(text); return "trả lời: " + text
    def forget(self): self.forgot += 1
    def opener(self): self.noted.append("opener"); return "Chào buổi sáng! Bạn ăn sáng chưa?"
    def note_robot(self, text): self.noted.append(text)


class Harness:
    def __init__(self, sentences, speaker=None, matcher=None, mic_frames=()):
        self.sentences, self.log, self.moves = list(sentences), [], []
        self.speaker, self.brain = speaker or FakeSpeaker(), FakeBrain()
        self.heard_calls = 0
        def recognize(audio):
            self.heard_calls += 1
            return self.sentences.pop(0) if self.sentences else ""
        cues = Cues(lambda a: self.moves.append(tuple(a)) or "ok", None, log=self.log.append, step_s=0.02, tick_s=0.005)
        self.tracking = FaceTracking(lambda: None, lambda: None, lambda: False, log=self.log.append)
        self.v = vl.VoiceLoop(FakeMic(list(mic_frames)), recognize, lambda f: bool(f[0] > 0.1), self.speaker, self.brain, cues,
                              self.tracking, matcher or WakeMatcher("bá khí"), log=self.log.append, tail_s=0.0)

    def play(self, *chunks):
        for c in chunks:
            for f in c: self.v.loop.feed(f)

    def finish(self):
        for t in self.v.threads: t.join(5)


class Flow(unittest.TestCase):
    def test_wake_request_spoken_answer(self):
        h = Harness(["bá khí", "hôm nay trời đẹp"])
        h.play(tone(0.8), tone(0.8, 0), tone(2), tone(1.7, 0)); h.finish()
        self.assertEqual(h.brain.asked, ["hôm nay trời đẹp"])
        self.assertEqual(h.speaker.said, ["trả lời: hôm nay trời đẹp"])
        self.assertFalse(h.v.loop.paused)                         # listening again afterwards
        self.assertEqual(h.v.loop.state, "ACTIVE")                # open for a follow-up
        self.assertTrue(any("wake phrase heard" in str(m) for m in h.log))

    def test_follow_up_works_without_the_phrase_and_idle_forgets(self):
        h = Harness(["bá khí", "một", "hai"])
        h.play(tone(0.8), tone(0.8, 0), tone(1), tone(1.7, 0)); h.finish()
        h.play(tone(1), tone(1.7, 0)); h.finish()
        self.assertEqual(h.brain.asked, ["một", "hai"])
        h.play(tone(9, 0)); self.assertEqual(h.v.loop.state, "IDLE"); self.assertEqual(h.brain.forgot, 1)

    def test_it_does_not_hear_the_robot_talking(self):
        gate = threading.Event()
        h = Harness(["bá khí", "câu hỏi", "tiếng của robot"], speaker=FakeSpeaker(gate))
        h.play(tone(0.8), tone(0.8, 0), tone(1), tone(1.7, 0))
        time.sleep(0.2)                                          # the robot is now speaking
        calls = h.heard_calls
        h.play(tone(2), tone(2, 0))                              # sound arrives while it speaks
        self.assertEqual(h.heard_calls, calls)                   # none of it was transcribed
        gate.set(); h.finish()
        self.assertEqual(h.brain.asked, ["câu hỏi"])

    def test_goodbye_ends_the_conversation(self):
        h = Harness(["bá khí", "Tạm biệt nhé"])
        h.play(tone(0.8), tone(0.8, 0), tone(1), tone(1.7, 0)); h.finish()
        self.assertEqual(h.brain.asked, [])                      # Claude is not asked
        self.assertIn("Tạm biệt", h.speaker.said[0])
        self.assertEqual(h.v.loop.state, "IDLE")

    def test_lookalike_sentences_start_nothing(self):
        h = Harness(["ba khi nào về", "bà khi ấy còn trẻ"])
        h.play(tone(1), tone(1, 0), tone(1), tone(1, 0)); h.finish()
        self.assertEqual((h.brain.asked, h.speaker.said, h.moves), ([], [], []))

    def test_a_failure_while_speaking_never_leaves_the_robot_deaf(self):
        h = Harness(["bá khí", "hỏi"], speaker=FakeSpeaker(fail=True))
        h.play(tone(0.8), tone(0.8, 0), tone(1), tone(1.7, 0)); h.finish()
        self.assertFalse(h.v.loop.paused)
        self.assertTrue(any("could not answer" in str(m) for m in h.log))

    def test_stop_puts_things_back(self):
        h = Harness([]); h.v.stop()
        self.assertTrue(h.v.mic.stopped); self.assertEqual(h.v.cues.shown, "rest")


class RobotStarts(unittest.TestCase):
    def test_robot_speaks_first_and_the_answer_needs_no_wake_phrase(self):
        h = Harness(["tôi ăn rồi"])                                  # note: no wake phrase is ever recognized
        h.v.initiate("Xin chào bạn.").join(5)
        self.assertEqual(h.speaker.said, ["Xin chào bạn."])
        self.assertEqual(h.v.loop.state, "ACTIVE"); self.assertFalse(h.v.loop.paused)
        self.assertEqual(h.brain.noted, ["Xin chào bạn."])           # Claude is told what the robot said
        time.sleep(0.1); self.assertTrue(h.moves)                    # one antenna swings while it listens
        h.play(tone(1), tone(1.7, 0)); h.finish()
        self.assertEqual(h.brain.asked, ["tôi ăn rồi"])
        self.assertEqual(h.speaker.said[-1], "trả lời: tôi ăn rồi")

    def test_without_text_claude_writes_the_greeting(self):
        h = Harness([]); h.v.initiate().join(5)
        self.assertEqual(h.speaker.said, ["Chào buổi sáng! Bạn ăn sáng chưa?"]); self.assertEqual(h.brain.noted, ["opener"])

    def test_it_does_not_hear_its_own_opener_and_a_failure_leaves_it_listening(self):
        gate = threading.Event()
        h = Harness(["tiếng robot"], speaker=FakeSpeaker(gate))
        t = h.v.initiate("Chào bạn."); time.sleep(0.2)
        h.play(tone(1), tone(2, 0)); self.assertEqual(h.heard_calls, 0)           # it is talking: nothing is heard
        gate.set(); t.join(5)
        bad = Harness([], speaker=FakeSpeaker(fail=True)); bad.v.initiate("Chào.").join(5)
        self.assertFalse(bad.v.loop.paused)

    def test_the_loop_can_be_opened_directly(self):
        h = Harness([]); h.v.loop.begin_conversation()
        self.assertEqual(h.v.loop.state, "ACTIVE")
        h.v.loop.end_conversation(); self.assertEqual(h.v.loop.state, "IDLE")


class ControlTests(unittest.TestCase):
    def test_local_trigger(self):
        import json, urllib.request, urllib.error
        got = []
        class V:
            def initiate(self, text=None): got.append(text)
        c = vl.Control(V(), 0).start()
        try:
            port = c.server.server_address[1]
            self.assertEqual(c.server.server_address[0], "127.0.0.1")               # this computer only
            post = lambda path, body: urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{port}{path}", json.dumps(body).encode()), timeout=5)
            self.assertEqual(json.loads(post("/initiate", {"text": "Đến giờ uống thuốc rồi ạ."}).read()), {"ok": True})
            post("/initiate", {})
            with self.assertRaises(urllib.error.HTTPError) as e: post("/other", {})
            self.assertEqual(e.exception.code, 404)
        finally:
            c.stop()
        self.assertEqual(got, ["Đến giờ uống thuốc rồi ạ.", None])


class Helpers(unittest.TestCase):
    def test_goodbye_detection_ignores_tones(self):
        for t in ("Tạm biệt nhé", "tam biet", "thôi nhé", "Dừng lại đi"): self.assertTrue(vl.is_goodbye(t), t)
        for t in ("hôm nay trời đẹp", "", "tạm ổn"): self.assertFalse(vl.is_goodbye(t), t)

    def test_louder_raises_the_average_without_clipping(self):
        t = np.arange(22050) / 22050.0
        quiet = (0.12 * np.sin(2 * np.pi * 200 * t) * (1 + np.sin(2 * np.pi * 3 * t))).astype(np.float32)   # peaks 0.24
        out = vl.louder(quiet)
        rms = lambda x: float(np.sqrt(np.mean(x[np.abs(x) > 0.02] ** 2)))
        self.assertGreater(rms(out), 1.8 * rms(quiet))
        self.assertLess(float(np.max(np.abs(out))), 0.951)
        silence = np.zeros(100, np.float32); self.assertTrue(np.array_equal(vl.louder(silence), silence))


class MicTests(unittest.TestCase):
    def test_it_reconnects_when_the_stream_ends_and_cuts_chunks_into_frames(self):
        class Proc:
            def __init__(self, chunks): self.chunks = list(chunks); self.stdout = self
            def read1(self, n): return self.chunks.pop(0) if self.chunks else b""
            def kill(self): pass
        raw = (np.arange(FRAME * 3, dtype="<i2")).tobytes()
        procs = [Proc([raw[:700], raw[700:]]), Proc([raw])]
        logs = []
        mic = vl.RobotMic("robot", log=logs.append, popen=lambda *a, **k: procs.pop(0))
        old = vl.time.sleep; vl.time.sleep = lambda s: None
        try:
            got = []
            for f in mic.frames():
                got.append(f)
                if len(got) == 6: mic.stop()
        finally:
            vl.time.sleep = old
        self.assertEqual(len(got), 6); self.assertEqual(got[0].shape, (FRAME,)); self.assertEqual(got[0].dtype, np.float32)
        self.assertAlmostEqual(float(got[0][1]), 1 / 32768.0, places=7)
        self.assertTrue(any("reconnecting" in m for m in logs))


def models_available():
    try:
        import sherpa_onnx  # noqa: F401
        return all(p.exists() for p in (vl.ASR_DIR, vl.VAD_MODEL, vl.VOICE_DIR))
    except Exception:
        return False


@unittest.skipUnless(models_available(), "needs the speech models")
class RealModels(unittest.TestCase):
    """Synthetic speech (Piper) through the real voice detector and recognizer, with fake robot, speaker and Claude."""

    @classmethod
    def setUpClass(cls):
        cls.asr, cls.vad, cls.tts = vl.load_models()
        cls.speaker = vl.RobotSpeaker(cls.tts, "unused")

    def audio(self, text):
        wav, _ = self.speaker.synth(text)
        import io, wave
        with wave.open(io.BytesIO(wav)) as w:
            x = np.frombuffer(w.readframes(w.getnframes()), "<i2").astype(np.float32) / 32768.0; rate = w.getframerate()
        return np.interp(np.arange(0, len(x), rate / 16000), np.arange(len(x)), x).astype(np.float32)

    def frames(self, *parts):
        sil = lambda s: np.zeros(int(s * 16000), np.float32)
        x = np.concatenate([sil(v) if isinstance(v, float) else v for v in parts])
        return [x[i:i + FRAME] for i in range(0, len(x) - FRAME + 1, FRAME)]

    def run_loop(self, frames, matcher):
        self.vad.reset()
        h = Harness([], matcher=matcher)
        h.v.recognize = vl.Recognizer(self.asr)
        h.v.loop.is_speech = vl.Detector(self.vad)
        for f in frames: h.v.loop.feed(f)
        h.finish(); return h

    def test_trigger_then_request_through_the_real_models(self):
        # Depending on how the audio is cut, the recognizer writes this synthetic voice's "bá khí" as "bá khí", "quá khích",
        # "báo chí", "có khiến" or "bác khí": the test uses those as stand-in spellings. A real voice must be measured.
        m = WakeMatcher("bá khí", aliases=["quá khích", "báo chí", "có khiến", "quá khí", "bác khí"])
        h = self.run_loop(self.frames(1.0, self.audio("Bá khí."), 1.0, self.audio("Hôm nay trời đẹp quá."), 3.0), m)
        self.assertEqual(len(h.brain.asked), 1, h.log)
        self.assertIn("trời", h.brain.asked[0])
        self.assertEqual(h.speaker.said, ["trả lời: " + h.brain.asked[0]])

    def test_ordinary_talk_and_lookalikes_do_nothing(self):
        m = WakeMatcher("bá khí", aliases=["quá khích", "báo chí", "có khiến", "quá khí", "bác khí"])
        h = self.run_loop(self.frames(1.0, self.audio("Hôm nay trời đẹp, tôi muốn đi dạo một lát."), 2.0,
                                      self.audio("Con nhớ ba khi đi chợ."), 2.0), m)
        self.assertEqual((h.brain.asked, h.speaker.said), ([], []))


if __name__ == "__main__":
    unittest.main()
