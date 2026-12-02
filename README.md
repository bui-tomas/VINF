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

## Quick start (from the ZIP or a clone)

Everything is run from the project root.

**Starting from a GitHub clone:** the clone only has the code and a 5 000-record sample. To get the full data and the finished Lucene index, unzip `vinf-odovzdanie2-with-data.zip` in an empty folder (`unzip vinf-odovzdanie2-with-data.zip -d full`, or `python3 -m zipfile -e vinf-odovzdanie2-with-data.zip full`) and work from `full/vinf/`. That folder has the code, `data/mgp_records.jsonl`, `data/lucene/wiki_join.jsonl` and `data/lucene/index`.

**1. Own index (pure Python, builds itself on first use):**

```
python3 src/main.py                                    # build the index (about 45 s) and save data/index.pkl
python3 src/main.py --search "princeton university"    # search it (builds the index first if it is missing)
python3 src/main.py --search "name:hilbert name:david" # name field only
python3 src/main.py --search "equations of state" --idf penalized --top 5   # idf method: classic, smooth, penalized
python3 src/main.py --compare                          # compare the 3 idf methods on 3 queries
```

It reads `data/mgp_records.jsonl`; if that file is missing it uses `data/sample_records.jsonl` (5 000 records).

**2. Lucene index (needs Docker; it is NOT built automatically):**

```
docker pull coady/pylucene
L="docker run --rm -v $PWD:/work -w /work coady/pylucene python"
$L src/lucene/index_lucene.py                          # build data/lucene/index (about 1 min, 35 MiB)
$L src/lucene/search_lucene.py "david hilbert" --top 5
```

`index_lucene.py` needs two input files, and stops with `FileNotFoundError` if either is missing:

| File | Where it comes from |
|---|---|
| `data/mgp_records.jsonl` | the 342 008 records: in `vinf-odovzdanie2-with-data.zip`, or from the crawler and `src/extractor/run_extractor.py` |
| `data/lucene/wiki_join.jsonl` | the Wikipedia fields: in the same ZIP, or from `python3 src/spark/export_join.py` (needs the Spark join output) |

The finished index (`data/lucene/index`) is already inside `vinf-odovzdanie2-with-data.zip`, so there it can be searched without building anything. The small ZIP and a plain GitHub clone only contain the 5 000-record sample, so they cannot build the full Lucene index.

**3. Comparison and evaluation (after steps 1 and 2):**

```
python3 src/main.py --index data/lucene/old_index.pkl   # save our own index where the comparison expects it (needed once, about 45 s)
$L src/lucene/compare_indexes.py                        # own index vs Lucene, side by side
$L src/lucene/evaluate.py                               # precision, recall, NDCG, MRR and the live mathgenealogy.org search form
```

**4. Tests:**

```
python3 -m unittest discover -s src/extractor/tests -v
```

## What is in the ZIPs

- `vinf-odovzdanie2.zip` (0.6 MB): code, README, `requirements.txt` and the 5 000-record sample.
- `vinf-odovzdanie2-with-data.zip` (61 MB): the same plus `data/mgp_records.jsonl`, `data/lucene/wiki_join.jsonl`, the finished `data/lucene/index`, `data/mgp_stats.json` and the saved evaluation output.
- Not included (too large): the crawled HTML pages (4.1 GB), the Wikipedia dump (26 GB), the Spark output and `data/index.pkl`. They are recreated by the crawler, the Spark scripts and `python3 src/main.py`.
