# VINF – Mathematics Genealogy Project search

Search over MGP records (name, thesis, university, advisors) with a self-made inverted index and tf-idf ranking. Pure Python, no numpy.

## Setup

```
pip install -r requirements.txt     # tiktoken is optional; requests is only for the crawlers
```

## Use

```
python3 src/main.py                                   # read records, count tokens, build and save the index
python3 src/main.py --search "princeton university"   # search (add --idf classic|smooth|penalized, --top N, --mode and|or)
python3 src/main.py --compare                         # compare the three idf methods on 3 queries
```

### Searching only the name field

Prefix a query word with `name:` to match it only in the person's own name (not in the thesis, university or advisors):

```
python3 src/main.py --search "anderson"                    # anywhere: also finds students of an Anderson
python3 src/main.py --search "name:anderson"               # only people named Anderson
python3 src/main.py --search "name:ernest name:anderson"   # both words in the name (AND)
python3 src/main.py --search "name:higdon name:anderson" --mode or
python3 src/main.py --search "name:anderson iowa"          # name field + a plain word in any field
```

`name:` is case-insensitive, ignores diacritics, and every `name:` word has its own idf. Other fields (e.g. `university:`) are not searchable this way; they are treated as plain words.

Records come from `data/mgp_records.jsonl`; if that file is missing, the 5 000-record `data/sample_records.jsonl` is used. `--search` and `--compare` build the index first if it does not exist yet (`data/index.pkl`).

## Tests and other scripts

```
python3 -m unittest discover -s src/extractor/tests -v   # 13 extractor tests
python3 src/extractor/run_extractor.py                   # HTML pages -> data/mgp_records.jsonl (needs the crawled pages)
python3 src/crawler/mgp_crawler.py --start 1 --end 350000   # crawler (see --help; mactutor_crawler.py likewise)
```

## Spark (consultation 3): Wikipedia dump + join

Needs Java 17+ (`apt install openjdk-21-jre-headless`) and `pip install pyspark`.

```
python3 src/spark/mgp_extract.py                          # MGP HTML pages -> data/spark_out/mgp_records (JSONL parts), same records as run_extractor.py
python3 src/spark/wiki_join.py --dump data/wiki_en/enwiki-latest-pages-articles-multistream.xml.bz2 --out data/spark_out
```

`wiki_join.py` reads the Wikipedia dump in parallel, keeps scientists with a birth year, extracts name, years, categories and infobox fields with regexes, and joins them to the MGP records on first + last name (compatible middle initials, degree year 20-50 years after birth). The statistics are printed and the results are written as parquet to `--out`. Without `--dump` it uses the small Simple English dump in `data/wiki_simple/`; `--mgp` accepts the JSONL file or the directory written by `mgp_extract.py`.

The dumps come from https://dumps.wikimedia.org/ (`enwiki-latest-pages-articles-multistream.xml.bz2`, 27 GB; `simplewiki-...`, 0.4 GB). `mgp_records.jsonl` is rewritten by `run_extractor.py`, so do not run it just to see its options.

## Lucene (consultation 4)

PyLucene runs in a Docker image (`docker pull coady/pylucene`), the project folder is mounted as `/work`:

```
L="docker run --rm -v $PWD:/work -w /work coady/pylucene python"
python3 src/spark/export_join.py                           # Spark join (parquet) -> data/lucene/wiki_join.jsonl (needs Java + pyspark)
$L src/lucene/index_lucene.py                              # build data/lucene/index (342 008 documents, ~1 min)
$L src/lucene/search_lucene.py "david hilbert"             # words in any field (AND; --or for OR, --top N)
$L src/lucene/search_lucene.py "name:hilbert AND university:gottingen"   # field + Boolean
$L src/lucene/search_lucene.py 'thesis_title:"group theory"'             # phrase
$L src/lucene/search_lucene.py "name:hilbart~"             # fuzzy
$L src/lucene/search_lucene.py "topology" --year 1950-1955 # range on the degree year
$L src/lucene/search_lucene.py "prize" --wiki-only         # only people found on Wikipedia
python3 src/main.py --index data/lucene/old_index.pkl      # our own index, needed by the comparison
$L src/lucene/compare_indexes.py                           # own index vs Lucene on 6 queries
$L src/lucene/evaluate.py                                 # precision / recall: own index vs Lucene vs the mathgenealogy.org search form
```
