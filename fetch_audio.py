"""Small private-test audio fetcher: URLs from urls.txt -> audio/ + SQLite log.

Usage:
    .venv/bin/python fetch_audio.py --dry-run     # metadata only, no download
    .venv/bin/python fetch_audio.py               # download audio
    .venv/bin/python fetch_audio.py --max 5       # cap number of items (default 10)

urls.txt: one URL per line, '#' for comments. Add a language tag after a space,
e.g.  https://youtu.be/XXXX vi
"""
import argparse
import sqlite3
import time
from pathlib import Path

import yt_dlp

ROOT = Path(__file__).parent
AUDIO_DIR = ROOT / "testdata" / "audio"
DB_PATH = ROOT / "audio_samples.db"
URLS_FILE = ROOT / "urls.txt"


def init_db() -> sqlite3.Connection:
    con = sqlite3.connect(DB_PATH)
    con.execute(
        """CREATE TABLE IF NOT EXISTS samples (
            video_id TEXT PRIMARY KEY,
            url TEXT, title TEXT, uploader TEXT, license TEXT,
            language TEXT, duration_s REAL, file_path TEXT,
            fetched_at TEXT
        )"""
    )
    return con


def read_urls():
    for line in URLS_FILE.read_text().splitlines():
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        parts = line.split()
        yield parts[0], (parts[1] if len(parts) > 1 else None)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--max", type=int, default=10)
    ap.add_argument("--delay", type=float, default=3.0, help="seconds between items")
    args = ap.parse_args()

    if not URLS_FILE.exists():
        raise SystemExit(f"Create {URLS_FILE.name} with one URL per line first.")

    AUDIO_DIR.mkdir(exist_ok=True)
    con = init_db()
    opts = {
        "format": "bestaudio[ext=m4a]/bestaudio",
        "outtmpl": str(AUDIO_DIR / "%(id)s.%(ext)s"),
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
    }

    have = {r[0] for r in con.execute("SELECT video_id FROM samples")}
    done = 0
    with yt_dlp.YoutubeDL(opts) as ydl:
        for url, lang in read_urls():
            vid_guess = url.split("v=")[-1].split("&")[0] if "v=" in url else url.rsplit("/", 1)[-1]
            if vid_guess in have:
                continue
            if done >= args.max:
                print(f"Reached --max {args.max}, stopping.")
                break
            try:
                info = ydl.extract_info(url, download=not args.dry_run)
            except Exception as e:  # noqa: BLE001
                print(f"FAIL {url}: {e}")
                continue
            vid = info["id"]
            path = None if args.dry_run else ydl.prepare_filename(info)
            print(f"{'DRY ' if args.dry_run else 'OK  '}{vid} | {info.get('license')} | "
                  f"{info.get('duration')}s | {info.get('title')}")
            if not args.dry_run:
                con.execute(
                    "INSERT OR REPLACE INTO samples VALUES (?,?,?,?,?,?,?,?,datetime('now'))",
                    (vid, url, info.get("title"), info.get("uploader"),
                     info.get("license"), lang, info.get("duration"), path),
                )
                con.commit()
            done += 1
            time.sleep(args.delay)


if __name__ == "__main__":
    main()
