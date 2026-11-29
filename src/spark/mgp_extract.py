#!/usr/bin/env python3
"""
Spark version of src/extractor/run_extractor.py: MGP HTML pages -> JSONL records.

    python3 src/spark/mgp_extract.py [--pages DIR] [--out DIR] [--master local[5]]

The list of page files is split over the partitions; every task reads its pages and runs
the same regex MGPExtractor. The output is a directory of JSONL parts (one record per line),
which wiki_join.py can read directly with --mgp.
"""

import argparse
import json
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "src"))

from pyspark.sql import SparkSession

DEFAULT_PAGES = os.path.join(ROOT, "data", "mgp_pages")
DEFAULT_OUT = os.path.join(ROOT, "data", "spark_out", "mgp_records")


def extract_partition(paths):
    """Extract every page of one partition; yields JSON lines, invalid pages are skipped."""
    from extractor.mgp_extractor import MGPExtractor
    extractor = MGPExtractor()
    for path in paths:
        try:
            with open(path, encoding="utf-8", errors="replace") as f:
                record = extractor.extract(f.read())
        except Exception:  # one bad page must not stop the job
            continue
        if record is not None:
            yield json.dumps(record, ensure_ascii=False)


def main():
    parser = argparse.ArgumentParser(description="MGP pages -> JSONL records with Spark")
    parser.add_argument("--pages", default=DEFAULT_PAGES)
    parser.add_argument("--out", default=DEFAULT_OUT)
    parser.add_argument("--master", default="local[5]")
    parser.add_argument("--partitions", type=int, default=100)
    args = parser.parse_args()

    # the Python workers are started by Spark and need to import the extractor
    os.environ["PYTHONPATH"] = os.path.join(ROOT, "src")
    os.environ["PYSPARK_PYTHON"] = sys.executable
    spark = (SparkSession.builder.master(args.master).appName("vinf-mgp-extract")
             .config("spark.ui.showConsoleProgress", "false").getOrCreate())
    spark.sparkContext.setLogLevel("ERROR")

    paths = [os.path.join(args.pages, fn) for fn in os.listdir(args.pages)]
    records = spark.sparkContext.parallelize(paths, args.partitions).mapPartitions(extract_partition)
    records.saveAsTextFile(args.out) if not os.path.exists(args.out) else sys.exit(f"{args.out} already exists, remove it first")

    valid = spark.read.text(args.out).count()
    print(f"pages: {len(paths)}, valid records: {valid} -> {args.out}")
    spark.stop()


if __name__ == "__main__":
    main()
