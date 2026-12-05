"""Mini Elderly Deskmate: simple large-button app for older users (Vietnamese).

Run:  ./env_reachy/bin/python deskmate/server.py     then open http://localhost:8100
Data (reminders, SOS log, relatives) is stored locally in deskmate/data.json.
The app speaks and listens through the browser (Web Speech API, vi-VN); no audio is stored.
"""
import json
import os
import sys
import time
from pathlib import Path

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse

HERE = Path(__file__).parent
DATA = HERE / "data.json"
sys.path.insert(0, str(HERE.parent))

SYSTEM = (
    "Bạn là một người bạn đồng hành thân thiện, kiên nhẫn của người cao tuổi. "
    "Luôn trả lời bằng tiếng Việt, 1-2 câu NGẮN, từ ngữ đơn giản, xưng hô lễ phép (con/cháu - ông/bà). "
    "Không đưa ra chẩn đoán hay chỉ định thuốc. Nếu người dùng nói đau, ngã, khó thở, hãy bảo họ nhấn nút "
    "'Cần giúp' để báo người thân. Không bao giờ hỏi mật khẩu, số thẻ hay thông tin ngân hàng."
)

DEFAULT = {"reminders": [], "relatives": [], "sos_log": [], "name": "ông bà", "camera_consent": False}


def load() -> dict:
    if DATA.exists():
        return {**DEFAULT, **json.loads(DATA.read_text())}
    return dict(DEFAULT)


def save(d: dict) -> None:
    DATA.write_text(json.dumps(d, ensure_ascii=False, indent=2))


def _load_env(path=HERE.parent / ".env"):
    if path.exists():
        for line in path.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, _, v = line.partition("=")
                os.environ.setdefault(k.strip(), v.strip().strip("'\""))


_load_env()

try:
    import brain as _brain  # reads ANTHROPIC_API_KEY from .env
    _key = bool(os.environ.get("ANTHROPIC_API_KEY"))
except Exception:
    _brain, _key = None, False

import follow  # head and body follow the speaker (voice direction, and face tracking with consent)

ROBOT_URL = os.environ.get("ROBOT_URL", "http://reachy-mini.local:8000")
follower = None

app = FastAPI(title="Mini Elderly Deskmate")
history: list[dict] = []


@app.get("/")
def index():
    return FileResponse(HERE / "static" / "index.html")


@app.get("/api/state")
def state():
    d = load()
    return {**d, "ai": _key}


@app.post("/api/consent")
async def set_consent(req: Request):
    d = load()
    d["camera_consent"] = bool((await req.json()).get("camera"))
    save(d)
    return {"ok": True, "camera_consent": d["camera_consent"]}


@app.post("/api/conversation/start")
def conversation_start():
    """Robot turns toward the speaker while a conversation is active. Never fails the app if the robot is off."""
    global follower
    if follower:
        follower.stop()
    follower = follow.Follower(follow.Robot(ROBOT_URL), use_camera=load()["camera_consent"])
    follower.start()
    return {"status": follower.status, "camera": follower.use_camera}


@app.post("/api/conversation/end")
def conversation_end():
    global follower
    if follower:
        follower.stop()
        follower = None
    return {"status": "idle"}


@app.post("/api/reminders")
async def set_reminders(req: Request):
    d = load()
    d["reminders"] = (await req.json()).get("reminders", [])
    save(d)
    return {"ok": True}


@app.post("/api/relatives")
async def set_relatives(req: Request):
    d = load()
    body = await req.json()
    d["relatives"] = body.get("relatives", [])
    d["name"] = body.get("name", d["name"])
    save(d)
    return {"ok": True}


def telegram_send(chat_id: str, text: str) -> str:
    """Send one Telegram message. Returns "sent" or an error string. Needs TELEGRAM_BOT_TOKEN."""
    import urllib.parse
    import urllib.request
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "")
    if not token:
        return "no TELEGRAM_BOT_TOKEN"
    try:
        data = urllib.parse.urlencode({"chat_id": chat_id, "text": text}).encode()
        with urllib.request.urlopen(f"https://api.telegram.org/bot{token}/sendMessage", data, timeout=10) as r:
            return "sent" if json.loads(r.read()).get("ok") else "rejected"
    except Exception as e:
        return f"failed: {type(e).__name__}"


@app.post("/api/sos")
async def sos(req: Request):
    """Logs the request and messages every relative who has a Telegram chat id. test=true sends a labelled test."""
    d = load()
    body = await req.json()
    test = bool(body.get("test"))
    when = time.strftime("%H:%M %d/%m")
    text = (f"[THỬ] Tin nhắn thử từ Mini Elderly Deskmate ({when})." if test else
            f"🆘 {d['name']} vừa nhấn nút CẦN GIÚP lúc {when}. Hãy gọi ngay để kiểm tra.")
    results = []
    for r in d["relatives"]:
        if r.get("chat_id"):
            results.append({"name": r["name"], "status": telegram_send(r["chat_id"], text)})
    if not test:
        d["sos_log"].append({"time": time.strftime("%Y-%m-%d %H:%M:%S"), "results": results})
        d["sos_log"] = d["sos_log"][-50:]
        save(d)
    sent = sum(x["status"] == "sent" for x in results)
    return {"ok": True, "notified": sent > 0, "sent": sent, "results": results, "relatives": d["relatives"]}


@app.post("/api/chat")
async def chat(req: Request):
    text = (await req.json()).get("text", "").strip()
    if not text:
        return {"reply": "Con chưa nghe rõ, mình nói lại giúp con nhé."}
    if not _key:
        return {"reply": "Con nghe rồi ạ. (Chưa bật trợ lý AI, cần thêm khóa ANTHROPIC_API_KEY.)"}
    try:
        import anthropic
        history.append({"role": "user", "content": text})
        r = anthropic.Anthropic().messages.create(
            model=os.environ.get("DESKMATE_MODEL", "claude-haiku-5-5"),
            max_tokens=200, system=SYSTEM, messages=history[-10:])
        out = r.content[0].text
        history.append({"role": "assistant", "content": out})
        return {"reply": out}
    except Exception as e:
        return JSONResponse({"reply": "Con đang bị trục trặc, mình thử lại sau nhé.", "error": str(e)}, status_code=200)


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=int(os.environ.get("PORT", 8100)))
