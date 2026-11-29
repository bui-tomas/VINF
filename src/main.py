#!/usr/bin/env python3
"""
Entry point of the project: build the index, search it, compare the idf methods.

    python3 src/main.py                          build: read records, count tokens, build and save the index
    python3 src/main.py --search "princeton university" [--idf smooth] [--top 10] [--mode or]
    python3 src/main.py --compare [--mode or]    compare the idf methods on a few queries

Options for all of them:
    --records PATH   JSONL with extracted records (default: data/mgp_records.jsonl,
                     or data/sample_records.jsonl when the full file is not present)
    --limit N        use only the first N records (default: all)
    --index PATH     where the index is stored (default: data/index.pkl)

Token counting needs tiktoken (pip install tiktoken); without it that step is skipped.
"""

import argparse
import json
import os
import resource
import sys
import time

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.join(ROOT, "src"))
from extractor.mgp_extractor import MGPExtractor
from indexer.indexer import Indexer, normalize_str

FULL_RECORDS = os.path.join(ROOT, "data", "mgp_records.jsonl")
SAMPLE_RECORDS = os.path.join(ROOT, "data", "sample_records.jsonl")
INDEX_FILE = os.path.join(ROOT, "data", "index.pkl")

IDF_METHODS = ["classic", "smooth", "penalized"]
COMPARE_QUERIES = [
    "state university theory",   # one rare-ish word and two very common ones
    "equations of state",        # contains "of", which is in over half of the documents
    "princeton university",      # one rare word and one very common word
]
COMPARE_TOP = 10


def read_records(path, limit=0):
    """Yield records (dicts) from a JSONL file, the first `limit` of them if limit is set."""
    with open(path, encoding="utf-8") as f:
        for count, line in enumerate(f, 1):
            yield json.loads(line)
            if limit and count >= limit:
                break


def build(records_path, limit, index_path):
    """Read the records, count their tokens, build the inverted index and save it."""
    print(f"records : {records_path}" + (f" (first {limit})" if limit else ""))

    started = time.time()
    try:
        tokens = MGPExtractor().count_tokens(read_records(records_path, limit))
        print(f"tokens  : {tokens} (tiktoken cl100k_base, {time.time() - started:.1f}s)")
    except ImportError:
        print("tokens  : skipped (tiktoken is not installed)")

    started = time.time()
    ix = Indexer()
    ix.index(read_records(records_path, limit))
    build_seconds = time.time() - started

    started = time.time()
    ix.save(index_path)
    save_seconds = time.time() - started

    print(f"documents (N)       : {ix.N}")
    print(f"vocabulary (terms)  : {len(ix.postings)}")
    print(f"postings (total)    : {sum(len(p) for p in ix.postings.values())}")
    print(f"index tokens        : {sum(ix.doc_lengths.values())} (avg {sum(ix.doc_lengths.values()) / ix.N:.1f} per document)")
    print(f"build / save time   : {build_seconds:.1f}s / {save_seconds:.1f}s")
    print(f"index file          : {index_path} ({os.path.getsize(index_path) / 2**20:.1f} MiB)")
    print(f"peak memory (RSS)   : {resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024:.0f} MiB")
    return ix


def load_or_build(records_path, limit, index_path):
    """Load the saved index; build it first if it does not exist yet."""
    if os.path.exists(index_path):
        return Indexer.load(index_path)
    print(f"no index at {index_path}, building it first\n")
    ix = build(records_path, limit, index_path)
    print()
    return ix


def search(ix, query, idf, top, mode):
    results = ix.search(query, idf=idf, top=top, mode=mode)
    if not results:
        print("no documents match the query")
        return
    for rank, (doc_id, score) in enumerate(results, 1):
        print(f"{rank:>2}. {score:7.4f}  id={doc_id:<7} {ix.label(doc_id)}")


def short(label, width=34):
    return label if len(label) <= width else label[:width - 1] + "…"


def compare(ix, mode):
    """Print the idf of the query terms and the top results of every idf method side by side."""
    idf_functions = {"classic": ix.idf_classic, "smooth": ix.idf_smooth, "penalized": ix.idf_penalized}
    print(f"index: N={ix.N} documents, {len(ix.postings)} terms, mode={mode.upper()}\n")

    for query in COMPARE_QUERIES:
        terms = list(dict.fromkeys(normalize_str(query, remove_stop_words=False)))
        print("=" * 100)
        print(f"query: {query!r}")
        print(f"matching documents ({mode.upper()}): {len(ix.search(query, top=10**9, mode=mode))}\n")

        print(f"  {'term':<12} {'df':>8} {'df/N':>7} " + " ".join(f"{m:>10}" for m in IDF_METHODS))
        for term in terms:
            df = ix.df.get(term, 0)
            idfs = [idf_functions[m](term) for m in IDF_METHODS]
            print(f"  {term:<12} {df:>8} {df / ix.N:>7.3f} " + " ".join(f"{v:>10.4f}" for v in idfs))
        print()

        results = {m: ix.search(query, idf=m, top=COMPARE_TOP, mode=mode) for m in IDF_METHODS}
        print("  rank " + " | ".join(f"{m:<40}" for m in IDF_METHODS))
        for i in range(COMPARE_TOP):
            cells = []
            for m in IDF_METHODS:
                if i < len(results[m]):
                    doc_id, score = results[m][i]
                    cells.append(f"{score:6.3f} {short(ix.label(doc_id)):<33}")
                else:
                    cells.append(" " * 40)
            print(f"  {i + 1:>4} " + " | ".join(cells))

        ids = {m: [d for d, _ in results[m]] for m in IDF_METHODS}
        print("\n  top-10 overlap: "
              f"classic/smooth={len(set(ids['classic']) & set(ids['smooth']))}, "
              f"smooth/penalized={len(set(ids['smooth']) & set(ids['penalized']))}, "
              f"classic/penalized={len(set(ids['classic']) & set(ids['penalized']))}"
              f"   same order: classic=smooth {ids['classic'] == ids['smooth']}, "
              f"smooth=penalized {ids['smooth'] == ids['penalized']}\n")


def main():
    parser = argparse.ArgumentParser(description="MGP search: build the index, search it, compare idf methods")
    parser.add_argument("--search", metavar="QUERY", help="search the index")
    parser.add_argument("--compare", action="store_true", help="compare the idf methods on a few queries")
    parser.add_argument("--idf", default="classic", choices=IDF_METHODS, help="idf method for --search")
    parser.add_argument("--top", type=int, default=10, help="number of results for --search")
    parser.add_argument("--mode", default=None, choices=["and", "or"],
                        help="AND or OR matching (default: and for --search, or for --compare)")
    parser.add_argument("--records", default=None, help="JSONL file with extracted records")
    parser.add_argument("--limit", type=int, default=0, help="use only the first N records")
    parser.add_argument("--index", default=INDEX_FILE, help="index file")
    args = parser.parse_args()

    records_path = args.records or (FULL_RECORDS if os.path.exists(FULL_RECORDS) else SAMPLE_RECORDS)

    if args.search:
        ix = load_or_build(records_path, args.limit, args.index)
        search(ix, args.search, args.idf, args.top, args.mode or "and")
    elif args.compare:
        ix = load_or_build(records_path, args.limit, args.index)
        compare(ix, args.mode or "or")
    else:
        build(records_path, args.limit, args.index)


if __name__ == "__main__":
    main()
