"""Reading Bible files (the verses here are the KJV, public domain) and keeping them."""
import io
import sqlite3
import zipfile

import pytest

from sunday_prep.lib import bible_add, bible_files
from sunday_prep.lib.bible_files import book_id, count, read, sample, write

GEN, JOHN = 'In the beginning God created the heaven and the earth.', 'For God so loved the world'

OSIS = '''<?xml version="1.0" encoding="UTF-8"?>
<osis xmlns="http://www.bibletechnologies.net/2003/OSIS/namespace"><osisText osisIDWork="KJV" xml:lang="en">
<header><work osisWork="KJV"><title>King James Version</title><rights>Public domain</rights></work></header>
<div type="book" osisID="Gen"><chapter osisID="Gen.1"><title>The Creation</title>
<verse osisID="Gen.1.1">In the <w lemma="H7225">beginning</w> God<note>Elohim</note> created the heaven and the earth.
</verse><verse osisID="Gen.1.2 Gen.1.3">And the earth was without form</verse></chapter></div>
<div type="book" osisID="John"><chapter osisID="John.3" sID="John.3"/>
<p><verse osisID="John.3.16" sID="John.3.16"/>For
God so loved</p><p>the world<verse eID="John.3.16"/> not a verse</p><chapter eID="John.3"/></div></osisText></osis>'''
ZEFANIA = f'''<XMLBIBLE biblename="KJV"><INFORMATION><title>King James</title><rights>PD</rights></INFORMATION>
<BIBLEBOOK bnumber="1" bname="Genesis"><CHAPTER cnumber="1"><VERS vnumber="1">{GEN}<NOTE>a note</NOTE></VERS></CHAPTER>
</BIBLEBOOK><BIBLEBOOK bnumber="43" bname="John"><CHAPTER cnumber="3"><VERS vnumber="16">For God so<BR/>loved the
<STYLE css="x">world</STYLE></VERS></CHAPTER></BIBLEBOOK></XMLBIBLE>'''
OPENSONG = f'<bible><b n="Genesis"><c n="1"><v n="1">{GEN}</v></c></b>' \
           f'<b n="John"><c n="3"><v n="16-17">{JOHN}</v></c></b></bible>'
USFX = f'''<usfx><book id="FRT"><p>About this Bible</p></book><book id="GEN"><h>Genesis</h><c id="1"/><p>
<v id="1"/>{GEN}<f>note</f><ve/></p></book><book id="JHN"><h>John</h><c id="3"/><s>Nicodemus</s>
<q><v id="16"/>For God so</q><q>loved the world<ve/></q></book></usfx>'''
USFM_GEN = r'''\id GEN KJV
\h Genesis
\mt1 GENESIS
\ip An introduction with \bk Genesis\bk* in it.
\c 1
\s1 The Creation
\p
\v 1 \w In|strong="H1"\w* \w the|strong="H2"\w* beginning \nd God\nd*\f + \fr 1:1 \ft Elohim\f* created the heaven and
the earth.
'''
USFM_JOHN = r'''\id JHN KJV
\h John
\c 3
\q1
\v 16 For God so
\s A heading
\q2 loved \add the\add* world
\b
\qa BETH
'''
LINES = f'GEN 1:1 {GEN}\nJOH 3:16 {JOHN}\n'
VERSE_FILE = f'<verseFile><v b="GEN" c="1" v="1">{GEN} </v><v b="JOH" c="3" v="16">{JOHN} </v></verseFile>'


def zipped(**files):
    out = io.BytesIO()
    with zipfile.ZipFile(out, 'w') as archive:
        for name, text in files.items():
            archive.writestr(name.replace('__', '.'), text)
    return out.getvalue()


def verses(bible):
    return {(b['id'], c, v): text for b in bible['books'] for c, found in b['chapters'].items()
            for v, text in found.items()}


@pytest.mark.parametrize('kind, data', [
    ('Zefania', ZEFANIA.encode()), ('OpenSong', OPENSONG.encode()), ('USFX', USFX.encode()),
    ('USFM', zipped(a01__usfm=USFM_GEN, a43__usfm=USFM_JOHN, readme__txt='hello')),
    ('USFM', (USFM_GEN + USFM_JOHN).encode('utf-8-sig')),
    ('Verse per line', LINES.encode()), ('Verse per line', LINES.encode('utf-16')),
    ('Verse per line', VERSE_FILE.encode()), ('Zefania', zipped(kjv__xml=ZEFANIA, copyright__txt='x' * 9)),
])
def test_formats(kind, data):
    bible = read('kjv', data)
    assert bible['format'] == kind
    assert verses(bible) == {(1, 1, 1): GEN, (43, 3, 16): JOHN}
    assert [b['name'] for b in bible['books']] == ['Genesis', 'John']


def test_osis_with_verses_as_boxes_and_as_marks():
    bible = read('kjv.xml', OSIS.encode())
    assert verses(bible) == {(1, 1, 1): GEN, (1, 1, 2): 'And the earth was without form', (43, 3, 16): JOHN}
    assert (bible['name'], bible['copyright']) == ('King James Version', 'Public domain')


@pytest.mark.parametrize('name, number', [
    ('1 Cor', 46), ('I Corinthians', 46), ('First Corinthians', 46), ('1CO', 46), ('III John', 64), ('Isaiah', 23),
    ('The Book of Genesis', 1), ('The Gospel according to St John', 43), ('Song of Songs', 22), ('Psalm', 19),
    ('Jude', 65), ('JDG', 7), ('Jon', 32), ('Phil.', 50), ('Phlm', 57), ('Glossary', None), ('', None),
])
def test_book_names(name, number):
    assert book_id(name) == number


def test_khmer_names_go_by_their_order():
    books = ''.join(f'<b n="កណ្ឌ {n}"><c n="1"><v n="1">ព្រះបន្ទូល {n}</v></c></b>' for n in range(1, 28))
    bible = read('khmer.xml', f'<bible>{books}</bible>'.encode())
    assert [b['id'] for b in bible['books']] == list(range(40, 67))
    assert bible['books'][0]['name'] == 'កណ្ឌ 1'
    with pytest.raises(ValueError, match='names of the books'):  # one odd book: no guessing
        read('khmer.xml', '<bible><b n="កណ្ឌ"><c n="1"><v n="1">ក</v></c></b></bible>'.encode())


def test_other_books_are_left_out_and_named():
    bible = read('x.xml', OPENSONG.replace('</bible>', '<b n="Glossary"><c n="1"><v n="1">Ark</v></c></b></bible>')
                 .encode())
    assert bible['skipped'] == ['Glossary'] and count(bible)['books'] == 2


@pytest.mark.parametrize('data', [
    b'', b'Amazing Grace\n\nVerse 1\nAmazing grace', b'<html><body>Not found</body></html>', b'<bible></bible>',
    b'<bible><b n="Genesis">', b'PK\x03\x04 broken', b'SQLite format 3\x00 broken', zipped(photo__jpg='x'),
    b'<!DOCTYPE x [<!ENTITY a "b">]><bible/>', b'\x89PNG\r\n\x1a\n\x00\x00',
])
def test_not_a_bible(data):
    with pytest.raises(ValueError):
        read('file', data)


def test_kept_and_read_back(tmp_path):
    path = tmp_path / 'kjv.sqlite'
    write(read('kjv', LINES.encode()), path, 'KJV', 'Public domain')
    again = read('kjv.sqlite', path.read_bytes())
    assert (again['name'], again['copyright'], again['format']) == ('KJV', 'Public domain', 'OpenLP')
    assert verses(again) == {(1, 1, 1): GEN, (43, 3, 16): JOHN}
    assert sample(again) == {'reference': 'John 3:16', 'text': JOHN}
    with sqlite3.connect(str(path)) as db:  # one that OpenLP reads from the internet has no words in it
        db.execute("INSERT INTO metadata VALUES ('download_source', 'BibleGateway')")
    db.close()
    with pytest.raises(ValueError, match='internet'):
        read('kjv.sqlite', path.read_bytes())


def test_saving_needs_a_yes(tmp_path, monkeypatch):
    opened = []
    monkeypatch.setattr(bible_add, '_check_name', lambda name: tmp_path)
    monkeypatch.setattr(bible_add, '_open', lambda name, path: opened.append((name, path.name)))
    found = bible_add.read_file('My_Bible.txt', LINES.encode())
    assert found['name'] == 'My Bible' and found['verses'] == 2 and not list(tmp_path.iterdir())
    for token, name, copyright in (('no', 'KJV', 'PD'), (found['token'], '', 'PD'), (found['token'], 'KJV', ' ')):
        with pytest.raises(ValueError):
            bible_add.save(token, name, copyright, lambda fn: fn())
        found = bible_add.read_file('My_Bible.txt', LINES.encode())
    bible_add.save(found['token'], 'KJV: ours/../x', 'PD', lambda fn: fn())
    assert opened == [('KJV: ours/../x', 'KJV_ ours_.._x.sqlite')]
    assert [p.name for p in tmp_path.iterdir()] == ['KJV_ ours_.._x.sqlite']
    with pytest.raises(ValueError):  # only once
        bible_add.save(found['token'], 'Again', 'PD', lambda fn: fn())


def test_nothing_left_behind_when_openlp_refuses(tmp_path, monkeypatch):
    def refuse(name, path):
        raise ValueError('no')
    monkeypatch.setattr(bible_add, '_check_name', lambda name: tmp_path)
    monkeypatch.setattr(bible_add, '_open', refuse)
    found = bible_add.read_file('a.txt', LINES.encode())
    with pytest.raises(ValueError):
        bible_add.save(found['token'], 'KJV', 'PD', lambda fn: fn())
    assert not list(tmp_path.iterdir())


def test_only_the_listed_bibles_are_downloaded():
    asked = []
    with pytest.raises(ValueError, match='list'):
        bible_add.download('../secret', asked.append)
    assert not asked
    with pytest.raises(ValueError, match='complete'):  # half a Bible
        bible_add.download('engbsb', lambda url: zipped(a__usfm=USFM_GEN))


def test_file_names():
    assert bible_add._file_name('CON') == 'CON_'
    assert bible_add._file_name('alternative_book_names') == 'alternative_book_names_'
    assert bible_files.NAMES[66] == 'Revelation'
