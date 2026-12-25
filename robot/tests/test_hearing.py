"""Hearing without cutting people off, and without moving while listening. No robot, no network:
    env_speech/bin/python -m unittest discover -s robot/tests
"""
import io
import json
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import phrases  # noqa: E402
from cues import Cues  # noqa: E402
from listen_loop import FRAME, FRAME_S, Events, ListenLoop  # noqa: E402
from music_service import Settings  # noqa: E402
from tracking import HeadHold  # noqa: E402
from triggers import FaceWatch  # noqa: E402
from voice_loop import RobotMic, VoiceLoop  # noqa: E402
from wakeword import WakeMatcher  # noqa: E402

VOICE, QUIET = np.full(FRAME, 0.1, np.float32), np.zeros(FRAME, np.float32)


def loop_hearing(text, wait):
    """A conversation in which every stretch of speech is recognized as `text`, and the requests it produced."""
    got = []
    loop = ListenLoop(None, lambda f: bool(f.any()), lambda audio: text, Events(on_request=got.append))
    loop.state, loop.end_silence_s, loop.early, loop.unfinished = "ACTIVE", wait, lambda audio: text, phrases.unfinished
    return loop, got


def feed(loop, frame, seconds):
    for _ in range(round(seconds / FRAME_S)):
        loop.feed(frame)
        if loop._early is not None:                    # recognized during the pause, on a thread: let it finish
            loop._early.exception(timeout=2)


class Endings(unittest.TestCase):
    def test_a_pause_does_not_cut_a_slow_speaker(self):
        loop, got = loop_hearing("mở nhạc đỏ", 1.0)
        for frame, seconds in ((VOICE, 1), (QUIET, 0.9), (VOICE, 1)):
            feed(loop, frame, seconds)
        self.assertEqual(got, [])
        feed(loop, QUIET, 1.2)
        self.assertEqual(len(got), 1)

    def test_a_broken_off_sentence_is_given_more_time(self):
        loop, got = loop_hearing("nhắc bác", 1.0)
        feed(loop, VOICE, 1)
        feed(loop, QUIET, 1.9)
        self.assertEqual(got, [])
        feed(loop, QUIET, 0.5)
        self.assertEqual(got, ["nhắc bác"])            # but not for ever

    def test_a_failing_recognizer_does_not_hold_the_request(self):
        loop, got = loop_hearing("mở nhạc", 1.0)
        loop.early = lambda audio: 1 / 0
        feed(loop, VOICE, 1)
        feed(loop, QUIET, 1.2)
        self.assertEqual(got, ["mở nhạc"])

    def test_a_slow_recognizer_is_waited_for(self):
        """On the robot the words of a long sentence come after the usual wait is over."""
        for text, requests in (("hôm qua bác ra chợ thì", 0), ("mở nhạc đỏ", 1)):
            loop, got = loop_hearing(text, 1.0)
            ready = threading.Event()
            loop.early = lambda audio, text=text, ready=ready: ready.wait(5) and text
            for _ in range(round(1 / FRAME_S)):
                loop.feed(VOICE)
            for _ in range(round(1.3 / FRAME_S)):
                loop.feed(QUIET)
            self.assertEqual(got, [])                  # not known yet whether it is the end
            ready.set()
            loop._early.exception(timeout=2)
            loop.feed(QUIET)
            self.assertEqual(len(got), requests, text)

    def test_which_sentences_are_unfinished(self):
        for text in ("Nhắc bác", "hôm qua bác ra chợ thì", "Nhắn con trai bác là", "bác muốn nghe"):
            self.assertTrue(phrases.unfinished(text), text)
        for text in ("", "Mở nhạc đỏ", "Cứu tôi với", "Bác bị ngã rồi", "Bác uống rồi mà", "tắt nhạc đi"):
            self.assertFalse(phrases.unfinished(text), text)

    def test_an_old_too_short_wait_is_raised(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "settings.json"
            path.write_text(json.dumps({"delays": {"end_silence": 0.4, "follow_up": 9.0}}))
            delays = Settings(str(path)).get()["delays"]
        self.assertEqual((delays["end_silence"], delays["follow_up"]), (1.0, 9.0))


class Stillness(unittest.TestCase):
    def cues(self):
        self.sent = []
        return Cues(lambda a: self.sent.append(a) or "ok", lambda: (-0.17, 0.17), tick_s=0.01, log=lambda *a: None)

    def test_nothing_moves_once_listening(self):
        cues = self.cues()
        cues.listening(wait=True)
        sent = len(self.sent)
        self.assertGreater(sent, 0)
        cues.listening()                               # asked again: it is up already
        time.sleep(0.2)
        self.assertEqual(len(self.sent), sent)
        cues.rest()
        self.assertEqual(cues.shown, "rest")
        cues.listening(wait=True)                      # and it works for the next turn
        self.assertEqual(cues.shown, "raised")

    def test_the_antenna_is_still_before_the_microphone_opens(self):
        order = []

        class Watched(Cues):
            def _send(self, antennas):
                order.append("move" if loop.loop.paused else "MOVE WHILE LISTENING")
                return super()._send(antennas)
        cues = Watched(lambda a: "ok", None, tick_s=0.01, log=lambda *a: None)
        nothing = type("N", (), {"wrap": staticmethod(lambda e: e)})()
        loop = VoiceLoop(None, lambda a: "", lambda f: False, None, None, cues, nothing, WakeMatcher("xin chào", allow_common=True),
                         log=lambda *a: None, tail_s=0.05)
        loop.loop.state = "ACTIVE"
        loop.loop.pause(True)
        loop._hand_back()
        self.assertFalse(loop.loop.paused)
        time.sleep(0.1)
        self.assertEqual(set(order), {"move"})

    def test_the_head_follows_nobody_during_a_conversation(self):
        talking, posted = [True], []

        def call(url, body=None, headers=None, method=None):
            if url.endswith("/enable"):
                posted.append(body["weight"])
            return {"face_target": {"detected": False}} if url.endswith("/face") else []
        head = HeadHold(follow=1.0)
        head.listening = lambda: talking[0]
        face = FaceWatch("", head.weight, call=call)
        face.talk(True)
        talking[0] = False
        face.talk(False)
        face()                                         # the next look of the triggers
        self.assertEqual(posted, [0.0, 1.0])
        head.held = True                               # "đứng yên" outlasts the conversation
        self.assertEqual(head.weight(), 0.0)


class Microphone(unittest.TestCase):
    def test_one_channel_is_taken_never_a_mix(self):
        both = np.stack([np.full(FRAME * 2, 1000), np.full(FRAME * 2, -3000)], 1).astype("<i2").tobytes()
        for channel, level in ((0, 1000), (1, -3000)):
            class Process:
                stdout = io.BufferedReader(io.BytesIO(both))
                kill = staticmethod(lambda: None)
            frames = RobotMic("localhost", log=lambda *a: None, popen=lambda *a, **k: Process(), channel=channel).frames()
            for _ in range(2):
                frame = next(frames)
                self.assertEqual(frame.shape, (FRAME,))
                np.testing.assert_allclose(frame, level / 32768, atol=1e-6)


if __name__ == "__main__":
    unittest.main()
