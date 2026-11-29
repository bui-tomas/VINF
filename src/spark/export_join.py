#!/usr/bin/env python3
"""
Export the year-checked MGP <-> Wikipedia join (parquet) to one JSONL file for the Lucene indexer.

    python3 src/spark/export_join.py [--joined data/spark_out/joined] [--out data/lucene/wiki_join.jsonl]

One line per MGP id: the Wikipedia fields of the joined page. An MGP id that matched several
Wikipedia pages is dropped (the match is ambiguous), so the Lucene index only gets unambiguous matches.
"""

import argparse
import os

from pyspark.sql import SparkSession, functions as F

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
COLUMNS = ["id", "wiki_title", "birth_year", "death_year", "nationality", "known_for",
           "awards", "doctoral_advisor", "alma_mater", "fields"]


def main():
    parser = argparse.ArgumentParser(description="export the MGP-Wikipedia join to JSONL")
    parser.add_argument("--joined", default=os.path.join(ROOT, "data", "spark_out", "joined"))
    parser.add_argument("--out", default=os.path.join(ROOT, "data", "lucene", "wiki_join.jsonl"))
    args = parser.parse_args()

    spark = SparkSession.builder.master("local[4]").config("spark.ui.showConsoleProgress", "false").getOrCreate()
    spark.sparkContext.setLogLevel("ERROR")
    good = spark.read.parquet(args.joined).filter("year_ok")
    unique = good.groupBy("id").count().filter("count = 1").select("id")
    rows = good.join(unique, "id").select(*COLUMNS).toJSON().collect()
    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        f.write("\n".join(rows) + "\n")
    print(f"{len(rows)} MGP records with exactly one Wikipedia page -> {args.out}")
    spark.stop()


if __name__ == "__main__":
    main()
