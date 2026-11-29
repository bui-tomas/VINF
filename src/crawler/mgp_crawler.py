#!/usr/bin/env python3
"""
Resumable scraper for the Mathematics Genealogy Project (mathgenealogy.org).

- Respects robots.txt (only id.php pages, avoids submit-data.php)
- Polite delay between requests (default 3s; adjust as you like)
- Checkpoints progress so you can Ctrl+C / crash / restart without
  re-downloading pages you already have
- Saves each page's raw HTML to disk, one file per ID, under OUT_DIR
- Logs failures to a separate file so you can retry just those later

Usage:
    python3 mgp_scraper.py --start 1 --end 350000 --delay 3

Run it inside `screen` or `tmux` (or as a systemd service) on your VPS so
it survives SSH disconnects:
    screen -S mgp
    python3 mgp_scraper.py --start 1 --end 350000
    # Ctrl-A then D to detach; `screen -r mgp` to reattach later
"""

import argparse
import os
import sys
import time
import random
import requests

BASE_URL = "https://mathgenealogy.org/id.php?id={id}"
DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "data")
OUT_DIR = os.path.join(DATA_DIR, "mgp_pages")
CHECKPOINT_FILE = os.path.join(DATA_DIR, "mgp_checkpoint.txt")
FAILED_FILE = os.path.join(DATA_DIR, "mgp_failed.txt")
USER_AGENT = "Mozilla/5.0 (compatible; ResearchScraper/1.0; +contact: buianhtomas@gmail.com)"

def load_checkpoint():
    """Return the last successfully completed ID, or 0 if starting fresh."""
    if os.path.exists(CHECKPOINT_FILE):
        with open(CHECKPOINT_FILE, "r") as f:
            content = f.read().strip()
            if content:
                return int(content)
    return 0

def save_checkpoint(current_id):
    with open(CHECKPOINT_FILE, "w") as f:
        f.write(str(current_id))

def log_failure(mgp_id, reason):
    with open(FAILED_FILE, "a") as f:
        f.write(f"{mgp_id}\t{reason}\n")

def fetch_page(mgp_id, session, timeout=15):
    url = BASE_URL.format(id=mgp_id)
    resp = session.get(url, timeout=timeout)
    resp.raise_for_status()
    return resp.text

def already_have(mgp_id):
    path = os.path.join(OUT_DIR, f"{mgp_id}.html")
    return os.path.exists(path) and os.path.getsize(path) > 0

def save_page(mgp_id, html):
    path = os.path.join(OUT_DIR, f"{mgp_id}.html")
    with open(path, "w", encoding="utf-8") as f:
        f.write(html)

def main():
    parser = argparse.ArgumentParser(description="Scrape Mathematics Genealogy Project pages.")
    parser.add_argument("--start", type=int, default=1, help="First MGP ID to fetch")
    parser.add_argument("--end", type=int, default=350000, help="Last MGP ID to fetch")
    parser.add_argument("--delay", type=float, default=3.0, help="Base delay between requests, seconds")
    parser.add_argument("--jitter", type=float, default=1.0, help="Random +/- jitter added to delay, seconds")
    parser.add_argument("--resume", action="store_true", help="Resume from last checkpoint instead of --start")
    args = parser.parse_args()

    os.makedirs(OUT_DIR, exist_ok=True)

    start_id = args.start
    if args.resume:
        last_done = load_checkpoint()
        if last_done >= start_id:
            start_id = last_done + 1
            print(f"Resuming from ID {start_id} (checkpoint found: {last_done})")

    session = requests.Session()
    session.headers.update({"User-Agent": USER_AGENT})

    total = args.end - start_id + 1
    done = 0

    for mgp_id in range(start_id, args.end + 1):
        if already_have(mgp_id):
            save_checkpoint(mgp_id)
            done += 1
            continue

        try:
            html = fetch_page(mgp_id, session)
            save_page(mgp_id, html)
            save_checkpoint(mgp_id)
        except requests.exceptions.RequestException as e:
            print(f"[FAIL] id={mgp_id}: {e}", file=sys.stderr)
            log_failure(mgp_id, str(e))
            # still advance checkpoint so a bad/missing ID doesn't block resume;
            # failed IDs are recorded separately for a retry pass
            save_checkpoint(mgp_id)

        done += 1
        if done % 100 == 0:
            pct = 100 * done / total
            print(f"Progress: {done}/{total} ({pct:.2f}%) — currently at id={mgp_id}")

        sleep_time = args.delay + random.uniform(0, args.jitter)
        time.sleep(sleep_time)

    print("Done.")

if __name__ == "__main__":
    main()