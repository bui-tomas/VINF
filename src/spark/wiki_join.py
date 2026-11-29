#!/usr/bin/env python3
"""
Spark job: extract people from a Wikipedia XML dump with regexes and join them to the MGP records.

    python3 src/spark/wiki_join.py [--dump PATH] [--mgp PATH] [--out DIR] [--master local[4]]

Stage 1  read the (bz2) dump in parallel, one <page> per record, and extract with `re` only:
         title, birth/death year, categories and a few infobox attributes. Only pages about
         scientists (by category) that have a birth year are kept -> <out>/wiki_people (parquet)
Stage 2  join them to the MGP records on a name key (first + last name) and check the names and years:
         middle initials must not conflict, the MGP degree year must lie 20-50 years after the birth year -> <out>/joined (parquet)
Stage 3  print the statistics needed for the report.
"""

import argparse
import html
import os
import re
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "src"))

from pyspark.sql import SparkSession, functions as F, types as T
from indexer.indexer import normalize_str

DEFAULT_DUMP = os.path.join(ROOT, "data", "wiki_simple", "simplewiki-latest-pages-articles-multistream.xml.bz2")
DEFAULT_MGP = os.path.join(ROOT, "data", "mgp_records.jsonl")
DEFAULT_OUT = os.path.join(ROOT, "data", "spark_out")

NAME_SUFFIXES = {"jr", "sr", "ii", "iii", "iv"}

# A page is kept when one of its categories matches this (scientists, mathematicians, ...)
SCIENTIST_CATEGORY = re.compile(
    r"mathematician|statistician|physicist|computer scientist|logician|astronomer|"
    r"economist|chemist|engineer|cryptograph|philosopher|geometer|scientists?\b", re.I)

TITLE = re.compile(r"<title>([\s\S]*?)</title>")
NS = re.compile(r"<ns>(\d+)</ns>")
REDIRECT = re.compile(r"<redirect\b")
TEXT = re.compile(r"<text\b[^>]*>([\s\S]*?)</text>")
CATEGORY = re.compile(r"\[\[Category:([^\]|]+)")
BIRTH_CAT = re.compile(r"\[\[Category:(\d{3,4}) births")
DEATH_CAT = re.compile(r"\[\[Category:(\d{3,4}) deaths")
BIRTH_BOX = re.compile(r"\|\s*birth_date\s*=[^\n]*?(\d{4})")
DEATH_BOX = re.compile(r"\|\s*death_date\s*=[^\n]*?(\d{4})")
BIRTH_TPL = re.compile(r"\{\{\s*(?:birth date|birth-date|bda)[^}]*?(\d{4})", re.I)
# value of an infobox field: up to the next "| field" line or the closing "}}" (lists span several lines)
INFOBOX_FIELD = r"\|[ \t]*{}[ \t]*=([\s\S]*?)(?=\n[ \t]*\||\n[ \t]*\}}\}})"
FIELDS = {"nationality": "nationality", "known_for": "known_for", "awards": "awards",
          "doctoral_advisor": "doctoral_advisor", "alma_mater": "alma_mater", "fields": "fields",
          "citizenship": "citizenship"}  # citizenship only fills in a missing nationality
FIELD_RES = {col: re.compile(INFOBOX_FIELD.format(name), re.I) for col, name in FIELDS.items()}
LINK = re.compile(r"\[\[(?:[^\]|]*\|)?([^\]]*)\]\]")
MARKUP = re.compile(r"<[^>]+>|\{\{[^}]*\}\}|'{2,}")
# things that separate the items of a list value: <br>, bullets, {{plainlist|…}} and similar
LIST_BREAK = re.compile(r"<br\s*/?>|\*|\{\{\s*(?:plain ?list|ubl|unbulleted list|flatlist|hlist)\s*\|", re.I)
PAREN = re.compile(r"\s*\([^)]*\)\s*$")

PAGE_SCHEMA = T.StructType([
    T.StructField("title", T.StringType()),
    T.StructField("birth_year", T.IntegerType()),
    T.StructField("death_year", T.IntegerType()),
    T.StructField("categories", T.ArrayType(T.StringType())),
    T.StructField("nationality", T.StringType()),
    T.StructField("known_for", T.StringType()),
    T.StructField("awards", T.StringType()),
    T.StructField("doctoral_advisor", T.StringType()),
    T.StructField("alma_mater", T.StringType()),
    T.StructField("fields", T.StringType()),
])


def clean(value):
    """Wikitext value -> plain text ('[[a|b]]' -> 'b', templates and tags removed).

    A list value (items separated by <br>, bullets, line breaks) becomes 'item; item'.
    """
    value = LIST_BREAK.sub("\n", LINK.sub(r"\1", html.unescape(value)))
    value = MARKUP.sub("", value).replace("}}", "")
    items = [item.strip(" ,;") for item in value.split("\n")]
    return "; ".join(item for item in items if item) or None


def first_year(*matches):
    for m in matches:
        if m:
            return int(m.group(1))
    return None


def parse_page(chunk):
    """One '<page>…' chunk of the dump -> tuple matching PAGE_SCHEMA, or None if not a scientist's article."""
    title = TITLE.search(chunk)
    ns = NS.search(chunk)
    if not title or not ns or ns.group(1) != "0" or REDIRECT.search(chunk):
        return None
    text = TEXT.search(chunk)
    if not text:
        return None
    text = text.group(1)

    categories = CATEGORY.findall(text)
    if not any(SCIENTIST_CATEGORY.search(c) for c in categories):
        return None
    birth = first_year(BIRTH_BOX.search(text), BIRTH_TPL.search(text), BIRTH_CAT.search(text))
    if birth is None:
        return None
    death = first_year(DEATH_BOX.search(text), DEATH_CAT.search(text))

    values = {}
    for col in FIELDS:
        m = FIELD_RES[col].search(text)
        values[col] = clean(m.group(1)) if m else None
    nationality = values["nationality"] or values["citizenship"]
    return (title.group(1).strip(), birth, death, categories, nationality, values["known_for"],
            values["awards"], values["doctoral_advisor"], values["alma_mater"], values["fields"])


def name_tokens(name):
    return [t for t in normalize_str(PAREN.sub("", name or "")) if t not in NAME_SUFFIXES]


def name_key(name):
    """'Ernest Willard Anderson' / 'Ernest W. Anderson (mathematician)' -> 'ernest anderson'."""
    tokens = name_tokens(name)
    return f"{tokens[0]} {tokens[-1]}" if len(tokens) >= 2 else None


def advisor_agree(mgp_advisors, wiki_advisor):
    """True when the surname of an MGP advisor appears in the Wikipedia doctoral_advisor text."""
    if not mgp_advisors or not wiki_advisor:
        return None
    wiki_words = set(normalize_str(wiki_advisor))
    surnames = [t[-1] for t in (name_tokens(a) for a in mgp_advisors.split("; ")) if t]
    return any(surname in wiki_words for surname in surnames)


def middle_initial(name):
    """Initial of the first middle name, '' if there is none: 'Ernest Willard Anderson' -> 'w'."""
    tokens = name_tokens(name)
    return tokens[1][0] if len(tokens) >= 3 else ""


def read_dump(spark, path):
    """The dump as an RDD of '<page>…' strings; bz2 is splittable, so the read is parallel."""
    rdd = spark.sparkContext.newAPIHadoopFile(
        path,
        "org.apache.hadoop.mapreduce.lib.input.TextInputFormat",
        "org.apache.hadoop.io.LongWritable", "org.apache.hadoop.io.Text",
        conf={"textinputformat.record.delimiter": "</page>"})
    return rdd.map(lambda kv: kv[1])


def main():
    parser = argparse.ArgumentParser(description="Wikipedia dump (Spark) + join with MGP")
    parser.add_argument("--dump", default=DEFAULT_DUMP)
    parser.add_argument("--mgp", default=DEFAULT_MGP)
    parser.add_argument("--out", default=DEFAULT_OUT)
    parser.add_argument("--master", default="local[5]")
    parser.add_argument("--memory", default="8g")
    args = parser.parse_args()

    # the Python workers are started by Spark and need to import the indexer's normalize_str
    os.environ["PYTHONPATH"] = os.path.join(ROOT, "src")
    os.environ["PYSPARK_PYTHON"] = sys.executable
    spark = (SparkSession.builder.master(args.master).appName("vinf-wiki-join")
             .config("spark.driver.memory", args.memory)
             .config("spark.sql.shuffle.partitions", "16")
             .config("spark.ui.showConsoleProgress", "false")
             .getOrCreate())
    spark.sparkContext.setLogLevel("ERROR")
    key_udf = F.udf(name_key, T.StringType())
    mid_udf = F.udf(middle_initial, T.StringType())
    agree_udf = F.udf(advisor_agree, T.BooleanType())

    # Stage 1: dump -> people
    people_path = os.path.join(args.out, "wiki_people")
    pages = read_dump(spark, args.dump)
    people = spark.createDataFrame(pages.map(parse_page).filter(lambda r: r is not None), PAGE_SCHEMA)
    people.write.mode("overwrite").parquet(people_path)
    people = spark.read.parquet(people_path).withColumn("key", key_udf("title")).withColumn("mid", mid_udf("title"))
    people.cache()
    n_people = people.count()

    # Stage 2: join on the name key, check the years
    mgp = (spark.read.json(args.mgp)
           .select("id", "name", "year", "university", "thesis_title",
                   F.expr("concat_ws('; ', transform(advisors, a -> a.name))").alias("mgp_advisors"))
           .withColumn("key", key_udf("name")).withColumn("mid", mid_udf("name")))
    n_mgp = mgp.count()
    joined = (mgp.join(people.select("key", F.col("mid").alias("wiki_mid"), F.col("title").alias("wiki_title"), "birth_year", "death_year",
                                     "nationality", "known_for", "awards", "doctoral_advisor", "alma_mater", "fields"),
                       "key")
              .filter((F.col("mid") == "") | (F.col("wiki_mid") == "") | (F.col("mid") == F.col("wiki_mid")))
              .withColumn("year_ok", F.col("year").isNotNull() & F.col("birth_year").isNotNull() &
                          F.col("year").between(F.col("birth_year") + 20, F.col("birth_year") + 50)))
    joined.write.mode("overwrite").parquet(os.path.join(args.out, "joined"))
    joined = spark.read.parquet(os.path.join(args.out, "joined")).cache()

    # Stage 3: statistics
    good = joined.filter("year_ok")
    unique_wiki = lambda df: df.select("wiki_title").distinct().count()
    print("=" * 60)
    print(f"dump                          : {args.dump}")
    print(f"wiki pages kept (scientists)  : {n_people}")
    print(f"MGP records                   : {n_mgp}")
    print(f"join rows (name key only)     : {joined.count()}")
    print(f"  unique wiki pages           : {unique_wiki(joined)}")
    print(f"  unique MGP records          : {joined.select('id').distinct().count()}")
    print(f"join rows (name key + years)  : {good.count()}")
    print(f"  unique wiki pages           : {unique_wiki(good)}")
    print(f"  unique MGP records          : {good.select('id').distinct().count()}")
    for col in ("nationality", "known_for", "awards", "doctoral_advisor", "alma_mater", "fields"):
        print(f"  wiki pages with {col:<16}: {people.filter(F.col(col).isNotNull()).count()}")
    # precision proxy: do the MGP advisor and the Wikipedia doctoral_advisor agree?
    both = good.withColumn("agree", agree_udf("mgp_advisors", "doctoral_advisor")).filter(F.col("agree").isNotNull())
    n_both, n_agree = both.count(), both.filter("agree").count()
    print(f"rows with an advisor on both sides : {n_both}, advisor surname agrees: {n_agree} ({n_agree / max(n_both, 1):.1%})")
    print(f"  name+year rows without advisor to compare: {good.count() - n_both}")
    sample = good.orderBy(F.rand(42)).limit(60).select(
        "id", "name", "year", "university", "mgp_advisors", "wiki_title", "birth_year", "doctoral_advisor", "alma_mater")
    with open(os.path.join(args.out, "sample_check.jsonl"), "w", encoding="utf-8") as f:
        f.write("\n".join(sample.toJSON().collect()))
    print("sample of the year-checked join:")
    good.select("name", "year", "wiki_title", "birth_year", "nationality", "doctoral_advisor").show(10, truncate=40)
    spark.stop()


if __name__ == "__main__":
    main()
