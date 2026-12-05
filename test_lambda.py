import os, numpy as np, torch, torchaudio
os.environ["HF_HUB_OFFLINE"] = "1"
import loop, pron

tts = loop.SherpaTTS(); sc = pron.PronScorer()
def say(word, lang="en"):
    wav, sr = tts.synth(word, lang)
    return torchaudio.functional.resample(torch.from_numpy(wav), sr, 16000).numpy()

LAMS = [0.0, 0.25, 0.5, 0.75, 1.0]
rows = {l: {"right": [], "wrong": [], "vi": []} for l in LAMS}
for tgt, conf in pron.DRILL_WORDS.items():
    audios = {"right": [say(tgt)], "wrong": [say(c) for c in conf], "vi": [say(tgt, "vi")]}
    for kind, auds in audios.items():
        for a in auds:
            r = sc.drill(a, tgt, lam=0.0)  # get lp_audio / lp_prior once
            la = np.array([c["lp_audio"] for c in r["candidates"]]); lp = np.array([c["lp_prior"] for c in r["candidates"]])
            for l in LAMS:
                e = np.exp((la - l * lp) - (la - l * lp).max()); rows[l][kind].append(float((e / e.sum())[0]))
print("lam | mean P(target): en-correct  en-said-lookalike  vi-voice-reading-target | acc@0.5: correct  lookalike-rejected")
for l in LAMS:
    R, W, V = (np.array(rows[l][k]) for k in ("right", "wrong", "vi"))
    print("%.2f |  %.2f  %.2f  %.2f | %d/%d  %d/%d" % (l, R.mean(), W.mean(), V.mean(), (R >= .5).sum(), len(R), (W < .5).sum(), len(W)))
print("\nper-word vi-voice (accented proxy) P(target) at lam=0.5:", {t: round(v, 2) for t, v in zip(pron.DRILL_WORDS, rows[0.5]["vi"])})
