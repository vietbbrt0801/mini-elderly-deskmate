import os, sys, time, unittest
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config
from cues import Cues, REST
from listen_loop import Events, FRAME, FRAME_S
from listener import make_loop
from tracking import FaceTracking


def tone(seconds, level=0.5):
    return [np.full(FRAME, level, np.float32) for _ in range(int(seconds / FRAME_S))]


class Unit(unittest.TestCase):
    def setUp(self):
        self.calls, self.log, self.fail = [], [], set()

        def enable():
            self.calls.append("on")
            if "on" in self.fail: raise OSError("daemon busy")

        def disable():
            self.calls.append("off")
            if "off" in self.fail: raise OSError("daemon busy")
        self.enable, self.disable = enable, disable

    def make(self, consent):
        self.consent = consent
        return FaceTracking(self.enable, self.disable, lambda: self.consent, log=self.log.append)

    def test_no_consent_never_touches_the_camera(self):
        t = self.make(False)
        t.start(); t.stop()
        self.assertEqual(self.calls, [])

    def test_consent_switches_on_then_off(self):
        t = self.make(True)
        t.start(); t.start()                       # a second start does nothing
        t.stop(); t.stop()                         # a second stop does nothing
        self.assertEqual(self.calls, ["on", "off"])

    def test_a_failed_switch_on_is_still_switched_off_later(self):
        t = self.make(True); self.fail = {"on"}
        t.start()
        self.assertTrue(any("could not be switched on" in m for m in self.log))
        self.fail = set(); t.stop()
        self.assertEqual(self.calls, ["on", "off"])

    def test_a_failed_switch_off_is_retried(self):
        t = self.make(True); t.start(); self.fail = {"off"}
        t.stop(); self.assertTrue(t.on)
        self.fail = set(); t.stop()
        self.assertEqual(self.calls, ["on", "off", "off"]); self.assertFalse(t.on)

    def test_consent_withdrawn_mid_conversation_switches_it_off(self):
        t = self.make(True)
        got = []
        ev = t.wrap(Events(on_request=got.append))
        ev.on_wake(""); self.consent = False; ev.on_request("xin chào")
        self.assertEqual(self.calls, ["on", "off"]); self.assertEqual(got, ["xin chào"])


class Whole(unittest.TestCase):
    """The assembled listener with the real wake phrase, antenna cue and tracking, using fake robot calls."""
    def build(self, consent, sentences):
        self.moves, self.calls, self.log, self.events = [], [], [], []
        cues = Cues(lambda a: self.moves.append(tuple(a)) or "ok", None, log=self.log.append, step_s=0.02, tick_s=0.005)
        tracking = FaceTracking(lambda: self.calls.append("on"), lambda: self.calls.append("off"), lambda: consent, log=self.log.append)
        s = list(sentences)
        self.loop = make_loop(lambda f: bool(f[0] > 0.1), lambda a: s.pop(0) if s else "",
                              Events(on_request=lambda t: self.events.append(t)), cues=cues, tracking=tracking, log=self.log.append)

    def play(self, *chunks):
        for c in chunks:
            for f in c: self.loop.feed(f)

    def test_consent_off_by_default_in_config(self):
        self.assertIs(config.CAMERA_CONSENT, False)

    def test_full_conversation_with_consent(self):
        self.build(True, [config.WAKE_WORD, "nhắc tôi uống thuốc"])
        self.play(tone(0.8), tone(0.8, 0)); time.sleep(0.1)
        self.assertEqual(self.calls, ["on"]); self.assertTrue(self.moves)           # tracking on, antenna swinging
        self.play(tone(2), tone(1.7, 0))                                              # the request ends
        self.assertEqual(self.events, ["nhắc tôi uống thuốc"])
        self.assertEqual(self.moves[-1], tuple(REST))                                  # the antenna is back at rest
        self.assertEqual(self.calls, ["on"])                                           # tracking stays on
        self.play(tone(9, 0))                                                          # quiet: conversation over
        self.assertEqual(self.calls, ["on", "off"])

    def test_without_consent_the_antenna_still_signals_but_tracking_stays_off(self):
        self.build(False, ["bá khí"])
        self.play(tone(0.8), tone(0.8, 0)); time.sleep(0.1); self.loop.cues.rest()
        self.assertTrue(self.moves); self.assertEqual(self.calls, [])

    def test_lookalike_sentences_start_nothing(self):
        self.build(True, ["ba khi nào về"])
        self.play(tone(1), tone(1, 0)); time.sleep(0.05)
        self.assertEqual((self.calls, self.moves), ([], []))


if __name__ == "__main__":
    unittest.main()
