#!/usr/bin/env python3
"""
Build a PyLucene index from the MGP records and the Wikipedia fields of the join.

    python3 src/lucene/index_lucene.py [--records data/mgp_records.jsonl]
                                       [--wiki data/lucene/wiki_join.jsonl] [--index data/lucene/index]

Needs PyLucene (run it in the Lucene Docker image, see README). Fields of one document (= one MGP record):

  field          type                     why
  id             StringField, stored      exact identifier, returned with every hit
  name           TextField, stored        searched by words, boosted in the query
  university     TextField, stored        words of the university name
  thesis_title   TextField                phrase and word search in titles
  advisors       TextField                names of the advisors
  msc_name       TextField                research area in words
  msc_code       StringField              exact filter by MSC code, e.g. 54
  countries      StringField (multi)      exact filter by country
  year           IntPoint + stored        range queries on the degree year
  wiki_*         TextField                only when the person has a Wikipedia page (known_for,
                                          awards, fields, nationality, doctoral_advisor, alma_mater, title)
  wiki_birth     IntPoint                 range queries on the birth year (Wikipedia pages only)
  has_wiki       StringField "1"          filter: only people found on Wikipedia
"""

import argparse
import json
import os
import time

import lucene
from java.nio.file import Paths
from java.util import HashMap
from org.apache.lucene.analysis.custom import CustomAnalyzer
from org.apache.lucene.document import Document, Field, IntPoint, StoredField, StringField, TextField
from org.apache.lucene.index import IndexWriter, IndexWriterConfig
from org.apache.lucene.store import FSDirectory

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))

WIKI_TEXT_FIELDS = {"wiki_title": "wiki_title", "known_for": "wiki_known_for", "awards": "wiki_awards",
                    "fields": "wiki_fields", "nationality": "wiki_nationality",
                    "doctoral_advisor": "wiki_advisor", "alma_mater": "wiki_alma_mater"}


def make_analyzer():
    """Same normalization as our own indexer: lowercase, no diacritics, English stop words."""
    # PyLucene cannot call the Java varargs overloads, so every component gets an explicit (empty) map
    builder = CustomAnalyzer.builder().withTokenizer("standard", HashMap())
    for token_filter in ("lowercase", "asciifolding", "stop"):
        builder = builder.addTokenFilter(token_filter, HashMap())
    return builder.build()


def add_text(doc, field, value, store=False):
    if value:
        doc.add(TextField(field, str(value), Field.Store.YES if store else Field.Store.NO))


def build_document(record, wiki):
    doc = Document()
    doc.add(StringField("id", str(record["id"]), Field.Store.YES))
    add_text(doc, "name", record.get("name"), store=True)
    add_text(doc, "university", record.get("university"), store=True)
    add_text(doc, "thesis_title", record.get("thesis_title"))
    add_text(doc, "msc_name", record.get("msc_name"))
    add_text(doc, "advisors", " ; ".join(a["name"] for a in record.get("advisors") or [] if a.get("name")))
    if record.get("msc_code"):
        doc.add(StringField("msc_code", record["msc_code"], Field.Store.NO))
    for country in record.get("countries") or []:
        doc.add(StringField("countries", country, Field.Store.NO))
    if isinstance(record.get("year"), int):
        doc.add(IntPoint("year", record["year"]))
        doc.add(StoredField("year", record["year"]))
    if wiki:
        doc.add(StringField("has_wiki", "1", Field.Store.NO))
        for key, field in WIKI_TEXT_FIELDS.items():
            add_text(doc, field, wiki.get(key), store=(field == "wiki_title"))
        if isinstance(wiki.get("birth_year"), int):
            doc.add(IntPoint("wiki_birth", wiki["birth_year"]))
    return doc


def main():
    parser = argparse.ArgumentParser(description="build the PyLucene index")
    parser.add_argument("--records", default=os.path.join(ROOT, "data", "mgp_records.jsonl"))
    parser.add_argument("--wiki", default=os.path.join(ROOT, "data", "lucene", "wiki_join.jsonl"))
    parser.add_argument("--index", default=os.path.join(ROOT, "data", "lucene", "index"))
    parser.add_argument("--limit", type=int, default=0, help="index only the first N records")
    args = parser.parse_args()

    lucene.initVM(vmargs=["-Djava.awt.headless=true"])
    with open(args.wiki, encoding="utf-8") as f:
        wiki = {w["id"]: w for w in map(json.loads, f)}

    config = IndexWriterConfig(make_analyzer())
    config.setOpenMode(IndexWriterConfig.OpenMode.CREATE)  # rebuild from scratch
    writer = IndexWriter(FSDirectory.open(Paths.get(args.index)), config)

    started = time.time()
    count = with_wiki = 0
    with open(args.records, encoding="utf-8") as f:
        for line in f:
            record = json.loads(line)
            w = wiki.get(record["id"])
            writer.addDocument(build_document(record, w))
            count += 1
            with_wiki += w is not None
            if args.limit and count >= args.limit:
                break
    writer.commit()
    writer.close()
    size = sum(os.path.getsize(os.path.join(d, n)) for d, _, ns in os.walk(args.index) for n in ns)
    print(f"indexed {count} documents ({with_wiki} with Wikipedia fields) in {time.time() - started:.1f}s, "
          f"index {size / 2**20:.1f} MiB -> {args.index}")


if __name__ == "__main__":
    main()
