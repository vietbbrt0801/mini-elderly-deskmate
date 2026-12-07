"""Wake-word matching on transcribed text. Pure Python, no models.

The recognizer turns a short stretch of speech into text; this decides whether that text starts
with, or contains, the activation word. Vietnamese is compared without tones or accent marks,
because recognizers often get tones wrong.
"""
import re
import unicodedata
from dataclasses import dataclass

# Short or common words make poor activation words: they trigger by accident.
TOO_COMMON = {"oi", "a", "da", "vang", "ban", "ban oi", "alo", "xin chao", "chao", "nay", "nay ban",
              "ong oi", "ba oi", "co oi", "chu oi", "con oi", "em oi", "anh oi", "chi oi"}
# Polite words people add after a name; they are not part of the command.
PARTICLES = {"oi", "a", "nhe", "nha", "di"}
# In strict mode the activation phrase must be the whole utterance; only these small endings may follow it.
CALLS = {"oi", "a", "nhe", "nha"}
STRICT_UP_TO_LETTERS = 6


def strip_marks(word: str) -> str:
    """'Mì Ni' -> 'mi ni', 'Đến' -> 'den'."""
    word = word.replace("đ", "d").replace("Đ", "D")
    word = unicodedata.normalize("NFD", word)
    word = "".join(c for c in word if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]", "", word.lower())


def words(text: str) -> list:
    return [w for w in re.split(r"[\s,.;:!?\"'()\-]+", text) if w]


def _close(a: str, b: str) -> bool:
    """Same word, allowing one wrong letter in words of 4+ letters (recognizer slips)."""
    if a == b:
        return True
    if min(len(a), len(b)) < 4 or abs(len(a) - len(b)) > 1:
        return False
    if len(a) == len(b):
        return sum(x != y for x, y in zip(a, b)) <= 1
    short, long_ = (a, b) if len(a) < len(b) else (b, a)
    return any(long_[:i] + long_[i + 1:] == short for i in range(len(long_)))


NOT_ALLOWED = ("tam biet", "dung lai", "thoi nhe", "hen gap lai")     # these end a conversation


def usable_phrase(phrase: str) -> str:
    """The owner's own activation phrase, tidied, or "" if it would not work: 2 to 4 syllables, letters only."""
    parts = words(unicodedata.normalize("NFC", str(phrase)))
    plain = [strip_marks(w) for w in parts]
    if not 2 <= len(parts) <= 4 or len(" ".join(parts)) > 30 or not all(w.isalpha() for w in parts) or not all(plain):
        return ""
    if " ".join(plain) in NOT_ALLOWED:
        return ""
    return " ".join(parts).lower()


@dataclass
class Match:
    start: int       # index of the first matched word
    remainder: str   # what was said after the wake word (may be empty)


class WakeMatcher:
    """strict: the activation phrase only counts when it is the whole utterance (a small ending such as
    "ạ" or "nhé" may follow). It is a trigger, not a name: the request comes afterwards, as a separate
    utterance. Short phrases made of everyday syllables need this, otherwise ordinary sentences contain
    them. Default: on for phrases of 6 letters or fewer (tones removed)."""

    def __init__(self, phrase: str, strict=None, aliases=(), allow_common=False):
        """aliases: other spellings the recognizer is known to produce for the phrase (learned from
        real recordings of the real speakers). They follow the same strict rule as the phrase itself."""
        self.phrase = phrase.strip()
        self.tokens = [strip_marks(w) for w in words(self.phrase)]
        self.tokens = [t for t in self.tokens if t]
        self.allow_common = allow_common
        problems = self.problems()
        if problems:
            raise ValueError("; ".join(problems))
        self.strict = strict if strict is not None else allow_common or sum(map(len, self.tokens)) <= STRICT_UP_TO_LETTERS
        self._variants = [self.tokens] + [t for t in ([strip_marks(w) for w in words(a)] for a in aliases) if t]

    def problems(self) -> list:
        out = []
        joined = " ".join(self.tokens)
        if not self.tokens:
            out.append("the wake word is empty")
        elif joined in TOO_COMMON and not self.allow_common:
            out.append(f"'{self.phrase}' is a common phrase and would trigger by accident")
        elif len(self.tokens) < 2 and len(self.tokens[0]) < 5:
            out.append(f"'{self.phrase}' is too short: use two or more syllables")
        return out

    def find(self, text: str):
        """The wake word anywhere in the text, as whole words in order. None if absent."""
        heard = words(text)
        norm = [strip_marks(w) for w in heard]
        for tokens in self._variants:
            n = len(tokens)
            for i in range(len(norm) - n + 1):
                if all(_close(norm[i + k], tokens[k]) for k in range(n)):
                    rest = i + n
                    if self.strict:
                        if i != 0 or any(w not in CALLS for w in norm[rest:]):
                            continue
                        return Match(start=0, remainder="")
                    while rest < len(norm) and norm[rest] in PARTICLES:
                        rest += 1
                    return Match(start=i, remainder=" ".join(heard[rest:]))
        return None
