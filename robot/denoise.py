"""Live noise suppression for the microphone, switched by config.DENOISE (or the DESKMATE_DENOISE environment variable):
"off" (default), "webrtc" or "gtcrn". It sits between the microphone and everything that listens (voice detector, local
recognizer, and the audio sent to Gemini). Each call takes one FRAME of 16 kHz mono float audio and returns one of the same
length, about 10-20 ms later. Nothing is stored. If the chosen one cannot start (package or model missing) the audio passes
through untouched and the reason is logged: a denoiser problem must never leave the robot deaf.

Tried on this robot on 14 December 2026 against room noise plus weak recorded voices: webrtc costs almost no CPU; gtcrn
about 0.4 of one core; both kept the words as well as no denoising. rnnoise and dpdfnet2 are not offered: rnnoise erased
very weak voices and dpdfnet2 runs slower than real time on this robot.
"""
import os
import sys
from pathlib import Path

import numpy as np

import config

KINDS = ("off", "webrtc", "gtcrn")
RATE = 16000


def _dir() -> Path:
    return Path(os.path.expanduser(getattr(config, "DENOISE_DIR", "~/deskmate/denoise")))


class _Webrtc:
    """WebRTC noise suppression (the filter phones use), in 10 ms blocks. No automatic gain."""
    BLOCK = 160

    def __init__(self, level=3):
        lib = _dir() / "lib"
        if lib.exists() and str(lib) not in sys.path:
            sys.path.append(str(lib))
        from webrtc_noise_gain import AudioProcessor
        self.ap = AudioProcessor(0, level)
        self.pending = np.zeros(0, np.int16)
        self.out = np.zeros(self.BLOCK, np.int16)      # a fixed 10 ms head start, so a whole frame can always be returned

    def __call__(self, frame: np.ndarray) -> np.ndarray:
        n = len(frame)
        self.pending = np.concatenate([self.pending, (np.clip(frame, -1, 1) * 32767).astype(np.int16)])
        done = []
        while len(self.pending) >= self.BLOCK:
            block, self.pending = self.pending[:self.BLOCK], self.pending[self.BLOCK:]
            done.append(np.frombuffer(self.ap.Process10ms(block.tobytes()).audio, dtype=np.int16))
        if done:
            self.out = np.concatenate([self.out] + done)
        if len(self.out) < n:                           # cannot happen with the head start; never fail on it
            self.out = np.concatenate([np.zeros(n - len(self.out), np.int16), self.out])
        y, self.out = self.out[:n], self.out[n:]
        return y.astype(np.float32) / 32768.0


class _Gtcrn:
    """GTCRN, a 0.5 MB neural denoiser, run through sherpa-onnx (already used for speech recognition)."""

    def __init__(self, model=None):
        import sherpa_onnx as so
        model = model or str(_dir() / "gtcrn_simple.onnx")
        if not Path(model).exists():
            raise FileNotFoundError(model)
        m = so.OfflineSpeechDenoiserModelConfig()
        m.gtcrn = so.OfflineSpeechDenoiserGtcrnModelConfig(model=model)
        m.num_threads = 1                  # a second thread only spins between the tiny blocks: a whole core for nothing
        self.d = so.OnlineSpeechDenoiser(so.OnlineSpeechDenoiserConfig(model=m))
        self.out = np.zeros(2 * self.d.frame_shift_in_samples, np.float32)

    def __call__(self, frame: np.ndarray) -> np.ndarray:
        n = len(frame)
        r = self.d.run(frame.tolist(), RATE)
        if r.samples:
            self.out = np.concatenate([self.out, np.asarray(r.samples, dtype=np.float32)])
        if len(self.out) < n:
            self.out = np.concatenate([np.zeros(n - len(self.out), np.float32), self.out])
        y, self.out = self.out[:n], self.out[n:]
        return y


def make(kind=None, log=print):
    """A function frame -> frame. kind: "off", "webrtc" or "gtcrn" (default: DESKMATE_DENOISE, then config.DENOISE)."""
    kind = (kind or os.environ.get("DESKMATE_DENOISE") or getattr(config, "DENOISE", "off") or "off").strip().lower()
    if kind not in KINDS:
        log(f"[denoise] unknown setting {kind!r} (use one of {', '.join(KINDS)}): off")
        return lambda frame: frame
    if kind == "off":
        return lambda frame: frame
    try:
        den = {"webrtc": _Webrtc, "gtcrn": _Gtcrn}[kind]()
    except Exception as e:                              # the robot must keep hearing
        log(f"[denoise] {kind} could not start ({type(e).__name__}: {str(e)[:100]}): off")
        return lambda frame: frame
    log(f"[denoise] {kind} on")
    return den
