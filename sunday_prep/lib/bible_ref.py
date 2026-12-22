"""
Bible references: reading what someone typed ("John 3:16-18, 20; Rom 8:28", "Gen 1:31-2:3", "ps 23") and writing
the reference of any choice of verses. No OpenLP or Qt imports.

A passage is a list of parts, one for each chapter: {'book': 43, 'chapter': 3, 'verses': [16, 17, 18]}.
"""
import re

# English names by OpenLP's book number, so "John" finds the book whatever language the Bible is in
ENGLISH = [None, 'Genesis', 'Exodus', 'Leviticus', 'Numbers', 'Deuteronomy', 'Joshua', 'Judges', 'Ruth', '1 Samuel',
           '2 Samuel', '1 Kings', '2 Kings', '1 Chronicles', '2 Chronicles', 'Ezra', 'Nehemiah', 'Esther', 'Job',
           'Psalms', 'Proverbs', 'Ecclesiastes', 'Song of Solomon', 'Isaiah', 'Jeremiah', 'Lamentations', 'Ezekiel',
           'Daniel', 'Hosea', 'Joel', 'Amos', 'Obadiah', 'Jonah', 'Micah', 'Nahum', 'Habakkuk', 'Zephaniah', 'Haggai',
           'Zechariah', 'Malachi', 'Matthew', 'Mark', 'Luke', 'John', 'Acts', 'Romans', '1 Corinthians',
           '2 Corinthians', 'Galatians', 'Ephesians', 'Philippians', 'Colossians', '1 Thessalonians',
           '2 Thessalonians', '1 Timothy', '2 Timothy', 'Titus', 'Philemon', 'Hebrews', 'James', '1 Peter', '2 Peter',
           '1 John', '2 John', '3 John', 'Jude', 'Revelation']
SHORT = {'jn': 43, 'jhn': 43, 'mt': 40, 'mk': 41, 'mrk': 41, 'lk': 42, 'ps': 19, 'psa': 19, 'pss': 19, 'psalm': 19,
         'sos': 22, 'song': 22, 'songofsongs': 22, 'jas': 59, 'phil': 50, 'php': 50, 'phm': 57, 'ez': 26, 'eze': 26,
         'jdg': 7, 'jg': 7, 'rev': 66, 'ac': 44, 'ro': 45, 'rm': 45, 'gn': 1, 'ex': 2, 'dt': 5, 'lv': 3, 'nm': 4}
MAX_VERSES = 400


def _squash(text):
    return re.sub(r'[^0-9a-z\u1780-\u17ff]', '', str(text or '').lower())


def find_book(words, books):
    """The book meant by some words, from [{'id', 'name', 'chapters'}]: exact name, short name, then the start of it."""
    words = _squash(words)
    if not words:
        return None
    best, best_score = None, 9
    for book in books:
        english = ENGLISH[book['id']] if 0 < book['id'] < len(ENGLISH) else ''
        names = [_squash(book['name']), _squash(english)]
        plain = [re.sub(r'^[1-3]', '', n) for n in names]
        if words in names:
            score = 0
        elif SHORT.get(words) == book['id']:
            score = 1
        elif any(n and n.startswith(words) for n in names):
            score = 2
        elif any(n and n.startswith(words) for n in plain):
            score = 3
        else:
            continue
        if score < best_score:
            best, best_score = book, score
    return best


_NUMBERS = r'\d+(?:\s*[:.]\s*\d+)?(?:\s*[-\u2013\u2014]\s*\d+(?:\s*[:.]\s*\d+)?)?'
_PIECE = re.compile(r'^\s*(?:(?P<book>(?:[1-3]\s*)?[^\W\d_][^\d:.,;]*?)\.?)?\s*(?P<numbers>' + _NUMBERS + r')?\s*$')
_RANGE = re.compile(r'^(\d+)(?:\s*[:.]\s*(\d+))?(?:\s*[-\u2013\u2014]\s*(\d+)(?:\s*[:.]\s*(\d+))?)?$')


def parse(text, books, verse_count):
    """
    Read a typed reference. ``verse_count(book id, chapter)`` gives a chapter's last verse number.
    Returns the passage's parts; raises ValueError with a plain reason.
    """
    parts, book, chapter = [], None, None

    def add(book_id, chapter_number, first, last):
        if not 1 <= chapter_number <= book['chapters']:
            raise ValueError(f'{book["name"]} has {book["chapters"]} chapter'
                             + ('' if book['chapters'] == 1 else 's'))
        end = verse_count(book_id, chapter_number)
        if first > end:
            raise ValueError(f'{book["name"]} {chapter_number} ends at verse {end}')
        verses = list(range(first, min(last or end, end) + 1))
        same = next((p for p in parts if p['book'] == book_id and p['chapter'] == chapter_number), None)
        if same is None:
            parts.append({'book': book_id, 'chapter': chapter_number, 'verses': verses})
        else:
            same['verses'] = sorted(set(same['verses']) | set(verses))
        if sum(len(p['verses']) for p in parts) > MAX_VERSES:
            raise ValueError(f'that is more than {MAX_VERSES} verses')

    for section in re.split(r'\s*;\s*', str(text or '').strip()):
        for number, piece in enumerate(p for p in re.split(r'\s*,\s*', section) if p.strip()):
            match = _PIECE.match(piece)
            if not match:
                raise ValueError(f'“{piece.strip()}” isn\'t a reference')
            words, numbers = (match.group('book') or '').strip(), match.group('numbers')
            if words:
                book = find_book(words, books)
                if book is None:
                    raise ValueError(f'there is no book called “{words}” in this Bible')
                chapter = None
            if book is None:
                raise ValueError('start with the book, e.g. John 3:16')
            if not numbers:
                if book['chapters'] != 1:
                    raise ValueError(f'which chapter of {book["name"]}?')
                add(book['id'], 1, 1, None)
                chapter = 1
                continue
            a, b, c, d = (int(x) if x else None for x in _RANGE.match(numbers).groups())
            if b is None and (number and chapter and not words or book['chapters'] == 1):
                # "3:16, 18-20": more verses of the chapter before (and "Jude 3": a one-chapter book)
                at = chapter or 1
                if d is not None:  # "3:16, 18-4:2"
                    a, b = at, a
                else:
                    add(book['id'], at, a, c or a)
                    chapter = at
                    continue
            if b is None:  # whole chapters: "Psalm 23", "Genesis 1-2", "Genesis 1-2:3"
                last = c or a
                for n in range(a, last + 1):
                    add(book['id'], n, 1, d if n == last else None)
                chapter = last
            elif d is None:  # "3:16" or "3:16-18"
                add(book['id'], a, b, c or b)
                chapter = a
            else:  # "3:16-4:2"
                if c < a:
                    raise ValueError('the last chapter comes before the first')
                for n in range(a, c + 1):
                    add(book['id'], n, b if n == a else 1, d if n == c else None)
                chapter = c
    if not parts:
        raise ValueError('type a reference, e.g. John 3:16-18')
    return parts


def ranges(numbers):
    """[1, 2, 3, 7, 8] -> [(1, 3), (7, 8)]"""
    found = []
    for n in sorted(set(numbers)):
        if found and n == found[-1][1] + 1:
            found[-1] = (found[-1][0], n)
        else:
            found.append((n, n))
    return found


def write(parts, names, verse_count):
    """
    The reference of a passage: 'John 3:16–18, 20', 'Genesis 1:31–2:3', 'John 3:16; Romans 8:28'.
    ``names``: {book id: name}.
    """
    spans = []  # [book, first chapter, last chapter, [(from, to), …] of the first or only chapter, last verse]
    for part in parts:
        found = ranges(part['verses'])
        if not found:
            continue
        before = spans[-1] if spans else None
        if (before and before['book'] == part['book'] and part['chapter'] == before['to'] + 1 and len(found) == 1
                and found[0][0] == 1 and before['open']):
            before['to'], before['last'] = part['chapter'], found[0][1]
            before['open'] = found[0][1] >= verse_count(part['book'], part['chapter'])
            continue
        spans.append({'book': part['book'], 'from': part['chapter'], 'to': part['chapter'], 'ranges': found,
                      'last': found[-1][1],
                      # goes on to the end of its chapter, so the next chapter can be joined on
                      'open': found[-1][1] >= verse_count(part['book'], part['chapter'])})
    out, book = [], None
    for span in spans:
        pieces = [str(a) if a == b else f'{a}\u2013{b}' for a, b in span['ranges']]
        if span['to'] != span['from']:
            pieces[-1] = f'{span["ranges"][-1][0]}\u2013{span["to"]}:{span["last"]}'
        text = f'{span["from"]}:{", ".join(pieces)}'
        out.append(text if span['book'] == book else f'{names.get(span["book"], "?")} {text}')
        book = span['book']
    return '; '.join(out)


def clean_parts(given):
    """Parts sent from the Live screen, checked: whole numbers, no empty chapters, not too many verses."""
    parts, total = [], 0
    for part in list(given or [])[:60]:
        verses = sorted({int(v) for v in part['verses'] if int(v) >= 0})
        total += len(verses)
        if verses:
            parts.append({'book': int(part['book']), 'chapter': int(part['chapter']), 'verses': verses})
    if total > MAX_VERSES:
        raise ValueError(f'that is more than {MAX_VERSES} verses')
    return parts
