#!/usr/bin/env python3
"""
Evaluation: precision / recall of our own tf-idf index, the Lucene index and the search form of the
crawled domain (mathgenealogy.org), on the same information needs.

    python3 src/lucene/evaluate.py [--refresh]      (run in the Lucene Docker image, see README)

Relevance is decided by a rule on the raw records (data/mgp_records.jsonl), which does not depend on
any analyzer or index. P@10 = relevant among the first 10 returned results / 10 (or fewer if fewer were returned);
precision = relevant among all returned results / all returned; recall = relevant results
among all returned / all relevant records. The domain search form is queried over the network (once;
answers are cached in data/lucene/domain_cache.json, a 2 s pause between requests) and returns
unranked, alphabetically sorted results, so for it P@10 is the first 10 rows of that list.
"""

import argparse
import html as htmllib
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request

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

CACHE = os.path.join(ROOT, "data", "lucene", "domain_cache.json")
ROW = re.compile(r'<a href="id\.php\?id=(\d+)">([^<]*)</a></td>\s*<td>([^<]*)</td>\s*<td>([^<]*)</td>')


def words(text):
    return set(re.findall(r"[a-z]+", (text or "").lower()))


# (information need, relevance rule on a record, own query, Lucene query, Lucene year range, MGP form fields)
QUERIES = [
    ("person David Hilbert",
     lambda r: {"david", "hilbert"} <= words(r["name"]),
     "name:david name:hilbert", "name:david AND name:hilbert", None,
     {"given_name": "david", "family_name": "hilbert"}),
    ("Anderson anywhere in the name",
     lambda r: "anderson" in words(r["name"]),
     "name:anderson", "name:anderson", None,
     {"family_name": "anderson"}),
    ("PhDs from Princeton University",
     lambda r: "princeton university" in (r.get("university") or "").lower(),
     "princeton university", 'university:"princeton university"', None,
     {"school": "Princeton University"}),
    ("theses about group theory",
     lambda r: re.search(r"\bgroup theory\b", (r.get("thesis_title") or "").lower()) is not None,
     "group theory", 'thesis_title:"group theory"', None,
     {"thesis": "group theory"}),
    ("topology theses in 2012",
     lambda r: "topology" in words(r.get("thesis_title")) and r.get("year") == 2012,
     None, "thesis_title:topology", (2012, 2012),
     {"thesis": "topology", "year": "2012"}),
    ("Hilbert, typed Hilbart",
     lambda r: "hilbert" in words(r["name"]),
     "hilbart", "name:hilbart~", None,
     {"family_name": "hilbart"}),
]


def load_relevant():
    rules = [q[1] for q in QUERIES]
    relevant = [set() for _ in QUERIES]
    with open(os.path.join(ROOT, "data", "mgp_records.jsonl"), encoding="utf-8") as f:
        for line in f:
            record = json.loads(line)
            for i, rule in enumerate(rules):
                if rule(record):
                    relevant[i].add(record["id"])
    return relevant


def domain_search(fields, cache, refresh):
    key = json.dumps(fields, sort_keys=True)
    if key in cache and not refresh:
        return cache[key]
    form = {"chrono": "0", "given_name": "", "other_names": "", "family_name": "", "school": "",
            "year": "", "thesis": "", "country": "", "msc": "", "submit": "Search"}
    form.update(fields)
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor())
    request = urllib.request.Request("https://www.mathgenealogy.org/query-prep.php",
                                     urllib.parse.urlencode(form).encode(),
                                     {"User-Agent": "Mozilla/5.0 (student IR project)"})
    html = opener.open(request, timeout=60).read().decode("utf-8", "replace")
    rows = [[int(i), htmllib.unescape(n).strip(), htmllib.unescape(s).strip(), y.strip()] for i, n, s, y in ROW.findall(html)]
    time.sleep(2)  # be polite to the server
    cache[key] = rows
    return rows


# Ranking quality. Graded relevance (3 best .. 0) decided by a rule on the record's fields, for the SAME plain
# query typed into both systems. 1 = every query word occurs somewhere in the record's text fields.
def _text(r):
    advisors = " ".join(a["name"] for a in r.get("advisors") or [])
    return words(" ".join(filter(None, [r.get("name"), r.get("thesis_title"), r.get("university"), r.get("msc_name"), advisors])))


def _phrase(text, phrase):
    return re.search(r"\b" + phrase + r"\b", (text or "").lower()) is not None


def _surname(r):
    parts = [w for w in re.findall(r"[a-z]+", (r.get("name") or "").lower()) if w not in ("jr", "sr", "ii", "iii")]
    return parts[-1] if parts else ""


def _g(r, query_words, top, mid):
    if not query_words <= _text(r):
        return 0
    return 3 if top(r) else 2 if mid(r) else 1


RANK_QUERIES = [
    ("hilbert", lambda r: _g(r, {"hilbert"}, lambda r: "hilbert" in words(r["name"]),
                             lambda r: any("hilbert" in words(a["name"]) for a in r.get("advisors") or []))),
    ("david hilbert", lambda r: _g(r, {"david", "hilbert"}, lambda r: {"david", "hilbert"} <= words(r["name"]),
                                   lambda r: "hilbert" in words(r["name"]) or any(
                                       {"david", "hilbert"} <= words(a["name"]) for a in r.get("advisors") or []))),
    ("anderson", lambda r: _g(r, {"anderson"}, lambda r: _surname(r) == "anderson",
                              lambda r: "anderson" in words(r["name"]))),
    ("princeton university", lambda r: _g(r, {"princeton", "university"},
                                          lambda r: (r.get("university") or "").lower() == "princeton university",
                                          lambda r: "princeton" in words(r.get("university")))),
    ("group theory", lambda r: _g(r, {"group", "theory"}, lambda r: _phrase(r.get("thesis_title"), "group theory"),
                                  lambda r: {"group", "theory"} <= words(r.get("thesis_title")))),
    ("topology", lambda r: _g(r, {"topology"}, lambda r: "topology" in words(r.get("thesis_title")),
                              lambda r: "topology" in words(r.get("msc_name")))),
    ("equations of state", lambda r: _g(r, {"equations", "state"},
                                        lambda r: _phrase(r.get("thesis_title"), "equations of state"),
                                        lambda r: {"equations", "state"} <= words(r.get("thesis_title")))),
]


def ndcg_mrr(grades, grade_counts):
    """NDCG@10 (gain 2^g - 1) and reciprocal rank of the first grade-3 result."""
    import math
    dcg = sum((2 ** g - 1) / math.log2(i + 2) for i, g in enumerate(grades[:10]))
    ideal, i = 0.0, 0
    for g in (3, 2, 1):
        for _ in range(min(grade_counts[g], 10 - i)):
            ideal += (2 ** g - 1) / math.log2(i + 2)
            i += 1
    reciprocal = next((1 / (k + 1) for k, g in enumerate(grades) if g == 3), 0.0)
    return (dcg / ideal if ideal else float("nan")), reciprocal


def ranking_evaluation(old, searcher):
    tops = []
    for text, _ in RANK_QUERIES:
        own = [d for d, _ in old.search(text, idf="smooth", top=10, mode="and")]
        luc = [int(h[1]) for h in search(searcher, build_query(text), 10)[1]]
        tops.append({"own": own, "Lucene": luc})
    wanted = {d for t in tops for ids in t.values() for d in ids}
    counts = [{1: 0, 2: 0, 3: 0} for _ in RANK_QUERIES]
    grades = [{} for _ in RANK_QUERIES]
    with open(os.path.join(ROOT, "data", "mgp_records.jsonl"), encoding="utf-8") as f:
        for line in f:
            r = json.loads(line)
            for i, (_, grader) in enumerate(RANK_QUERIES):
                g = grader(r)
                if g:
                    counts[i][g] += 1
                if r["id"] in wanted:
                    grades[i][r["id"]] = g
    print("\nRanking quality: graded relevance (3 = name/title match, 2 = weaker field, 1 = words elsewhere, 0 = wrong), same plain query in both systems")
    print(f"{'query':<24}{'graded docs 3/2/1':>20}   {'NDCG@10 own':>12}{'NDCG@10 Lucene':>16}{'MRR own':>10}{'MRR Lucene':>12}")
    totals = {"own": [], "Lucene": []}
    for i, (text, _) in enumerate(RANK_QUERIES):
        row = {}
        for system in ("own", "Lucene"):
            row[system] = ndcg_mrr([grades[i].get(d, 0) for d in tops[i][system]], counts[i])
            totals[system].append(row[system])
        c = counts[i]
        print(f"{text:<24}{c[3]:>8}/{c[2]}/{c[1]:<7}   {row['own'][0]:>12.2f}{row['Lucene'][0]:>16.2f}{row['own'][1]:>10.2f}{row['Lucene'][1]:>12.2f}")
    for system in totals:
        n = len(totals[system])
        print(f"  mean {system:<7} NDCG@10 {sum(v[0] for v in totals[system]) / n:.2f}   MRR {sum(v[1] for v in totals[system]) / n:.2f}")


def precision_recall(ids, relevant):
    top = ids[:10]
    p10 = sum(1 for i in top if i in relevant) / len(top) if top else 0.0
    hits = len(set(ids) & relevant)
    precision = hits / len(ids) if ids else 0.0
    return p10, precision, (hits / len(relevant) if relevant else float("nan"))


def main():
    parser = argparse.ArgumentParser(description="precision / recall of the three systems")
    parser.add_argument("--refresh", action="store_true", help="query the domain search again")
    args = parser.parse_args()

    relevant = load_relevant()
    old = Indexer.load(os.path.join(ROOT, "data", "lucene", "old_index.pkl"))
    lucene.initVM(vmargs=["-Djava.awt.headless=true"])
    searcher = IndexSearcher(DirectoryReader.open(FSDirectory.open(Paths.get(os.path.join(ROOT, "data", "lucene", "index")))))
    searcher.setSimilarity(BM25Similarity())
    cache = json.load(open(CACHE)) if os.path.exists(CACHE) else {}

    print(f"{'information need':<32}{'system':<10}{'returned':>9}{'P@10':>7}{'prec.':>7}{'recall':>8}   first results")
    sums = {}
    for (need, _, own_q, lucene_q, year, form), rel in zip(QUERIES, relevant):
        results = {}
        if own_q:
            ids = [d for d, _ in old.search(own_q, idf="smooth", top=10**9, mode="and")]
            results["own"] = (ids, [old.label(d) for d in ids[:3]])
        total, hits = search(searcher, build_query(lucene_q, year), 10)
        all_hits = search(searcher, build_query(lucene_q, year), max(total, 1))[1]
        results["Lucene"] = ([int(h[1]) for h in all_hits], [f"{h[2]} ({h[3]})" for h in hits[:3]])
        rows = domain_search(form, cache, args.refresh)
        results["domain"] = ([r[0] for r in rows], [f"{r[1]} ({r[2]})" for r in rows[:3]])
        print(f"{need} [{len(rel)} relevant records]")
        for system in ("own", "Lucene", "domain"):
            if system not in results:
                print(f"{'':<32}{system:<10}{'n/a (no range / field query)':>24}")
                continue
            ids, shown = results[system]
            p10, prec, recall = precision_recall(ids, rel)
            sums.setdefault(system, []).append((p10, prec, recall))
            print(f"{'':<32}{system:<10}{len(ids):>9}{p10:>7.2f}{prec:>7.2f}{recall:>8.2f}   {'; '.join(shown)}")
    json.dump(cache, open(CACHE, "w"), ensure_ascii=False)
    ranking_evaluation(old, searcher)
    print("\nmean over the queries each system could answer")
    for system, values in sums.items():
        print(f"  {system:<8} P@10 {sum(v[0] for v in values) / len(values):.2f}   precision {sum(v[1] for v in values) / len(values):.2f}   recall {sum(v[2] for v in values) / len(values):.2f}   ({len(values)} queries)")


if __name__ == "__main__":
    main()
