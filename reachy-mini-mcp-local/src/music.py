"""Music for the robot: plays streams and files on the robot's own speaker, like a smart speaker.

The player runs ON the robot (GStreamer, already installed there) and is started over SSH, so it keeps
playing when the Mac sleeps and nothing streams through the Mac. It plays into the robot's shared ALSA
output `reachymini_audio_sink`, next to the daemon's own sounds.

Sources (each turns a request into something the robot can play):
  radio    a station name, found in the public Radio Browser directory (radio-browser.info)
  podcast  a show name, found with Apple's public search; plays the chosen episode from its RSS feed
  file     an audio file on this Mac, copied to the robot's /tmp first
  url      a direct link to a stream or audio file
  youtube  YouTube / YouTube Music, as audio only, using the yt-dlp tool if it is installed (see youtube())

Not here: Spotify (its audio is protected). Control commands: stop, pause, resume, status.
"""
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import urllib.parse
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from typing import Optional

import httpx

SINK = "reachymini_audio_sink"
DIR = "/tmp/deskmate_music"
MARK = "name=deskmate_music"            # appears on the player's command line so it can be found and stopped
PAT = "[n]ame=deskmate_music"           # the same, as a search pattern that cannot match its own command line
UA = {"User-Agent": "deskmate-music/0.1 (personal home robot)"}
RADIO_SERVERS = ["https://de1.api.radio-browser.info", "https://nl1.api.radio-browser.info",
                 "https://at1.api.radio-browser.info"]
AUDIO_EXT = {".mp3", ".m4a", ".aac", ".wav", ".flac", ".ogg", ".opus", ".oga"}


class MusicError(Exception):
    """Something the owner can be told in plain words."""


@dataclass
class Track:
    title: str
    uri: str                            # what the robot plays (http(s):// or file:///tmp/...)
    source: str
    local_path: Optional[str] = None    # a file on this Mac that must be copied to the robot first
    extra: dict = field(default_factory=dict)


def _target() -> str:
    return os.environ.get("REACHY_SSH_TARGET", "pollen@reachy-mini.local")


def _run(args, input=None, timeout=30):
    """Run a command on this Mac. A separate function so tests can replace it."""
    return subprocess.run(args, input=input, capture_output=True, text=True, timeout=timeout)


def _ssh(command: str, timeout=30) -> str:
    r = _run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", _target(), command], timeout=timeout)
    if r.returncode != 0 and not r.stdout.strip():
        raise MusicError("Could not reach the robot over SSH" + (f": {r.stderr.strip()[:160]}" if r.stderr else ""))
    return r.stdout


def _get_json(url: str, params=None):
    """GET and parse JSON. A separate function so tests can replace it."""
    r = httpx.get(url, params=params, headers=UA, timeout=15.0, follow_redirects=True)
    r.raise_for_status()
    return r.json()


def _get_text(url: str) -> str:
    r = httpx.get(url, headers=UA, timeout=20.0, follow_redirects=True)
    r.raise_for_status()
    return r.text


# ---- finding something to play ---------------------------------------------------------------

def radio(name: str, country: Optional[str] = None) -> Track:
    """The most-voted working station matching the name."""
    params = {"name": name, "hidebroken": "true", "order": "votes", "reverse": "true", "limit": "10"}
    if country:
        params["countrycode"] = country
    last = None
    for server in RADIO_SERVERS:
        try:
            stations = _get_json(f"{server}/json/stations/search", params)
            break
        except Exception as e:
            last, stations = e, None
    if stations is None:
        raise MusicError(f"The radio directory did not answer ({type(last).__name__}).")
    for s in stations:
        url = (s.get("url_resolved") or s.get("url") or "").strip()
        if url.startswith("http"):
            return Track(title=s.get("name", name).strip(), uri=url, source="radio",
                         extra={"codec": s.get("codec"), "bitrate": s.get("bitrate")})
    raise MusicError(f"No radio station found for '{name}'" + (f" in {country}." if country else "."))


def podcast(term: str, episode: int = 0) -> Track:
    """An episode of the first podcast matching the name; episode 0 is the newest."""
    found = _get_json("https://itunes.apple.com/search", {"media": "podcast", "term": term, "limit": "5"})
    shows = [r for r in found.get("results", []) if r.get("feedUrl")]
    if not shows:
        raise MusicError(f"No podcast found for '{term}'.")
    show = shows[0]
    items = ET.fromstring(_get_text(show["feedUrl"])).findall("./channel/item")
    items = [i for i in items if i.find("enclosure") is not None and i.find("enclosure").get("url")]
    if not items:
        raise MusicError(f"The podcast '{show.get('collectionName', term)}' has no playable episodes.")
    episode = max(0, min(episode, len(items) - 1))
    item = items[episode]
    title = (item.findtext("title") or "episode").strip()
    return Track(title=f"{show.get('collectionName', term)}: {title}", uri=item.find("enclosure").get("url"),
                 source="podcast", extra={"episode": episode, "episodes_available": len(items)})


def file(path: str) -> Track:
    path = os.path.abspath(os.path.expanduser(path))
    if not os.path.isfile(path):
        raise MusicError(f"There is no file at {path}.")
    ext = os.path.splitext(path)[1].lower()
    if ext not in AUDIO_EXT:
        raise MusicError(f"{ext or 'That file type'} is not an audio type I can play ({', '.join(sorted(AUDIO_EXT))}).")
    safe = re.sub(r"[^A-Za-z0-9._-]+", "_", os.path.basename(path))[:80]
    return Track(title=os.path.basename(path), uri=f"file://{DIR}/{safe}", source="file", local_path=path)


def url(link: str) -> Track:
    if not re.match(r"https?://\S+$", link.strip()):
        raise MusicError("That is not a web address I can play.")
    return Track(title=link.strip(), uri=link.strip(), source="url")


def _ytdlp() -> Optional[str]:
    found = os.environ.get("YTDLP") or shutil.which("yt-dlp")
    if not found:
        sibling = os.path.join(os.path.dirname(sys.executable), "yt-dlp")
        found = sibling if os.path.exists(sibling) else None
    return found


def youtube(query: str, music: bool = False) -> Track:
    """YouTube or YouTube Music as audio only, through yt-dlp (installed separately, at the owner's choice).

    Using it goes against YouTube's terms of service, and it breaks whenever YouTube changes. It cannot play
    paid-only, age-restricted or private content. The link it finds is tied to this network and expires.
    """
    tool = _ytdlp()
    if not tool:
        raise MusicError("YouTube needs the yt-dlp tool, which is not installed yet.")
    q = query.strip()
    if re.match(r"https?://", q):
        target, pick = q, ["--no-playlist"]
    elif music:   # yt-dlp cannot search YouTube Music itself (its search page redirects to a channel with no items),
        # so search YouTube for the official audio of the song. music.youtube.com links work as they are.
        target, pick = f"ytsearch1:{q} official audio", ["--no-playlist"]
    else:
        target, pick = f"ytsearch1:{q}", ["--no-playlist"]
    r = _run([tool, *pick, "--no-warnings", "--skip-download", "-f", "bestaudio[ext=m4a]/bestaudio",
              "--print", "%(title)s", "--print", "%(url)s", target], timeout=60)
    lines = [l for l in r.stdout.splitlines() if l.strip()]
    if r.returncode != 0 or len(lines) < 2 or not lines[-1].startswith("http"):
        raise MusicError("YouTube would not give me audio for that" + (f": {r.stderr.strip().splitlines()[-1][:160]}" if r.stderr.strip() else "."))
    return Track(title=lines[0], uri=lines[-1], source="youtube music" if music else "youtube")


def classify(query: str) -> str:
    q = query.strip()
    if re.match(r"https?://", q):
        return "youtube" if re.match(r"https?://([\w-]+\.)?(youtube\.com|youtu\.be)/", q) else "url"
    if os.path.isfile(os.path.expanduser(q)):
        return "file"
    return "radio"


def find(query: str, source: str = "auto", episode: int = 0) -> Track:
    source = classify(query) if source == "auto" else source
    if source == "radio":
        return radio(query)
    if source == "podcast":
        return podcast(query, episode)
    if source == "file":
        return file(query)
    if source == "url":
        return url(query)
    if source == "youtube":
        return youtube(query)
    if source in ("youtube_music", "youtube music"):
        return youtube(query, music=True)
    if source == "spotify":
        raise MusicError("Spotify is not built yet: its audio is protected, so it needs the robot set up as a Spotify Connect speaker.")
    raise MusicError(f"Unknown source '{source}'.")


# ---- playing on the robot ---------------------------------------------------------------------

def _player_command(uri: str) -> str:
    """The remote shell command that starts the player in the background and leaves it running."""
    sink = f'audio-sink="alsasink device={SINK}"'           # the inner quotes must reach gst-launch
    gst = (f"gst-launch-1.0 -q playbin {MARK} uri={shlex.quote(uri)} {shlex.quote(sink)} video-sink=fakesink")
    return f"nohup setsid {gst} > {DIR}/log 2>&1 < /dev/null &"


def play(track: Track, settle_s: float = 3.0) -> str:
    stop()
    if track.local_path:
        _ssh(f"mkdir -p {DIR}")
        r = _run(["scp", "-o", "BatchMode=yes", track.local_path, f"{_target()}:{DIR}/{os.path.basename(track.uri)}"], timeout=180)
        if r.returncode != 0:
            raise MusicError(f"Could not copy the file to the robot: {r.stderr.strip()[:160]}")
    state = json.dumps({"title": track.title, "source": track.source, "uri": track.uri})
    _ssh(f"mkdir -p {DIR}; echo {shlex.quote(state)} > {DIR}/now.json; {_player_command(track.uri)} sleep {settle_s}; "
         f"pgrep -f {shlex.quote(PAT)} > /dev/null && echo PLAYING || (echo FAILED; tail -n 5 {DIR}/log)", timeout=40)
    s = status()
    if not s["playing"]:
        raise MusicError("The robot could not play that" + (f": {s['log']}" if s.get("log") else "."))
    return f"Playing {track.title} ({track.source}) on the robot."


def _signal(sig: str) -> None:
    _ssh(f"pkill -{sig} -f {shlex.quote(PAT)}; true")


def stop() -> str:
    _ssh(f"pkill -CONT -f {shlex.quote(PAT)}; pkill -f {shlex.quote(PAT)}; rm -f {DIR}/now.json; true")
    return "Stopped."


def pause() -> str:
    _signal("STOP")
    return "Paused. (A live radio stream may skip ahead when resumed.)"


def resume() -> str:
    _signal("CONT")
    return "Resumed."


def status() -> dict:
    out = _ssh(f"P=$(pgrep -f {shlex.quote(PAT)} | head -1); "
               f"if [ -n \"$P\" ]; then echo \"STATE $(ps -o stat= -p $P | tr -d ' ')\"; else echo STATE none; fi; "
               f"cat {DIR}/now.json 2>/dev/null; echo LOG; tail -n 3 {DIR}/log 2>/dev/null")
    lines = out.splitlines()
    state = next((l.split(None, 1)[1] for l in lines if l.startswith("STATE ")), "none")
    now = {}
    for l in lines:
        if l.startswith("{"):
            try:
                now = json.loads(l)
            except ValueError:
                pass
    log = " ".join(l.strip() for l in lines[lines.index("LOG") + 1:] if l.strip() and "ERROR" in l.upper()) if "LOG" in lines else ""
    return {"playing": state != "none" and not state.startswith("T"), "paused": state.startswith("T"),
            "title": now.get("title"), "source": now.get("source"), "log": log[:200]}
