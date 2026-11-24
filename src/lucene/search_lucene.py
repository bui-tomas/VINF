#!/usr/bin/env python3
"""
Search the PyLucene index.

    python3 src/lucene/search_lucene.py "hilbert"                          words in any field, name boosted
    python3 src/lucene/search_lucene.py "name:hilbert AND university:gottingen"   field + Boolean
    python3 src/lucene/search_lucene.py 'thesis_title:"group theory"'      phrase
    python3 src/lucene/search_lucene.py "name:hilbart~"                    fuzzy (typos)
    python3 src/lucene/search_lucene.py "topology" --year 1950-1960        range on the degree year
    python3 src/lucene/search_lucene.py "topology" --wiki-only             only people found on Wikipedia
    python3 src/lucene/search_lucene.py "prize" --top 5 [--index PATH]
"""

import argparse
import os
import sys

import lucene
from java.lang import Float
from java.nio.file import Paths
from java.util import HashMap
from org.apache.lucene.index import DirectoryReader, Term
from org.apache.lucene.document import IntPoint
from org.apache.lucene.queryparser.classic import MultiFieldQueryParser, QueryParserBase
from org.apache.lucene.search import BooleanClause, BooleanQuery, IndexSearcher, TermQuery
from org.apache.lucene.search.similarities import BM25Similarity
from org.apache.lucene.store import FSDirectory

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from index_lucene import make_analyzer, ROOT

# default fields of a plain query and their weights (name matters most)
FIELD_BOOSTS = {"name": 3.0, "thesis_title": 1.5, "university": 1.0, "advisors": 1.0, "msc_name": 1.0,
                "wiki_title": 2.0, "wiki_known_for": 1.0, "wiki_fields": 1.0, "wiki_awards": 1.0,
                "wiki_nationality": 1.0, "wiki_advisor": 1.0, "wiki_alma_mater": 1.0}


def build_query(text, year=None, wiki_only=False, default_operator_and=True):
    boosts = HashMap()
    for field, boost in FIELD_BOOSTS.items():
        boosts.put(field, Float(boost))
    parser = MultiFieldQueryParser(list(FIELD_BOOSTS), make_analyzer(), boosts)
    if default_operator_and:
        parser.setDefaultOperator(parser.Operator.AND)  # like our own indexer's default mode "and"
    # MultiFieldQueryParser also has static parse() overloads, which hide the instance method in PyLucene
    text_query = QueryParserBase.parse(parser, text)
    if year is None and not wiki_only:
        return text_query
    builder = BooleanQuery.Builder()
    builder.add(text_query, BooleanClause.Occur.MUST)
    if year is not None:
        builder.add(IntPoint.newRangeQuery("year", year[0], year[1]), BooleanClause.Occur.FILTER)
    if wiki_only:
        builder.add(TermQuery(Term("has_wiki", "1")), BooleanClause.Occur.FILTER)
    return builder.build()


def search(searcher, query, top):
    hits = searcher.search(query, top)
    total = searcher.count(query)  # exact; hits.totalHits stops counting at 1000
    out = []
    for hit in hits.scoreDocs:
        doc = searcher.storedFields().document(hit.doc)
        out.append((hit.score, doc.get("id"), doc.get("name"), doc.get("university"), doc.get("year"), doc.get("wiki_title")))
    return total, out


def main():
    parser = argparse.ArgumentParser(description="search the PyLucene index")
    parser.add_argument("query")
    parser.add_argument("--top", type=int, default=10)
    parser.add_argument("--year", help="range on the degree year, e.g. 1950-1960")
    parser.add_argument("--wiki-only", action="store_true")
    parser.add_argument("--or", dest="use_or", action="store_true", help="OR between words (default AND)")
    parser.add_argument("--index", default=os.path.join(ROOT, "data", "lucene", "index"))
    args = parser.parse_args()

    lucene.initVM(vmargs=["-Djava.awt.headless=true"])
    searcher = IndexSearcher(DirectoryReader.open(FSDirectory.open(Paths.get(args.index))))
    searcher.setSimilarity(BM25Similarity())
    year = tuple(int(y) for y in args.year.split("-")) if args.year else None
    total, results = search(searcher, build_query(args.query, year, args.wiki_only, not args.use_or), args.top)
    print(f"{total} matching documents")
    for rank, (score, doc_id, name, university, y, wiki) in enumerate(results, 1):
        extra = f"  [wiki: {wiki}]" if wiki else ""
        print(f"{rank:>2}. {score:7.3f}  id={doc_id:<7} {name} ({university}, {y}){extra}")


if __name__ == "__main__":
    main()
