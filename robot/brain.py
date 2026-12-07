"""Asks Claude for the robot's reply. No API key needed: by default it runs the `claude` command with your login.

Two ways (config.LLM_BACKEND):
  claude-cli  runs `claude -p` once per turn (2.7-6 s with the haiku model on this Mac), with Claude Code's own system
              prompt replaced by ours and with tools, MCP servers, skills and project settings switched off. Its standard
              input is CLOSED on purpose: left open it reads whatever the parent process feeds it and answers about that.
  api         one HTTPS request to the Anthropic API with ANTHROPIC_API_KEY (costs money per token).
Whatever Claude writes is cleaned (no symbols or markup) before the robot says it. On any failure the robot says a short
apology instead of staying silent. Only the recognized words are sent, never audio.
"""
import json
import os
import re
import shutil
import subprocess
import tempfile
import urllib.request

SYSTEM = (
    "Bạn là một người bạn đồng hành thân thiện, kiên nhẫn, trò chuyện bằng giọng nói với người cao tuổi ở nhà. "
    "Luôn trả lời bằng tiếng Việt, một đến hai câu NGẮN, từ ngữ đơn giản, lễ phép. "
    "Chỉ viết lời nói: không ký hiệu, không biểu tượng, không danh sách, không gạch chéo. "
    "Lời người dùng được máy nhận dạng nên đôi khi sai: nếu câu nghe vô nghĩa, hãy nhẹ nhàng hỏi lại. "
    "Không chẩn đoán bệnh và không chỉ định thuốc; nếu người dùng đau, ngã hoặc khó thở thì khuyên gọi người thân hoặc số cấp cứu 115. "
    "Không bao giờ hỏi mật khẩu, số thẻ hay thông tin ngân hàng."
)
FALLBACK = "Xin lỗi, mình chưa trả lời được lúc này. Bạn nói lại giúp mình nhé."


def clean(text: str) -> str:
    """Make a reply safe to read aloud: drop markup, symbols and emoji, turn / into 'hoặc'."""
    if not text:
        return ""
    t = text.strip()
    t = re.sub(r"```.*?```", " ", t, flags=re.S)
    t = re.sub(r"(?<=\w)/(?=\w)", " hoặc ", t)
    t = re.sub(r"[*_#`~>|\[\]{}<>\\^=+]", " ", t)
    t = re.sub(r"[\U0001F000-\U0001FFFF☀-➿️‍]", " ", t)
    t = re.sub(r"(?m)^\s*(?:[-•·–—]|\d+[.)])\s+", "", t)       # list bullets and numbers at the start of a line
    t = re.sub(r"\s+[-–—]\s+", ", ", t)                         # a dash standing alone between words
    t = re.sub(r"\s*\n+\s*", ". ", t)
    t = re.sub(r"\s+", " ", t).strip(' "\'“”')
    return t[:500]


class Brain:
    def __init__(self, backend="claude-cli", model="haiku", run=subprocess.run, urlopen=urllib.request.urlopen,
                 turns=6, log=print, env=None):
        self.backend, self.model, self._run, self._urlopen = backend, model, run, urlopen
        self.turns, self.log, self.env = turns, log, env if env is not None else os.environ
        self.history = []                      # [(what the person said, what the robot answered)]

    def forget(self):
        self.history = []

    def _prompt(self, text):
        lines = []
        if self.history:
            lines.append("Cuộc trò chuyện gần đây:")
            for said, answered in self.history[-self.turns:]:
                lines += [f"Người dùng: {said}", f"Bạn: {answered}"]
            lines.append("")
        lines += [f"Người dùng nói: {text}", "Bạn trả lời:"]
        return "\n".join(lines)

    def _cli(self, prompt):
        exe = shutil.which("claude") or os.path.expanduser("~/.local/bin/claude")
        cmd = [exe, "-p", prompt, "--model", self.model, "--system-prompt", SYSTEM, "--tools", "", "--strict-mcp-config",
               "--disable-slash-commands", "--no-session-persistence", "--setting-sources", "user"]
        r = self._run(cmd, capture_output=True, text=True, timeout=60, cwd=tempfile.gettempdir(),
                      stdin=subprocess.DEVNULL)
        if r.returncode != 0:
            raise RuntimeError(f"claude exited with {r.returncode}: {(r.stderr or '').strip()[:200]}")
        return r.stdout

    def _api(self, prompt):
        key = self.env.get("ANTHROPIC_API_KEY", "")
        if not key:
            raise RuntimeError("ANTHROPIC_API_KEY is not set")
        body = {"model": self.model, "max_tokens": 1500, "system": SYSTEM, "output_config": {"effort": "low"},
                "messages": [{"role": "user", "content": prompt}]}
        req = urllib.request.Request("https://api.anthropic.com/v1/messages", json.dumps(body).encode(),
                                     {"x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"})
        reply = json.loads(self._urlopen(req, timeout=60).read())
        if reply.get("stop_reason") == "refusal":
            raise RuntimeError("the model declined")
        return " ".join(b.get("text", "") for b in reply.get("content", []) if b.get("type") == "text")

    def note_robot(self, text: str):
        """Remember something the robot said on its own (an opener), so the person's answer makes sense to Claude."""
        self.history.append(("(bạn chủ động bắt chuyện)", text))
        self.history = self.history[-self.turns:]

    @staticmethod
    def opener_prompt(now=None):
        """(part of the day, the instruction that makes a model write or speak a greeting)."""
        import time as _t
        now = now or _t.localtime()
        part = ("sáng" if 5 <= now.tm_hour < 11 else "trưa" if now.tm_hour < 13 else "chiều" if now.tm_hour < 18
                else "tối" if now.tm_hour < 22 else "khuya")
        return part, (f"Bây giờ là {now.tm_hour} giờ {now.tm_min:02d}, buổi {part}. Hãy chủ động bắt chuyện với người cao tuổi: "
                      f"chào ngắn gọn đúng buổi {part} (không chào theo buổi khác) và hỏi MỘT câu nhẹ nhàng (ví dụ về bữa ăn, giấc ngủ, hay hôm nay họ làm gì). "
                      "Chỉ một đến hai câu ngắn. Câu cuối cùng BẮT BUỘC phải là một câu hỏi, không được chỉ chào rồi dừng.\nBạn nói:")

    def opener(self, now=None) -> str:
        """A short friendly line for the robot to start a conversation with. Falls back to a fixed greeting."""
        part, prompt = self.opener_prompt(now)
        try:
            out = clean(self._cli(prompt) if self.backend == "claude-cli" else self._api(prompt))
            if not out:
                raise RuntimeError("an empty answer")
        except Exception as e:
            self.log(f"[brain] opener: {type(e).__name__}: {e}")
            out = f"Chào buổi {part}! Bạn khỏe không? Hôm nay bạn thế nào?"
        self.note_robot(out)
        return out

    def reply(self, text: str) -> str:
        """What the robot should say back to `text`. Never raises; never returns an empty string."""
        text = (text or "").strip()
        if not text:
            return FALLBACK
        try:
            out = clean(self._cli(self._prompt(text)) if self.backend == "claude-cli" else self._api(self._prompt(text)))
            if not out:
                raise RuntimeError("an empty answer")
        except Exception as e:
            self.log(f"[brain] {type(e).__name__}: {e}")
            return FALLBACK
        self.history.append((text, out))
        self.history = self.history[-self.turns:]
        return out
