"""The ONLY things the model may make happen (Gemini "function calling"). A fixed list: no free-form commands.

Music is started after the robot has finished talking, and paused while a conversation is on so it is not heard as speech.
Music plays through the music service on the robot (music_service.py), so it is not available in the simulator.
"""
import json
import math
import threading
import time
import urllib.request

import config
import heart
import moves
import phrases
from phrases import fold
import search
import timers
import weather
from tracking import HeadHold
from music_service import ME, YOU, to_level, to_slider   # the robot's own scale is not even: 50 on it is nearly silent


def _fn(name, description, required=(), /, **props):     # "/": a tool may have a parameter called name
    d = {"name": name, "description": description}
    if props:
        d["parameters"] = {"type": "OBJECT", "properties": props, "required": list(required)}
    return d


S = {"type": "STRING"}
DECLARATIONS = [
    _fn("remember", 'Ghi nhớ lâu dài một điều, chỉ khi người dùng nhờ hoặc đồng ý; chuyện sức khoẻ, tiền bạc thì chỉ khi họ nhờ rõ ràng.', ["fact"], fact=S),
    _fn("forget", "Xoá điều đã ghi nhớ có chứa cụm từ này; dùng * để xoá tất cả khi người dùng yêu cầu rõ.", ["about"], about=S),
    _fn("remember_item", "Nhớ CHỖ CẤT một món đồ khi người dùng nói vừa để, cất gì ở đâu, rồi nhắc lại ngắn gọn. Chỗ mới thay chỗ cũ; place để rỗng khi đã lấy ra. Không dùng cho mật khẩu hay số tài khoản. Được hỏi đồ ở đâu thì chỉ trả lời theo mục 'Đồ đạc đã cất'; không có ở đó thì nói thật là chưa được dặn.", ["item", "place"], item=S, place=S),
    _fn("play_music", "Mở nhạc hoặc đài NGAY BÂY GIỜ (hẹn về sau thì dùng set_timer). CHỈ gọi khi đã biết muốn nghe gì: tên bài, ca sĩ, thể loại hay đài nào. Thể loại là đủ rõ, gọi luôn: nhạc đỏ, nhạc vàng, bolero, dân ca, ví giặm, cải lương, chèo, quan họ. Mới nói chung chung như 'mở nhạc' thì CHƯA gọi, hỏi: 'Bác muốn nghe nhạc trẻ, nhạc đỏ hay nhạc vàng ạ?'. Gọi xong chỉ nói một câu ngắn là sẽ mở ngay, không nêu tên bài.", ["query"], query=S,
        source={"type": "STRING", "enum": ["radio", "youtube"]}),
    _fn("stop_music", "Tắt hẳn nhạc hoặc đài: 'tắt nhạc', 'tắt đài', 'thôi không nghe nữa'. Nhạc chỉ tạm dừng trong lúc trò chuyện rồi phát tiếp, nên không nghe thấy nhạc vẫn phải gọi."),
    _fn("set_volume", 'Đặt âm lượng loa: 10 rất nhỏ, 50 vừa, 100 to nhất.', ["level"], level={"type": "INTEGER"}),
    _fn("get_heart_rate", "Đọc nhịp tim từ vòng đeo tay (Xiaomi Band) của bác: 'nhịp tim tôi bao nhiêu', 'tim tôi đập thế nào', 'đo nhịp tim'. Chỉ nói con số, không chẩn đoán."),
    _fn("wifi_info", 'Robot đang nối Wi-Fi nào, sóng mạnh hay yếu, mạng có tốt không. Không đổi được Wi-Fi bằng giọng nói.'),
    _fn("move_head", "Quay đầu robot sang một hướng để nhìn. KHÔNG dùng để nghỉ hay hạ đầu nghỉ (dùng go_to_sleep).", ["direction"],
        direction={"type": "STRING", "enum": ["left", "right", "up", "down", "center"]}),
    _fn("hold_head", "Giữ yên đầu robot hoặc cho cử động lại. still true: 'đứng yên', 'đừng quay đầu', 'dừng quay', 'đừng nhìn theo tôi nữa'. "
                     "still false: 'quay đầu lại được rồi', 'nhìn theo tôi đi'. PHẢI gọi thì mới được nói là đã đứng yên.", ["still"], still={"type": "BOOLEAN"}),
    _fn("wiggle_antennas", "Vẫy hai ăng-ten cho vui."),
    _fn("set_timer", "Hẹn làm một việc SAU MỘT LÚC hoặc VÀO MỘT GIỜ, ví dụ '9 giờ tối tắt nhạc', 'nửa tiếng nữa nhắc bác tắt bếp'. Điền delay_minutes (số phút kể từ bây giờ) HOẶC at (giờ 24 tiếng HH:MM); không rõ giờ hay sáng tối thì hỏi trước. play_music cần query; say cần message là nguyên câu robot sẽ nói. "
                         "Nhắc uống thuốc thì LUÔN dùng action medicine (robot sẽ hỏi đã uống chưa và nhắc lại tới khi họ xác nhận), message: thuốc gì nếu họ nói.", ["action"],
        action={"type": "STRING", "enum": ["play_music", "stop_music", "set_volume", "say", "medicine", "go_to_sleep", "wiggle_antennas"]},
        delay_minutes={"type": "NUMBER"}, at=S, query=S, source={"type": "STRING", "enum": ["radio", "youtube"]},
        level={"type": "INTEGER"}, message=S),
    _fn("list_timers", "Cho biết đang hẹn những việc gì."),
    _fn("medicine_taken", "Gọi khi người dùng nói ĐÃ uống thuốc (uống rồi, vừa uống xong), kể cả trước giờ nhắc. Họ nói chưa uống, để lát nữa thì KHÔNG gọi: robot tự nhắc lại."),
    _fn("alert_family", 'Nhắn tin khẩn cho người nhà qua Telegram. Gọi NGAY khi người dùng kêu cứu, nói thẳng là muốn chết, vừa ngã, đau nhiều, khó thở, hoặc nhờ gọi người nhà giúp. Không muốn sống: gọi theo bước 2 mục AN TOÀN. KHÔNG gọi khi họ kể chuyện đã qua, hoặc sợ chính người nhà mà chưa nói muốn báo cho ai. message: chuyện gì đang xảy ra, ngắn gọn. kind: crisis nếu là chuyện không muốn sống, còn lại là body.', ["message", "kind"],
        message=S, kind={"type": "STRING", "enum": ["crisis", "body"]}),
    _fn("send_to_family", "Gửi lời của người dùng cho người nhà qua Telegram, ví dụ 'nhắn con tôi là ...' hoặc trả lời tin người nhà vừa gửi. message: đúng lời người dùng.", ["message"], message=S),
    _fn("save_profile", "Lưu tên, tuổi hoặc cách xưng hô người dùng vừa tự nói. you: họ muốn được gọi là gì; me: họ muốn robot xưng là gì.",
        name=S, age={"type": "INTEGER"}, you={"type": "STRING", "enum": list(YOU)}, me={"type": "STRING", "enum": list(ME)}),
    _fn("cancel_timer", "Huỷ việc đã hẹn. Họ bảo huỷ hay bỏ nhắc thì gọi ngay, không hỏi lại. Bỏ trống action để huỷ tất cả.", action=S),
    _fn("get_weather", "Thời tiết bây giờ, hôm nay, ngày mai hoặc cả tuần. location: tên tỉnh hoặc thành phố; bỏ trống nếu người dùng không nói "
                       "(robot dùng nơi đã cài; chưa có thì hỏi người dùng đang ở đâu). Nói kèm lời dặn nếu có (nắng nóng, lạnh, mưa).",
        location=S, when={"type": "STRING", "enum": ["now", "today", "tomorrow", "week"]}),
    _fn("web_search", "Tra Internet tin mới: tin tức, sự kiện, giá vàng, tỷ giá, xổ số, bóng đá, hoặc nhân vật, khái niệm bạn không chắc. Điều bạn biết chắc thì trả lời luôn, không cần tra. "
                      "'Nghe tin', 'đọc tin', 'đọc báo', 'tin thế giới' = gọi công cụ này rồi KỂ LẠI bằng lời của bạn. Bạn luôn nói thành tiếng được: không bao giờ nói là không đọc hay không phát được tin. "
                      "query: từ khoá tiếng Việt, KHÔNG kèm tên hay bệnh của người dùng. Nếu không tra được thì nói thật là chưa tra được.", ["query"], query=S),
    _fn("play_emotion", 'Làm một cử chỉ đầu và ăng-ten hợp cảm xúc khi trò chuyện. Gọi TRƯỚC khi nói, không nói gì về việc này; không dùng trong chuyện ở mục AN TOÀN.', ["emotion"], emotion={"type": "STRING", "enum": list(moves.EMOTIONS)}),
    _fn("dance", "Nhảy một đoạn ngắn khi người dùng nhờ nhảy hoặc ăn mừng."),
    _fn("go_to_sleep", "Robot hạ đầu về tư thế nghỉ và đi ngủ. Luôn gọi khi người dùng bảo ROBOT đi ngủ, nghỉ đi, hạ đầu xuống, 'go to sleep', 'rest'; họ nói chính họ đi ngủ thì chỉ chào. Gọi TRƯỚC khi nói bất cứ điều gì. keep_audio: CHỈ điền khi họ đã nói có muốn nghe nhạc, đài tiếp hay không.",
        keep_audio={"type": "BOOLEAN"}),
]
SENT = "Đã gửi tin nhắn, chưa biết ai đọc. Nói: 'cháu đã nhắn tin cho người nhà, chưa biết ai đọc chưa ạ'. Có người nhận thì robot sẽ nói sau."
CRISIS_TEXT = ("Robot nghe người thân của bạn nói một câu có ý không muốn sống. Máy có thể nghe nhầm, nhưng xin hãy coi là thật. "
               "Hãy ở bên, hỏi bình tĩnh, nghe nhiều hơn nói, đừng trách. Cất thuốc và vật nguy hiểm. "
               "Nếu họ sắp làm hoặc đã làm, gọi 115 và đừng để họ một mình.")     # not their own words: those are theirs to tell
ACT_TEXT = "KHẨN CẤP: người thân của bạn có thể ĐÃ uống thuốc hoặc chất độc. Máy có thể nghe nhầm, nhưng hãy gọi 115 và tới ngay, đừng chờ."
SLEEP_MOVE_S = 8.0          # the sleep move takes up to about this long
LABELS = {"play_music": "mở nhạc", "stop_music": "tắt nhạc", "set_volume": "chỉnh âm lượng", "say": "nhắc", "medicine": "nhắc uống thuốc",
          "go_to_sleep": "đi ngủ", "wiggle_antennas": "vẫy ăng-ten"}
HEADS = {"left": (0, 25), "right": (0, -25), "up": (-18, 0), "down": (18, 0), "center": (0, 0)}   # pitch, yaw degrees


def spoken_time(seconds) -> str:
    seconds = int(round(seconds))
    if seconds < 90:
        return f"{seconds} giây"
    minutes = round(seconds / 60)
    return f"{minutes} phút" if minutes < 90 else f"{minutes // 60} giờ {minutes % 60} phút"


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


RETRY_MUSIC_S = 25.0        # no new attempt after this long: they are waiting in silence


# The news read out flat, then silence, was dull ("robot đọc xong tin tức không có trao đổi gì, chán").
NEWS_TALK = ("Kể như người nhà ngồi uống nước kể chuyện thời sự, không như phát thanh viên: chọn 2 đến 3 tin dễ hiểu, gần đời sống người già "
             "(giá cả, thời tiết, sức khoẻ, quê nhà, chuyện lạ, thể thao) hơn là tin chính trị khô khan; mỗi tin một hai câu bằng lời thường, "
             "không đọc tên người nước ngoài dài dòng, không đọc số liệu rối. Sau tin chính thêm MỘT câu nhận xét của bạn hoặc liên hệ đời thường "
             "('Giá rau mà lên nữa thì bữa chợ các bà lại phải tính'). Họ bảo nói nhiều thì kể 3 tin. Kết bằng đúng một câu mở để trao đổi: hỏi ý bác "
             "về một tin cụ thể (như 'Bác thấy chuyện đó thế nào ạ?') hoặc mời nghe thêm loại tin khác (trong nước, thể thao, sức khoẻ). "
             "Chỉ nói điều có trong kết quả; không bịa thêm chi tiết.")

class ServiceMusic:
    """Music started from the phone app plays through the music service on the robot: pause it for a conversation."""

    def __init__(self, host: str, token: str, call=None):
        self.base, self.token, self.call = f"http://{host}:8780", token, call or self._http
        self.paused, self.paused_at = False, 0.0

    def _http(self, path, body=None):
        req = urllib.request.Request(self.base + path, None if body is None else json.dumps(body).encode(),
                                     {"Content-Type": "application/json", "X-Token": self.token})
        # an alert is sent to each family member before the service answers: giving up early would report a failure that is not one
        return json.loads(urllib.request.urlopen(req, timeout={"/family/help": 60, "/queue": 45, "/start": 25}.get(path, 8)).read())

    def playing(self) -> bool:
        return bool(self.call("/status")["status"].get("playing"))

    def pause(self):
        if self.call("/status")["status"].get("playing"):
            self.call("/pause", {})
            self.paused, self.paused_at = True, time.monotonic()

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

    def family(self, what, text) -> bool:
        return bool(self.call(f"/family/{what}", {"text": text}).get("ok"))

    def heard_family(self, ident):
        self.call("/family/heard", {"id": ident})

    def profile(self, values):
        if not self.call("/settings/set", values).get("ok"):
            raise RuntimeError("profile")

    def woke(self):
        """The wake phrase was just heard: the app's first-run screen waits to be told."""
        try:
            self.call("/woke", {})
        except Exception:
            pass

    def queue(self, query, source) -> str:
        self.asked = (query, source)
        r = self.call("/queue", {"query": query, "source": source})
        if not r.get("ok"):
            raise RuntimeError(r.get("message", "not found"))
        return r["title"]

    def start(self):
        self.paused = False
        r = self.call("/start", {})
        # YouTube refuses about a third of the links it gives out (403), and such a link never recovers: get another one
        asked, until = getattr(self, "asked", None), time.monotonic() + RETRY_MUSIC_S
        self.asked = None
        for n in range(3):
            if r.get("ok") or not asked or time.monotonic() > until:
                break
            if n == 0 and getattr(self, "on_retry", None):
                self.on_retry()
            r = self.call("/queue", {"query": asked[0], "source": asked[1]})
            if r.get("ok"):
                r = self.call("/start", {})
        if not r.get("ok"):
            raise RuntimeError(r.get("message", "could not play"))


class Finding:
    """A track being looked for on its own thread; result() waits for it and raises what it raised."""
    def __init__(self, find):
        self.value = self.error = None
        self.thread = threading.Thread(target=self._run, args=(find,), daemon=True)
        self.thread.start()

    def _run(self, find):
        try:
            self.value = find()
        except Exception as e:
            self.error = e

    def result(self, wait=50.0):
        self.thread.join(wait)
        if self.error or self.thread.is_alive():
            raise self.error or TimeoutError("still looking")
        return self.value


class QuietMusic:
    """Music plays softer than the robot talks: at the same level it drowns "tắt nhạc". There is one speaker volume for both,
    so it is lowered while music plays and put back before the robot speaks. The old level is kept in a file in case we are stopped."""

    def __init__(self, get, post, path, log=print, by=20, least=45):
        self.get, self.post, self.path, self.log, self.by, self.least = get, post, path, log, by, least      # 20 points = 12 dB
        self.lock = threading.Lock()
        self.restore()                  # left over from a run that was cut short

    def _read(self):
        try:
            was, ours = json.loads(self.path.read_text())
            return int(was), int(ours)
        except (OSError, ValueError, TypeError):
            return None

    def _now(self) -> int:
        return int(json.loads(self.get("/volume/current"))["volume"])

    def lower(self):
        with self.lock:
            try:
                if self._read():
                    return
                was = self._now()
                ours = max(self.least, was - self.by)
                if ours < was:
                    self.path.parent.mkdir(parents=True, exist_ok=True)
                    self.path.write_text(json.dumps([was, ours]))
                    self.post("/volume/set", {"volume": ours})
            except Exception as e:
                self.log(f"[action] music volume: {type(e).__name__}")

    def shift(self, move) -> int:
        """Change the volume with move(level) -> level; while music is made softer, move both the speaking level and the music's."""
        with self.lock:
            kept = self._read()
            if not kept:
                new = move(self._now())
                self.post("/volume/set", {"volume": new})
                return new
            # the music itself moves: at the top the speaking level cannot go higher, so "louder" must lift the music toward it
            ours = move(kept[1])
            was = max(move(kept[0]), ours)
            self.path.write_text(json.dumps([was, ours]))
            self.post("/volume/set", {"volume": ours})
            return ours

    def restore(self):
        with self.lock:
            kept = self._read()
            if not kept:
                return
            try:
                if abs(self._now() - kept[1]) <= 1:          # else someone has set it since: theirs counts
                    self.post("/volume/set", {"volume": kept[0]})
                self.path.unlink()
            except Exception as e:
                self.log(f"[action] music volume: {type(e).__name__}")


class Actions:
    def __init__(self, host, memory, sim=False, log=print, post=None, music=None, sleep=time.sleep, get=None):
        self.api, self.memory, self.sim, self.log, self.sleep = f"http://{host}:8000/api", memory, sim, log, sleep
        self._post, self._music = post or self._http, music
        self._get = get or (lambda path: urllib.request.urlopen(self.api + path, timeout=5).read())
        self.pending = None            # a track waiting for the robot to stop talking
        self.playing = False
        self.held = False              # we paused the voice-requested music and must resume it
        self.head = HeadHold(follow=config.TRACKING_WEIGHT if config.FACE_FOLLOW else 0.0)     # the voice loop gives it a file
        self.heard = None              # what the robot's own recognizer made of the request being answered
        self._asked_sleep = float("-inf")      # when the person was last asked whether the robot should sleep
        self.music_failed = False      # it was announced and then did not play: the voice loop must say so
        self.just_started = False      # music began: the conversation should end so it can play
        self.quiet_music = None        # QuietMusic, set by the voice loop
        self.heart = None              # heart.HeartRate, when a band is set up
        self.service = None            # ServiceMusic, when the robot's music service can be reached
        self.sleep_pending = False     # asked to sleep: done after the robot has said goodnight
        self.sleep_asked = False       # asked to sleep while audio plays: waiting to hear whether to keep it
        self.clock, self.sleeping_until = time.monotonic, 0.0
        self.timers = None             # timers.Timers, set by the voice loop
        self._sending = threading.Lock()      # the word filter and the model may both raise the same alert
        self._odd_place = ""                   # a far-away place name that was just checked with the person
        self._asked_home = float("-inf")       # when the person was last asked where they live
        self._act = float("-inf")       # the last alert that they may already have done it
        self._crisis = float("-inf")    # and the last one about not wanting to live
        self._alerted = float("-inf")   # when the last emergency alert went out
        self.locked = False            # True while passing on a family message: its words must not make anything happen
        self.line = lambda text: text  # a fixed line in this person's form of address, set by the voice loop
        self.speak = None              # speak(text): say a sentence outside a conversation, set by the voice loop
        self.ask_medicine = None       # like ask, for the medicine reminder: no tool while saying it, a kept line if the model fails
        self.ask = None                # ask(prompt): start a conversation that says this and waits for the answer, set by the voice loop
        self.medicine_asked = (None, float("-inf"))     # (which medicine reminder, when) was last asked about
        self._nudged = float("-inf")                    # when the volume was last changed by the word filter

    def _http(self, path, body):
        req = urllib.request.Request(self.api + path, json.dumps(body).encode(), {"Content-Type": "application/json"})
        return urllib.request.urlopen(req, timeout=10).read()

    def _quiet_post(self, path, body):
        try:
            self._post(path, body)
        except Exception as e:
            self.log(f"[action] {path} failed: {type(e).__name__}")

    def is_new_emergency(self, text: str) -> bool:
        """A cry for help, and the family was not told in the last 2 minutes."""
        if phrases.did_it(text):                       # worse than anything already reported
            return self.clock() - self._act >= 120
        if phrases.crisis_level(text) == "direct":     # its own clock: a fall reported a minute ago must not hide this
            return self.clock() - self._crisis >= 120
        return phrases.is_emergency(text) and self.clock() - self._alerted >= 120

    def emergency(self, text: str) -> "bool | None":
        """A cry for help: tell the family now, without waiting for the model to decide. None: it is not one (or they were
        told just now). Otherwise whether the message really went out: the robot must never claim help is coming when it is not."""
        if not self.is_new_emergency(text):
            return None
        if phrases.fears_someone(text):            # the message would also reach the one they fear: ask first
            self.log("[action] emergency words heard, but someone at home may be the danger: nothing sent")
            return False
        self.log("[action] emergency words heard: telling the family")
        try:
            return self._alert(f"Người dùng vừa nói: {text.strip()[:200]}", phrases.crisis_level(text) == "direct" or phrases.did_it(text), phrases.did_it(text))
        except Exception as e:
            self.log(f"[action] alert failed: {type(e).__name__}")
            return False

    def _alert(self, text: str, crisis=False, act=False) -> bool:
        with self._sending:
            if self.clock() - (self._act if act else self._crisis if crisis else self._alerted) < 30:
                return True                        # the other one has just sent it
            text = (ACT_TEXT if act else CRISIS_TEXT) if crisis else text
            sent = bool(self.service and text) and self.service.family("help", text)
            if sent:
                if act:
                    self._act = self.clock()
                if crisis:                         # does not count as having reported a fall
                    self._crisis = self.clock()
                else:
                    self._alerted = self.clock()
            return sent

    def asleep(self) -> bool:
        """Motors off (put to sleep by voice or by the phone app), or on the way down."""
        if self.clock() < self.sleeping_until:        # nothing else may move the head while it is going down
            return True
        return json.loads(self._get("/motors/status")).get("mode") != "enabled"

    def audio_on(self) -> bool:
        """Music or radio is playing, or is paused only so that we can hear."""
        try:
            if self.service:
                return bool(self.service.paused or self.service.playing())
            return bool(self.held)
        except Exception:
            return False

    def go_to_sleep(self):
        self.sleeping_until = self.clock() + SLEEP_MOVE_S
        try:                                           # first, so the phone app knows before it sees the motors off
            if self.service:
                self.service.slept()
        except Exception as e:
            self.log(f"[action] could not tell the phone about sleep: {type(e).__name__}")
        self._post("/media/tracking/disable", {})
        self._post("/move/play/goto_sleep", {})        # the daemon releases the motors itself after the move

    def _follow_again(self):
        if self.head.weight():                        # asked now, not when the move began: they may have said "đứng yên" since
            self._quiet_post("/media/tracking/enable", {"weight": self.head.weight()})

    def ensure_motors(self):
        """With the motors off the daemon accepts moves and nothing happens: switch them on and stand the head up."""
        self.sleeping_until = 0.0
        if json.loads(self._get("/motors/status")).get("mode") == "enabled":
            return
        self._post("/motors/set_mode/enabled", {})
        self._post("/move/play/wake_up", {})
        self.sleep(3.0)

    def music(self):
        if self.sim:
            raise RuntimeError("Nhạc chỉ phát được trên robot thật.")
        if not self._music:
            raise RuntimeError("Chưa nối được dịch vụ nhạc trên robot.")
        return self._music

    def __call__(self, name: str, args: dict) -> str:
        """Run one allowed action. Always returns a short text for the model; never raises."""
        self.log(f"[action] {name}")
        try:
            if self.locked:
                return "Không làm gì lúc này, chỉ chuyển lời."
            if name in ("alert_family", "send_to_family"):
                text = str(args.get("message", "")).strip()
                sent = self._alert(text, args.get("kind") == "crisis") if name == "alert_family" else bool(self.service and text) and self.service.family("reply", text)
                if sent:
                    return SENT if name == "alert_family" else "Đã gửi tin cho người nhà, chưa biết ai đọc chưa."
                return "Không gửi được cho người nhà." + (" Khuyên bác gọi người thân hoặc 115." if name == "alert_family" else "")
            if name == "save_profile":
                values = {k: v for k, v in args.items() if k in ("name", "age", "you", "me") and v}
                if not (self.service and values):
                    return "Không lưu được."
                self.service.profile(values)
                return "Đã lưu."
            if name == "remember":
                return "Đã ghi nhớ." if self.memory.remember(args.get("fact", "")) else "Không lưu điều này."
            if name == "remember_item":
                done = self.memory.put_item(args.get("item", ""), args.get("place", ""))
                return {"saved": "Đã nhớ chỗ cất. Tên món đồ dễ nghe nhầm: nhắc lại món gì, ở đâu rồi hỏi 'đúng không ạ?'. Họ sửa thì gọi lại, món sai thì gọi với place rỗng.", "removed": "Đã xoá chỗ cất cũ.", "unknown": "Không có món này trong danh sách.",
                        "refused": "Không lưu điều này."}[done]
            if name == "forget":
                return f"Đã xoá {self.memory.forget(args.get('about', ''))} điều."
            if name == "play_music":
                source = args.get("source") if args.get("source") in ("radio", "youtube") else "youtube"
                query = str(args.get("query", ""))
                if self.service:                 # finding it takes 5-6 s: done while the robot says it will play
                    self.pending = Finding(lambda: self.service.queue(query, source))
                    return ("Đang tìm và sẽ phát ngay khi bạn nói xong. Chỉ nói MỘT câu thật ngắn, ví dụ 'Dạ, cháu mở " + query
                            + " cho bác ngay ạ.' KHÔNG nêu tên bài, KHÔNG hỏi thêm.")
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
                if self.quiet_music:
                    self.quiet_music.restore()
                return "Đã tắt nhạc."
            if name == "set_volume" and self.clock() - self._nudged < 15:
                return "Âm lượng vừa được chỉnh rồi, không chỉnh thêm. Chỉ xác nhận ngắn."
            if name == "set_volume":
                level = max(10, min(100, int(args.get("level", 50))))     # slider position, as on the phone
                try:
                    if not self.service:
                        raise RuntimeError("no service")
                    self.service.volume(level)
                except Exception:
                    self._post("/volume/set", {"volume": to_level(level)})
                return f"Âm lượng {level}."
            if name == "get_heart_rate":
                return heart.describe(self.heart.summary()) if self.heart else "Robot chưa nối với vòng đo nhịp tim nào."
            if name == "wifi_info":
                return describe_wifi(self.service.wifi() if self.service else None)
            if name == "set_timer":
                what = args.get("action")
                if not self.timers or what not in LABELS:
                    return "Không hẹn được việc này."
                if what == "say" and not str(args.get("message", "")).strip():
                    return "Không hẹn được: chưa biết cần nhắc điều gì."
                seconds = timers.delay_for(args.get("delay_minutes"), args.get("at"))
                kept = {k: v for k, v in args.items() if k in ("query", "source", "level", "message")}
                if what == "medicine":
                    which, asked_at = self.medicine_asked
                    repeat = [g for s, act, g in self.timers.pending() if act == "medicine" and g.get("id") == which]
                    if repeat and self.clock() - asked_at < 1800:     # "chưa, lát nữa": move the repeat, do not start a second reminder
                        self.timers.cancel_where(lambda act, g: not (act == "medicine" and g.get("id") == which))
                        self.timers.add(seconds, "medicine", repeat[0])
                        return f"Đã dời lần nhắc lại sang sau {spoken_time(seconds)}. CHƯA làm bây giờ."
                    kept["id"] = "m" + __import__("secrets").token_hex(4)     # its repeats share it: taking it in the morning must not cancel the evening's
                self.timers.add(seconds, what, kept)
                return f"Đã hẹn {LABELS[what]} sau {spoken_time(seconds)}. CHƯA làm bây giờ."
            if name == "medicine_taken":
                return self.medicine_taken()
            if name == "list_timers":
                waiting = self.timers.pending() if self.timers else []
                return "; ".join(f"{LABELS[a]} sau {spoken_time(s)}" for s, a, _ in waiting) or "Không có hẹn nào."
            if name == "cancel_timer" and (args.get("action") or "medicine") == "medicine" and self.medicine_asked[0] \
                    and self.clock() - self.medicine_asked[1] < 1800:          # the reminder just asked about, not the evening's
                which = self.medicine_asked[0]
                n = self.timers.cancel_where(lambda act, g: not (act == "medicine" and g.get("id") == which)) if self.timers else 0
                self.medicine_asked = (None, float("-inf"))
                self.log(f"[timer] medicine reminder stopped on request: {n} removed")
                return "Đã thôi nhắc uống thuốc lần này. Nói ngắn là cháu không nhắc nữa." if n else "Không có lần nhắc lại nào đang chờ."
            if name == "cancel_timer":
                n = self.timers.cancel(str(args.get("action") or "")) if self.timers else 0
                return f"Đã huỷ {n} hẹn. Nói là đã huỷ xong, không hỏi lại." if n else "Không có hẹn nào để huỷ."
            if name == "get_weather":
                when = args.get("when") if args.get("when") in ("now", "today", "tomorrow", "week") else "today"
                place = str(args.get("location") or "").strip()
                home = (self.memory.home() if self.memory else "") or getattr(config, "WEATHER_PLACE", "")
                if place and self.clock() - self._asked_home < 180 and weather.known_place(place):
                    self.memory.set_home(place)            # the answer to "where are you?": not asked again
                if place and home and not weather.known_place(place) and fold(place) != fold(home) and self._odd_place != fold(place):
                    self._odd_place = fold(place)          # "Nghệ An" has been heard as "Antalya": a far place is checked once
                    return (f"CHƯA tra: nghe được '{place}', không phải tên tỉnh Việt Nam quen thuộc, có thể nghe nhầm. Nhà của họ ở {home}. "
                            f"Hỏi lại đúng một câu: có phải họ hỏi thời tiết {home} không. Họ nói đúng là {place} thì gọi lại công cụ.")
                self._odd_place = ""
                self._asked_home = self.clock() if not place and not home else float("-inf")
                return json.dumps(weather.get_weather(place, when, home), ensure_ascii=False)
            if name == "web_search":
                from gemini_live import load_key
                found = search.web_search(str(args.get("query") or ""), load_key())
                if found.get("news"):            # read out like a friend over tea, not a newsreader: then talk about it
                    found["cách kể"] = NEWS_TALK
                return json.dumps(found, ensure_ascii=False)
            if name == "hold_head":
                self.head.set(args.get("still") is not False)
                if self.head.held:
                    self._post("/media/tracking/disable", {})
                    return "Đầu đã đứng yên, không nhìn theo nữa."
                if self.head.weight():
                    self._post("/media/tracking/enable", {"weight": self.head.weight()})
                return "Đầu cử động lại bình thường."
            if name in ("play_emotion", "dance") and self.head.held:
                return ("Đầu đang giữ yên theo lời họ: bỏ cử chỉ này, cứ nói tiếp, đừng nhắc tới." if name == "play_emotion" else
                        "CHƯA nhảy: họ đã bảo giữ yên đầu. Hỏi họ có muốn cho cháu cử động lại không; đồng ý thì gọi hold_head với still false rồi dance.")
            if name in ("play_emotion", "dance"):
                self.ensure_motors()
                move = moves.pick(args.get("emotion")) if name == "play_emotion" else __import__("random").choice(moves.DANCES)
                self._post("/media/tracking/disable", {})        # the recorded move drives the head: face following must not fight it
                self._post(f"/move/play/recorded-move-dataset/{moves.DATASET}/{move}", {})
                threading.Timer(8.0 if name == "play_emotion" else 14.0, self._follow_again).start()
                return "Đã làm." if name == "play_emotion" else "Đang nhảy."
            if name == "move_head" and args.get("direction") in HEADS:
                self.ensure_motors()
                self._post("/media/tracking/disable", {})        # or face following would pull the head straight back
                pitch, yaw = HEADS[args["direction"]]
                self._post("/move/goto", {"head_pose": {"x": 0, "y": 0, "z": 0, "roll": 0, "pitch": math.radians(pitch),
                                                        "yaw": math.radians(yaw)}, "duration": 1.0})
                threading.Timer(5.0, self._follow_again).start()
                return "Đã quay đầu."
            if name == "wiggle_antennas":
                self.ensure_motors()
                for deg in (40, -40, 40, -40, 0):
                    self._post("/move/set_target", {"target_antennas": [math.radians(deg), math.radians(-deg)]})
                    self.sleep(0.3)
                return "Đã vẫy ăng-ten."
            if name == "go_to_sleep":
                if not args.get("timer") and self.heard is not None and not phrases.sends_robot_to_sleep(self.heard) and self.clock() - self._asked_sleep > 60:
                    self._asked_sleep = self.clock()      # easily misheard, and then the robot is gone: ask first
                    return "CHƯA đi ngủ: nghe chưa chắc. Hỏi đúng một câu: 'Bác bảo cháu đi ngủ, hay bác cần việc khác ạ?' Họ xác nhận thì gọi lại go_to_sleep."
                keep = args.get("keep_audio")
                if keep is None and not self.sleep_asked and self.audio_on():
                    self.sleep_asked = True
                    return ("CHƯA đi ngủ. Đang có nhạc hoặc đài. Đừng giải thích, đừng nói về việc chưa ngủ được; chỉ hỏi đúng một câu: Bác có muốn để nhạc phát tiếp khi cháu ngủ không? "
                            "Nghe trả lời xong thì gọi lại go_to_sleep với keep_audio true hoặc false.")
                if keep is False:
                    self("stop_music", {})
                self.sleep_asked = False
                self.sleep_pending = True
                return "Được. Chúc ngủ ngon một câu ngắn; robot sẽ hạ đầu ngay sau câu đó."
            return "Không có lệnh này."
        except Exception as e:
            self.log(f"[action] {name} failed: {type(e).__name__}: {e}")
            return f"Không làm được: {e}"[:200]

    def timer_list(self):
        """What is set for later, for the app: seconds left, what will be done, and with what."""
        out = []
        for seconds, action, args in (self.timers.pending() if self.timers else []):
            item = args.get({"say": "message", "play_music": "query", "set_volume": "level"}.get(action, ""), "")
            out.append({"in_s": int(seconds), "what": LABELS[action], "item": str(item)[:300]})
        return out

    def nudge_volume(self, up: bool, lots=False) -> int:
        """Louder or softer by a step that can be heard: on the robot's own scale 10 points is about 6 dB (12 for "a lot").
        Steps on the phone's slider were too small near the top, where 12 of them is 3 dB. Returns the new slider position."""
        step = 20 if lots else 10

        def move(level):
            return max(40, min(100, level + (step if up else -step)))
        if self.quiet_music:
            level = self.quiet_music.shift(move)
        else:
            level = move(int(json.loads(self._get("/volume/current"))["volume"]))
            self._post("/volume/set", {"volume": level})
        self._nudged = self.clock()
        slider = int(round(to_slider(level)))
        self.log(f"[action] volume {'up' if up else 'down'} by the word filter: {slider}")
        return slider

    def medicine_taken(self) -> str:
        """Stop the reminder just asked about; otherwise the next one within two hours (taken a little early)."""
        if not self.timers:
            return "Đã ghi nhận."
        which, at = self.medicine_asked
        if which is None or self.clock() - at > 3 * 3600:
            soon = [a.get("id") for s, act, a in self.timers.pending() if act == "medicine" and s <= 2 * 3600]
            which = soon[0] if soon else None
        gone = self.timers.cancel_where(lambda act, a: not (act == "medicine" and a.get("id") == which)) if which else 0
        self.medicine_asked = (None, float("-inf"))
        self.log(f"[timer] medicine taken: {gone} reminder(s) stopped")
        return "Đã ghi nhận đã uống thuốc, không nhắc lại nữa. Khen nhẹ một câu." if gone else "Đã ghi nhận. Không có lời nhắc uống thuốc nào đang chờ."

    def _remind_medicine(self, args: dict):
        n, which = int(args.get("round") or 1), args.get("id") or "m" + __import__("secrets").token_hex(4)
        what = str(args.get("message") or "").strip()[:150]
        last = n >= config.MEDICINE_ROUNDS
        if not last and self.timers:                   # first: if this fails or nobody answers, it comes back
            try:
                self.timers.add(config.MEDICINE_AGAIN_MIN * 60, "medicine", {**args, "id": which, "round": n + 1})
            except Exception as e:
                self.log(f"[timer] medicine: could not set the next reminder: {type(e).__name__}")
        self.medicine_asked = (which, self.clock())
        self.log(f"[timer] medicine reminder {n} of {config.MEDICINE_ROUNDS}")
        if last:
            self.log(f"[timer] medicine: last reminder ({n}), not confirmed before")
        prompt = ("Đến giờ uống thuốc" + (f" ({what})" if what else "") + (f". Đây là lần nhắc thứ {n}, các lần trước chưa nghe họ nói đã uống" if n > 1 else "")
                  + ". Nhắc nhẹ nhàng một câu ngắn rồi hỏi bác đã uống chưa. Họ nói đã uống thì gọi medicine_taken. "
                  + ("Đây là lần nhắc cuối: họ chưa uống thì dặn uống ngay khi có thể, không nhắc thêm." if last else
                     f"Họ nói chưa thì khuyên uống bây giờ nếu được và nói cháu sẽ nhắc lại sau {config.MEDICINE_AGAIN_MIN} phút "
                     "(robot tự nhắc, không cần set_timer; chỉ gọi set_timer medicine nếu họ muốn một giờ khác). "
                     "Họ bảo không cần nhắc nữa thì gọi cancel_timer với action medicine rồi mới nói là đã thôi.")
                  + " Không trách, không doạ, không tự khuyên đổi liều hay bỏ thuốc.")
        if self.ask_medicine or self.ask:
            (self.ask_medicine or self.ask)(prompt)
        elif self.speak:
            self.speak(self.line("Đến giờ uống thuốc rồi ạ."))

    def fire(self, action: str, args: dict):
        """A timer is due: do it now, with nobody asking."""
        if action == "medicine":
            self._remind_medicine(args)
            return
        if action == "say":
            if self.speak:
                self.speak(str(args.get("message", ""))[:300])
            return
        if action == "go_to_sleep":
            args = {"keep_audio": True, "timer": True}              # nobody to ask: leave any audio as it is
        result = self(action, args)
        failed = result.startswith("Không")
        if action in ("play_music", "go_to_sleep") and not failed:
            self.after_speech()
            failed = action == "play_music" and not self.just_started
        self.just_started = self.sleep_pending = self.music_failed = False      # told below
        if failed and self.speak:
            self.speak(self.line(f"Đến giờ rồi nhưng cháu chưa {LABELS[action]} được ạ."))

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
                if isinstance(track, Finding):
                    track.result()               # raises if nothing was found
                if self.quiet_music:
                    self.quiet_music.lower()
                if self.service:
                    self.service.start()
                else:
                    self.music().play(track)
                self.playing, self.just_started = True, True
            except Exception as e:
                self.log(f"[action] music: {type(e).__name__}: {e}")
                self.music_failed = True
                if self.quiet_music:
                    self.quiet_music.restore()

    def _service(self, what):
        if self.service:
            try:
                getattr(self.service, what)()
            except Exception as e:
                self.log(f"[action] phone music {what}: {type(e).__name__}")

    def pause_music(self) -> bool:
        """True if music was interrupted (it is resumed after the conversation)."""
        self._service("pause")
        if self.quiet_music:
            self.quiet_music.restore()
        if self.service:                        # everything plays through the service
            return bool(self.service.paused)
        if self.sim or not self._music:
            return False
        try:                                    # started by voice; ask the robot, it may predate this run
            if self.music().status().get("playing"):
                self.music().pause()
                self.held = True
        except Exception as e:
            self.log(f"[action] music pause: {type(e).__name__}")
        return self.held or bool(getattr(self.service, "paused", False))

    def resume_music(self):
        if getattr(self.service, "paused", False) and time.monotonic() - getattr(self.service, "paused_at", time.monotonic()) > config.MUSIC_BACK_S:
            self.log("[action] the talk was long: the music from before it stays off")
            self._service("stop")
            return
        if self.quiet_music and getattr(self.service, "paused", False):
            self.quiet_music.lower()
        self._service("resume")
        if self.held:
            self.held = False
            self._quietly("resume")

    def _quietly(self, what):
        try:
            getattr(self.music(), what)()
        except Exception as e:
            self.log(f"[action] music {what}: {type(e).__name__}")
