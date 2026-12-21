"""Recorded gestures of the Reachy Mini (its emotions library), played by the daemon (ported from mini-care-robot)."""
import random

DATASET = "pollen-robotics/reachy-mini-emotions-library"
EMOTION_TO_RECORDED = {
    "happy": ("laughing2", "laughing1"), "excited": ("dance3", "dance2"), "loving": ("loving1",), "grateful": ("grateful1",),
    "success": ("success1", "success2"), "thinking": ("thoughtful1", "thoughtful2"), "attentive": ("attentive1", "attentive2"),
    "confused": ("confused1",), "uncertain": ("uncertain1",), "sad": ("sad1", "sad2", "downcast1"),
    "downcast": ("downcast1", "sad1"), "lonely": ("lonely1",), "surprised": ("surprised1", "surprised2", "amazed1"),
    "amazed": ("amazed1", "surprised1"), "calming": ("calming1",), "relief": ("relief1", "relief2"),
    "embarrassed": ("shy1",), "tired": ("exhausted1", "sleep1"), "sleepy": ("sleep1", "exhausted1"),
    "yes": ("yes1", "understanding2"), "no": ("no1",), "welcoming": ("welcoming2",), "greeting": ("welcoming2",),
    "goodbye": ("loving1", "welcoming2"), "helpful": ("helpful1",),
}
EMOTIONS = tuple(EMOTION_TO_RECORDED)
DANCES = ("dance2", "dance3")


def pick(emotion: str) -> str:
    key = str(emotion or "").strip().lower().replace(" ", "_").replace("-", "_")
    return random.choice(EMOTION_TO_RECORDED.get(key) or EMOTION_TO_RECORDED["happy"])
