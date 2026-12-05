"""Closed loop: microphone -> Auden speech-to-text -> reply -> sherpa-onnx text-to-speech.

Run with the Python 3.12 env (Auden needs numpy<2):
    ./env312/bin/python loop.py                      # live mic, Ctrl+C to quit
    ./env312/bin/python loop.py --file clips/x.wav   # test on a 16 kHz wav
Options:
    --no-speak     print only, no audio out
    --save out.wav save the spoken reply instead of (also) playing it

Speech-to-text : Auden TTA (AudenAI/auden-tta-m10), CPU.
Text-to-speech : sherpa-onnx library (offline) running Piper voices: English en_US-lessac-medium,
                 Vietnamese vi_VN-vais1000-medium, model folders in ./tts_models.
Reply brain    : Claude tutor if ANTHROPIC_API_KEY is set, else echo.
Language       : Auden's transcribe call returns text only, so the language of
                 the child's speech is guessed from Vietnamese diacritics.
"""
import argparse
import os
import re
import sys
import time
from pathlib import Path

import numpy as np
import sounddevice as sd
import torch

from brain import make_brain  # reply backends: claude (demo) | smollm (local) | echo

ROOT = Path(__file__).parent
SR = 16000
BLOCK = int(SR * 0.03)  # 30 ms
END_SILENCE_S = 1.5  # quiet time that ends a turn (slower speakers pause longer)
TTS_DIRS = {
    "en": ROOT / "tts_models" / "en" / "vits-piper-en_US-lessac-medium",
    "vi": ROOT / "tts_models" / "vi" / "vits-piper-vi_VN-vais1000-medium",
}
VI_CHARS = re.compile(
    r"[ăâđêôơưàáạảãằắặẳẵầấậẩẫèéẹẻẽềếệểễìíịỉĩòóọỏõồốộổỗờớợởỡùúụủũừứựửữỳýỵỷỹ]", re.I
)

def guess_lang(text: str) -> str:
    return "vi" if VI_CHARS.search(text) else "en"


def record_utterance(max_s=15, wait_s=10):
    """Record from the mic until the speaker pauses. float32 mono 16 kHz."""
    chunks, speaking, silent_blocks = [], False, 0
    start = time.time()
    with sd.InputStream(samplerate=SR, channels=1, dtype="float32", blocksize=BLOCK) as stream:
        floor = np.median([np.sqrt(np.mean(stream.read(BLOCK)[0] ** 2)) for _ in range(15)])
        thresh = max(0.015, floor * 3)
        print("🎤 listening...", flush=True)
        while True:
            block = stream.read(BLOCK)[0][:, 0]
            rms = float(np.sqrt(np.mean(block**2)))
            if rms > thresh:
                speaking, silent_blocks = True, 0
            elif speaking:
                silent_blocks += 1
            if speaking:
                chunks.append(block)
            if speaking and silent_blocks * BLOCK / SR >= END_SILENCE_S:
                break
            if speaking and time.time() - start > max_s:
                break
            if not speaking and time.time() - start > wait_s:
                return None
    return np.concatenate(chunks) if chunks else None


def load_wav(path):
    import soundfile as sf
    audio, sr = sf.read(path, dtype="float32")
    assert sr == SR, f"expected 16 kHz wav, got {sr}"
    return audio if audio.ndim == 1 else audio[:, 0]


class AudenSTT:
    def __init__(self):
        from auden.auto.auto_model import AutoModel
        self.model = AutoModel.from_pretrained("AudenAI/auden-tta-m10").to("cpu")
        self.model.eval()

    def transcribe(self, audio: np.ndarray) -> str:
        with torch.no_grad():
            out = self.model.generate(
                [torch.from_numpy(audio.astype(np.float32))],
                task="transcribe", blank_penalty=0.0, return_timestamps=False,
            )
        return out["hypotheses"][0].strip()


class SherpaTTS:
    """Offline TTS via the sherpa-onnx library running Piper (VITS) voices."""

    def __init__(self):
        import sherpa_onnx as so
        self.voices = {}
        for lang, d in TTS_DIRS.items():
            onnx = next(d.glob("*.onnx"))
            cfg = so.OfflineTtsConfig(
                model=so.OfflineTtsModelConfig(
                    vits=so.OfflineTtsVitsModelConfig(
                        model=str(onnx), tokens=str(d / "tokens.txt"),
                        data_dir=str(d / "espeak-ng-data"),
                    ),
                    num_threads=2, provider="cpu",
                )
            )
            self.voices[lang] = so.OfflineTts(cfg)

    def synth(self, text: str, lang: str):
        audio = self.voices[lang].generate(text, sid=0, speed=0.95)  # slightly slow for kids
        wav = np.asarray(audio.samples, dtype=np.float32)
        return (wav if len(wav) else np.zeros(1, np.float32)), int(audio.sample_rate or 22050)

    def speak(self, text: str, play=True, save=None):
        """Say each sentence with the voice matching its language."""
        pieces, rate = [], 22050
        for sent in re.split(r"(?<=[.!?。])\s+", text):
            if sent.strip():
                wav, rate = self.synth(sent, guess_lang(sent))
                pieces.append(wav)
                pieces.append(np.zeros(int(rate * 0.15), np.float32))
                if play:
                    sd.play(wav, rate)
                    sd.wait()
        if save and pieces:
            import soundfile as sf
            sf.write(save, np.concatenate(pieces), rate)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--file")
    ap.add_argument("--no-speak", action="store_true")
    ap.add_argument("--save")
    args = ap.parse_args()

    print("Loading Auden STT and sherpa-onnx voices...", flush=True)
    stt, tts, brain = AudenSTT(), SherpaTTS(), make_brain()
    print("Reply brain:", brain.name)

    while True:
        audio = load_wav(args.file) if args.file else record_utterance()
        if audio is None or len(audio) < SR * 0.3:
            print("(nothing heard)")
            if args.file:
                break
            continue
        t0 = time.time()
        text = stt.transcribe(audio)
        lang = guess_lang(text)
        print(f"[{lang}] You: {text}   (stt {time.time() - t0:.1f}s for {len(audio) / SR:.0f}s audio)")
        if text:
            answer = brain.reply(text, lang)
            print(f"Bot: {answer}")
            t1 = time.time()
            tts.speak(answer, play=not args.no_speak, save=args.save)
            print(f"(tts {time.time() - t1:.1f}s)")
        if args.file:
            break


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit(0)
