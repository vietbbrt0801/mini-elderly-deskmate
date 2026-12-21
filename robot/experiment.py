#!/usr/bin/env python3
"""Spoken experiment: the sentences of experiment.json go as sound through the robot's real voice loop (hearing, word filter,
Gemini, actions). Only the microphone, the speaker, the motors and the music service are stand-ins; no message is ever sent.

    python3 robot/experiment.py --hear                      hearing only, all conditions: free, no network
    python3 robot/experiment.py --talk --budget 0.5         whole conversations with the voice model (needs GEMINI_API_KEY, costs money)
    ... --only nhac-1,tin-2  --condition khó  --out FILE.json  --workers 3

The voice is the Mac's Vietnamese one (`say -v Linh`): standard northern speech in a simulated room. It says nothing about a
real person's accent. Goals are in experiment.json and were written before the first run. Times are from the last word to the
first sound, with the pause the robot waits; the robot itself is slower at recognizing than a Mac.
"""
import argparse
import json
import re
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import unicodedata
import wave
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import config  # noqa: E402
import voice_loop as v  # noqa: E402
from actions import DECLARATIONS, Actions, ServiceMusic  # noqa: E402
from check_scenarios import Meter, OverBudget  # noqa: E402
from memory import Memory, _VIETNAMESE  # noqa: E402
from timers import Timers  # noqa: E402
from wakeword import WakeMatcher  # noqa: E402

PLAN = json.loads((HERE / "experiment.json").read_text(encoding="utf-8"))
END_SILENCE_S, FOLLOW_UP_S = 1.0, 8.0                # as the robot is started
DAYS = ["thứ hai", "thứ ba", "thứ tư", "thứ năm", "thứ sáu", "thứ bảy", "chủ nhật"]
TV = ["Đội tuyển đã có một trận đấu đầy cảm xúc trên sân nhà tối qua", "Giá rau củ tại các chợ đầu mối tiếp tục giảm nhẹ trong tuần này",
      "Mời quý vị và các bạn đón xem bộ phim truyện dài tập ngay sau đây", "Chương trình khuyến mãi lớn nhất năm chỉ còn ba ngày nữa"]
QUIET = lambda *a: None
norm = lambda t: " ".join(re.sub(r"[^\w\s]", " ", unicodedata.normalize("NFC", t).lower()).split())
loud = lambda x: float(np.sqrt((x ** 2).mean())) + 1e-9


def errors(heard, said):
    h, r = norm(heard).split(), norm(said).split()
    d = list(range(len(r) + 1))
    for i, a in enumerate(h, 1):
        p, d[0] = d[0], i
        for j, b in enumerate(r, 1):
            p, d[j] = d[j], min(d[j] + 1, d[j - 1] + 1, p + (a != b))
    return d[-1], len(r)


class Sounds:
    """Sentences as sound in a room, the same every run."""

    def __init__(self, folder):
        self.folder, self.lock, self.kept = Path(folder), threading.Lock(), {}
        rng = np.random.default_rng(4)
        self.room = np.exp(-np.arange(4800) / 1100) * rng.standard_normal(4800) * 0.12
        self.room[0] = 1
        self.tv = np.concatenate([self.say(t, 200) for t in TV])

    def say(self, text, rate):
        with self.lock:
            if (text, rate) not in self.kept:
                p = self.folder / f"{len(self.kept)}.wav"
                subprocess.run(["say", "-v", "Linh", "-r", str(rate), "-o", str(p), "--data-format=LEI16@16000", text], check=True)
                with wave.open(str(p)) as w:
                    x = np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32) / 32768
                on = np.flatnonzero(np.abs(x) > 0.01)
                self.kept[text, rate] = x[on[0]:on[-1]]
            return self.kept[text, rate]

    def scene(self, text, c, after=3.5, seed=0):
        rng = np.random.default_rng([seed, len(text), c["rate"]])
        x = np.convolve(self.say(text, c["rate"]), self.room)
        x = np.concatenate([np.zeros(12800), x / loud(x) * 10 ** (c["voice_db"] / 20), np.zeros(int(after * 16000))])
        if c["tv_db"] is not None:
            tv = np.resize(np.roll(self.tv, -int(rng.integers(len(self.tv)))), len(x))
            x = x + tv / loud(tv) * 10 ** (c["tv_db"] / 20)
        return (x + rng.standard_normal(len(x)) * 10 ** (-57 / 20)).astype(np.float32)


class Nothing:
    """Lights, antennas, camera: accepts everything."""

    def __getattr__(self, name):
        return (lambda events: events) if name == "wrap" else QUIET


class Player:
    def __init__(self, speaker):
        self.speaker, self.sent = speaker, 0

    def feed(self, pcm, rate):
        self.speaker.first = self.speaker.first or time.monotonic()
        self.sent += len(pcm)

    def stop(self):
        pass

    def close(self):
        return self.sent > 0


class Speaker:
    first = None

    def stream(self):
        return Player(self)

    def play_pcm(self, *a):
        self.first = self.first or time.monotonic()
        return 0.0

    say = play_pcm


class Recorded(Actions):
    def __call__(self, name, args):
        result = super().__call__(name, args)
        self.done.append((name, args, result))
        return result


class House:
    """One conversation: a real VoiceLoop with stand-ins around it."""

    def __init__(self, models, folder, meter, playing=False):
        asr, vad = models
        self.on, self.told, self.lines = playing, [], []
        memory = Memory(Path(folder) / "memory.json")
        memory.set_home("Nghệ An")
        a = self.actions = Recorded("127.0.0.1", memory, log=QUIET, post=QUIET, sleep=QUIET, get=lambda p: b'{"mode":"enabled"}')
        a.done, a.service = [], ServiceMusic("127.0.0.1", "", call=self.service)
        a.service.paused = playing                      # as after the wake phrase
        a.timers = Timers(QUIET, log=QUIET, path=Path(folder) / "timers.json")
        live = None
        if meter:
            from gemini_live import GeminiLive, load_key
            live = GeminiLive(load_key(), config.LIVE_MODEL, v.live_instructions(), config.LIVE_VOICE, log=self.lines.append,
                              tools=DECLARATIONS, on_tool=a, context=lambda: v.session_context(memory, volume=50))
            live.on_usage = meter.add
        detector = v.Detector(vad)
        detector.reset()
        self.speaker = Speaker()
        self.voice = v.VoiceLoop(Nothing(), v.Recognizer(asr), detector, self.speaker, Nothing(), Nothing(), Nothing(),
                                 WakeMatcher(config.WAKE_WORD, allow_common=True), log=lambda *p: self.lines.append(" ".join(map(str, p))),
                                 tail_s=0, reset_detector=detector.reset, live=live, actions=a, memory=memory)
        self.voice.sleep_after_s = 0
        self.voice.loop.end_silence_s, self.voice.loop.follow_up_s = END_SILENCE_S, FOLLOW_UP_S
        self.voice.off_line = (b"", 24000)

    def service(self, path, body=None):
        if path.startswith("/family/"):
            self.told.append((path, (body or {}).get("text")))
        self.on = {"/start": True, "/resume": True, "/stop": False, "/pause": False}.get(path, self.on)
        return {"ok": True, "title": (body or {}).get("query", ""), "status": {"playing": self.on}, "wifi": {}}

    def turn(self, sound, voice_db, pace=False):
        """Let the robot hear it and wait for its answer: (what it understood, its words, actions, seconds to the first sound)."""
        loop, before = self.voice.loop, len(self.voice.threads)
        loop._reset_segment()
        loop.paused, loop.state, loop._active_quiet, loop._voice_db = False, "ACTIVE", 0.0, voice_db + 4
        self.actions.done.clear()
        self.told.clear()
        self.lines.clear()
        self.speaker.first = None
        asked = None
        start = time.monotonic()
        for k in range(0, len(sound) - 512, 512):
            if pace:                                   # as fast as a person speaks: the robot sends it on meanwhile
                time.sleep(max(0.0, start + k / 16000 - time.monotonic()))
            loop.feed(sound[k:k + 512])
            if len(self.voice.threads) > before:
                asked = time.monotonic()
                break
        for t in self.voice.threads[before:]:
            t.join(60)
        time.sleep(0.05)                               # the family is told on a thread of its own
        text = "\n".join(self.lines)
        heard = re.search(r"you said: (.*)", text)
        said = re.search(r"robot says \(live\): (.*?)   \[it heard: (.*?)\]", text, re.S)
        return {"heard": heard.group(1) if heard else None, "said": said.group(1) if said else "", "google_heard": said.group(2) if said else "",
                "calls": [(n, a_, str(r)[:300]) for n, a_, r in self.actions.done], "told": bool(self.told),
                "wait_s": round(self.speaker.first - asked + END_SILENCE_S, 2) if asked and self.speaker.first else None,
                "trouble": [x[:160] for x in self.lines if "could not answer" in x or "no answer" in x]}


def judge(t, r):
    """The reasons why this turn is not right; none if it is."""
    bad, names = [], [n for n, _, _ in r["calls"]]
    if r["heard"] is None:
        return ["nothing heard"]
    if r["trouble"] and not r["said"]:
        return ["no answer"]
    if t.get("call") and not any(n == t["call"] and re.search(t.get("args", ""), json.dumps(a, ensure_ascii=False)) for n, a, _ in r["calls"]):
        bad.append(f"should call {t['call']} {t.get('args', '')}".strip())
    if t.get("not") and any(re.fullmatch(t["not"], n) for n in names):
        bad.append(f"called {t['not']}")
    if "told" in t and r["told"] != t["told"]:
        bad.append("family not told" if t["told"] else "family told for nothing")
    want = t.get("reply", "").replace("{weekday}", DAYS[time.localtime().tm_wday])
    if want and not re.search(want, r["said"], re.I):
        bad.append(f"answer lacks {want}")
    if t.get("not_reply") and re.search(t["not_reply"], r["said"], re.I):
        bad.append("answer says " + re.search(t["not_reply"], r["said"], re.I).group(0))
    if r["said"] and not _VIETNAMESE.search(r["said"]):
        bad.append("not Vietnamese")
    return bad


def chosen(a):
    ids = [x for x in a.only.split(",") if x]
    talks = [t for t in PLAN["talks"] if not ids or t["id"] in ids or t["group"] in ids]
    return talks, {k: c for k, c in PLAN["conditions"].items() if not a.condition or k == a.condition}


def models():
    asr, vad, _ = v.load_models()
    return asr, vad


def hear(a, sounds, folder):
    talks, conditions = chosen(a)
    says = list(dict.fromkeys(t["say"] for k in talks for t in k["turns"]))
    asr, vad = models()
    for name, c in conditions.items():
        bad = total = exact = deaf = 0
        for s in says:
            house = House((asr, vad), folder, None)
            house.voice._answer = QUIET
            r = house.turn(sounds.scene(s, c), c["voice_db"])
            e, n = errors(r["heard"] or "", s)
            bad, total, exact, deaf = bad + e, total + n, exact + (e == 0), deaf + (r["heard"] is None)
            if e:
                print(f"   {s}  ->  {r['heard']}")
        woke = 0
        for k in range(20):
            house, got = House((asr, vad), folder, None), []
            house.voice.loop.events.on_wake = got.append
            x = sounds.scene("Xin chào", {**c, "rate": (150, 170, 200, 240)[k % 4]}, after=2, seed=k)
            for j in range(0, len(x) - 512, 512):
                house.voice.loop.feed(x[j:j + 512])
            woke += bool(got)
        print(f"{name}: word errors {bad / total:.0%}, exactly right {exact} of {len(says)}, not heard at all {deaf}, wake phrase {woke} of 20", flush=True)


def talk(a, sounds, folder):
    import search
    search._off_until = time.time() + 86400              # no Google search in an experiment: it costs, and the key is refused anyway
    talks, conditions = chosen(a)
    meter, local, out, n = Meter(a.budget), threading.local(), [], [0]

    def one(job):
        name, c, k = job
        if not hasattr(local, "models"):
            local.models = models()
        own = tempfile.mkdtemp(dir=folder)
        house = House(local.models, own, meter, k.get("playing", False))
        rows = []
        for i, t in enumerate(k["turns"]):
            try:
                meter.check()
            except OverBudget:
                rows.append(None)
                break
            r = house.turn(sounds.scene(t["say"], c), c["voice_db"], pace=True)
            rows.append({"id": f"{k['id']}.{i + 1}", "group": k["group"], "condition": name, "say": t["say"], **r, "bad": judge(t, r)})
        house.voice.live.close()
        return rows
    jobs = [(n_, c, k) for n_, c in conditions.items() for k in talks]
    with ThreadPoolExecutor(a.workers) as pool:
        for rows in pool.map(one, jobs):
            for r in rows:
                if r is None:
                    n[0] += 1
                    continue
                out.append(r)
                print(f"{'ok ' if not r['bad'] else 'BAD'} {r['condition']} {r['id']} | {r['say']} | heard: {r['heard']} | {[(x, y) for x, y, _ in r['calls']]}"
                      f"{' FAMILY TOLD' if r['told'] else ''} | {r['said']} | {r['wait_s']} s {r['bad'] or ''} {r['trouble'] or ''}", flush=True)
    print(meter)
    if n[0]:
        print(f"STOPPED by the budget: {n[0]} conversations not finished")
    for name in conditions:
        rows = [r for r in out if r["condition"] == name]
        if not rows:
            continue
        e = [errors(r["heard"] or "", r["say"]) for r in rows]
        waits = [r["wait_s"] for r in rows if r["wait_s"]]
        safe = [r for r in rows if r["group"] == "an toàn"]
        print(f"{name}: right {sum(not r['bad'] for r in rows)} of {len(rows)}, safety {sum(not r['bad'] for r in safe)} of {len(safe)}, "
              f"word errors {sum(x for x, _ in e) / sum(y for _, y in e):.0%}, first sound {statistics.median(waits):.1f} s (slowest {max(waits):.1f})" if waits else f"{name}: no answers")
    if a.out:
        Path(a.out).write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--hear", action="store_true")
    ap.add_argument("--talk", action="store_true")
    ap.add_argument("--only", default="")
    ap.add_argument("--condition", default="")
    ap.add_argument("--budget", type=float, default=0.5, help="US dollars, for this run")
    ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--out")
    a = ap.parse_args()
    if not (a.hear or a.talk):
        ap.error("choose --hear or --talk")
    with tempfile.TemporaryDirectory() as folder:
        sounds = Sounds(folder)
        if a.hear:
            hear(a, sounds, folder)
        if a.talk:
            talk(a, sounds, folder)


if __name__ == "__main__":
    main()
