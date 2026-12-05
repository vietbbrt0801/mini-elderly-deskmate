"""The always-listening reflex: wait for the wake word, then capture one request.

Audio is processed as it arrives and is not saved. Only short speech segments are held in memory,
and they are dropped as soon as they have been transcribed. The pieces that need models (voice
detector, recognizer) are passed in, so this logic can be tested with fakes.

States: IDLE (waiting for the wake word) -> ACTIVE (a conversation is on; wait for the person to
talk, then for them to stop for END_SILENCE_S) -> back to ACTIVE for follow-ups, or to IDLE after
FOLLOW_UP_S of quiet.
"""
from dataclasses import dataclass, field
from typing import Callable, Optional

import numpy as np

RATE = 16000
FRAME = 512                 # samples per frame (32 ms)
FRAME_S = FRAME / RATE
START_FRAMES = 3            # speech frames in a row that count as a start
WAKE_SILENCE_S = 0.6        # a short pause ends a possible wake phrase
END_SILENCE_S = 0.8         # wait this long (1.5 was kinder to slow speakers) before treating a request as finished
MAX_WAKE_S = 6.0            # wake phrases are short; ignore long speech while idle
MAX_REQUEST_S = 30.0
FOLLOW_UP_S = 8.0           # after an answer, listen this long for a follow-up without the wake word


@dataclass
class Events:
    on_wake: Callable[[str], None] = lambda remainder: None        # the wake word was heard
    on_request: Callable[[str], None] = lambda text: None          # a request to answer
    on_idle: Callable[[], None] = lambda: None                     # conversation ended quietly


class ListenLoop:
    def __init__(self, matcher, is_speech: Callable[[np.ndarray], bool],
                 transcribe: Callable[[np.ndarray], str], events: Optional[Events] = None):
        self.matcher, self.is_speech, self.transcribe = matcher, is_speech, transcribe
        self.events = events or Events()
        self.state = "IDLE"
        self._buf = []                 # frames of the current speech segment
        self._speech_run = 0
        self._silence = 0.0
        self._active_quiet = 0.0
        self._in_speech = False
        self._ignoring = False         # skipping the rest of a long stretch of speech
        self.on_audio = None           # given each piece of a request while it is being spoken
        self.paused = False            # set while the robot itself is speaking, so it cannot wake itself

    def begin_conversation(self):
        """Open a conversation without the wake phrase (the robot started it): the same antenna and camera cues as when
        the phrase is heard, then the person's reply is taken as a request."""
        self._reset_segment()
        self.state, self._active_quiet = "ACTIVE", 0.0
        self.events.on_wake("")

    def end_conversation(self):
        """Leave the conversation now (for example after a goodbye). Does nothing when it is not on."""
        if self.state == "ACTIVE":
            self._reset_segment()
            self.state, self._active_quiet = "IDLE", 0.0
            self.events.on_idle()

    def pause(self, on: bool):
        self.paused = on
        if on:
            self._reset_segment()

    def _reset_segment(self):
        self._buf, self._speech_run, self._silence, self._in_speech = [], 0, 0.0, False
        self._ignoring = False

    def feed(self, frame: np.ndarray):
        """One frame of 16 kHz mono float audio, FRAME samples long."""
        if self.paused:
            return
        speech = self.is_speech(frame)
        if self._ignoring:
            self._silence = 0.0 if speech else self._silence + FRAME_S
            if self._silence >= WAKE_SILENCE_S:
                self._ignoring, self._silence = False, 0.0
            return
        if not self._in_speech:
            if speech:
                self._speech_run += 1
                self._buf.append(frame)
                if self._speech_run >= START_FRAMES:
                    self._in_speech, self._silence = True, 0.0
                    if self.on_audio and self.state == "ACTIVE":
                        self.on_audio(np.concatenate(self._buf))
            else:
                self._speech_run, self._buf = 0, []
                if self.state == "ACTIVE":
                    self._active_quiet += FRAME_S
                    if self._active_quiet >= FOLLOW_UP_S:
                        self.state = "IDLE"
                        self.events.on_idle()
            return
        self._buf.append(frame)
        if self.on_audio and self.state == "ACTIVE":
            self.on_audio(frame)
        self._silence = 0.0 if speech else self._silence + FRAME_S
        length = len(self._buf) * FRAME_S
        limit = MAX_REQUEST_S if self.state == "ACTIVE" else MAX_WAKE_S
        end_after = END_SILENCE_S if self.state == "ACTIVE" else WAKE_SILENCE_S
        if self._silence >= end_after or length >= limit:
            self._finish_segment(too_long=length >= limit and self.state == "IDLE")

    def _finish_segment(self, too_long: bool):
        audio = np.concatenate(self._buf) if self._buf else np.zeros(0, np.float32)
        self._reset_segment()
        if too_long:
            self._ignoring = True       # long speech while idle is conversation, not a wake phrase:
            return                      # skip all of it, not just its first seconds
        if len(audio) < RATE * 0.3:
            return
        text = self.transcribe(audio).strip()   # the audio is dropped as soon as this returns
        del audio
        if self.state == "IDLE":
            m = self.matcher.find(text)
            if m is None:
                return
            self.state, self._active_quiet = "ACTIVE", 0.0
            self.events.on_wake(m.remainder)
            if m.remainder:
                self.events.on_request(m.remainder)
        elif text:
            self._active_quiet = 0.0
            self.events.on_request(text)
