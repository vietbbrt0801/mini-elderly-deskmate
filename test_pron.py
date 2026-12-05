import os, time, numpy as np, torch, torchaudio
os.environ["HF_HUB_OFFLINE"] = "1"
import loop, pron

tts = loop.SherpaTTS()
def say(word):
    wav, sr = tts.synth(word, "en")
    return torchaudio.functional.resample(torch.from_numpy(wav), sr, 16000).numpy()

t0 = time.time(); sc = pron.PronScorer(); print("scorer load %.1fs" % (time.time() - t0))

print("\n=== A. minimal pairs (synthetic voice): P(target) when audio says target vs a look-alike ===")
right_raw, right_cor, wrong_raw, wrong_cor, wins = [], [], [], [], 0
t0 = time.time(); n = 0
for tgt, conf in pron.DRILL_WORDS.items():
    a = say(tgt)
    r = sc.drill(a, tgt); n += 1
    right_raw.append(r["p_raw"]); right_cor.append(r["p_corrected"])
    for c in conf:
        r2 = sc.drill(say(c), tgt); n += 1
        wrong_raw.append(r2["p_raw"]); wrong_cor.append(r2["p_corrected"])
    print("%-6s correct: raw %.2f corr %.2f | said look-alikes -> corr %s" % (
        tgt, r["p_raw"], r["p_corrected"],
        " ".join("%s:%.2f" % (c, x) for c, x in zip(conf, wrong_cor[-len(conf):]))))
print("mean P(target) correct: raw %.2f corrected %.2f" % (np.mean(right_raw), np.mean(right_cor)))
print("mean P(target) wrong  : raw %.2f corrected %.2f" % (np.mean(wrong_raw), np.mean(wrong_cor)))
thr = 0.5
print("separation at 0.5: correct>=0.5: raw %d/%d corr %d/%d | wrong<0.5: raw %d/%d corr %d/%d" % (
    sum(x >= thr for x in right_raw), len(right_raw), sum(x >= thr for x in right_cor), len(right_cor),
    sum(x < thr for x in wrong_raw), len(wrong_raw), sum(x < thr for x in wrong_cor), len(wrong_cor)))
print("avg %.2fs per drill call" % ((time.time() - t0) / n))

print("\n=== B. language-model bias: audio says 'tea', text claims 'coffee' ===")
a = say("I drink a cup of tea")
for text in ("I drink a cup of tea", "I drink a cup of coffee"):
    ws = sc.word_scores(a, text)
    print(text, "->", " ".join("%s[lp %.1f prior %.1f gain %+.1f]" % (w["word"], w["lp_audio"], w["lp_prior"], w["gain"]) for w in ws[-2:]))
