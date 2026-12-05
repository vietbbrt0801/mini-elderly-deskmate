import time, numpy as np, soundfile as sf, sherpa_onnx as so
from pathlib import Path
M = Path("tts_models")
def load(lang, name):
    d = M/lang/name
    cfg = so.OfflineTtsConfig(model=so.OfflineTtsModelConfig(
        vits=so.OfflineTtsVitsModelConfig(model=str(d/f"{name[len('vits-piper-'):]}.onnx"),
            tokens=str(d/"tokens.txt"), data_dir=str(d/"espeak-ng-data")),
        num_threads=2, provider="cpu"))
    return so.OfflineTts(cfg)
for lang,name,text in [("en","vits-piper-en_US-lessac-medium","Hello! What is your name? Can you say apple?"),
                       ("vi","vits-piper-vi_VN-vais1000-medium","Xin chào! Hôm nay con muốn học gì nào?")]:
    t=time.time(); tts=load(lang,name); t1=time.time()
    a=tts.generate(text, sid=0, speed=1.0)
    s=np.asarray(a.samples,dtype=np.float32)
    print("DEBUG", type(a), len(s), a.sample_rate, getattr(a, "num_samples", None))
    sf.write(f"tts_{lang}.wav", s, int(a.sample_rate))
    print(lang, "load %.1fs gen %.1fs"%(t1-t,time.time()-t1), "dur %.1fs"%(len(s)/a.sample_rate), "sr", a.sample_rate, "peak %.2f"%abs(s).max())
