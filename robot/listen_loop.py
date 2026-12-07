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
INTERRUPT_S = 0.8           # speech this long, without a gap, stops the robot while it is talking
INTERRUPT_GRACE_S = 0.8     # ignored at the start of a reply, while the echo canceller settles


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
        self.end_silence_s, self.follow_up_s = END_SILENCE_S, FOLLOW_UP_S    # the app can change both
        self.interrupt_wake = self.interrupt_voice = True     # switches in the app
        self.interrupt_s = INTERRUPT_S
        self._cut = self._held = None  # while a reply plays: who to tell; after it was cut: what is being said
        self._deaf_s = 0.0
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

    # ---- cutting in while the robot talks ----
    def listen_for_interrupt(self, cut: Callable[[str], None]):
        """The robot starts to talk: call cut("wake") or cut("voice") if someone cuts in."""
        if not (self.interrupt_wake or self.interrupt_voice):
            return
        self._reset_segment()
        self._held, self._deaf_s = None, INTERRUPT_GRACE_S
        self._cut = cut

    def stop_listening_for_interrupt(self):
        self._cut = None

    def _while_talking(self, frame: np.ndarray):
        if self._held is not None:                       # cut in by voice: keep what they are saying
            if len(self._held) * FRAME_S < MAX_REQUEST_S:
                self._held.append(frame)
            return
        if self._cut is None:
            return
        if self._deaf_s > 0:
            self._deaf_s -= FRAME_S
            return
        speech = self.is_speech(frame)
        if not speech and not self._buf:
            return
        self._buf.append(frame)
        self._speech_run = self._speech_run + 1 if speech else 0
        self._silence = 0.0 if speech else self._silence + FRAME_S
        if self.interrupt_voice and self._speech_run * FRAME_S >= self.interrupt_s:
            self._held, self._buf = self._buf, []
            self._fire("voice")
        elif self._silence >= WAKE_SILENCE_S or len(self._buf) * FRAME_S >= MAX_WAKE_S:
            audio = np.concatenate(self._buf)
            self._reset_segment()
            if self.interrupt_wake and self.matcher.find(self.transcribe(audio).strip()):
                self._fire("wake")

    def _fire(self, how: str):
        cut, self._cut = self._cut, None
        if cut:
            cut(how)

    def take_over(self):
        """After a cut: the conversation goes on, and what was said while cutting in is the start of the request."""
        held, self._held = self._held, None
        self._reset_segment()
        self.state, self._active_quiet = "ACTIVE", 0.0
        if held:
            self._buf, self._in_speech = held, True
            if self.on_audio:
                self.on_audio(np.concatenate(held))
        self.paused = False

    def _reset_segment(self):
        self._buf, self._speech_run, self._silence, self._in_speech = [], 0, 0.0, False
        self._ignoring = False

    def feed(self, frame: np.ndarray):
        """One frame of 16 kHz mono float audio, FRAME samples long."""
        if self.paused:
            self._while_talking(frame)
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
                    if self._active_quiet >= self.follow_up_s:
                        self.state = "IDLE"
                        self.events.on_idle()
            return
        self._buf.append(frame)
        if self.on_audio and self.state == "ACTIVE":
            self.on_audio(frame)
        self._silence = 0.0 if speech else self._silence + FRAME_S
        length = len(self._buf) * FRAME_S
        limit = MAX_REQUEST_S if self.state == "ACTIVE" else MAX_WAKE_S
        end_after = self.end_silence_s if self.state == "ACTIVE" else WAKE_SILENCE_S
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
