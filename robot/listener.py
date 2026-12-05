"""Builds the robot-side listener: wake phrase, listening loop, antenna signal and (with consent) face tracking.

The voice detector and recognizer are passed in (they need the downloaded models); everything else comes from
config.py. This is the glue the robot-side app will call.
"""
import config
from cues import Cues, DAEMON as CUE_DAEMON, http_antennas
from listen_loop import Events, ListenLoop
from tracking import FaceTracking, http_switch
from wakeword import WakeMatcher


def make_loop(is_speech, transcribe, events=None, daemon=CUE_DAEMON, cues=None, tracking=None, log=print):
    events = events or Events()
    cues = cues or Cues(*http_antennas(daemon), log=log)
    tracking = tracking or FaceTracking(*http_switch(daemon, config.TRACKING_WEIGHT),
                                        consent=lambda: bool(config.CAMERA_CONSENT), log=log)
    wrapped = tracking.wrap(cues.wrap(events))
    matcher = WakeMatcher(config.WAKE_WORD, aliases=config.WAKE_ALIASES, allow_common=config.WAKE_ALLOW_COMMON)
    loop = ListenLoop(matcher, is_speech, transcribe, wrapped)
    loop.cues, loop.tracking = cues, tracking
    return loop
