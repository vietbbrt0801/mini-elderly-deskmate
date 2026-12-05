"""Gemini Live: the robot's replies as speech, made by one Google "native audio" model from the person's own audio.

One websocket session stays open for the length of a conversation (so the model remembers earlier turns) and is closed when
the conversation ends. Our own voice detector decides where a request starts and stops (the server's detector is switched
off), so we send: activityStart, the request's audio, activityEnd, and read back audio (24 kHz) until the turn is complete.

What leaves this computer: the audio of what the person says after the wake phrase (never the wake phrase's idle listening),
and the text of what the robot should open with. Google bills audio at 25 tokens a second in and out. The key comes from the
environment or from .env; it is never printed or logged.
"""
import asyncio
import base64
import json
import os
import threading
from dataclasses import dataclass
from pathlib import Path

import numpy as np

URL = "wss://generativelanguage.googleapis.com/ws/google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContent"
CHUNK_S = 0.1


@dataclass
class Reply:
    pcm: bytes = b""            # 16-bit mono little-endian
    rate: int = 24000
    heard: str = ""             # what the model understood the person said (for the log only)
    said: str = ""              # what it said, as text (for the log only)


def load_key(env=None, dotenv=None):
    """GEMINI_API_KEY from the environment, else from .env (read here, in memory; never printed)."""
    env = os.environ if env is None else env
    if env.get("GEMINI_API_KEY"):
        return env["GEMINI_API_KEY"].strip()
    path = Path(dotenv) if dotenv else Path(__file__).resolve().parents[1] / ".env"
    try:
        for line in path.read_text().splitlines():
            if line.startswith("GEMINI_API_KEY="):
                return line.split("=", 1)[1].strip().strip("\"'")
    except OSError:
        pass
    return ""


def to_pcm16(audio: np.ndarray) -> bytes:
    return (np.clip(audio, -1, 1) * 32767).astype("<i2").tobytes()


class GeminiLive:
    def __init__(self, key, model, system, voice="Kore", log=print, connect=None, timeout=45):
        self.key, self.model, self.system, self.voice, self.log, self.timeout = key, model, system, voice, log, timeout
        self._connect = connect or self._real_connect
        self._loop = None
        self._ws = None
        self._lock = threading.Lock()          # one request at a time

    # ---- plumbing: an event loop on its own thread, called from ordinary code ----
    def _run(self, coro):
        if self._loop is None:
            self._loop = asyncio.new_event_loop()
            threading.Thread(target=self._loop.run_forever, daemon=True).start()
        return asyncio.run_coroutine_threadsafe(coro, self._loop).result(self.timeout)

    async def _real_connect(self):
        import ssl
        import websockets
        ctx = ssl.create_default_context()
        try:
            import certifi
            ctx.load_verify_locations(certifi.where())
        except ImportError:                    # python.org builds ship no certificates: use the system's list
            if os.path.exists("/etc/ssl/cert.pem"):
                ctx.load_verify_locations("/etc/ssl/cert.pem")
        return await websockets.connect(f"{URL}?key={self.key}", max_size=None, open_timeout=15, ssl=ctx)

    def _setup(self):
        return {"setup": {
            "model": f"models/{self.model}",
            "generationConfig": {"responseModalities": ["AUDIO"],
                                 "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": self.voice}}}},
            "systemInstruction": {"parts": [{"text": self.system}]},
            "realtimeInputConfig": {"automaticActivityDetection": {"disabled": True}},
            "inputAudioTranscription": {}, "outputAudioTranscription": {}}}

    async def _open(self):
        if self._ws is not None:
            return
        ws = await self._connect()
        await ws.send(json.dumps(self._setup()))
        while True:
            m = _decode(await ws.recv())
            if "setupComplete" in m:
                break
            if "error" in m:
                raise RuntimeError(f"Gemini refused the session: {m['error']}")
        self._ws = ws

    async def _collect(self):
        reply, heard, said, rate = bytearray(), [], [], 24000
        while True:
            m = _decode(await self._ws.recv())
            if "error" in m:
                raise RuntimeError(f"Gemini error: {m['error']}")
            sc = m.get("serverContent")
            if not sc:
                continue
            for p in (sc.get("modelTurn") or {}).get("parts", []):
                d = p.get("inlineData")
                if d and d.get("data"):
                    reply += base64.b64decode(d["data"])
                    if "rate=" in d.get("mimeType", ""):
                        rate = int(d["mimeType"].split("rate=")[1].split(";")[0])
            heard.append((sc.get("inputTranscription") or {}).get("text", ""))
            said.append((sc.get("outputTranscription") or {}).get("text", ""))
            if sc.get("turnComplete"):
                return Reply(bytes(reply), rate, "".join(heard).strip(), "".join(said).strip())

    async def _ask_audio(self, pcm: bytes):
        await self._open()
        send = lambda o: self._ws.send(json.dumps(o))
        await send({"realtimeInput": {"activityStart": {}}})
        step = int(16000 * CHUNK_S) * 2
        for i in range(0, len(pcm), step):
            await send({"realtimeInput": {"audio": {"data": base64.b64encode(pcm[i:i + step]).decode(),
                                                    "mimeType": "audio/pcm;rate=16000"}}})
        await send({"realtimeInput": {"activityEnd": {}}})
        return await self._collect()

    async def _ask_text(self, text: str):
        await self._open()
        await self._ws.send(json.dumps({"clientContent": {"turns": [{"role": "user", "parts": [{"text": text}]}],
                                                          "turnComplete": True}}))
        return await self._collect()

    async def _close(self):
        ws, self._ws = self._ws, None
        if ws is not None:
            try:
                await ws.close()
            except Exception:
                pass

    # ---- what the voice loop calls ----
    def ask_audio(self, audio: np.ndarray) -> Reply:
        """The person's request as 16 kHz float audio -> the spoken answer. Raises on any failure (the session is dropped,
        so the next call starts a fresh one)."""
        return self._guard(self._ask_audio(to_pcm16(audio)))

    def ask_text(self, text: str) -> Reply:
        return self._guard(self._ask_text(text))

    def _guard(self, coro):
        with self._lock:
            try:
                r = self._run(coro)
            except BaseException:
                self.close()
                raise
            if not r.pcm:
                self.close()
                raise RuntimeError("Gemini answered with no audio")
            return r

    def close(self):
        if self._loop is not None and self._ws is not None:
            try:
                self._run(self._close())
            except Exception:
                self._ws = None

    def forget(self):
        """The conversation is over: closing the session is what makes the model forget it."""
        self.close()


def _decode(raw):
    return json.loads(raw.decode() if isinstance(raw, (bytes, bytearray)) else raw)
