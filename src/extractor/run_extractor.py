#!/usr/bin/env python3
"""
Run MGPExtractor over every downloaded MGP page.

- Writes one JSON record per valid page to data/mgp_records.jsonl
- Writes crawl/extraction statistics to data/mgp_stats.json
- Pages that raise an exception are listed in data/mgp_extract_errors.txt

Usage:
    python3 src/extractor/run_extractor.py
"""

import json
import os
import sys
import time
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from mgp_extractor import MGPExtractor

DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "data")
MGP_DIR = os.path.join(DATA_DIR, "mgp_pages")
MACTUTOR_DIR = os.path.join(DATA_DIR, "mactutor_pages")
RECORDS_FILE = os.path.join(DATA_DIR, "mgp_records.jsonl")
STATS_FILE = os.path.join(DATA_DIR, "mgp_stats.json")
ERRORS_FILE = os.path.join(DATA_DIR, "mgp_extract_errors.txt")


def dir_stats(path):
    """Return (file count, total bytes) for a directory."""
    count = size = 0
    for fn in os.listdir(path):
        count += 1
        size += os.path.getsize(os.path.join(path, fn))
    return count, size


def main():
    extractor = MGPExtractor()
    files = sorted(os.listdir(MGP_DIR), key=lambda fn: int(fn[:-len(".html")]))
    mgp_count, mgp_bytes = dir_stats(MGP_DIR)
    mactutor_count, mactutor_bytes = dir_stats(MACTUTOR_DIR)

    counts = Counter()
    started = time.time()
    with open(RECORDS_FILE, "w", encoding="utf-8") as out, open(ERRORS_FILE, "w") as errors:
        for done, fn in enumerate(files, 1):
            try:
                with open(os.path.join(MGP_DIR, fn), encoding="utf-8", errors="replace") as f:
                    record = extractor.extract(f.read())
            except Exception as e:  # keep going; one bad page must not stop the run
                counts["errors"] += 1
                errors.write(f"{fn}\t{e!r}\n")
                continue

            if record is None:
                counts["invalid_pages"] += 1
            else:
                counts["valid_pages"] += 1
                out.write(json.dumps(record, ensure_ascii=False) + "\n")
                for field in ("degree", "university", "year", "thesis_title", "msc_code",
                              "mathscinet_id", "biography_url"):
                    counts["with_" + field] += record[field] is not None
                counts["with_country"] += bool(record["countries"])
                counts["with_advisor"] += bool(record["advisors"])
                counts["with_students"] += bool(record["students"])
                counts["advisor_links"] += len(record["advisors"])
                counts["student_rows"] += len(record["students"])

            if done % 20000 == 0:
                print(f"{done}/{len(files)} pages, {time.time() - started:.0f}s", flush=True)

    stats = {
        "mgp_pages_downloaded": mgp_count,
        "mgp_size_bytes": mgp_bytes,
        "mactutor_pages_downloaded": mactutor_count,
        "mactutor_size_bytes": mactutor_bytes,
        "records_size_bytes": os.path.getsize(RECORDS_FILE),
        "seconds": round(time.time() - started),
        **counts,
    }
    with open(STATS_FILE, "w") as f:
        json.dump(stats, f, indent=2)
    print(json.dumps(stats, indent=2))


if __name__ == "__main__":
    main()
