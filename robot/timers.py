"""Things to do later: "in two minutes, put the music on". Kept in a small file (robot/data/timers.json, ignored by
Git), so a restart does not lose them; one that came due more than LATE_S before the restart is dropped.

The voice loop calls tick() every second. A timer that is due waits until no conversation is going on.
"""
import json
import os
import threading
import time
from pathlib import Path

PATH = Path(__file__).resolve().parent / "data" / "timers.json"
MAX_TIMERS, MAX_DELAY_S, LATE_S = 10, 24 * 3600, 15 * 60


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
    """clock is the time of day: it must mean the same after a restart. path=None keeps the timers in memory only."""

    def __init__(self, fire, busy=lambda: False, clock=time.time, log=print, path=None):
        self.fire, self.busy, self.clock, self.log = fire, busy, clock, log
        self.path, self.lock = Path(path) if path else None, threading.Lock()
        self.items = self._load()
        self._old = list(self.items)           # set before the restart: these may be too late to do

    def _load(self):
        if not self.path:
            return []
        try:
            rows = json.loads(self.path.read_text(encoding="utf-8"))
            return sorted(((float(at), str(action), dict(args)) for at, action, args in rows), key=lambda i: i[0])[:MAX_TIMERS]
        except (OSError, ValueError, TypeError):
            return []

    def _save(self):                           # call with the lock held
        if not self.path:
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
                json.dump(self.items, f, ensure_ascii=False)
            os.replace(tmp, self.path)
        except OSError as e:
            self.log(f"[timer] could not save: {type(e).__name__}")     # it still runs, from memory

    def add(self, seconds: float, action: str, args: dict):
        with self.lock:
            if len(self.items) >= MAX_TIMERS:
                raise ValueError("Đã có quá nhiều hẹn giờ.")
            self.items.append((self.clock() + seconds, action, dict(args)))
            self.items.sort(key=lambda i: i[0])
            self._save()

    def cancel(self, action: str = "") -> int:
        with self.lock:
            keep = [i for i in self.items if action and i[1] != action]
            gone, self.items = len(self.items) - len(keep), keep
            self._save()
        return gone

    def cancel_where(self, keep_it) -> int:
        """Remove the timers for which keep_it(action, args) is False."""
        with self.lock:
            keep = [i for i in self.items if keep_it(i[1], i[2])]
            gone, self.items = len(self.items) - len(keep), keep
            self._save()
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
            item = self.items.pop(0)
            self._save()
            at, action, args = item
            if item in self._old and self.clock() - at > LATE_S and action != "medicine":     # a missed medicine is still asked about
                self.log(f"[timer] {action} came due while the robot was off: dropped")
                return None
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
