#!/usr/bin/env python3
"""The full self-test of the robot: every part is really used, one test at a time.

The phone app runs these through the music service (/admin/test), and on the robot itself

    python3 ~/deskmate/selftest.py            runs them all and prints the results

The robot MOVES (head, body, antennas, goes to sleep and wakes), makes sounds, plays a few seconds of radio and asks
Gemini for one short sentence. Nothing heard by the microphone is kept. Not tried, because they would change something:
joining or forgetting a Wi-Fi network, changing the password, software updates.
"""
import array
import json
import math
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
import wave

HOME = os.path.expanduser("~/deskmate")
API = "http://localhost:8000/api"
VENV = "/venvs/mini_daemon/bin/python"
HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.join(HOME, "app", "robot") if os.path.isdir(os.path.join(HOME, "app", "robot")) else HERE

# the order they are run in; the same names and labels are in the app (android/assets/index.html)
ORDER = [
    ("service", "Dịch vụ nhạc"), ("daemon", "Điều khiển robot"), ("startup", "Tự chạy khi bật máy"),
    ("clock", "Đồng hồ"), ("power", "Nguồn và nhiệt độ"), ("disk", "Bộ nhớ trống"), ("wifi", "Wi-Fi"),
    ("wifiscan", "Dò mạng Wi-Fi"), ("internet", "Internet"), ("bluetooth", "Bluetooth"), ("gemini", "Khoá Gemini"),
    ("live", "Gemini trả lời bằng giọng"), ("speech", "Nhận giọng nói"), ("loop", "Trò chuyện"),
    ("memory", "Đọc trí nhớ"), ("memorywrite", "Ghi trí nhớ"), ("settings", "Lưu cài đặt"), ("speaker", "Loa"),
    ("mic", "Micro"), ("volume", "Chỉnh âm lượng"), ("radio", "Phát đài"), ("youtube", "Tìm trên YouTube"),
    ("camera", "Camera"), ("imu", "Cảm biến thăng bằng"), ("motors", "Động cơ"), ("antennas", "Hai ăng-ten"),
    ("head", "Quay đầu"), ("body", "Xoay thân"), ("sleepwake", "Ngủ và thức dậy"),
]
busy = threading.Lock()


def api(method, path, body=None, timeout=10):
    data = json.dumps(body).encode() if body is not None else (b"" if method == "POST" else None)
    req = urllib.request.Request(API + path, data, {"Content-Type": "application/json"}, method=method)
    return json.loads(urllib.request.urlopen(req, timeout=timeout).read() or b"null")


def shell(args, timeout=10, **kw):
    return subprocess.run(args, capture_output=True, timeout=timeout, **kw)


def fail(message):
    raise RuntimeError(message)


def tests(player, finder, memory, settings, daemon, call=api, run=shell, sleep=time.sleep):
    """name -> function returning a sentence (passed) or raising RuntimeError with a sentence (failed)."""
    rad, deg = math.radians, math.degrees

    def awake():
        if call("GET", "/motors/status").get("mode") != "enabled":
            call("POST", "/motors/set_mode/enabled")
            call("POST", "/move/play/wake_up")
            sleep(3.5)

    def goto(yaw=0, pitch=0, body=0):
        call("POST", "/media/tracking/disable")          # every time: a conversation may have switched following on again
        call("POST", "/move/goto", {"head_pose": {"x": 0, "y": 0, "z": 0, "roll": 0, "pitch": rad(pitch), "yaw": rad(yaw)},
                                    "body_yaw": rad(body), "duration": 1.0})
        sleep(1.8)

    def still(fn):
        """Face following would pull the head away: off while the test moves it, on again after."""
        awake()
        call("POST", "/media/tracking/disable")
        try:
            return fn()
        finally:
            try:
                goto()
                call("POST", "/media/tracking/enable", {"weight": 1.0})
            except Exception:
                pass

    def near(what, got, want, slack=8):
        if abs(got - want) > slack:
            fail(f"{what}: cần {want}°, đo được {got:.0f}°.")
        return abs(got - want)

    def head():
        def go():
            worst = 0
            for yaw, pitch in ((20, 0), (-20, 0), (0, 12)):
                goto(yaw, pitch)
                p = call("GET", "/state/present_head_pose")
                worst = max(worst, near("Quay ngang", deg(p["yaw"]), yaw), near("Cúi", deg(p["pitch"]), pitch))
            return f"Đầu quay trái, phải và cúi được (lệch nhiều nhất {worst:.0f}°)."
        return still(go)

    def body():
        def go():
            worst = 0
            for angle in (25, -25):
                goto(yaw=angle, body=angle)
                worst = max(worst, near("Thân", deg(call("GET", "/state/present_body_yaw")), angle))
            return f"Thân xoay hai bên được (lệch nhiều nhất {worst:.0f}°)."
        return still(go)

    def antennas():
        awake()
        before = call("GET", "/state/present_antenna_joint_positions")
        try:
            for want in ((35, -35), (-35, 35)):
                call("POST", "/move/set_target", {"target_antennas": [rad(want[0]), rad(want[1])]})
                sleep(1.2)
                got = call("GET", "/state/present_antenna_joint_positions")
                for side, g, w in zip(("Ăng-ten 1", "Ăng-ten 2"), got, want):
                    near(side, deg(g), w, 12)
        finally:
            call("POST", "/move/set_target", {"target_antennas": before})
        return "Hai ăng-ten cử động đúng."

    def sleepwake():
        awake()
        call("POST", "/media/tracking/disable")
        try:
            call("POST", "/move/play/goto_sleep")
            for _ in range(20):
                sleep(0.5)
                if call("GET", "/motors/status").get("mode") != "enabled":
                    break
            else:
                fail("Robot không nhả động cơ khi đi ngủ.")
        finally:
            awake()
            call("POST", "/media/tracking/enable", {"weight": 1.0})
        if call("GET", "/motors/status").get("mode") != "enabled":
            fail("Robot không thức dậy lại.")
        return "Đi ngủ rồi thức dậy được."

    def camera():
        if not call("GET", "/media/status").get("available"):
            fail("Chương trình robot không mở được camera.")
        call("POST", "/media/tracking/enable", {"weight": 1.0})
        sleep(1.0)
        first = call("GET", "/media/tracking/face").get("face_target") or {}
        sleep(1.5)
        second = call("GET", "/media/tracking/face").get("face_target") or {}
        if second.get("ts") is None or second.get("ts") == first.get("ts"):
            fail("Không nhận được hình mới. Hãy đứng trước robot rồi thử lại.")
        return "Camera đang nhận hình" + (", có thấy khuôn mặt." if second.get("detected") else ", chưa thấy ai.")

    def imu():
        a = call("GET", "/state/imu")["accelerometer"]
        g = math.sqrt(sum(v * v for v in a))
        if not 8.5 < g < 11:
            fail(f"Cảm biến đo lực hút {g:.1f}, không hợp lý.")
        if abs(a[2]) < 0.9 * g:
            fail("Robot đang bị nghiêng nhiều.")
        return "Robot đứng thẳng."

    def mic():
        r = run(["arecord", "-q", "-D", "plug:reachymini_audio_src", "-f", "S16_LE", "-r", "16000", "-c", "1",
                 "-d", "2", "-t", "raw"], timeout=10)
        samples = array.array("h", r.stdout[:len(r.stdout) // 2 * 2])      # measured and thrown away, never saved
        if len(samples) < 16000:
            fail("Không thu được âm thanh từ micro.")
        peak = max(abs(v) for v in samples)
        if peak < 30:
            fail("Micro chỉ trả về im lặng. Kiểm tra micro và mức thu.")
        return f"Micro thu được âm thanh (mức cao nhất {peak * 100 // 32767}%)."

    def volume():
        level = player.status().get("volume")
        if level is None:
            fail("Không đọc được âm lượng.")
        player.volume(level)
        now = player.status().get("volume")
        if now != level:
            fail(f"Đặt {level} nhưng đọc lại {now}.")
        return f"Âm lượng đang là {level}, đặt và đọc lại được."

    def radio():
        s = player.status()
        if s.get("playing") or s.get("paused"):
            return "Đang có nhạc phát, không làm gián đoạn."
        track = finder("VOV", "radio")
        player.play(track, settle=5.0)
        player.stop()
        return f"Phát được “{track['title']}” trong vài giây."

    def youtube():
        return f"Tìm được “{finder('nhạc trịnh', 'youtube')['title']}”."

    def wifiscan():
        names = [n for n in (daemon("POST", "/wifi/scan_and_list", timeout=40) or []) if n]
        if not names:
            fail("Robot không dò thấy mạng nào.")
        return f"Dò thấy {len(names)} mạng."

    def bluetooth():
        if run(["systemctl", "is-active", "reachy-mini-bluetooth"]).stdout.strip() != b"active":
            fail("Dịch vụ Bluetooth của robot không chạy.")
        return "Dịch vụ Bluetooth đang chạy."

    def startup():
        if b"start.sh" not in run(["crontab", "-l"]).stdout:
            fail("Deskmate chưa được đặt tự chạy khi bật robot.")
        other = (call("GET", "/apps/startup-app") or {}).get("startup_app")
        if other:
            fail(f"Ứng dụng “{other}” cũng tự chạy khi bật máy và sẽ giành robot.")
        return "Bật robot là Deskmate tự chạy."

    def clock():
        if run(["timedatectl", "show", "-p", "NTPSynchronized"]).stdout.strip() != b"NTPSynchronized=yes":
            fail("Đồng hồ robot chưa đồng bộ.")
        if time.strftime("%z") != "+0700":
            fail(f"Robot đang theo múi giờ {time.strftime('%z')}, không phải giờ Việt Nam.")
        return time.strftime("Giờ Việt Nam %H:%M, ngày %d/%m/%Y.")

    def power():
        throttled = run(["vcgencmd", "get_throttled"]).stdout.decode().strip().split("=")[-1]
        if throttled != "0x0":
            fail(f"Máy tính trong robot báo thiếu điện hoặc quá nóng ({throttled}).")
        usb = run(["journalctl", "-k", "-b", "--no-pager"], timeout=20).stdout.count(b"over-current")
        if usb:
            fail(f"Cổng USB bên trong báo quá dòng {usb} lần từ khi bật máy.")
        with open("/sys/class/thermal/thermal_zone0/temp") as f:
            hot = int(f.read()) / 1000
        if hot > 80:
            fail(f"Robot đang nóng {hot:.0f}°C.")
        return f"Điện ổn định, {hot:.0f}°C."

    def helper(mode):
        """Parts that need the voice program's own libraries run in its Python."""
        if not os.path.exists(VENV):
            fail("Chỉ thử được trên robot thật.")
        env = dict(os.environ, PYTHONPATH=os.pathsep.join((os.path.join(HOME, "voice_lib"), APP)),
                   PYTHONDONTWRITEBYTECODE="1")
        r = run([VENV, os.path.join(HERE, "selftest.py"), mode], timeout=45, env=env, cwd=APP)
        last = (r.stdout.decode("utf-8", "replace").strip().splitlines() or [""])[-1]
        if r.returncode or not last.startswith("OK "):
            fail(last[5:] if last.startswith("FAIL ") else "Chương trình thử bị lỗi.")
        return last[3:]

    def memorywrite():
        if memory is None or not memory.set_text(memory.text()):
            fail("Không ghi được tệp trí nhớ.")
        return "Ghi được tệp trí nhớ (nội dung không đổi)."

    def settings_():
        if settings is None:
            fail("Không có tệp cài đặt.")
        before = settings.get()
        if settings.set(dict(before)) != before:
            fail("Cài đặt đọc lại không giống.")
        return "Lưu và đọc lại cài đặt được."

    return {"head": head, "body": body, "antennas": antennas, "sleepwake": sleepwake, "camera": camera, "imu": imu,
            "mic": mic, "volume": volume, "radio": radio, "youtube": youtube, "wifiscan": wifiscan,
            "bluetooth": bluetooth, "startup": startup, "clock": clock, "power": power, "memorywrite": memorywrite,
            "settings": settings_, "live": lambda: helper("live"), "speech": lambda: helper("speech")}


# ---- run inside the voice program's Python ---------------------------------------------------------

def speech_check():
    import numpy as np
    import voice_loop as vl
    asr, _, _ = vl.load_models()
    with wave.open(str(vl.CANNED / "sorry.wav")) as w:
        x = np.frombuffer(w.readframes(w.getnframes()), "<i2").astype(np.float32) / 32768.0
        rate = w.getframerate()
    text = vl.Recognizer(asr)(np.interp(np.arange(0, len(x), rate / 16000), np.arange(len(x)), x).astype(np.float32))
    if len(text.split()) < 3:
        fail("Bộ nhận giọng nói không nghe ra câu thử.")
    return f"Nghe ra {len(text.split())} từ trong câu ghi sẵn."


def live_check():
    import config
    from gemini_live import GeminiLive, load_key
    key = load_key()
    if not key:
        fail("Chưa có khoá Gemini trên robot.")
    live = GeminiLive(key, config.LIVE_MODEL, "Bạn đang được thử máy.", voice=config.LIVE_VOICE, timeout=30,
                      log=lambda *a: None)
    start = time.monotonic()
    try:
        r = live.ask_text('Chỉ nói đúng câu này, không thêm gì: "Xin chào"')
    except Exception as e:
        fail(f"Gemini không trả lời ({type(e).__name__}).")             # never str(e): the address holds the key
    finally:
        live.close()
    return f"Gemini trả lời bằng giọng nói sau {time.monotonic() - start:.1f} giây."


# ---- the whole run, from a terminal on the robot ---------------------------------------------------

def run_all(base="http://localhost:8780", out=print):
    with open(os.path.join(HOME, "music_token")) as f:
        token = f.read().strip()
    passed = 0
    for name, label in ORDER:
        req = urllib.request.Request(base + "/admin/test", json.dumps({"name": name}).encode(),
                                     {"Content-Type": "application/json", "X-Token": token})
        try:
            t = json.loads(urllib.request.urlopen(req, timeout=55).read())["test"]
        except Exception as e:
            t = {"ok": False, "detail": f"không gọi được ({type(e).__name__})", "ms": 0}
        passed += bool(t["ok"])
        out(f"{'PASS' if t['ok'] else 'FAIL'}  {name:12} {t['ms'] / 1000:5.1f} s  {t['detail']}")
    out(f"{passed} / {len(ORDER)} passed")
    return 0 if passed == len(ORDER) else 1


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else ""
    if mode in ("speech", "live"):
        try:
            print("OK " + (speech_check() if mode == "speech" else live_check()))
        except RuntimeError as e:
            print(f"FAIL {e}")
            sys.exit(1)
    else:
        sys.exit(run_all())
