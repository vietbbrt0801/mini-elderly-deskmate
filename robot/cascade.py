"""Three steps instead of one speech-to-speech model: hear + think with a text model (it takes the person's audio and writes
the answer), then speak with a speech model that reads exactly the written words.

Why: the cheapest live model followed instructions poorly (stock praise, made-up proverbs, kept telling a story after
"đau chân quá") and its voice drifted. A text model reasons better and is steered better; the speech model reads only
what it is given, in one fixed voice. Measured on the Mac: first words of the answer about 1.1 s, first sound of a
sentence about 1 s after its words.

Drop-in for GeminiLive: the voice loop uses the same attributes and calls (push / ask_streamed / ask_audio / ask_text /
note / hint / on_audio / on_command / forget / cancelled)."""
import base64
import io
import json
import re
import ssl
import threading
import time
import urllib.request
import wave

import numpy as np

from gemini_live import NO_WAIT, Reply, to_pcm16

API = "https://generativelanguage.googleapis.com/v1beta/models/"
HEARD = re.compile(r"^\s*[«\[\"]?\s*nghe\s*[:»\]]+\s*(.*?)\s*(?:\n|$)", re.I)
KEEP_TURNS = 24                     # turns of this conversation kept for the text model (forgotten when it ends)


def _ctx():
    ctx = ssl.create_default_context()
    try:
        import certifi
        ctx.load_verify_locations(certifi.where())
    except ImportError:
        pass
    return ctx


def _wav(pcm16: bytes, rate=16000) -> str:
    b = io.BytesIO()
    with wave.open(b, "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(rate), w.writeframes(pcm16)
    return base64.b64encode(b.getvalue()).decode()


def sentences(text: str):
    """Pieces to read one by one, so the first sound comes before the whole answer is read."""
    parts = re.split(r"(?<=[.!?…])\s+|\n+", text.strip())
    out, cur = [], ""
    for p in parts:
        cur = f"{cur} {p}".strip()
        if len(cur) >= 25:
            out.append(cur)
            cur = ""
    if cur:
        if out and len(cur) < 25:
            out[-1] += " " + cur
        else:
            out.append(cur)
    return out


class Cascade:
    def __init__(self, key, think_models, speak_model, system, voice="Kore", log=print, tools=None, on_tool=None,
                 context=None, timeout=40, post=None):
        self.key, self.think_models, self.speak_model = key, list(think_models), speak_model
        self.system, self.voice, self.log, self.tools, self.on_tool = system, voice, log, tools, on_tool
        self.context, self.timeout = context, timeout
        self.override = None                 # same as GeminiLive: a function giving other instructions, or None
        self.note, self.hint = "", ""
        self.on_audio = self.on_command = self.on_usage = None
        self.action_delay_s = 0.0
        self.cancelled = threading.Event()
        self.history = []
        self.director = None                 # director.Director: picks the mode, checks the line (docs/khung-hoi-thoai.md)
        self.last_mode = ""
        self._buf = None
        self._lock = threading.Lock()
        self._post = post or self._http
        self._ctx = _ctx()

    # ---- the same calls as GeminiLive ----
    @property
    def streaming(self) -> bool:
        return self._buf is not None

    def push(self, audio: np.ndarray):
        if self._buf is None:
            self._buf = []
        self._buf.append(to_pcm16(audio))

    def ask_streamed(self) -> Reply:
        buf, self._buf = self._buf or [], None
        return self._turn(audio=b"".join(buf))

    def ask_audio(self, audio: np.ndarray) -> Reply:
        return self._turn(audio=to_pcm16(audio))

    def ask_text(self, text: str) -> Reply:
        """An instruction from the robot itself (an opener, an apology): not the person's words, so no mode is picked."""
        return self._turn(text=text, user=False)

    def ask_said(self, text: str) -> Reply:
        """The person's words as text (checks without audio)."""
        return self._turn(text=text)

    def forget(self):
        self.history = []

    def close(self):
        self._buf = None

    # ---- the steps ----
    def _http(self, model, body, stream=False):
        url = API + model + (":streamGenerateContent?alt=sse" if stream else ":generateContent")
        req = urllib.request.Request(url, json.dumps(body).encode(), {"x-goog-api-key": self.key, "Content-Type": "application/json"})
        r = urllib.request.urlopen(req, timeout=self.timeout, context=self._ctx)
        if not stream:
            with r:
                return json.loads(r.read())
        def lines():
            with r:
                for line in r:
                    if line.startswith(b"data: "):
                        yield json.loads(line[6:])
        return lines()

    def _instructions(self):
        extra = self.context() if self.context else ""
        base = (self.override() if self.override else "") or self.system
        return (base + ("\n\n" + extra if extra else "")
                + "\n\nCÁCH VIẾT: Bạn đang NÓI bằng giọng qua loa, không viết. Dòng đầu tiên luôn là «Nghe: » rồi đúng câu người vừa nói "
                  "(bạn nghe từ âm thanh; máy nhận dạng trên robot có thể sai chữ). Từ dòng thứ hai là lời bạn nói ra: chỉ chữ để đọc, "
                  "không gạch đầu dòng, không ký hiệu, không chú thích, không emoji, số viết sao cho đọc tự nhiên.")

    def _write(self, contents, waited):
        """The model's words for this turn, after any tool calls: (heard, said, waited)."""
        said = ""
        for _ in range(4):                    # a tool call, its result, and the answer
            out = self._think(contents)
            calls = [p["functionCall"] for p in out if "functionCall" in p]
            said += "".join(p.get("text", "") for p in out if "text" in p and not p.get("thought"))
            if not calls:
                break
            if self.on_command and not waited and any(c.get("name") not in NO_WAIT for c in calls):
                waited = True
                self.on_command()
            if self.action_delay_s and any(c.get("name") not in NO_WAIT for c in calls):
                time.sleep(self.action_delay_s)
            answers = [{"functionResponse": {"name": c.get("name"), "response": {"result":
                        self.on_tool(c.get("name"), c.get("args") or {}) if self.on_tool else "not available"}}} for c in calls]
            contents = contents + [{"role": "model", "parts": [p for p in out if "functionCall" in p or "thoughtSignature" in p]},
                                   {"role": "user", "parts": answers}]
        heard = ""
        m = HEARD.match(said)
        if m:
            heard, said = m.group(1).strip(" «»\""), said[m.end():]
        said = re.sub(r"(?im)^\s*[«\[\"]?\s*nghe\s*[:»\]].*$", "", said)     # never read the "Nghe:" line aloud
        return heard, re.sub(r"[*#_`>•]+", "", said).strip(), waited

    def _think(self, contents):
        body = {"systemInstruction": {"parts": [{"text": self._instructions()}]}, "contents": contents,
                "generationConfig": {"temperature": 0.7, "thinkingConfig": {"thinkingBudget": 0}}}
        if self.tools:
            body["tools"] = [{"functionDeclarations": self.tools}]
        last = None
        for model in self.think_models + self.think_models[-1:]:   # the first that answers; busy (503) or too many calls (429): next
            try:
                d = self._post(model, body)
                if self.on_usage and d.get("usageMetadata"):
                    self.on_usage(d["usageMetadata"])
                return (d.get("candidates") or [{}])[0].get("content", {}).get("parts", [])
            except Exception as e:
                last = e
                self.log(f"[cascade] {model} failed: {type(e).__name__}: {str(e)[:80]}")
                if getattr(e, "code", 0) == 400:
                    try:
                        self.log("[cascade] " + e.read().decode()[:300])
                    except Exception:
                        pass
                    break
                if getattr(e, "code", 0) == 429:
                    time.sleep(1.0)
        raise last or RuntimeError("no model")

    def _speak(self, text, pcm: bytearray):
        for piece_text in sentences(text):
            if self.cancelled.is_set():
                return
            body = {"contents": [{"parts": [{"text": piece_text}]}],
                    "generationConfig": {"responseModalities": ["AUDIO"],
                                         "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": self.voice}}}}}
            for d in self._post(self.speak_model, body, stream=True):
                if self.on_usage and d.get("usageMetadata"):
                    self.on_usage(d["usageMetadata"])
                for p in (d.get("candidates") or [{}])[0].get("content", {}).get("parts", []):
                    data = (p.get("inlineData") or {}).get("data")
                    if data and not self.cancelled.is_set():
                        piece = base64.b64decode(data)
                        pcm += piece
                        if self.on_audio:
                            self.on_audio(piece, 24000)

    def _turn(self, audio=b"", text="", user=True):
        with self._lock:
            parts = []
            if audio and not (self.hint or "").strip():   # words are 2-5 times faster to read than audio; audio only when none
                parts.append({"inlineData": {"mimeType": "audio/wav", "data": _wav(audio)}})
            if text:
                parts.append({"text": text})
            if self.hint and not text:
                parts.append({"text": f"Bác nói (máy nhận dạng tiếng Việt trên robot nghe, có thể sai vài chữ hoặc giọng Nghệ: "
                                      f"đoán ý cho đúng, câu không ra nghĩa thì đừng đồng ý bừa): \"{self.hint[:300]}\""})
            if self.note:
                parts.append({"text": f"[{self.note}]"})
            plan = self.director.plan(text or self.hint) if self.director and user else {"mode": "", "prompt": "", "verbatim": "", "fixed": ""}
            self.last_mode = plan["mode"]
            if plan["prompt"]:
                parts.append({"text": f"[Chế độ lượt này: {plan['prompt']}]"})
            contents = self.history[-KEEP_TURNS:] + [{"role": "user", "parts": parts}]
            heard, said, waited = text, plan["fixed"], False
            if not said:
                heard, said, waited = self._write(contents, waited)
                heard = heard or text
                why = self.director.check(plan["mode"], said) if self.director else ""
                if why:                           # mended here: no second call
                    mended = self.director.mend(plan["mode"], said)
                    self.log(f"[cascade] line mended ({why})" if mended else f"[cascade] line refused ({why}): a prepared line")
                    said = mended or self.director.fallback(plan["mode"])
            if self.director:
                self.director.spoke(said)
            if plan["verbatim"]:
                said = f"{said} {plan['verbatim']}".strip()
            # what the conversation remembers: the words, not the audio (cheaper, and no recording is kept)
            self.history += [{"role": "user", "parts": [{"text": (heard or self.hint or "(không nghe rõ)") if user else "[robot tự mở lời]"}]},
                             {"role": "model", "parts": [{"text": said}]}]
            pcm = bytearray()
            if said:
                self._speak(said, pcm)
            return Reply(bytes(pcm), 24000, heard, said)


class WithFallback:
    """The three-step engine first; on any failure the live engine answers the same turn, so the robot is never silent.
    Settings the voice loop makes (note, hint, callbacks) go to both."""
    SHARED = ("note", "hint", "on_audio", "on_command", "on_usage", "action_delay_s", "override")

    def __init__(self, first: Cascade, backup, log=print):
        object.__setattr__(self, "first", first)
        object.__setattr__(self, "backup", backup)
        object.__setattr__(self, "log", log)
        object.__setattr__(self, "_audio", [])
        backup.cancelled = first.cancelled               # one "stop talking" for both

    def __setattr__(self, name, value):
        if name in self.SHARED:
            setattr(self.first, name, value)
            setattr(self.backup, name, value)
        else:
            object.__setattr__(self, name, value)

    def __getattr__(self, name):                     # system, director, streaming, cancelled, ...
        return getattr(self.first, name)

    def _either(self, ask_first, ask_backup):
        try:
            return ask_first()
        except Exception as e:
            self.log(f"[cascade] failed ({type(e).__name__}: {str(e)[:80]}): the live model answers this turn")
            return ask_backup()

    def push(self, audio):
        self._audio.append(audio)
        self.first.push(audio)

    def ask_streamed(self):
        audio, self._audio[:] = list(self._audio), []
        return self._either(self.first.ask_streamed, lambda: self.backup.ask_audio(np.concatenate(audio)))

    def ask_audio(self, audio):
        self._audio[:] = []
        return self._either(lambda: self.first.ask_audio(audio), lambda: self.backup.ask_audio(audio))

    def ask_text(self, text):
        return self._either(lambda: self.first.ask_text(text), lambda: self.backup.ask_text(text))

    def forget(self):
        self.first.forget()
        self.backup.forget()

    def close(self):
        self._audio[:] = []
        self.first.close()
        self.backup.close()
