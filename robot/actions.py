"""The ONLY things the model may make happen (Gemini "function calling"). A fixed list: no free-form commands.

Music is started after the robot has finished talking, and paused while a conversation is on so it is not heard as speech.
Music plays on the real robot over ssh (reachy-mini-mcp-local/src/music.py), so it is not available in the simulator.
"""
import json
import math
import os
import sys
import threading
import time
import urllib.request
from pathlib import Path

import config
from music_service import to_level   # the robot's own scale is not even: 50 on it is nearly silent

ROOT = Path(__file__).resolve().parents[1]


def _fn(name, description, required=(), **props):
    d = {"name": name, "description": description}
    if props:
        d["parameters"] = {"type": "OBJECT", "properties": props, "required": list(required)}
    return d


S = {"type": "STRING"}
DECLARATIONS = [
    _fn("remember", "Ghi nhớ lâu dài một điều, chỉ khi người dùng nhờ hoặc đồng ý.", ["fact"], fact=S),
    _fn("forget", "Xoá điều đã ghi nhớ có chứa cụm từ này; dùng * để xoá tất cả khi người dùng yêu cầu rõ.", ["about"], about=S),
    _fn("play_music", "Mở nhạc hoặc đài trên robot.", ["query"], query=S,
        source={"type": "STRING", "enum": ["radio", "youtube"]}),
    _fn("stop_music", "Tắt nhạc."),
    _fn("set_volume", "Đặt âm lượng loa robot theo thang như thanh trượt trên điện thoại: 10 là rất nhỏ, 50 là vừa (một nửa), 100 là to nhất.", ["level"], level={"type": "INTEGER"}),
    _fn("wifi_info", "Cho biết robot đang nối Wi-Fi nào và sóng mạnh hay yếu. Gọi khi người dùng hỏi robot đang dùng Wi-Fi nào, "
                     "mạng nào, hoặc mạng có tốt không. Không đổi được Wi-Fi bằng giọng nói."),
    _fn("move_head", "Quay đầu robot sang một hướng để nhìn. KHÔNG dùng để nghỉ hay hạ đầu nghỉ (dùng go_to_sleep).", ["direction"],
        direction={"type": "STRING", "enum": ["left", "right", "up", "down", "center"]}),
    _fn("wiggle_antennas", "Vẫy hai ăng-ten cho vui."),
    _fn("go_to_sleep", "Robot hạ đầu về tư thế nghỉ và đi ngủ. Luôn gọi khi người dùng bảo robot đi ngủ, nghỉ đi, nghỉ ngơi đi, "
                       "hạ đầu xuống, cúi đầu xuống nghỉ, về tư thế nghỉ, or 'go to sleep', 'rest', 'lower your head'."),
]
HEADS = {"left": (0, 25), "right": (0, -25), "up": (-18, 0), "down": (18, 0), "center": (0, 0)}   # pitch, yaw degrees


def _music_module():
    sys.path.append(str(ROOT / "reachy-mini-mcp-local" / "src"))
    tool = ROOT / "env_mcp" / "bin" / "yt-dlp"
    if tool.exists():
        os.environ.setdefault("YTDLP", str(tool))
    import music
    return music


def describe_wifi(w) -> str:
    """The Wi-Fi as a sentence for the model to say. w is the music service's wifi dict, or None."""
    if not w:
        return "Không kiểm tra được Wi-Fi lúc này."
    if not w.get("ssid"):
        return "Robot không nối Wi-Fi nào." + ("" if w.get("online") else " Hiện không ra được Internet.")
    level = "mạnh" if w.get("signal", 0) >= 65 else "vừa" if w.get("signal", 0) >= 35 else "yếu"
    out = f"Robot đang nối Wi-Fi tên '{w['ssid']}', sóng {level} ({w.get('signal', 0)} phần trăm)."
    if w.get("online") is False:
        out += " Hiện không ra được Internet."
    elif w.get("weak"):
        out += " Mạng đang yếu nên robot có thể trả lời chậm."
    return out


class ServiceMusic:
    """Music started from the phone app plays through the music service on the robot: pause it for a conversation."""

    def __init__(self, host: str, token: str, call=None):
        self.base, self.token, self.call = f"http://{host}:8780", token, call or self._http
        self.paused = False

    def _http(self, path, body=None):
        req = urllib.request.Request(self.base + path, None if body is None else json.dumps(body).encode(),
                                     {"Content-Type": "application/json", "X-Token": self.token})
        return json.loads(urllib.request.urlopen(req, timeout=8).read())

    def pause(self):
        if self.call("/status")["status"].get("playing"):
            self.call("/pause", {})
            self.paused = True

    def resume(self):
        if self.paused:
            self.paused = False
            self.call("/resume", {})

    def stop(self):
        self.paused = False
        self.call("/stop", {})

    def volume(self, level):
        """Set it through the service, which remembers the slider number: the phone then shows exactly that."""
        if not self.call("/volume", {"level": level}).get("ok"):
            raise RuntimeError("volume")

    def wifi(self) -> dict:
        return self.call("/wifi/status", {}).get("wifi") or {}

    def weak(self) -> bool:
        """True when the robot's own network is weak or cannot reach the internet. Never raises."""
        try:
            return bool(self.wifi().get("weak"))
        except Exception:
            return False

    def slept(self):
        self.call("/slept", {})

    def queue(self, query, source) -> str:
        r = self.call("/queue", {"query": query, "source": source})
        if not r.get("ok"):
            raise RuntimeError(r.get("message", "not found"))
        return r["title"]

    def start(self):
        self.paused = False
        r = self.call("/start", {})
        if not r.get("ok"):
            raise RuntimeError(r.get("message", "could not play"))


class Actions:
    def __init__(self, host, memory, sim=False, log=print, post=None, music=None, sleep=time.sleep, get=None):
        self.api, self.memory, self.sim, self.log, self.sleep = f"http://{host}:8000/api", memory, sim, log, sleep
        self._post, self._music = post or self._http, music
        self._get = get or (lambda path: urllib.request.urlopen(self.api + path, timeout=5).read())
        os.environ.setdefault("REACHY_SSH_TARGET", f"pollen@{host}")
        self.pending = None            # a track waiting for the robot to stop talking
        self.playing = False
        self.held = False              # we paused the voice-requested music and must resume it
        self.just_started = False      # music began: the conversation should end so it can play
        self.service = None            # ServiceMusic, when the robot's music service can be reached
        self.sleep_pending = False     # asked to sleep: done after the robot has said goodnight

    def _http(self, path, body):
        req = urllib.request.Request(self.api + path, json.dumps(body).encode(), {"Content-Type": "application/json"})
        return urllib.request.urlopen(req, timeout=10).read()

    def _quiet_post(self, path, body):
        try:
            self._post(path, body)
        except Exception as e:
            self.log(f"[action] {path} failed: {type(e).__name__}")

    def asleep(self) -> bool:
        """Motors off: put to sleep by voice or by the phone app."""
        return json.loads(self._get("/motors/status")).get("mode") != "enabled"

    def go_to_sleep(self):
        try:                                           # first, so the phone app knows before it sees the motors off
            if self.service:
                self.service.slept()
        except Exception as e:
            self.log(f"[action] could not tell the phone about sleep: {type(e).__name__}")
        self._post("/media/tracking/disable", {})
        self._post("/move/play/goto_sleep", {})        # the daemon releases the motors itself after the move

    def ensure_motors(self):
        """With the motors off the daemon accepts moves and nothing happens: switch them on and stand the head up."""
        if json.loads(self._get("/motors/status")).get("mode") == "enabled":
            return
        self._post("/motors/set_mode/enabled", {})
        self._post("/move/play/wake_up", {})
        self.sleep(3.0)

    def music(self):
        if self.sim:
            raise RuntimeError("Nhạc chỉ phát được trên robot thật.")
        self._music = self._music or _music_module()
        return self._music

    def __call__(self, name: str, args: dict) -> str:
        """Run one allowed action. Always returns a short text for the model; never raises."""
        self.log(f"[action] {name}")
        try:
            if name == "remember":
                return "Đã ghi nhớ." if self.memory.remember(args.get("fact", "")) else "Không lưu điều này."
            if name == "forget":
                return f"Đã xoá {self.memory.forget(args.get('about', ''))} điều."
            if name == "play_music":
                source = args.get("source") if args.get("source") in ("radio", "youtube") else "youtube"
                query = str(args.get("query", ""))
                if self.service:
                    title = self.service.queue(query, source)
                    self.pending = title
                else:
                    self.pending = self.music().find(query, source)
                    title = self.pending.title
                return f"Sẽ phát ngay sau khi bạn nói xong: {title}"
            if name == "stop_music":
                self.pending, self.playing, self.held = None, False, False
                if self.service:
                    self.service.stop()
                else:
                    self.music().stop()
                return "Đã tắt nhạc."
            if name == "set_volume":
                level = max(10, min(100, int(args.get("level", 50))))     # slider position, as on the phone
                try:
                    if not self.service:
                        raise RuntimeError("no service")
                    self.service.volume(level)
                except Exception:
                    self._post("/volume/set", {"volume": to_level(level)})
                return f"Âm lượng {level}."
            if name == "wifi_info":
                return describe_wifi(self.service.wifi() if self.service else None)
            if name == "move_head" and args.get("direction") in HEADS:
                self.ensure_motors()
                self._post("/media/tracking/disable", {})        # or face following would pull the head straight back
                pitch, yaw = HEADS[args["direction"]]
                self._post("/move/goto", {"head_pose": {"x": 0, "y": 0, "z": 0, "roll": 0, "pitch": math.radians(pitch),
                                                        "yaw": math.radians(yaw)}, "duration": 1.0})
                if config.FACE_FOLLOW:
                    threading.Timer(5.0, self._quiet_post, ("/media/tracking/enable", {"weight": config.TRACKING_WEIGHT})).start()
                return "Đã quay đầu."
            if name == "wiggle_antennas":
                self.ensure_motors()
                for deg in (40, -40, 40, -40, 0):
                    self._post("/move/set_target", {"target_antennas": [math.radians(deg), math.radians(-deg)]})
                    self.sleep(0.3)
                return "Đã vẫy ăng-ten."
            if name == "go_to_sleep":
                self.sleep_pending = True
                return "Sẽ đi ngủ ngay sau khi bạn chúc ngủ ngon."
            return "Không có lệnh này."
        except Exception as e:
            self.log(f"[action] {name} failed: {type(e).__name__}: {e}")
            return f"Không làm được: {e}"[:200]

    # called by the voice loop
    def after_speech(self):
        track, self.pending = self.pending, None
        if self.sleep_pending:
            try:
                self.go_to_sleep()
            except Exception as e:
                self.log(f"[action] sleep: {type(e).__name__}: {e}")
        if track:
            try:
                if self.service:
                    self.service.start()
                else:
                    self.music().play(track)
                self.playing, self.just_started = True, True
            except Exception as e:
                self.log(f"[action] music: {type(e).__name__}: {e}")

    def _service(self, what):
        if self.service:
            try:
                getattr(self.service, what)()
            except Exception as e:
                self.log(f"[action] phone music {what}: {type(e).__name__}")

    def pause_music(self) -> bool:
        """True if music was interrupted (it is resumed after the conversation)."""
        self._service("pause")
        if self.service:                        # everything plays through the service
            return bool(self.service.paused)
        if self.sim:
            return False
        try:                                    # started by voice; ask the robot, it may predate this run
            if self.music().status().get("playing"):
                self.music().pause()
                self.held = True
        except Exception as e:
            self.log(f"[action] music pause: {type(e).__name__}")
        return self.held or bool(getattr(self.service, "paused", False))

    def resume_music(self):
        self._service("resume")
        if self.held:
            self.held = False
            self._quietly("resume")

    def _quietly(self, what):
        try:
            getattr(self.music(), what)()
        except Exception as e:
            self.log(f"[action] music {what}: {type(e).__name__}")
