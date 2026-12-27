"""Songs from other programs' files, and to them. The samples are made here, laid out as the programs write them."""
import base64
import io
import sqlite3
import struct
import zipfile
import zlib

import pytest

from sunday_prep.lib import song_files

ONE = 'Amazing grace how sweet the sound'
KHMER = 'ព្រះគុណអស្ចារ្យ'


def rtf(*lines):
    """As ProPresenter on a Mac writes it: letters beyond ASCII as numbers, a backslash at the end of a line."""
    words = '\\\n'.join(''.join(c if ord(c) < 128 else f'\\u{ord(c)} ' for c in line) for line in lines)
    return ('{\\rtf1\\ansi\\ansicpg1252\\cocoartf2639{\\fonttbl\\f0\\fswiss\\fcharset0 Helvetica;}'
            '{\\colortbl;\\red255\\green255\\blue255;}{\\*\\expandedcolortbl;;}\\uc0\\pard\\qc\\f0\\fs96 \\cf1 '
            + words + '}')


def one(name, data):
    songs, problems = song_files.read([(name, data if isinstance(data, bytes) else data.encode('utf-8'))])
    assert not problems and len(songs) == 1, problems
    return songs[0]


def words(song):
    return [(s['tag'], s['text']) for s in song['sections']]


# ----- rich text ------------------------------------------------------------------------------------------------------

def test_rtf():
    assert song_files.rtf_text(rtf(ONE, KHMER)) == f'{ONE}\n{KHMER}'
    assert song_files.rtf_text('{\\rtf1\\ansi\\uc1 a\\u6016?b\\par c\\line \\{d\\}}') == 'a\u1780b\nc\n{d}'
    assert song_files.rtf_text('{\\rtf1\\ansi\\ansicpg1252 pl\\\'f8jed\\u-2?}') == 'pløjed\ufffe'
    assert song_files.rtf_text(
        '{\\rtf1{\\fonttbl{\\f0\\fcharset0 A;}{\\f1\\fcharset204 B;}}\\f1 \\\'cf\\f0  x}') == 'П x'
    assert song_files.rtf_text('{\\rtf1\\ansi\\u-10179?\\u-8704?}') == '\U0001F600'
    assert song_files.rtf_text('not rtf') == 'not rtf'
    assert song_files.rtf_text('{\\rtf1 {\\b bold} and}}} more') == 'bold and more'


# ----- ProPresenter ---------------------------------------------------------------------------------------------------

def pro6(groups, order=()):
    def slide(lines):
        return ('<RVDisplaySlide><array rvXMLIvarName="displayElements"><RVTextElement><NSString '
                'rvXMLIvarName="RTFData">'
                + base64.b64encode(rtf(*lines).encode()).decode()
                + '</NSString></RVTextElement></array></RVDisplaySlide>')
    made = ''.join(f'<RVSlideGrouping name="{name}" uuid="{ident}"><array rvXMLIvarName="slides">'
                   + ''.join(map(slide, slides)) + '</array></RVSlideGrouping>' for ident, name, slides in groups)
    ids = ''.join(f'<NSString>{i}</NSString>' for i in order)
    return ('<?xml version="1.0"?><RVPresentationDocument versionNumber="600" CCLISongTitle="Amazing Grace" '
            'CCLIAuthor="John Newton, Chris Tomlin" CCLISongNumber="4768151" CCLICopyrightYear="2006" '
            f'CCLIPublisher="worshiptogether.com" selectedArrangementID="A"><array '
            f'rvXMLIvarName="groups">{made}</array>'
            '<array rvXMLIvarName="arrangements"><RVSongArrangement name="Sunday" uuid="A"><array '
            f'rvXMLIvarName="groupIDs">{ids}</array></RVSongArrangement></array></RVPresentationDocument>')


def test_propresenter_6_keeps_groups_slides_and_arrangement():
    song = one('Grace.pro6', pro6([('1', 'Verse 1', [[ONE], ['That saved a wretch', KHMER]]),
                                   ('2', 'Chorus', [['My chains are gone']])], ['1', '2', '2']))
    assert words(song) == [('v1', f'{ONE}\n[--}}{{--]\nThat saved a wretch\n{KHMER}'), ('c1', 'My chains are gone')]
    assert song['order'] == 'v1 c1 c1' and song['ccli'] == '4768151'
    assert song['authors'] == ['John Newton', 'Chris Tomlin'] and song['copyright'] == '2006 worshiptogether.com'


def test_propresenter_slides_without_names():
    song = one('x.pro6', pro6([('1', '', [['One'], ['Two'], ['One']])]))
    assert words(song) == [('v1', 'One'), ('v2', 'Two')] and song['order'] == 'v1 v2 v1'


def field(number, value):
    def varint(n):
        out = b''
        while n > 127:
            out, n = out + bytes([n & 127 | 128]), n >> 7
        return out + bytes([n])
    if isinstance(value, int):
        return varint(number << 3) + varint(value)
    value = value.encode() if isinstance(value, str) else value
    return varint(number << 3 | 2) + varint(len(value)) + value


def pro7(groups, arrangement):
    def slide(texts):
        elements = b''.join(field(1, field(1, field(13, field(3, rtf(*t))))) for t in texts)
        return field(23, field(2, field(1, elements)))
    show, cues = field(3, 'Way Maker'), b''
    for name, slides in groups:
        ids = b''
        for n, texts in enumerate(slides):
            cues += field(13, field(1, field(1, f'{name}-{n}')) + field(10, field(9, 11) + slide(texts)))
            ids += field(2, field(1, f'{name}-{n}'))
        show += field(12, field(1, field(1, field(1, name)) + field(2, name)) + ids)
    show += field(10, field(1, 'ARR'))
    show += field(11, field(1, field(1, 'ARR')) + field(2, 'Sunday')
                  + b''.join(field(3, field(1, g)) for g in arrangement))
    ccli = field(1, 'Osinachi Okoro') + field(3, 'Way Maker') + field(4, 'Integrity') + field(5, 2016)
    return show + cues + field(14, ccli + field(6, 7115744))


def test_propresenter_7_and_bundle():
    # two text boxes on a slide: English and Khmer
    data = pro7([('Verse 1', [[['You are here'], [KHMER]]]), ('Chorus 1', [[['Way maker']], [['Miracle worker']]])],
                ['Verse 1', 'Chorus 1', 'Verse 1'])
    song = one('Way Maker.pro', data)
    assert words(song) == [('v1', f'You are here\n{KHMER}'), ('c1', 'Way maker\n[--}{--]\nMiracle worker')]
    assert (song['order'], song['ccli'], song['copyright']) == ('v1 c1 v1', '7115744', '2016 Integrity')
    assert song['authors'] == ['Osinachi Okoro'] and song['format'] == 'ProPresenter 7'
    bundle = io.BytesIO()
    with zipfile.ZipFile(bundle, 'w') as archive:
        archive.writestr('Way Maker.pro', data)
        archive.writestr('Media/back.mp4', b'\0' * 50)
    assert words(one('Way Maker.probundle', bundle.getvalue())) == words(song)


# ----- SongSelect -----------------------------------------------------------------------------------------------------

@pytest.mark.parametrize('footer', [
    'CCLI Song # 22025\n© Public Domain\nJohn Newton | Edwin Excell\nFor use solely with the SongSelect Terms of Use.'
    '  All rights reserved. www.ccli.com\nCCLI License # 123456',
    'John Newton | Edwin Excell\nCCLI Song # 22025\n© Public Domain\nFor use solely with the SongSelect® Terms of Use. '
    'All rights reserved. www.ccli.com\nCCLI License # 123456'])
def test_songselect_text(footer):
    song = one('grace.txt', f'Amazing Grace\r\n\r\n\r\nVerse 1\r\n{ONE}\r\nBy His wounds\r\n\r\nChorus 1\r\nTime after '
               f'time\r\n\r\n\r\n{footer}')
    assert words(song) == [('v1', ONE + '\nBy His wounds'), ('c1', 'Time after time')]
    assert song['title'] == 'Amazing Grace' and song['ccli'] == '22025' and song['copyright'] == 'Public Domain'
    assert song['authors'] == ['John Newton', 'Edwin Excell'] and song['format'] == 'SongSelect'


def test_songselect_usr():
    song = one('above.usr', '[File]\nType=SongSelect Import File\nVersion=3.0\n[S A2672885]\nTitle=Above All\n'
               'Author=LeBlanc, Lenny | Baloche, Paul\nCopyright=1999 Integrity | '
               'LenSongs\nAdmin=x\nThemes=Cross/tKing\n'
               'Keys=A\nFields=Verse 1/tMisc 1/tChorus 1\nWords=Above all powers/nAbove all kings/t(PRE-CHORUS)/nAbove '
               'all wisdom/tCrucified\n')
    assert words(song) == [('v1', 'Above all powers\nAbove all kings'), ('p1', 'Above all wisdom'), ('c1', 'Crucified')]
    assert song['authors'] == ['Lenny LeBlanc', 'Paul Baloche'] and song['ccli'] == '2672885'


# ----- EasyWorship ----------------------------------------------------------------------------------------------------

EW = ('{\\rtf1\\ansi\\deff0{\\fonttbl{\\f0 Tahoma;}}Verse 1\\par ' + ONE + '\\par \\par That saved a wretch\\par \\par '
      'Chorus\\par ' + ''.join(f'\\u{ord(c)}?' for c in KHMER) + '\\par \\par Verse 2\\par Twas grace\\par '
      '\\par Chorus\\par }')
EW_WORDS = [('v1', f'{ONE}\n[--}}{{--]\nThat saved a wretch'), ('c1', KHMER), ('v2', 'Twas grace')]


def database(tmp_path, *statements):
    path = tmp_path / 'made.db'
    path.unlink(missing_ok=True)
    db = sqlite3.connect(str(path))
    for statement, values in statements:
        db.execute(statement, values)
    db.commit()
    db.close()
    return path.read_bytes()


def test_easyworship_7(tmp_path):
    songs = database(tmp_path, ('CREATE TABLE song (title TEXT, author TEXT, copyright TEXT, administrator '
                                'TEXT, vendor_id '
                                'TEXT)', ()), ('INSERT INTO song VALUES (?, ?, ?, ?, ?)', (
                                    'Amazing Grace', 'John Newton', 'Public Domain', '', '22025')))
    texts = database(tmp_path, ('CREATE TABLE word (song_id INTEGER, words TEXT)', ()),
                     ('INSERT INTO word VALUES (1, ?)', (EW,)))
    found, problems = song_files.read([('Data/SongWords.db', texts), ('Data/Songs.db', songs)])
    assert not problems and words(found[0]) == EW_WORDS
    assert found[0]['order'] == 'v1 c1 v2 c1' and found[0]['ccli'] == '22025'
    found, problems = song_files.read([('Songs.db', songs)])
    assert not found and 'SongWords.db together' in problems[0]


def test_easyworship_schedule():
    packed = zlib.compress(EW.encode())
    entry = bytearray(1816)
    for at, text in ((0, b'Amazing Grace'), (307, b'John Newton'), (358, b'Public Domain'), (1410, b'22025')):
        entry[at:at + len(text)] = text
    struct.pack_into('<i', entry, 800, 56 + 6 + 1816)
    struct.pack_into('<i', entry, 820, 1)
    data = b'EasyWorship Schedule File Version    5'.ljust(56, b'\0') + struct.pack('<ih', 1, 1816) + bytes(entry)
    data += struct.pack('<i', len(packed) + 14) + packed + b'\x51\x4b\x03\x04' + struct.pack('<i', len(EW))
    song = one('sunday.ews', data)
    assert words(song) == EW_WORDS and song['authors'] == ['John Newton'] and song['ccli'] == '22025'


# ----- OpenSong, OpenLyrics, OpenLP, text ---------------------------------------------------------------------------

def test_opensong():
    song = one('Grace', '<?xml version="1.0"?><song><title>Grace</title><author>John Newton</author><ccli>22025</ccli>'
               '<presentation>V1 C V2 C</presentation><lyrics>[V]\n.G       C\n1Amazing grace\n2Twas '
               '___grace\n[C]\n My chains'
               '||are gone\n;note\n</lyrics></song>')
    assert words(song) == [('v1', '[G]Amazing [C]grace'), ('v2', 'Twas grace'), ('c1', 'My chains\n[--}{--]\nare gone')]
    assert song['order'] == 'v1 c1 v2 c1'


def test_openlyrics_two_languages_and_hostile_xml():
    song = one('g.xml', '<song xmlns="http://openlyrics.info/namespace/2009/song" '
               'version="0.9"><properties><titles><title>'
               'Grace</title></titles><verseOrder>v1 c</verseOrder></properties><lyrics><verse name="v1" '
               'lang="en"><lines>'
               'Amazing\n   <chord root="G" bass="B"/>grace<br/>how sweet</lines></verse><verse name="v1" '
               'lang="km"><lines>'
               + KHMER + '</lines></verse><verse name="c"><lines>Sing</lines></verse></lyrics></song>')
    assert words(song) == [('v1', f'Amazing [G/B]grace\nhow sweet\n{KHMER}'), ('c1', 'Sing')]
    found, problems = song_files.read([('x.xml', b'<!DOCTYPE a [<!ENTITY b "c">]><song>&b;</song>')])
    assert not found and problems


def full_song():
    return {'title': f'Amazing/Grace {KHMER}', 'alternate': 'Chains & more', 'authors': ['John Newton', 'A & B'],
            'ccli': '4768151', 'copyright': '2006 <x>', 'comments': 'Tempo 72', 'folders': ['Christmas / Khmer'],
            'order': 'v1 c1 v1', 'sections': [
                {'tag': 'v1',
                    'text': f'[G]Amazing {{r}}grace\nhow{{/r}} sweet\n[--}}{{--]\n{KHMER} & <more>\n[---]\nend'},
                {'tag': 'c1', 'text': 'My {y}chains'}]}


def test_out_and_in_again():
    song = full_song()
    back = one('x.xml', song_files.to_openlyrics(song))
    expected = [dict(s, text=s['text'].replace('{y}', '')) for s in song['sections']]  # a colour that never closes
    assert {k: back[k] for k in song} == dict(song, sections=expected)
    text = one('x.txt', song_files.write_one(song, 'text')[1])
    assert words(text) == [('v1', f'Amazing grace\nhow sweet\n{KHMER} & <more>\nend'), ('c1', 'My chains')]
    assert (text['ccli'], text['copyright'], text['authors']) == ('4768151', '2006 <x>', song['authors'])


def test_zip_out():
    song = full_song()
    with zipfile.ZipFile(io.BytesIO(song_files.write_zip([song, song], 'openlyrics'))) as made:
        assert made.namelist() == [f'Amazing Grace {KHMER}.xml', f'Amazing Grace {KHMER} (2).xml']
    assert len(song_files.read([('all.zip', song_files.write_zip([song, song], 'text'))])[0]) == 2
    assert song_files.file_name('CON') == 'CON_' and len(song_files.file_name('ក' * 300).encode()) <= 180


def test_openlp_library(tmp_path):
    xml = ('<?xml version="1.0"?><song version="1.0"><lyrics><verse type="v" label="1"><![CDATA[One]]></verse>'
           '<verse type="v" label="1"><![CDATA[Two]]></verse></lyrics></song>')
    data = database(
        tmp_path, ('CREATE TABLE songs (id INTEGER, title TEXT, alternate_title TEXT, lyrics TEXT, verse_order TEXT, '
                   'copyright TEXT, comments TEXT, ccli_number TEXT, temporary INTEGER)', ()),
        ('CREATE TABLE authors (id INTEGER, display_name TEXT)', ()),
        ('CREATE TABLE authors_songs (author_id INTEGER, song_id INTEGER)', ()),
        ('CREATE TABLE topics (id INTEGER, name TEXT)', ()),
        ('CREATE TABLE songs_topics (song_id INTEGER, topic_id INTEGER)', ()),
        ('INSERT INTO songs VALUES (1, "Grace", "", ?, "V1", "", "", "", 0), (2, "Not here", "", ?, "", "", "", "", 1)',
         (xml, xml)), ('INSERT INTO authors VALUES (1, "John Newton")', ()),
        ('INSERT INTO authors_songs VALUES (1, 1)', ()), ('INSERT INTO topics VALUES (1, "Hymns")', ()),
        ('INSERT INTO songs_topics VALUES (1, 1)', ()))
    song = one('songs.sqlite', data)
    assert words(song) == [('v1', 'One'), ('v2', 'Two')]  # two sections can't have one name
    assert song['authors'] == ['John Newton'] and song['folders'] == ['Hymns']


def test_plain_text_and_chordpro():
    song = one('new.txt', f'Grace\nBy John Newton\n\nវគ្គ ១\n{KHMER}\n\nបន្ទរ\nBy Your side\nKey to my heart')
    assert words(song) == [('v1', KHMER), ('c1', 'By Your side\nKey to my heart')]
    assert song['authors'] == ['John Newton']
    song = one('s.cho', '{title: Swing}\n{artist: Wallis Willis}\n{soc}\n[G]Swing low\n{eoc}\nI looked '
                        'over\n\n{c: Chorus}\n\n'
                        'If you get there\n')
    assert words(song) == [('c1', '[G]Swing low'), ('v1', 'I looked over'), ('v2', 'If you get there')]
    assert song['order'] == 'c1 v1 c1 v2' and song['authors'] == ['Wallis Willis']


def test_files_that_are_not_songs():
    junk = [('a.pro', b'\0\1\2\3' * 40), ('b.xml', b'<html/>'), ('c.xml', b'<song'), ('d.zip', b'PK\x03\x04broken'),
            ('e.ews', b'EasyWorship Schedule File Version    5'), ('f.db', b'SQLite format 3\0' + b'\1' * 200),
            ('Songs.DB', b'\0' * 50), ('g.txt', b'')]
    found, problems = song_files.read(junk)
    assert not found and len(problems) == len(junk)
    # every cut-off file is a sentence, never an error
    for data in (pro7([('Verse 1', [[[ONE]]])], ['Verse 1']), pro6([('1', 'V1', [[ONE]])]).encode()):
        for end in range(0, len(data), 7):
            song_files.read([('x.pro', data[:end])])
