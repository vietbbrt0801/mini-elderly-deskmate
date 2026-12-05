import os, sys, unittest
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from listen_loop import ListenLoop, Events, FRAME, FRAME_S
from wakeword import WakeMatcher

LOUD, QUIET = 0.5, 0.0


def tone(seconds, level=LOUD):
    n = int(seconds / FRAME_S)
    return [np.full(FRAME, level, np.float32) for _ in range(n)]


class Harness:
    """Fake detector (loud = speech) and a recognizer that returns scripted sentences in order."""
    def __init__(self, sentences, matcher=None):
        self.sentences, self.heard, self.log = list(sentences), [], []
        self.loop = ListenLoop(matcher or WakeMatcher("Mi Ni", strict=False), lambda f: bool(f[0] > 0.1), self.asr,
                               Events(on_wake=lambda r: self.log.append(("wake", r)),
                                      on_request=lambda t: self.log.append(("request", t)),
                                      on_idle=lambda: self.log.append(("idle",))))

    def asr(self, audio):
        self.heard.append(len(audio) / 16000)
        return self.sentences.pop(0) if self.sentences else ""

    def play(self, *chunks):
        for c in chunks:
            for f in c:
                self.loop.feed(f)


class Loop(unittest.TestCase):
    def test_ignores_speech_without_the_wake_word(self):
        h = Harness(["hôm nay trời đẹp"])
        h.play(tone(2), tone(1, QUIET))
        self.assertEqual(h.log, [])
        self.assertEqual(h.loop.state, "IDLE")

    def test_wake_then_request_waits_1_5_seconds_of_quiet(self):
        h = Harness(["mi ni ơi", "nhắc tôi uống thuốc lúc tám giờ"])
        h.play(tone(1), tone(0.8, QUIET))           # wake phrase; 0.6 s pause is enough
        self.assertEqual(h.log, [("wake", "")])
        h.play(tone(2), tone(1.0, QUIET))           # 1.0 s of quiet: not finished yet
        self.assertEqual(h.log, [("wake", "")])
        h.play(tone(0.6, QUIET))                    # now past 1.5 s
        self.assertEqual(h.log[-1], ("request", "nhắc tôi uống thuốc lúc tám giờ"))

    def test_slow_speaker_with_a_pause_is_not_cut_off(self):
        h = Harness(["mi ni", "tôi muốn hỏi một chuyện"])
        h.play(tone(1), tone(0.8, QUIET))
        h.play(tone(1), tone(1.2, QUIET), tone(1.5))   # 1.2 s pause inside one request, then more speech
        h.play(tone(1.7, QUIET))
        requests = [e for e in h.log if e[0] == "request"]
        self.assertEqual(len(requests), 1)
        self.assertGreater(h.heard[1], 3.5)             # the request audio held both parts

    def test_wake_word_and_request_in_one_breath(self):
        h = Harness(["mi ni ơi giờ là mấy giờ"])
        h.play(tone(2), tone(0.8, QUIET))
        self.assertEqual(h.log, [("wake", "giờ là mấy giờ"), ("request", "giờ là mấy giờ")])

    def test_trigger_phrase_then_a_separate_request(self):
        h = Harness(["bá khí", "nhắc tôi uống thuốc"], WakeMatcher("bá khí"))
        h.play(tone(0.8), tone(0.8, QUIET))          # the phrase, then a short pause
        self.assertEqual(h.log, [("wake", "")])      # activated; the robot would now signal it is listening
        h.play(tone(0.5, QUIET), tone(2), tone(1.7, QUIET))
        self.assertEqual(h.log[-1], ("request", "nhắc tôi uống thuốc"))

    def test_phrase_run_into_a_command_does_not_activate(self):
        h = Harness(["bá khí nhắc tôi uống thuốc"], WakeMatcher("bá khí"))
        h.play(tone(2), tone(0.8, QUIET))
        self.assertEqual(h.log, [])                  # no pause after the phrase: ignored on purpose

    def test_follow_up_without_the_wake_word_then_back_to_idle(self):
        h = Harness(["mi ni", "xin chào", "cảm ơn con"])
        h.play(tone(1), tone(0.8, QUIET))
        h.play(tone(1), tone(1.7, QUIET))
        h.play(tone(3, QUIET), tone(1), tone(1.7, QUIET))   # follow-up 3 s later
        self.assertEqual([e for e in h.log if e[0] == "request"], [("request", "xin chào"), ("request", "cảm ơn con")])
        h.play(tone(9, QUIET))
        self.assertEqual(h.log[-1], ("idle",))
        self.assertEqual(h.loop.state, "IDLE")

    def test_does_not_hear_itself_while_speaking(self):
        h = Harness(["mi ni"])
        h.loop.pause(True)
        h.play(tone(2), tone(1, QUIET))
        h.loop.pause(False)
        self.assertEqual(h.log, [])
        self.assertEqual(h.heard, [])

    def test_long_speech_while_idle_is_not_transcribed(self):
        h = Harness(["mi ni"])
        h.play(tone(10), tone(1, QUIET))
        self.assertEqual(h.heard, [])           # skipped: too long to be a wake phrase
        self.assertEqual(h.log, [])

    def test_short_noise_is_ignored(self):
        h = Harness(["mi ni"])
        h.play(tone(0.06), tone(1, QUIET))      # a click
        self.assertEqual(h.heard, [])

    def test_audio_is_not_kept(self):
        h = Harness(["mi ni"])
        h.play(tone(1), tone(1, QUIET))
        self.assertEqual(h.loop._buf, [])


if __name__ == "__main__":
    unittest.main()
