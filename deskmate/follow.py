"""Make the robot's head and body turn toward whoever is speaking.

Two sources of direction, both read from the robot's own service (nothing is stored):
  * voice direction (microphone array) when someone is speaking;
  * the robot's built-in face tracking (camera), only when camera consent is given.
Face tracking already steers the head. This module adds (a) turning toward a voice when no face is
in view and (b) turning the BODY so the head never has to twist far from it.

Angles are radians. Head yaw is in the robot's fixed frame (verified in the simulator: commanding the
body leaves the head's fixed-frame yaw unchanged). Defaults are conservative and untested on hardware.
"""
import json
import math
import os
import statistics
import threading
import time
import urllib.request
from collections import deque

# Tunables (calibrate on the real robot).
HEAD_RANGE = 0.5      # head may sit this far from the body before the body turns (~29 deg)
BODY_MAX = 1.0        # never turn the body beyond this (~57 deg); simulator allowed at least 1.07
DEADBAND = 0.20       # ignore direction changes smaller than this (~11 deg)
MIN_INTERVAL_S = 1.2  # at most one move per interval, so it does not jitter or chase noise
MOVE_S = 0.9          # duration of each move
SMOOTH_N = 3          # median of the last N voice readings
POLL_S = 0.2
# Client-side face following (our own, used when the robot's built-in tracking is unavailable, e.g. in the
# simulator, or if the robot's computer is too slow). Frames are processed in memory and never stored.
FACE_DEADBAND = 0.06    # ignore face offsets smaller than this fraction of the frame
FACE_INTERVAL_S = 0.3   # at most one head command per interval
FACE_LOST_S = 2.0       # no face for this long -> treated as gone
FACE_SMOOTH = 0.5       # weight of the newest face position (0..1)
DETECT_WIDTH = 320      # detector input width, same as the robot's built-in tracker
NOMINAL_HFOV_DEG = 70.0  # test-only webcam field of view
# Voice angle: 0 = left, pi/2 = straight ahead, pi = right (SDK docs). The array cannot tell front from
# back, so the speaker is assumed to be in front. DOA_YAW_SIGN must be checked on the robot: speak from
# the left and see which way the head turns; flip to -1 if it turns the wrong way.
DOA_YAW_SIGN = 1.0


def clamp(x, lo, hi):
    return max(lo, min(hi, x))


def doa_to_yaw(angle: float, sign: float = DOA_YAW_SIGN) -> float:
    """Voice angle from the microphone array -> yaw to look at."""
    return sign * (math.pi / 2 - angle)


def plan_body(head_yaw: float, body_yaw: float) -> float | None:
    """New body yaw so the head is never more than HEAD_RANGE from the body, or None if fine."""
    gap = head_yaw - body_yaw
    if abs(gap) <= HEAD_RANGE + 0.05:
        return None
    target = clamp(head_yaw - math.copysign(HEAD_RANGE, gap), -BODY_MAX, BODY_MAX)
    return None if abs(target - body_yaw) < 0.05 else target


def plan_head(theta: float) -> float:
    """Head yaw (fixed frame) to look at a direction, limited to what body + head can reach."""
    return clamp(theta, -(BODY_MAX + HEAD_RANGE), BODY_MAX + HEAD_RANGE)


class Robot:
    """Minimal HTTP client for the robot's daemon."""

    def __init__(self, base: str, timeout: float = 4.0):
        self.base, self.timeout = base.rstrip("/") + "/api", timeout

    def _req(self, path, body=None, method=None):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.base + path, data=data, method=method or ("POST" if data is not None else "GET"),
                                     headers={"content-type": "application/json"})
        with urllib.request.urlopen(req, timeout=self.timeout) as r:
            raw = r.read()
        return json.loads(raw) if raw else None

    def state(self):
        return self._req("/state/full")

    def doa(self):
        return self._req("/state/doa")

    def face(self):
        return (self._req("/media/tracking/face") or {}).get("face_target") or {}

    def goto(self, head_pose=None, body_yaw=None, duration=MOVE_S):
        body = {"duration": duration}
        if head_pose is not None:
            body["head_pose"] = head_pose
        if body_yaw is not None:
            body["body_yaw"] = body_yaw
        return self._req("/move/goto", body)

    def tracking(self, on: bool, weight: float = 0.7):
        if on:
            return self._req("/media/tracking/enable", {"weight": weight})
        return self._req("/media/tracking/disable", {})

    def motors_on(self):
        return self._req("/motors/set_mode/enabled", {})


class ClientFaceTracker:
    """Detect the largest face in the robot's camera frames and turn the head to centre it.

    Uses the SDK's look_at_image(), which converts a pixel into a head pose using the camera calibration.
    `mini` and `detector` can be injected for tests.
    """

    def __init__(self, host: str, port: int, mini=None, detector=None, log=print, static_camera=None):
        self.host, self.port, self.log = host, port, log
        # TEST ONLY: a fixed camera (the simulator's Mac webcam) does not move with the head, so the face never
        # re-centres and the normal closed loop would keep turning further. With static_camera the face position
        # is mapped straight to an absolute head pose. Must be off on the real robot (camera is on the head).
        self.static_camera = bool(int(os.environ.get("FACE_STATIC_CAMERA", "0"))) if static_camera is None else static_camera
        self._mini, self._detector = mini, detector
        self._stop = threading.Event()
        self._thread = None
        self._last_seen = -1e9
        self._last_cmd = 0.0
        self._c = None  # smoothed face centre (pixels)
        self.commands = 0

    @property
    def face_seen(self) -> bool:
        return time.monotonic() - self._last_seen < FACE_LOST_S

    def start(self):
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=3)

    def _run(self):
        try:
            if self._mini is None:
                from reachy_mini import ReachyMini
                self._mini = ReachyMini(connection_mode="network", host=self.host, port=self.port,
                                        timeout=10.0, log_level="ERROR")
            if self._detector is None:
                from reachy_mini.vision.face_detector import FaceDetector
                self._detector = FaceDetector()
        except Exception as e:
            self.log(f"client face tracking unavailable: {type(e).__name__}: {e}")
            return
        while not self._stop.is_set():
            try:
                self.step()
            except Exception as e:
                self.log(f"face step failed: {type(e).__name__}: {e}")
            self._stop.wait(0.05)

    def step(self, now=None):
        """Process one frame. Returns the (u, v) pixel the head was sent to look at, or None."""
        now = time.monotonic() if now is None else now
        frame = self._mini.media.get_frame()
        if frame is None:
            return None
        import cv2
        h, w = frame.shape[:2]
        small = cv2.resize(frame, (DETECT_WIDTH, max(2, int(h * DETECT_WIDTH / w))))
        faces = self._detector.detect(small)
        if not faces:
            return None
        f = max(faces, key=lambda fc: fc.bbox[2] * fc.bbox[3])  # the largest (closest) face
        k = w / DETECT_WIDTH
        cx, cy = (f.bbox[0] + f.bbox[2] / 2) * k, (f.bbox[1] + f.bbox[3] / 2) * k
        self._last_seen = now
        self._c = (cx, cy) if self._c is None else (
            FACE_SMOOTH * cx + (1 - FACE_SMOOTH) * self._c[0], FACE_SMOOTH * cy + (1 - FACE_SMOOTH) * self._c[1])
        u, v = self._c
        off_x, off_y = (u - w / 2) / w, (v - h / 2) / h
        # The dead band is on the face's offset from the image centre, which is right when the camera moves with the head.
        # With a fixed test camera the offset stays small while the head can still be parked off-centre, so no dead band.
        off_centre = self.static_camera or abs(off_x) > FACE_DEADBAND or abs(off_y) > FACE_DEADBAND
        if off_centre and now - self._last_cmd >= FACE_INTERVAL_S:
            self._last_cmd = now
            self.commands += 1
            ui, vi = int(clamp(u, 1, w - 1)), int(clamp(v, 1, h - 1))
            try:
                self._aim(ui, vi, w, h)
            except Exception as e:
                if "already running" in str(e):  # another move (e.g. a voice turn) is in progress: skip this frame
                    self._last_cmd = now - FACE_INTERVAL_S / 2
                    return None
                raise
            return (u, v)
        return None


    def _aim(self, u, v, w, h):
        """Turn the head toward pixel (u, v) and, if needed, the body too.

        The SDK's look_at_image() would call goto_target() with its default body_yaw=0.0, pulling the body back to
        centre on every update, so the pose is computed here and the body yaw is passed explicitly.
        """
        import numpy as np
        from reachy_mini.utils import create_head_pose
        from reachy_mini.vision.look_at import look_at_image_pose
        mini = self._mini
        body_now = mini.get_current_joint_positions()[0][0]  # first head joint is the body yaw
        if self.static_camera:
            # TEST ONLY: nominal webcam calibration (the simulator's generic specs are not valid for the Mac webcam).
            f = (w / 2) / math.tan(math.radians(NOMINAL_HFOV_DEG) / 2)
            K, D, head = np.array([[f, 0, w / 2], [0, f, h / 2], [0, 0, 1.0]]), np.zeros(5), create_head_pose()
        else:
            K, D, head = mini.media.camera.K, mini.media.camera.D, mini.get_current_head_pose()
        pose = look_at_image_pose(u=u, v=v, K=K, D=D, T_world_head=head, T_head_cam=mini.T_head_cam)
        yaw = math.atan2(pose[1, 0], pose[0, 0])
        mini.goto_target(pose, duration=FACE_INTERVAL_S + 0.1, body_yaw=plan_body(yaw, body_now))  # None keeps body


class Follower:
    """Runs while a conversation is active. start() / stop(); set_speaking(True) while the robot talks."""

    def __init__(self, robot: Robot, use_camera: bool = False, doa_source=None, log=print, face_mode=None, mini=None):
        self.robot, self.use_camera, self.log = robot, use_camera, log
        # "daemon": the robot's built-in tracking (real robot). "client": our own detector (works in the simulator).
        self.face_mode = face_mode or os.environ.get("FACE_MODE", "daemon")
        self._client = None
        self._mini = mini  # optional shared SDK connection (one camera stream instead of several)
        self._doa_source = doa_source or robot.doa
        self._speaking = False
        self._stop = threading.Event()
        self._thread = None
        self._readings = deque(maxlen=SMOOTH_N)
        self._last_move = 0.0
        self.status = "idle"

    def set_speaking(self, speaking: bool):
        """The robot's own voice would be heard by its microphones: ignore voice direction meanwhile."""
        self._speaking = speaking
        if speaking:
            self._readings.clear()

    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        try:
            self.robot.motors_on()
            if self.use_camera and self.face_mode == "client":
                from urllib.parse import urlparse
                u = urlparse(self.robot.base)
                self._client = ClientFaceTracker(u.hostname, u.port or 8000, mini=self._mini, log=self.log)
                self._client.start()
            elif self.use_camera:
                r = self.robot.tracking(True)
                if (r or {}).get("status") != "ok":
                    self.log("face tracking unavailable, continuing with voice direction only")
                    self.use_camera = False
        except Exception as e:  # robot unreachable: stay voice-only, never crash the app
            self.log(f"robot not reachable: {type(e).__name__}")
            self.status = "robot unreachable"
            return
        self.status = "following"
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=2)
        try:
            if self._client:
                self._client.stop()
                self._client = None
            elif self.use_camera:
                self.robot.tracking(False)
            self.robot.goto(head_pose=_pose(0.0), body_yaw=0.0, duration=1.2)  # back to neutral
        except Exception:
            pass
        self.status = "idle"

    def _run(self):
        while not self._stop.is_set():
            try:
                self._step()
            except Exception as e:
                self.log(f"follow step failed: {type(e).__name__}")
            self._stop.wait(POLL_S)

    def _step(self):
        now = time.monotonic()
        st = self.robot.state()
        head = st["head_pose"]
        head_yaw, body_yaw = head["yaw"], st.get("body_yaw") or 0.0
        if self._client:
            face_seen = self._client.face_seen
        else:
            face_seen = bool(self.use_camera and self.robot.face().get("detected"))

        # 1. Turn the head toward a voice when no face is in view.
        if not face_seen and not self._speaking and now - self._last_move >= MIN_INTERVAL_S:
            d = self._doa_source()
            if d and d.get("speech_detected"):
                self._readings.append(doa_to_yaw(d["angle"]))
                if len(self._readings) == SMOOTH_N:
                    theta = plan_head(statistics.median(self._readings))
                    if abs(theta - head_yaw) > DEADBAND:
                        body_t = plan_body(theta, body_yaw)
                        self.robot.goto(head_pose=_pose(theta, head), body_yaw=body_t)
                        self._last_move, self._readings = now, deque(maxlen=SMOOTH_N)
                        return
            elif d is not None:
                self._readings.clear()

        # 2. Keep the body within HEAD_RANGE of the head (also covers face tracking turning the head).
        # (The client face tracker steers head and body together, so it is skipped then.)
        if not self._client and now - self._last_move >= MIN_INTERVAL_S:
            body_t = plan_body(head_yaw, body_yaw)
            if body_t is not None:
                self.robot.goto(body_yaw=body_t, duration=1.2)
                self._last_move = now


def _pose(yaw, like=None):
    like = like or {}
    return {"x": like.get("x", 0.0), "y": like.get("y", 0.0), "z": like.get("z", 0.0),
            "roll": like.get("roll", 0.0), "pitch": like.get("pitch", 0.0), "yaw": yaw}
