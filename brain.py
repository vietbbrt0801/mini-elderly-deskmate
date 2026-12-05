"""Pluggable reply "brains": what runs after speech-to-text and before text-to-speech.

    TUTOR_BRAIN=claude   Claude via the Anthropic API  -> used for the DEMO
    TUTOR_BRAIN=smollm   SmolLM running locally         -> intended PRODUCT setup
    TUTOR_BRAIN=echo     repeats what it heard          -> no key / no model needed

If TUTOR_BRAIN is unset: Claude when ANTHROPIC_API_KEY exists, otherwise echo.
Keys and settings can live in a local `.env` file next to this script (see .env.example).

Every brain has:  .kind  .name  .reply(text, lang) -> str  .reset()
Only the transcribed TEXT is ever passed to a brain, never audio.
"""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).parent


def _load_dotenv(path: Path = ROOT / ".env") -> None:
    """Tiny .env reader (KEY=VALUE lines). Real environment variables win."""
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip().strip("'\""))


_load_dotenv()

SYSTEM = (
    "You are a friendly, patient English tutor for young children (age 5-9). "
    "Reply in 1-2 SHORT, simple English sentences, then ask one easy follow-up "
    "question. If the child speaks Vietnamese, add a very short Vietnamese hint. "
    "Gently model correct English if they make a mistake. Never ask for personal "
    "information. Keep everything child-safe."
)
FALLBACK_LINE = "Oops, I got confused. Can you say that again?"


class EchoBrain:
    kind = "echo"
    name = "echo (repeats what it hears)"

    def reply(self, text: str, lang: str) -> str:
        return f"I heard: {text}" if lang == "en" else f"Mình nghe được: {text}"

    def reset(self) -> None:
        pass


class ClaudeBrain:
    """Demo brain: Claude through the official Anthropic SDK (text only is sent)."""

    kind = "claude"

    def __init__(self):
        import anthropic

        self.anthropic = anthropic
        self.client = anthropic.Anthropic()  # reads ANTHROPIC_API_KEY (or an `ant auth login` profile)
        self.model = os.environ.get("TUTOR_CLAUDE_MODEL", "claude-opus-5-5")
        self.history: list[dict] = []
        self.name = f"Claude ({self.model})"

    def reset(self) -> None:
        self.history.clear()

    def reply(self, text: str, lang: str) -> str:
        a = self.anthropic
        self.history.append({"role": "user", "content": text})
        try:
            response = self.client.beta.messages.create(
                model=self.model,
                max_tokens=2000,  # headroom: thinking tokens count toward max_tokens
                system=SYSTEM,
                messages=self.history[-12:],
                output_config={"effort": "low"},  # short spoken replies; keep latency down
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",  # re-run on a fallback model if a safety classifier declines
            )
        except a.RateLimitError as e:
            return self._fail("rate limited", e)
        except a.APIStatusError as e:
            return self._fail(f"API error {e.status_code}", e)
        except a.APIConnectionError as e:
            return self._fail("no network", e)

        if response.stop_reason == "refusal":
            return self._fail("model declined", None, keep_turn=False)
        out = "".join(b.text for b in response.content if b.type == "text").strip()
        if not out:
            return self._fail("empty reply", None, keep_turn=False)
        self.history.append({"role": "assistant", "content": out})
        return out

    def _fail(self, why: str, err, keep_turn: bool = False) -> str:
        rid = getattr(err, "request_id", None) if err else None
        print(f"[claude brain] {why}" + (f" (request {rid})" if rid else ""), file=sys.stderr, flush=True)
        if self.history and self.history[-1]["role"] == "user":
            self.history.pop()  # keep the history valid so the next turn works
        return FALLBACK_LINE


class SmolLMBrain:
    """Product brain: SmolLM running locally with transformers (UNTESTED here).

    Nothing leaves the device. First use downloads the model from Hugging Face.
    SmolLM is mainly English, so Vietnamese hints will be weaker than Claude's.
    """

    kind = "smollm"

    def __init__(self):
        import torch
        from transformers import AutoModelForCausalLM, AutoTokenizer

        self.model_id = os.environ.get("TUTOR_SMOLLM_MODEL", "HuggingFaceTB/SmolLM2-1.7B-Instruct")
        self.device = "mps" if torch.backends.mps.is_available() else "cpu"
        self.tok = AutoTokenizer.from_pretrained(self.model_id)
        self.lm = AutoModelForCausalLM.from_pretrained(self.model_id).to(self.device).eval()
        self.torch = torch
        self.history: list[dict] = []
        self.name = f"SmolLM local ({self.model_id.split('/')[-1]}, {self.device})"

    def reset(self) -> None:
        self.history.clear()

    def reply(self, text: str, lang: str) -> str:
        self.history.append({"role": "user", "content": text})
        msgs = [{"role": "system", "content": SYSTEM}] + self.history[-8:]
        ids = self.tok.apply_chat_template(msgs, add_generation_prompt=True, return_tensors="pt").to(self.device)
        with self.torch.no_grad():
            out = self.lm.generate(
                ids, max_new_tokens=80, do_sample=True, temperature=0.6, top_p=0.9,
                pad_token_id=self.tok.eos_token_id,
            )
        reply = self.tok.decode(out[0][ids.shape[1]:], skip_special_tokens=True).strip()
        reply = reply or FALLBACK_LINE
        self.history.append({"role": "assistant", "content": reply})
        return reply


def make_brain():
    choice = (os.environ.get("TUTOR_BRAIN") or "").lower()
    has_key = bool(os.environ.get("ANTHROPIC_API_KEY"))
    if not choice:
        choice = "claude" if has_key else "echo"
    if choice == "claude" and not has_key:
        print("[brain] TUTOR_BRAIN=claude but no ANTHROPIC_API_KEY found; using echo.", file=sys.stderr, flush=True)
        choice = "echo"
    return {"claude": ClaudeBrain, "smollm": SmolLMBrain, "echo": EchoBrain}.get(choice, EchoBrain)()
