"""Wake phrase detector built on openWakeWord's audio features (github.com/dscripka/openWakeWord, Apache 2.0).

openWakeWord has no Vietnamese model, so we use only its frozen feature extractor (melspectrogram + Google speech
embedding) and train our own small logistic-regression classifier on top (our adaptation, not the project's official
training). It judges one whole speech segment at a time: the phrase said on its own.
"""
import pickle
from pathlib import Path

import numpy as np

DIR = Path(__file__).resolve().parent / "models" / "openwakeword"
MODEL = DIR / "wake_classifier.pkl"
RATE, WINDOW = 16000, 32000          # 2 s


def trim(x: np.ndarray, level=0.01, pad=800):
    loud = np.flatnonzero(np.abs(x) > max(level, 0.08 * float(np.abs(x).max(initial=0))))
    return x[max(0, loud[0] - pad):loud[-1] + pad] if loud.size else x[:0]


def window(x: np.ndarray, offset=None):
    """The segment's sound inside exactly 2 s (centred, or at `offset`), or None if it is empty or too long."""
    s = trim(x)
    if not 0 < len(s) <= WINDOW:
        return None
    out = np.zeros(WINDOW, np.float32)
    at = (WINDOW - len(s)) // 2 if offset is None else int(offset * (WINDOW - len(s)))
    out[at:at + len(s)] = s
    return out


class Features:
    def __init__(self):
        from openwakeword.utils import AudioFeatures
        self.f = AudioFeatures(melspec_model_path=str(DIR / "melspectrogram.onnx"),
                               embedding_model_path=str(DIR / "embedding_model.onnx"), inference_framework="onnx")

    def __call__(self, windows):
        pcm = (np.clip(np.stack(windows), -1, 1) * 32767).astype(np.int16)
        return self.f.embed_clips(pcm, batch_size=64).reshape(len(windows), -1)


class Detector:
    def __init__(self, path=MODEL, features=None):
        with open(path, "rb") as f:                 # our own file, made by train_wakeword.py on this computer
            d = pickle.load(f)
        self.word, self.clf, self.threshold = d["word"], d["clf"], d["threshold"]
        self.features = features or Features()

    def score(self, audio: np.ndarray) -> float:
        w = window(audio)
        return 0.0 if w is None else float(self.clf.predict_proba(self.features([w]))[0, 1])

    def __call__(self, audio: np.ndarray) -> bool:
        return self.score(audio) >= self.threshold
