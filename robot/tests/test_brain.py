import json, os, sys, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import brain
from brain import Brain, clean, FALLBACK


class R:
    def __init__(self, out="Dạ vâng ạ.", code=0, err=""): self.stdout, self.returncode, self.stderr = out, code, err


class Cli(unittest.TestCase):
    def make(self, result):
        self.calls = []
        def run(cmd, **kw):
            self.calls.append((cmd, kw))
            if isinstance(result, Exception): raise result
            return result
        self.logs = []
        return Brain(run=run, log=self.logs.append)

    def test_command_is_minimal_and_its_input_is_closed(self):
        b = self.make(R("Chào bạn ạ."))
        self.assertEqual(b.reply("xin chào"), "Chào bạn ạ.")
        cmd, kw = self.calls[0]
        self.assertEqual(cmd[1], "-p")
        for flag in ("--system-prompt", "--tools", "--strict-mcp-config", "--disable-slash-commands", "--no-session-persistence", "--setting-sources"):
            self.assertIn(flag, cmd)
        self.assertEqual(cmd[cmd.index("--tools") + 1], "")                       # no tools at all
        self.assertEqual(cmd[cmd.index("--system-prompt") + 1], brain.SYSTEM)     # replaced, not appended
        import subprocess
        self.assertIs(kw["stdin"], subprocess.DEVNULL)                            # otherwise it reads the parent's input
        self.assertEqual(kw["cwd"], __import__("tempfile").gettempdir())

    def test_history_goes_into_the_prompt_and_is_limited(self):
        b = self.make(R("Một."))
        for i in range(9): b.reply(f"câu {i}")
        self.assertEqual(len(b.history), 6)
        prompt = self.calls[-1][0][2]
        self.assertIn("Người dùng nói: câu 8", prompt); self.assertIn("Người dùng: câu 7", prompt); self.assertNotIn("câu 1\n", prompt)
        b.forget(); self.assertEqual(b.history, [])

    def test_failures_become_a_polite_fallback_and_are_not_remembered(self):
        for result in (R("", 1, "not logged in"), R("   "), TimeoutError("slow")):
            b = self.make(result)
            self.assertEqual(b.reply("xin chào"), FALLBACK)
            self.assertEqual(b.history, []); self.assertTrue(self.logs)
        self.assertEqual(self.make(R()).reply("  "), FALLBACK)                    # nothing heard


class Opener(unittest.TestCase):
    def test_prompt_has_the_time_of_day_and_the_opener_is_remembered(self):
        import time as t
        calls = []
        def run(cmd, **kw): calls.append(cmd); return R("Chào buổi sáng ạ. Bạn đã ăn sáng chưa?")
        b = Brain(run=run, log=lambda m: None)
        out = b.opener(t.struct_time((2026, 12, 2, 8, 5, 0, 2, 336, 0)))
        self.assertEqual(out, "Chào buổi sáng ạ. Bạn đã ăn sáng chưa?")
        self.assertIn("8 giờ 05", calls[0][2]); self.assertIn("buổi sáng", calls[0][2])
        b.reply("tôi ăn rồi")
        self.assertIn("Bạn: Chào buổi sáng ạ. Bạn đã ăn sáng chưa?", calls[1][2])           # the answer is understood in context

    def test_part_of_day_and_fallback(self):
        import time as t
        def when(h): return t.struct_time((2026, 12, 2, h, 0, 0, 2, 336, 0))
        b = Brain(run=lambda *a, **k: (_ for _ in ()).throw(TimeoutError("slow")), log=lambda m: None)
        for h, word in ((7, "sáng"), (12, "trưa"), (15, "chiều"), (20, "tối"), (23, "khuya")):
            self.assertIn(word, b.opener(when(h)))                                            # fixed greeting still fits the time
        self.assertEqual(len(b.history), 5)


class Api(unittest.TestCase):
    def test_request_and_refusal(self):
        sent = []
        class Resp:
            def __init__(self, d): self.d = d
            def read(self): return json.dumps(self.d).encode()
        def urlopen(req, timeout=0):
            sent.append(req); return Resp({"content": [{"type": "thinking"}, {"type": "text", "text": "Dạ chào bạn."}], "stop_reason": "end_turn"})
        b = Brain("api", "claude-haiku-5-5", urlopen=urlopen, env={"ANTHROPIC_API_KEY": "k"}, log=lambda m: None)
        self.assertEqual(b.reply("chào"), "Dạ chào bạn.")
        body = json.loads(sent[0].data)
        self.assertEqual((body["model"], body["system"], body["output_config"]), ("claude-haiku-5-5", brain.SYSTEM, {"effort": "low"}))
        self.assertEqual(sent[0].get_header("X-api-key"), "k"); self.assertNotIn("temperature", body)
        refuse = Brain("api", "m", urlopen=lambda r, timeout=0: Resp({"content": [], "stop_reason": "refusal"}), env={"ANTHROPIC_API_KEY": "k"}, log=lambda m: None)
        self.assertEqual(refuse.reply("x"), FALLBACK)
        self.assertEqual(Brain("api", "m", env={}, log=lambda m: None).reply("x"), FALLBACK)   # no key


class Cleaning(unittest.TestCase):
    def test_symbols_and_markup_never_reach_the_speaker(self):
        self.assertEqual(clean("Ông/bà ơi, **đừng lo** nhé 😊"), "Ông hoặc bà ơi, đừng lo nhé")
        self.assertEqual(clean("Dòng một\n- dòng hai\n1. dòng ba"), "Dòng một. dòng hai. dòng ba")
        self.assertEqual(clean("Trời đẹp - đi dạo nhé"), "Trời đẹp, đi dạo nhé")
        self.assertEqual(clean("`code` # tiêu đề"), "code tiêu đề")
        self.assertEqual(clean(""), ""); self.assertEqual(clean(None), "")
        self.assertLessEqual(len(clean("a " * 1000)), 500)


if __name__ == "__main__":
    unittest.main()
