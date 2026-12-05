"""Tests for deskmate/follow.py using a fake robot (no hardware needed). Run: ./env_reachy/bin/python test_follow.py"""
import math
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "deskmate"))
import follow as f


def close(a, b, tol=1e-6):
    return abs(a - b) < tol


# --- pure functions ---
assert close(f.doa_to_yaw(math.pi / 2), 0.0), "straight ahead -> no turn"
assert close(f.doa_to_yaw(0.0), math.pi / 2), "left -> +90 deg"
assert close(f.doa_to_yaw(math.pi), -math.pi / 2), "right -> -90 deg"
assert close(f.doa_to_yaw(0.0, sign=-1), -math.pi / 2), "sign flips direction"
assert f.plan_body(0.3, 0.0) is None, "small head turn: body stays"
assert close(f.plan_body(1.0, 0.0), 0.5), "head 1.0: body takes the part beyond HEAD_RANGE"
assert close(f.plan_body(-1.4, 0.0), -0.9)
assert close(f.plan_body(2.0, 0.0), f.BODY_MAX), "body clamped"
assert f.plan_body(1.0, 0.5) is None, "already within range"
assert close(f.plan_head(5.0), f.BODY_MAX + f.HEAD_RANGE) and close(f.plan_head(-5.0), -(f.BODY_MAX + f.HEAD_RANGE))


# --- follower with a fake robot ---
class Fake:
    def __init__(self, head_yaw=0.0, body_yaw=0.0, face=False):
        self.gotos, self.head_yaw, self.body_yaw, self.face_on = [], head_yaw, body_yaw, face

    def state(self):
        return {"head_pose": {"x": 0, "y": 0, "z": 0, "roll": 0, "pitch": 0.1, "yaw": self.head_yaw}, "body_yaw": self.body_yaw}

    def face(self):
        return {"detected": self.face_on}

    def goto(self, head_pose=None, body_yaw=None, duration=0.9):
        self.gotos.append((head_pose, body_yaw))

    def motors_on(self): pass
    def tracking(self, on, weight=0.7): return {"status": "ok"}
    def doa(self): return None


def run(doa, **kw):
    robot = Fake(**{k: v for k, v in kw.items() if k in ("head_yaw", "body_yaw", "face")})
    fol = f.Follower(robot, use_camera=kw.get("camera", False), doa_source=lambda: doa, log=lambda *a: None)
    if kw.get("speaking"):
        fol.set_speaking(True)
    for _ in range(f.SMOOTH_N):  # steps are spaced by MIN_INTERVAL_S only after a move, so no sleep needed
        fol._step()
    return robot.gotos


g = run({"angle": math.pi, "speech_detected": True})
assert len(g) == 1 and close(g[0][0]["yaw"], -1.5) and close(g[0][1], -1.0), g
assert close(g[0][0]["pitch"], 0.1), "keeps the current pitch"

assert run({"angle": math.pi, "speech_detected": False}) == [], "no speech -> no move"
assert run({"angle": math.pi / 2 - 0.05, "speech_detected": True}) == [], "inside deadband -> no move"
assert run({"angle": math.pi, "speech_detected": True}, speaking=True) == [], "robot talking -> ignore voice"
assert run({"angle": math.pi, "speech_detected": True}, face=True, camera=True) == [], "face in view -> face tracking steers"
assert run(None) == [], "no microphone array -> no move"

g = run(None, head_yaw=1.2, body_yaw=0.0)  # face tracking turned the head far: body follows
assert len(g) == 1 and g[0][0] is None and close(g[0][1], 0.7), g

# --- client-side face following (fake camera + fake detector) ---
import numpy as np


class FakeFace:
    def __init__(self, x, y, w, h):
        self.bbox = (x, y, w, h)


class FakeMini:
    def __init__(self):
        self.looks = []
        self.media = self
        self.frame = np.zeros((720, 1280, 3), np.uint8)

    def get_frame(self):
        return self.frame

    def look_at_image(self, u, v, duration=1.0):
        self.looks.append((u, v))


class FakeDet:
    def __init__(self, faces):
        self.faces = faces

    def detect(self, img):
        assert img.shape[1] == f.DETECT_WIDTH, "detector gets a 320-wide image"
        return self.faces


def track(faces, steps=1, t0=100.0):
    mini = FakeMini()
    tr = f.ClientFaceTracker("h", 1, mini=mini, detector=FakeDet(faces), log=lambda *a: None)
    tr._aim = lambda u, v, w, h: mini.looks.append((u, v))
    out = [tr.step(now=t0 + i * 1.0) for i in range(steps)]
    return tr, mini, out


tr, mini, _ = track([FakeFace(200, 60, 60, 80)])           # face right of centre (x centre 230 of 320)
assert len(mini.looks) == 1 and mini.looks[0][0] > 640 + 100, mini.looks
tr, mini, _ = track([FakeFace(130, 50, 60, 80)])           # face centred horizontally (160) and vertically (90)
assert mini.looks == [], "centred face: no command"
tr, mini, _ = track([FakeFace(10, 60, 60, 80)])            # face left of centre
assert mini.looks[0][0] < 640 - 100, mini.looks
tr, mini, _ = track([FakeFace(0, 0, 20, 20), FakeFace(180, 60, 80, 100)])  # two faces: follows the larger one
assert mini.looks[0][0] > 640, "follows the larger (closer) face"
tr, mini, _ = track([])
assert mini.looks == [] and tr.commands == 0, "no face: no command"
tr, mini, _ = track([FakeFace(200, 60, 60, 80)], steps=3)  # steady face: one command per interval at most
assert len(mini.looks) == 3, "steps spaced 1 s apart each send one command"
mini = FakeMini()
tr = f.ClientFaceTracker("h", 1, mini=mini, detector=FakeDet([FakeFace(200, 60, 60, 80)]), log=lambda *a: None)
tr._aim = lambda u, v, w, h: mini.looks.append((u, v))
tr.step(now=50.0); tr.step(now=50.1)
assert len(mini.looks) == 1, "commands are rate limited"
def busy(*a):
    raise RuntimeError("Task failed with error: a move is already running")
tr._aim = busy
assert tr.step(now=500.0) is None, "a busy robot skips the frame without raising"
tr.step()  # real clock: marks the face as seen now
assert tr.face_seen is True
tr._last_seen -= f.FACE_LOST_S + 1
assert tr.face_seen is False, "face considered gone after FACE_LOST_S"

print("all follow tests passed")
