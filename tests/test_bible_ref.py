import pytest

from sunday_prep.lib.bible_ref import clean_parts, find_book, parse, write

COUNTS = {(1, 1): 31, (1, 2): 25, (1, 3): 24, (19, 23): 6, (43, 3): 36, (43, 4): 54, (45, 8): 39, (62, 1): 10,
          (65, 1): 25}
BOOKS = [{'id': 1, 'name': 'Genesis', 'chapters': 50}, {'id': 19, 'name': 'Psalms', 'chapters': 150},
         {'id': 43, 'name': 'John', 'chapters': 21}, {'id': 45, 'name': 'Romans', 'chapters': 16},
         {'id': 62, 'name': '1 John', 'chapters': 5}, {'id': 65, 'name': 'Jude', 'chapters': 1}]
NAMES = {b['id']: b['name'] for b in BOOKS}


def count(book, chapter):
    return COUNTS.get((book, chapter), 30)


@pytest.mark.parametrize('typed, reference', [
    ('John 3:16', 'John 3:16'),
    ('jn 3:16-18, 20', 'John 3:16–18, 20'),
    ('John 3.16', 'John 3:16'),
    ('Jn. 3:16', 'John 3:16'),
    ('John 3:35-4:2', 'John 3:35–4:2'),
    ('John 3:16-18, 35-4:2', 'John 3:16–18, 35–4:2'),
    ('John 3:16; Rom 8:28', 'John 3:16; Romans 8:28'),
    ('John 3:16; 4:1', 'John 3:16; 4:1'),
    ('ps 23', 'Psalms 23:1–6'),
    ('Psalm 23', 'Psalms 23:1–6'),
    ('Gen 1-2', 'Genesis 1:1–2:25'),
    ('Genesis 1:30–3:1', 'Genesis 1:30–3:1'),
    ('1 John 1:9', '1 John 1:9'),
    ('1john 1:9, 10', '1 John 1:9–10'),
    ('Jude 3', 'Jude 1:3'),
    ('Jude', 'Jude 1:1–25'),
    ('John 3:30-99', 'John 3:30–36'),
])
def test_references_are_read_and_written(typed, reference):
    assert write(parse(typed, BOOKS, count), NAMES, count) == reference


@pytest.mark.parametrize('typed, reason', [
    ('Hezekiah 3:16', 'no book'), ('3:16', 'start with the book'), ('John', 'which chapter'), ('', 'type a reference'),
    ('John 30:1', '21 chapters'), ('Psalm 23:9', 'ends at verse 6'), ('John 4:1-3:2', 'before the first'),
    ('Psalm 1-60', 'more than'), ('John 3:16:2', 'reference'),
])
def test_what_is_wrong_is_explained(typed, reason):
    with pytest.raises(ValueError, match=reason):
        parse(typed, BOOKS, count)


def test_books_by_english_name_in_a_khmer_bible():
    khmer = [{'id': 43, 'name': 'យ៉ូហាន', 'chapters': 21}, {'id': 62, 'name': '១ យ៉ូហាន', 'chapters': 5}]
    assert find_book('John', khmer)['id'] == 43
    assert find_book('យ៉ូហាន', khmer)['id'] == 43
    assert write(parse('យ៉ូហាន 3:16', khmer, count), {43: 'យ៉ូហាន'}, count) == 'យ៉ូហាន 3:16'


def test_parts_from_the_page_are_checked():
    assert clean_parts([{'book': '43', 'chapter': 3, 'verses': [17, 16]}, {'book': 1, 'chapter': 1, 'verses': []}]) \
        == [{'book': 43, 'chapter': 3, 'verses': [16, 17]}]
    with pytest.raises(ValueError):
        clean_parts([{'book': 1, 'chapter': c, 'verses': range(1, 100)} for c in range(1, 6)])
