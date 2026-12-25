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
  POST /wifi/status | /wifi/scan | /wifi/connect {"ssid","password"}   (the robot's Wi-Fi; see Wifi)
  POST /settings/get | /settings/set {"announce": true|false}          (songs' title read out between songs)
  POST /admin/stats | /admin/test {"name"} | /admin/password {"current","new"}     (the app's advanced menu)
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
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import selftest
from telegram import Bot, Family, tidy
from wakeword import strip_marks, usable_phrase, words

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


# Voice of Vietnam, by its own addresses: the public directory is often down or lists dead copies. Most specific first;
# matched on the name without accent marks. Checked 19 December 2026.
VOV = "https://audio-lss.vov.vn/live/"
STATIONS = [
    (r"giao thong.*\b(sai gon|ho chi minh|hcm)\b|\bfm ?91\b", "VOV Giao thông TP.HCM",
     "https://play.vovgiaothong.vn/live/gthcm/playlist.m3u8"),
    (r"\b(vov|dai|kenh|radio) giao thong\b|^giao thong( ha noi)?$", "VOV Giao thông Hà Nội",
     "https://play.vovgiaothong.vn/live/gthn/playlist.m3u8"),
    (r"\bvov ?(2|hai)\b", "VOV2", VOV + "vov2.m3u8"),
    (r"\bvov ?(3|ba)\b", "VOV3", VOV + "vov3.m3u8"),
    (r"\bvov ?(1|mot)\b|^(dai )?vov$|^(dai )?tieng noi viet nam$|^(dai|radio|dai phat thanh|thoi su|dai thoi su)$", "VOV1",
     VOV + "vov1.m3u8"),
]


def known_station(name):
    plain = " ".join(strip_marks(w) for w in words(str(name)))
    return next(({"title": title, "uri": uri, "source": "radio"} for rx, title, uri in STATIONS if re.search(rx, plain)), None)


def find_radio(name):
    if known_station(name):
        return known_station(name)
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


def link_plays(url) -> bool:
    """False only if the server refuses the link; when in doubt let the player try."""
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"Range": "bytes=0-1023"}), timeout=8) as r:
            return bool(r.read(1))
    except urllib.error.HTTPError as e:
        return e.code not in (403, 404, 410)
    except Exception:
        return True


def find_youtube(query, music=False):
    if not os.path.isdir(os.path.join(LIB, "yt_dlp")):
        raise Problem("YouTube is not set up on the robot yet.")
    q = query.strip()
    if re.match(r"https?://", q):
        target = q
    else:
        target = f"ytsearch1:{q} official audio" if music else f"ytsearch1:{q}"
    env = dict(os.environ, PYTHONPATH=LIB)
    for _ in range(4):                       # about a third of the links it gives out are refused (403) for good: ask for another
        r = subprocess.run([sys.executable, "-m", "yt_dlp", "--no-playlist", "--no-warnings", "--skip-download",
                            "-f", "bestaudio[ext=m4a]/bestaudio", "--print", "%(id)s", "--print", "%(title)s",
                            "--print", "%(url)s", target],
                           capture_output=True, text=True, timeout=60, env=env)
        lines = [l for l in r.stdout.splitlines() if l.strip()]
        if r.returncode != 0 or len(lines) < 3 or not lines[-1].startswith("http"):
            raise Problem("YouTube would not give me audio for that.")
        if link_plays(lines[-1]):
            break
    else:
        raise Problem("YouTube refused to play that just now.")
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


# ---- the robot's Wi-Fi and the owner's settings ----------------------------------------------------

WEAK_SIGNAL = 35          # percent: below this the network is called weak
SLOW_S = 2.0              # connecting to Google takes longer than this: the network is called weak
STALE_S = 20


def split_nmcli(line):
    """nmcli's terse output: fields separated by ':' with '\\:' and '\\\\' for the characters themselves."""
    out, cur, esc = [], "", False
    for ch in line:
        if esc:
            cur, esc = cur + ch, False
        elif ch == "\\":
            esc = True
        elif ch == ":":
            out.append(cur)
            cur = ""
        else:
            cur += ch
    return out + [cur]


def current_wifi(run=None):
    """(name, signal 0-100) of the Wi-Fi the robot is joined to, or ("", 0)."""
    run = run or (lambda: subprocess.run(["nmcli", "-t", "-f", "IN-USE,SSID,SIGNAL", "dev", "wifi", "list"],
                                         capture_output=True, text=True, timeout=10).stdout)
    for line in run().splitlines():
        f = split_nmcli(line)
        if len(f) >= 3 and f[0].strip() == "*":
            return f[1], int(f[2] or 0)
    return "", 0


def probe_internet():
    """Seconds to open a connection to Google's Gemini server, or None if that fails."""
    t = time.monotonic()
    try:
        socket.create_connection(("generativelanguage.googleapis.com", 443), timeout=3).close()
    except OSError:
        return None
    return time.monotonic() - t


class Wifi:
    """What the robot knows about its connection. Looked up in the background at most every STALE_S seconds, so asking
    is always quick."""

    def __init__(self, read=current_wifi, probe=probe_internet, clock=time.monotonic):
        self.read, self.probe, self.clock = read, probe, clock
        self.value = {"ssid": "", "signal": 0, "online": None, "weak": False}
        self.at, self.busy, self.lock = None, False, threading.Lock()

    def refresh(self):
        try:
            ssid, signal_ = self.read()
        except Exception:
            ssid, signal_ = "", 0
        try:
            took = self.probe()
        except Exception:
            took = None
        weak = (bool(ssid) and signal_ < WEAK_SIGNAL) or took is None or took > SLOW_S
        with self.lock:
            self.value = {"ssid": ssid, "signal": signal_, "online": took is not None, "weak": weak}
            self.at, self.busy = self.clock(), False

    def snapshot(self):
        with self.lock:
            stale = not self.busy and (self.at is None or self.clock() - self.at > STALE_S)
            self.busy = self.busy or stale
            value = dict(self.value)
        if stale:
            threading.Thread(target=self.refresh, daemon=True).start()
        return value

    def invalidate(self):
        with self.lock:
            self.at = None


def daemon_call(method, path, params=None, timeout=15):
    """The robot's own control program, on this robot. The Wi-Fi password only ever travels here (localhost)."""
    base = DAEMON.removesuffix("/api") if path.startswith("/wifi/") else DAEMON     # the Wi-Fi addresses have no /api
    url = base + path + ("?" + urllib.parse.urlencode(params) if params else "")
    req = urllib.request.Request(url, data=b"" if method == "POST" else None, method=method)
    return json.loads(urllib.request.urlopen(req, timeout=timeout).read() or b"null")


class DevPrompt:
    """The AI's instructions (the "developer prompt"). The voice loop writes the built-in text; the advanced menu of the app
    may save its own in place of it, used from the next conversation."""
    LIMIT = 4000

    def __init__(self, folder=HOME):
        self.built_in = os.path.join(folder, "prompt_default.txt")
        self.own = os.path.join(folder, "prompt_custom.txt")

    @staticmethod
    def _read(path):
        try:
            with open(path, encoding="utf-8") as f:
                return f.read().strip()
        except OSError:
            return ""

    @staticmethod
    def _write(path, text):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)

    def publish(self, text):
        self._write(self.built_in, text)

    def custom(self):
        return self._read(self.own)

    def get(self):
        own = self.custom()
        return {"text": own or self._read(self.built_in), "custom": bool(own)}

    def set(self, text):
        """"" or the built-in text itself means: use the built-in one."""
        text = clean(text, self.LIMIT, lines=True)
        if text and text != self._read(self.built_in):
            self._write(self.own, text)
        elif os.path.exists(self.own):
            os.remove(self.own)
        return self.get()


# Waits the owner can change in the app (advanced menu): name -> (default, smallest, largest)
DELAYS = {"end_silence": (1.5, 1.0, 3.0),       # s of quiet before the person counts as finished (0.4 cut people off in the middle)
          "follow_up": (8.0, 3.0, 60.0),        # s it keeps listening after an answer
          "interrupt": (0.8, 0.3, 3.0),         # s of speech that stops the robot while it is talking
          "action": (0.0, 0.0, 10.0),           # s between "please wait" and doing what was asked
          "sleep": (0.0, 0.0, 30.0),            # s between the goodnight and the head going down
          "antenna_settle": (4.0, 1.0, 30.0),   # s asleep before a moved antenna counts
          "face_away": (5.0, 1.0, 120.0),       # minutes without a face before "someone came back"
          "face_gap": (60.0, 5.0, 480.0)}       # minutes without talk before greeting a face


YOU = ("bác", "ông", "bà", "cụ", "cô", "chú", "dì", "cậu", "mợ", "thím", "mệ", "anh", "chị")
ME = ("cháu", "con", "em")


class Settings:
    """Choices made in the phone app, kept on the robot."""
    DEFAULTS = {"announce": True, "wake": "xin chào",     # wake: the phrase that starts a conversation
                "antenna_wake": True,                      # moving an antenna wakes a sleeping robot
                "interrupt_wake": True, "interrupt_voice": True,    # cutting in while it talks
                "name": "", "age": 0,                      # who the robot talks with ("" and 0: not told)
                "you": "", "me": "",                       # how to address them, and what the robot calls itself ("": bác, cháu)
                "delays": {k: v[0] for k, v in DELAYS.items()}}

    def __init__(self, path=os.path.join(HOME, "settings.json")):
        self.path, self.lock = path, threading.Lock()
        self.data = dict(self.DEFAULTS)
        try:
            saved = json.load(open(path))
            self.data.update(self._valid(saved))
        except (OSError, ValueError):
            pass

    def _valid(self, values):
        out = {}
        for key in ("announce", "antenna_wake", "interrupt_wake", "interrupt_voice"):
            if key in values:
                out[key] = bool(values[key])
        if "name" in values:
            out["name"] = tidy(values["name"], 40)
        for key, allowed in (("you", YOU), ("me", ME)):
            if key in values:
                word = tidy(values[key], 10).lower()
                out[key] = word if word in allowed else ""
        if "age" in values:
            try:
                age = int(values["age"] or 0)
                out["age"] = age if 0 <= age <= 120 else 0
            except (TypeError, ValueError):
                pass
        if "wake" in values and usable_phrase(values["wake"]):
            out["wake"] = usable_phrase(values["wake"])
        if isinstance(values.get("delays"), dict):
            delays = dict(self.data["delays"])            # only the ones sent change
            for key, (_, low, high) in DELAYS.items():
                value = values["delays"].get(key)
                if isinstance(value, (int, float)) and not isinstance(value, bool) and value == value:
                    delays[key] = float(min(high, max(low, value)))
            out["delays"] = delays
        return out

    def get(self):
        with self.lock:
            return dict(self.data)

    def set(self, values):
        with self.lock:
            self.data.update(self._valid(values))
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            tmp = self.path + ".tmp"
            with open(tmp, "w") as f:
                json.dump(self.data, f)
            os.replace(tmp, self.path)
            return dict(self.data)


# ---- cleaning what arrives ---------------------------------------------------------------------

_UNSEEN = re.compile("[\\x00-\\x08\\x0b-\\x1f\\x7f-\\x9f\\u200b-\\u200f\\u202a-\\u202e\\u2066-\\u2069\\ufeff]")


def clean(value, limit, lines=False):
    """Text from outside: control and invisible direction characters removed, spaces tidied, cut to `limit` characters."""
    text = _UNSEEN.sub("" if lines else " ", "" if value is None else str(value)).replace("\r", "")
    if lines:
        text = "\n".join(line.rstrip() for line in text.split("\n")).strip()
    else:
        text = " ".join(text.split())
    return text[:limit]


# ---- the advanced menu: facts, self-tests, the login password -------------------------------------

STARTED = time.time()


def local_ips(run=None):
    """[(interface, address)] of this robot on the networks it is joined to."""
    run = run or (lambda: subprocess.run(["ip", "-4", "-o", "addr", "show", "scope", "global"],
                                         capture_output=True, text=True, timeout=5).stdout)
    out = []
    try:
        for line in run().splitlines():
            parts = line.split()
            if "inet" in parts and len(parts) > 3:
                out.append((parts[1], parts[parts.index("inet") + 1].split("/")[0]))
    except Exception:                                   # no `ip` command: ask the system which address it would use
        pass
    if not out:
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sk:
                sk.connect(("192.0.2.1", 9))            # nothing is sent: it only picks the outgoing interface
                out.append(("", sk.getsockname()[0]))
        except OSError:
            pass
    return out


def _read(path):
    try:
        return open(path).read()
    except OSError:
        return None


def machine_facts():
    """What the robot's computer says about itself (None where it cannot be read)."""
    facts = {}
    up = _read("/proc/uptime")
    facts["uptime_s"] = int(float(up.split()[0])) if up else None
    try:
        facts["load"] = [round(x, 2) for x in os.getloadavg()]
    except OSError:
        facts["load"] = None
    mem = {}
    for line in (_read("/proc/meminfo") or "").splitlines():
        k, _, v = line.partition(":")
        if k in ("MemTotal", "MemAvailable"):
            mem[k] = int(v.split()[0]) // 1024
    facts["memory_mb"] = {"total": mem.get("MemTotal"), "free": mem.get("MemAvailable")} if mem else None
    try:
        d = shutil.disk_usage(HOME if os.path.isdir(HOME) else "/")
        facts["disk_mb"] = {"total": d.total // 2**20, "free": d.free // 2**20}
    except OSError:
        facts["disk_mb"] = None
    t = _read("/sys/class/thermal/thermal_zone0/temp")
    facts["cpu_c"] = round(int(t) / 1000, 1) if t and t.strip().lstrip("-").isdigit() else None
    facts["python"] = sys.version.split()[0]
    try:
        import getpass
        facts["user"] = getpass.getuser()
    except Exception:
        facts["user"] = None
    facts["host"] = socket.gethostname()
    return facts


class Lockout:
    """At most `limit` failed password attempts in `window` seconds."""

    def __init__(self, limit=5, window=600, clock=time.monotonic):
        self.limit, self.window, self.clock, self.fails = limit, window, clock, []

    def locked(self):
        now = self.clock()
        self.fails = [t for t in self.fails if now - t < self.window]
        return len(self.fails) >= self.limit

    def fail(self):
        self.fails.append(self.clock())


def change_password(current, new, command=("passwd",), timeout=20):
    """Change this user's login password the way a person would at the keyboard: run `passwd` and answer its questions.
    The passwords go only into that program's terminal: never into arguments, files, logs or replies.
    Returns "ok", "wrong_current", "rejected" (too weak or the same) or "failed"."""
    import pty
    import select
    pid, fd = pty.fork()
    if pid == 0:                                       # the child becomes passwd
        os.environ["LC_ALL"] = "C"
        try:
            os.execvp(command[0], list(command))
        finally:
            os._exit(127)
    seen, said, dead = "", set(), time.time() + timeout
    try:
        while time.time() < dead:
            ready, _, _ = select.select([fd], [], [], 0.5)
            if not ready:
                continue
            try:
                chunk = os.read(fd, 1024)
            except OSError:
                break
            if not chunk:
                break
            seen = (seen + chunk.decode("utf-8", "replace").lower())[-400:]
            tail = seen.rstrip()
            if not tail.endswith(":"):
                continue
            if "retype" in tail or "again" in tail or "re-enter" in tail:
                answer, key = new, "retype"
            elif "current" in tail or "old" in tail:
                answer, key = current, "current"
            elif "new" in tail:
                answer, key = new, "new"
            else:
                continue
            if key in said:                            # asked again: it refused what we sent; give up
                break
            said.add(key)
            os.write(fd, (answer + "\n").encode())
            seen = ""
    finally:
        try:
            os.close(fd)
        except OSError:
            pass
        try:
            _, status = os.waitpid(pid, 0)
        except ChildProcessError:
            status = 1
    if os.WIFEXITED(status) and os.WEXITSTATUS(status) == 0:
        return "ok"
    return "wrong_current" if "current" in said and "new" not in said else "rejected" if "new" in said else "failed"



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
        self.enabled = lambda: True              # False: no waiting for an announcement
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
                self.until = self.clock() + (ANNOUNCE_S if self.listening() and self.enabled() else 0)

    def announcement(self):
        """The title waiting to be announced, else ""."""
        with self.lock:
            return self.track["title"] if self.track and self.enabled() and not self.said and not self.held else ""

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


def make_handler(player, token, finder=find, pair_seconds=PAIR_SECONDS, autoplay=None, memory=None, wifi=None,
                 settings=None, daemon=daemon_call, probe=None, passwd=None, devprompt=None, family=None):
    devprompt = devprompt or DevPrompt()
    family = family or Family(Bot(os.path.join(HOME, "telegram.json")))
    # Pairing: for a short time after the service starts, ONE phone may ask for the code, so nobody has to type it.
    pairing = {"until": time.monotonic() + pair_seconds, "lock": threading.Lock()}

    # The phone's "talk to me" button. The voice loop runs elsewhere and collects the tap by asking.
    talk = {"asked": None, "listener": None, "lock": threading.Lock()}
    testing = {"until": 0.0}       # a self-test is moving the robot: the voice loop holds the head still until then
    waiting_timers = {"items": [], "at": 0.0}     # what the voice loop has set for later, as it last reported it
    heard = {"woke": None, "hush": False}   # when the wake phrase was last heard; "end that conversation" from the app

    if autoplay is None:
        autoplay = Autoplay(player)
    autoplay.listening = lambda: talk["listener"] is not None and time.monotonic() - talk["listener"] < 10
    prepared = {"track": None}             # found by /queue, played by /start
    slept = {"at": 0}                      # when someone last told the robot to sleep (the phone must not wake it again)

    memory = memory or robot_memory()
    wifi = wifi or Wifi()
    settings = settings or Settings()
    probe = probe or probe_internet
    passwd = passwd or change_password
    lock_out, seen = Lockout(), {"requests": 0, "errors": 0, "last_error": ""}
    autoplay.enabled = lambda: settings.get()["announce"]

    def status():
        s, gap = player.status(), autoplay.waiting()
        if gap:
            s.update(playing=not gap[1], paused=gap[1], title=gap[0], source="youtube")
        s["slept"] = slept["at"]
        s["wifi"] = wifi.snapshot()
        return s

    class H(BaseHTTPRequestHandler):
        server_version = "deskmate-music"

        def log_message(self, fmt, *args):      # keep the terminal quiet; never log the code
            pass

        def _send(self, code, body):
            seen["requests"] += 1
            if code >= 400:
                seen["errors"] += 1
            data = json.dumps(body, ensure_ascii=False).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _wifi(self, body):
            """Wi-Fi requests. Nothing here may put the password into a reply or a log."""
            try:
                if self.path == "/wifi/status":
                    d, err = {}, None
                    try:
                        d = daemon("GET", "/wifi/status", timeout=5) or {}
                        err = (daemon("GET", "/wifi/error", timeout=5) or {}).get("error")
                    except Exception:
                        pass
                    return {"ok": True, "wifi": {**wifi.snapshot(), "mode": d.get("mode", ""),
                                                 "known": d.get("known_networks", []), "error": bool(err)}}
                if self.path == "/wifi/scan":
                    names = daemon("POST", "/wifi/scan_and_list", timeout=40) or []
                    return {"ok": True, "networks": [n for n in names if n][:30]}
                if self.path == "/wifi/connect":
                    ssid, password = clean(body.get("ssid", ""), 64), str(body.get("password", ""))[:200]
                    if not 1 <= len(ssid.encode()) <= 32:
                        return {"ok": False, "message": "bad_ssid"}
                    if password and not 8 <= len(password) <= 63:
                        return {"ok": False, "message": "bad_password"}
                    daemon("POST", "/wifi/reset_error", timeout=5)
                    daemon("POST", "/wifi/connect", {"ssid": ssid, "password": password}, timeout=10)
                    wifi.invalidate()
                    return {"ok": True, "message": "started"}
            except urllib.error.HTTPError as e:            # not str(e): that would hold the URL
                return {"ok": False, "message": "busy" if e.code == 409 else "daemon"}
            except Exception:
                return {"ok": False, "message": "daemon"}
            return {"ok": False, "message": "Unknown request."}

        def _admin(self, body):
            """The advanced menu. Nothing here returns the token, the password or the contents of any file."""
            if self.path == "/admin/stats":
                gap = autoplay.waiting()
                heard = talk["listener"]
                return {"ok": True, "stats": {
                    **machine_facts(), "ips": local_ips(), "wifi": wifi.snapshot(),
                    "service_up_s": int(time.time() - STARTED), "requests": seen["requests"], "errors": seen["errors"],
                    "last_error": seen["last_error"], "player": {k: v for k, v in player.status().items() if k != "url"},
                    "loop_seen_s": None if heard is None else int(time.monotonic() - heard),
                    "between_songs": bool(gap), "settings": settings.get(), "locked": lock_out.locked()}}
            if self.path == "/admin/test":
                return self._test(clean(body.get("name", ""), 20))
            if self.path == "/admin/password":
                current, new = str(body.get("current", ""))[:200], str(body.get("new", ""))[:200]
                if lock_out.locked():
                    return {"ok": False, "message": "locked"}
                if any(ord(c) < 32 or ord(c) == 127 for c in current + new) or not current:
                    return {"ok": False, "message": "bad_input"}
                if not 8 <= len(new) <= 64 or new == current:
                    return {"ok": False, "message": "weak"}
                try:
                    result = passwd(current, new)
                except Exception:
                    result = "failed"
                if result == "wrong_current":
                    lock_out.fail()
                return {"ok": result == "ok", "message": result}
            return {"ok": False, "message": "Unknown request."}

        def _test(self, name):
            """One self-test: {"ok", "detail", "ms"}. Moves and sounds are small."""
            def daemon_ok():
                daemon("GET", "/motors/status", timeout=5)
                return "Chương trình điều khiển robot đang chạy."
            def internet():
                took = probe()
                if took is None:
                    raise RuntimeError("Không ra được Internet.")
                return f"Ra được Google sau {took:.1f} giây."
            def speaker():
                daemon("POST", "/volume/test-sound", timeout=10)
                return "Đã phát âm thử. Hãy nghe xem robot có kêu không."
            def motors():
                if (daemon("GET", "/motors/status", timeout=5) or {}).get("mode") != "enabled":
                    raise RuntimeError("Robot đang ngủ (động cơ tắt). Gọi robot dậy rồi thử lại.")
                return "Động cơ đang bật."
            def loop():
                heard = talk["listener"]
                if heard is None or time.monotonic() - heard > 15:
                    raise RuntimeError("Chương trình trò chuyện không chạy.")
                return "Chương trình trò chuyện đang chạy."
            def memory_():
                if memory is None:
                    raise RuntimeError("Robot không có tệp trí nhớ.")
                return f"Đọc được trí nhớ ({len([l for l in memory.text().splitlines() if l.strip()])} dòng)."
            def wifi_():
                wifi.refresh()
                v = wifi.snapshot()
                if not v["ssid"]:
                    raise RuntimeError("Robot không nối Wi-Fi nào.")
                if v["weak"]:
                    raise RuntimeError(f"Wi-Fi “{v['ssid']}” yếu ({v['signal']}%).")
                return f"Wi-Fi “{v['ssid']}”, sóng {v['signal']}%."
            def gemini():
                key = bool(os.environ.get("GEMINI_API_KEY"))
                for folder in (HOME + "/app", os.path.dirname(os.path.abspath(__file__)), os.path.dirname(os.path.dirname(os.path.abspath(__file__)))):
                    try:
                        key = key or any(l.startswith("GEMINI_API_KEY=") and l.split("=", 1)[1].strip().strip("\"'")
                                         for l in open(os.path.join(folder, ".env")).read().splitlines())
                    except OSError:
                        pass
                if not key:
                    raise RuntimeError("Chưa có khoá Gemini trên robot.")
                return internet().replace("Ra được Google", "Có khoá Gemini và ra được Google")
            def disk():
                free = shutil.disk_usage(HOME if os.path.isdir(HOME) else "/").free // 2**20
                if free < 200:
                    raise RuntimeError(f"Còn trống {free} MB: sắp đầy.")
                return f"Còn trống {free} MB."
            tests = {"service": lambda: "Dịch vụ nhạc trả lời.", "daemon": daemon_ok, "internet": internet, "wifi": wifi_,
                     "speaker": speaker, "motors": motors, "loop": loop, "memory": memory_,
                     "gemini": gemini, "disk": disk}
            tests.update(selftest.tests(player, finder, memory, settings, daemon))        # the ones that use each part
            if name not in tests:
                return {"ok": False, "message": "Unknown request."}
            t = time.monotonic()
            testing["until"] = t + 30            # and 30 s after each test, so a whole run stays covered
            if not selftest.busy.acquire(timeout=40):            # one at a time: two tests must not move the robot at once
                ok, detail = False, "Đang chạy bài thử khác."
            else:
                try:
                    ok, detail = True, tests[name]()
                except Exception as e:
                    ok, detail = False, str(e) if isinstance(e, (RuntimeError, Problem)) else f"Không làm được ({type(e).__name__})."
                finally:
                    selftest.busy.release()
                    testing["until"] = time.monotonic() + 30
            return {"ok": True, "test": {"name": name, "ok": ok, "detail": detail, "ms": int((time.monotonic() - t) * 1000)}}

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
                                        "wake": settings.get()["wake"], "hush": heard.pop("hush", False),
                                        "family": family.waiting(), "ask_profile": heard.pop("profile", False),
                                        "antenna_wake": settings.get()["antenna_wake"],
                                        "delays": settings.get()["delays"],
                                        "interrupt_wake": settings.get()["interrupt_wake"],
                                        "interrupt_voice": settings.get()["interrupt_voice"],
                                        "playing": media_playing() or bool(gap and not gap[1]),
                                        "testing": time.monotonic() < testing["until"]})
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
                body = json.loads(self.rfile.read(min(n, 20000)) or b"{}")
            except (ValueError, OSError):
                return self._send(400, {"ok": False, "message": "That request was not understood."})
            if self.path in ("/memory/get", "/memory/set", "/memory/reset"):
                if memory is None:
                    return self._send(200, {"ok": False, "message": "This robot has no memory file."})
                if self.path != "/memory/get":
                    new = "" if self.path == "/memory/reset" else clean(body.get("text", ""), 3000, lines=True)
                    if not memory.set_text(new):
                        return self._send(200, {"ok": False, "message": "number"})
                return self._send(200, {"ok": True, "text": memory.text()})
            if self.path in ("/prompt/get", "/prompt/set"):
                text = body.get("text", "")
                return self._send(200, {"ok": True, **(devprompt.set(text if isinstance(text, str) else "")
                                                        if self.path.endswith("set") else devprompt.get())})
            if self.path in ("/settings/get", "/settings/set"):
                ago = None if heard["woke"] is None else round(time.monotonic() - heard["woke"], 1)
                if self.path.endswith("set") and "wake" in body and not usable_phrase(body["wake"]):
                    return self._send(200, {"ok": False, "message": "wake", "settings": settings.get()})
                return self._send(200, {"ok": True, "woke_s": ago,
                                        "settings": settings.set(body) if self.path.endswith("set") else settings.get()})
            if self.path.startswith("/telegram/"):
                what, bot = self.path.rsplit("/", 1)[1], family.bot
                if what == "token" and not bot.set_token(body.get("token", "")):
                    return self._send(200, {"ok": False, "message": "bad_token", **bot.public()})
                if what == "code":
                    bot.new_code()
                if what == "remove":
                    bot.remove(body.get("id"))
                if what == "test" and not bot.send("Robot Deskmate: tin nhắn thử."):
                    return self._send(200, {"ok": False, "message": "not_sent", **bot.public()})
                return self._send(200, {"ok": True, **bot.public()})
            if self.path.startswith("/family/"):
                what, text = self.path.rsplit("/", 1)[1], tidy(body.get("text"), 600)
                if what == "heard":
                    family.heard(body.get("id"))
                    return self._send(200, {"ok": True})
                now = time.strftime("%H:%M")
                sent = (family.reply(text) if what == "reply" else
                        family.alert(text) if what == "help" else
                        family.bot.send(f"Chưa xác nhận lời nhắc lúc {now}: {text}") if what == "missed" else 0)
                return self._send(200, {"ok": bool(sent), "sent": sent})
            if self.path == "/profile/ask":          # first run: the app asks the robot to ask for name and age
                if talk["listener"] is None or time.monotonic() - talk["listener"] > 15:
                    return self._send(200, {"ok": False, "message": "The voice loop is not running."})
                heard["profile"] = True
                return self._send(200, {"ok": True})
            if self.path in ("/woke", "/hush"):          # the voice loop heard the phrase / the app ends that conversation
                if self.path == "/woke":
                    heard["woke"] = time.monotonic()
                else:
                    heard["hush"] = True
                return self._send(200, {"ok": True})
            if self.path.startswith("/admin/"):
                return self._send(200, self._admin(body))
            if self.path.startswith("/wifi/"):
                return self._send(200, self._wifi(body))
            if self.path == "/timers/report":            # from the voice loop, every couple of seconds
                items = body.get("items") if isinstance(body.get("items"), list) else []
                waiting_timers["items"] = [{"in_s": max(0, int(i.get("in_s", 0))), "what": clean(i.get("what", ""), 40),
                                            "item": clean(i.get("item", ""), 300)} for i in items[:10] if isinstance(i, dict)]
                waiting_timers["at"] = time.monotonic()
                return self._send(200, {"ok": True})
            if self.path == "/timers":                   # for the app
                age = time.monotonic() - waiting_timers["at"]
                if not waiting_timers["at"] or age > 15:     # no voice loop: its timers are gone with it
                    return self._send(200, {"ok": False, "message": "The voice loop is not running."})
                return self._send(200, {"ok": True, "timers": [{**i, "in_s": max(0, int(i["in_s"] - age))}
                                                               for i in waiting_timers["items"]]})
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
                    source = body.get("source", "radio")
                    source = source if source in ("radio", "podcast", "url", "youtube", "youtube_music") else "radio"
                    try:
                        episode = max(0, min(50, int(body.get("episode", 0))))
                    except (TypeError, ValueError):
                        episode = 0
                    track = finder(clean(body.get("query", ""), 300), source, episode)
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


class Stamped:
    """Output with the date, time and time zone at the start of every line, for the log files."""

    def __init__(self, stream, clock=lambda: time.strftime("%Y-%m-%d %H:%M:%S%z ")):
        self.stream, self.clock, self.fresh = stream, clock, True

    def write(self, text):
        for piece in text.splitlines(keepends=True):
            if self.fresh and piece.strip():
                piece = self.clock() + re.sub(r"^\d\d:\d\d:\d\d ", "", piece)     # no second, shorter time
            self.stream.write(piece)
            self.fresh = piece.endswith("\n")
        return len(text)

    def __getattr__(self, name):
        return getattr(self.stream, name)


def main():
    sys.stdout, sys.stderr = Stamped(sys.stdout), Stamped(sys.stderr)
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8780)
    ap.add_argument("--silent", action="store_true")
    a = ap.parse_args()
    token = load_token()
    player = Player(silent=a.silent)
    autoplay = Autoplay(player).run()
    family = Family(Bot(os.path.join(HOME, "telegram.json")))
    family.run()
    srv = ThreadingHTTPServer(("0.0.0.0", a.port), make_handler(player, token, autoplay=autoplay, family=family))
    print(f"deskmate music service on port {a.port}" + (" (silent)" if a.silent else "") + f"; code in {TOKEN_FILE}", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        player.stop()


if __name__ == "__main__":
    main()
