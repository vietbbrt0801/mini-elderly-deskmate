"""Things to do later: "in two minutes, put the music on". Kept in memory only, so a restart clears them.

The voice loop calls tick() every second. A timer that is due waits until no conversation is going on.
"""
import threading
import time

MAX_TIMERS, MAX_DELAY_S = 10, 24 * 3600


def delay_for(minutes=None, at=None, now=None) -> float:
    """Seconds from now, from "after N minutes" or "at HH:MM" (the next time the clock shows it)."""
    if at:
        h, m = (int(v) for v in str(at).strip().split(":")[:2])
        if not (0 <= h < 24 and 0 <= m < 60):
            raise ValueError("Giờ không hợp lệ.")
        t = now or time.localtime()
        return (h * 3600 + m * 60 - (t.tm_hour * 3600 + t.tm_min * 60 + t.tm_sec)) % (24 * 3600) or 24 * 3600
    seconds = float(minutes or 0) * 60
    if not 1 <= seconds <= MAX_DELAY_S:
        raise ValueError("Chỉ hẹn được từ vài giây đến 24 giờ.")
    return seconds


class Timers:
    def __init__(self, fire, busy=lambda: False, clock=time.monotonic, log=print):
        self.fire, self.busy, self.clock, self.log = fire, busy, clock, log
        self.items, self.lock = [], threading.Lock()

    def add(self, seconds: float, action: str, args: dict):
        with self.lock:
            if len(self.items) >= MAX_TIMERS:
                raise ValueError("Đã có quá nhiều hẹn giờ.")
            self.items.append((self.clock() + seconds, action, dict(args)))
            self.items.sort(key=lambda i: i[0])

    def cancel(self, action: str = "") -> int:
        with self.lock:
            keep = [i for i in self.items if action and i[1] != action]
            gone, self.items = len(self.items) - len(keep), keep
        return gone

    def pending(self):
        """[(seconds left, action, args)], soonest first."""
        with self.lock:
            return [(max(0, at - self.clock()), action, args) for at, action, args in self.items]

    def tick(self):
        """Do the one that is due, if the robot is free. Returns its action name, or None."""
        with self.lock:
            if not self.items or self.items[0][0] > self.clock() or self.busy():
                return None
            _, action, args = self.items.pop(0)
        try:
            self.fire(action, args)
        except Exception as e:
            self.log(f"[timer] {action} failed: {type(e).__name__}")
        return action

    def run(self, every: float = 1.0):
        stop = threading.Event()

        def work():
            while not stop.wait(every):
                self.tick()
        threading.Thread(target=work, daemon=True).start()
        return stop
