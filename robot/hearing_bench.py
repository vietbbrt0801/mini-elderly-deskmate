#!/usr/bin/env python3
"""How well the robot hears, measured on the real microphone. Run on the Mac, with the voice loop on the robot switched off.

    P=env_speech/bin/python
    $P robot/hearing_bench.py motor                         noise of the robot's own motors: levels only, no sound is kept
    $P robot/hearing_bench.py record --person an --consent  a person reads the sentences to the robot (kept in testdata/hearing/)
    $P robot/hearing_bench.py replay                        the Mac's voice reads them, a speaker beside the robot (nothing kept)
    $P robot/hearing_bench.py replay --person an            the same with that person's recordings, so conditions can be compared fairly
         ... --motion still,antenna,face  --noise none,tv,fan  --snr 10  --chip now,pollen,asr  --limit 10
    $P robot/hearing_bench.py score [--person an] [--waits 0.4,0.8,1.5]      word errors and cut sentences of what was recorded
    $P robot/hearing_bench.py erase --person an             delete everything kept of that person

Recordings stay on this computer (Git ignores testdata/); nothing is written on the robot. The sound processor's settings are
changed only while measuring and put back afterwards; they are never saved in the chip.
"""
import argparse
import contextlib
import json
import random
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
import wave
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import config  # noqa: E402
import phrases  # noqa: E402
import voice_loop as v  # noqa: E402
from cues import Cues, http_antennas  # noqa: E402
from experiment import Sounds, errors, norm  # noqa: E402
from listen_loop import FRAME, Events, ListenLoop  # noqa: E402

RATE = 16000
KEPT = HERE.parent / "testdata" / "hearing"
# "|" is where the reader stops to think, about a second: the robot must not take it for the end
SENTENCES = [
    "Mở nhạc trẻ cho bác nghe", "Nhạc đỏ", "Tắt nhạc đi", "Vặn nhỏ lại một chút", "Mở dân ca ví giặm cho bác",
    "Mở đài tiếng nói Việt Nam", "Hôm nay có tin gì mới", "Giá vàng hôm nay bao nhiêu", "Hôm nay trời có mưa không",
    "Thời tiết Nghệ An ngày mai thế nào", "Ba mươi phút nữa nhắc bác uống thuốc", "Huỷ nhắc uống thuốc đi",
    "Đứng yên, đừng quay đầu nữa", "Bác để kính trong ngăn kéo tủ đầu giường", "Kính của bác để ở đâu",
    "Thôi bác đi ngủ đây", "Hôm nay là thứ mấy", "Kể cho bác nghe một chuyện vui", "Con cái bận, chẳng ai gọi cho bác",
    "Bác vừa bị ngã, đau quá", "Bác tức ngực, khó thở quá", "Hồi trẻ bác bị ngã xe, gãy cả tay",
    "Nhắn vào nhóm người nhà là chiều nay bác ra vườn", "Gọi ông An hàng xóm đến chơi cờ", "Tóm tắt truyện Tấm Cám",
    "Mười lăm phút nữa nhắc tôi tưới rau",
    "Nhắc bác | tám giờ tối uống thuốc huyết áp", "Hôm qua bác ra chợ | rồi gặp lại ông bạn cũ",
    "Bác muốn nghe | bài gì của Thu Hiền ấy nhỉ", "Nhắn con trai bác là | cuối tuần về ăn cơm",
]
POLLEN = {"PP_AGCMAXGAIN": [10.0], "PP_MIN_NS": [0.8], "PP_MIN_NN": [0.8], "PP_GAMMA_E": [0.5], "PP_GAMMA_ETAIL": [0.5],
          "PP_NLATTENONOFF": [0], "PP_MGSCALE": [4.0, 1.0, 1.0]}          # Pollen's conversation app, read 25 December 2026
# the right channel carries the beam meant for recognizers, the left one the usual sound: both hear the same sentence
CHIPS = {"now": dict(config.MIC_CHIP), "pollen": POLLEN, "asr": {**config.MIC_CHIP, "AUDIO_MGR_OP_R": [7, 3]}}
plain = lambda text: text.replace("|", " ")
db = lambda x: 10 * np.log10(float(np.mean(np.square(x))) + 1e-12)


# ---- the robot ---------------------------------------------------------------------------------

class Robot:
    def __init__(self, host, side=1):
        self.side = side                       # which antenna swings
        self.host, self.api = host, f"http://{host}:8000/api"

    def call(self, path, body=None, method=None):
        req = urllib.request.Request(self.api + path, None if body is None else json.dumps(body).encode(),
                                     {"Content-Type": "application/json"}, method=method)
        return json.loads(urllib.request.urlopen(req, timeout=15).read() or "null")

    def movement(self, looks=8):
        """How far anything moves within about a second (radians or metres): a command that is accepted may still move nothing."""
        seen = []
        for _ in range(looks):
            seen.append(self.call("/state/present_antenna_joint_positions") + list(self.call("/state/present_head_pose").values()))
            time.sleep(0.12)
        return float(np.ptp(np.array(seen), axis=0).max())

    def ready(self):
        busy = v.other_app(self.api)
        loop = subprocess.run(v.on_robot(self.host, "pgrep -f '[v]oice_loop.py'"), capture_output=True).stdout.strip()
        if busy or loop:
            sys.exit(f"Stop {'the app ' + busy if busy else 'the voice loop'} on the robot first: it would move and talk during the measurement.")

    @contextlib.contextmanager
    def chip(self, settings):
        """These settings while measuring, then what was there before."""
        before = {k: self.call(f"/audio/config/parameter/{k}")["values"] for k in settings}
        put = lambda d: self.call("/audio/config/apply", {"config": [{"name": k, "values": x} for k, x in d.items()], "verify": True})["applied"]
        try:
            if not put(settings):
                raise RuntimeError("the sound processor did not take the settings")
            yield
        finally:
            if not put(before):
                print("WARNING: the sound processor's settings could not be put back; switching the robot off and on resets them.")

    @contextlib.contextmanager
    def motion(self, kind):
        """still, antenna (one antenna swings, as the robot did while listening until December 2026), head (it turns slowly from
        side to side, about as when it follows someone) or face (the daemon follows a real face, if one is there)."""
        self.call("/media/tracking/disable", {}, "POST")
        cues, over, turning = None, threading.Event(), None
        pose = lambda yaw: self.call("/move/set_target", {"target_head_pose": {"x": 0, "y": 0, "z": 0, "roll": 0, "pitch": 0, "yaw": yaw}})

        def turn():
            start = time.monotonic()
            while not over.wait(0.04):
                pose(0.2 * np.sin(2 * np.pi * (time.monotonic() - start) / 3))
        try:
            if kind == "antenna":
                cues = Cues(*http_antennas(self.api), sway=True, side=self.side)
                cues.listening()
            elif kind == "head":
                turning = threading.Thread(target=turn, daemon=True)
                turning.start()
            elif kind == "face":
                self.call("/media/tracking/enable", {"weight": 1.0}, "POST")
            yield
        finally:
            if cues:
                cues.rest()
            if turning:
                over.set()
                turning.join()
                pose(0.0)
            if kind == "face":
                self.call("/media/tracking/disable", {}, "POST")

    def listen(self):
        """The robot's two channels, as (n, 2) float pieces, until the generator is closed."""
        p = subprocess.Popen(v.on_robot(self.host, "arecord -q -D plug:reachymini_audio_src -f S16_LE -r 16000 -c 2 -t raw"),
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)
        try:
            while piece := p.stdout.read(FRAME * 4):
                yield np.frombuffer(piece[:len(piece) // 4 * 4], "<i2").reshape(-1, 2).astype(np.float32) / 32768
        finally:
            p.kill()
            p.wait()

    def hear(self, until, started=lambda: None):
        """Sound from now until until(seconds so far) is true. started() is called once sound really arrives."""
        got = []
        for piece in self.listen():
            if not got:
                started()
            got.append(piece)
            if until(len(got) * FRAME / RATE):
                break
        if not got:
            sys.exit("No sound from the robot's microphone.")
        return np.concatenate(got)


# ---- the parts of the measurement ---------------------------------------------------------------

def band(x, low, high):
    """Level in dB of the part of the sound between two frequencies."""
    f = np.fft.rfft(x * np.hanning(len(x)))
    hz = np.fft.rfftfreq(len(x), 1 / RATE)
    return 10 * np.log10(2 * np.sum(np.abs(f[(hz >= low) & (hz < high)]) ** 2) / (len(x) * np.sum(np.hanning(len(x)) ** 2)) + 1e-12)


def motor(a, robot):
    """Moving and still in turns, many times: the room's own noise changes from minute to minute and would pass for the motors'.
    Only levels are printed; the sound itself is dropped at once."""
    def levels(seconds=3):
        x = robot.hear(lambda s: s >= seconds + 0.5)[RATE // 2:, 0]
        frames = [db(x[i:i + FRAME]) for i in range(0, len(x) - FRAME, FRAME)]
        return float(np.median(frames)), band(x, 50, 500), band(x, 500, 4000)
    for kind in [k for k in a.motion.split(",") if k != "still"]:
        apart, moved = [], []
        for turn in range(a.turns):
            got = {}
            for on in random.Random(turn).sample((True, False), 2):
                with robot.motion(kind if on else "still"):
                    time.sleep(0.7)
                    if on:
                        moved.append(robot.movement())
                    got[on] = levels()
            apart.append(np.subtract(got[True], got[False]))
        apart = np.array(apart)
        print(f"{kind}: {a.turns} pairs of 3 s; it moved {min(moved):.2f} to {max(moved):.2f} rad{'' if min(moved) > 0.05 else '   NOT MOVING: this says nothing'}")
        for n, name in enumerate(("middle level", "below 500 Hz", "speech band")):
            d = apart[:, n]
            pick = np.sort(d[np.random.default_rng(1).integers(len(d), size=(2000, len(d)))].mean(1))
            print(f"  {name:<13} moving minus still: {d.mean():+5.1f} dB (95%: {pick[50]:+.1f} to {pick[1950]:+.1f})", flush=True)


def save(path, x):
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(x.shape[1] if x.ndim > 1 else 1), w.setsampwidth(2), w.setframerate(RATE)
        w.writeframes((np.clip(x, -1, 1) * 32767).astype("<i2").tobytes())


def load(path):
    with wave.open(str(path)) as w:
        return np.frombuffer(w.readframes(w.getnframes()), "<i2").reshape(-1, w.getnchannels()).astype(np.float32) / 32768


def home(person):
    if not re.fullmatch(r"[a-z0-9-]{1,30}", person or ""):
        sys.exit("--person: a short code in small letters, for example an or nguoi-1 (no full names)")
    return KEPT / person


def record(a, robot):
    folder = home(a.person)
    if not a.consent:
        sys.exit("The person must agree first: their voice is kept on this computer until you erase it, and sent to Google if you score "
                 "with a cloud recognizer. If they agree, add --consent.")
    index = folder / "index.jsonl"
    done = {json.loads(line)["n"] for line in index.read_text().splitlines()} if index.exists() else set()
    with robot.chip(CHIPS["asr"]), robot.motion("still"):
        for n, text in enumerate(SENTENCES[:a.limit]):
            if n in done:
                continue
            print(f"\n[{n + 1}/{len(SENTENCES)}]  {text.replace('|', ' ... (ngừng khoảng 1 giây) ... ')}")
            choice = input("Enter để bắt đầu, s để bỏ qua, q để dừng: ").strip().lower()
            if choice == "q":
                return
            if choice == "s":
                continue
            over = threading.Event()

            def started():
                print("   ĐỌC ĐI Ạ. Đọc xong thì Enter.", flush=True)
                threading.Thread(target=lambda: (input(), over.set()), daemon=True).start()
            x = robot.hear(lambda s: over.is_set() or s > 40, started)
            save(folder / f"{n:02d}.wav", x)
            with index.open("a", encoding="utf-8") as f:
                f.write(json.dumps({"n": n, "say": text, "distance_m": a.distance, "db": round(db(x[:, 0]), 1)}, ensure_ascii=False) + "\n")


def kept(a):
    """[(person, sentence, both channels)] of what was recorded."""
    people = [home(a.person)] if a.person else [p for p in sorted(KEPT.glob("*")) if p.is_dir()]
    return [(p.name, json.loads(line)["say"], load(p / f"{json.loads(line)['n']:02d}.wav"))
            for p in people if (p / "index.jsonl").exists() for line in (p / "index.jsonl").read_text(encoding="utf-8").splitlines()]


def with_noise(x, kind, snr, sounds, rng):
    if kind == "none":
        return x
    if kind == "tv":
        y = np.resize(np.roll(sounds.tv, -int(rng.integers(len(sounds.tv)))), len(x))
    else:                                              # a fan: mostly low, steady
        f = np.fft.rfft(rng.standard_normal(len(x)))
        y = np.fft.irfft(f / np.maximum(np.fft.rfftfreq(len(x), 1 / RATE), 40.0), len(x))
    voice = x[np.abs(x) > 0.02]
    return x + y / 10 ** (db(y) / 20) * 10 ** ((db(voice) - snr) / 20)


class Tally:
    """Word errors, with how sure they are: sentences drawn again at random 1000 times."""

    def __init__(self):
        self.rows = []

    def add(self, heard, said):
        self.rows.append(errors(heard, plain(said)))

    def __str__(self):
        if not self.rows:
            return "nothing"
        e = np.array(self.rows)
        pick = np.random.default_rng(1).integers(len(e), size=(1000, len(e)))
        rates = np.sort(e[pick, 0].sum(1) / e[pick, 1].sum(1))
        return (f"word errors {e[:, 0].sum() / e[:, 1].sum():4.0%} (95%: {rates[25]:.0%}-{rates[975]:.0%}), "
                f"exactly right {int((e[:, 0] == 0).sum())} of {len(e)}")


def replay(a, robot):
    """The same sentences through a speaker beside the robot, under each condition, in shuffled order."""
    asr = v.Recognizer(v.load_models()[0])
    with tempfile.TemporaryDirectory() as folder:
        sounds, rng = Sounds(folder), np.random.default_rng(7)
        if a.person:
            source = [(say, x[:, 0]) for _, say, x in kept(a)]
        else:
            source = [(say, sounds.say(plain(say), 170)) for say in SENTENCES]
        source = source[:a.limit]
        tests = [(m, n, c) for c in a.chip.split(",") for m in a.motion.split(",") for n in a.noise.split(",")]
        random.Random(3).shuffle(tests)
        results = {}
        for m, n, c in tests:
            level = []
            with robot.chip(CHIPS[c]), robot.motion(m):
                time.sleep(a.settle)
                if m != "still" and robot.movement() < 0.05:
                    print(f"{m}: the robot is NOT MOVING, so this condition says nothing: skipped")
                    continue
                for say, voice in source:
                    x = with_noise(voice / np.abs(voice).max() * 0.5, n, a.snr, sounds, rng)
                    x = np.concatenate([np.zeros(RATE // 2), x, np.zeros(RATE // 2)])
                    save(Path(folder) / "play.wav", x * min(1, 0.95 / np.abs(x).max()))
                    y = robot.hear(lambda s: s >= len(x) / RATE + 0.8, lambda: subprocess.Popen(["afplay", str(Path(folder) / "play.wav")]))
                    level.append((db(y[:RATE // 4, 0]), db(y[RATE:-RATE, 0])))
                    for side, name in enumerate(("left", "right") if c == "asr" else ("left",)):
                        heard = asr(y[:, side])
                        results.setdefault((m, n, c, name), Tally()).add(heard, say)
                        if a.words:
                            print(f"      {m}/{n}/{c}/{name}: {say} -> {heard}")
            quiet, loud = np.mean(level, axis=0)
            for key in [k for k in results if k[:3] == (m, n, c)]:
                print(f"{m:<8} noise {n:<5} chip {c:<7} {key[3]:<6} {results[key]}   (before {quiet:.0f} dB, during {loud:.0f} dB)", flush=True)


def room(n):
    """The faint noise of a quiet room: digital silence confuses the recognizer."""
    return (np.random.default_rng(5).standard_normal(n) * 10 ** (-57 / 20)).astype(np.float32)


def pieces(models, sound, wait, patient=True):
    """What the robot's own listening loop makes of a recording: the texts of the requests it is cut into.
    patient: longer after words that break off, as the robot does now."""
    asr, vad = models
    out, detector = [], v.Detector(vad)
    detector.reset()
    loop = ListenLoop(None, detector, v.Recognizer(asr), Events(on_request=out.append))
    loop.state, loop.end_silence_s, loop.follow_up_s = "ACTIVE", wait, 1e9
    loop.early = v.Recognizer(asr)
    if patient:
        loop.unfinished = phrases.unfinished
    sound = np.concatenate([sound, room(int((max(wait, 2.5) + 1) * RATE))])
    for i in range(0, len(sound) - FRAME, FRAME):
        loop.feed(sound[i:i + FRAME])
        if loop._early is not None:
            loop._early.exception()                    # faster than real time here: wait for the words of the pause
    return [t for t in out if t]


def score(a, robot=None):
    clips = kept(a)
    if not clips:
        print("Nothing recorded yet: the Mac's voice instead, clean, with pauses of 1 s at the |. It says nothing about real people.")
        with tempfile.TemporaryDirectory() as folder:
            sounds = Sounds(folder)
            for say in SENTENCES:
                parts = [sounds.say(part.strip(), 170) * 0.5 for part in say.split("|")]
                x = np.concatenate([y for part in parts for y in (np.zeros(RATE), part)] + [np.zeros(RATE // 2)]).astype(np.float32)
                x = x + room(len(x))
                clips.append(("may", say, np.stack([x, x], 1)))
    asr, vad, _ = v.load_models()
    whole = {}
    for person, say, x in clips:
        for side, name in enumerate(("left", "right")):
            heard = v.Recognizer(asr)(x[:, side])
            whole.setdefault((person, name), Tally()).add(heard, say)
            if a.words and norm(heard) != norm(plain(say)):
                print(f"      {person} {name}: {plain(say)} -> {heard}")
    for (person, name), t in whole.items():
        print(f"{person:<12} robot's recognizer, {name:<6} {t}")
    halting = sum("|" in say for _, say, _ in clips)
    for wait, patient in [(float(w), p) for w in a.waits.split(",") for p in (False, True)]:
        t, cut = Tally(), 0
        for _, say, x in clips:
            got = pieces((asr, vad), x[:, 0], wait, patient)
            cut += len(got) > 1
            t.add(got[0] if got else "", say)          # the robot answers the first piece
        print(f"waiting {wait} s{', longer after unfinished words' if patient else '':<32}: cut in pieces {cut} of {len(clips)} ({halting} have a pause), first piece: {t}")


def erase(a, robot=None):
    folder = home(a.person)
    if not folder.exists():
        sys.exit("Nothing is kept of that person.")
    shutil.rmtree(folder)
    print("Erased.")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("what", choices=("motor", "record", "replay", "score", "erase"))
    ap.add_argument("--host", default=config.ROBOT_HOST)
    ap.add_argument("--person", default="")
    ap.add_argument("--consent", action="store_true", help="the person has agreed to be recorded")
    ap.add_argument("--distance", type=float, default=1.0, help="metres from the robot, noted with the recording")
    ap.add_argument("--motion", default="still,antenna")
    ap.add_argument("--noise", default="none")
    ap.add_argument("--snr", type=float, default=10.0, help="how much louder than the noise the voice is, dB")
    ap.add_argument("--chip", default="now")
    ap.add_argument("--side", type=int, choices=(0, 1), default=1, help="which antenna swings: 0 right, 1 left")
    ap.add_argument("--turns", type=int, default=12, help="motor: how many pairs of moving and still")
    ap.add_argument("--settle", type=float, default=3.0, help="seconds of the condition before the first sentence")
    ap.add_argument("--limit", type=int, default=len(SENTENCES))
    ap.add_argument("--waits", default="0.4,0.8,1.0,1.5")
    ap.add_argument("--words", action="store_true", help="also print what was heard")
    a = ap.parse_args()
    if a.what in ("score", "erase"):
        return {"score": score, "erase": erase}[a.what](a)
    robot = Robot(a.host, a.side)
    robot.ready()
    {"motor": motor, "record": record, "replay": replay}[a.what](a, robot)


if __name__ == "__main__":
    main()
