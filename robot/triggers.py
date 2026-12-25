"""When the robot starts a conversation by itself (besides once at start-up, see voice_loop.py):

  * at set times (config.CHECKIN_TIMES),
  * when it sees a face after nobody was there for a while, at most once an hour,
  * when someone taps the button in the phone app (the music service on the robot passes the tap on).

Set times and faces are silent during config.QUIET_HOURS; the button is not, since a person asked.
Nothing here saves pictures: the robot's own face tracking only reports whether a face is there.
"""
import json
import math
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
                 asleep=None, media=None, still=None, announce=None, title=None, testing=None):
        self.busy, self.start, self.face, self.button = busy, start, face, button
        self.clock, self.local, self.log, self.asleep = clock, local, log, asleep
        self.media, self.still, self.testing = media, still, testing
        self.announce, self.title, self.last_title = announce, title, ""
        self.done = set()                      # (date, set time) already handled
        self.last_talk = None                  # when a conversation was last on
        self.last_seen = clock()               # whoever is there at start-up has just been greeted
        self.hits = 0
        self._failed = set()
        self.presence = []                     # (when, day) of today's presence lines
        self.seen_since = None                 # a face has been there without a break since


    def tick(self):
        now, t = self.clock(), self.local()
        now_min = t.tm_hour * 60 + t.tm_min
        pressed = self._try("button", self.button)
        if self._try("testing", self.testing):
            # the self-test is moving the head and body: no face following, no re-centring, no conversations
            if hasattr(self.face, "rest"):
                self.face.rest()                # following comes back on at the first look after the test
            if self.still:
                self.still.on = False
            return None
        title = self.title() if self.title else ""
        if title and title != self.last_title and not self.busy():
            self.announce(title)
        self.last_title = title if title and not self.busy() else ""
        asleep = self._try("sleep", self.asleep)      # asleep: only the button may start a conversation
        if asleep and hasattr(self.face, "rest"):
            self.face.rest()
        playing = bool(self.still) and not asleep and bool(self._try("media", self.media))
        if asleep and self.still:
            self.still.on = False          # asleep or going down: touch nothing, or the head is pulled off its resting place
        elif self.still:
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
        # someone has been near for a while, quiet: a short line now and then, so the robot feels like company
        self.seen_since = (self.seen_since or now) if seen else None
        day = (t.tm_year, t.tm_yday)
        self.presence = [(p, d) for p, d in self.presence if d == day]
        if (self.seen_since and now - self.seen_since >= config.PRESENCE_SEEN_S and len(self.presence) < config.PRESENCE_PER_DAY
                and now - (self.last_talk or 0.0) >= config.PRESENCE_AFTER_TALK_S
                and now - max((p for p, _ in self.presence), default=0.0) >= config.PRESENCE_GAP_S):
            self.presence.append((now, day))
            return self._go("presence", now)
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


def moving(call, api) -> bool:
    """A recorded or planned move (going to sleep, waking, turning) is under way. Face following switched on now would
    take the head over and it would not end up where the move was taking it."""
    try:
        r = call(api + "/move/running")
    except Exception:
        return False
    return isinstance(r, list) and bool(r)


class FaceWatch:
    """The daemon's own face tracking. With weight 0 it only looks; with more the head follows the face."""

    def __init__(self, api: str, weight: float = 0.0, call=_call, clock=time.monotonic, again_s: float = 30.0):
        self.api, self.weight, self.call, self.clock, self.again_s = api, weight, call, clock, again_s
        self._on_at = None

    def on(self):
        if moving(self.call, self.api):
            return                                  # at the next look
        self.call(self.api + "/media/tracking/enable", {"weight": self.weight() if callable(self.weight) else self.weight}, method="POST")
        self._on_at = self.clock()

    def __call__(self) -> bool:
        if self._on_at is None:
            self.on()
        if self.call(self.api + "/media/tracking/face")["face_target"].get("detected"):
            return True
        if self._on_at is not None and self.clock() - self._on_at >= self.again_s:     # in case something else switched it off
            self.on()
        return False

    def rest(self):
        """Tracking was switched off by going to sleep: switch it on again at the next look."""
        self._on_at = None

    def talk(self, on: bool):
        """A conversation starts (hold the head still at once) or is over (follow again from the next look)."""
        if on:
            self.on()
        else:
            self.rest()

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
        if moving(self.call, self.api):
            return
        if playing:
            # asked every time: something else (a spoken head movement) may have switched following back on
            self.call(self.api + "/media/tracking/disable", method="POST")
            if not self.on:
                self.call(self.api + "/move/goto", self.ZERO, method="POST")
                self.on = True
        elif self.on:
            self.on = False
            if self.follow_weight is not None:
                self.call(self.api + "/media/tracking/enable", {"weight": self.follow_weight() if callable(self.follow_weight) else self.follow_weight}, method="POST")


class AntennaWake:
    """A sleeping robot's antennas are loose. Pushing one further than the dead zone wakes the robot at once, as the wake
    phrase would. Awake, the motors hold the antennas and nothing is watched."""

    def __init__(self, api: str, wake, asleep, busy, call=_call, clock=time.monotonic, log=print,
                 zone_deg=config.ANTENNA_DEAD_ZONE_DEG, settle_s=config.ANTENNA_SETTLE_S):
        self.api, self.wake, self.asleep, self.busy = api, wake, asleep, busy
        self.call, self.clock, self.log = call, clock, log
        self.zone, self.settle_s = math.radians(zone_deg), settle_s
        self.enabled = True                    # the switch in the app
        self._reset()

    def _reset(self):
        self._since, self._rest = None, None

    def tick(self) -> bool:
        if not self.enabled or self.busy() or not self.asleep():
            self._reset()
            return False
        now = self.clock()
        if self._since is None:
            self._since = now
        if now - self._since < self.settle_s:
            return False
        at = self.call(self.api + "/state/present_antenna_joint_positions")
        if self._rest is None:
            self._rest = list(at)
            return False
        # the sleeping antennas point almost straight down, near where the angle jumps from 180 to -180
        moved = max(abs(math.atan2(math.sin(a - r), math.cos(a - r))) for a, r in zip(at, self._rest))
        if moved <= self.zone:
            return False
        self._reset()
        self.wake()
        return True

    def run(self, every: float = 0.1):
        stop = threading.Event()

        def work():
            failed = False
            while not stop.wait(every):
                try:
                    self.tick()
                    failed = False
                except Exception as e:
                    if not failed:
                        self.log(f"[triggers] antenna check is not working: {type(e).__name__}")
                    failed = True
        threading.Thread(target=work, daemon=True).start()
        return stop


class Button:
    """Asks the music service on the robot whether the phone's button was tapped. The question also tells the
    service that the loop is running, so the app can say so."""

    def __init__(self, host: str, token: str, call=_call):
        self.url, self.token, self.call = f"http://{host}:8780/talk/pending", token, call
        self.timers_url = f"http://{host}:8780/timers/report"
        self.timers = None                     # () -> the list of what is set for later, shown in the app
        self.playing = False                   # the same question also reports whether music is playing
        self.testing = False                   # and whether the self-test is moving the robot
        self.announce = ""                     # and the title of a next song waiting to be announced
        self.on_wake_phrase = self.on_hush = self.on_antenna_wake = self.on_delays = self.on_interrupt = None
        self.on_family = self.on_ask_profile = None

    def __call__(self) -> bool:
        r = self.call(self.url, headers={"X-Token": self.token})
        self.playing = bool(r.get("playing"))
        self.testing = bool(r.get("testing"))
        self.announce = r.get("announce") or ""
        if r.get("wake") and self.on_wake_phrase:
            self.on_wake_phrase(r["wake"])     # the phrase chosen in the app: takes effect at once
        if "antenna_wake" in r and self.on_antenna_wake:
            self.on_antenna_wake(bool(r["antenna_wake"]))
        if "interrupt_wake" in r and self.on_interrupt:
            self.on_interrupt(bool(r["interrupt_wake"]), bool(r.get("interrupt_voice")))
        if r.get("delays") and self.on_delays:
            self.on_delays(r["delays"])
        if r.get("family") and self.on_family:
            self.on_family(r["family"])
        if r.get("ask_profile") and self.on_ask_profile:
            self.on_ask_profile()
        if r.get("hush") and self.on_hush:
            self.on_hush()
        if self.timers:
            try:
                self.call(self.timers_url, {"items": self.timers()}, headers={"X-Token": self.token})
            except Exception:
                pass                               # only the app's list; the tap above must still count
        return bool(r.get("pending"))
