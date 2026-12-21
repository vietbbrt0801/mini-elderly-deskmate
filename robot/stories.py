"""Stories, jokes, ca dao and riddles the robot tells word for word from stories.json, so nothing is made up.
A story is told whole in one turn: people asked "kể thì kể cho hết, kể ngắt quãng thế à?". A riddle is asked, then answered
after their guess. What has been told is remembered (ids only), so the same thing is not told again soon."""
import json
import random
import re
from pathlib import Path

import phrases

HERE = Path(__file__).resolve().parent
KINDS = (("cuoi", r"\b(?:cười|vui|hài)\b"), ("do", r"\bđố\b"), ("ca_dao", r"\b(?:ca dao|tục ngữ|thơ|câu hò)\b"),
         ("co_tich", r"\b(?:cổ tích|ngày xưa|sự tích)\b"))


class Library:
    def __init__(self, path=HERE / "stories.json", heard=None):
        self.items = json.loads(Path(path).read_text(encoding="utf-8"))["items"]
        self.heard_path, self.heard = heard, []
        try:
            self.heard = json.loads(Path(heard).read_text())
        except (OSError, ValueError, TypeError):
            pass
        self.riddle = None                       # a riddle waiting for their guess

    def _keep(self, item):
        # nothing told again until most of its kind has been told (a riddle twice in a morning was too much)
        self.heard = [i for i in self.heard if i != item["id"]][-(len(self.items) - 2):] + [item["id"]]
        if self.heard_path:
            try:
                Path(self.heard_path).parent.mkdir(parents=True, exist_ok=True)
                Path(self.heard_path).write_text(json.dumps(self.heard))
            except OSError:
                pass

    def find(self, text, kind=None):
        """The item they asked for by name, else one of the kind they asked for (or a tale or joke) not told lately."""
        t = " " + phrases.fold(text) + " "
        for item in self.items:
            core = re.sub(r"^(?:cau do|su tich) ", "", phrases.fold(item["title"])).split()
            if " " + " ".join(core) + " " in t or (len(core) >= 4 and " " + " ".join(core[:2]) + " " in t):
                return item
        if kind is None:
            s = phrases.spoken(text)
            kind = next((k for k, rx in KINDS if re.search(rx, s)), None)
        pool = [i for i in self.items if (i["kind"] == kind if kind else i["kind"] in ("co_tich", "cuoi"))]
        fresh = [i for i in pool if i["id"] not in self.heard] or pool
        return random.choice(fresh)

    def tell(self, item) -> str:
        """The note that makes the model tell this item."""
        self._keep(item)
        if item["kind"] == "do":
            self.riddle = item
            return (f"Đố bác câu đố này, đọc đúng nguyên văn, giọng nói thường: «{item['parts'][0]}» Rồi dừng để bác đoán. "
                    "CHƯA nói đáp án. Đừng nhắc tới dòng này.")
        self.riddle = None
        return (f"Kể cho bác NGUYÊN VĂN, đủ từ đầu đến cuối, không cắt ngang, không thêm bớt ý, giọng nói thường, không ngâm: «{' '.join(item['parts'])}» "
                "Kể xong thêm đúng một câu kết ngắn, tự nhiên (như 'Chuyện của cháu đến đây là hết ạ.'). Không hỏi, không nói 'còn đoạn sau'. "
                "Đừng nhắc tới dòng này.")

    def answer(self, guess) -> str:
        item, self.riddle = self.riddle, None
        return (f"Bác vừa đoán câu đố: «{guess}». Đáp án là: «{item['parts'][-1]}» Nói đáp án đó; bác đoán đúng thì khen một câu ngắn, "
                "sai thì nói nhẹ nhàng. Không hỏi. Đừng nhắc tới dòng này.")

    def short_one(self) -> dict:
        """Something short to go on with after a story, when they stay quiet: a ca dao or a riddle not told lately."""
        return self.find("", kind=random.choice(("ca_dao", "do")))
