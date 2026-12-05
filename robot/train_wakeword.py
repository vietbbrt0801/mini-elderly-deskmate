#!/usr/bin/env python3
"""Record your voice and train the wake phrase detector (oww.py).

    env_reachy/bin/python robot/train_wakeword.py --robot     (the robot's microphone: what the loop will hear)
    env_reachy/bin/python robot/train_wakeword.py             (this Mac's microphone, for the simulator)

You say the phrase 30 times, then talk about other things for 2 minutes. The audio stays in memory only: nothing but
the small trained classifier is saved. Stop the voice loop first so it does not answer you meanwhile.
"""
import pickle
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import config  # noqa: E402
import oww  # noqa: E402
import voice_loop as vl  # noqa: E402
from listen_loop import FRAME  # noqa: E402
from mac_audio import MacMic  # noqa: E402

POSITIVES, TALK_S = 30, 120


def segments(frames, detect, silence_s=0.6):
    """Cut a stream into speech segments the same way the listening loop does."""
    buf, quiet, run, on = [], 0.0, 0, False
    for f in frames:
        speech = detect(f)
        if not on:
            run, buf = (run + 1, buf + [f]) if speech else (0, [])
            on, quiet = run >= 3, 0.0
            continue
        buf.append(f)
        quiet = 0.0 if speech else quiet + FRAME / 16000
        if quiet >= silence_s or len(buf) * FRAME > 16000 * 6:
            yield np.concatenate(buf)
            buf, run, on = [], 0, False


def augment(clip, rng, copies):
    out = []
    for _ in range(copies):
        x = clip * rng.uniform(0.4, 1.6) + rng.normal(0, rng.uniform(0.0005, 0.006), len(clip)).astype(np.float32)
        out.append(x.astype(np.float32))
    return out


def train(positives, negatives, features, rng):
    """positives/negatives: raw clips. Returns (classifier, threshold, caught, false) measured on held-out clips."""
    from sklearn.linear_model import LogisticRegression
    from sklearn.model_selection import StratifiedKFold

    clips = [(c, 1) for c in positives] + [(c, 0) for c in negatives]
    y = np.array([label for _, label in clips])

    def build(index, copies):
        X, t = [], []
        for i in index:
            clip, label = clips[i]
            for a in [clip] + augment(clip, rng, copies if label else 2):
                w = oww.window(a, offset=rng.uniform(0.1, 0.9))
                if w is not None:
                    X.append(w), t.append(label)
        return features(X), np.array(t)

    def fit(index):
        return LogisticRegression(C=0.1, max_iter=3000, class_weight="balanced").fit(*build(index, 8))

    scores = np.zeros(len(clips))
    for tr, te in StratifiedKFold(5, shuffle=True, random_state=0).split(clips, y):
        clf = fit(tr)
        for i in te:
            w = oww.window(clips[i][0])
            scores[i] = 0.0 if w is None else clf.predict_proba(features([w]))[0, 1]
    # the lowest threshold that lets at most 1 in 100 other segments through, never below 0.5
    threshold = max(0.5, float(np.quantile(scores[y == 0], 0.99)) + 0.02)
    threshold = min(threshold, 0.95)
    return fit(range(len(clips))), threshold, float((scores[y == 1] >= threshold).mean()), int((scores[y == 0] >= threshold).sum())


def main():
    print("loading...", flush=True)
    _, vad, tts = vl.load_models()
    detect = vl.Detector(vad)
    rng = np.random.default_rng(0)
    word = config.WAKE_WORD
    mic = vl.RobotMic(config.ROBOT_HOST) if "--robot" in sys.argv else MacMic()
    stream = segments(mic.frames(), detect)
    positives = []
    print(f"\nSay \"{word}\" {POSITIVES} times, one at a time, pausing in between. Vary: near, far, soft, loud, fast, slow.")
    while len(positives) < POSITIVES:
        s = next(stream)
        if oww.window(s) is None:
            print("  (too long or empty, not counted)", flush=True)
            continue
        positives.append(s)
        print(f"  got {len(positives)}/{POSITIVES}", flush=True)
    print(f"\nNow talk normally for {TALK_S} seconds about anything, in short sentences with pauses. Do NOT say \"{word}\".\n"
          "Include look-alikes such as \"con chuột\", \"bạch tuộc\", \"một bảy\".", flush=True)
    negatives, frames_seen = [], 0

    def timed():
        nonlocal frames_seen
        for f in mic.frames():
            frames_seen += 1
            if frames_seen * FRAME > TALK_S * 16000:
                return
            yield f

    detect.reset()
    for s in segments(timed(), detect, silence_s=0.35):
        for i in range(0, len(s), oww.WINDOW // 2):          # long sentences: overlapping 1.5 s pieces
            negatives.append(s[i:i + 24000])
        print(f"  {frames_seen * FRAME // 16000} s", flush=True)
    mic.stop()
    # some computer-voice phrases as extra things to ignore
    sp = vl.RobotSpeaker(tts, "unused")
    for text in ["con chuột", "bạch tuộc", "một bảy", "xin chào", "hôm nay trời đẹp", "uống thuốc chưa", "chuột", "bạch",
                 "một bệnh", "chuối chín", "tạm biệt", "mấy giờ rồi"]:
        wav, _ = sp.synth(text)
        x = np.frombuffer(wav[44:], "<i2").astype(np.float32) / 32768.0
        negatives.append(np.interp(np.arange(0, len(x), 22050 / 16000), np.arange(len(x)), x).astype(np.float32))
    print(f"\ntraining on {len(positives)} phrases and {len(negatives)} other pieces...", flush=True)
    clf, threshold, caught, false = train(positives, negatives, oww.Features(), rng)
    with open(oww.MODEL, "wb") as f:
        pickle.dump({"word": word, "clf": clf, "threshold": threshold}, f)
    print(f"saved. In cross-checking it caught {caught:.0%} of your phrases and wrongly fired on {false} of "
          f"{len(negatives)} other pieces (threshold {threshold:.2f}). Real use may be worse. Your audio was not saved.")


if __name__ == "__main__":
    main()
