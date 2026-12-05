"""When the robot starts a conversation by itself (besides once at start-up, see voice_loop.py):

  * at set times (config.CHECKIN_TIMES),
  * when it sees a face after nobody was there for a while, at most once an hour,
  * when someone taps the button in the phone app (the music service on the robot passes the tap on).

Set times and faces are silent during config.QUIET_HOURS; the button is not, since a person asked.
Nothing here saves pictures: the robot's own face tracking only reports whether a face is there.
"""
import json
import threading
import time
import urllib.request

import config

LATE_MINUTES = 10          # a set time that arrives during a conversation is still done up to this much later


def minutes(hhmm: str) -> int:
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


def is_quiet(now_min: int, hours=None) -> bool:
    start, end = (minutes(x) for x in (hours or config.QUIET_HOURS))
    return start <= now_min < end if start <= end else now_min >= start or now_min < end


class Triggers:
    """tick() is called every couple of seconds. busy() says a conversation is on; start(reason) opens one.
    face() returns True/False (or raises); button() returns True once for each tap."""

    def __init__(self, busy, start, face=None, button=None, clock=time.time, local=time.localtime, log=print,
                 asleep=None, media=None, still=None, announce=None, title=None):
        self.busy, self.start, self.face, self.button = busy, start, face, button
        self.clock, self.local, self.log, self.asleep = clock, local, log, asleep
        self.media, self.still = media, still
        self.announce, self.title, self.last_title = announce, title, ""
        self.done = set()                      # (date, set time) already handled
        self.last_talk = None                  # when a conversation was last on
        self.last_seen = clock()               # whoever is there at start-up has just been greeted
        self.hits = 0
        self._failed = set()

    def tick(self):
        now, t = self.clock(), self.local()
        now_min = t.tm_hour * 60 + t.tm_min
        pressed = self._try("button", self.button)
        title = self.title() if self.title else ""
        if title and title != self.last_title and not self.busy():
            self.announce(title)
        self.last_title = title if title and not self.busy() else ""
        asleep = self._try("sleep", self.asleep)      # asleep: only the button may start a conversation
        if asleep and hasattr(self.face, "rest"):
            self.face.rest()
        playing = bool(self.still) and not asleep and bool(self._try("media", self.media))
        if self.still:
            self._try("stillness", lambda: self.still.update(playing))
        if playing and hasattr(self.face, "rest"):
            self.face.rest()
        seen = False if asleep or playing else self._try("face", self.face)
        absent = now - self.last_seen
        self.hits = self.hits + 1 if seen else 0
        if self.hits >= 2:                     # two looks in a row: one alone may be a false detection
            self.last_seen = now
        if self.busy():
            self.last_talk = now
            return None
        if pressed:
            return self._go("button", now)
        if asleep or is_quiet(now_min):
            return None
        for at in config.CHECKIN_TIMES:
            key = (t.tm_year, t.tm_yday, at)
            if key not in self.done and 0 <= now_min - minutes(at) <= LATE_MINUTES:
                self.done.add(key)
                return self._go("time", now)
        if (self.hits == 2 and absent >= config.FACE_AWAY_S
                and (self.last_talk is None or now - self.last_talk >= config.FACE_GAP_S)):
            return self._go("face", now)
        return None

    def _go(self, reason, now):
        self.last_talk = now
        self.start(reason)
        return reason

    def _try(self, name, fn):
        if fn is None:
            return False
        try:
            result = bool(fn())
            self._failed.discard(name)
            return result
        except Exception as e:
            if name not in self._failed:       # say it once, not every two seconds
                self._failed.add(name)
                self.log(f"[triggers] {name} check is not working: {type(e).__name__}")
            return False

    def run(self, every=2.0):
        stop = threading.Event()

        def work():
            while not stop.wait(every):
                self.tick()
        threading.Thread(target=work, daemon=True).start()
        return stop


def _call(url, body=None, headers=None, method=None):
    req = urllib.request.Request(url, None if body is None else json.dumps(body).encode(),
                                 {"Content-Type": "application/json", **(headers or {})}, method=method)
    return json.loads(urllib.request.urlopen(req, timeout=4).read() or "null")


class FaceWatch:
    """The daemon's own face tracking. With weight 0 it only looks; with more the head follows the face."""

    def __init__(self, api: str, weight: float = 0.0, call=_call, clock=time.monotonic, again_s: float = 30.0):
        self.api, self.weight, self.call, self.clock, self.again_s = api, weight, call, clock, again_s
        self._on_at = None

    def on(self):
        self.call(self.api + "/media/tracking/enable", {"weight": self.weight}, method="POST")
        self._on_at = self.clock()

    def __call__(self) -> bool:
        if self._on_at is None:
            self.on()
        if self.call(self.api + "/media/tracking/face")["face_target"].get("detected"):
            return True
        if self.clock() - self._on_at >= self.again_s:     # in case something else switched it off
            self.on()
        return False

    def rest(self):
        """Tracking was switched off by going to sleep: switch it on again at the next look."""
        self._on_at = None

    def off(self):
        self.call(self.api + "/media/tracking/disable", method="POST")
        self._on_at = None


class Stillness:
    """While media plays the robot holds still: head, body and antennas at zero, face following off."""

    ZERO = {"head_pose": {"x": 0, "y": 0, "z": 0, "roll": 0, "pitch": 0, "yaw": 0}, "antennas": [0, 0],
            "body_yaw": 0, "duration": 1.0}

    def __init__(self, api: str, follow_weight: float = None, call=_call):
        self.api, self.follow_weight, self.call = api, follow_weight, call
        self.on = False

    def update(self, playing: bool):
        if playing:
            # asked every time: something else (a spoken head movement) may have switched following back on
            self.call(self.api + "/media/tracking/disable", method="POST")
            if not self.on:
                self.call(self.api + "/move/goto", self.ZERO, method="POST")
                self.on = True
        elif self.on:
            self.on = False
            if self.follow_weight is not None:
                self.call(self.api + "/media/tracking/enable", {"weight": self.follow_weight}, method="POST")


class Button:
    """Asks the music service on the robot whether the phone's button was tapped. The question also tells the
    service that the loop is running, so the app can say so."""

    def __init__(self, host: str, token: str, call=_call):
        self.url, self.token, self.call = f"http://{host}:8780/talk/pending", token, call
        self.playing = False                   # the same question also reports whether music is playing
        self.announce = ""                     # and the title of a next song waiting to be announced

    def __call__(self) -> bool:
        r = self.call(self.url, headers={"X-Token": self.token})
        self.playing = bool(r.get("playing"))
        self.announce = r.get("announce") or ""
        return bool(r.get("pending"))
