#!/usr/bin/env python3
"""Deskmate music service. Runs ON the robot (Python standard library only) and plays audio on its speaker.

A phone app (or anything on the home network) sends it requests; it finds the audio, plays it with the robot's
own GStreamer into the shared output `reachymini_audio_sink`, and keeps the state.

  POST /play     {"query": "VOV3", "source": "radio|podcast|url|youtube|youtube_music", "episode": 0}
  POST /stop /pause /resume
  POST /volume   {"level": 0-100}         (slider position for the robot's whole speaker; see CURVE)
  POST /talk                             (phone button: ask the voice loop to start a conversation)
  GET  /talk/pending                     (the voice loop asks, every 2 s, whether the button was tapped)
  GET  /status                            (what is playing, paused or not, volume, last error)
  GET  /health                            (no code needed; says only that the service is up)

For 10 minutes after the service starts, one phone may fetch the code with POST /pair (then pairing closes).
Every request except /health and /pair must carry the secret code in the `X-Token` header. The code is made on first start
and kept in ~/deskmate/music_token (readable only by this user). Without it anyone on the same network could play
sound on the robot. Radio stations come from the public Radio Browser directory, podcasts from Apple's public
search and the show's RSS feed, YouTube through yt-dlp only if it has been installed in ~/deskmate/lib.

Run:  python3 music_service.py [--port 8780] [--silent]     (--silent sends the sound nowhere: for tests)
"""
import argparse
import hmac
import json
from pathlib import Path
import os
import re
import secrets
import signal
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HOME = os.path.expanduser("~/deskmate")
TOKEN_FILE = os.path.join(HOME, "music_token")
LOG_FILE = os.path.join(HOME, "music.log")
LIB = os.path.join(HOME, "lib")
SINK = "reachymini_audio_sink"
DAEMON = "http://localhost:8000/api"
UA = {"User-Agent": "deskmate-music/0.1 (personal home robot)"}
RADIO_SERVERS = ["https://de1.api.radio-browser.info", "https://nl1.api.radio-browser.info",
                 "https://at1.api.radio-browser.info"]


# The speaker's loudness rises slowly up to robot level 80 and steeply above it (measured 5 December 2026, five runs
# with a Mac microphone: rough), so the phone's slider is converted to robot levels. (slider, robot level):
CURVE = [(0, 0), (1, 40), (8, 50), (21, 60), (33, 70), (46, 80), (79, 90), (100, 100)]


def _interp(x, points):
    x = max(points[0][0], min(points[-1][0], x))
    for (a, b), (c, d) in zip(points, points[1:]):
        if x <= c:
            return round(b + (d - b) * (x - a) / (c - a))


def to_level(slider):
    return _interp(slider, CURVE)


def to_slider(level):
    return _interp(level, [(b, a) for a, b in CURVE])


class Problem(Exception):
    """Something the owner can be told in plain words."""


# ---- finding audio ---------------------------------------------------------------------------

def _fetch(url, params=None, data=None, timeout=15):
    if params:
        url += ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, data=data, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def find_radio(name):
    params = {"name": name, "hidebroken": "true", "order": "votes", "reverse": "true", "limit": "10"}
    stations, last = None, None
    for server in RADIO_SERVERS:
        try:
            stations = json.loads(_fetch(server + "/json/stations/search", params))
            break
        except Exception as e:
            last = e
    if stations is None:
        raise Problem(f"The radio directory did not answer ({type(last).__name__}).")
    for s in stations:
        u = (s.get("url_resolved") or s.get("url") or "").strip()
        if u.startswith("http"):
            return {"title": s.get("name", name).strip(), "uri": u, "source": "radio"}
    raise Problem(f"No radio station found for '{name}'.")


def find_podcast(term, episode=0):
    found = json.loads(_fetch("https://itunes.apple.com/search", {"media": "podcast", "term": term, "limit": "5"}))
    shows = [r for r in found.get("results", []) if r.get("feedUrl")]
    if not shows:
        raise Problem(f"No podcast found for '{term}'.")
    items = ET.fromstring(_fetch(shows[0]["feedUrl"], timeout=20)).findall("./channel/item")
    items = [i for i in items if i.find("enclosure") is not None and i.find("enclosure").get("url")]
    if not items:
        raise Problem("That podcast has no playable episodes.")
    item = items[max(0, min(int(episode), len(items) - 1))]
    return {"title": f"{shows[0].get('collectionName', term)}: {(item.findtext('title') or 'episode').strip()}",
            "uri": item.find("enclosure").get("url"), "source": "podcast"}


def find_url(link):
    if not re.match(r"https?://[^\s]+$", link.strip()):
        raise Problem("That is not a web address I can play.")
    return {"title": link.strip(), "uri": link.strip(), "source": "url"}


def find_youtube(query, music=False):
    if not os.path.isdir(os.path.join(LIB, "yt_dlp")):
        raise Problem("YouTube is not set up on the robot yet.")
    q = query.strip()
    if re.match(r"https?://", q):
        target = q
    else:
        target = f"ytsearch1:{q} official audio" if music else f"ytsearch1:{q}"
    env = dict(os.environ, PYTHONPATH=LIB)
    r = subprocess.run([sys.executable, "-m", "yt_dlp", "--no-playlist", "--no-warnings", "--skip-download",
                        "-f", "bestaudio[ext=m4a]/bestaudio", "--print", "%(id)s", "--print", "%(title)s",
                        "--print", "%(url)s", target],
                       capture_output=True, text=True, timeout=60, env=env)
    lines = [l for l in r.stdout.splitlines() if l.strip()]
    if r.returncode != 0 or len(lines) < 3 or not lines[-1].startswith("http"):
        raise Problem("YouTube would not give me audio for that.")
    return {"id": lines[-3], "title": lines[-2], "uri": lines[-1], "source": "youtube music" if music else "youtube"}


def related_youtube(video_id):
    """[(id, title)] of what YouTube itself would play after this one (its "mix" list)."""
    env = dict(os.environ, PYTHONPATH=LIB)
    r = subprocess.run([sys.executable, "-m", "yt_dlp", "--flat-playlist", "--playlist-end", "20", "--no-warnings",
                        "--print", "%(id)s\t%(title)s", f"https://www.youtube.com/watch?v={video_id}&list=RD{video_id}"],
                       capture_output=True, text=True, timeout=60, env=env)
    return [tuple(l.split("\t", 1)) for l in r.stdout.splitlines() if "\t" in l]


def find(query, source="radio", episode=0):
    source = (source or "radio").lower()
    if not query or not query.strip():
        raise Problem("Tell me what to play.")
    if source == "radio":
        return find_radio(query)
    if source == "podcast":
        return find_podcast(query, episode)
    if source == "url":
        return find_url(query)
    if source == "youtube":
        return find_youtube(query)
    if source in ("youtube_music", "youtube music"):
        return find_youtube(query, True)
    raise Problem(f"Unknown source '{source}'.")


# ---- the player --------------------------------------------------------------------------------

class Player:
    def __init__(self, silent=False, daemon=DAEMON):
        self.silent, self.daemon = silent, daemon
        self.proc, self.track, self.paused = None, None, False
        self.error = ""
        self.ended = None                      # a track that played to its end, not yet collected
        self.lock = threading.Lock()

    def command(self, uri):
        sink = "audio-sink=fakesink" if self.silent else f'audio-sink="alsasink device={SINK}"'
        # gst-launch joins its arguments and parses them again: spaces in the link would split it, and the
        # quotes around the audio output must reach it literally.
        return ["gst-launch-1.0", "-q", "playbin", "uri=" + uri.replace(" ", "%20"), sink, "video-sink=fakesink"]

    def _alive(self):
        return self.proc is not None and self.proc.poll() is None

    def _kill(self, sig):
        if self.proc is not None:
            try:
                os.killpg(os.getpgid(self.proc.pid), sig)
            except (ProcessLookupError, PermissionError):
                pass

    def stop(self):
        with self.lock:
            if self._alive():
                self._kill(signal.SIGCONT)
                self._kill(signal.SIGTERM)
                try:
                    self.proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    self._kill(signal.SIGKILL)
            self.proc, self.track, self.paused, self.ended = None, None, False, None
            self.error = ""

    def _reap(self):                            # call with the lock held
        if self.proc is not None and not self._alive():
            if self.proc.poll() == 0:
                self.ended = self.track
            self.proc, self.track, self.paused = None, None, False

    def take_ended(self):
        with self.lock:
            self._reap()
            track, self.ended = self.ended, None
            return track

    def play(self, track, settle=3.0):
        self.stop()
        with self.lock:
            self.error = ""
            os.makedirs(HOME, exist_ok=True)
            log = open(LOG_FILE, "wb")
            self.proc = subprocess.Popen(self.command(track["uri"]), stdout=log, stderr=log, stdin=subprocess.DEVNULL,
                                         start_new_session=True)
            self.track, self.paused = track, False
        time.sleep(settle)
        if not self._alive():
            try:
                tail = open(LOG_FILE, errors="replace").read().strip().splitlines()[-1:]
            except OSError:
                tail = []
            self.error = (tail[0] if tail else "it stopped straight away")[:200]
            with self.lock:
                self.proc, self.track = None, None
            raise Problem(f"The robot could not play that: {self.error}")

    def pause(self):
        with self.lock:
            if not self._alive():
                raise Problem("Nothing is playing.")
            self._kill(signal.SIGSTOP)
            self.paused = True

    def resume(self):
        with self.lock:
            if not self._alive():
                raise Problem("Nothing is playing.")
            self._kill(signal.SIGCONT)
            self.paused = False

    def volume(self, slider):
        slider = max(0, min(100, int(slider)))
        level = to_level(slider)
        req = urllib.request.Request(self.daemon + "/volume/set", json.dumps({"volume": level}).encode(),
                                     {"Content-Type": "application/json"})
        try:
            urllib.request.urlopen(req, timeout=8).read()
            self.chosen = slider
            return slider
        except Exception as e:
            raise Problem(f"Could not set the volume ({type(e).__name__}).")

    def status(self):
        try:
            vol = json.loads(urllib.request.urlopen(self.daemon + "/volume/current", timeout=5).read()).get("volume")
        except Exception:
            vol = None
        if vol is not None:        # report the slider position; rounding would otherwise move the phone's slider
            chosen = getattr(self, "chosen", None)
            vol = chosen if chosen is not None and abs(to_level(chosen) - vol) <= 1 else to_slider(vol)
        with self.lock:
            playing = self._alive()
            self._reap()                                   # it may have ended by itself (end of a file, dropped stream)
            return {"playing": playing and not self.paused, "paused": playing and self.paused,
                    "title": (self.track or {}).get("title"), "source": (self.track or {}).get("source"),
                    "volume": vol, "error": self.error}


# ---- the web interface -------------------------------------------------------------------------

def load_token():
    os.makedirs(HOME, exist_ok=True)
    if not os.path.exists(TOKEN_FILE):
        fd = os.open(TOKEN_FILE, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(secrets.token_urlsafe(18))
    return open(TOKEN_FILE).read().strip()


PAIR_SECONDS = 600


ANNOUNCE_S = 20           # longest wait for the voice loop to announce the next song


class Autoplay:
    """When a YouTube song ends, the next one from YouTube's mix is fetched, offered to the voice loop to announce, and
    then played. Pausing or stopping in between is honoured."""

    def __init__(self, player, find=None, related=None, listening=lambda: False, clock=time.monotonic):
        self.player, self.listening, self.clock = player, listening, clock
        self.find = find or (lambda vid: find_youtube(f"https://www.youtube.com/watch?v={vid}"))
        self.related = related or related_youtube
        self.lock = threading.Lock()
        self.queue, self.seen, self.track, self.until, self.held, self.said, self.round = [], [], None, 0, False, False, 0

    def cancel(self):
        """Something else was asked for: forget the queue."""
        with self.lock:
            self.round += 1
            self.queue, self.seen, self.track, self.held = [], [], None, False

    def tick(self):
        with self.lock:
            track, round_ = self.track, self.round
        if track is None:
            ended = self.player.take_ended()
            if ended and ended.get("id") and ended.get("source", "").startswith("youtube"):
                self._prepare(ended, round_)
            return
        with self.lock:
            if self.held or not (self.said or self.clock() >= self.until) or self.round != round_:
                return
            self.track = None
        self.player.play(track)

    def _prepare(self, ended, round_):
        self.seen.append(ended["id"])
        self.queue = [(v, t) for v, t in self.queue if v not in self.seen] or [
            (v, t) for v, t in self.related(ended["id"]) if v not in self.seen]
        if not self.queue:
            return
        track = self.find(self.queue.pop(0)[0])
        with self.lock:
            if self.round == round_:
                self.track, self.said, self.held = track, False, False
                self.until = self.clock() + (ANNOUNCE_S if self.listening() else 0)

    def announcement(self):
        """The title waiting to be announced, else ""."""
        with self.lock:
            return self.track["title"] if self.track and not self.said and not self.held else ""

    def announced(self):
        with self.lock:
            self.said = True

    def pause(self) -> bool:
        with self.lock:
            if self.track:
                self.held = True
            return self.track is not None

    def resume(self) -> bool:
        with self.lock:
            if self.track:
                self.held = False
            return self.track is not None

    def waiting(self):
        """(title, held) while between two songs, else None."""
        with self.lock:
            return (self.track["title"], self.held) if self.track else None

    def run(self):
        def work():
            while True:
                time.sleep(1)
                try:
                    self.tick()
                except Exception as e:
                    self.player.error = f"autoplay: {type(e).__name__}"
        threading.Thread(target=work, daemon=True).start()
        return self


def media_playing(listing=None) -> bool:
    """Is any of our players making sound right now (this service's, or one started by voice)? Paused does not count."""
    if listing is None:
        listing = subprocess.run(["ps", "-eo", "stat=,args="], capture_output=True, text=True, timeout=5).stdout
    return any("name=deskmate_music" in line and "gst-launch" in line and not line.lstrip().startswith(("T", "Z"))
               for line in listing.splitlines())


def robot_memory():
    """The voice loop's memory file: its code is beside us on a computer, under app/robot on the robot."""
    here = Path(__file__).resolve().parent
    for folder in (here, here / "app" / "robot"):
        if (folder / "memory.py").exists():
            sys.path.append(str(folder))
            from memory import Memory
            return Memory()
    return None


def make_handler(player, token, finder=find, pair_seconds=PAIR_SECONDS, autoplay=None, memory=None):
    # Pairing: for a short time after the service starts, ONE phone may ask for the code, so nobody has to type it.
    pairing = {"until": time.monotonic() + pair_seconds, "lock": threading.Lock()}

    # The phone's "talk to me" button. The voice loop runs elsewhere and collects the tap by asking.
    talk = {"asked": None, "listener": None, "lock": threading.Lock()}

    if autoplay is None:
        autoplay = Autoplay(player)
    autoplay.listening = lambda: talk["listener"] is not None and time.monotonic() - talk["listener"] < 10
    prepared = {"track": None}             # found by /queue, played by /start
    slept = {"at": 0}                      # when someone last told the robot to sleep (the phone must not wake it again)

    memory = memory or robot_memory()

    def status():
        s, gap = player.status(), autoplay.waiting()
        if gap:
            s.update(playing=not gap[1], paused=gap[1], title=gap[0], source="youtube")
        s["slept"] = slept["at"]
        return s

    class H(BaseHTTPRequestHandler):
        server_version = "deskmate-music"

        def log_message(self, fmt, *args):      # keep the terminal quiet; never log the code
            pass

        def _send(self, code, body):
            data = json.dumps(body, ensure_ascii=False).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _authorised(self):
            return hmac.compare_digest(self.headers.get("X-Token", ""), token)

        def do_GET(self):
            if self.path == "/health":
                return self._send(200, {"ok": True, "service": "deskmate-music"})
            if not self._authorised():
                return self._send(401, {"ok": False, "message": "Wrong or missing code."})
            if self.path == "/talk/pending":
                with talk["lock"]:
                    now = talk["listener"] = time.monotonic()
                    pending = talk["asked"] is not None and now - talk["asked"] < 20
                    talk["asked"] = None
                gap = autoplay.waiting()
                return self._send(200, {"ok": True, "pending": pending, "announce": autoplay.announcement(),
                                        "playing": media_playing() or bool(gap and not gap[1])})
            if self.path == "/status":
                return self._send(200, {"ok": True, "status": status()})
            self._send(404, {"ok": False, "message": "Unknown request."})

        def do_POST(self):
            if self.path == "/pair":
                with pairing["lock"]:
                    if time.monotonic() >= pairing["until"]:
                        return self._send(403, {"ok": False, "message": "Pairing is closed. Restart the music service."})
                    pairing["until"] = 0
                return self._send(200, {"ok": True, "token": token})
            if not self._authorised():
                return self._send(401, {"ok": False, "message": "Wrong or missing code."})
            try:
                n = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(min(n, 10000)) or b"{}")
            except (ValueError, OSError):
                return self._send(400, {"ok": False, "message": "That request was not understood."})
            if self.path in ("/memory/get", "/memory/set", "/memory/reset"):
                if memory is None:
                    return self._send(200, {"ok": False, "message": "This robot has no memory file."})
                if self.path != "/memory/get":
                    new = "" if self.path == "/memory/reset" else str(body.get("text", ""))
                    if not memory.set_text(new):
                        return self._send(200, {"ok": False, "message": "number"})
                return self._send(200, {"ok": True, "text": memory.text()})
            if self.path == "/talk":
                with talk["lock"]:
                    now = time.monotonic()
                    if talk["listener"] is None or now - talk["listener"] > 15:
                        return self._send(200, {"ok": False, "message": "The voice loop is not running."})
                    talk["asked"] = now
                return self._send(200, {"ok": True, "message": "The robot will start talking."})
            try:
                if self.path in ("/play", "/queue"):
                    player.error = ""
                    track = finder(str(body.get("query", "")), body.get("source", "radio"), body.get("episode", 0))
                    if self.path == "/queue":
                        prepared["track"] = track
                        return self._send(200, {"ok": True, "message": "Ready.", "title": track["title"]})
                    autoplay.cancel()
                    player.play(track)
                    msg = f"Playing {track['title']}."
                elif self.path == "/start":
                    track, prepared["track"] = prepared["track"], None
                    if not track:
                        raise Problem("Nothing is waiting to play.")
                    autoplay.cancel()
                    player.play(track)
                    msg = f"Playing {track['title']}."
                elif self.path == "/slept":
                    slept["at"] = int(time.time() * 1000); msg = "Noted."
                elif self.path == "/announced":
                    autoplay.announced(); msg = "Noted."
                elif self.path == "/stop":
                    autoplay.cancel(); player.stop(); msg = "Stopped."
                elif self.path == "/pause":
                    if not autoplay.pause():
                        player.pause()
                    msg = "Paused."
                elif self.path == "/resume":
                    if not autoplay.resume():
                        player.resume()
                    msg = "Resumed."
                elif self.path == "/volume":
                    msg = f"Volume is now {player.volume(body.get('level', 0))}."
                else:
                    return self._send(404, {"ok": False, "message": "Unknown request."})
            except Problem as e:
                return self._send(200, {"ok": False, "message": str(e), "status": status()})
            except Exception as e:                       # never let one bad request stop the service
                return self._send(500, {"ok": False, "message": f"Something went wrong ({type(e).__name__})."})
            self._send(200, {"ok": True, "message": msg, "status": status()})
    return H


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8780)
    ap.add_argument("--silent", action="store_true")
    a = ap.parse_args()
    token = load_token()
    player = Player(silent=a.silent)
    autoplay = Autoplay(player).run()
    srv = ThreadingHTTPServer(("0.0.0.0", a.port), make_handler(player, token, autoplay=autoplay))
    print(f"deskmate music service on port {a.port}" + (" (silent)" if a.silent else "") + f"; code in {TOKEN_FILE}", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        player.stop()


if __name__ == "__main__":
    main()
