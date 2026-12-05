"""Cut downloaded audio into short 16 kHz mono WAV clips for STT testing.

Usage:
    .venv/bin/python make_clips.py                       # 8 clips x 20 s per file
    .venv/bin/python make_clips.py --clips 5 --len 15
Clips are taken evenly spaced across each file (skipping the first/last 5%),
written to clips/ and logged in the `clips` table of audio_samples.db.
Transcript column is empty - fill it with reference text for WER scoring.
"""
import argparse
import sqlite3
import subprocess
from pathlib import Path

import imageio_ffmpeg

ROOT = Path(__file__).parent
CLIPS_DIR = ROOT / "testdata" / "clips"
DB_PATH = ROOT / "audio_samples.db"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--clips", type=int, default=8, help="clips per file")
    ap.add_argument("--len", type=int, default=20, help="clip length in seconds")
    args = ap.parse_args()

    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    CLIPS_DIR.mkdir(exist_ok=True)
    con = sqlite3.connect(DB_PATH)
    con.execute(
        """CREATE TABLE IF NOT EXISTS clips (
            clip_path TEXT PRIMARY KEY, video_id TEXT, language TEXT,
            start_s REAL, length_s REAL, transcript TEXT
        )"""
    )
    rows = con.execute("SELECT video_id, language, duration_s, file_path FROM samples").fetchall()
    for vid, lang, dur, src in rows:
        if not dur or not Path(src).exists():
            continue
        lo, hi = dur * 0.05, dur * 0.95 - args.len
        step = (hi - lo) / max(args.clips - 1, 1)
        made = 0
        for i in range(args.clips):
            start = round(lo + i * step, 1)
            out = CLIPS_DIR / f"{vid}_{int(start):05d}.wav"
            if out.exists():
                continue
            subprocess.run(
                [ffmpeg, "-v", "error", "-ss", str(start), "-t", str(args.len), "-i", src,
                 "-ac", "1", "-ar", "16000", str(out)],
                check=True,
            )
            con.execute("INSERT OR REPLACE INTO clips VALUES (?,?,?,?,?,NULL)",
                        (str(out), vid, lang, start, args.len))
            made += 1
        con.commit()
        print(f"{vid} [{lang}]: {made} new clip(s)")


if __name__ == "__main__":
    main()
