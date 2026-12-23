"""
Turning pasted lyrics (from Google Lens, a lyrics website, an email, a SongSelect text download) into an OpenLP song.

No OpenLP or Qt imports, so it can be tested on its own. It:

* finds section headings ("Verse 1", "[Chorus]", "Pre-Chorus:", "Bridge x2"...) and turns them into OpenLP verse tags
* removes chord lines ("G   D/F#   Em   C") and inline chords ("[G]Amazing [D]grace"), or, for a chord chart
  (``keep_chords``), puts each chord line's chords into the lyric line under it as OpenLP inline chords
* turns "x2", "Repeat chorus" and "(Chorus)" notes into the verse order instead of leaving them on screen
* picks up the title, CCLI number, copyright and writers from SongSelect-style text
* explains anything it had to guess, so the operator can check before saving
"""
import re
from dataclasses import dataclass, field
from typing import List, Optional, Tuple

# OpenLP's verse tags (openlp.plugins.songs.lib.VerseType.tags)
VERSE, CHORUS, BRIDGE, PRE_CHORUS, INTRO, ENDING, OTHER = 'v', 'c', 'b', 'p', 'i', 'e', 'o'
TAG_NAMES = {VERSE: 'Verse', CHORUS: 'Chorus', BRIDGE: 'Bridge', PRE_CHORUS: 'Pre-Chorus', INTRO: 'Intro',
             ENDING: 'Ending', OTHER: 'Other'}

_SECTION_WORDS = [
    (r'pre[\s-]?chorus|pre|lift|channel|build', PRE_CHORUS),
    (r'chorus|refrain|ch|chor|បន្ទរ', CHORUS),
    (r'verse|vs|v|វគ្គ', VERSE),
    (r'bridge|br', BRIDGE),
    (r'intro', INTRO),
    (r'outro|ending|end|tag|coda', ENDING),
    (r'interlude|instrumental|turnaround|vamp|post[\s-]?chorus|misc', OTHER),
]
_REPEAT = r'(?:\(?\s*(?:x|×)\s*(\d+)\s*\)?|\(?\s*(\d+)\s*(?:x|×)\s*\)?)'
_HEADING = re.compile(
    r'^[\[\(\{<]?\s*(?:repeat\s+)?(?P<word>' + '|'.join(w for w, _ in _SECTION_WORDS) + r')\.?\s*(?P<num>\d+)?'
    r'\s*[\]\)\}>]?\s*[:.\-–—]*\s*(?:' + _REPEAT + r')?\s*[:.]?\s*$', re.IGNORECASE)
_REPEAT_ONLY_NOTE = re.compile(r'^\(?\s*repeat\s*\)?\s*' + _REPEAT + r'?\s*$', re.IGNORECASE)
_TRAILING_REPEAT = re.compile(r'\s*[\(\[]?\s*(?:x|×)\s*(\d+)\s*[\)\]]?\s*$|\s*[\(\[]\s*(\d+)\s*(?:x|×)\s*[\)\]]\s*$',
                              re.IGNORECASE)

_CHORD = re.compile(r'^\(?[A-G](?:#|b|♯|♭)?(?:maj|min|m|M|sus|dim|aug|add|°|ø|\+|-)?\d{0,2}'
                    r'(?:(?:sus|add|maj|b|#)\d{1,2})*(?:\([^)]*\))?(?:/[A-G](?:#|b|♯|♭)?)?\)?$')
_CHORD_FILLER = re.compile(r'^(?:\||/|//|-|–|\.+|\(?(?:x|×)\d+\)?|\(?\d+(?:x|×)\)?|n\.?c\.?|\(|\)|%)$',
                           re.IGNORECASE)
_INLINE_CHORD = re.compile(r'\[[A-G][^\]\s]{0,9}\]')

_CCLI_SONG = re.compile(r'ccli\s*(?:song)?\s*(?:#|no\.?|number|nr\.?)\s*:?\s*(\d{3,})', re.IGNORECASE)
_CCLI_LICENCE = re.compile(r'ccli\s*licen[cs]e', re.IGNORECASE)
_COPYRIGHT = re.compile(r'^\s*(?:©|\(c\)|copyright\b)', re.IGNORECASE)
_SONGSELECT_TERMS = re.compile(r'songselect|terms of use|all rights reserved|used by permission|www\.ccli\.com',
                               re.IGNORECASE)
_WRITERS = re.compile(r'^\s*(?:words\s*(?:and|&)\s*music\s*(?:by\b)?|written\s*by\b|writers?\s*:|by\s*:)\s*:?\s*(.+)$',
                      re.IGNORECASE)
_BY = re.compile(r'^\s*by\s+(.+)$', re.IGNORECASE)  # only right under the title: "By Your side" is a lyric
# "Key: G", "Tempo 72", "Time 4/4", "Capo 2"; not "Time after time"
_KEY_TEMPO = re.compile(r'^\s*(?:(?:key|tempo|time|bpm|capo)\s*[:=]\s*\S.*|key\s+(?:of\s+)?[A-G][#b♯♭]?m?|'
                        r'(?:tempo|time|bpm|capo)\s+\d[\d/]*(?:\s*bpm)?)\s*$', re.IGNORECASE)


@dataclass
class ParsedSong:
    title: str = ''
    verses: List[Tuple[str, str]] = field(default_factory=list)  # [('v1', 'line\nline'), ('c1', ...)]
    order: List[str] = field(default_factory=list)                # ['v1', 'c1', 'v2', 'c1', ...]
    ccli_number: str = ''
    copyright: str = ''
    authors: List[str] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)                # things the operator should check

    @property
    def order_text(self) -> str:
        return ' '.join(tag.upper() for tag in self.order)

    def preview(self) -> str:
        """Plain-text preview, as it will appear in OpenLP."""
        lines = [f'Title: {self.title or "(none — please type one)"}', f'Order: {self.order_text}']
        if self.ccli_number:
            lines.append(f'CCLI: {self.ccli_number}')
        if self.authors:
            lines.append(f'Writers: {", ".join(self.authors)}')
        if self.copyright:
            lines.append(f'Copyright: {self.copyright}')
        for tag, text in self.verses:
            lines += ['', f'[{TAG_NAMES[tag[0]]} {tag[1:]}]', text]
        return '\n'.join(lines)


def is_chord_line(line: str) -> bool:
    """'G  D/F#  Em7  Csus2' or '| G | D |' -> True. 'Amazing grace' -> False."""
    tokens = line.replace('|', ' | ').split()
    if not tokens or not all(_CHORD.match(t) or _CHORD_FILLER.match(t) for t in tokens):
        return False
    # Needs at least one real chord, or "N.C." (no chord); a line of just "|" or "x2" isn't a chord line
    return any(_CHORD.match(t) or re.fullmatch(r'n\.?c\.?', t, re.IGNORECASE) for t in tokens)


def heading(line: str):
    """(tag, number or None, repeat count) if the line is a section heading, else None."""
    match = _HEADING.match(line.strip())
    if not match:
        return None
    word = match.group('word').lower()
    # A lone 'v'/'ch'/'br' etc. is only a heading if something marks it as one (number, bracket or colon)
    if len(word) <= 2 and not (match.group('num') or re.search(r'[\[\]\(\):]', line)):
        return None
    tag = next(tag for pattern, tag in _SECTION_WORDS if re.fullmatch(pattern, word, re.IGNORECASE))
    repeat = int(match.group(3) or match.group(4) or 1)
    return tag, (int(match.group('num')) if match.group('num') else None), repeat


_CHORDPRO_TITLE = re.compile(r'^\s*\{\s*(?:title|t)\s*:\s*(.+?)\s*\}\s*$', re.IGNORECASE)
_CHORDPRO_HEADING = re.compile(r'^\s*\{\s*(?:comment|c|ci|start_of_|so)(?:\s*:\s*|_?)([^}]*)\}\s*$', re.IGNORECASE)
_CHORDPRO_ABOUT = re.compile(r'^\s*\{\s*(?:meta\s*:\s*)?(lyricist|composer|artist|author|ccli|copyright)'
                             r'\s*[:\s]\s*(.+?)\s*\}\s*$', re.IGNORECASE)
_SECTION_ENDS = '\x1e'  # a line of our own: what follows doesn't belong to the section before it
_CHORDPRO_OTHER = re.compile(r'^\s*\{[^}]*\}\s*$')


def _chordpro(lines: List[str], song: ParsedSong) -> List[str]:
    """ChordPro files: {title: ...} becomes the title, {c: Chorus} / {start_of_chorus} headings, other {...} go."""
    out = []
    for at, line in enumerate(lines):
        about = _CHORDPRO_ABOUT.match(line)
        if about:
            what, value = about.group(1).lower(), about.group(2)
            if what == 'ccli':
                song.ccli_number = re.sub(r'\D', '', value)
            elif what == 'copyright':
                song.copyright = value
            else:
                song.authors += [a for a in _split_authors(value) if a not in song.authors]
            continue
        title = _CHORDPRO_TITLE.match(line)
        if title:
            song.title = song.title or title.group(1)
            continue
        named = _CHORDPRO_HEADING.match(line)
        if named:
            text = named.group(1).strip()
            if text.lower() in ('c', 'oc', 'chorus'):
                text = 'Chorus'
            elif text.lower() in ('v', 'ov', 'verse'):
                text = 'Verse'
            elif text.lower() in ('b', 'ob', 'bridge'):
                text = 'Bridge'
            if heading(text):
                out.append(text)
                # "{c: Chorus}" alone: the chorus again, and the next words are a verse
                if not re.match(r'\s*\{\s*(?:start_of|so)', line) and not ''.join(lines[at + 1:at + 2]).strip():
                    out.append(_SECTION_ENDS)
            continue
        if re.match(r'\s*\{\s*(?:end_of_|eo[cvb]\b)', line, re.IGNORECASE):
            out.append(_SECTION_ENDS)
            continue
        if _CHORDPRO_OTHER.match(line):
            continue
        out.append(line)
    return out


def _chord_tokens(line: str):
    """[(column, chord)] for each real chord in a chord line."""
    return [(m.start(), m.group(0).strip('()')) for m in re.finditer(r'\S+', line) if _CHORD.match(m.group(0))]


def merge_chord_lines(lines: List[str]) -> Tuple[List[str], int]:
    """
    Chords written above the lyrics ("G       D/F#") go into the lyric line below at the same column, as OpenLP's
    inline chords ("[G]Way maker, [D/F#]miracle worker"). Returns the lines and how many chord-only lines (intros,
    instrumentals) were left out, as OpenLP can't show a line of chords without words.
    """
    out, dropped, i = [], 0, 0
    while i < len(lines):
        line = lines[i].expandtabs(4)
        if line.strip() and is_chord_line(line):
            below = lines[i + 1].expandtabs(4) if i + 1 < len(lines) else ''
            if below.strip() and not is_chord_line(below) and not heading(below.strip()):
                merged = below.rstrip()
                tokens = _chord_tokens(line)
                past_end = [chord for column, chord in tokens if column >= len(merged)]
                for column, chord in reversed([t for t in tokens if t[0] < len(merged)]):
                    merged = merged[:column] + f'[{chord}]' + merged[column:]
                if past_end:
                    merged += ' ' + ' '.join(f'[{chord}]' for chord in past_end)
                out.append(merged)
                i += 2
                continue
            dropped += 1
            i += 1
            continue
        out.append(lines[i])
        i += 1
    return out, dropped


def _clean_line(line: str, keep_chords: bool = False) -> str:
    if not keep_chords:
        line = _INLINE_CHORD.sub('', line)
    line = re.sub(r'[ \t]{2,}', ' ', line)
    return line.strip()


def _split_metadata(lines: List[str], song: ParsedSong) -> List[str]:
    """Pull out CCLI number, copyright, writers and SongSelect boilerplate; return the remaining lines."""
    kept = []
    writers_next = False
    for line in lines:
        stripped = line.strip()
        ccli = _CCLI_SONG.search(stripped)
        if ccli:
            song.ccli_number = ccli.group(1)
            writers_next = True  # SongSelect: the writers are on the next line
            continue
        if writers_next and stripped:
            writers_next = False
            if not (_COPYRIGHT.match(stripped) or _CCLI_LICENCE.search(stripped)):
                song.authors = _split_authors(stripped)
                continue
        if _CCLI_LICENCE.search(stripped) or _SONGSELECT_TERMS.search(stripped) and not _COPYRIGHT.match(stripped):
            continue
        if _COPYRIGHT.match(stripped):
            text = re.sub(r'^\s*(?:©|\(c\)|copyright)\s*', '', stripped, flags=re.IGNORECASE)
            song.copyright = re.split(r'\s*(?:All rights reserved|Used by permission)', text,
                                      flags=re.IGNORECASE)[0].strip(' .,;')
            continue
        under_title = kept and kept[-1].strip() and sum(1 for k in kept if k.strip()) == 1
        writers = _WRITERS.match(stripped) or (under_title and _BY.match(stripped))
        if writers:
            song.authors = _split_authors(writers.group(1))
            continue
        if _KEY_TEMPO.match(stripped):
            continue
        kept.append(line)
    # SongSelect puts the writers on the line straight after the CCLI number, as "Name | Name | Name"
    if not song.authors:
        for line in kept[::-1][:4]:
            if line.count('|') >= 1 and not is_chord_line(line):
                song.authors = _split_authors(line)
                kept.remove(line)
                break
    return kept


def _split_authors(text: str) -> List[str]:
    parts = re.split(r'\s*(?:\||,|;|&|\band\b)\s*', text.strip())
    return [p.strip() for p in parts if p.strip() and not p.strip().isdigit()]


def parse_lyrics(text: str, title: str = '', keep_chords: bool = False) -> ParsedSong:
    song = ParsedSong(title=title.strip())
    text = text.replace('\r\n', '\n').replace('\r', '\n').replace('​', '').replace('﻿', '')
    lines = [line.rstrip() for line in text.split('\n')]
    lines = _chordpro(lines, song)
    lines = _split_metadata(lines, song)
    if keep_chords:
        lines, dropped = merge_chord_lines(lines)
        if dropped:
            song.notes.append(f'Left out {dropped} line{"s" if dropped != 1 else ""} with chords but no words '
                              '(intro or instrumental): the projector can\'t show those.')

    # Remove chord lines; remember if we did, for the notes
    removed_chords = sum(1 for line in lines if line.strip() and is_chord_line(line))
    lines = [line for line in lines if not (line.strip() and is_chord_line(line))]
    if removed_chords:
        song.notes.append(f'Removed {removed_chords} chord line{"s" if removed_chords != 1 else ""}.')

    # Title: the first line, if it comes before any heading and isn't itself lyrics in a block
    non_empty = [i for i, line in enumerate(lines) if line.strip()]
    if not song.title and non_empty:
        first = non_empty[0]
        next_is_gap = first + 1 >= len(lines) or not lines[first + 1].strip() or heading(lines[first + 1])
        if not heading(lines[first]) and next_is_gap and len(lines[first]) <= 60:
            song.title = _clean_line(lines[first])  # never a chord in a title
            lines = lines[first + 1:]
    if not song.title:
        song.notes.append('No title found. Please type the title.')

    # Walk the lines, building sections
    sections = []  # [(tag letter, number or None, repeat, [lines], had_heading)]
    current = None
    for raw in lines:
        if raw == _SECTION_ENDS:
            current = None
            continue
        line = raw.strip()
        found = heading(line) if line else None
        if found:
            current = [found[0], found[1], found[2], [], True]
            sections.append(current)
            continue
        if not line:
            if current is not None and current[3]:
                current = None  # blank line ends a section; the next block starts a new one
            continue
        if _REPEAT_ONLY_NOTE.match(line):
            if sections:
                sections.append([None, None, int(_REPEAT_ONLY_NOTE.match(line).group(1) or
                                                 _REPEAT_ONLY_NOTE.match(line).group(2) or 1), [], False])
            current = None
            continue
        if current is None:
            # Lyrics with no heading: a verse, unless it follows a heading-less block of the same text (handled below)
            current = [None, None, 1, [], False]
            sections.append(current)
        trailing = _TRAILING_REPEAT.search(line)
        if trailing and len(line) > trailing.end() - trailing.start():
            line = line[:trailing.start()].rstrip(' ,')
            song.notes.append(f'Removed a repeat mark from "{line}". If that line should show twice, edit the slide.')
        cleaned = _clean_line(line, keep_chords)
        if cleaned:
            current[3].append(cleaned)

    _build_verses(sections, song)
    if not song.verses:
        song.notes.append('No lyrics found.')
    elif not any(s[4] for s in sections if s[0] is not None or s[3]):
        song.notes.append('No headings like "Verse 1" or "Chorus" were found, so each block became a verse. '
                          'Check the order.')
    return song


def _build_verses(sections, song: ParsedSong):
    counts = {}
    by_text = {}          # lyrics text -> tag, so a repeated chorus is shown once and reused in the order
    by_heading = {}       # ('c', None) / ('v', 2) -> tag, for "Chorus" written again with no lyrics
    last_tag = None
    for letter, number, repeat, body, had_heading in sections:
        if letter is None and not body:
            # "Repeat" / "x2" note on its own line: repeat the previous section
            if last_tag:
                song.order += [last_tag] * repeat
            continue
        text = '\n'.join(body)
        if not body:
            # Heading with no lyrics: "Chorus" again means repeat it; an empty "Intro"/"Instrumental" is skipped
            tag = by_heading.get((letter, number)) or by_heading.get((letter, None))
            if tag is None and letter in (VERSE, CHORUS, BRIDGE, PRE_CHORUS):
                tag = next((t for t in reversed(song.order) if t[0] == letter), None)
            if tag:
                song.order += [tag] * repeat
                last_tag = tag
            continue
        if text in by_text:
            tag = by_text[text]
        else:
            letter = letter or VERSE
            if number is None or f'{letter}{number}' in dict(song.verses):
                counts[letter] = counts.get(letter, 0) + 1
                number = counts[letter]
                while f'{letter}{number}' in dict(song.verses):
                    number += 1
                    counts[letter] = number
            else:
                counts[letter] = max(counts.get(letter, 0), number)
            tag = f'{letter}{number}'
            song.verses.append((tag, text))
            by_text[text] = tag
        by_heading.setdefault((letter, number), tag)
        by_heading.setdefault((letter, None), tag)
        song.order += [tag] * repeat
        last_tag = tag


def find_song_title(parsed: ParsedSong, file_stem: Optional[str] = None) -> str:
    """Title to use for a file import: the parsed title, else the file name."""
    return parsed.title or (file_stem or '').replace('_', ' ').strip()
