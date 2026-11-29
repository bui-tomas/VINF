#!/usr/bin/env python3
"""
Scraper for MacTutor biographies (mathshistory.st-andrews.ac.uk) linked from
already-downloaded MGP pages.

- Scans data/mgp_pages/*.html for the "Biography" link and fetches its target
- MacTutor has no robots.txt; we still use a polite 10s delay to match MGP
- Saves each biography as <mgp_id>.html under OUT_DIR, so it joins 1:1 with
  the MGP page; pages already on disk are skipped, so restarts are free
- Logs failures to a separate file so you can retry just those later
- With --watch, rescans MGP pages periodically while the MGP crawl is running

Usage:
    python3 src/crawler/mactutor_crawler.py --delay 10 --watch
"""

import argparse
import os
import re
import sys
import time
import random
import requests

DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "data")
MGP_DIR = os.path.join(DATA_DIR, "mgp_pages")
OUT_DIR = os.path.join(DATA_DIR, "mactutor_pages")
FAILED_FILE = os.path.join(DATA_DIR, "mactutor_failed.txt")
USER_AGENT = "Mozilla/5.0 (compatible; ResearchScraper/1.0; +contact: buianhtomas@gmail.com)"

BIO_LINK = re.compile(r'<a href="\s*(https?://mathshistory\.st-andrews\.ac\.uk/[^"]+)"[^>]*>\s*Biography\s*</a>', re.I)

def log_failure(mgp_id, url, reason):
    with open(FAILED_FILE, "a") as f:
        f.write(f"{mgp_id}\t{url}\t{reason}\n")

def failed_ids():
    if not os.path.exists(FAILED_FILE):
        return set()
    with open(FAILED_FILE, "r") as f:
        return {line.split("\t", 1)[0] for line in f if line.strip()}

def already_have(mgp_id):
    path = os.path.join(OUT_DIR, f"{mgp_id}.html")
    return os.path.exists(path) and os.path.getsize(path) > 0

def save_page(mgp_id, html):
    path = os.path.join(OUT_DIR, f"{mgp_id}.html")
    with open(path, "w", encoding="utf-8") as f:
        f.write(html)

def find_pending(skip_failed):
    """Return [(mgp_id, url)] for MGP pages with a Biography link not yet fetched."""
    skip = failed_ids() if skip_failed else set()
    pending = []
    for fn in os.listdir(MGP_DIR):
        mgp_id = fn[:-len(".html")]
        if already_have(mgp_id) or mgp_id in skip:
            continue
        with open(os.path.join(MGP_DIR, fn), encoding="utf-8", errors="replace") as f:
            m = BIO_LINK.search(f.read())
        if m:
            pending.append((mgp_id, m.group(1)))
    pending.sort(key=lambda p: int(p[0]))
    return pending

def main():
    parser = argparse.ArgumentParser(description="Scrape MacTutor biographies linked from MGP pages.")
    parser.add_argument("--delay", type=float, default=10.0, help="Base delay between requests, seconds")
    parser.add_argument("--jitter", type=float, default=1.0, help="Random jitter added to delay, seconds")
    parser.add_argument("--watch", action="store_true", help="Keep rescanning MGP pages for new links")
    parser.add_argument("--rescan", type=int, default=3600, help="Seconds between rescans in --watch mode")
    parser.add_argument("--retry-failed", action="store_true", help="Also retry IDs listed in the failed file")
    args = parser.parse_args()

    os.makedirs(OUT_DIR, exist_ok=True)

    session = requests.Session()
    session.headers.update({"User-Agent": USER_AGENT})

    while True:
        pending = find_pending(skip_failed=not args.retry_failed)
        print(f"Scan found {len(pending)} biographies to fetch", flush=True)

        for done, (mgp_id, url) in enumerate(pending, 1):
            try:
                resp = session.get(url, timeout=15)
                resp.raise_for_status()
                save_page(mgp_id, resp.text)
            except requests.exceptions.RequestException as e:
                print(f"[FAIL] id={mgp_id} {url}: {e}", file=sys.stderr, flush=True)
                log_failure(mgp_id, url, str(e))

            if done % 50 == 0:
                print(f"Progress: {done}/{len(pending)} — currently at id={mgp_id}", flush=True)

            time.sleep(args.delay + random.uniform(0, args.jitter))

        if not args.watch:
            break
        time.sleep(args.rescan)

    print("Done.")

if __name__ == "__main__":
    main()
