"""Baseline: how many NATIVE-speaker words would each marking rule flag? (specificity check only)"""
import os, sqlite3, json, numpy as np, soundfile as sf
os.environ["HF_HUB_OFFLINE"] = "1"
import loop, pron

rows = sqlite3.connect("audio_samples.db").execute("select clip_path from clips where language='en'").fetchall()
stt = loop.AudenSTT(); sc = pron.PronScorer()
allw = []
for (p,) in rows:
    a, sr = sf.read(p, dtype="float32"); a = a if a.ndim == 1 else a[:, 0]
    txt = stt.transcribe(a)
    allw += sc.word_scores(a, txt)
la = np.array([w["lp_audio"] for w in allw]); g = np.array([w["gain"] for w in allw])
print("clips:", len(rows), "words:", len(allw))
for q in (1, 2, 5, 10, 20): print("p%-2d lp_audio %.2f  gain %.2f" % (q, np.percentile(la, q), np.percentile(g, q)))
json.dump({"lp_audio": la.tolist(), "gain": g.tolist(), "words": [w["word"] for w in allw]}, open("calib_native.json", "w"))
def rate(low_la, low_g, soft_la, soft_g):
    low = (la < low_la) | (g < low_g); soft = ((la < soft_la) | (g < soft_g)) & ~low
    return low.mean() * 100, soft.mean() * 100
print("flag rate on native speech (%low, %soft):")
for name, th in {"old placeholders": (-2.0, -1.0, -0.7, 0.0), "proposed": (-3.5, -2.0, -1.5, -0.5), "stricter": (-5.0, -3.0, -2.5, -1.0)}.items():
    print("  %-17s low %.1f%%  soft %.1f%%" % ((name,) + rate(*th)))
