"""What the robot shows while it listens: one antenna is raised and held still.

The antennas sit right beside the outer microphones, and moving motors are loud: Pollen's issue 1334 shows speech becoming
unintelligible while they move. So ONE antenna goes up BEFORE the microphone opens and then nothing is sent to it. When the
speech ends (the quiet that finishes a request), or the conversation ends quietly, it returns to rest. Cosmetic only: a failed
move never stops listening. sway=True is the old way, back and forth all the time; only hearing_bench.py uses it, to compare.

The antennas are commanded with /move/set_target, with no head and no body yaw: the head is left alone.
Do NOT use /move/goto for this. With no head pose it takes the head's *measured* pose as the target, so
every call re-pins the head to wherever gravity has let it sag, and the head creeps downward. Sending the
measured head pose explicitly with each goto did not fix it either: on the real robot the head still moved
(yaw -0.052 -> -0.127 in one 4 s swing), probably because the head pose is in the world frame.

Streaming positions over Wi-Fi from another computer is somewhat jerky (requests took 25 ms typically and
up to 500 ms). Run on the robot itself (localhost, about 8 ms) the swing looked smooth to the project owner
(2 Dec 2026, swing(0, -40, 200, 4)).

Angles are radians, [first, second] as the daemon takes them. The robot's rest pose is
(-0.1745, +0.1745), about 10 degrees from vertical, and the two antennas mirror each other. Which
physical side is "first" has not been checked: change SIDE to move the other one.
"""
import json
import math
import threading
import urllib.request
from typing import Callable, Optional, Sequence

REST = (-0.1745, 0.1745)
SIDE = 0                       # 0 = the first antenna swings, 1 = the second
SWING = (0.0, -0.7)            # the swinging antenna goes between these two angles (first antenna's values)
STEP_S = 0.7                   # time for each swing (0.45 looked shaky on the real robot)
RAISE_S = 0.4                  # time to raise the antenna when listening starts
MAX_DEG = 90.0                 # swing angles are limited to +-90 degrees (the robot's sleep pose goes further)
MIN_STEP_S = 0.2               # never faster than this per swing (the fastest tried on the real robot)
TICK_S = 0.05                  # how often a new antenna position is sent while moving
DAEMON = "http://localhost:8000/api"     # on the robot; use the robot's address from another machine


def http_antennas(base: str):
    """(set, read) for the daemon at `base`. set() returns the daemon's status text."""
    def set_(antennas):
        body = json.dumps({"target_antennas": [float(antennas[0]), float(antennas[1])]}).encode()
        req = urllib.request.Request(base + "/move/set_target", body, {"Content-Type": "application/json"})
        return json.loads(urllib.request.urlopen(req, timeout=3).read()).get("status", "")

    def read():
        return tuple(json.loads(urllib.request.urlopen(base + "/state/present_antenna_joint_positions", timeout=3).read()))
    return set_, read


def pose(angle: float, side: int = SIDE) -> tuple:
    """Both antennas at rest except the swinging one, which is at `angle` (given as the first antenna's
    value; for the second antenna it is mirrored)."""
    a = list(REST)
    a[side] = angle if side == 0 else -angle
    return tuple(a)


def _ease(x: float) -> float:
    return 0.5 - 0.5 * math.cos(math.pi * min(1.0, max(0.0, x)))


class Cues:
    def __init__(self, set_antennas: Optional[Callable] = None, read_antennas: Optional[Callable] = None,
                 log=print, step_s: float = STEP_S, tick_s: float = TICK_S, side: int = SIDE, sway: bool = False):
        if set_antennas is None:
            set_antennas, read_antennas = http_antennas(DAEMON)
        self._set, self._read, self._log = set_antennas, read_antennas, log
        self._step_s, self._tick_s, self._side = step_s, tick_s, side
        self._pair, self._sway = SWING, sway
        self._stop = threading.Event()
        self._lock = threading.RLock()
        self._thread: Optional[threading.Thread] = None
        self._pos = REST
        self._warned = False
        self.shown = "rest"

    def _send(self, antennas) -> bool:
        try:
            status = self._set(antennas)
            if status not in ("", "ok") and not self._warned:     # e.g. "ignored": another move is running
                self._warned = True
                self._log(f"antenna cue not applied: daemon says {status!r}")
            self._pos = tuple(antennas)
            return True
        except Exception as e:      # daemon busy, robot asleep: not worth stopping for
            if not self._warned:
                self._warned = True
                self._log(f"antenna cue skipped: {type(e).__name__}: {e}")
            return False

    def _here(self):
        """Where the antennas are now, so a move starts from there and nothing jumps."""
        if self._read:
            try:
                return tuple(self._read())
            except Exception:
                pass
        return self._pos

    def _ramp(self, a, b, seconds, stoppable):
        steps = max(1, int(seconds / self._tick_s))
        for k in range(1, steps + 1):
            if stoppable and self._stop.is_set():
                return False
            e = _ease(k / steps)
            self._send((a[0] + (b[0] - a[0]) * e, a[1] + (b[1] - a[1]) * e))
            if self._tick_s:
                self._stop.wait(self._tick_s) if stoppable else threading.Event().wait(self._tick_s)
        return True

    def _swing(self):
        self._warned = False
        here = self._here()
        i = 0
        self.shown = "swinging"
        while not self._stop.is_set():
            target = pose(self._pair[i % 2], self._side)
            if not self._ramp(here, target, self._step_s, stoppable=True):
                break
            here, i = target, i + 1

    def _raise(self):
        """Up once, then still: after this returns nothing moves."""
        self._warned = False
        self.shown = "raised"
        self._ramp(self._here(), pose(SWING[1], self._side), RAISE_S, stoppable=True)

    def configure(self, deg1: float, deg2: float, speed_deg_s: float):
        """Set the swing: the swinging antenna goes between deg1 and deg2 (degrees, as the first antenna
        counts them; the second antenna mirrors them) at speed_deg_s degrees per second. Angles are limited
        to +-MAX_DEG and the speed so that one swing never takes less than MIN_STEP_S. Returns the values used."""
        a = max(-MAX_DEG, min(MAX_DEG, float(deg1)))
        b = max(-MAX_DEG, min(MAX_DEG, float(deg2)))
        if a == b:
            raise ValueError("the two angles must differ")
        if speed_deg_s <= 0:
            raise ValueError("speed must be positive")
        self._pair = (math.radians(a), math.radians(b))
        self._step_s = max(MIN_STEP_S, abs(b - a) / float(speed_deg_s))
        return {"deg1": a, "deg2": b, "speed_deg_s": abs(b - a) / self._step_s, "seconds_per_swing": self._step_s}

    def swing(self, deg1: float, deg2: float, speed_deg_s: float, seconds: float):
        """Swing one antenna between two angles at a speed for a number of seconds, then return it to rest."""
        used = self.configure(deg1, deg2, speed_deg_s)
        before, self._sway = self._sway, True
        try:
            self.listening()
            threading.Event().wait(seconds)
            self.rest()
        finally:
            self._sway = before
        return used

    def listening(self, wait: bool = False):
        """Show that it listens (does nothing if it already does). wait: return only when the antenna has stopped moving,
        for use just before the microphone opens."""
        with self._lock:
            if not (self._thread and self._thread.is_alive()) and self.shown != "raised":
                self._stop.clear()
                self._thread = threading.Thread(target=self._swing if self._sway else self._raise, name="antenna-cue", daemon=True)
                self._thread.start()
            thread = self._thread
        if wait and not self._sway and thread and thread is not threading.current_thread():
            thread.join(timeout=2)

    def rest(self):
        """Stop swinging and ease the antennas back to rest."""
        with self._lock:
            self._stop.set()
            if self._thread and self._thread.is_alive() and self._thread is not threading.current_thread():
                self._thread.join(timeout=2)
            self._ramp(self._here(), REST, 0.6, stoppable=False)
            self._send(REST)
            self.shown = "rest"

    def wrap(self, events):
        """Events that also drive the cue. The original callbacks still run, after the cue."""
        from listen_loop import Events

        def on_wake(rem):
            self.listening()
            events.on_wake(rem)

        def on_request(text):               # the person's speech has ended
            threading.Thread(target=self.rest, daemon=True).start()     # 0.7 s: the answer must not wait for it
            events.on_request(text)

        def on_idle():
            self.rest()
            events.on_idle()
        return Events(on_wake=on_wake, on_request=on_request, on_idle=on_idle)
