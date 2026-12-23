"""
Reading Bibles from the files publishers and Bible sites give out, and keeping them (no OpenLP code, easy to test).

``read(name, data)`` works out the format by looking inside the file and returns one plain dictionary whatever it was:

    {'name': 'World English Bible', 'copyright': '', 'format': 'USFM', 'skipped': ['Glossary'],
     'books': [{'id': 43, 'name': 'John', 'chapters': {3: {16: 'For God so loved...'}}}]}

Book numbers are the usual ones: 1-39 Old Testament, 40-66 New, 67-84 the other books, the same as in OpenLP.
Formats: OSIS, Zefania, OpenSong, USFX, USFM (one file, or a zip with a file for each book), verse-per-line (text or
XML), and a Bible copied from another OpenLP (.sqlite). Any of them may be inside a zip.

``write(bible, path, ...)`` saves it as a small SQLite database, laid out as OpenLP's own Bibles are, so OpenLP can
read it today and Abundant Life Live can keep reading it by itself later.
"""
import io
import re
import sqlite3
import tempfile
import zipfile
from pathlib import Path
from xml.etree import ElementTree

MAX_BYTES = 150 * 1024 * 1024  # unpacked; the largest real ones are about 40 MB
NOT_A_BIBLE = 'This doesn\'t look like a Bible file ALLive can read. It reads OSIS, Zefania, OpenSong, USFX, USFM, ' \
            'verse-per-line and OpenLP (.sqlite) Bibles, also inside a zip.'

# number: name, then every short name in use (OSIS, USFM, verse-per-line), and other full names
_BOOKS = """
1 Genesis|gen
2 Exodus|exod exo
3 Leviticus|lev
4 Numbers|num
5 Deuteronomy|deut deu
6 Joshua|josh jos
7 Judges|judg jdg
8 Ruth|ruth rut
9 1 Samuel|1sam 1sa
10 2 Samuel|2sam 2sa
11 1 Kings|1kgs 1ki
12 2 Kings|2kgs 2ki
13 1 Chronicles|1chr 1ch
14 2 Chronicles|2chr 2ch
15 Ezra|ezra ezr esra
16 Nehemiah|neh
17 Esther|esth est
18 Job|job
19 Psalms|ps psa psalm
20 Proverbs|prov pro proverb
21 Ecclesiastes|eccl ecc qoheleth
22 Song of Solomon|song sng sol songofsongs canticles canticleofcanticles
23 Isaiah|isa
24 Jeremiah|jer
25 Lamentations|lam lamentationsofjeremiah
26 Ezekiel|ezek ezk eze
27 Daniel|dan
28 Hosea|hos
29 Joel|joel jol joe
30 Amos|amos amo
31 Obadiah|obad oba
32 Jonah|jonah jon
33 Micah|mic
34 Nahum|nah nam
35 Habakkuk|hab
36 Zephaniah|zeph zep
37 Haggai|hag
38 Zechariah|zech zec
39 Malachi|mal
40 Matthew|matt mat
41 Mark|mark mrk mar
42 Luke|luke luk
43 John|john jhn joh
44 Acts|acts act actsoftheapostles
45 Romans|rom
46 1 Corinthians|1cor 1co
47 2 Corinthians|2cor 2co
48 Galatians|gal
49 Ephesians|eph
50 Philippians|phil php phi
51 Colossians|col
52 1 Thessalonians|1thess 1th
53 2 Thessalonians|2thess 2th
54 1 Timothy|1tim 1ti
55 2 Timothy|2tim 2ti
56 Titus|titus tit
57 Philemon|phlm phm
58 Hebrews|heb
59 James|jas jam
60 1 Peter|1pet 1pe
61 2 Peter|2pet 2pe
62 1 John|1john 1jn 1jo
63 2 John|2john 2jn 2jo
64 3 John|3john 3jn 3jo
65 Jude|jude jud
66 Revelation|rev revelationofjohn revelationofjesuschrist revelations apocalypse
67 Judith|jdt
68 Wisdom|wis wisdomofsolomon
69 Tobit|tob
70 Sirach|sir ecclesiasticus
71 Baruch|bar
72 1 Maccabees|1macc 1ma
73 2 Maccabees|2macc 2ma
74 3 Maccabees|3macc 3ma
75 4 Maccabees|4macc 4ma
76 Rest of Daniel|adddan dag
77 Rest of Esther|addesth esg
78 Prayer of Manasses|prman man prayerofmanasseh
79 Letter of Jeremiah|epjer letjer lje
80 Prayer of Azariah|praza s3y
81 Susanna|sus
82 Bel|bel belandthedragon
83 1 Esdras|1esdr 1es
84 2 Esdras|2esdr 2es
"""
NAMES, _IDS = {}, {}
_ORDER = {'first': '1', '1st': '1', 'i': '1', 'second': '2', '2nd': '2', 'ii': '2', 'third': '3', '3rd': '3',
          'iii': '3'}


def _squash(text):
    return re.sub(r'[\W_]', '', str(text or '').lower())


for _line in _BOOKS.strip().splitlines():
    _number, _rest = _line.split(' ', 1)
    _name, _short = _rest.split('|')
    NAMES[int(_number)] = _name
    for _key in [_squash(_name)] + _short.split():
        _IDS[_key] = int(_number)


def book_id(text):
    """'1 Cor', 'I Corinthians', 'First Corinthians', '1CO' or 'The Book of Genesis' -> the book's number, or None."""
    text = ' '.join(str(text or '').lower().replace('.', ' ').split())
    text = re.sub(r'^(the )?(first|second|third|1st|2nd|3rd|iii|ii|i)\b ?', lambda m: _ORDER[m.group(2)] + ' ', text)
    found = _IDS.get(_squash(text))
    if found is None:
        plain = re.sub(r'^([123] )?(the )?(book|gospel|letter|epistle)( of paul)?( of| according to| to)'
                       r'( the| st| saint)?\b', r'\1', text)
        found = _IDS.get(_squash(plain))
    return found


# ----- gathering what a file holds ------------------------------------------------------------------------------------

class _Gather:
    """Verses in the order they come, whatever the format."""

    def __init__(self):
        self.books, self.now, self.name, self.copyright = [], None, '', ''

    def book(self, key, name=''):
        """key: whatever the file calls it; name: what people should see (else the English name)."""
        self.now = {'key': str(key or ''), 'name': ' '.join(str(name or '').split()), 'chapters': {}}
        self.books.append(self.now)

    def add(self, chapter, verse, text):
        chapter, verse = _number_of(chapter), _number_of(verse)
        if self.now is None or not chapter or not verse:
            return  # verse 0 is a psalm's title
        text = _tidy(text)
        if not text:
            return
        verses = self.now['chapters'].setdefault(chapter, {})
        verses[verse] = f'{verses[verse]} {text}' if verse in verses else text  # 16a and 16b


def _number_of(value):
    """16, '16', '16-17' (kept at 16), '16b' -> 16. None if there is no number."""
    found = re.match(r'\s*(\d{1,3})', str(value if value is not None else ''))
    return int(found.group(1)) if found else None


def _tidy(text):
    text = ' '.join(str(text or '').replace('\u00b6', ' ').split())  # the KJV's paragraph marks
    return re.sub(r'(?<=\w) +([,.;:!?\u201d\u2019])(?=\s|$)', r'\1', text)


def _finish(gathered, kind):
    """The books numbered. Ones that aren't Bible books (a glossary, a preface) are named in 'skipped'."""
    filled = [b for b in gathered.books if b['chapters']]
    if not filled:
        raise ValueError('There are no verses in this file.')
    ids = [int(b['key']) if b['key'].isdigit() and int(b['key']) in NAMES else book_id(b['key']) or book_id(b['name'])
           for b in filled]
    # Names in Khmer (or any language not known here): a whole Bible or Testament is in the usual order
    start = {66: 1, 39: 1, 27: 40}.get(len(filled))
    if start and None in ids and all(i is None or i == start + n for n, i in enumerate(ids)):
        ids = list(range(start, start + len(filled)))
    books, skipped = {}, []
    for number, book in zip(ids, filled):
        shown = book['name'] or book['key']
        if number is None:
            skipped.append(shown)
            continue
        name = book['name'] if book['name'] and _squash(book['name']) not in _IDS else ''
        if not name and not shown.isdigit() and book_id(shown) is None:
            name = shown
        entry = books.setdefault(number, {'id': number, 'name': (name or NAMES[number])[:50], 'chapters': {}})
        for chapter, verses in book['chapters'].items():
            entry['chapters'].setdefault(chapter, {}).update(verses)
    if not books:
        raise ValueError('The names of the books in this file aren\'t known here: ' + ', '.join(skipped[:5]) + '.')
    return {'name': _tidy(gathered.name)[:120], 'copyright': _tidy(gathered.copyright)[:250], 'format': kind,
            'skipped': skipped, 'books': [books[n] for n in sorted(books)]}


# ----- XML formats --------------------------------------------------------------------------------------------------

def _tag(node):
    return node.tag.rsplit('}', 1)[-1].lower() if isinstance(node.tag, str) else ''


def _words(node, skip=()):
    """All the words inside an element, leaving out notes and the like."""
    parts = [node.text or '']
    for child in node:
        tag = _tag(child)
        if tag == 'br':
            parts.append(' ')
        elif tag and tag not in skip:
            parts.append(_words(child, skip))
        parts.append(child.tail or '')
    return ''.join(parts)


def _first(root, *tags):
    for node in root.iter():
        if _tag(node) in tags:
            words = _tidy(_words(node))
            if words:
                return words
    return ''


def _read_xml(data):
    if b'<!ENTITY' in data[:200000]:
        raise ValueError('This file has parts ALLive won\'t open (XML entities).')
    try:
        root = ElementTree.fromstring(data)
    except (ElementTree.ParseError, LookupError, ValueError) as error:
        raise ValueError(f'The file is damaged or not complete ({error}).')
    tag = _tag(root)
    reader = {'osis': _osis, 'xmlbible': _zefania, 'x': _zefania, 'bible': _opensong, 'usfx': _usfx,
              'versefile': _verse_file}.get(tag)
    if reader is None:
        raise ValueError(NOT_A_BIBLE)
    return reader(root)


_OSIS_SKIP = {'note', 'title', 'rdg', 'rdggroup', 'figure', 'catchword', 'index', 'header', 'abbr'}
_OSIS_BLOCKS = {'p', 'l', 'lg', 'lb', 'div', 'item', 'row', 'cell', 'q', 'closer', 'salute', 'signed'}


def _osis(root):
    found = _Gather()
    for work in root.iter():
        if _tag(work) == 'work':
            found.name = found.name or _first(work, 'title')
            found.copyright = found.copyright or _first(work, 'rights')
    state = {'at': None, 'text': []}

    def close():
        if state['at']:
            found.add(state['at'][0], state['at'][1], ''.join(state['text']))
        state.update(at=None, text=[])

    def say(text):
        if state['at'] and text:
            state['text'].append(text)

    def walk(node):
        for child in node:
            tag = _tag(child)
            if tag == 'div' and child.get('type') == 'book':
                close()
                found.book(child.get('osisID'))
                walk(child)
                close()
            elif tag == 'verse':
                where = (child.get('osisID') or child.get('sID') or '').split(' ')[0].split('!')[0].split('.')
                container = len(child) or (child.text or '').strip()
                close()
                if not child.get('eID') or child.get('sID'):
                    state['at'] = (where[1], where[2]) if len(where) > 2 else None
                    if container:
                        say(child.text)
                        walk(child)
                        close()
            elif tag and tag not in _OSIS_SKIP:
                if tag in _OSIS_BLOCKS:
                    say(' ')
                say(child.text)
                walk(child)
                if tag in _OSIS_BLOCKS and tag != 'q':
                    say(' ')
            say(child.tail)
    walk(root)
    close()
    return _finish(found, 'OSIS')


_USFX_SKIP = {'f', 'x', 'fe', 'ef', 'ex', 'id', 'ide', 'h', 'toc', 'rem', 's', 'd', 'r', 'cl', 'cp', 'cd', 'sr', 'mr',
              'mt', 'ms', 'sp', 'fig', 'rq', 'ca', 'va', 'vp', 'qa', 'periph', 'generated', 'languagecode'}


def _usfx(root):
    found = _Gather()
    state = {'chapter': None, 'verse': None, 'text': []}

    def close():
        if state['verse']:
            found.add(state['chapter'], state['verse'], ''.join(state['text']))
        state.update(verse=None, text=[])

    def say(text):
        if state['verse'] and text:
            state['text'].append(text)

    def walk(node):
        for child in node:
            tag = _tag(child)
            if tag == 'c':
                close()
                state['chapter'] = child.get('id')
            elif tag == 'v':
                close()
                state['verse'] = child.get('id')
            elif tag == 've':
                close()
            elif tag and (tag not in _USFX_SKIP or tag in ('d', 's') and any(_tag(n) == 'v' for n in child.iter())):
                heading = tag == 'p' and re.match(r's\d?$|m?[srt]\d?$|d$|cl$|ip', child.get('sfm') or '')
                if not heading:
                    if tag in ('p', 'q', 'b', 'table', 'tr', 'tc', 'th'):
                        say(' ')
                    say(child.text)
                    walk(child)
            say(child.tail)
    for book in root:
        if _tag(book) == 'book':
            close()
            state['chapter'] = None
            found.book(book.get('id'), next((_words(n) for n in book if _tag(n) == 'h'), ''))
            walk(book)
            close()
    return _finish(found, 'USFX')


def _zefania(root):
    found = _Gather()
    found.name = root.get('biblename') or ''
    for info in root:
        if _tag(info) == 'information':
            found.name = _first(info, 'title') or found.name
            found.copyright = _first(info, 'rights')
    for book in root.iter():
        if _tag(book) not in ('biblebook', 'b'):
            continue
        found.book(book.get('bnumber') or book.get('n') or book.get('bname') or book.get('bsname'), book.get('bname'))
        for chapter in book:
            if _tag(chapter) in ('chapter', 'c'):
                for verse in chapter:
                    if _tag(verse) in ('vers', 'v'):
                        found.add(chapter.get('cnumber') or chapter.get('n'), verse.get('vnumber') or verse.get('n'),
                                  _words(verse, ('note', 'xref', 'remark', 'caption', 'media')))
    return _finish(found, 'Zefania')


def _opensong(root):
    found = _Gather()
    found.name = root.get('n') or root.get('name') or root.get('translation') or ''
    found.copyright = root.get('copyright') or ''
    for book in (n for n in root if _tag(n) in ('b', 'book')):
        name = book.get('n') or book.get('name') or book.get('number')
        found.book(name, '' if str(name).isdigit() else name)
        chapter_number = 0
        for chapter in (n for n in book if _tag(n) in ('c', 'chapter')):
            given = (chapter.get('n') or chapter.get('number') or '').split()
            chapter_number = _number_of(given[-1]) if given and _number_of(given[-1]) else chapter_number + 1
            verse_number = 0
            for verse in (n for n in chapter if _tag(n) in ('v', 'verse')):
                verse_number = _number_of(verse.get('n') or verse.get('number')) or verse_number + 1
                found.add(chapter_number, verse_number, _words(verse, ('note',)))
    return _finish(found, 'OpenSong')


def _verse_file(root):
    found, book = _Gather(), None
    for verse in root:
        if _tag(verse) == 'v':
            if verse.get('b') != book:
                book = verse.get('b')
                found.book(book)
            found.add(verse.get('c'), verse.get('v'), _words(verse))
    return _finish(found, 'Verse per line')


# ----- text formats ---------------------------------------------------------------------------------------------------

_MARKER = re.compile(r'\\(\+?[a-z][a-z0-9-]*)(?:(\*)|[ \t]?)', re.I)
_NOTES = {'f', 'fe', 'ef', 'x', 'ex', 'fig', 'rq', 'ca', 'va', 'vp', 'cat', 'jmp'}  # \f ... \f*: not the Bible's words
_TEXT = re.compile(r'(p[a-z]?|m|mi|nb|b|q[rcmd]?|qm|li|lim|lh|lf|pi|ph|pm[ocr]?|po|cls|t[rhc][cr]?|k1|k2|lit)'
                   r'\d*(-\d+)?$')
_CHARACTERS = {'add', 'bk', 'dc', 'k', 'nd', 'ord', 'pn', 'png', 'addpn', 'qt', 'sig', 'sls', 'tl', 'wj', 'em', 'bd',
               'it', 'bdit', 'no', 'sc', 'sup', 'w', 'wg', 'wh', 'wa', 'rb', 'pro', 'qs', 'qac', 'lik', 'litl', 'liv'}


def _usfm(texts):
    """One or more USFM files, each one book (or several, each starting with \\id)."""
    found = _Gather()
    for text in texts:
        text = re.sub(r'\\z[\w-]*[^\\]*\\\*', '', text)  # milestones: \zaln-s |...\*
        text = re.sub(r'\\(?:qt|ts)\d*-[se][^\\]*\\\*', '', text)
        text = re.sub(r'\|[^\\|]*(?=\\\+?[a-z]+\d?\*)', '', text)  # \w word|strong="H1"\w*
        text = re.sub(r'//|~', ' ', text)
        chapter = verse = note = None
        reading, words = False, []

        def close():
            if verse and words:
                found.add(chapter, verse, ''.join(words))
            words.clear()
        pieces = _MARKER.split(text)
        for marker, end, after in zip(pieces[1::3], pieces[2::3], pieces[3::3]):
            name = marker.lstrip('+').lower()
            if note:
                if end and name == note:
                    note = None
                    if reading and verse:
                        words.append(after)
                continue
            if end:
                if reading and verse:
                    words.append(after)
            elif name in _NOTES:
                note = name
            elif name == 'id':
                close()
                chapter = verse = None
                found.book(after.split()[0] if after.split() else '')
            elif name in ('h', 'h1') and found.now and not found.now['name']:
                found.now['name'] = _tidy(after)
            elif name == 'c':
                close()
                chapter, verse, reading = _number_of(after), None, True
            elif name == 'v':
                close()
                given = after.split(None, 1)
                verse, reading = (given[0] if given else None), True
                words.append(given[1] if len(given) > 1 else '')
            elif _TEXT.match(name):
                reading = True
                if verse:
                    words.append(' ' + after)
            elif re.sub(r'\d+$', '', name) in _CHARACTERS:
                if reading and verse:
                    words.append(after)
            else:
                reading = False  # a heading, a psalm's title, an introduction: up to the next paragraph or verse
        close()
    return _finish(found, 'USFM')


_LINE = re.compile(r'^\ufeff?\s*(.{1,40}?)\s+(\d{1,3})[:.](\d{1,3})[a-z]?(?:-\d+)?[\s|]+(.+)$')


def _lines(text):
    found, book, bad = _Gather(), None, 0
    lines = [line for line in text.splitlines() if line.strip()]
    for line in lines:
        match = _LINE.match(line)
        if not match:
            bad += 1
            continue
        if match.group(1) != book:
            book = match.group(1)
            found.book(book, '' if book_id(book) else book)
        found.add(match.group(2), match.group(3), match.group(4))
    if bad > max(20, len(lines) // 20):  # a few lines about the file are fine
        raise ValueError(NOT_A_BIBLE)
    return _finish(found, 'Verse per line')


def _decode(data):
    for start, name in ((b'\xef\xbb\xbf', 'utf-8-sig'), (b'\xff\xfe', 'utf-16'), (b'\xfe\xff', 'utf-16')):
        if data.startswith(start):
            return data.decode(name, 'replace')
    try:
        return data.decode('utf-8')
    except UnicodeDecodeError:
        return data.decode('cp1252', 'replace')


# ----- a Bible from another OpenLP ------------------------------------------------------------------------------------

def _database(data):
    with tempfile.TemporaryDirectory(prefix='sunday-prep-bible-') as folder:
        path = Path(folder) / 'bible.sqlite'
        path.write_bytes(data)
        db = sqlite3.connect(str(path))
        try:
            meta = dict(db.execute('SELECT key, value FROM metadata'))
            if meta.get('download_source'):
                raise ValueError('This Bible isn\'t complete: OpenLP reads it from the internet a chapter at a time.')
            found = _Gather()
            found.name, found.copyright = meta.get('name') or '', meta.get('copyright') or ''
            for key, number, name in list(db.execute('SELECT id, book_reference_id, name FROM book ORDER BY id')):
                found.book(number, name)
                for row in db.execute('SELECT chapter, verse, text FROM verse WHERE book_id = ? ORDER BY id', (key,)):
                    found.add(*row)
        except sqlite3.Error:
            raise ValueError('This database isn\'t one of OpenLP\'s Bibles.')
        finally:
            db.close()
    return _finish(found, 'OpenLP')


# ----- any file -------------------------------------------------------------------------------------------------------

def read(name, data):
    """The Bible in this file. ValueError says, in plain words, why there isn't one."""
    if data[:4] == b'PK\x03\x04':
        return _zip(data)
    if data[:15] == b'SQLite format 3':
        return _database(data)
    start = data[:4000].lstrip(b'\xef\xbb\xbf \t\r\n')
    if start.startswith((b'<?xml', b'<')) or data[:2] in (b'\xff\xfe', b'\xfe\xff') and '<' in _decode(data[:200])[:5]:
        return _read_xml(data)
    text = _decode(data)
    if re.search(r'^\s*\\id\s', text[:4000].lstrip('\ufeff'), re.M):
        return _usfm([text])
    return _lines(text)


def _zip(data):
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            files = [f for f in archive.infolist() if not f.is_dir() and not f.filename.startswith('__MACOSX')]
            if sum(f.file_size for f in files) > MAX_BYTES:
                raise ValueError('This zip is too big to be a Bible.')

            def with_ending(*endings):
                return sorted((f for f in files if f.filename.lower().endswith(endings)), key=lambda f: f.filename)
            books = with_ending('.usfm', '.sfm', '.ptx')
            if books:
                return _usfm([_decode(archive.read(f)) for f in books])
            # one file is the Bible, the others are about it: try the biggest first
            likely = sorted(with_ending('.xml', '.osis', '.usfx', '.sqlite', '.txt'), key=lambda f: -f.file_size)
            problem = None
            for one in likely[:4]:
                try:
                    return read(one.filename, archive.read(one))
                except ValueError as error:
                    problem = problem or error
            raise problem or ValueError(NOT_A_BIBLE)
    except (zipfile.BadZipFile, RuntimeError, NotImplementedError, EOFError):
        raise ValueError('This zip is damaged or locked with a password.')


def count(bible):
    """How much of the Bible this is, to show before it's added."""
    ids = [b['id'] for b in bible['books']]
    return {'books': len(ids), 'old': sum(i <= 39 for i in ids), 'new': sum(40 <= i <= 66 for i in ids),
            'other': sum(i > 66 for i in ids),
            'verses': sum(len(v) for b in bible['books'] for v in b['chapters'].values())}


def sample(bible):
    """One well-known verse (John 3:16 if it's there), so the operator can see it's the right version."""
    by_id = {b['id']: b for b in bible['books']}
    for number, chapter, verse in ((43, 3, 16), (19, 23, 1), (1, 1, 1)):
        text = by_id.get(number, {'chapters': {}})['chapters'].get(chapter, {}).get(verse)
        if text:
            return {'reference': f'{by_id[number]["name"]} {chapter}:{verse}', 'text': text[:400]}
    book = bible['books'][0]
    chapter = min(book['chapters'])
    verse = min(book['chapters'][chapter])
    return {'reference': f'{book["name"]} {chapter}:{verse}', 'text': book['chapters'][chapter][verse][:400]}


# ----- keeping it -----------------------------------------------------------------------------------------------------

_TABLES = """
CREATE TABLE metadata (key VARCHAR(255) NOT NULL PRIMARY KEY, value VARCHAR(255));
CREATE TABLE book (id INTEGER NOT NULL PRIMARY KEY, book_reference_id INTEGER, testament_reference_id INTEGER,
                   name VARCHAR(50));
CREATE TABLE verse (id INTEGER NOT NULL PRIMARY KEY, book_id INTEGER REFERENCES book (id), chapter INTEGER,
                    verse INTEGER, text TEXT);
"""
_INDEXES = """
CREATE INDEX ix_metadata_key ON metadata (key);
CREATE INDEX ix_book_book_reference_id ON book (book_reference_id);
CREATE INDEX ix_book_name ON book (name);
CREATE INDEX ix_verse_id ON verse (id);
CREATE INDEX ix_verse_book_id ON verse (book_id);
CREATE INDEX ix_verse_chapter ON verse (chapter);
CREATE INDEX ix_verse_verse ON verse (verse);
CREATE INDEX ix_verse_text ON verse (text);
"""


def write(bible, path, name, copyright):
    """Save it as a new database at ``path`` (which must not exist)."""
    db = sqlite3.connect(str(path))
    try:
        db.executescript(_TABLES)
        db.executemany('INSERT INTO metadata VALUES (?, ?)', [
            ('version', '2'), ('name', name), ('copyright', copyright), ('permissions', ''), ('full_license', ''),
            ('book_name_language', 'None')])
        for key, book in enumerate(bible['books'], 1):
            testament = 1 if book['id'] <= 39 else 2 if book['id'] <= 66 else 3
            db.execute('INSERT INTO book VALUES (?, ?, ?, ?)', (key, book['id'], testament, book['name']))
            db.executemany('INSERT INTO verse (book_id, chapter, verse, text) VALUES (?, ?, ?, ?)',
                           ((key, chapter, verse, verses[verse]) for chapter, verses in sorted(book['chapters'].items())
                            for verse in sorted(verses)))
        db.executescript(_INDEXES)
        db.commit()
    finally:
        db.close()
