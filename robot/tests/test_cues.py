import math, os, sys, time, unittest
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from cues import Cues, REST, SWING, pose
from listen_loop import ListenLoop, Events, FRAME, FRAME_S
from wakeword import WakeMatcher


def tone(seconds, level=0.5):
    return [np.full(FRAME, level, np.float32) for _ in range(int(seconds / FRAME_S))]


class Wiring(unittest.TestCase):
    def make(self, sentences, fail=False, side=0):
        self.moves, self.log = [], []

        def set_antennas(antennas):
            if fail:
                raise OSError("daemon busy")
            self.moves.append(tuple(round(x, 4) for x in antennas))
            return "ok"
        self.cues = Cues(set_antennas, None, log=self.log.append, step_s=0.02, tick_s=0.005, side=side)
        ev = self.cues.wrap(Events(on_request=lambda t: self.log.append(("request", t))))
        sentences = list(sentences)
        self.loop = ListenLoop(WakeMatcher("bá khí"), lambda f: bool(f[0] > 0.1),
                               lambda a: sentences.pop(0) if sentences else "", ev)

    def play(self, *chunks):
        for c in chunks:
            for f in c:
                self.loop.feed(f)

    def test_swings_one_antenna_only_while_listening_then_stops_when_speech_ends(self):
        self.make(["bá khí", "nhắc tôi uống thuốc"])
        self.play(tone(0.8), tone(0.8, 0))               # the trigger
        time.sleep(0.3)                                  # listening: the antenna keeps swinging
        n = len(self.moves)
        self.assertGreater(n, 3)
        self.assertEqual({m[1] for m in self.moves}, {REST[1]})        # the other antenna never moves
        self.assertGreater(max(m[0] for m in self.moves) - min(m[0] for m in self.moves), 0.5)  # a real swing
        
        self.play(tone(2), tone(1.7, 0))                 # the request, then 1.5 s of quiet = speech ended
        self.assertEqual(self.moves[-1], tuple(round(x, 4) for x in REST))
        settled = len(self.moves)
        time.sleep(0.15)
        self.assertEqual(len(self.moves), settled)       # nothing moves any more
        self.assertEqual(self.cues.shown, "rest")

    def test_stops_when_the_conversation_ends_quietly(self):
        self.make(["bá khí"])
        self.play(tone(0.8), tone(0.8, 0))
        time.sleep(0.1)
        self.play(tone(9, 0))                            # nobody speaks: back to idle
        self.assertEqual(self.moves[-1], tuple(round(x, 4) for x in REST))
        settled = len(self.moves)
        time.sleep(0.1)
        self.assertEqual(len(self.moves), settled)

    def test_the_second_antenna_can_be_chosen(self):
        self.make(["bá khí"], side=1)
        self.play(tone(0.8), tone(0.8, 0))
        time.sleep(0.1)
        self.cues.rest()
        self.assertEqual({m[0] for m in self.moves}, {REST[0]})
        self.assertGreater(max(m[1] for m in self.moves) - min(m[1] for m in self.moves), 0.5)

    def test_no_movement_without_the_trigger(self):
        self.make(["ba khi nào về"])
        self.play(tone(1), tone(1, 0))
        time.sleep(0.05)
        self.assertEqual(self.moves, [])

    def test_a_failed_move_does_not_stop_listening(self):
        self.make(["bá khí", "giờ là mấy giờ"], fail=True)
        self.play(tone(0.8), tone(0.8, 0), tone(1), tone(1.7, 0))
        self.assertIn(("request", "giờ là mấy giờ"), self.log)
        self.assertTrue(any("skipped" in str(m) for m in self.log))

    def test_trigger_and_command_in_one_breath_leave_the_antennas_at_rest(self):
        self.make(["bá khí"])
        self.cues.listening(); self.cues.listening()      # starting twice does not start two swingers
        time.sleep(0.05)
        self.cues.rest()
        self.assertEqual(self.moves[-1], tuple(round(x, 4) for x in REST))

    def test_only_antennas_are_ever_commanded(self):
        self.make(["bá khí"])
        self.cues.listening(); time.sleep(0.05); self.cues.rest()
        self.assertTrue(all(len(m) == 2 for m in self.moves))      # no head or body values exist in the interface

    def test_nothing_jumps_when_the_antennas_start_elsewhere(self):
        moves = []
        c = Cues(lambda a: moves.append(tuple(a)) or "ok", lambda: (0.342, 0.353), step_s=0.02, tick_s=0.005)
        c.listening(); time.sleep(0.05); c.rest()
        self.assertLess(abs(moves[0][0] - 0.342), 0.1)             # first step is close to where it was

    def test_swing_takes_two_angles_and_a_speed(self):
        self.make([])
        used = self.cues.configure(-40, 0, 100)        # 40 degrees at 100 deg/s = 0.4 s per swing
        self.assertAlmostEqual(used["seconds_per_swing"], 0.4)
        self.assertAlmostEqual(used["speed_deg_s"], 100)
        self.assertEqual(self.cues._pair, (math.radians(-40), 0.0))

    def test_angles_and_speed_are_limited(self):
        self.make([])
        used = self.cues.configure(-400, 500, 1)
        self.assertEqual((used["deg1"], used["deg2"]), (-90, 90))
        fast = self.cues.configure(0, 10, 100000)       # absurdly fast: held to MIN_STEP_S
        self.assertAlmostEqual(fast["seconds_per_swing"], 0.2)
        with self.assertRaises(ValueError):
            self.cues.configure(5, 5, 50)
        with self.assertRaises(ValueError):
            self.cues.configure(0, 40, 0)

    def test_swing_runs_for_the_time_given_and_ends_at_rest(self):
        self.make([])
        self.cues._tick_s = 0.005
        self.cues.configure(0, -40, 4000)               # 0.2 s per swing floor
        self.cues.swing(0, -40, 4000, 0.5)
        firsts = {round(m[0], 2) for m in self.moves}
        self.assertTrue(min(firsts) < -0.5)             # swung toward -40 degrees (-0.70 rad)
        self.assertEqual(self.moves[-1], tuple(round(x, 4) for x in REST))
        self.assertEqual({m[1] for m in self.moves}, {REST[1]})

    def test_pose_helper(self):
        self.assertEqual(pose(SWING[1], 0), (SWING[1], REST[1]))
        self.assertEqual(pose(SWING[1], 1), (REST[0], -SWING[1]))


if __name__ == "__main__":
    unittest.main()
