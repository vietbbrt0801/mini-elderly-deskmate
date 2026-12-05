import json, os, sys, tempfile, threading, time, unittest, urllib.error, urllib.request
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import music_service as ms
from http.server import ThreadingHTTPServer


class FakePlayer:
    def __init__(self): self.calls, self.playing = [], False
    def play(self, track): self.calls.append(("play", track["title"])); self.playing = True
    def stop(self): self.calls.append(("stop",)); self.playing = False
    def pause(self): self.calls.append(("pause",))
    def resume(self): self.calls.append(("resume",))
    def volume(self, level): self.calls.append(("volume", level)); return max(0, min(100, int(level)))
    def status(self): return {"playing": self.playing, "paused": False, "title": "T", "source": "radio", "volume": 80, "error": ""}


class Server:
    def __init__(self, finder, player=None):
        self.player = player or FakePlayer()
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), ms.make_handler(self.player, "secret-code", finder))
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.srv.server_address[1]}"
    def call(self, path, body=None, token="secret-code"):
        req = urllib.request.Request(self.base + path, json.dumps(body).encode() if body is not None else None,
                                     {"X-Token": token} if token is not None else {})
        try:
            r = urllib.request.urlopen(req, timeout=5); return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())
    def close(self): self.srv.shutdown()


def finder_ok(q, source="radio", episode=0):
    if q == "boom": raise RuntimeError("secret internal detail")
    if q == "none": raise ms.Problem("No radio station found for 'none'.")
    return {"title": f"{q} ({source})", "uri": "http://x/s", "source": source}


class Web(unittest.TestCase):
    def setUp(self): self.s = Server(finder_ok)
    def tearDown(self): self.s.close()

    def test_health_needs_no_code_and_reveals_nothing_else(self):
        self.assertEqual(self.s.call("/health", token=None), (200, {"ok": True, "service": "deskmate-music"}))

    def test_everything_else_needs_the_code(self):
        for path, body in (("/status", None), ("/play", {"query": "x"}), ("/stop", {}), ("/volume", {"level": 5})):
            for token in (None, "wrong", ""):
                code, _ = self.s.call(path, body, token=token); self.assertEqual(code, 401, (path, token))
        self.assertEqual(self.s.player.calls, [])                      # nothing was done without the code

    def test_play_and_controls(self):
        code, r = self.s.call("/play", {"query": "VOV3", "source": "radio"})
        self.assertEqual((code, r["ok"], r["message"]), (200, True, "Playing VOV3 (radio)."))
        for p, expect in (("/pause", "Paused."), ("/resume", "Resumed."), ("/stop", "Stopped.")):
            self.assertEqual(self.s.call(p, {})[1]["message"], expect)
        self.assertEqual(self.s.call("/volume", {"level": 250})[1]["message"], "Volume is now 100.")
        self.assertEqual([c[0] for c in self.s.player.calls], ["play", "pause", "resume", "stop", "volume"])

    def test_status(self):
        code, r = self.s.call("/status"); self.assertEqual((code, r["status"]["volume"]), (200, 80))

    def test_problems_come_back_in_plain_words(self):
        code, r = self.s.call("/play", {"query": "none"})
        self.assertEqual((code, r["ok"], r["message"]), (200, False, "No radio station found for 'none'."))

    def test_unexpected_errors_do_not_leak_details_or_kill_the_service(self):
        code, r = self.s.call("/play", {"query": "boom"})
        self.assertEqual(code, 500); self.assertNotIn("secret internal detail", json.dumps(r))
        self.assertEqual(self.s.call("/status")[0], 200)

    def test_bad_requests(self):
        req = urllib.request.Request(self.s.base + "/play", b"not json", {"X-Token": "secret-code"})
        with self.assertRaises(urllib.error.HTTPError) as c: urllib.request.urlopen(req, timeout=5)
        self.assertEqual(c.exception.code, 400)
        self.assertEqual(self.s.call("/nonsense", {})[0], 404)


class Finding(unittest.TestCase):
    def setUp(self):
        self.old = ms._fetch; self.pages = {}
        ms._fetch = lambda url, params=None, data=None, timeout=15: self.pages[url.split("?")[0] if params is None else url]

    def tearDown(self): ms._fetch = self.old

    def test_radio_first_working_station(self):
        self.pages = {ms.RADIO_SERVERS[0] + "/json/stations/search": json.dumps([{"name": "Bad", "url_resolved": ""}, {"name": " VOV3 ", "url_resolved": "https://a/b.m3u8"}]).encode()}
        self.assertEqual(ms.find("vov3"), {"title": "VOV3", "uri": "https://a/b.m3u8", "source": "radio"})

    def test_radio_nothing_found(self):
        self.pages = {ms.RADIO_SERVERS[0] + "/json/stations/search": b"[]"}
        with self.assertRaises(ms.Problem): ms.find("zzz")

    def test_podcast_episode_choice(self):
        self.pages = {"https://itunes.apple.com/search": json.dumps({"results": [{"collectionName": "Show", "feedUrl": "https://f/x.xml"}]}).encode(),
                      "https://f/x.xml": b"<rss><channel><item><title>New</title><enclosure url='https://c/new.mp3'/></item><item><title>Old</title><enclosure url='https://c/old.mp3'/></item></channel></rss>"}
        self.assertEqual(ms.find("show", "podcast")["uri"], "https://c/new.mp3")
        self.assertEqual(ms.find("show", "podcast", 1)["uri"], "https://c/old.mp3")
        self.assertEqual(ms.find("show", "podcast", 9)["uri"], "https://c/old.mp3")

    def test_url_and_other_input(self):
        self.assertEqual(ms.find("https://x/y.mp3", "url")["uri"], "https://x/y.mp3")
        for bad in (("not a link", "url"), ("", "radio"), ("x", "spotify")):
            with self.assertRaises(ms.Problem): ms.find(*bad)

    def test_youtube_says_when_it_is_not_set_up(self):
        old = ms.LIB; ms.LIB = "/nonexistent"
        try:
            with self.assertRaises(ms.Problem) as c: ms.find("song", "youtube")
            self.assertIn("not set up", str(c.exception))
        finally: ms.LIB = old


class Playing(unittest.TestCase):
    def test_command_keeps_the_audio_output_quotes_and_escapes_spaces(self):
        p = ms.Player()
        c = p.command("https://x/a b?c=1&d=2")
        self.assertEqual(c[:3], ["gst-launch-1.0", "-q", "playbin"])
        self.assertIn("uri=https://x/a%20b?c=1&d=2", c)
        self.assertIn('audio-sink="alsasink device=reachymini_audio_sink"', c)
        self.assertIn("audio-sink=fakesink", ms.Player(silent=True).command("http://x"))

    def test_token_is_made_once_and_kept_private(self):
        old = (ms.HOME, ms.TOKEN_FILE)
        with tempfile.TemporaryDirectory() as d:
            ms.HOME, ms.TOKEN_FILE = d, os.path.join(d, "t")
            try:
                a = ms.load_token(); b = ms.load_token()
                self.assertEqual(a, b); self.assertGreaterEqual(len(a), 20)
                self.assertEqual(oct(os.stat(ms.TOKEN_FILE).st_mode)[-3:], "600")
            finally: ms.HOME, ms.TOKEN_FILE = old


if __name__ == "__main__":
    unittest.main()
