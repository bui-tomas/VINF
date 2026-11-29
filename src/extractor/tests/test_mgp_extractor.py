"""Unit tests for MGPExtractor on 20 real MGP pages stored in tests/fixtures.

Run from the project root:
    python3 -m unittest discover -s src/extractor/tests -v
"""

import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))

from mgp_extractor import MGPExtractor

FIXTURES = os.path.join(HERE, "fixtures")


def load(mgp_id):
    with open(os.path.join(FIXTURES, f"{mgp_id}.html"), encoding="utf-8") as f:
        return f.read()


# Expected scalar fields per page (students are tested separately below).
# Each page was checked against its raw HTML.
EXPECTED = {
    # complete page: every field present
    100000: dict(name="Carl Kingsford", degree="Ph.D.", university="Princeton University", year=2005,
                 countries=["UnitedStates"],
                 thesis_title="Computational Approaches to Problems in Protein Structure and Function",
                 msc_code="68", msc_name="Computer science", mathscinet_id=733973, biography_url=None,
                 advisors=[{"id": 95627, "name": "Mona Singh"}], student_count=3, descendant_count=5),
    # biography link + many descendants, no MSC
    13374: dict(name="Kenkichi Iwasawa", degree="Dr. Sci.", university="University of Tokyo", year=1945,
                countries=["Japan"], msc_code=None, msc_name=None, mathscinet_id=92285,
                biography_url="https://mathshistory.st-andrews.ac.uk/Biographies/Iwasawa.html",
                advisors=[{"id": 45944, "name": "Shokichi Iyanaga"}], student_count=21, descendant_count=291),
    # HTML entities in the university name (&uuml;), no advisor ("Unknown"), no students
    27408: dict(name="Gernot Baur", degree="Ph.D.", university="Ludwig-Maximilians-Universität München",
                year=1997, advisors=[], student_count=0, descendant_count=0),
    # degree without year, thesis title missing, entity in degree (Th&egrave;se)
    66441: dict(name="Valérie Tardivel", degree="Thèse de doctorat",
                university="Université Pierre-et-Marie-Curie - Paris VI", year=None, thesis_title=None,
                msc_code="46", msc_name="Functional analysis"),
    # university and year missing
    101863: dict(name="J. P. Laugier", degree="Ph.D.", university=None, year=None, countries=[],
                 advisors=[{"id": 101848, "name": "P. R. Belleval"}]),
    # long student list
    104334: dict(name="Anton Nijholt", student_count=53, descendant_count=144, msc_code="68"),
    # full name differs from the <title> (middle name)
    105716: dict(name="Chia-Hung Vincent Chang", university="Harvard University", year=1995,
                 mathscinet_id=667941, msc_code=None,
                 advisors=[{"id": 105712, "name": "Howard Mason Georgi, III"}]),
    # two advisors
    121950: dict(name="Abraham Cornelis Couwenhoven", university="ETH Zürich", year=1918,
                 advisors=[{"id": 121491, "name": "Kurt Wiesinger"}, {"id": 9707, "name": "Ernst Meissner"}]),
    # no advisor, one student with 27 descendants of their own
    215971: dict(name="Max Farrand", advisors=[], student_count=1, descendant_count=28,
                 msc_code="01", msc_name="History and biography"),
    # two degree blocks on one page: the first one is returned, flags de-duplicated
    217623: dict(name="Georges Stamon", degree="Ph. D.", year=1974, countries=["France"],
                 mathscinet_id=297326, student_count=3, descendant_count=15),
    # student with no school
    220025: dict(name="Marius Durea", countries=["Romania"], mathscinet_id=729775,
                 student_count=1, descendant_count=1),
    # no students: sentence is "No students known."
    235921: dict(name="Christian Lindig", degree="Dr.-Ing.", year=1999, student_count=0, descendant_count=0,
                 mathscinet_id=None),
    # degree and year present, university missing, no flag
    251398: dict(name="Laurent L. Y. Njilla", degree="Ph.D.", university=None, year=2015, countries=[]),
    # degree missing
    251533: dict(name="N. Vergunst", degree=None, university="Universiteit Utrecht", year=2011,
                 advisors=[{"id": 73544, "name": "John-Jules Charles Meyer"},
                           {"id": 251534, "name": "Robbert Jan Beun"},
                           {"id": 248216, "name": "Rogier van Eijk"}]),
    # almost everything missing, but students are present
    264568: dict(name="Anne L. Porter", degree=None, university=None, year=None, countries=[],
                 thesis_title=None, msc_code=None, advisors=[], student_count=3, descendant_count=3),
    # four advisors, names with double spaces in the HTML
    268879: dict(name="Sandra Maria da Cunha Orfao", degree="Dr. rer. nat.", msc_code="92",
                 mathscinet_id=842954,
                 advisors=[{"id": 29333, "name": "Gerhard Jank"}, {"id": 268878, "name": "K. Mottaghy"},
                           {"id": 76886, "name": "Eva Zerz"}, {"id": 55002, "name": "Sebastian Walcher"}]),
    # ordinary page without students
    276260: dict(name="Esma Balkir", university="The University of Edinburgh", year=2021,
                 countries=["UnitedKingdom"], student_count=0),
    # no advisor, thesis title missing, no MSC
    281732: dict(name="Boris Andrievsky", university="Baltic State Technical University", year=1979,
                 thesis_title=None, msc_code=None, advisors=[], student_count=1),
    # entities in the thesis title (accents), MSC with a multi-word name
    341782: dict(name="Pierre Le Guern", degree="D.Sc.", university="Université de Genève", year=2004,
                 msc_code="86", msc_name="Geophysics"),
}


class TestRecords(unittest.TestCase):
    def setUp(self):
        self.extractor = MGPExtractor()

    def test_expected_fields(self):
        for mgp_id, expected in EXPECTED.items():
            record = self.extractor.extract(load(mgp_id))
            for field, value in expected.items():
                with self.subTest(page=mgp_id, field=field):
                    self.assertEqual(record[field], value)

    def test_id_matches_page(self):
        for mgp_id in EXPECTED:
            with self.subTest(page=mgp_id):
                self.assertEqual(self.extractor.extract(load(mgp_id))["id"], mgp_id)

    def test_nonexistent_id_returns_none(self):
        self.assertIsNone(self.extractor.extract(load(216066)))


class TestStudents(unittest.TestCase):
    def setUp(self):
        self.extractor = MGPExtractor()

    def test_student_rows(self):
        students = self.extractor._extract_students(load(100000))
        self.assertEqual(students, [
            {"id": 173257, "name": "Marçais, Guillaume", "school": "University of Maryland College Park",
             "year": 2011, "descendants": 0},
            {"id": 172182, "name": "Navlakha, Saket", "school": "University of Maryland College Park",
             "year": 2010, "descendants": 0},
            {"id": 172181, "name": "Patro, Robert", "school": "University of Maryland College Park",
             "year": 2012, "descendants": 2},
        ])

    def test_student_without_school(self):
        students = self.extractor._extract_students(load(220025))
        self.assertEqual(students, [
            {"id": 304507, "name": "Florea (Acsinte), Elena-Andreea", "school": None, "year": 2017,
             "descendants": 0}])

    def test_student_without_school_and_year(self):
        students = self.extractor._extract_students(load(101863))
        self.assertEqual(students, [
            {"id": 101862, "name": "Magnal, J.", "school": None, "year": None, "descendants": 0}])

    def test_student_descendants(self):
        students = self.extractor._extract_students(load(215971))
        self.assertEqual(students[0]["descendants"], 27)

    def test_no_students(self):
        self.assertEqual(self.extractor._extract_students(load(276260)), [])

    def test_row_count_matches_page_count(self):
        for mgp_id in (13374, 104334, 100000, 264568):
            record = self.extractor.extract(load(mgp_id))
            with self.subTest(page=mgp_id):
                self.assertEqual(len(record["students"]), record["student_count"])


class TestSmallPieces(unittest.TestCase):
    def setUp(self):
        self.extractor = MGPExtractor()

    def test_clean_collapses_whitespace_and_entities(self):
        self.assertEqual(self.extractor._clean("  Mona  Singh \n"), "Mona Singh")
        self.assertEqual(self.extractor._clean("Universit&eacute;"), "Université")

    def test_year_accepts_short_years(self):
        html = '<div style="line-height: 30px; x"><span style="a">Ph.D. <span style="b">Uni</span> 950</span></div>'
        self.assertEqual(self.extractor._extract_year(html), 950)

    def test_counts_singular(self):
        self.assertEqual(self.extractor._extract_counts("has 1 student and 1 descendant."), (1, 1))

    def test_counts_unknown(self):
        self.assertEqual(self.extractor._extract_counts("nothing here"), (None, None))


if __name__ == "__main__":
    unittest.main()
