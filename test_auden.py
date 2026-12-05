import time, sys, torch, numpy as np, soundfile as sf
from auden.auto.auto_model import AutoModel
t=time.time()
model = AutoModel.from_pretrained("AudenAI/auden-tta-m10").to("cpu"); model.eval()
print("loaded in %.1fs"%(time.time()-t), flush=True)
for p in sys.argv[1:]:
    a, sr = sf.read(p, dtype="float32"); a = a if a.ndim==1 else a[:,0]
    assert sr==16000
    t=time.time()
    with torch.no_grad():
        out = model.generate([torch.from_numpy(a)], task="transcribe", blank_penalty=0.0, return_timestamps=False)
    print(p, "->", out["hypotheses"], "(%.1fs for %.0fs audio)"%(time.time()-t, len(a)/sr), flush=True)
