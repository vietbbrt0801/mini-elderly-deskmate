"""Face tracking for the length of a conversation, and only with the user's consent.

Uses the robot's built-in tracking (POST /media/tracking/enable and /disable): the robot finds a face in its
camera and turns the head toward it. This module only switches it on after the trigger phrase and off when
the conversation ends quietly. It never saves or looks at pictures.

Safe by design: with no consent it never touches the camera; every failure is logged and ignored (listening
carries on); and it always switches tracking off at the end of a conversation, even if consent was withdrawn
or switching on had failed part-way.
"""
import json
import urllib.request
from typing import Callable, Optional

DAEMON = "http://localhost:8000/api"


def http_switch(base: str, weight: float = 1.0):
    """(enable, disable) functions for the daemon at `base`."""
    def post(path, body=None):
        req = urllib.request.Request(base + path, json.dumps(body).encode() if body is not None else b"",
                                     {"Content-Type": "application/json"}, method="POST")
        return json.loads(urllib.request.urlopen(req, timeout=5).read() or "null")
    return (lambda: post("/media/tracking/enable", {"weight": weight}),
            lambda: post("/media/tracking/disable"))


class HeadHold:
    """"Đứng yên, đừng quay đầu": kept on the robot until they say it may move again, also after a restart.
    While held the head does not follow faces and makes no gestures; waking, sleeping and a direct "quay trái" still work."""

    def __init__(self, path=None, follow: float = 1.0):
        self.path, self.follow = path, follow
        self.listening = lambda: False          # a conversation is on: the head keeps still (config.STILL_IN_TALK)
        try:
            self.held = bool(json.loads(path.read_text())["held"]) if path else False
        except (OSError, ValueError, KeyError, TypeError):
            self.held = False

    def weight(self) -> float:
        """How strongly the head follows a face now. 0: the camera may look for a face, the head stays."""
        return 0.0 if self.held or self.listening() else self.follow

    def set(self, held: bool):
        self.held = bool(held)
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps({"held": self.held}))


class FaceTracking:
    def __init__(self, enable: Optional[Callable] = None, disable: Optional[Callable] = None,
                 consent: Callable[[], bool] = lambda: False, log=print):
        if enable is None or disable is None:
            enable, disable = http_switch(DAEMON)
        self._enable, self._disable, self._consent, self._log = enable, disable, consent, log
        self.paused = lambda: False             # True while the self-test moves the head
        self.on = False

    def start(self):
        """Switch tracking on, if the user agreed and it is not already on."""
        if self.on or not self._consent() or self.paused():
            return
        try:
            self._enable()
            self.on = True
        except Exception as e:
            self.on = True                      # it may be half on: make sure stop() really switches it off
            self._log(f"face tracking could not be switched on: {type(e).__name__}: {e}")

    def stop(self):
        """Switch tracking off. Always safe to call."""
        if not self.on:
            return
        try:
            self._disable()
        except Exception as e:
            self._log(f"face tracking could not be switched off: {type(e).__name__}: {e}")
            return                              # still marked on, so the next stop() tries again
        self.on = False

    def wrap(self, events):
        """Events that also drive tracking. The original callbacks still run, after."""
        from listen_loop import Events

        def on_wake(rem):
            self.start()
            events.on_wake(rem)

        def on_request(text):
            if self.on and not self._consent():  # consent withdrawn during the conversation
                self.stop()
            events.on_request(text)

        def on_idle():
            self.stop()
            events.on_idle()
        return Events(on_wake=on_wake, on_request=on_request, on_idle=on_idle)
