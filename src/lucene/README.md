# VINF – Lucene part (consultation 4)

PyLucene index and search over the Mathematics Genealogy Project records, plus an optional join with Wikipedia fields.
Runs in the Docker image `coady/pylucene` (PyLucene 10.0.0); the project folder is mounted as `/work`.

```
L="docker run --rm -v $PWD:/work -w /work coady/pylucene python"
$L src/lucene/index_lucene.py                       # build data/lucene/index from data/mgp_records.jsonl (+ data/lucene/wiki_join.jsonl)
$L src/lucene/search_lucene.py "david hilbert"      # words in any field (AND; --or, --top N)
$L src/lucene/search_lucene.py "name:hilbart~"      # fuzzy
$L src/lucene/search_lucene.py 'thesis_title:"group theory"'   # phrase
$L src/lucene/search_lucene.py "topology" --year 1950-1955     # range
$L src/lucene/compare_indexes.py                    # own tf-idf index vs Lucene (needs data/lucene/old_index.pkl)
```

- `index_lucene.py` – one Lucene document per MGP record; field list and reasons are in its docstring.
- `search_lucene.py` – multi-field query with field weights, Boolean/phrase/fuzzy syntax, year range and Wikipedia filter, BM25 ranking.
- `compare_indexes.py` – same queries on our own index and on Lucene, with times and top-10 overlap.

The input data (`mgp_records.jsonl`, `wiki_join.jsonl`) is not in this repository.
