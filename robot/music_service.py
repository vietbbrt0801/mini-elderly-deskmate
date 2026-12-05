#!/usr/bin/env python3
"""Deskmate music service. Runs ON the robot (Python standard library only) and plays audio on its speaker.

A phone app (or anything on the home network) sends it requests; it finds the audio, plays it with the robot's
own GStreamer into the shared output `reachymini_audio_sink`, and keeps the state.

  POST /play     {"query": "VOV3", "source": "radio|podcast|url|youtube|youtube_music", "episode": 0}
  POST /stop /pause /resume
  POST /volume   {"level": 0-100}         (the robot's whole speaker volume, through its own daemon)
  GET  /status                            (what is playing, paused or not, volume, last error)
  GET  /health                            (no code needed; says only that the service is up)

Every request except /health must carry the secret code in the `X-Token` header. The code is made on first start
and kept in ~/deskmate/music_token (readable only by this user). Without it anyone on the same network could play
sound on the robot. Radio stations come from the public Radio Browser directory, podcasts from Apple's public
search and the show's RSS feed, YouTube through yt-dlp only if it has been installed in ~/deskmate/lib.

Run:  python3 music_service.py [--port 8780] [--silent]     (--silent sends the sound nowhere: for tests)
"""
import argparse
import hmac
import json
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
                        "-f", "bestaudio[ext=m4a]/bestaudio", "--print", "%(title)s", "--print", "%(url)s", target],
                       capture_output=True, text=True, timeout=60, env=env)
    lines = [l for l in r.stdout.splitlines() if l.strip()]
    if r.returncode != 0 or len(lines) < 2 or not lines[-1].startswith("http"):
        raise Problem("YouTube would not give me audio for that.")
    return {"title": lines[0], "uri": lines[-1], "source": "youtube music" if music else "youtube"}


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
            self.proc, self.track, self.paused = None, None, False
            self.error = ""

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

    def volume(self, level):
        level = max(0, min(100, int(level)))
        req = urllib.request.Request(self.daemon + "/volume/set", json.dumps({"volume": level}).encode(),
                                     {"Content-Type": "application/json"})
        try:
            return json.loads(urllib.request.urlopen(req, timeout=8).read()).get("volume", level)
        except Exception as e:
            raise Problem(f"Could not set the volume ({type(e).__name__}).")

    def status(self):
        try:
            vol = json.loads(urllib.request.urlopen(self.daemon + "/volume/current", timeout=5).read()).get("volume")
        except Exception:
            vol = None
        with self.lock:
            playing = self._alive()
            if self.proc is not None and not playing:      # it ended by itself (end of a file or a dropped stream)
                self.proc, self.track, self.paused = None, None, False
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


def make_handler(player, token, finder=find):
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
            if self.path == "/status":
                return self._send(200, {"ok": True, "status": player.status()})
            self._send(404, {"ok": False, "message": "Unknown request."})

        def do_POST(self):
            if not self._authorised():
                return self._send(401, {"ok": False, "message": "Wrong or missing code."})
            try:
                n = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(min(n, 10000)) or b"{}")
            except (ValueError, OSError):
                return self._send(400, {"ok": False, "message": "That request was not understood."})
            try:
                if self.path == "/play":
                    player.error = ""
                    track = finder(str(body.get("query", "")), body.get("source", "radio"), body.get("episode", 0))
                    player.play(track)
                    msg = f"Playing {track['title']}."
                elif self.path == "/stop":
                    player.stop(); msg = "Stopped."
                elif self.path == "/pause":
                    player.pause(); msg = "Paused."
                elif self.path == "/resume":
                    player.resume(); msg = "Resumed."
                elif self.path == "/volume":
                    msg = f"Volume is now {player.volume(body.get('level', 0))}."
                else:
                    return self._send(404, {"ok": False, "message": "Unknown request."})
            except Problem as e:
                return self._send(200, {"ok": False, "message": str(e), "status": player.status()})
            except Exception as e:                       # never let one bad request stop the service
                return self._send(500, {"ok": False, "message": f"Something went wrong ({type(e).__name__})."})
            self._send(200, {"ok": True, "message": msg, "status": player.status()})
    return H


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8780)
    ap.add_argument("--silent", action="store_true")
    a = ap.parse_args()
    token = load_token()
    player = Player(silent=a.silent)
    srv = ThreadingHTTPServer(("0.0.0.0", a.port), make_handler(player, token))
    print(f"deskmate music service on port {a.port}" + (" (silent)" if a.silent else "") + f"; code in {TOKEN_FILE}", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        player.stop()


if __name__ == "__main__":
    main()
