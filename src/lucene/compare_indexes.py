#!/usr/bin/env python3
"""
Compare our own tf-idf index (pickle) with the Lucene index on the same information needs.

    python3 src/lucene/compare_indexes.py [--old data/lucene/old_index.pkl] [--index data/lucene/index]

Run in the Lucene Docker image (see README). For every query it prints the top results of both
systems, the average query time and the overlap of the two top-10 lists.
"""

import argparse
import os
import sys
import time

import lucene
from java.nio.file import Paths
from org.apache.lucene.index import DirectoryReader
from org.apache.lucene.search import IndexSearcher
from org.apache.lucene.search.similarities import BM25Similarity
from org.apache.lucene.store import FSDirectory

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "src"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from indexer.indexer import Indexer
from search_lucene import build_query, search

# (information need, query for our index, query for Lucene)
QUERIES = [
    ("a person by first and last name", "name:david name:hilbert", "name:david AND name:hilbert"),
    ("a name in any field", "david hilbert", "david hilbert"),
    ("university + common word", "princeton university", "princeton university"),
    ("phrase in thesis titles", "group theory", 'thesis_title:"group theory"'),
    ("only the rare word counts", "equations of state", "equations of state"),
    ("typo in a name (fuzzy)", "hilbart", "name:hilbart~"),
]
RUNS = 20


def timed(fn):
    started = time.perf_counter()
    for _ in range(RUNS):
        result = fn()
    return result, (time.perf_counter() - started) / RUNS * 1000


def main():
    parser = argparse.ArgumentParser(description="old index vs Lucene")
    parser.add_argument("--old", default=os.path.join(ROOT, "data", "lucene", "old_index.pkl"))
    parser.add_argument("--index", default=os.path.join(ROOT, "data", "lucene", "index"))
    parser.add_argument("--top", type=int, default=5)
    args = parser.parse_args()

    started = time.perf_counter()
    old = Indexer.load(args.old)
    print(f"own index : loaded in {time.perf_counter() - started:.1f}s ({old.N} documents)")
    lucene.initVM(vmargs=["-Djava.awt.headless=true"])
    started = time.perf_counter()
    searcher = IndexSearcher(DirectoryReader.open(FSDirectory.open(Paths.get(args.index))))
    searcher.setSimilarity(BM25Similarity())
    print(f"Lucene    : opened in {time.perf_counter() - started:.2f}s ({searcher.getIndexReader().numDocs()} documents)\n")

    for need, old_query, lucene_query in QUERIES:
        print("=" * 100)
        print(f"{need}\n  own index : {old_query!r}   Lucene : {lucene_query!r}")
        old_hits, old_ms = timed(lambda: old.search(old_query, idf="smooth", top=10, mode="and"))
        (lucene_total, lucene_hits), lucene_ms = timed(lambda: search(searcher, build_query(lucene_query), 10))
        print(f"  matches   : own {len(old.search(old_query, idf='smooth', top=10**9, mode='and'))}, Lucene {lucene_total}"
              f"   | avg time: own {old_ms:.1f} ms, Lucene {lucene_ms:.1f} ms")
        print(f"  {'rank':<5}{'own index (tf-idf, smooth)':<52}Lucene (BM25)")
        for i in range(args.top):
            left = f"{old_hits[i][1]:6.2f} {old.label(old_hits[i][0])}"[:50] if i < len(old_hits) else ""
            right = ""
            if i < len(lucene_hits):
                score, doc_id, name, university, year, _ = lucene_hits[i]
                right = f"{score:6.2f} {name} ({university})"[:60]
            print(f"  {i + 1:<5}{left:<52}{right}")
        overlap = len({d for d, _ in old_hits} & {int(h[1]) for h in lucene_hits})
        print(f"  top-10 overlap: {overlap}\n")


if __name__ == "__main__":
    main()
