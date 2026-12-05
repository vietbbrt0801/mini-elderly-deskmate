import asyncio, base64, json, os, sys, tempfile, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import numpy as np
import gemini_live as g


class FakeWs:
    def __init__(self, script):
        self.sent, self.script, self.closed = [], list(script), False
    async def send(self, m): self.sent.append(json.loads(m))
    async def recv(self):
        await asyncio.sleep(0)
        return json.dumps(self.script.pop(0))
    async def close(self): self.closed = True


def turn(text="Dạ vâng ạ.", heard="xin chào"):
    pcm = base64.b64encode(b"\x01\x00" * 2400).decode()
    return [{"serverContent": {"modelTurn": {"parts": [{"inlineData": {"data": pcm, "mimeType": "audio/pcm;rate=24000"}}]}}},
            {"serverContent": {"inputTranscription": {"text": heard}, "outputTranscription": {"text": text}}},
            {"serverContent": {"turnComplete": True}}]


class Live(unittest.TestCase):
    def make(self, script):
        self.ws = FakeWs([{"setupComplete": {}}] + script)
        async def connect(): return self.ws
        return g.GeminiLive("k", "model-x", "SYS", log=lambda m: None, connect=connect, timeout=5)

    def test_setup_turns_off_server_detector_and_audio_is_framed_by_activity(self):
        live = self.make(turn())
        r = live.ask_audio(np.zeros(16000, np.float32))
        setup = self.ws.sent[0]["setup"]
        self.assertEqual(setup["model"], "models/model-x")
        self.assertTrue(setup["realtimeInputConfig"]["automaticActivityDetection"]["disabled"])
        self.assertEqual(setup["systemInstruction"]["parts"][0]["text"], "SYS")
        kinds = [list(m["realtimeInput"])[0] for m in self.ws.sent[1:]]
        self.assertEqual(kinds[0], "activityStart"); self.assertEqual(kinds[-1], "activityEnd")
        self.assertEqual(kinds.count("audio"), 10)                       # 1 s in 0.1 s chunks
        self.assertEqual((r.rate, len(r.pcm), r.said, r.heard), (24000, 4800, "Dạ vâng ạ.", "xin chào"))

    def test_session_is_reused_within_a_conversation_and_closed_after(self):
        live = self.make(turn() + turn("Hai."))
        live.ask_text("một"); live.ask_text("hai")
        self.assertEqual(sum("setup" in m for m in self.ws.sent), 1)
        live.forget(); self.assertTrue(self.ws.closed)

    def test_failures_raise_and_drop_the_session(self):
        live = self.make([{"error": {"message": "quota"}}])
        with self.assertRaises(RuntimeError): live.ask_text("x")
        self.assertTrue(self.ws.closed)
        live = self.make([{"serverContent": {"turnComplete": True}}])      # an answer with no audio is a failure
        with self.assertRaises(RuntimeError): live.ask_text("x")

    def test_key_comes_from_env_then_dotenv_and_is_never_in_an_error(self):
        self.assertEqual(g.load_key({"GEMINI_API_KEY": " abc "}), "abc")
        with tempfile.NamedTemporaryFile("w", suffix=".env", delete=False) as f:
            f.write("X=1\nGEMINI_API_KEY=\"zzz\"\n")
        self.assertEqual(g.load_key({}, f.name), "zzz"); os.unlink(f.name)
        self.assertEqual(g.load_key({}, "/nonexistent/.env"), "")


if __name__ == "__main__":
    unittest.main()
