"""The family's Telegram bot: messages from family for the robot to pass on, and alerts back to them.

The owner makes a bot with @BotFather and pastes its code (token) into the app; it is kept on the robot only (file mode 600),
never shown again and never logged. A family member is accepted only by sending the bot a 6-digit number the app shows for
10 minutes, so a stranger who finds the bot cannot make the robot speak. What is sent travels through Telegram's servers.
"""
import json
import os
import re
import secrets
import threading
import time
import urllib.request

TOKEN = re.compile(r"^\d{5,15}:[A-Za-z0-9_-]{30,60}$")
CODE_S, MAX_FAMILY, MAX_WRONG = 600, 5, 5
HIDDEN = re.compile("[\\x00-\\x1f\\x7f-\\x9f\\u200b-\\u200f\\u202a-\\u202e\\u2066-\\u2069\\ufeff]")


def _https(token, method, params, timeout):
    """One call to Telegram. Errors say what kind only: the address holds the token."""
    req = urllib.request.Request(f"https://api.telegram.org/bot{token}/{method}", json.dumps(params).encode(),
                                 {"Content-Type": "application/json"})
    try:
        reply = json.loads(urllib.request.urlopen(req, timeout=timeout).read())
    except Exception as e:
        raise RuntimeError(f"telegram {method}: {type(e).__name__}") from None
    if not reply.get("ok"):
        raise RuntimeError(f"telegram {method}: refused")
    return reply["result"]


def tidy(text, limit):
    return " ".join(HIDDEN.sub(" ", str(text or "")).split())[:limit]


class Bot:
    def __init__(self, path, call=_https, clock=time.time):
        self.path, self.call, self.clock, self.lock = path, call, clock, threading.RLock()
        try:
            with open(path, encoding="utf-8") as f:
                self.data = json.load(f)
        except (OSError, ValueError):
            self.data = {}

    def _save(self):
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        tmp = self.path + ".tmp"
        with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
            json.dump(self.data, f, ensure_ascii=False)
        os.replace(tmp, self.path)

    @property
    def ready(self) -> bool:
        return bool(self.data.get("token"))

    def set_token(self, token) -> bool:
        """"" removes the bot and everyone linked to it. False: Telegram does not know this token."""
        token = str(token or "").strip()
        if not token:
            with self.lock:
                self.data = {}
                self._save()
            return True
        if not TOKEN.match(token):
            return False
        try:
            me = self.call(token, "getMe", {}, 10)
        except RuntimeError:
            return False
        with self.lock:
            same = self.data.get("bot") == me.get("username")
            self.data = {"token": token, "bot": me.get("username", ""), "offset": self.data.get("offset", 0) if same else 0,
                         "family": self.data.get("family", []) if same else []}
            self._save()
        return True

    def public(self) -> dict:
        """What the app may see: never the token."""
        with self.lock:
            left = int(self.data.get("code_until", 0) - self.clock())
            return {"set": self.ready, "bot": self.data.get("bot", ""),
                    "family": [{"id": m["chat"], "who": m["who"]} for m in self.data.get("family", [])],
                    "code": self.data.get("code", "") if left > 0 else "", "code_s": max(0, left)}

    def new_code(self):
        with self.lock:
            if self.ready:
                self.data.update(code=f"{secrets.randbelow(10 ** 6):06d}", code_until=self.clock() + CODE_S, wrong=0)
                self._save()

    def remove(self, chat):
        with self.lock:
            self.data["family"] = [m for m in self.data.get("family", []) if str(m["chat"]) != str(chat)]
            self._save()

    def send(self, text, chat=None) -> int:
        """To one family member, or all of them. Returns how many got it."""
        with self.lock:
            token = self.data.get("token")
            chats = [m["chat"] for m in self.data.get("family", []) if chat is None or m["chat"] == chat]
        sent = 0
        for c in chats if token else []:
            try:
                self.call(token, "sendMessage", {"chat_id": c, "text": str(text)[:1000]}, 10)
                sent += 1
            except RuntimeError:
                pass
        return sent

    def _say(self, token, chat, text):
        try:
            self.call(token, "sendMessage", {"chat_id": chat, "text": text}, 10)
        except RuntimeError:
            pass

    def poll(self, wait=25) -> list:
        """Waits for new messages. Returns those from family: [{"id", "chat", "who", "text"}]."""
        with self.lock:
            token, offset = self.data.get("token"), self.data.get("offset", 0)
        if not token:
            return []
        updates = self.call(token, "getUpdates", {"offset": offset, "timeout": wait, "allowed_updates": ["message"]}, wait + 10)
        out = []
        for u in updates:
            msg = u.get("message") or {}
            chat = msg.get("chat") or {}
            with self.lock:
                if self.data.get("token") != token:      # the bot was changed while we waited
                    return []
                self.data["offset"] = u["update_id"] + 1
                if chat.get("type") == "private":
                    member = next((m for m in self.data["family"] if m["chat"] == chat["id"]), None)
                    text = tidy(msg.get("text"), 300)
                    if member is None:
                        self._link(token, chat["id"], text, tidy((msg.get("from") or {}).get("first_name"), 30))
                    elif not text:
                        self._say(token, chat["id"], "Robot chỉ đọc được tin nhắn chữ.")
                    elif not text.startswith("/"):
                        out.append({"id": u["update_id"], "chat": chat["id"], "who": member["who"], "text": text})
                self._save()
        return out

    def _link(self, token, chat, text, first_name):
        found = re.match(r"^(?:/start\s+)?(\d{6})\b\s*(.*)$", text)
        if not found or self.data.get("code_until", 0) <= self.clock():
            return                                         # strangers get no answer
        if found.group(1) != self.data.get("code"):
            self.data["wrong"] = self.data.get("wrong", 0) + 1
            if self.data["wrong"] >= MAX_WRONG:
                self.data["code_until"] = 0
            return
        if len(self.data["family"]) >= MAX_FAMILY:
            return self._say(token, chat, "Đã đủ số người nhà.")
        who = tidy(found.group(2), 40) or "người nhà " + (first_name or "")
        self.data["family"].append({"chat": chat, "who": who.strip()})
        self.data["code_until"] = 0                        # one number, one person
        self._say(token, chat, f"Đã kết nối. Robot sẽ gọi bạn là “{who.strip()}”. Nhắn gì ở đây, robot sẽ chuyển lời.")


class Family:
    """The messages waiting for the robot to pass on, and the thread that fetches them."""

    def __init__(self, bot: Bot, log=print):
        self.bot, self.log, self.inbox, self.lock, self.last = bot, log, [], threading.Lock(), None

    def collect(self, wait=25):
        for m in self.bot.poll(wait):
            with self.lock:
                if len(self.inbox) >= 5:
                    self.bot.send("Robot còn nhiều tin chưa đọc, hãy gửi lại sau.", m["chat"])
                    continue
                self.inbox.append(m)
            self.bot.send("Đã nhận. Robot sẽ đọc cho bác (ban đêm thì đợi đến sáng).", m["chat"])

    def waiting(self):
        with self.lock:
            return {k: self.inbox[0][k] for k in ("id", "who", "text")} if self.inbox else None

    def heard(self, ident):
        with self.lock:
            done = next((m for m in self.inbox if m["id"] == ident), None)
            if done:
                self.inbox.remove(done)
                self.last = done["chat"]
        if done:
            self.bot.send("Robot đã đọc tin cho bác.", done["chat"])

    def reply(self, text) -> int:
        """The person's answer, to whoever wrote last (everyone if nobody did)."""
        return self.bot.send(f"Bác trả lời: {tidy(text, 600)}", self.last)

    def run(self):
        def work():
            failed = False
            while True:
                if not self.bot.ready:
                    time.sleep(5)
                    continue
                try:
                    self.collect()
                    failed = False
                except Exception as e:
                    if not failed:
                        self.log(f"[telegram] {e}" if isinstance(e, RuntimeError) else f"[telegram] {type(e).__name__}")
                    failed = True
                    time.sleep(15)
        threading.Thread(target=work, daemon=True).start()
