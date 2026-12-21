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
import time
from dataclasses import dataclass
from pathlib import Path

import numpy as np

URL = "wss://generativelanguage.googleapis.com/ws/google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContent"
CHUNK_S = 0.1
GENERATED_S = 3.0      # after "generationComplete" the turn's end can lag by the length of a long answer: wait this long, then finish
SILENT_S = 12          # no message at all for this long while an answer is due: give up on this session
NO_WAIT = {"go_to_sleep", "set_timer", "cancel_timer", "list_timers", "alert_family", "send_to_family", "save_profile", "play_emotion", "dance", "remember_item"}     # no "please wait" before these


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


def clock(now=None) -> str:
    """The time where the robot is, told to the model with every request."""
    now = now or time.localtime()
    h = now.tm_hour
    part = "khuya" if h < 4 or h >= 22 else "sáng" if h < 11 else "trưa" if h < 13 else "chiều" if h < 18 else "tối"
    day = ("thứ Hai", "thứ Ba", "thứ Tư", "thứ Năm", "thứ Sáu", "thứ Bảy", "Chủ nhật")[now.tm_wday]
    return (f"Giờ Việt Nam lúc này: {h} giờ {now.tm_min:02d}, buổi {part}, {day} ngày {now.tm_mday} tháng {now.tm_mon} năm {now.tm_year}. "
            "Chỉ dùng giờ này, không tự đoán; không ai hỏi thì đừng nhắc.")


class GeminiLive:
    def __init__(self, key, model, system, voice="Kore", log=print, connect=None, timeout=150,
                 tools=None, on_tool=None, context=None):
        self.tools, self.on_tool, self.context = tools or [], on_tool, context     # context(): memory text, per session
        self.key, self.model, self.system, self.voice, self.log, self.timeout = key, model, system, voice, log, timeout
        self._connect = connect or self._real_connect
        self._loop = None
        self._ws = None
        self.override = None                    # override(): the owner's own instructions, or "" for the built-in ones
        self.on_audio = None                    # on_audio(pcm, rate): gets each piece of speech as it arrives
        self.on_usage = None                    # on_usage(dict): the tokens Google counted
        self.on_command = None                  # on_command(): about to run an action and nothing has been said yet
        self.action_delay_s = 0.0               # chosen in the app: a pause before carrying out a command
        self.cancelled = threading.Event()      # someone cut in: stop collecting this reply
        self.hint = ""                          # what the robot's own Vietnamese recognizer made of the request; used once
        self.note = ""                          # what the robot had just asked, when the answer is likely to be very short
        self._lock = threading.Lock()          # one request at a time
        self._queue = self._pump = None        # the request being sent while the person is still speaking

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
        extra = self.context() if self.context else ""
        d = {"setup": {
            "model": f"models/{self.model}",
            "generationConfig": {"responseModalities": ["AUDIO"],
                                 "temperature": 0.4,          # steadier voice and wording
                                 "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": self.voice}}}},
            "systemInstruction": {"parts": [{"text": ((self.override() if self.override else "") or self.system)
                                             + ("\n\n" + extra if extra else "")}]},
            "realtimeInputConfig": {"automaticActivityDetection": {"disabled": True}},
            # without this, short requests in a regional accent were taken for Spanish, Hindi, ...
            "inputAudioTranscription": {"languageCodes": ["vi-VN"]}, "outputAudioTranscription": {}}}
        if "2.5" in self.model:              # no silent "thinking" before speaking: about half a second sooner
            d["setup"]["generationConfig"]["thinkingConfig"] = {"thinkingBudget": 0}
        if self.tools:
            d["setup"]["tools"] = [{"functionDeclarations": self.tools}]
        return d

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
        called = repeat = waited = generated = False   # repeat: it already said it, then acted; what follows says it again
        while True:
            if self.cancelled.is_set():       # the rest is not wanted; the next request opens a fresh session
                await self._close()
                return Reply(bytes(reply), rate, "".join(heard).strip(), "".join(said).strip())
            try:
                m = _decode(await asyncio.wait_for(self._ws.recv(), GENERATED_S if generated else SILENT_S))
            except asyncio.TimeoutError:
                if not generated:
                    raise
                # a long answer (a whole story) is all here, but "turnComplete" has not come: finish, and drop this session
                # so the late end of the turn cannot be read as the end of the next one
                await self._close()
                return Reply(bytes(reply), rate, "".join(heard).strip(), "".join(said).strip())
            if "error" in m:
                raise RuntimeError(f"Gemini error: {m['error']}")
            if m.get("usageMetadata") and self.on_usage:
                self.on_usage(m["usageMetadata"])
            if "toolCall" in m:
                answers = []
                names = [c.get("name") for c in m["toolCall"].get("functionCalls", [])]
                if self.on_command and not waited and any(n not in NO_WAIT for n in names):     # also when it has spoken already
                    waited = True
                    self.on_command()           # before the action: some take seconds
                if self.action_delay_s and any(n not in NO_WAIT for n in names):
                    await asyncio.sleep(self.action_delay_s)
                for c in m["toolCall"].get("functionCalls", []):
                    result = (await asyncio.to_thread(self.on_tool, c.get("name"), c.get("args") or {})
                              if self.on_tool else "not available")
                    answers.append({"id": c.get("id"), "name": c.get("name"), "response": {"result": result}})
                await self._ws.send(json.dumps({"toolResponse": {"functionResponses": answers}}))
                failed = any(str(a["response"]["result"]).startswith(("Không", "CHƯA")) for a in answers)
                # ... but after these there is something new to say: the question whether they are safe must be heard
                repeat = bool(reply) and not failed and not {"alert_family", "send_to_family", "play_emotion"} & set(names)          # a failure is news: let it be said
                called = True
                continue
            sc = m.get("serverContent")
            if not sc:
                continue
            for p in [] if repeat else (sc.get("modelTurn") or {}).get("parts", []):
                d = p.get("inlineData")
                if d and d.get("data"):
                    piece = base64.b64decode(d["data"])
                    reply += piece
                    if "rate=" in d.get("mimeType", ""):
                        rate = int(d["mimeType"].split("rate=")[1].split(";")[0])
                    if self.on_audio:
                        self.on_audio(piece, rate)
            if sc.get("generationComplete") and reply and not called:
                generated = True
            heard.append((sc.get("inputTranscription") or {}).get("text", ""))
            said.append("" if repeat else (sc.get("outputTranscription") or {}).get("text", ""))
            if sc.get("turnComplete"):
                if called and not reply:      # the turn that asked for the action; the spoken answer follows
                    called = False
                    continue
                return Reply(bytes(reply), rate, "".join(heard).strip(), "".join(said).strip())

    async def _ask_audio(self, pcm: bytes):
        await self._open()
        send = lambda o: self._ws.send(json.dumps(o))
        await send({"realtimeInput": {"activityStart": {}}})
        step = int(16000 * CHUNK_S) * 2
        for i in range(0, len(pcm), step):
            await send({"realtimeInput": {"audio": {"data": base64.b64encode(pcm[i:i + step]).decode(),
                                                    "mimeType": "audio/pcm;rate=16000"}}})
        await self._send_hint()
        await send({"realtimeInput": {"activityEnd": {}}})
        return await self._collect()

    # ---- sending while the person speaks (halves the wait for the answer) ----
    async def _send_live(self, queue):
        await self._open()
        await self._ws.send(json.dumps({"realtimeInput": {"activityStart": {}}}))
        while (pcm := await queue.get()) is not None:
            await self._ws.send(json.dumps({"realtimeInput": {"audio": {"data": base64.b64encode(pcm).decode(),
                                                                        "mimeType": "audio/pcm;rate=16000"}}}))
        await self._send_hint()
        await self._ws.send(json.dumps({"realtimeInput": {"activityEnd": {}}}))

    async def _begin(self):
        queue = asyncio.Queue()
        return queue, asyncio.ensure_future(self._send_live(queue))

    def push(self, audio: np.ndarray):
        """A piece of the request, as it is heard. Never raises: ask_streamed reports failures."""
        try:
            if self._queue is None:
                self._queue, self._pump = self._run(self._begin())
            self._loop.call_soon_threadsafe(self._queue.put_nowait, to_pcm16(audio))
        except Exception as e:
            self.log(f"[live] could not send while listening: {type(e).__name__}")

    async def _send_hint(self):
        """The model sometimes takes a short or regional request for another language; the robot's recognizer knows only Vietnamese."""
        if self.hint:
            await self._ws.send(json.dumps({"realtimeInput": {"text": f"[Máy nhận dạng tiếng Việt trên robot nghe được: \"{self.hint[:300]}\". "
                "Có thể sai vài chữ: đối chiếu với âm thanh. Đừng nhắc tới dòng này.]"}}))

        # left to itself the model tells the time of its own server: at 17:03 it said "mười giờ sáng"
        await self._ws.send(json.dumps({"realtimeInput": {"text": f"[{clock()}]"}}))
        if self.note:
            await self._ws.send(json.dumps({"realtimeInput": {"text": f"[{self.note}]"}}))

    async def _finish(self, queue, pump):
        queue.put_nowait(None)
        await pump
        return await self._collect()

    def ask_streamed(self) -> Reply:
        """The pieces given to push() were the whole request: end it and get the spoken answer."""
        queue, pump, self._queue, self._pump = self._queue, self._pump, None, None
        return self._guard(self._finish(queue, pump))

    @property
    def streaming(self) -> bool:
        return self._queue is not None

    async def _ask_text(self, text: str):
        await self._open()
        if self.note:                          # as the voice path sends it, so text checks see the same instructions
            text = f"{text}\n[{self.note}]"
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
        pump, self._queue, self._pump = self._pump, None, None
        if pump is not None and self._loop is not None:
            self._loop.call_soon_threadsafe(pump.cancel)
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
