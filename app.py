"""Local web demo: browser mic -> Auden STT -> reply -> sherpa-onnx TTS -> browser speaker.

Run:  ./env312/bin/python app.py     then open http://localhost:8000
Everything runs on this computer. Audio is processed in memory and not saved.
"""
import base64
import io
import os
import re
import threading
import time
from pathlib import Path

os.environ.setdefault("HF_HUB_OFFLINE", "1")  # model is already cached locally

import numpy as np
import soundfile as sf
import uvicorn
from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, Response

import loop  # reuses AudenSTT, SherpaTTS, Brain, guess_lang from the CLI demo

ROOT = Path(__file__).parent
SR = 16000

print("Loading Auden STT and sherpa-onnx voices (a few seconds)...", flush=True)
stt = loop.AudenSTT()
tts = loop.SherpaTTS()
brain = loop.make_brain()  # claude (demo) | smollm (local) | echo - see brain.py
lock = threading.Lock()  # one turn at a time; models are not thread-safe

try:  # experimental pronunciation scoring (needs openai/whisper-small in the HF cache)
    import pron
    scorer = pron.PronScorer()
except Exception as exc:  # keep the demo usable without it
    pron, scorer = None, None
    print("Pronunciation scorer unavailable:", exc, flush=True)
print("Ready. Reply brain:", brain.name, "| pronunciation scorer:", "on" if scorer else "off", flush=True)

app = FastAPI(title="Robot tutor local demo")


def render_reply(text: str) -> tuple[np.ndarray, int]:
    pieces, rate = [], 22050
    for sent in re.split(r"(?<=[.!?。])\s+", text):
        if sent.strip():
            wav, rate = tts.synth(sent, loop.guess_lang(sent))
            pieces += [wav, np.zeros(int(rate * 0.15), np.float32)]
    return (np.concatenate(pieces) if pieces else np.zeros(1, np.float32)), rate


def wav_b64(wav: np.ndarray, rate: int) -> str:
    buf = io.BytesIO()
    sf.write(buf, wav, rate, format="WAV", subtype="PCM_16")
    return base64.b64encode(buf.getvalue()).decode()


def mark_level(w: dict) -> str:
    """Marking rule. Thresholds were chosen so that ~4% ("low") and ~5% ("soft") of words from
    40 native-speaker clips get flagged (calibrate_marks.py). That controls false alarms only;
    how many real mispronunciations it catches is UNKNOWN until checked against teacher ratings.
    lp_audio = how likely the word is given the sound; gain = sound evidence beyond the language guess."""
    if w["lp_audio"] < -3.5 or w["gain"] < -2.0:
        return "low"
    if w["lp_audio"] < -1.5 or w["gain"] < -0.5:
        return "soft"
    return "ok"


def process(body: bytes, pron_on: bool = False) -> dict:
    audio = np.frombuffer(body, dtype=np.int16).astype(np.float32) / 32768.0
    if len(audio) < SR * 0.3:
        return {"error": "Too short - hold the button a little longer."}
    with lock:
        t0 = time.time()
        text = stt.transcribe(audio)
        stt_s = time.time() - t0
        if not text:
            return {"transcript": "", "note": "I could not hear any words."}
        lang = loop.guess_lang(text)
        words, pron_s = None, None
        if pron_on and scorer and lang == "en":  # scorer is English-only for now
            t2 = time.time()
            words = [{**w, "level": mark_level(w)} for w in scorer.word_scores(audio, text)]
            pron_s = round(time.time() - t2, 2)
        reply = brain.reply(text, lang)
        t1 = time.time()
        wav, rate = render_reply(reply)
        tts_s = time.time() - t1
    return {
        "transcript": text, "lang": lang, "reply": reply, "audio": wav_b64(wav, rate),
        "audio_seconds": round(len(audio) / SR, 1),
        "stt_s": round(stt_s, 2), "tts_s": round(tts_s, 2),
        "words": words, "pron_s": pron_s,
    }


def drill_process(body: bytes, target: str) -> dict:
    target = target.lower().strip()
    if scorer is None:
        return {"error": "Pronunciation scorer is not available on this server."}
    if target not in pron.DRILL_WORDS:
        return {"error": f"Unknown drill word: {target}"}
    audio = np.frombuffer(body, dtype=np.int16).astype(np.float32) / 32768.0
    if len(audio) < SR * 0.2:
        return {"error": "Too short - say the word after clicking the mic."}
    with lock:
        heard = stt.transcribe(audio)
        res = scorer.drill(audio, target)
        verdict = pron.verdict(res["p_corrected"])
        say_text = {"good": f"Great! {target}.", "close": f"Close! Listen. {target}. Try again.",
                    "try_again": f"Let's try again. Listen. {target}."}[verdict]
        wav, rate = render_reply(say_text)
    heard_words = re.findall(r"[a-z']+", heard.lower())
    return {
        "target": target, "heard": heard, "stt_match": target in heard_words,
        "verdict": verdict, "p_corrected": res["p_corrected"], "p_raw": res["p_raw"],
        "candidates": res["candidates"], "message": say_text, "audio": wav_b64(wav, rate),
    }


@app.get("/")
def index():
    return FileResponse(ROOT / "web" / "index.html")


@app.get("/api/status")
def status():
    return {"mode": brain.kind, "label": brain.name}


@app.post("/api/turn")
async def turn(request: Request, pron: int = 0):  # ?pron=1 adds experimental word marking
    return await run_in_threadpool(process, await request.body(), bool(pron))


@app.get("/api/drill/words")
def drill_words():
    return {"enabled": scorer is not None, "words": list(pron.DRILL_WORDS) if scorer else []}


@app.post("/api/drill")
async def drill(request: Request, target: str):
    return await run_in_threadpool(drill_process, await request.body(), target)


@app.get("/api/say")
def say_word(text: str):
    text = text[:80]
    with lock:
        wav, rate = tts.synth(text, loop.guess_lang(text))
    buf = io.BytesIO()
    sf.write(buf, wav, rate, format="WAV", subtype="PCM_16")
    return Response(buf.getvalue(), media_type="audio/wav")


@app.post("/api/reset")
def reset():
    brain.reset()
    return {"ok": True}


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=8000, log_level="warning")
