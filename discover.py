"""Search YouTube for candidate test videos and append them to urls.txt.

Metadata only - nothing is downloaded. Review urls.txt, then run fetch_audio.py.

Usage:
    .venv/bin/python discover.py "học tiếng anh giao tiếp" --lang vi
    .venv/bin/python discover.py "english conversation practice" --lang en --cc-only
Options:
    --n 10          search results to inspect (default 10, max 25)
    --min-dur 30    minimum seconds   --max-dur 600  maximum seconds
    --cc-only       keep only Creative Commons licensed videos
"""
import argparse
import time
from pathlib import Path

import yt_dlp

URLS_FILE = Path(__file__).parent / "urls.txt"


def existing_urls() -> set[str]:
    if not URLS_FILE.exists():
        return set()
    out = set()
    for line in URLS_FILE.read_text().splitlines():
        line = line.split("#", 1)[0].strip()
        if line:
            out.add(line.split()[0])
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("query")
    ap.add_argument("--lang", default="")
    ap.add_argument("--n", type=int, default=10)
    ap.add_argument("--min-dur", type=int, default=30)
    ap.add_argument("--max-dur", type=int, default=600)
    ap.add_argument("--cc-only", action="store_true")
    ap.add_argument("--delay", type=float, default=2.0)
    args = ap.parse_args()
    n = min(args.n, 25)

    seen = existing_urls()
    kept = []
    with yt_dlp.YoutubeDL({"quiet": True, "no_warnings": True, "noplaylist": True,
                           "extract_flat": "in_playlist"}) as ydl:
        results = ydl.extract_info(f"ytsearch{n}:{args.query}", download=False)
        for entry in results.get("entries", []):
            url = f"https://www.youtube.com/watch?v={entry['id']}"
            dur = entry.get("duration") or 0
            if url in seen:
                continue
            if not (args.min_dur <= dur <= args.max_dur):
                continue
            # Search results omit the license; fetch full metadata for survivors.
            try:
                full = ydl.extract_info(url, download=False)
            except Exception as e:  # noqa: BLE001
                print(f"skip {url}: {e}")
                continue
            lic = full.get("license") or "Standard YouTube License"
            if args.cc_only and "creative commons" not in lic.lower():
                continue
            kept.append((url, entry.get("title", ""), entry.get("uploader", ""), dur, lic))
            time.sleep(args.delay)

    print(f"{len(kept)} candidate(s) kept out of {n} results")
    with URLS_FILE.open("a") as f:
        f.write(f"\n# query: {args.query}\n")
        for url, title, up, dur, lic in kept:
            print(f"  {dur:>4}s | {lic} | {up} | {title}")
            f.write(f"{url} {args.lang}  # {title[:60]} | {up} | {dur}s | {lic}\n")


if __name__ == "__main__":
    main()
