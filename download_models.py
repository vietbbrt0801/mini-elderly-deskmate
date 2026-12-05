"""Download every model the demo needs. Run once on a new machine:
    ./env312/bin/python download_models.py

* Auden TTA (speech-to-text) and Whisper-small (pronunciation scorer) go to the Hugging Face cache.
* Piper voices (via sherpa-onnx) are unpacked into ./tts_models/<lang>/.
Plain HTTPS is used for Hugging Face because its Xet CDN transfer failed on the network used
during development; remove HF_HUB_DISABLE_XET below if yours works fine.
"""
import os
import tarfile
import urllib.request
from pathlib import Path

os.environ.setdefault("HF_HUB_DISABLE_XET", "1")
os.environ.setdefault("HF_HUB_DOWNLOAD_TIMEOUT", "120")
os.environ.pop("HF_HUB_OFFLINE", None)  # app.py sets it; downloading needs the network

ROOT = Path(__file__).parent
VOICES = {
    "en": "vits-piper-en_US-lessac-medium",
    "vi": "vits-piper-vi_VN-vais1000-medium",
}
BASE = "https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models"


def hf_models():
    from auden.auto.auto_model import AutoModel
    from transformers import WhisperForConditionalGeneration, WhisperProcessor

    print("Auden TTA ...", flush=True)
    AutoModel.from_pretrained("AudenAI/auden-tta-m10")
    print("Whisper-small ...", flush=True)
    WhisperProcessor.from_pretrained("openai/whisper-small")
    WhisperForConditionalGeneration.from_pretrained("openai/whisper-small")


def voices():
    for lang, name in VOICES.items():
        dest = ROOT / "tts_models" / lang
        if (dest / name).exists():
            print(f"voice {lang}: already present", flush=True)
            continue
        dest.mkdir(parents=True, exist_ok=True)
        archive = dest / f"{name}.tar.bz2"
        print(f"voice {lang}: downloading {name} (~67 MB) ...", flush=True)
        urllib.request.urlretrieve(f"{BASE}/{name}.tar.bz2", archive)
        with tarfile.open(archive, "r:bz2") as tar:
            tar.extractall(dest, filter="data")  # each archive goes into its own folder
        archive.unlink()


if __name__ == "__main__":
    voices()
    hf_models()
    print("All models ready.")
