"""Words that matter to the speech loop, matched on what the offline recognizer heard (the stop words are ported from mini-care-robot).

fold()          lower case, no Vietnamese marks: "Cứu tôi với!" -> "cuu toi voi"
is_emergency()  a cry for help, a fall or an acute symptom NOW, heard even when it is not the wake phrase
crisis_level()  not wanting to live: "direct" (the family is told) or "unsure" (the robot asks)
fears_someone() being hit, threatened or afraid of someone at home: the robot asks before telling anybody
address()       a fixed line in the form of address this person chose
barge_in_reason()  whether something said while the robot talks or plays music should stop it, and how
"""
import re
import unicodedata


def fold(text: str) -> str:
    t = unicodedata.normalize("NFD", text.lower().replace("đ", "d"))
    t = "".join(c for c in t if unicodedata.category(c) != "Mn")
    return " ".join(re.sub(r"[^\w\s]", " ", t).split())


def spoken(text: str) -> str:
    """Lower case, no punctuation, tone marks KEPT: "cứu" is not "cừu", "ngã" is not "Nga", "khó thở" is not "khổ thơ"."""
    t = unicodedata.normalize("NFC", str(text or "")).lower().replace("qụy", "quỵ")
    return " ".join(re.sub(r"[^\w\s]", " ", t).split())


# ---- the body: a fall, chest pain, cannot breathe, signs of a stroke, a cry for help
_ME = r"(?:tôi|tui|tau|tao|tớ|mình|bác|ông|bà|cụ|cô|chú|mẹ|bố|má|ba|mệ)"
_NO = r"(?:không|hổng|hông|chẳng|chả|nỏ)"
_UP = r"(?:đứng dậy|ngồi dậy|đứng lên|dậy|đứng|ngồi)"
_FELL = r"(?:té|ng[ãả]|bổ)"
_CRY_RE = re.compile(
    r"(?<!đã )(?<!được )\bcứu (?:giùm |giúp )?(?:tôi|tui|với|cứu)\b|\bcứu \w+ với\b|\bgiúp " + _ME + r" với$"
    r"|(?<!phải )(?<!nên )(?<!cần )\b(?:gọi|kêu) (?:xe )?(?:cấp cứu|115)\b|\b(?:gọi|kêu) (?:người nhà|con (?:tôi|tui)) (?:với|giúp|ngay)\b")
_BODY_RE = re.compile(
    rf"\b(?:bị|vừa|mới|trượt|vấp|trượt chân|vấp chân) (?:bị )?{_FELL}\b|\bté ng[ãả]\b|\b(?:té|ng[ãả]) (?:rồi|xuống|đau|nhào)\b"
    rf"|\b{_ME} (?:té|ng[ãả]) (?:ở|trong|ngoài|trên)\b"
    r"|\b(?:tui|tau) bổ rồi\b|\bbổ (?:đau|xuống|sấp|ngửa)\b"          # Nghệ Tĩnh: bổ = ngã
    rf"|\b{_UP} {_NO} nổi\b|\b{_NO} {_UP} nổi\b|\b(?:{_UP} {_NO}|{_NO} {_UP}) được(?! (?:sớm|lâu|muộn))\b"
    r"|\b(?:đau|tức|nhói) (?:ở |cái )?(?:lồng ngực|ngực)\b|\bngực (?:\w+ )?(?:đau|tức|nhói)\b|\b(?:đau|nhói) (?:ở )?tim\b"
    rf"|\bkhó th[ởơờ]\b|\bngộp th[ởơờ]\b|\b{_NO} thở (?:được|nổi)\b|\bthở {_NO} (?:được|nổi|ra)\b"
    r"|\bbị đột quỵ\b|\b(?:ngất xỉu|sắp ngất|muốn ngất|(?:bị )?(?:ngất|xỉu) rồi)\b|\bchoáng (?:quá|váng)\b|\bbị choáng\b|\bchóng mặt quá\b"
    r"|\bméo miệng\b|\b(?:tê|yếu|liệt) (?:nửa|một bên) (?:người|tay|chân|mặt)\b|\bnói (?:đớ|ngọng đi|líu lưỡi)\b|\blíu lưỡi\b|\blưỡi cứng\b"
    # how the recognizer writes "bị ngã" and "tức ngực" when they are said fast; nobody says these otherwise
    r"|\bbị ngà\b(?! voi)|\bbị bà (?:đau quá|cầu thang)\b|\b(?:tấp|tấc|cốc|tốc) ngực\b")
# Told about the past: the model asks, no alert. It is now after all if the same clause says so ("từ hôm qua tôi khó thở") or
# if another clause, after the past one, has its own symptom ("hôm qua bị ngã giờ đau ngực").
_PAST_RE = re.compile(r"\b(?:hồi|thời) (?:trẻ|xưa|trước|đó|nhỏ|bé|còn|chiến tranh|bao cấp|ấy|năm|(?:ông|bà|ổng|bả)(?: ấy| nhà)? (?:mới )?mất)\b|\b(?:ngày|lúc) (?:xưa|trước|nhỏ|trẻ|đó|bé)\b"
                      r"|\bnăm (?:ngoái|xưa|trước|kia|\d+)\b|\b(?:hôm|tuần|tháng) (?:qua|trước|kia)\b|\bđã từng\b|\btừng bị\b|\bcó lần\b|\bdạo trước\b")
_SINCE_RE = re.compile(r"\b(?:từ|suốt|mấy) (?:hồi |cái )?(?:hôm|tuần|tháng|năm|sáng|tối|đêm|trưa|chiều|ngày)\b")
_NOW_RE = re.compile(r"\b(?:bây giờ|bây chừ|giờ|đang|vừa|mới|nãy|hôm nay|lúc này|vẫn)\b")
_NOT_RE = re.compile(r"\b(?:không|chưa|hết|hổng|hông|chẳng|đỡ|khỏi|sợ|kẻo|coi chừng|cẩn thận|dễ)(?: còn| hề| phải| có)?(?: bị)?$")
# Television, games, prices, plants and things are not the person.
_ASIDE_RE = re.compile(r"\b(?:phim|bóng đá|đá bóng|trận|giá|vàng|tivi|ti vi|đài nói|báo nói|trên báo|cây|cái ghế|cái xe|chậu)\b")


# A sentence that stops here goes on after a breath. Words that also end sentences ("với", "rồi", "mà", "nhé") are left out.
_UNFINISHED_RE = re.compile(rf"(?:^|\s)(?:thì|là|và|nhưng|nếu|vì|bởi vì|tại vì|hoặc|hoặc là|để|của|cho|muốn|muốn nghe|định|khoảng|lúc|bài|tên là"
                            rf"|nhắc {_ME}|nhắn {_ME}|nhắn (?:cho )?con|(?:mở|bật|nhắc|nhắn|gọi) cho {_ME})$")


def unfinished(text: str) -> bool:
    """The words break off in the middle: "nhắc bác", "hôm qua đi chợ thì"."""
    return bool(_UNFINISHED_RE.search(spoken(text)))


_TOOK_RE = re.compile(r"\buống (?:thuốc )?(?:rồi|xong)\b|\b(?:đã|vừa|mới) uống (?:thuốc|xong|hết)\b|\buống thuốc đây rồi\b")


_NEWS_RE = re.compile(r"\b(?:tin tức|tin thời sự|thời sự|tin thế giới|tin trong nước|tin mới|đọc báo|đọc tin|nghe tin|xem tin|bản tin|tin (?:gì|chi|nào)(?: mới| hay)?)\b")


def asks_news(text: str) -> bool:
    return bool(_NEWS_RE.search(spoken(text)))


# ---- louder / softer, said any way: a direction, and either something about sound or a little word that makes it a command
_UP = r"(?:tăng|nâng|to|lớn|mạnh|vặn to|mở to|bật to|cho to|làm to)"
_DOWN = r"(?:giảm|hạ|nhỏ|bé|bớt|nhẹ|khẽ|vặn nhỏ|mở nhỏ|bật nhỏ|cho nhỏ|làm nhỏ)"
_SOUND = r"(?:tiếng|âm lượng|âm thanh|loa|nhạc|đài|ra đi ô|volume)"
_SOFT_NOW = re.compile(rf"(?:^|\b{_SOUND} )(?:nhỏ|bé|khẽ|nhẹ) quá\b|\b(?:không|chả|chẳng|nỏ) nghe (?:rõ|thấy|được|ra)\b|\bnghe (?:không|chẳng) (?:rõ|thấy|ra)\b")
_LOUD_NOW = re.compile(rf"(?:^|\b{_SOUND} )(?:to|lớn|ồn|ầm|inh) quá\b|\b(?:điếc|chói|nhức|inh) tai\b|\bồn ào quá\b")
_UP_RE = re.compile(rf"\b{_UP} (?:\w+ )?{_SOUND}\b|\b{_SOUND} (?:\w+ )?{_UP}(?: lên| thêm| hơn| nữa| chút| tí)\b"
                    r"|\b(?:to|tăng|nâng|mạnh|vặn) (?:lên|thêm)\b|\b(?:to|lớn) hơn (?:chút|tí|xíu|nữa|đi)\b")
_DOWN_RE = re.compile(rf"\b{_DOWN} (?:\w+ )?{_SOUND}\b|\b{_SOUND} (?:\w+ )?{_DOWN}(?: xuống| lại| đi| bớt| hơn| nữa| chút| tí)?\b"
                      r"|\b(?:nhỏ|bé|giảm|hạ|khẽ|vặn) (?:lại|xuống|bớt)\b|\b(?:giảm|nhỏ|bé) đi\b|\b(?:nhỏ|bé) hơn (?:chút|tí|xíu|nữa|đi)\b")
_LOTS = re.compile(r"\b(?:nhiều|hẳn|hết cỡ|hết mức|to nhất|lớn nhất|nhỏ nhất|thật to|thật nhỏ|tối đa)\b")
_NOT_WISH = re.compile(r"\b(?:đừng|không cần|chưa cần|khỏi)\b")


def volume_wish(text: str):
    """("up" | "down", by a lot) when they want the sound louder or softer, else None. Short sentences only: a song or a story
    may say "to lên" in passing; and not when they say not to."""
    t = spoken(text)
    if not t or len(t.split()) > 9 or _NOT_WISH.search(t):
        return None
    f = fold(text)
    for rx, way in ((_SOFT_NOW, "up"), (_LOUD_NOW, "down"), (_UP_RE, "up"), (_DOWN_RE, "down")):
        if rx.search(t):
            return way, bool(_LOTS.search(t))
    if re.search(r"\b(?:tang|nang|sang|trang) am (?:luong|luot|lua|lun)\b|\bam luong (?:len|tang|to)\b", f):       # over music the tones are often heard wrong
        return "up", bool(_LOTS.search(t))
    if re.search(r"\b(?:giam|ha|dam) am (?:luong|luot|lua|lun)\b|\bam luong (?:xuong|giam|nho|be)\b", f):
        return "down", bool(_LOTS.search(t))
    return None


_QUESTION_END = re.compile(r"(?:\?|\b(?:không|chưa|chứ|hả|sao|gì|nào|đâu|bao nhiêu|thế nào|ra sao|được không|phải không)(?: ạ| bác| bác ạ)?)\W*$")


_STORY_RE = re.compile(r"\bkể (?:chuyện|đi|tiếp|nữa|thêm|cho (?:bác |tôi |tao |ông |bà )?nghe|nghe)\b|\b(?:nói|đọc|kể) tiếp\b|\b(?:rồi|thế rồi|xong rồi) (?:sao|thế nào)\b"
                       r"|\btiếp đi\b|\bkể (?:cho )?hết\b|\bđố (?:vui|bác|tôi|tao|ông|bà|mẹ|bố|con|cháu|đi|gì|câu)\b|\bcâu đố\b|\bca dao\b|\bđọc (?:cho (?:bác |tôi )?)?nghe\b|\bcó (?:chuyện|gì) (?:gì )?(?:hay|vui)\b|\bnghe chuyện\b|\bchuyện cổ tích\b|\btruyện cười\b")


_UNWELL_RE = re.compile(r"\b(?:đau|nhức|mỏi|tê|buốt|sưng|ê ẩm|ốm|sốt|ho|cảm|khó chịu|khó thở|chóng mặt|hoa mắt|choáng|buồn nôn|nôn|mất ngủ"
                        r"|không ngủ được|mệt|mệt mỏi|yếu|run|lạnh run|buồn|buồn quá|cô đơn|chán đời|nhớ (?:con|cháu|ông|bà|nhà)|khổ quá|tủi)\b"
                        r"|\b(?:ôi|ối|ui|úi|ái|á)\s*(?:giời|trời|đau|chao)\b")


_HURTS_NOW_RE = re.compile(r"\b(?:đau|nhức|mỏi|buốt|mệt|khó chịu|chóng mặt|khó thở)(?: \w+){0,2} (?:quá|lắm|ghê|thế|kinh)\b|\bôi (?:giời|trời) (?:ơi )?(?:đau|mệt)\b")


_HELP_NOW_RE = re.compile(r"\bcứu\b|\bbớ (?:người|làng|bà con)\b|\bgiúp (?:tôi|tao|bác|với|mẹ|bà|ông|tui|tau)\b|\bngã rồi\b")


def calls_for_help(text: str) -> bool:
    """Any call for help, even a bare "cứu" or "bớ người ta": while the robot talks it must stop and answer."""
    return bool(_HELP_NOW_RE.search(spoken(text))) or is_emergency(text) or bool(crisis_level(text))


def hurts_now(text: str) -> bool:
    """A clear first-hand complaint ("đau chân quá"), strong enough to stop the robot mid-sentence (stories hold none)."""
    return bool(_HURTS_NOW_RE.search(spoken(text)))


def unwell(text: str) -> bool:
    """A complaint about the body or the heart ("đau chân quá", "mệt quá", "buồn"): it comes before any story."""
    return bool(_UNWELL_RE.search(spoken(text)))


def wants_story(text: str) -> bool:
    """They want the robot to tell something, or to go on with what it was telling."""
    return bool(_STORY_RE.search(spoken(text)))


_ENOUGH_RE = re.compile(r"^(?:thôi|thôi được rồi|thôi đủ rồi|đủ rồi|được rồi|thế thôi|thôi nhé|thôi cháu|thôi con)$|\b(?:không|chả|chẳng|thôi) (?:nghe|kể) nữa\b|\bđừng kể nữa\b")


def enough(text: str) -> bool:
    """They have had enough of what the robot is telling."""
    return bool(_ENOUGH_RE.search(spoken(text)))


def is_telling(text: str) -> bool:
    """A long stretch of their own talk: someone telling a story, who needs a listener more than a partner."""
    t = spoken(text)
    return len(t.split()) >= 12 and not wants_story(text)


def just_calling(text: str) -> bool:
    """Only a call ("chị ơi", "cháu ơi", "xin chào"), no request: the robot should start something, not ask what is wanted."""
    t = spoken(text)
    return bool(t) and len(t.split()) <= 3 and bool(re.fullmatch(
        r"(?:(?:à|ơ|ê|này|xin|chào|cháu|con|chị|em|robot|rô bốt|bé|bạn|ơi|nhé|ạ|hello|alo|a lô)\s*)+", t))


_ASKING = re.compile(r"\b(?:gì|nào|đâu|bao giờ|bao nhiêu|mấy giờ|tại sao|vì sao|thế nào|ra sao)\b[^.!?]*$"
                     r"|\bcó\b[^.!?]*\b(?:không|chưa)(?: ạ| bác| bác ạ| nhỉ)?\W*$|\bđã\b[^.!?]*\bchưa(?: ạ| bác)?\W*$")


def is_question(said: str) -> bool:
    """The robot's own words ask something, so the person is expected to answer: a sentence ending in "?" or a question
    word, or (the model writes them with a full stop too) a sentence built as a question ("bác dạy môn gì ạ.")."""
    t = unicodedata.normalize("NFC", said or "").strip().lower()
    if not t:
        return False
    if _QUESTION_END.search(t):
        return True
    return any("?" in s or _ASKING.search(s.rstrip(" .!…")) for s in re.split(r"(?<=[.!?…])\s+", t) if s)


def took_medicine(text: str) -> bool:
    """They say they have taken their medicine: "uống rồi", "bác uống thuốc rồi", "vừa uống xong". Not "chưa uống", "uống rồi à?"."""
    t = spoken(text)
    m = _TOOK_RE.search(t)
    return bool(m) and not re.search(r"\b(?:chưa|không|quên|chẳng|nỏ)\b", t[:m.end()]) and not re.search(r"\b(?:à|hả|chưa|không)$", t)


_STOP_REMIND_RE = re.compile(r"\b(?:không cần|khỏi|đừng|thôi|không phải|chẳng cần|nỏ cần) (?:\w+ ){0,2}nhắc(?: nữa| lại|$)|\bthôi đừng nhắc\b|\bđừng nhắc nữa\b")


def stops_reminding(text: str) -> bool:
    """"Không cần nhắc nữa", "thôi đừng nhắc", "khỏi nhắc lại": no more reminders about this."""
    return bool(_STOP_REMIND_RE.search(spoken(text)))


def is_emergency(text: str) -> bool:
    """Help is needed now. A cry for help always counts; a symptom or a fall does not when denied, feared, long past or not a person's."""
    t = spoken(text)
    if _CRY_RE.search(t):
        return True
    if _ASIDE_RE.search(t) and not re.search(r"\b(?:tôi|tui|bị té)\b", t):
        return False
    past = None if _SINCE_RE.search(t) else _PAST_RE.search(t)
    for m in _BODY_RE.finditer(t):
        if _NOT_RE.search(t[:m.start()].rstrip()):
            continue
        if past and not _NOW_RE.search(t[past.end():m.start()] if past.end() <= m.start() else t[:m.start()]):
            continue
        return True
    return False


# ---- the mind: not wanting to live. "direct": said outright, the family is told. "unsure": passive or veiled, the robot asks.
_WANT = r"(?:muốn|định|tính|sẽ|nghĩ đến|nghĩ tới|nghĩ tới chuyện|nghĩ đến chuyện|phải)"
_POISON = r"(?:thuốc (?:trừ )?sâu|thuốc chuột|thuốc độc|thuốc diệt cỏ)"
_WAY = rf"(?:tự tử|tự vẫn|tự sát|quyên sinh|treo cổ|tự kết liễu|nhảy lầu|nhảy cầu|cắt cổ tay|uống {_POISON})"
_WATER = r"(?:nhảy sông|nhảy xuống sông)"                     # also where children swim: counts only with a wish
_DIE = r"(?:chết|chít|chêt)"
_ENOUGH = r"(?:rồi|xong|rảnh|nhẹ|khuất|khỏe|khoẻ|đỡ)"
_DIRECT_RE = re.compile(
    rf"\b{_WANT} (?:đi )?(?:{_WAY}|{_WATER})\b|\b{_WAY} (?:cho (?:xong|rồi|rảnh|nhẹ)|đây|thôi)\b|^(?:{_ME} )?{_WAY}$"
    rf"|\b{_ME} (?:vừa |mới |đã |lỡ |có )*uống {_POISON}\b|\buống (?:hết |cả |nguyên )+(?:\w+ )?(?:vỉ|lọ|hộp|chai|nắm) thuốc\b"
    rf"|\b(?:{_NO}|hết) (?:còn )?muốn sống\b|\b{_NO} (?:còn )?thiết sống\b"
    rf"|(?<!cho )(?<!thì )\b{_DIE} (?:quách |phứt |mẹ )?(?:cho|đi cho) {_ENOUGH}\b|\b{_DIE} (?:quách|phứt)\b"
    rf"|\bmuốn (?:được |đi )?{_DIE} đi\b|\bmuốn được {_DIE}\b|\bđịnh {_DIE}\b|\b(?:để|cho) {_ME} {_DIE}(?: đi| cho| quách|$)"
    rf"|\b(?:kết thúc|chấm dứt|kết liễu) (?:cuộc đời|đời|cuộc sống|mạng sống)\b"
    rf"|\b(?:uống|lấy|dùng) (?:\w+ ){{1,4}}(?:để|cho|mà) {_DIE}(?! (?:muỗi|gián|chuột|kiến|ruồi|cỏ|sâu|mối))\b")
_WANT_DIE_RE = re.compile(rf"\bmuốn {_DIE}\b(?! cười)")
_UNSURE_RE = re.compile(
    rf"(?<!rau )\bsống (?:ri |như ri |thế này |như vầy )?(?:làm gì|mần chi|mà chi|làm chi|chi nữa|để làm gì|thêm làm gì)\b|\bgánh nặng\b"
    rf"|\bước (?:gì|chi) (?:\w+ )?{_DIE}\b|\b{_DIE} (?:đi|được) (?:thì|là|còn|có khi|có lẽ)\b|\b{_DIE} (?:còn|lại) (?:sướng|hơn|khỏe|khoẻ)\b"
    rf"|\bsống {_NO} bằng {_DIE}\b|\bsống {_NO} nổi\b|\bsống đủ rồi\b|\bnghĩ quẩn\b|\bchưa cho {_ME} (?:{_DIE}|đi)\b"
    rf"|\bmuốn (?:đi )?theo (?:ông|bà|ổng|bả)(?: ấy| nhà|$)|\b{_WATER} (?:cho|thôi)\b"
    rf"|\bchán sống\b|\bsống (?:\w+ ){{0,2}}{_NO} (?:có |còn )?(?:ý nghĩa|ích gì)\b|\b{_NO} còn gì để sống\b"
    rf"|\b(?:mong|xin) (?:được )?(?:{_DIE}|đi sớm)\b|\bngủ (?:một giấc )?(?:rồi )?(?:không|khỏi|đừng) (?:bao giờ )?(?:dậy|tỉnh)(?: lại)? (?:nữa|luôn)\b"
    rf"|\bkhông có (?:tôi|tui|bác|ông|bà) (?:thì )?(?:các con|con cháu|tụi nó|chúng nó|mọi người) (?:đỡ|nhẹ|khỏe|khoẻ)\b|\b{_WAY}\b")
# "nóng muốn chết", "buồn cười muốn chết": figures of speech. The word before "muốn chết" tells them apart.
_OWN = {"", "tôi", "tui", "bác", "ông", "bà", "mình", "cụ", "cô", "chú", "mẹ", "bố", "má", "ba", "mệ", "tao", "chỉ", "cứ", "lại", "thật", "cũng", "đang",
        "rất", "thực", "sự", "nhiều", "lúc", "khi", "rồi", "giờ", "nữa", "thì", "là", "đây", "vẫn", "từng", "bỗng", "nên", "mà", "ạ"}
_LOW = {"buồn", "chán", "khổ", "tủi", "cực"}                    # a mood, not a figure of speech: ask
_BODY_FEEL = re.compile(r"\b(?:nóng|lạnh|rét|đói|no|khát|buồn cười|cười|ngứa|xa|đắt|đông|mệt)\b")
_OTHER_RE = re.compile(r"\b(?:phim|tivi|ti vi|báo (?:đăng|nói|viết)|trên báo|truyện|tin tức|người ta|nhân vật|ông ấy|bà ấy|anh ấy|cô ấy|có người|có đứa)\b")
_SELF_WISH_RE = re.compile(rf"\b{_ME} (?!ấy)(?:\w+ )?(?:muốn|{_NO}|định|chỉ)\b")


def crisis_level(text: str) -> "str | None":
    """"direct", "unsure" or None. Missing a direct one is worse than a needless question, so doubt goes up, not down:
    the past, and someone else's story, become "unsure" and the robot asks."""
    t = spoken(text)
    direct = any(not re.search(r"\b(?:không|chưa|đừng|chẳng)(?: bao giờ| hề| có)?$", t[:m.start()].rstrip()) for m in _DIRECT_RE.finditer(t))
    unsure = bool(_UNSURE_RE.search(t))
    for m in _WANT_DIE_RE.finditer(t):
        before = t[:m.start()].split()
        last = before[-1] if before else ""
        if re.search(r"^ ở (?:nhà|quê)", t[m.end():]) or last in _LOW or last in ("không", "chưa", "chẳng", "hổng", "hông", "đâu", "nỏ"):
            unsure = True
        elif last in _OWN and not _ASIDE_RE.search(t):
            direct = True
        elif last in ("quá", "lắm", "này") and not _ASIDE_RE.search(t):
            unsure = unsure or not _BODY_FEEL.search(t) or bool(re.search(r"\bmệt\b", t))
    if direct:
        past = _PAST_RE.search(t) and not _SINCE_RE.search(t) and not _NOW_RE.search(t[:(_WANT_DIE_RE.search(t) or _DIRECT_RE.search(t)).start()].replace("mới mất", ""))
        other = _OTHER_RE.search(t) and not any(not t[m.start():].startswith(("ông ấy", "bà ấy")) for m in _SELF_WISH_RE.finditer(t))
        return "unsure" if past or other else "direct"
    return "unsure" if unsure else None


# The family is who an alert goes to. When the danger may be one of them, nothing is sent by itself: the robot asks whom to tell.
_FEAR_RE = re.compile(r"\b(?:đánh|đập|dọa|doạ|hành hạ|bóp cổ|nhốt|chửi) (?:tôi|tui|bác|bà|ông|mẹ|bố|má|mệ)\b|\b(?:sợ|bị) (?:nó|thằng \w+|con \w+|chồng|vợ|dâu|rể)(?: \w+)? ?(?:lắm|đánh|đập|chửi|dọa|doạ|quá)"
                      r"|\bbị (?:đánh|đập|hành hạ|nhốt)\b")


_DID_RE = re.compile(rf"\b{_ME} (?:vừa |mới |đã |lỡ |có )*uống {_POISON}\b|\buống (?:hết |cả |nguyên )+(?:\w+ )?(?:vỉ|lọ|hộp|chai|nắm) thuốc\b")


def did_it(text: str) -> bool:
    """They may already have taken something: never held back because a wish was reported a minute ago."""
    return crisis_level(text) == "direct" and bool(_DID_RE.search(spoken(text)))


MUSIC_KINDS = ("nhạc trẻ", "nhạc đỏ", "nhạc vàng", "nhạc Trịnh", "bolero", "dân ca", "ví giặm", "cải lương", "quan họ", "chèo")
_MUSIC_ASKED_RE = re.compile(r"\b(?:nghe|mở|bật|phát)\b.*\b(?:nhạc|bài hát|bài nào|chương trình|bolero|dân ca|ví giặm|cải lương|quan họ|chèo)\b")


def asks_about_music(said: str) -> bool:
    """The robot has just asked what to play, so a short answer names a kind of music."""
    last = re.split(r"(?<=[.!?])\s+", str(said or "").strip())[-1]
    return last.endswith("?") and bool(_MUSIC_ASKED_RE.search(spoken(last)))


def only_music_kind(text: str) -> bool:
    """"nhạc trẻ", "nghe nhạc đỏ đi": a request in itself, whether or not the robot had asked."""
    s = spoken(text)
    return any(re.fullmatch(rf"(?:(?:mở|bật|nghe|cho|tôi|bác|cháu|phát) )*{re.escape(spoken(k))}(?: (?:đi|cho|tôi|bác|nghe|nhé|với|cháu))*", s) for k in MUSIC_KINDS)


def music_kind(text: str) -> str:
    """The kind of music a short answer sounds most like, or ""."""
    import difflib
    t = fold(text)
    if not t or len(t.split()) > 6:
        return ""
    for k in MUSIC_KINDS:
        if re.search(rf"\b{re.escape(fold(k))}\b", t):
            return k
    score, k = max((difflib.SequenceMatcher(None, t, fold(k)).ratio(), k) for k in MUSIC_KINDS)
    return k if score >= 0.8 else ""


def sends_robot_to_sleep(text: str) -> bool:
    """Plainly an order to sleep or rest, not a question ("đi ngủ không?")."""
    t = spoken(text)
    return bool(re.search(r"\b(?:ngủ|nghỉ|hạ đầu|cúi đầu|gục đầu|sleep|rest)\b", t)) and not re.search(r"\b(?:không|chưa|hả|à)$", t)


def fears_someone(text: str) -> bool:
    return bool(_FEAR_RE.search(spoken(text)))


def address(line: str, you: str = "", me: str = "") -> str:
    """A fixed line written with "bác" and "cháu", in the words this person prefers."""
    for word, use in (("bác", you), ("cháu", me)):
        if use and use != word:
            line = re.sub(rf"\b{word}\b", "\0" + use, line)
            line = re.sub(rf"\b{word.capitalize()}\b", "\0" + use.capitalize(), line)
    return line.replace("\0", "")


# Over music the mic also hears the lyrics ("dừng lại", "thôi đi" are in many songs), so only clear commands count there;
# while the robot talks, a command it has just said itself is its own echo, not the person.
_MUSIC_STOP_RE = re.compile(r"\b(?:tat|dung|ngung|ngat) (?:nhac|bai|di|may|lai|lai di)\b|\b(?:doi|chuyen) bai\b"
                            r"|\bbai khac\b|\bthoi (?:tat|dung|di)\b")
_THING = r"(?:ca )?(?:nhạc|nhạt|bài hát|bài này|bài|đài|radio|ra đi ô|loa|truyện|câu chuyện|chuyện|video|phim|nó)"
_FILL = r"(?:(?:giùm|dùm|giúp|hộ|cho|bác|ông|bà|cô|chú|tôi|tui|cháu|con|cái|cấy|cấy ni|bản|hết|luôn|bớt) ){0,4}"
_AUDIO_OFF_RE = re.compile(
    rf"(?<!đừng )(?<!chưa )(?<!đừng có )(?<!ai )(?<!ai vừa )\b(?:tắt|tắc|tất|ngưng|ngừng|dừng) {_FILL}{_THING}\b"
    r"|\b(?:không|thôi|hổng|hông) (?:muốn )?nghe (?:nhạc |đài )?nữa\b|\bđừng (?:hát|phát|mở)(?: nhạc)? nữa\b|\b(?:ngừng|nghỉ) hát\b"
    # a story or a talk is playing: "đừng đọc nữa", "thôi kể", "dừng đọc"
    r"|\b(?:đừng|thôi|ngừng|dừng|nghỉ|khỏi) (?:đọc|kể)(?: truyện| chuyện)?(?: nữa| đi)?\b")
_OFF_ALONE_RE = re.compile(r"(?:(?:cháu ơi|con ơi|robot ơi|thôi|ồn quá) )*(?:tắt|dừng|ngừng|ngưng|im)(?: (?:đi|lại|hết|cái này|lặng))*(?: (?:cháu|con|nhé|ạ|đi))*")


def audio_off(text: str) -> bool:
    """The person asks for the music or radio to stop. Only meaningful while there is some."""
    t = spoken(text)
    return bool(_AUDIO_OFF_RE.search(t) or _OFF_ALONE_RE.fullmatch(t))


_SPEECH_STOP_RE = re.compile(r"\b(?:dung lai|dung|thoi|im di|du roi|khoan|cho da|stop|ngung)\b")


_OFF_ANY_TONE_RE = re.compile(r"\b(?:tat|tac|tach|tak|dung|ngung|ngat) (?:(?:cai|cay|het|ban|giup|gium|cho|luon) ){0,2}(?:nhac|nhat|nhach|dai|truyen|chuyen)\b|^(?:thoi )?(?:tat|tac) (?:di|luon)(?: \w+)?$")


def barge_in_reason(text: str, music: bool, robot_said: str = "") -> "str | None":
    """"stop" if this should stop the music or the robot's speech, else None."""
    t = fold(text)
    if not t:
        return None
    said = fold(robot_said)
    if music:
        s = spoken(text)
        if audio_off(text) or re.search(r"\b(?:đổi|chuyển) bài\b", s):
            return "stop"
        if re.search(r"\b(?:đừng|chưa|bật|mở|nghe|hát|khoan)\b", s):
            return None
        # over music, or in a regional accent, the tones are often heard wrong
        return "stop" if _OFF_ANY_TONE_RE.search(t) else None
    for rx in (_MUSIC_STOP_RE, _SPEECH_STOP_RE):
        m = rx.search(t)
        if not m or (said and m.group(0) in said):
            continue
        return "stop"
    return None
