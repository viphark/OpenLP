"""
Reading songs from the files other worship programs and SongSelect give out, and writing them for other programs
(no OpenLP code, easy to test).

``read(files)`` takes [(file name, bytes)], works out each format by looking inside the file, and returns
``(songs, problems)``: problems are plain sentences for the operator, and every song is one plain dictionary whatever
it came from:

    {'title', 'alternate', 'authors': [], 'ccli', 'copyright', 'comments', 'folders': [],
     'sections': [{'tag': 'v1', 'text': '...'}], 'order': 'v1 c1 v2 c1', 'format': 'ProPresenter 7', 'file': '...'}

It is the same dictionary the song editor uses (song_edit.py). Formats: SongSelect (.usr and .txt), ProPresenter 4, 5
and 6 (.pro4, .pro5, .pro6) and 7 (.pro, .probundle), EasyWorship 2009 (Songs.DB with Songs.MB), 6 and 7 (Songs.db with
SongWords.db) and its schedules (.ews, .ewsx), OpenSong, OpenLyrics, a song library copied from another OpenLP
(songs.sqlite), ChordPro and plain text. Any of them may be inside a zip.

The layouts of the EasyWorship files are as OpenLP's own importer describes them (OpenLP is GPL-3.0, as this is).
"""
import base64
import io
import re
import sqlite3
import struct
import tempfile
import zipfile
import zlib
from pathlib import Path
from xml.etree import ElementTree
from xml.sax.saxutils import escape, quoteattr

from . import lyrics

MAX_BYTES = 300 * 1024 * 1024  # one upload, and what is unpacked from it
MAX_FILES = 20000
FORCED, SOFT = '[--}{--]', '[---]'  # OpenLP's marks: always a new slide here / only when the words don't fit
MADE_BY = 'Abundant Life Live'
NOT_SONGS = 'no songs that ALLive can read were found in it'
# the formatting every OpenLP has; anything else in a file is left out
STYLES = {'r', 'b', 'bl', 'y', 'g', 'pk', 'o', 'pp', 'w', 'su', 'sb', 'p', 'st', 'it', 'u'}


class Unreadable(ValueError):
    """The file is of a kind we know, but it can't be read; the message says why."""


# ----- putting a song together --------------------------------------------------------------------------------------

def _clean(text):
    text = str(text or '').replace('\r\n', '\n').replace('\r', '\n').replace('\u2028', '\n').replace('\u2029', '\n')
    text = re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f\ufeff]', '', text).replace('\xa0', ' ')
    lines = [re.sub(r'[ \t]+', ' ', line).strip() for line in text.split('\n')]
    return re.sub(r'\n{2,}', '\n', '\n'.join(lines)).strip('\n')


def _line(text):
    return ' '.join(str(text or '').split())


def _letter(name):
    """'Verse 2' -> ('v', '2'); a name that isn't a usual section -> ('o', None)."""
    name = _line(name)
    found = lyrics.heading(re.sub(r'(?<=\d)[a-z]$', '', name, flags=re.I)) if name else None
    if found:
        return found[0], str(found[1]) if found[1] else None
    short = name.lower()
    # other languages and short forms, as SongSelect and EasyWorship write them
    for start, letter in (('ver', 'v'), ('str', 'v'), ('slide', 'v'), ('pre', 'p'), ('ch', 'c'), ('refr', 'c'),
                          ('cor', 'c'), ('br', 'b'), ('int', 'i'), ('end', 'e'), ('out', 'e'), ('tag', 'e')):
        if short.startswith(start):
            number = re.search(r'\d+', short)
            return letter, number.group() if number else None
    return 'o', None


def _sections(parts):
    """[(name of the section or None, words)], as sung -> (sections, order). The same words again are not kept twice:
    they become a second place in the order."""
    sections, order, known = [], [], {}
    for name, text in parts:
        letter, number = _letter(name) if name else ('v', None)
        if not text:
            continue
        key = (letter, re.sub(r'\s+', ' ', text))
        if key not in known:
            used = {s['tag'] for s in sections}
            tag = letter + (number or '1')
            n = 1
            while tag in used:
                n += 1
                tag = f'{letter}{n}'
            sections.append({'tag': tag, 'text': text})
            known[key] = tag
        order.append(known[key])
    return sections, _order(sections, order)


def _order(sections, order):
    """Empty when every section is sung once, from the top: that is what an empty order means."""
    have = [s['tag'] for s in sections]
    order = [t for t in order if t in have]
    return '' if order == have else ' '.join(order)


def _song(kind, title, sections, order='', authors=(), ccli='', copyright='', comments='', folders=(), alternate=''):
    names = list(dict.fromkeys(_line(a)[:255] for a in authors if _line(a)))
    ccli = re.sub(r'\D', '', str(ccli or ''))
    return {'title': _line(title)[:255], 'alternate': _line(alternate)[:255], 'authors': names,
            'ccli': '' if not ccli.strip('0') else ccli[:20],
            'copyright': re.sub(r'^\s*(©|\(c\)|copyright\b)\s*', '', _line(copyright), flags=re.I)[:255],
            'comments': _clean(comments)[:4000],
            'folders': [f for f in dict.fromkeys(_line(f)[:100] for f in folders) if f],
            'sections': sections, 'order': order, 'format': kind}


def _names(text):
    """'LeBlanc, Lenny | Baloche, Paul', 'Lenny LeBlanc and Paul Baloche', 'A; B', 'A/B' -> the writers."""
    text = re.sub(r'^\s*(words\s*(and|&)\s*music|words|music|written|lyrics)?\s*by\b\s*:?', '', _line(text), flags=re.I)
    for mark in ('|', ';', '/'):
        if mark in text:
            return [_turn(part) for part in text.split(mark) if part.strip()]
    parts = [p.strip() for p in re.split(r',|\s&\s|\band\b', text) if p.strip()]
    if len(parts) == 2 and ',' in text and not any(' ' in p for p in parts):
        return [_turn(text)]  # "Baloche, Paul"
    return parts


def _turn(name):
    last, comma, first = name.partition(',')
    return _line(f'{first} {last}') if comma and ',' not in first else _line(name)


def _blocks(text):
    """Words where a blank line ends a slide and a section may start with its name (EasyWorship, SongSelect)."""
    found, headed = [], False
    waiting = None
    for block in re.split(r'\n[ \t]*\n\s*', text.replace('\r\n', '\n').replace('\r', '\n').strip()):
        rows = [r for r in block.split('\n') if r.strip()]
        if not rows:
            continue
        first = _line(rows[0])
        named = lyrics.heading(first) or re.fullmatch(r'(slide|misc|tag|vers|strophe|refrain)\s*\d*', first, re.I)
        if named:
            headed, waiting = True, first
            rows = rows[1:]
            if not rows:
                again = next((words for name, words in reversed(found) if name and _letter(name) == _letter(first)),
                             None)
                if again:  # only the name: sung again
                    found.append((first, again))
                    waiting = None
                continue
            inner = re.fullmatch(r'\((.+)\)', _line(rows[0]))  # SongSelect: "Misc 1", then "(BRIDGE)"
            if inner and lyrics.heading(inner.group(1)) and len(rows) > 1:
                waiting, rows = inner.group(1), rows[1:]
        words = _clean('\n'.join(rows))
        if waiting is None and headed and found:
            found[-1] = (found[-1][0], found[-1][1] + f'\n{FORCED}\n' + words)
        else:
            found.append((waiting, words))
        waiting = None
    return _sections(found)


# ----- rich text (RTF), as ProPresenter and EasyWorship keep words ----------------------------------------------------

_CHARSETS = {0: 'cp1252', 77: 'mac_roman', 128: 'cp932', 129: 'cp949', 134: 'gbk', 136: 'cp950', 161: 'cp1253',
             162: 'cp1254', 163: 'cp1258', 177: 'cp1255', 178: 'cp1256', 186: 'cp1257', 204: 'cp1251', 222: 'cp874',
             238: 'cp1250'}
_HIDDEN = {'fonttbl', 'colortbl', 'stylesheet', 'info', 'pict', 'object', 'header', 'footer', 'headerl', 'headerr',
           'footerl', 'footerr', 'listtable', 'listoverridetable', 'generator', 'expandedcolortbl', 'fldinst',
           'themedata', 'datastore', 'xmlnstbl', 'rsidtbl', 'listtext', 'pntext'}
_SPECIAL = {'par': '\n', 'line': '\n', 'sect': '\n', 'page': '\n', 'row': '\n', 'tab': ' ', 'cell': ' ', 'emdash': '—',
            'endash': '–', 'lquote': '‘', 'rquote': '’', 'ldblquote': '“', 'rdblquote': '”', 'bullet': '•',
            'emspace': ' ', 'enspace': ' '}
_RTF = re.compile(r"\\([a-z]{1,32})(-?\d{1,10})?[ ]?|\\'([0-9a-f]{2})|\\([^a-z])|([{}])|[\r\n]+|([^\\{}\r\n]+)", re.I)


def rtf_text(rtf):
    """The plain words of an RTF text."""
    if isinstance(rtf, bytes):
        try:
            rtf = rtf.decode('utf-8')
        except UnicodeDecodeError:
            rtf = rtf.decode('cp1252', 'replace')
    if not rtf.lstrip().startswith('{\\rtf'):
        return rtf
    page = re.search(r'\\ansicpg(\d+)', rtf)
    default = 'cp' + page.group(1) if page else 'mac_roman' if re.match(r'\s*\{\\rtf\d*\\mac', rtf) else 'cp1252'
    fonts = {n: _CHARSETS[int(c)] for n, c in re.findall(r'\{\\f(\d+)[^{};]*?\\fcharset(\d+)', rtf)
             if int(c) in _CHARSETS and int(c)}
    out, waiting = [], bytearray()  # waiting: letters written as bytes, some of two bytes
    stack, hidden, unicode_skip, page_now, skip = [], False, 1, default, 0

    def flush():
        if waiting:
            try:
                out.append(waiting.decode(page_now, 'replace'))
            except LookupError:
                out.append(waiting.decode('cp1252', 'replace'))
            waiting.clear()

    for match in _RTF.finditer(rtf):
        word, number, code, symbol, brace, text = match.groups()
        if code is None:
            flush()
        if brace == '{':
            stack.append((hidden, unicode_skip, page_now))
            skip = 0
        elif brace == '}':
            if stack:
                hidden, unicode_skip, page_now = stack.pop()
            skip = 0
        elif symbol is not None:
            if symbol == '*':
                hidden = True
            elif hidden:
                pass
            elif skip:
                skip -= 1
            elif symbol in '\r\n':
                out.append('\n')
            elif symbol in '{}\\':
                out.append(symbol)
            elif symbol == '~':
                out.append(' ')
            elif symbol == '_':
                out.append('-')
        elif word is not None:
            word = word.lower()
            if word in _HIDDEN:
                hidden = True
            elif word == 'uc':
                unicode_skip = int(number or 1)
            elif hidden:
                pass
            elif word == 'u' and number:
                point = int(number)
                out.append(chr(point + 65536 if point < 0 else min(point, 0x10FFFF)))
                skip = unicode_skip
            elif word == 'f' and number:
                page_now = fonts.get(number, default)
            elif word in _SPECIAL:
                out.append(_SPECIAL[word])
        elif code is not None:
            if hidden:
                pass
            elif skip:
                skip -= 1
            else:
                waiting.append(int(code, 16))
        elif text is not None and not hidden:
            out.append(text[skip:])
            skip = max(0, skip - len(text))
    flush()
    # letters beyond the first 65536 are written as two halves
    return ''.join(out).encode('utf-16-le', 'surrogatepass').decode('utf-16-le', 'replace')


# ----- ProPresenter ---------------------------------------------------------------------------------------------------

def _slides_to_song(groups, arrangement):
    """groups: [(id, name, [words of each slide])]; arrangement: ids in the order sung, or None."""
    parts = {}
    for ident, name, slides in groups:
        slides = [w for w in (_clean(s) for s in slides) if w]
        if not slides:
            continue
        if name and name.strip():
            parts[ident] = [(name, f'\n{FORCED}\n'.join(slides))]
        else:  # slides nobody named: each is its own section
            parts[ident] = [(None, words) for words in slides]
    sections, order = _sections([part for ident in parts for part in parts[ident]])
    if arrangement:
        tags = {}
        for ident, own in parts.items():
            tags[ident] = [next(s['tag'] for s in sections if s['text'] == words and
                                s['tag'][0] == (_letter(name)[0] if name else 'v')) for name, words in own]
        order = _order(sections, [tag for ident in arrangement for tag in tags.get(ident, [])])
    return sections, order


def _tag(node):
    return node.tag.rsplit('}', 1)[-1] if isinstance(node.tag, str) else ''


def _all(node, name):
    return [n for n in node.iter() if _tag(n) == name]


def _propresenter_xml(root, name):
    version = int((re.match(r'\d', root.get('versionNumber') or '') or [0])[0])
    if version not in (4, 5, 6):
        raise Unreadable('this version of ProPresenter isn\'t one ALLive knows (4, 5, 6 and 7)')

    def words(slide):
        found = []
        for text in _all(slide, 'RVTextElement'):
            data = text.get('RTFData')
            if data is None:
                data = next((n.text for n in text.iter() if n.get('rvXMLIvarName') == 'RTFData'), None)
            if data:
                try:
                    found.append(rtf_text(base64.b64decode(data)).strip())
                except ValueError:
                    continue
        return '\n'.join(w for w in found if w)

    groups = [(g.get('uuid') or str(n), g.get('name') or '', [words(s) for s in _all(g, 'RVDisplaySlide')])
              for n, g in enumerate(_all(root, 'RVSlideGrouping'))]
    if not groups:
        groups = [('', '', [words(s) for s in _all(root, 'RVDisplaySlide')])]
    ids = {g[0] for g in groups}
    arrangements = _all(root, 'RVSongArrangement')
    chosen = root.get('selectedArrangementID') or root.get('chosenArrangement')
    arrangement = None
    picked = next((a for a in arrangements if chosen and a.get('uuid') == chosen), None)
    if picked is None and len(arrangements) == 1:
        picked = arrangements[0]
    if picked is not None:
        steps = [n.get('serialization-native-value') or (n.text or '').strip() for n in picked.iter()]
        arrangement = [s for s in steps if s in ids]
    sections, order = _slides_to_song(groups, arrangement)
    writers = next((root.get(k) for k in ('CCLIAuthor', 'author', 'CCLIArtistCredits', 'artist') if root.get(k)), '')
    owner = root.get('CCLIPublisher') or ''
    rights = root.get('CCLICopyrightInfo') or root.get('CCLICopyrightYear') or ''
    return _song(f'ProPresenter {version}', root.get('CCLISongTitle') or Path(name).stem, sections, order,
                 _names(writers), root.get('CCLISongNumber') or root.get('CCLILicenseNumber'),
                 f'{rights} {owner}' if owner not in rights else rights, root.get('notes') or '')


def _fields(data):
    """A protocol buffer message as {field number: [values]}. ValueError if it isn't one."""
    out, at, end = {}, 0, len(data)

    def number():
        nonlocal at
        value = shift = 0
        while True:
            if at >= end or shift > 63:
                raise ValueError('not a message')
            byte = data[at]
            at += 1
            value |= (byte & 127) << shift
            shift += 7
            if byte < 128:
                return value

    while at < end:
        key = number()
        field, kind = key >> 3, key & 7
        if not field:
            raise ValueError('not a message')
        if kind == 0:
            value = number()
        elif kind in (1, 5, 2):
            size = {1: 8, 5: 4}.get(kind) or number()
            value = data[at:at + size]
            if len(value) != size:
                raise ValueError('not a message')
            at += size
        else:
            raise ValueError('not a message')
        out.setdefault(field, []).append(value)
    return out


def _inside(message, *path):
    """Every message found by following field numbers down from a message."""
    found = [message]
    for field in path:
        found = [_fields(raw) for m in found for raw in m.get(field, []) if isinstance(raw, bytes)]
    return found


def _word(message, field):
    raw = message.get(field, [b''])[-1]
    return raw.decode('utf-8', 'replace') if isinstance(raw, bytes) else str(raw)


def _propresenter7(data, name):
    # Presentation: 3 name, 10 selected arrangement, 11 arrangements, 12 groups of cues, 13 cues, 14 CCLI
    show = _fields(data)
    if 13 not in show or 3 not in show:
        raise ValueError('not a ProPresenter 7 document')
    cues = {}
    for cue in _inside(show, 13):
        words = []
        for element in _inside(cue, 10, 23, 2, 1, 1, 1):  # action, slide, presentation, base slide, element, element
            for text in _inside(element, 13):
                words += [rtf_text(raw).strip() for raw in text.get(3, []) if isinstance(raw, bytes)]
        cues[_word((_inside(cue, 1) or [{}])[0], 1)] = '\n'.join(w for w in words if w)
    groups, seen = [], set()
    for n, group in enumerate(_inside(show, 12)):
        about = (_inside(group, 1) or [{}])[0]
        ids = [_word(i, 1) for i in _inside(group, 2)]
        seen.update(ids)
        groups.append((_word((_inside(about, 1) or [{}])[0], 1) or str(n), _word(about, 2),
                       [cues.get(i, '') for i in ids]))
    loose = [words for ident, words in cues.items() if ident not in seen]
    if loose:
        groups.append(('loose', '', loose))
    chosen = _word((_inside(show, 10) or [{}])[0], 1)
    arrangements = _inside(show, 11)
    picked = next((a for a in arrangements if chosen and _word((_inside(a, 1) or [{}])[0], 1) == chosen), None)
    if picked is None and len(arrangements) == 1:
        picked = arrangements[0]
    arrangement = [_word(i, 1) for i in _inside(picked, 3)] if picked else None
    sections, order = _slides_to_song(groups, arrangement)
    ccli = (_inside(show, 14) or [{}])[0]  # 1 writers, 3 title, 4 publisher, 5 year, 6 song number
    year, number = ccli.get(5, [0])[-1], ccli.get(6, [0])[-1]
    return _song('ProPresenter 7', _word(show, 3) or _word(ccli, 3) or Path(name).stem, sections, order,
                 _names(_word(ccli, 1)), number if isinstance(number, int) else '',
                 f'{year if isinstance(year, int) and year else ""} {_word(ccli, 4)}')


# ----- SongSelect -----------------------------------------------------------------------------------------------------

def _usr(text):
    """SongSelect's .usr (also .bin): one line for each thing, with "/t" and "/n" written out."""
    songs = []
    for piece in re.split(r'(?m)^(?=\[S )', text)[1:]:
        number = re.match(r'\[S\s*A?\s*(\d+)', piece)
        have = dict(re.findall(r'(?m)^(\w+)=(.*?)\s*$', piece))
        parts = []
        words = have.get('Words', '').split('/t')
        for name, body in zip(have.get('Fields', '').split('/t'), words):
            rows = body.replace('/n', '\n').replace(' | ', '\n').strip().split('\n')
            inner = re.fullmatch(r'\((.+?)\)?', rows[0].strip())
            if inner and len(rows) > 1 and _letter(name)[0] == 'o':
                if lyrics.heading(inner.group(1)):
                    name = inner.group(1)
                rows = rows[1:]
            parts.append((name, _clean('\n'.join(rows))))
        sections, order = _sections(parts)
        writers = have.get('Author', '')
        songs.append(_song('SongSelect', have.get('Title', ''), sections, order,
                           [_turn(a) for a in re.split(r'[|/]', writers)], number.group(1) if number else '',
                           have.get('Copyright', '').replace(' | ', ', ')))
    return songs


_CCLI_SONG = re.compile(r'^\s*CCLI\b(?!.*(licen[cs]e|lizenz|licen[cz]ia))\D*(\d{3,})', re.I)
_LEGAL = re.compile(r'songselect|terms of use|all rights reserved|ccli|www\.|for use solely|^note:', re.I)


def _songselect_text(text):
    """SongSelect's .txt: the title, the sections with their names, then a block about the song. None if it isn't."""
    lines = text.replace('\r\n', '\n').replace('\r', '\n').strip().split('\n')
    at = next((i for i, row in enumerate(lines) if _CCLI_SONG.match(row)), None)
    if at is None or not any(lyrics.heading(row.strip()) for row in lines[1:at]):
        return None
    start = at
    while start > 1 and lines[start - 1].strip():
        start -= 1
    if any(lyrics.heading(row.strip()) for row in lines[start:at]):
        start = at  # no blank line before it
    about = [row.strip() for row in lines[start:] if row.strip()]
    rights = [row for row in about if re.match(r'©|\(c\)|copyright', row, re.I)]
    writers = [row for row in about if row not in rights and not _LEGAL.search(row)]
    sections, order = _blocks('\n'.join(lines[1:start]))
    rights = re.split(r'\s*\(?(?:All rights reserved|Admin\.? by)', rights[0], flags=re.I)[0] if rights else ''
    return _song('SongSelect', lines[0], sections, order, _names(writers[0]) if writers else [],
                 _CCLI_SONG.match(lines[at]).group(2), rights)


def _text(text, name):
    song = _songselect_text(text)
    if song:
        return song
    chordpro = re.search(r'(?m)^\s*\{\s*(title|t|start_of_\w+|soc|sov|comment|c)\b', text)
    found = lyrics.parse_lyrics(text, keep_chords=bool(chordpro))
    sections = [{'tag': t.lower(), 'text': words} for t, words in found.verses]
    return _song('ChordPro' if chordpro else 'Text', lyrics.find_song_title(found, Path(name).stem), sections,
                 _order(sections, [t.lower() for t in found.order]), found.authors, found.ccli_number, found.copyright)


# ----- OpenSong and OpenLyrics ----------------------------------------------------------------------------------------

def _opensong(root, name):
    def have(tag):
        node = next((n for n in root if _tag(n).lower() == tag), None)
        return (node.text or '') if node is not None else ''
    groups, now, chords = [], ['v', {}], None
    for row in have('lyrics').replace('\r\n', '\n').replace('\r', '\n').split('\n'):
        if not row.strip() or row.startswith((';', '---', '-!!')):
            continue
        if row.startswith('.'):
            chords = [(m.start(), m.group()) for m in re.finditer(r'\S+', row[1:])]
            continue
        if row.startswith('['):
            now = [row[1:].split(']')[0].strip().lower(), {}]
            groups.append(now)
            continue
        if not groups:
            groups.append(now)
        number = row[0] if row[0].isdigit() else ''  # "1Amazing grace": line one of verse 1
        words = row[1:]
        for column, chord in reversed(chords or []):
            words = words.ljust(column)
            words = f'{words[:column]}[{chord}]{words[column:]}'
        chords = None
        words = re.sub(r'(?<=\w)_+(?=\w)|_', '', re.sub(r' ?- ?(?=_)', '', words))
        now[1].setdefault(number, []).append(re.sub(r'\s*\|\|\s*', f'\n{FORCED}\n', words).replace('|', '\n'))
    sections, called = [], {}
    for label, verses in groups:
        for number, rows in verses.items():
            match = re.match(r'([a-z\-\s]*)(\d*)', label)
            letter = {'': 'v', 't': 'e'}.get(match.group(1).strip()) or (
                match.group(1).strip() if match.group(1).strip() in 'vcbpieo' else _letter(match.group(1))[0])
            tag = letter + (match.group(2) or number or '1')
            text = _clean('\n'.join(rows))
            if not text:
                continue
            same = next((s for s in sections if s['tag'] == tag), None)
            if same:
                same['text'] += f'\n{FORCED}\n' + text
            else:
                sections.append({'tag': tag, 'text': text})
            called.setdefault(label + number, tag)
            called.setdefault(label, tag)
    order = [called.get(step) or called.get(step + '1') or step for step in have('presentation').lower().split()]
    folders = [t.split(':')[-1] for t in re.split(r'[;/]', have('theme') + ';' + have('alttheme')) if t.strip()]
    song = _song('OpenSong', have('title') or Path(name).stem, sections, _order(sections, order) if order else '',
                 _names(have('author')), have('ccli'), have('copyright'), alternate=have('aka'))
    song['themes'] = [_line(f) for f in folders]
    return song


def _openlyrics(root, name):
    about = next((n for n in root if _tag(n) == 'properties'), root)

    def texts(tag):
        return [''.join(n.itertext()).strip() for n in _all(about, tag)]

    def words(node):
        out = [node.text or '']
        for child in node:
            tag = _tag(child)
            if tag == 'br':
                out.append('\n')
            elif tag == 'chord':
                chord = child.get('name') or (child.get('root') or '') + (child.get('structure') or '') + (
                    '/' + child.get('bass') if child.get('bass') else '')
                out.append((f'[{chord}]' if chord else '') + words(child))
            elif tag == 'tag' and child.get('name') in STYLES:
                out.append('{%s}%s{/%s}' % (child.get('name'), words(child), child.get('name')))
            elif tag != 'comment':
                out.append(words(child))
            out.append(child.tail or '')
        return ''.join(out)

    ours = (root.get('createdIn') or '').startswith(MADE_BY)
    sections = []
    for verse in _all(root, 'verse'):
        text, joint = '', ''
        for lines in [n for n in verse if _tag(n) == 'lines']:
            rows = [n for n in lines if _tag(n) == 'line']  # OpenLyrics 0.7
            # in the file itself line ends mean nothing, <br/> does
            body = '\n'.join(words(r) for r in rows) if rows else re.sub(
                r'\s*\x01\s*', '\n', re.sub(r'\s*\n\s*', ' ', _with_marks(lines, words)))
            body = _clean(body)
            text += (joint if text and body else '') + body
            joint = f'\n{SOFT}\n' if lines.get('break') == 'optional' else f'\n{FORCED}\n' if ours else '\n'
        tag = re.sub(r'\s+', '', (verse.get('name') or 'v1').lower())
        if tag[0] not in 'vcbpieo':
            tag = 'o' + (re.search(r'\d+$', tag) or ['1'])[0]
        tag = tag if len(tag) > 1 else tag + '1'
        same = next((s for s in sections if s['tag'] == tag), None)
        if same and text:  # the same verse in another language goes under it
            same['text'] += '\n' + text
        elif text:
            sections.append({'tag': tag, 'text': text})
    have = {s['tag'] for s in sections}
    order = [t if t in have else t + '1' for t in ' '.join(texts('verseOrder')).lower().split()]
    titles = texts('title')
    return _song('OpenLyrics', titles[0] if titles else Path(name).stem, sections,
                 _order(sections, order) if order else '', texts('author'), ' '.join(texts('ccliNo')),
                 ' '.join(texts('copyright')), '\n'.join(texts('comment')), texts('theme'),
                 titles[1] if len(titles) > 1 else '')


def _with_marks(lines, words):
    """The words of a <lines>, with a mark for each <br/>, which the line ends in the file are not."""
    for node in lines.iter():
        for part in ('text', 'tail'):
            if getattr(node, part) and node is not lines or part == 'text' and node.text:
                setattr(node, part, re.sub(r'\s*\n\s*', ' ', getattr(node, part)))
    return words(lines).replace('\n', '\x01')


# ----- databases ------------------------------------------------------------------------------------------------------

def _query(data, work):
    with tempfile.TemporaryDirectory(prefix='allive-songs-', ignore_cleanup_errors=True) as folder:
        path = Path(folder) / 'songs.db'
        path.write_bytes(data)
        db = sqlite3.connect(str(path))
        try:
            db.text_factory = lambda raw: raw.decode('utf-8', 'replace')
            db.row_factory = sqlite3.Row
            return work(db)
        except sqlite3.Error:
            raise Unreadable('the database in it is damaged')
        finally:
            db.close()


def _columns(db, table):
    return {row['name'].lower() for row in db.execute(f'PRAGMA table_info({table})')}


def kind_of_database(data):
    """'easyworship songs', 'easyworship words', 'schedule', 'openlp' or None."""
    def look(db):
        tables = {row['name'].lower() for row in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        if 'presentation' in tables and 'resource_text' in tables:
            return 'schedule'
        if 'songs' in tables and 'authors_songs' in tables:
            return 'openlp'
        if 'word' in tables and 'words' in _columns(db, 'word'):
            return 'easyworship words'
        return 'easyworship songs' if 'song' in tables and 'title' in _columns(db, 'song') else None
    return _query(data, look)


def _easyworship_song(title, authors, rights, owner, ccli, rtf):
    sections, order = _blocks(rtf_text(rtf))
    rights = ', '.join(part for part in (_line(rights), f'Administered by {_line(owner)}' if owner else '') if part)
    return _song('EasyWorship', title, sections, order, _names(authors), ccli, rights)


def _easyworship6(songs, words):
    def rows(db):
        have = _columns(db, 'song')
        wanted = [c if c in have else f"'' AS {c}" for c in ('author', 'copyright', 'administrator', 'vendor_id')]
        return [tuple(r) for r in db.execute(f'SELECT rowid, title, {", ".join(wanted)} FROM song')]
    texts = _query(words, lambda db: {str(r['song_id']): r['words'] for r in db.execute('SELECT * FROM word')})
    return [_easyworship_song(title, who, rights, owner, ccli, texts.get(str(ident)) or '')
            for ident, title, who, rights, owner, ccli in _query(songs, rows)]


def _easyworship_schedule7(data):
    def work(db):
        songs = []
        for row in db.execute('SELECT rowid AS id, * FROM presentation WHERE presentation_type = 6').fetchall():
            row = dict(row)
            slides = [r['rtf'] or '' for r in db.execute(
                'SELECT rt.rtf AS rtf FROM element AS e JOIN slide AS s ON e.slide_id = s.rowid '
                'JOIN resource_text AS rt ON rt.resource_id = e.foreground_resource_id '
                'WHERE e.element_type = 6 AND e.element_style_type = 4 AND s.presentation_id = ? '
                'ORDER BY s.order_index', (row['id'],))]
            text = '\n\n'.join(rtf_text(s).strip() for s in slides)
            songs.append(_easyworship_song(row.get('title'), row.get('author'), row.get('copyright'),
                                           row.get('administrator'), row.get('reference_number'), text))
        return songs
    return _query(data, work)


def _easyworship_schedule(data):
    """EasyWorship 2009 and older (.ews)."""
    start = {b'  5': 56, b'  3': 48, b'1.6': 40}.get(data[35:38])
    if start is None:
        raise Unreadable('this version of an EasyWorship schedule isn\'t one ALLive knows')
    count, length = struct.unpack_from('<iH', data, start)
    songs = []

    def text(at, size):
        return data[at:at + size].split(b'\0')[0].decode('cp1252', 'replace').strip()
    for n in range(max(0, min(count, 2000))):
        at = start + 6 + n * length
        place, kind = struct.unpack_from('<i', data, at + 800)[0], struct.unpack_from('<i', data, at + 820)[0]
        if kind != 1:  # not a song
            continue
        size, = struct.unpack_from('<i', data, place)
        rtf = zlib.decompressobj().decompress(data[place + 4:place + 4 + max(0, size - 10)], 5_000_000)
        songs.append(_easyworship_song(text(at, 51), text(at + 307, 51), text(at + 358, 101), text(at + 459, 51),
                                       text(at + 1410, 11), rtf))
    return songs


def _paradox(db, memo):
    """EasyWorship 2009's Songs.DB (a Paradox table) with the words in Songs.MB."""
    record, header, block, first, count = struct.unpack_from('<hhxb8xh17xh', db)
    if header != 0x800 or not 1 <= block <= 4 or record < 1:
        raise Unreadable('this isn\'t an EasyWorship song database')
    page, = struct.unpack_from('<h', db, 106)
    encoding = {852: 'cp1250', 737: 'cp1253', 775: 'cp1257', 855: 'cp1251', 857: 'cp1254', 866: 'cp1251',
                869: 'cp1253', 862: 'cp1255', 874: 'cp874'}.get(page, 'cp1252')
    kinds = [struct.unpack_from('BB', db, 120 + n * 2) for n in range(count)]
    names = db[120 + count * 2 + 4 + count * 4 + 261:header].split(b'\0')[:count]
    places, at = {}, 0
    for name, (kind, size) in zip(names, kinds):
        places[name.decode('cp1252', 'replace')] = (at, size, kind)
        at += size
    if 'Title' not in places or 'Words' not in places:
        raise Unreadable('this isn\'t an EasyWorship song database (choose the one called Songs.DB)')

    def value(row, name):
        if name not in places:
            return b''
        at, size, kind = places[name]
        raw = row[at:at + size]
        if kind not in (0x0c, 0x0d):
            return raw.split(b'\0')[0]
        if not raw.strip(b'\0'):
            return b''
        start, length = struct.unpack_from('<II', raw, len(raw) - 10)
        part, start = start & 0xff, start & ~0xff
        if start >= len(memo):
            return b''
        if memo[start] == 2:
            start += 9
        elif memo[start] == 3 and part <= 63:
            start += memo[start + 12 + 5 * part] * 16
        else:
            return b''
        return memo[start:start + length]
    songs, seen, now = [], set(), first
    while now and now not in seen:
        seen.add(now)
        at = header + ((now & 0xffff) - 1) * 1024 * block
        if at + 6 > len(db):
            break
        now, extra = struct.unpack_from('<h2xh', db, at)
        for n in range((extra + record) // record):
            row = db[at + 6 + n * record:at + 6 + (n + 1) * record]
            title, who, rights, owner, ccli = (value(row, k).decode(encoding, 'replace') for k in (
                'Title', 'Author', 'Copyright', 'Administrator', 'Song Number'))
            if title.strip():
                rtf = value(row, 'Words').decode(encoding, 'replace')
                songs.append(_easyworship_song(title, who, rights, owner, ccli, rtf))
    return songs


def sections_of(xml):
    """OpenLP's own words of a song -> [{'tag', 'text'}]."""
    try:
        root = ElementTree.fromstring(re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f]', '', xml or ''))
    except ElementTree.ParseError:
        return []
    return [{'tag': re.sub(r'\s+', '', f'{(v.get("type") or "v").lower()[:1]}{(v.get("label") or "1").lower()}'),
             'text': v.text or ''} for v in root.iter('verse')]


def from_rows(songs, authors, topics):
    """Songs from the rows of an OpenLP song library: dictionaries of the songs table, (song id, writer) and
    (song id, folder)."""
    who, where = {}, {}
    for ident, name in authors:
        who.setdefault(ident, []).append(str(name or ''))
    for ident, name in topics:
        where.setdefault(ident, []).append(str(name or ''))
    found = []
    for row in songs:
        if row.get('temporary'):
            continue
        song = _song('OpenLP', row['title'], sections_of(row['lyrics']),
                     ' '.join((row.get('verse_order') or '').lower().split()),
                     [n for n in who.get(row['id'], []) if n.lower() != 'author unknown'], row.get('ccli_number'),
                     row.get('copyright'), row.get('comments'), where.get(row['id'], []), row.get('alternate_title'))
        song['id'] = row['id']
        found.append(song)
    return found


def _openlp(data):
    def work(db):
        songs = [dict(r) for r in db.execute('SELECT * FROM songs')]
        authors = [tuple(r) for r in db.execute('SELECT DISTINCT j.song_id, a.display_name FROM authors_songs AS j '
                                                'JOIN authors AS a ON a.id = j.author_id')]
        topics = [tuple(r) for r in db.execute('SELECT j.song_id, t.name FROM songs_topics AS j '
                                               'JOIN topics AS t ON t.id = j.topic_id')]
        return from_rows(songs, authors, topics)
    songs = _query(data, work)
    for song in songs:
        song.pop('id')
    return songs


# ----- any file -------------------------------------------------------------------------------------------------------

def _decode(data):
    for encoding in ('utf-8-sig', 'utf-16') if data[:2] in (b'\xff\xfe', b'\xfe\xff') else ('utf-8-sig',):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode('cp1252', 'replace')


def _xml(data, name):
    if b'<!ENTITY' in data:
        raise Unreadable('it isn\'t a song file')
    try:
        root = ElementTree.fromstring(data)
    except (ElementTree.ParseError, ValueError, LookupError):
        raise Unreadable('the file is damaged (its XML can\'t be read)')
    kind = _tag(root)
    if kind == 'RVPresentationDocument':
        return [_propresenter_xml(root, name)]
    if kind == 'song' and ('openlyrics' in root.tag or any(_tag(n) == 'properties' for n in root)):
        return [_openlyrics(root, name)]
    if kind == 'song':
        return [_opensong(root, name)]
    raise Unreadable(NOT_SONGS)


def _one(name, data):
    """The songs in one file that needs no other file."""
    start = data[:400].lstrip(b'\xef\xbb\xbf \t\r\n')
    suffix = Path(name).suffix.lower()
    if start.startswith(b'EasyWorship Schedule File'):
        return _easyworship_schedule(data)
    if start.startswith(b'<') or data[:4] in (b'\xff\xfe<\0', b'\xfe\xff\0<'):
        return _xml(data, name)
    if b'\0' not in data[:4000] or data[:2] in (b'\xff\xfe', b'\xfe\xff'):
        text = _decode(data)
        if re.search(r'(?m)^\[S ', text) and 'Words=' in text:
            return _usr(text)
        if suffix != '.pro' or re.match(r'\s*[{#]\S', text):
            return [_text(text, name)]
    try:
        return [_propresenter7(data, name)]
    except (ValueError, IndexError):
        raise Unreadable(NOT_SONGS)


def _own_tags(song):
    """Two sections with one name, or a name OpenLP can't have, get the next free one."""
    used, sections, renamed = set(), [], {}
    for section in song['sections']:
        tag = section['tag']
        if tag in used or not re.fullmatch(r'[vcbpieo](\d[\w.\-]{0,11}|[a-z]{1,2})', tag):
            letter, n = tag[0] if tag[:1] in tuple('vcbpieo') else 'o', 1
            taken = used | {s['tag'] for s in song['sections']}
            while f'{letter}{n}' in taken:
                n += 1
            renamed.setdefault(tag, f'{letter}{n}')
            tag = f'{letter}{n}'
        used.add(tag)
        sections.append(dict(section, tag=tag))
    order = [t if t in used else renamed.get(t, '') for t in song['order'].split()]
    return dict(song, sections=sections, order=' '.join(t for t in order if t))


_SKIP = re.compile(r'(^|/)(__MACOSX/|\.|~\$)|\.(png|jpe?g|gif|bmp|tiff?|mp4|mov|m4v|avi|wmv|mp3|wav|m4a|aac|ttf|otf|'
                   r'pdf|docx?|html?|css|js|json|ini|log|exe|dll|plist)$', re.I)


def _unpack(files):
    """The files themselves, with those in a zip taken out of it: [(name, bytes)], and [(name, why not)]."""
    out, problems, total = [], [], 0
    for name, data in files:
        if data[:4] != b'PK\x03\x04':
            out.append((name, data))
            continue
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                schedule = 'main.db' in archive.namelist()  # EasyWorship's .ewsx: its database, and pictures
                for info in archive.infolist():
                    if schedule and info.filename != 'main.db':
                        continue
                    if info.is_dir() or _SKIP.search(info.filename):
                        continue
                    total += info.file_size
                    if total > MAX_BYTES or len(out) > MAX_FILES:
                        raise Unreadable('there is too much in it for one time; send it in parts')
                    with archive.open(info) as inner:
                        inner._expected_crc = None  # EasyWorship writes wrong check sums
                        body = inner.read()
                    if body[:4] == b'PK\x03\x04' and not info.filename.lower().endswith(('.probundle', '.ewsx')):
                        continue  # a zip in a zip: only the ones programs make
                    if body[:4] == b'PK\x03\x04':
                        more, _ = _unpack([(info.filename, body)])
                        total += sum(len(b) for _, b in more)
                        out += more
                    else:
                        out.append((name if schedule else info.filename, body))
        except Unreadable as error:
            problems.append((name, str(error)))
        except (zipfile.BadZipFile, NotImplementedError, RuntimeError, zlib.error, EOFError, OSError):
            problems.append((name, 'it couldn\'t be unpacked'))
    return out, problems


def read(files):
    """Every song in these files, and a sentence for each file that couldn't be read."""
    files, problems = _unpack(files)
    songs, left, tables, paradox, memos = [], [], {}, [], {}

    def keep(name, work):
        try:
            found = work()
        except Unreadable as error:
            problems.append((name, str(error)))
            return
        except (ValueError, KeyError, IndexError, struct.error, zlib.error, sqlite3.Error, RecursionError, TypeError):
            problems.append((name, 'the file is damaged, or of a kind ALLive doesn\'t know'))
            return
        good = [dict(_own_tags(song), file=Path(name).name) for song in found if song['title'] and song['sections']]
        songs.extend(good)
        if not good:
            problems.append((name, 'no words were found in it'))
        elif len(found) > len(good):
            n = len(found) - len(good)
            problems.append(
                (name, f'{n} song{"" if n == 1 else "s"} without words {"was" if n == 1 else "were"} left out'))
    for name, data in files:
        folder, base = str(Path(name).parent), Path(name).name.lower()
        if data[:16] == b'SQLite format 3\0':
            try:
                kind = kind_of_database(data)
            except Unreadable as error:
                problems.append((name, str(error)))
                continue
            if kind in ('easyworship songs', 'easyworship words'):
                tables.setdefault(folder, {})[kind] = (name, data)
            elif kind == 'schedule':
                keep(name, lambda: _easyworship_schedule7(data))
            elif kind == 'openlp':
                keep(name, lambda: _openlp(data))
            elif Path(name).name == name:  # one of EasyWorship's other databases in a zip: nothing to say
                problems.append((name, NOT_SONGS))
        elif base.endswith('.db'):
            paradox.append((folder, name, data))
        elif base.endswith('.mb'):
            memos[(folder, Path(base).stem)] = data
        else:
            left.append((name, data))
    for pair in tables.values():
        if len(pair) == 2:
            name = pair['easyworship songs'][0]
            keep(name, lambda: _easyworship6(pair['easyworship songs'][1], pair['easyworship words'][1]))
        else:
            name = next(iter(pair.values()))[0]
            other = 'SongWords.db' if 'easyworship songs' in pair else 'Songs.db'
            problems.append((name, f'EasyWorship keeps the words in a second file: choose {other} together with it'))
    for folder, name, data in paradox:
        memo = memos.get((folder, Path(name).stem.lower()))
        if memo is None:
            if Path(name).name.lower() == 'songs.db' or not folder.strip('.'):
                problems.append((name, 'EasyWorship keeps the words in a second file: choose Songs.MB together '
                                       'with it'))
        elif Path(name).stem.lower() == 'songs' or len(paradox) == 1:
            keep(name, lambda: _paradox(data, memo))
    for name, data in left:
        keep(name, lambda: _one(name, data))
    return songs, [f'{Path(name).name}: {why}.' for name, why in problems]


# ----- writing --------------------------------------------------------------------------------------------------------

_MARKUP = re.compile(r'\{/?[a-z0-9]{1,3}\}', re.I)
_CHORD = re.compile(r'\[([A-G][#b♯♭]?[^\]\s\[]{0,12})\]')
SECTION = {'v': 'Verse', 'c': 'Chorus', 'b': 'Bridge', 'p': 'Pre-Chorus', 'i': 'Intro', 'e': 'Ending', 'o': 'Misc'}


def to_text(song):
    """The song as plain text, laid out as SongSelect does, which ProPresenter, EasyWorship and others can import."""
    out = [song['title']]
    for section in song['sections']:
        words = _CHORD.sub('', _MARKUP.sub('', section['text']))
        words = '\n'.join(r for r in _clean(words).split('\n') if r not in (FORCED, SOFT))
        out += ['', f'{SECTION.get(section["tag"][0], "Misc")} {section["tag"][1:]}', words]
    about = [' | '.join(song['authors'])] if song['authors'] else []
    if song['ccli']:
        about.append(f'CCLI Song # {song["ccli"]}')
    if song['copyright']:
        about.append(f'© {song["copyright"]}')
    return '\r\n'.join('\n'.join(out + ([''] + about if about else []) + ['']).split('\n'))


def to_openlyrics(song):
    """The song as an OpenLyrics file: OpenLP and other programs read it, with chords, slides and the order."""
    def lines(text):
        text = re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f]', '', text)
        body = escape(text)
        body = _CHORD.sub(lambda m: f'<chord name={quoteattr(m.group(1))}/>', body)
        styled = re.sub(r'\{(/?)([a-z0-9]{1,3})\}', lambda m: '' if m.group(2) not in STYLES else
                        '</tag>' if m.group(1) else f'<tag name="{m.group(2)}">', body)
        styled = styled.strip('\n').replace('\n', '<br/>')
        try:
            ElementTree.fromstring(f'<x>{styled}</x>')
            return styled
        except ElementTree.ParseError:  # a colour that isn't closed
            return _MARKUP.sub('', body).strip('\n').replace('\n', '<br/>')

    def tag(name, text, extra=''):
        text = re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f]', '', str(text))
        return f'<{name}{extra}>{escape(text)}</{name}>'
    about = ['<titles>' + tag('title', song['title']) + (tag('title', song['alternate']) if song['alternate'] else '')
             + '</titles>']
    if song['authors']:
        about.append('<authors>' + ''.join(tag('author', a) for a in song['authors']) + '</authors>')
    if song['copyright']:
        about.append(tag('copyright', song['copyright']))
    if song['ccli']:
        about.append(tag('ccliNo', song['ccli']))
    if song['order']:
        about.append(tag('verseOrder', song['order']))
    if song['folders']:
        about.append('<themes>' + ''.join(tag('theme', f) for f in song['folders']) + '</themes>')
    if song['comments']:
        about.append('<comments>' + tag('comment', song['comments']) + '</comments>')
    verses = []
    for section in song['sections']:
        pieces = re.split(r'\n?(\[--\}\{--\]|\[---\])\n?', section['text'])
        shown = ''
        for n in range(0, len(pieces), 2):
            soft = n + 1 < len(pieces) and pieces[n + 1] == SOFT
            shown += f'<lines{" break=" + chr(34) + "optional" + chr(34) if soft else ""}>{lines(pieces[n])}</lines>'
        verses.append(f'<verse name={quoteattr(section["tag"])}>{shown}</verse>')
    return ('<?xml version="1.0" encoding="UTF-8"?>\n<song xmlns="http://openlyrics.info/namespace/2009/song" '
            f'version="0.8" createdIn="{MADE_BY}" modifiedIn="{MADE_BY}">\n<properties>\n' + '\n'.join(about) +
            '\n</properties>\n<lyrics>\n' + '\n'.join(verses) + '\n</lyrics>\n</song>\n')


WRITERS = {'openlyrics': (to_openlyrics, '.xml'), 'text': (to_text, '.txt')}


def file_name(title):
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', ' ', title)
    name = ' '.join(name.split()).strip(' .')
    while len(name.encode('utf-8')) > 180:  # Khmer letters are three bytes each; a name may have 255
        name = name[:-1]
    if re.fullmatch(r'(con|prn|aux|nul|com\d|lpt\d)', name, re.I):
        name += '_'
    return name or 'Song'


def write_zip(songs, kind):
    """A zip with a file for each song."""
    write, suffix = WRITERS[kind]
    out, used = io.BytesIO(), set()
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as archive:
        for song in songs:
            base = name = file_name(song['title'])
            n = 1
            while name.lower() in used:
                n += 1
                name = f'{base} ({n})'
            used.add(name.lower())
            archive.writestr(name + suffix, _encode(write(song), kind))
    return out.getvalue()


def _encode(text, kind):
    return text.encode('utf-8-sig' if kind == 'text' else 'utf-8')  # Windows programs need the mark to see Khmer


def write_one(song, kind):
    write, suffix = WRITERS[kind]
    return file_name(song['title']) + suffix, _encode(write(song), kind)
