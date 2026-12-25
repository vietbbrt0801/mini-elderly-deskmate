"""The always-listening reflex: wait for the wake word, then capture one request.

Audio is processed as it arrives and is not saved. Only short speech segments are held in memory,
and they are dropped as soon as they have been transcribed. The pieces that need models (voice
detector, recognizer) are passed in, so this logic can be tested with fakes.

States: IDLE (waiting for the wake word) -> ACTIVE (a conversation is on; wait for the person to
talk, then for them to stop for END_SILENCE_S) -> back to ACTIVE for follow-ups, or to IDLE after
FOLLOW_UP_S of quiet.
"""
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Callable, Optional

import numpy as np

RATE = 16000
FRAME = 512                 # samples per frame (32 ms)
FRAME_S = FRAME / RATE
START_FRAMES = 3            # speech frames in a row that count as a start
WAKE_SILENCE_S = 0.6        # a short pause ends a possible wake phrase
END_SILENCE_S = 1.5         # wait this long (0.8 answered sooner but cut slow speakers off) before treating a request as finished
MAX_WAKE_S = 6.0            # wake phrases are short; ignore long speech while idle
PEEK_S, PEEK_EVERY_S = 3.0, 1.5     # over music there may be no pause: look at the last PEEK_S of sound every PEEK_EVERY_S
MAX_REQUEST_S = 30.0
PRE_ROLL = 11               # frames (0.35 s) kept from before the voice detector fires: soft first sounds are not lost
EARLY_S = 0.35              # in a pause this long the words are already being recognized, so the wait is not added to
SEND_S = 0.6                # this much voice before anything is sent on: a click must not open a request
NEAR_DB = 10.0              # a voice this much softer than the one speaking is someone else or the TV: it does not keep a request open
DROP_AFTER_S = 1.3          # only talk longer than this is dropped when a louder voice starts: a soft first word is kept
JUMP_DB = 9.0               # a voice this much louder than the talk before it is the person starting: the talk before is dropped
FAR_DB = 12.0               # in a conversation, speech this much softer than the person who said the wake phrase is not for the robot
FAR_MAX_S = 10.0            # such speech is looked at (for a cry for help) in pieces of at most this length
UNFINISHED_S = 2.2          # the words so far cannot be the end ("nhắc bác ...", "... thì"): wait this long for the rest
FOLLOW_UP_S = 8.0           # after an answer, listen this long for a follow-up without the wake word
INTERRUPT_S = 0.8           # speech this long, without a gap, stops the robot while it is talking
INTERRUPT_GAP_S = 0.35      # a pause shorter than this inside the speech does not restart the count for cutting in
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
        self.ended_on_purpose = False      # set while on_idle runs after a goodbye (not after silence)
        self.open_until = 0.0              # "sitting with them": until then, clear near speech starts a conversation without the wake phrase
        self.over_music = lambda: False     # music is playing while nobody talks to the robot
        self.peek = None               # audio -> "wake", True (a command was obeyed) or None; used only over music
        self._peeked_s = self._voiced = 0.0
        self._pre = deque(maxlen=PRE_ROLL)
        self._sent = False             # this segment is being sent on through on_audio
        self.on_abandon = None         # a segment that was being sent on will not be finished
        self.early = None              # audio -> text, without side effects: lets a request be recognized during the final pause
        self.keep_audio = lambda audio: None       # given the whole request when `early` made its text
        self._early, self._worker = None, None
        self.unfinished = lambda text: False       # the recognized words stop in the middle of a sentence
        self._power = deque(maxlen=4)  # of the last frames: loudness is judged over about 0.13 s
        self._recent = deque(maxlen=8) # loudness of the last 0.25 s of speech, not yet part of _top
        self._top = None               # dB, the loudest so far in this stretch of speech
        self._voice_db = None          # dB, how loud the person in this conversation is; None: not known
        self._far_s = 0.0              # how long this stretch has been too soft to be the person's
        self._restarts = 0             # how often softer talk was dropped in this stretch
        self.on_heard = None           # on_heard(dict): numbers about each stretch in a conversation, never its words
        self.accept_far = lambda text: False       # soft speech that must be acted on all the same
        self.last_speech_at = None     # time.monotonic() of the last voice heard
        self.patience_s = lambda: 0.0  # a longer wait than follow_up_s, while someone is in distress
        self.interrupt_wake = self.interrupt_voice = True     # switches in the app
        self.interrupt_s = INTERRUPT_S
        self._cut = self._held = None  # while a reply plays: who to tell; after it was cut: what is being said
        self._deaf_s = 0.0
        self.stop_check = None         # text -> "stop" or None: a command to stop, heard while the robot talks
        self.on_audio = None           # given each piece of a request while it is being spoken
        self.paused = False            # set while the robot itself is speaking, so it cannot wake itself

    def begin_conversation(self):
        """Open a conversation without the wake phrase (the robot started it): the same antenna and camera cues as when
        the phrase is heard, then the person's reply is taken as a request."""
        self._reset_segment()
        self._voice_db = None
        self.state, self._active_quiet = "ACTIVE", 0.0
        self.events.on_wake("")

    def end_conversation(self):
        """Leave the conversation now (for example after a goodbye). Does nothing when it is not on."""
        if self.state == "ACTIVE":
            self._reset_segment()
            self.state, self._active_quiet = "IDLE", 0.0
            self.ended_on_purpose = True
            self.events.on_idle()
            self.ended_on_purpose = False

    def pause(self, on: bool):
        self.paused = on
        if on:
            if self._sent and self.on_abandon:
                self.on_abandon()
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
        # a weak or halting voice has small gaps: a pause under INTERRUPT_GAP_S does not restart the count
        self._speech_run = self._speech_run + 1 if speech else (self._speech_run if self._silence + FRAME_S < INTERRUPT_GAP_S else 0)
        self._silence = 0.0 if speech else self._silence + FRAME_S
        if self.interrupt_voice and self._speech_run * FRAME_S >= self.interrupt_s:
            self._held, self._buf = self._buf, []
            self._fire("voice")
        elif self._silence >= WAKE_SILENCE_S or len(self._buf) * FRAME_S >= MAX_WAKE_S:
            audio = np.concatenate(self._buf)
            self._reset_segment()
            text = self.transcribe(audio).strip()
            if self.interrupt_wake and self.matcher.find(text):
                self._fire("wake")
            elif self.stop_check and (why := self.stop_check(text)):   # a recognized "thôi", "dừng lại": works with voice cut-in off too
                if why == "hurt":            # "đau chân quá": stop, and answer it, as what they said
                    self._held = [audio]
                self._fire("stop")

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
                self._sent = True
                self.on_audio(np.concatenate(held))
        self.paused = False

    def _reset_segment(self):
        self._buf, self._speech_run, self._silence, self._in_speech, self._peeked_s = [], 0, 0.0, False, 0.0
        self._voiced, self._sent, self._early = 0.0, False, None
        self._pre.clear()
        self._ignoring = False
        self._top, self._far_s, self._restarts = None, 0.0, 0
        self._recent.clear()

    # ---- whose voice: judged by loudness only ----
    def _loudest(self) -> float:
        return max([*self._recent, -120.0 if self._top is None else self._top])

    def _hear_level(self, frame: np.ndarray, speech: bool):
        """(near, jump). near: speech about as loud as the rest of this stretch. jump: suddenly much louder than it."""
        self._power.append(float(np.mean(frame * frame)))
        if not speech:
            return False, False
        db = 10 * np.log10(sum(self._power) / len(self._power) + 1e-12)
        jump = self._top is not None and db >= self._top + JUMP_DB
        if len(self._recent) == self._recent.maxlen:
            self._top = self._recent[0] if self._top is None else max(self._top, self._recent[0])
        self._recent.append(db)
        return db >= self._loudest() - NEAR_DB, jump

    def _is_far(self) -> bool:
        return self._voice_db is not None and self._loudest() < self._voice_db - FAR_DB

    def _start_again(self):
        """The person begins over softer talk: keep only the sound just before."""
        keep, again = list(self._pre), self._restarts + 1
        self._reset_segment()
        self._restarts = again
        self._in_speech, self._voiced, self._buf = True, START_FRAMES * FRAME_S, keep

    def feed(self, frame: np.ndarray):
        """One frame of 16 kHz mono float audio, FRAME samples long."""
        if self.paused:
            self._while_talking(frame)
            return
        voice = self.is_speech(frame)
        speech, jump = self._hear_level(frame, voice)
        self._pre.append(frame)
        if speech:
            self.last_speech_at = time.monotonic()
        if self._ignoring and self.peek and self.over_music():
            self._reset_segment()                          # a song began while we were skipping talk
        if jump and not self._sent and (self._ignoring or len(self._buf) * FRAME_S >= DROP_AFTER_S) and not (self.state == "IDLE" and self.over_music()):
            self._start_again()
            return
        if self._ignoring:
            self._silence = 0.0 if voice else self._silence + FRAME_S
            if self._silence >= WAKE_SILENCE_S:
                self._ignoring, self._silence = False, 0.0
            return
        if not self._in_speech:
            if speech:
                self._speech_run += 1
                self._buf.append(frame)
                if self._speech_run >= START_FRAMES:
                    self._in_speech, self._silence, self._voiced = True, 0.0, START_FRAMES * FRAME_S
                    self._buf = list(self._pre)
            else:
                self._speech_run, self._buf = 0, []
                if self.state == "ACTIVE":
                    self._active_quiet += FRAME_S
                    if self._active_quiet >= max(self.follow_up_s, self.patience_s()):
                        self.state = "IDLE"
                        self.events.on_idle()
            return
        self._buf.append(frame)
        if self.state == "ACTIVE" and not self._sent:
            if self._is_far():
                self._far_s += FRAME_S
            elif self._far_s >= DROP_AFTER_S and speech:            # the person begins over softer talk, rising too slowly to be a jump
                self._start_again()
                return
            else:
                self._far_s = 0.0
        self._voiced += FRAME_S if speech else 0.0
        if self.on_audio and self.state == "ACTIVE":
            if self._sent:
                self.on_audio(frame)
            elif self._voiced >= SEND_S and not self._is_far():
                self._sent = True
                self.on_audio(np.concatenate(self._buf))
        self._silence = 0.0 if speech else self._silence + FRAME_S
        if self.state == "ACTIVE" and self.early:
            if speech:
                self._early = None                         # they went on: what was recognized is not the whole request
            elif self._early is None and EARLY_S <= self._silence < self.end_silence_s:
                self._worker = self._worker or ThreadPoolExecutor(1)
                self._early = self._worker.submit(self.early, np.concatenate(self._buf))
        if self.state == "IDLE" and self.peek and self.over_music() and self._silence < WAKE_SILENCE_S:
            self._peeked_s += FRAME_S
            keep = int(PEEK_S / FRAME_S)
            if self._peeked_s >= PEEK_EVERY_S and len(self._buf) >= keep:
                self._peeked_s, self._buf = 0.0, self._buf[-keep:]      # never "too long": singing does not make the robot deaf
                found = self.peek(np.concatenate(self._buf))
                if found:
                    self._reset_segment()
                if found == "wake":
                    self._voice_db = None          # its loudness cannot be told from the music's
                    self.state, self._active_quiet = "ACTIVE", 0.0
                    self.events.on_wake("")
            return
        length = len(self._buf) * FRAME_S
        limit = MAX_WAKE_S if self.state == "IDLE" else FAR_MAX_S if self._is_far() and not self._sent else MAX_REQUEST_S
        end_after = self._wait_s() if self.state == "ACTIVE" else WAKE_SILENCE_S
        if self._silence >= end_after or length >= limit:
            self._finish_segment(too_long=length >= limit and self.state == "IDLE")

    def _wait_s(self) -> float:
        """The quiet that ends this request: longer when what was said so far breaks off. The words are recognized during the
        pause anyway (`early`). The robot needs about 0.2 s for each second of speech: not ready yet, they are waited for, which costs
        nothing, since the request cannot be answered without them. If recognizing failed, the usual wait counts."""
        if self.end_silence_s < UNFINISHED_S and self._silence >= self.end_silence_s and self._early is not None:
            if not self._early.done():
                return UNFINISHED_S
            try:
                if self.unfinished(self._early.result()):
                    return UNFINISHED_S
            except Exception:
                pass
        return self.end_silence_s

    def _finish_segment(self, too_long: bool):
        audio = np.concatenate(self._buf) if self._buf else np.zeros(0, np.float32)
        early, sent, far, top = self._early, self._sent, self._is_far(), self._loudest()
        voiced, restarts, usual = self._voiced, self._restarts, self._voice_db
        self._reset_segment()
        if too_long:
            self._top = top             # so that a louder "xin chào" over this talk still stands out
            self._ignoring = True       # long speech while idle is conversation, not a wake phrase:
            return                      # skip all of it, not just its first seconds
        if len(audio) < RATE * 0.3:
            return
        text = None
        if early is not None:
            try:
                text = early.result().strip()
                self.keep_audio(audio)
            except Exception:
                text = None
        if text is None:
            text = self.transcribe(audio).strip()   # the audio is dropped as soon as this returns
        seconds = len(audio) / RATE
        del audio
        if self.on_heard and self.state == "ACTIVE":
            self.on_heard({"seconds": seconds, "voice": voiced, "level": top, "usual": usual, "far": far, "sent": sent, "dropped": restarts, "words": len(text.split())})
        if self.state == "IDLE":
            m = self.matcher.find(text)
            if m is None and time.monotonic() < self.open_until and not far and len(text.split()) >= 2:
                self.state, self._active_quiet, self._voice_db = "ACTIVE", 0.0, top
                self.events.on_wake(text)
                self.events.on_request(text)
                return
            if m is None:
                return
            self.state, self._active_quiet, self._voice_db = "ACTIVE", 0.0, top
            self.events.on_wake(m.remainder)
            if m.remainder:
                self.events.on_request(m.remainder)
        elif far and not sent and not self.accept_far(text):
            self._active_quiet += seconds  # the TV or someone else: it does not hold the conversation open either
            if self._active_quiet >= max(self.follow_up_s, self.patience_s()):
                self.state = "IDLE"
                self.events.on_idle()
        elif text or sent:                 # no words recognized here, but it was sent on: the model heard it and may understand or ask
            self._active_quiet = 0.0
            if text and self._voice_db is not None:
                self._voice_db = (self._voice_db + top) / 2       # they may move while they talk
            self.events.on_request(text)
