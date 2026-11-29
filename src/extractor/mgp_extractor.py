import html
import re

class MGPExtractor:
    def __init__(self):
        pass
    
    def extract(self, text):
        """Return one record (dict) for an MGP page, or None for a non-existent ID."""
        if '<h2' not in text or 'does not exist in the database' in text[:300]:
            return None
        students_count, descendants_count = self._extract_counts(text)
        msc_code, msc_name = self._extract_msc(text)
        return {
            'id': self._extract_id(text),
            'name': self._extract_name(text),
            'degree': self._extract_degree(text),
            'university': self._extract_university(text),
            'year': self._extract_year(text),
            'countries': self._extract_countries(text),
            'thesis_title': self._extract_thesis_title(text),
            'msc_code': msc_code,
            'msc_name': msc_name,
            'mathscinet_id': self._extract_mathscinet_id(text),
            'biography_url': self._extract_biography_url(text),
            'advisors': self._extract_advisors(text),
            'students': self._extract_students(text),
            'student_count': students_count,
            'descendant_count': descendants_count,
        }

    def count_tokens(self, records, encoding_name='cl100k_base'):
        """Count tiktoken tokens in the text of extracted records (an iterable of record dicts).

        For every record all text values (name, university, thesis title, advisor and
        student names, ...) are joined with spaces; numbers and nulls are skipped.
        """
        import tiktoken  # imported here so the extractor works without tiktoken installed
        encoding = tiktoken.get_encoding(encoding_name)
        total = 0
        for record in records:
            text = ' '.join(self._texts(record))
            total += len(encoding.encode(text, disallowed_special=()))
        return total

    ## Private methods
    def _texts(self, value):
        """Yield every string found in a (nested) JSON value."""
        if isinstance(value, str):
            yield value
        elif isinstance(value, dict):
            for v in value.values():
                yield from self._texts(v)
        elif isinstance(value, list):
            for v in value:
                yield from self._texts(v)

    def _extract_id(self, text):
        """MGP id, taken from the 'update form' link at the bottom of the page."""
        match = re.search(r'submit-data\.php\?id=(\d+)&amp;edit=0', text)
        return int(match.group(1)) if match else None

    def _extract_name(self, text):
        match = re.search(r'<h2\b[^>]*>([\s\S]*?)<\/h2>', text)
        return (self._clean(match.group(1)) or None) if match else None

    def _extract_thesis_title(self, text):
        match = re.search(r'<span\b[^>]*\bid="thesisTitle">([\s\S]*?)<\/span>', text)
        return (self._clean(match.group(1)) or None) if match else None

    def _extract_msc(self, text):
        """Return (code, name) of the Mathematics Subject Classification, e.g. ('68', 'Computer science')."""
        match = re.search(
            r'Mathematics Subject Classification:\s*(\d+)\s*(?:&#8212;|—)?\s*([^<]*)', text)
        if not match:
            return None, None
        return match.group(1), self._clean(match.group(2)) or None

    def _extract_countries(self, text):
        """Countries from the flag images next to the degree (a page can list several)."""
        flags = re.findall(r'<img\b[^>]*\bsrc="img\/flags\/([^"]+?)\.gif"', text)
        return list(dict.fromkeys(flags))  # drop repeats, keep order

    def _extract_mathscinet_id(self, text):
        match = re.search(r'MRAuthorID\/(\d+)', text)
        return int(match.group(1)) if match else None

    def _extract_biography_url(self, text):
        """MacTutor biography URL, the join key to the MacTutor pages."""
        match = re.search(
            r'<a href="\s*(https?:\/\/mathshistory\.st-andrews\.ac\.uk\/[^"]+)"[^>]*>\s*Biography\s*<\/a>',
            text, re.I)
        return match.group(1).strip() if match else None

    def _degree_entry(self, text):
        """Return (degree, university, year) strings from the degree block; any part may be ''."""
        block = re.search(r'line-height: 30px[^>]*>([\s\S]*?)<\/div>', text)
        if not block:
            return '', '', ''
        match = re.search(
            r'<span\b[^>]*>\s*([^<]*?)\s*(?:<span\b[^>]*>([^<]*)<\/span>)?\s*(\d{1,4})?\s*<\/span>',
            block.group(1))
        if not match:
            return '', '', ''
        return tuple((g or '').strip() for g in match.groups())

    def _extract_degree(self, text):
        degree = self._degree_entry(text)[0]
        return html.unescape(degree) or None

    def _extract_university(self, text):
        university = self._degree_entry(text)[1]
        return html.unescape(university) or None

    def _extract_year(self, text):
        year = self._degree_entry(text)[2]
        return int(year) if year else None

    def _clean(self, value):
        """Unescape HTML entities and collapse runs of whitespace."""
        return re.sub(r'\s+', ' ', html.unescape(value)).strip()

    def _extract_advisors(self, text):
        """Return [{'id': int, 'name': str}]; empty if the advisor is 'Unknown'."""
        return [
            {'id': int(mgp_id), 'name': self._clean(name)}
            for mgp_id, name in re.findall(
                r'Advisor(?: \d+)?:\s*<a\b[^>]*\bhref="id\.php\?id=(\d+)"[^>]*>([\s\S]*?)<\/a>', text)
        ]

    def _extract_students(self, text):
        """Return [{'id', 'name', 'school', 'year', 'descendants'}] from the students table."""
        students = []
        for mgp_id, name, school, year, descendants in re.findall(
                r'<tr\b[^>]*>\s*<td>\s*<a\b[^>]*\bhref="id\.php\?id=(\d+)"[^>]*>([\s\S]*?)<\/a>\s*<\/td>'
                r'\s*<td\b[^>]*>([\s\S]*?)<\/td>\s*<td\b[^>]*>([\s\S]*?)<\/td>\s*<td\b[^>]*>([\s\S]*?)<\/td>',
                text):
            year = self._clean(year)
            descendants = self._clean(descendants)
            students.append({
                'id': int(mgp_id),
                'name': self._clean(name),
                'school': self._clean(school) or None,
                'year': int(year) if year.isdigit() else None,
                'descendants': int(descendants) if descendants.isdigit() else 0,  # empty cell = none
            })
        return students

    def _extract_counts(self, text):
        """Return (students, descendants) from 'has N students and M descendants'; (0, 0) if none known."""
        match = re.search(r'has (\d+) students? and (\d+) descendants?', text)
        if match:
            return int(match.group(1)), int(match.group(2))
        return (0, 0) if 'No students known' in text else (None, None)

    def _extract_student_count(self, text):
        return self._extract_counts(text)[0]

    def _extract_descendant_count(self, text):
        return self._extract_counts(text)[1]
