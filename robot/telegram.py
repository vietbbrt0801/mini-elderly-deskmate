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
REPEAT_S, RETRY_S, MAX_REPEATS, ALERT_S = 120, 20, 5, 1800    # an alert nobody has answered; RETRY_S: when it reached no one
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
        self.on_press = None           # on_press(data, member, update id) -> text shown to whoever pressed a button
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

    def send(self, text, chat=None, button=None) -> int:
        """To one family member, or all of them. button: (label, data) under the message. Returns how many got it."""
        extra = {"reply_markup": {"inline_keyboard": [[{"text": button[0], "callback_data": button[1]}]]}} if button else {}
        with self.lock:
            token = self.data.get("token")
            chats = [m["chat"] for m in self.data.get("family", []) if chat is None or m["chat"] == chat]
        sent = 0
        for c in chats if token else []:
            try:
                self.call(token, "sendMessage", {"chat_id": c, "text": str(text)[:1000], **extra}, 10)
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
        updates = self.call(token, "getUpdates", {"offset": offset, "timeout": wait, "allowed_updates": ["message", "callback_query"]}, wait + 10)
        out = []
        for u in updates:
            if u.get("callback_query"):
                if not self._pressed(token, u):
                    return out
                continue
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

    def _pressed(self, token, u) -> bool:
        """A button under one of our messages. Only family counts. False: the bot was changed while we waited."""
        press = u["callback_query"]
        with self.lock:
            if self.data.get("token") != token:
                return False
            self.data["offset"] = u["update_id"] + 1
            member = next((m for m in self.data["family"] if m["chat"] == (press.get("from") or {}).get("id")), None)
            self._save()
        if member and self.on_press:
            answer = self.on_press(str(press.get("data") or ""), member, u["update_id"])
            try:
                self.call(token, "answerCallbackQuery", {"callback_query_id": press.get("id"), "text": answer}, 10)
            except RuntimeError:
                pass
        return True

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
        self.incident, self._count = None, 0       # the alert nobody has taken on yet
        bot.on_press = self.pressed

    # ---- alerts ----
    def alert(self, text) -> int:
        """The person needs help. Sent now, then again until someone presses the button. Returns how many got it now."""
        text, now = tidy(text, 600), self.bot.clock()
        if not (self.bot.ready and self.bot.data.get("family")):
            return 0
        with self.lock:
            if self.incident is None or now - self.incident["at"] > ALERT_S:
                self._count += 1
                self.incident = {"id": f"ack:{int(now)}-{self._count}", "at": now, "repeats": 0}
            inc = self.incident
            inc.update(text=text, next=now + REPEAT_S)
        sent = self._send_alert(inc, "CẦN GIÚP")
        if not sent:
            inc["next"] = self.bot.clock() + RETRY_S
        return sent

    def _send_alert(self, inc, title) -> int:
        when = time.strftime("%H:%M", time.localtime(inc["at"]))
        return self.bot.send(f"{title} lúc {when}: {inc['text']}\nHãy gọi điện hoặc tới ngay, rồi bấm nút dưới đây.",
                             button=("Tôi đã nhận, đang lo", inc["id"]))

    def tick(self):
        """Repeat an alert that nobody has taken on. One that reached no one is tried again sooner and is not counted."""
        now = self.bot.clock()
        with self.lock:
            inc = self.incident
            if inc is None or now < inc["next"]:
                return
            if inc["repeats"] >= MAX_REPEATS or now - inc["at"] > ALERT_S:
                self.incident = None
                self._count += 1
                self.inbox.insert(0, {"id": -self._count, "chat": None, "who": "", "urgent": True, "unanswered": True, "text": ""})
                self.log("[telegram] an alert was never acknowledged")
                return
            inc["next"] = now + REPEAT_S
        if self._send_alert(inc, "NHẮC LẠI, CHƯA AI NHẬN. CẦN GIÚP"):
            inc["repeats"] += 1
        else:
            inc["next"] = self.bot.clock() + RETRY_S

    def pressed(self, data, member, ident) -> str:
        with self.lock:
            if self.incident is None or data != self.incident["id"]:
                return "Đã có người nhận, hoặc báo động này đã cũ."
            self.incident = None
            self.inbox.insert(0, {"id": ident, "chat": member["chat"], "who": member["who"], "urgent": True,
                                  "text": "Đã đọc được tin và sẽ liên lạc với bác."})
        self.bot.send(f"{member['who']} đã nhận và đang lo.")
        return "Đã ghi nhận. Robot sẽ báo cho bác."

    def collect(self, wait=25):
        for m in self.bot.poll(wait):
            with self.lock:
                if self.incident:
                    m["urgent"] = True             # written while help is needed: do not hold it back until morning
                if len(self.inbox) >= 5:
                    self.bot.send("Robot còn nhiều tin chưa đọc, hãy gửi lại sau.", m["chat"])
                    continue
                self.inbox.append(m)
            self.bot.send("Đã nhận. Robot sẽ đọc cho bác (ban đêm thì đợi đến sáng).", m["chat"])

    def waiting(self):
        with self.lock:
            return {k: self.inbox[0][k] for k in ("id", "who", "text", "urgent", "unanswered") if k in self.inbox[0]} if self.inbox else None

    def heard(self, ident):
        with self.lock:
            done = next((m for m in self.inbox if m["id"] == ident), None)
            if done:
                self.inbox.remove(done)
                self.last = done["chat"] or self.last
        if done and done["chat"]:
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
        def repeat():
            while True:
                time.sleep(5)
                try:
                    self.tick()
                except Exception as e:             # the repeating must never stop
                    self.log(f"[telegram] repeat: {type(e).__name__}")
        threading.Thread(target=work, daemon=True).start()
        threading.Thread(target=repeat, daemon=True).start()
