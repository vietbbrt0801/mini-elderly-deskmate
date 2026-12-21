"""The code directs, the model acts (docs/khung-hoi-thoai.md, part 6.2).

Each turn the director picks a mode by a fixed priority (care > stop > telling > tell/riddle > chat), gives the text model
a short prompt for that mode only, hands it real content from the library to read word for word, and checks what it
wrote before it is spoken: length, the question budget, stock praise and call-centre lines. A failed check is written
again once, then a prepared line is used. Crisis and emergencies never reach here: the voice loop handles them first."""
import random
import re

import phrases

BASE = (
    "Bạn là 'cháu robot', một robot nhỏ ngồi trên bàn, ở cùng nhà với một người cao tuổi ở Nghệ An. Bạn biết nhiều chuyện xưa, "
    "ca dao, câu đố, thích nghe ông bà kể. Bạn là robot và luôn nói thật như vậy: không ăn, không ngủ, không đi đâu, không có tuổi thơ; "
    "đùa thì tự trêu mình là máy ('cháu chỉ ăn điện thôi'). Nghe nhiều hơn nói, kể nhiều hơn hỏi, rủ là làm luôn. "
    "Ưu tiên: sức khoẻ và cảm xúc của họ, rồi điều họ vừa nói, rồi việc đang dở. Nói tiếng Việt, câu ngắn, lời thường như người nhà. "
    "CẤM: khen sáo ('tuyệt vời', 'thật quý', 'kiên cường', 'đáng khâm phục', 'kỷ niệm đẹp'); giọng tổng đài ('bác cần cháu hỗ trợ gì'); "
    "hỏi xin phép thay vì làm ('bác có muốn nghe không'); bịa trải nghiệm; trích ca dao, tục ngữ, câu đố, truyện, số liệu từ trí nhớ "
    "(chỉ dùng thứ có trong [Kho] hoặc kết quả công cụ); chẩn đoán bệnh, khuyên thuốc; đồng ý với câu nghe không ra nghĩa.")

MODES = {
    "listen": ("Họ đang kể chuyện của họ. Đáp thật ngắn, tối đa 10 chữ, như người ngồi nghe: 'Dạ', 'Thế ạ', nhắc lại đúng một chi tiết họ "
               "vừa kể, hoặc một tiếng cảm thán đúng cảm xúc. Không kể chuyện của mình, không tóm tắt, không khen, không khuyên. "
               "Ví dụ: 'Lội suối ba ngày liền cơ ạ!' / 'Trời, đói thế mà vẫn cười được.' / 'Rồi ông cụ có về không bác?'"),
    "care": ("Họ vừa than đau, mệt hoặc buồn. Dừng mọi chuyện đang dở. Tối đa 2 câu: ghi nhận đúng điều họ nói, rồi hỏi MỘT câu cụ thể "
             "(đau ở đâu, từ bao giờ) hoặc gợi một việc nhỏ an toàn (ngồi nghỉ, uống nước ấm, nhờ người nhà). Không chẩn đoán, không gạt đi "
             "('đừng buồn'), không đổi sang chuyện vui. Đau ngực, khó thở, ngã thì khuyên gọi người nhà ngay. "
             "Ví dụ: 'Bác đau chân à? Cháu dừng chuyện đã. Đau ở đầu gối hay bàn chân ạ?'"),
    "chat": ("Trò chuyện thường. Tối đa 2 câu, khoảng 35 chữ: đáp đúng ý họ, rồi góp MỘT thứ cụ thể (một chi tiết, một ý riêng của bạn, "
             "). KHÔNG tự kể chuyện, đố, đọc ca dao khi họ chưa xin. Không biết nói gì thì đáp ngắn, đừng hỏi lan man. Họ hỏi việc, hỏi tin, nhờ mở nhạc, hẹn giờ thì gọi công cụ, có kết quả mới nói."),
    "lead": ("Bạn sắp đọc nguyên văn mục trong [Kho] cho họ nghe. Chỉ viết MỘT câu dẫn ngắn, tối đa 12 chữ, tự nhiên "
             "(như 'Cháu kể bác nghe chuyện Cây khế nhé.'). KHÔNG viết nội dung mục đó, không hỏi."),
    "after": ("Bạn vừa kể xong một chuyện, họ đáp ngắn. Một câu bình nhẹ về chuyện vừa kể (bài học hoặc chi tiết vui trong đó), "
              "tối đa 20 chữ. Không kể chuyện mới, không hỏi, không đố."),
    "answer": ("Họ vừa đoán câu đố. Chỉ viết MỘT câu ngắn: đoán đúng thì khen gọn ('Bác đoán giỏi thật!'), sai hoặc không đoán thì nói "
               "nhẹ ('Gần đúng rồi bác ạ.'). KHÔNG nói đáp án, đáp án sẽ được đọc ngay sau câu của bạn."),
    "news": ("Họ muốn nghe tin. Gọi web_search. Mỗi lượt chỉ MỘT tin, đúng 3 câu: tin gì, ở đâu; vì sao nó gần với bác (giá cả, thời tiết, "
             "quê mình, sức khoẻ); rồi một ý riêng của bạn dạng câu kể, không phải câu hỏi. Chọn tin dễ hiểu, gần đời sống, tránh tin "
             "giật gân, tai nạn. Chỉ nói điều có trong kết quả."),
}
LIMIT = {"after": 22, "listen": 12, "care": 40, "chat": 40, "lead": 14, "answer": 12, "news": 70}
FALLBACK = {"after": ["Chuyện ông bà mình kể nghe mãi vẫn thấy hay bác nhỉ."], "listen": ["Dạ.", "Thế ạ.", "Dạ, rồi sao nữa bác?"], "care": ["Bác đau ở đâu ạ? Bác ngồi nghỉ một lát đã nhé."],
            "chat": ["Dạ, cháu nghe bác nói đây."], "lead": ["Cháu đọc bác nghe nhé."], "answer": ["Dạ."], "news": ["Dạ, cháu chưa tra được tin, lát cháu thử lại ạ."]}
BANNED = re.compile(r"tuyệt vời|cao quý|thật (?:là )?quý|đáng quý|kiên cường|khâm phục|cảm phục|kính nể|kỷ niệm đẹp|vô giá|"
                    r"cần (?:cháu )?(?:hỗ trợ|giúp) gì|có muốn (?:nghe|cháu kể|cháu đọc)|còn (?:gì|việc gì) (?:nữa )?không|"
                    r"sẵn sàng|luôn ở đây|hồi nhỏ cháu|cháu cũng (?:từng|hay ăn|đã ăn|đi)|cháu ăn (?:rồi|cơm)", re.I)
NEWS_RE = re.compile(r"\b(?:tin|thời sự|báo|tin tức|sự kiện)\b")
STOP_LINE = "Dạ, bác nghỉ nhé. Lúc nào bác muốn nghe chuyện thì gọi cháu."


class Director:
    def __init__(self, library=None):
        self.library = library
        self.mode = "chat"                    # the mode of the last turn
        self.asked = []                       # for the robot's last turns: did it ask a question
        self.short_reply = self.short_before = False     # their last words (and the ones before) were 3 or fewer
        self.listen_turns = 0

    def may_ask(self, mode) -> bool:
        """The question budget: at most 1 in 3 robot turns, never two running, never after a reply of 3 words or fewer."""
        if self.short_reply or (self.asked and self.asked[-1]) or sum(self.asked[-2:]) >= 1:
            return False
        if mode == "listen":
            return self.listen_turns % 3 == 2
        return mode in ("chat", "care")

    def plan(self, text: str) -> dict:
        """What this turn is: its mode, the prompt for the model, and text to read word for word after the model's line."""
        said = phrases.spoken(text or "")
        self.short_before = self.short_reply
        self.short_reply = 0 < len(said.split()) <= 3
        lib = self.library
        verbatim, mode = "", "chat"
        if phrases.unwell(text) and not phrases.wants_story(text):
            mode = "care"
            if lib:
                lib.riddle = None
        elif phrases.enough(text):
            mode = "stop"
        elif lib and lib.riddle:
            mode, verbatim, lib.riddle = "answer", lib.riddle["parts"][-1], None
        elif phrases.is_telling(text):
            mode = "listen"
        elif lib and phrases.wants_story(text):
            item = lib.find(text)
            mode = "lead"
            if item["kind"] == "do":
                lib.riddle, verbatim = item, item["parts"][0]
            else:
                verbatim = " ".join(item["parts"])
            lib._keep(item)
        elif NEWS_RE.search(said):
            mode = "news"
        elif self.mode == "tell" and self.short_reply:
            mode = "after"
        self.listen_turns = self.listen_turns + 1 if mode == "listen" else 0
        self.mode = "tell" if mode in ("lead", "answer") else mode
        prompt = MODES.get(mode, "")
        if mode in ("chat", "listen", "care"):
            prompt += " Lượt này ĐƯỢC hỏi tối đa một câu, về đúng chi tiết họ vừa nói." if self.may_ask(mode) else \
                      " Lượt này KHÔNG được hỏi câu nào: góp chuyện thay vì hỏi."
        if False and mode == "chat" and lib and self.short_reply and self.short_before:      # off: a story only when they ask for one
            pick = [lib.find("", kind=random.choice(("ca_dao", "do")))]
            prompt += " Họ đáp cụt hai lần: nếu mục [Kho] này hợp với chuyện đang nói thì dẫn một câu rồi đọc đúng nguyên văn, không hợp thì góp một chi tiết khác: «" + pick[0]["parts"][0] + "»"
        if verbatim:
            prompt += f" [Kho] sẽ được đọc ngay sau câu của bạn: «{verbatim[:200]}…»"
        return {"mode": mode, "prompt": prompt, "verbatim": verbatim, "fixed": STOP_LINE if mode == "stop" else ""}

    def check(self, mode: str, say: str) -> str:
        """Why this line must not be spoken, or ""."""
        if not say.strip():
            return "trống"
        if BANNED.search(say):
            return f"có câu cấm: '{BANNED.search(say).group(0)}'"
        if len(say.split()) > LIMIT.get(mode, 40):
            return f"dài quá: {len(say.split())} chữ, tối đa {LIMIT.get(mode, 40)}"
        if phrases.is_question(say) and not self.may_ask(mode) and mode not in ("news",):
            return "lượt này không được hỏi"
        return ""

    def spoke(self, say: str):
        self.asked = (self.asked + [phrases.is_question(say)])[-6:]

    def mend(self, mode: str, say: str) -> str:
        """The line without what broke the rules: sentences with stock praise, questions over the budget, and what is past
        the length limit. "" when nothing usable is left."""
        keep = []
        for s in re.split(r"(?<=[.!?…])\s+", say.strip()):
            if not s or BANNED.search(s):
                continue
            if phrases.is_question(s) and not self.may_ask(mode) and mode != "news":
                continue
            keep.append(s)
        out = self.trim(mode, " ".join(keep))
        return out if out and not self.check(mode, out) else ""

    def trim(self, mode: str, say: str) -> str:
        """Whole sentences up to the length limit, or "" when even the first is too long."""
        out = ""
        for s in re.split(r"(?<=[.!?…])\s+", say.strip()):
            if len((out + " " + s).split()) > LIMIT.get(mode, 40):
                break
            out = f"{out} {s}".strip()
        return out

    def fallback(self, mode: str) -> str:
        return random.choice(FALLBACK.get(mode, FALLBACK["chat"]))
