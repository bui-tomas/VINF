import unicodedata
import re
import math
import pickle
from collections import Counter

STOP_WORDS = {'a', 'an', 'the', 'and', 'or', 'but'}
STRING_FIELDS = {'name', 'university', 'thesis_title', 'msc_name', 'year'}
LIST_FIELDS = {'advisors'}
# Fields searchable as "field:term"; their tokens are also indexed as the terms "field:token"
SEARCHABLE_FIELDS = {'name'}

# idf_penalized: terms present in more than PENALTY_THRESHOLD of all documents
# keep only PENALTY_FACTOR of their (smoothed) idf
PENALTY_THRESHOLD = 0.5
PENALTY_FACTOR = 0.1


def normalize_str(value: str, remove_stop_words: bool = True, stop_words: set = None):
    """Turn a text into a list of index terms (used for both documents and queries)."""
    # Normalize to NFKD (Normalization Form Compatibility Decomposition)
    normalized = unicodedata.normalize('NFKD', value)

    # Convert to lowercase
    lowercased = normalized.lower()

    # Remove combining characters (diacritics)
    no_diacritic = ''.join(c for c in lowercased if not unicodedata.combining(c))

    # Tokenize: runs of letters and digits, everything else is a separator
    tokens = re.findall(r'[a-z0-9]+', no_diacritic)

    # Remove stop words from the list of tokens
    if remove_stop_words and stop_words is not None:
        tokens = [token for token in tokens if token not in stop_words]

    # Return the list of tokens
    return tokens


# 'id': self._extract_id(text),
# 'name': self._extract_name(text),
# 'degree': self._extract_degree(text),
# 'university': self._extract_university(text),
# 'year': self._extract_year(text),
# 'countries': self._extract_countries(text),
# 'thesis_title': self._extract_thesis_title(text),
# 'msc_code': msc_code,
# 'msc_name': msc_name,
# 'mathscinet_id': self._extract_mathscinet_id(text),
# 'biography_url': self._extract_biography_url(text),
# 'advisors': self._extract_advisors(text),
# 'students': self._extract_students(text),
# 'student_count': students_count,
# 'descendant_count': descendants_count,
#
# Example of one record (one line of data/mgp_records.jsonl, students shortened):
# {
#     'id': 100000,
#     'name': 'Carl Kingsford',
#     'degree': 'Ph.D.',
#     'university': 'Princeton University',
#     'year': 2005,
#     'countries': ['UnitedStates'],
#     'thesis_title': 'Computational Approaches to Problems in Protein Structure and Function',
#     'msc_code': '68',
#     'msc_name': 'Computer science',
#     'mathscinet_id': 733973,
#     'biography_url': None,
#     'advisors': [{'id': 95627, 'name': 'Mona Singh'}],
#     'students': [{'id': 173257, 'name': 'Marçais, Guillaume', 'school': 'University of Maryland College Park', 'year': 2011, 'descendants': 0}],
#     'student_count': 3,
#     'descendant_count': 5,
# }
# Missing values are None (e.g. thesis_title, university, year) and the lists can be empty.


class Indexer:
    def __init__(self):
        self.postings = {}
        self.doc_lengths = {}
        self.N = 0
        self.df = {}
        self.labels = {}  # doc_id -> readable label ("name (university)") for showing results
    
    def index(self, data, remove_stop_words: bool = True):
        """Build the index from an iterable of record dicts (a generator keeps memory low)."""
        docs = self._preprocess(data, remove_stop_words=remove_stop_words)
        self._build(docs)
    
    def search(self, query: str, idf: str = "classic", top: int = 10,
               mode: str = "and", remove_stop_words: bool = True) -> list[tuple[int, float]]:
        """Ranked search. Returns up to `top` (doc_id, score) pairs, best first.

        mode "and": only documents containing every query term.
        mode "or" : documents containing at least one query term (query terms that are
                    not in the index are ignored); here the idf decides much more.

        A query word written as "name:hilbert" only matches documents that have it in
        that field (see SEARCHABLE_FIELDS); it has its own df, hence its own idf.

        score(d) = sum over query terms t of (1 + log10(tf_t,d)) * idf(t)
        (a term that is not in d contributes 0)
        """
        if mode not in ("and", "or"):
            raise ValueError(f"unknown mode {mode!r}, choose 'and' or 'or'")
        idf_methods = {
            "classic": self.idf_classic,
            "smooth": self.idf_smooth,
            "penalized": self.idf_penalized,
        }
        if idf not in idf_methods:
            raise ValueError(f"unknown idf method {idf!r}, choose from {list(idf_methods)}")
        idf_fn = idf_methods[idf]

        # Same preprocessing as for documents; a repeated query word counts once
        tokens = list(dict.fromkeys(self._query_tokens(query, remove_stop_words)))
        if mode == "or":
            tokens = [token for token in tokens if token in self.postings]
        if not tokens or any(token not in self.postings for token in tokens):
            return []

        # term -> {doc_id: tf}, shortest postings list first (the answer can not be longer)
        tfs = {token: dict(self.postings[token]) for token in tokens}
        tokens.sort(key=lambda token: len(tfs[token]))

        if mode == "and":
            # keep only documents present in every postings list
            candidates = set(tfs[tokens[0]])
            for token in tokens[1:]:
                candidates &= tfs[token].keys()
        else:
            # union of all postings lists
            candidates = set().union(*tfs.values())

        idfs = {token: idf_fn(token) for token in tokens}
        scores = {}
        for doc_id in candidates:
            scores[doc_id] = sum((1 + math.log10(tfs[token][doc_id])) * idfs[token]
                                 for token in tokens if doc_id in tfs[token])

        ranked = sorted(scores.items(), key=lambda pair: (-pair[1], pair[0]))
        return ranked[:top]

    def label(self, doc_id: int) -> str:
        """Readable description of a document, e.g. 'Carl Kingsford (Princeton University)'."""
        return self.labels.get(doc_id, str(doc_id))
    
    def idf_classic(self, term: str) -> float:
        if term not in self.df:
            return 0.0
        return math.log10(self.N / self.df[term])
    
    def idf_smooth(self, term: str) -> float:
        if term not in self.df:
            return 0.0
        return math.log10(1 + self.N / self.df[term])

    def idf_penalized(self, term: str) -> float:
        """Smoothed idf, multiplied by PENALTY_FACTOR when the term is in too many documents."""
        if term not in self.df:
            return 0.0
        idf = math.log10(1 + self.N / self.df[term])
        if self.df[term] / self.N > PENALTY_THRESHOLD:
            idf *= PENALTY_FACTOR
        return idf

    def save(self, path: str):
        """Write the index to disk so it does not have to be rebuilt for every search."""
        with open(path, "wb") as f:
            pickle.dump({"postings": self.postings, "doc_lengths": self.doc_lengths,
                         "N": self.N, "df": self.df, "labels": self.labels}, f,
                        protocol=pickle.HIGHEST_PROTOCOL)

    @classmethod
    def load(cls, path: str) -> "Indexer":
        with open(path, "rb") as f:
            data = pickle.load(f)
        indexer = cls()
        indexer.postings = data["postings"]
        indexer.doc_lengths = data["doc_lengths"]
        indexer.N = data["N"]
        indexer.df = data["df"]
        indexer.labels = data["labels"]
        return indexer

    ## Private methods
    def _query_tokens(self, query: str, remove_stop_words: bool = True):
        """Normalize a query; "field:word" turns into the index term "field:word"."""
        tokens = []
        for word in query.split():
            field, sep, rest = word.partition(':')
            prefix = field.lower() + ':' if sep and field.lower() in SEARCHABLE_FIELDS else ''
            text = rest if prefix else word
            tokens.extend(prefix + t for t in normalize_str(
                text, remove_stop_words=remove_stop_words, stop_words=STOP_WORDS))
        return tokens

    def _preprocess(self, data, remove_stop_words: bool = True):
        """Generator: yields (doc_id, tokens, label, field_tokens) for every record, one at a time.

        field_tokens are the extra "field:token" terms for the searchable fields; they are
        only added to the postings and do not count into the document length.
        """
        for item in data:
            tokens = []
            field_tokens = []
            for key, value in item.items():
                if key == 'year':
                    if isinstance(value, int):
                        tokens.append(str(value))
                        continue
                if isinstance(value, str) and key in STRING_FIELDS:
                    temp = normalize_str(value, remove_stop_words=remove_stop_words, stop_words=STOP_WORDS)
                    tokens.extend(temp)
                    if key in SEARCHABLE_FIELDS:
                        field_tokens.extend(f"{key}:{t}" for t in temp)
                elif isinstance(value, list) and key in LIST_FIELDS:
                    for v in value:
                        for sub_key, sub_value in v.items():
                            if isinstance(sub_value, str):
                                temp = normalize_str(sub_value, remove_stop_words=remove_stop_words, stop_words=STOP_WORDS)
                                tokens.extend(temp)
            label = item.get('name') or str(item['id'])
            if item.get('university'):
                label += f" ({item['university']})"
            yield item['id'], tokens, label, field_tokens
    
    def _build(self, docs):
        # Calculate term frequencies for each document and build the postings list
        postings = {}
        doc_lengths = {}  # Store the length of each document
        df = {}  # Document frequency for each term

        labels = {}

        for doc_id, tokens, label, field_tokens in docs:
            labels[doc_id] = label
            counts = Counter(tokens)
            doc_lengths[doc_id] = sum(counts.values())
            counts.update(field_tokens)
            for term, tf in counts.items():
                if term not in postings:
                    postings[term] = []
                postings[term].append((doc_id, tf))
                if term not in df:
                    df[term] = 0
                df[term] += 1
        
        self.postings = postings
        self.doc_lengths = doc_lengths
        self.N = len(doc_lengths)
        self.df = df
        self.labels = labels


