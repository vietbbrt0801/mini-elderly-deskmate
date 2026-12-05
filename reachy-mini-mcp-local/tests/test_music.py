import json, os, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
import music
from music import MusicError, Track


class Fake:
    """Replaces the network and the ssh/scp calls."""
    def __init__(self):
        self.json, self.text, self.calls, self.out = {}, {}, [], {}

    def get_json(self, url, params=None):
        for k, v in self.json.items():
            if k in url:
                if isinstance(v, Exception): raise v
                return v
        raise AssertionError("unexpected " + url)

    def get_text(self, url): return self.text[url]

    def run(self, args, input=None, timeout=30):
        self.calls.append(args)
        class R: pass
        r = R(); r.returncode, r.stdout, r.stderr = 0, "", ""
        joined = " ".join(args)
        for k, v in self.out.items():
            if k in joined:
                r.stdout = v
        return r


class Base(unittest.TestCase):
    def setUp(self):
        self.f = Fake()
        self._old = (music._get_json, music._get_text, music._run)
        music._get_json, music._get_text, music._run = self.f.get_json, self.f.get_text, self.f.run

    def tearDown(self):
        music._get_json, music._get_text, music._run = self._old


class Finding(Base):
    def test_classify(self):
        self.assertEqual(music.classify("https://www.youtube.com/watch?v=x"), "youtube")
        self.assertEqual(music.classify("https://youtu.be/x"), "youtube")
        self.assertEqual(music.classify("https://music.youtube.com/watch?v=x"), "youtube")
        self.assertEqual(music.classify("https://example.com/live.mp3"), "url")
        self.assertEqual(music.classify("VOV3"), "radio")
        with tempfile.NamedTemporaryFile(suffix=".mp3") as t:
            self.assertEqual(music.classify(t.name), "file")

    def test_radio_takes_the_first_working_station(self):
        self.f.json["radio-browser"] = [{"name": "Broken", "url_resolved": ""}, {"name": " VOV3 ", "url_resolved": "https://a/b.m3u8", "codec": "AAC", "bitrate": 72}]
        t = music.radio("vov3", "VN")
        self.assertEqual((t.title, t.uri, t.source), ("VOV3", "https://a/b.m3u8", "radio"))

    def test_radio_falls_back_to_another_directory_server(self):
        calls = []
        def flaky(url, params=None):
            calls.append(url)
            if len(calls) == 1: raise OSError("down")
            return [{"name": "X", "url_resolved": "http://x/stream"}]
        music._get_json = flaky
        self.assertEqual(music.radio("x").uri, "http://x/stream"); self.assertEqual(len(calls), 2)

    def test_radio_nothing_found_and_directory_down(self):
        self.f.json["radio-browser"] = []
        with self.assertRaises(MusicError): music.radio("zzz")
        self.f.json["radio-browser"] = OSError("down")
        with self.assertRaises(MusicError) as c: music.radio("zzz")
        self.assertIn("did not answer", str(c.exception))

    def test_podcast_picks_the_episode_asked_for(self):
        self.f.json["itunes"] = {"results": [{"collectionName": "Chuyện Nhỏ"}, {"collectionName": "Show", "feedUrl": "https://feed/x.xml"}]}
        self.f.text["https://feed/x.xml"] = ("<rss><channel>"
            "<item><title>New</title><enclosure url='https://cdn/new.mp3'/></item>"
            "<item><title>Skipped: no audio</title></item>"
            "<item><title>Old</title><enclosure url='https://cdn/old.mp3'/></item></channel></rss>")
        newest = music.podcast("show")
        self.assertEqual((newest.uri, newest.title), ("https://cdn/new.mp3", "Show: New"))
        self.assertEqual(music.podcast("show", 1).uri, "https://cdn/old.mp3")
        self.assertEqual(music.podcast("show", 99).uri, "https://cdn/old.mp3")     # clamped
        self.f.json["itunes"] = {"results": []}
        with self.assertRaises(MusicError): music.podcast("nothing")

    def test_file_checks(self):
        with tempfile.NamedTemporaryFile(suffix=".mp3", prefix="bài hát ") as t:
            tr = music.file(t.name)
            self.assertTrue(tr.uri.startswith("file:///tmp/deskmate_music/")); self.assertNotIn(" ", tr.uri)
            self.assertEqual(tr.local_path, t.name)
        with self.assertRaises(MusicError): music.file("/no/such/file.mp3")
        with tempfile.NamedTemporaryFile(suffix=".exe") as t:
            with self.assertRaises(MusicError): music.file(t.name)

    def test_url(self):
        self.assertEqual(music.url("https://x/y.mp3").uri, "https://x/y.mp3")
        with self.assertRaises(MusicError): music.url("not a link")

    def test_youtube_needs_the_tool_and_parses_its_output(self):
        old = music._ytdlp; music._ytdlp = lambda: None
        try:
            with self.assertRaises(MusicError) as c: music.youtube("song")
            self.assertIn("not installed", str(c.exception))
        finally:
            music._ytdlp = old
        music._ytdlp = lambda: "/bin/yt-dlp"
        try:
            self.f.out["ytsearch1:"] = "Some Song\nhttps://rr1.googlevideo.com/videoplayback?x=1\n"
            t = music.youtube("some song")
            self.assertEqual((t.title, t.source), ("Some Song", "youtube")); self.assertTrue(t.uri.startswith("https://rr1"))
            self.f.out["official audio"] = "Track\nhttps://rr2.googlevideo.com/v\n"
            self.assertEqual(music.youtube("a", music=True).source, "youtube music")
            self.f.out = {}
            with self.assertRaises(MusicError): music.youtube("nothing")
        finally:
            music._ytdlp = old

    def test_find_routes_by_source_and_refuses_spotify(self):
        self.f.json["radio-browser"] = [{"name": "R", "url_resolved": "http://r"}]
        self.assertEqual(music.find("anything").source, "radio")
        self.assertEqual(music.find("https://x/a.mp3").source, "url")
        with self.assertRaises(MusicError) as c: music.find("x", "spotify")
        self.assertIn("Spotify", str(c.exception))
        with self.assertRaises(MusicError): music.find("x", "nonsense")


class Playing(Base):
    def test_player_command_keeps_the_inner_quotes_and_quotes_the_link(self):
        cmd = music._player_command("https://x/a b?c=1&d=2")
        self.assertIn("nohup setsid gst-launch-1.0 -q playbin name=deskmate_music", cmd)
        self.assertIn("'https://x/a b?c=1&d=2'", cmd)                              # one safe shell word
        self.assertIn("""'audio-sink="alsasink device=reachymini_audio_sink"'""", cmd)  # the quotes gst-launch needs
        self.assertTrue(cmd.endswith("&"))

    def test_play_starts_after_stopping_the_old_one_and_checks_it_is_running(self):
        self.f.out["pgrep -f"] = "STATE S\n{\"title\": \"T\", \"source\": \"radio\", \"uri\": \"u\"}\nLOG\n"
        msg = music.play(Track("T", "https://x/s", "radio"), settle_s=0)
        self.assertIn("Playing T", msg)
        cmds = [c[-1] for c in self.f.calls]
        self.assertIn("pkill", cmds[0])                                            # the old one is stopped first
        self.assertTrue(any("playbin name=deskmate_music" in c for c in cmds))

    def test_play_reports_the_robots_error(self):
        self.f.out["pgrep -f"] = "STATE none\nLOG\nERROR: from element souphttpsrc0: Could not resolve server name.\n"
        with self.assertRaises(MusicError) as c: music.play(Track("T", "https://x/s", "url"), settle_s=0)
        self.assertIn("Could not resolve", str(c.exception))

    def test_a_file_is_copied_first(self):
        self.f.out["pgrep -f"] = "STATE S\nLOG\n"
        with tempfile.NamedTemporaryFile(suffix=".mp3") as t:
            music.play(music.file(t.name), settle_s=0)
        self.assertTrue(any(c[0] == "scp" and c[-1].startswith("pollen@reachy-mini.local:/tmp/deskmate_music/") for c in self.f.calls))

    def test_status_reading(self):
        self.f.out["pgrep -f"] = "STATE S\n{\"title\": \"VOV3\", \"source\": \"radio\"}\nLOG\n"
        s = music.status(); self.assertEqual((s["playing"], s["paused"], s["title"]), (True, False, "VOV3"))
        self.f.out["pgrep -f"] = "STATE T\n{\"title\": \"VOV3\", \"source\": \"radio\"}\nLOG\n"
        s = music.status(); self.assertEqual((s["playing"], s["paused"]), (False, True))
        self.f.out["pgrep -f"] = "STATE none\nLOG\n"
        s = music.status(); self.assertEqual((s["playing"], s["paused"], s["title"]), (False, False, None))

    def test_pause_and_resume_send_the_right_signals(self):
        music.pause(); music.resume(); music.stop()
        cmds = [c[-1] for c in self.f.calls]
        self.assertIn("pkill -STOP", cmds[0]); self.assertIn("pkill -CONT", cmds[1]); self.assertIn("pkill -f", cmds[2])

    def test_ssh_failure_is_explained(self):
        def bad(args, input=None, timeout=30):
            class R: returncode, stdout, stderr = 255, "", "Permission denied"
            return R()
        music._run = bad
        with self.assertRaises(MusicError) as c: music.stop()
        self.assertIn("SSH", str(c.exception))


if __name__ == "__main__":
    unittest.main()
