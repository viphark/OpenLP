"""
The "Check song library" report. Read-only: it lists what to tidy up, it never changes a song.

No OpenLP imports; ``openlp_songs.py`` turns OpenLP's songs into ``SongInfo`` for this module.
"""
import re
from dataclasses import dataclass, field
from datetime import date
from typing import Dict, List, Tuple

from .lyrics import is_chord_line

# Beyond this a verse probably won't fit on one slide at a readable size; OpenLP then splits it wherever it runs out
# of room, which is often mid-sentence. "[---]" tells OpenLP where to split instead.
MAX_LINES_PER_SLIDE = 6
MAX_LINE_LENGTH = 60

_REPEAT_NOTE = re.compile(r'(?:\bx\s*\d\b|\b\d\s*x\b|\(\s*repeat|\brepeat\s+(?:chorus|verse|bridge|x)|'
                          r'^\s*\(?(?:chorus|bridge|verse \d|pre-?chorus)\)?\s*$)', re.IGNORECASE | re.MULTILINE)


@dataclass
class SongInfo:
    title: str
    verses: List[Tuple[str, str]]  # [('v1', text), ...]
    verse_order: str = ''
    ccli_number: str = ''
    copyright: str = ''


@dataclass
class LibraryReport:
    song_count: int = 0
    problems: Dict[str, List[str]] = field(default_factory=dict)  # song title -> problems

    def add(self, title: str, problem: str):
        self.problems.setdefault(title, []).append(problem)

    @property
    def text(self) -> str:
        lines = [f'Song library check — {date.today():%d %B %Y}',
                 f'{self.song_count} songs checked, {len(self.problems)} need attention.', '']
        if not self.problems:
            return '\n'.join(lines + ['Everything looks good.'])
        lines += ['Fix these in OpenLP: find the song in the Songs list, then Edit.', '']
        for title in sorted(self.problems, key=str.lower):
            lines.append(title)
            lines += [f'   • {problem}' for problem in self.problems[title]]
        lines += ['', 'Tips:',
                  '• Verse order: in the song editor, fill in "Verse order", e.g. V1 C V2 C B C.',
                  '• Long verses: put [---] on its own line where you want the slide to split.',
                  '• Duplicates: Tools > Find Duplicate Songs compares the lyrics of every song.']
        return '\n'.join(lines)


def _clean_title(title: str) -> str:
    return re.sub(r'[^a-z0-9]', '', title.lower())


def check_library(songs: List[SongInfo]) -> LibraryReport:
    report = LibraryReport(song_count=len(songs))
    by_title = {}
    for song in songs:
        by_title.setdefault(_clean_title(song.title), []).append(song.title)
        tags = [tag for tag, _ in song.verses]
        letters = {tag[0] for tag in tags}

        if not song.verse_order.strip() and (letters & {'c', 'b', 'p'}) and len(tags) > 1:
            report.add(song.title, 'No verse order, so choruses only show once. Add one, e.g. '
                                   + _suggest_order(tags) + '.')

        for tag, text in song.verses:
            name = _verse_name(tag)
            lines = [line for line in text.split('\n') if line.strip() and line.strip() != '[---]']
            if len(lines) > MAX_LINES_PER_SLIDE and '[---]' not in text:
                report.add(song.title, f'{name} has {len(lines)} lines; it will split wherever it runs out of '
                                       f'room. Add [---] where it should split.')
            if any(len(line) > MAX_LINE_LENGTH for line in lines):
                report.add(song.title, f'{name} has very long lines that will wrap; consider shorter lines.')
            if _REPEAT_NOTE.search(text):
                report.add(song.title, f'{name} has a note like "x2" or "Repeat chorus" in the lyrics; it will '
                                       f'show on screen. Use the verse order instead.')
            chord_lines = sum(1 for line in lines if is_chord_line(line))
            if chord_lines:
                report.add(song.title, f'{name} has chord letters on {chord_lines} line(s) that will show on '
                                       f'screen.')

        if not song.ccli_number.strip():
            report.add(song.title, 'No CCLI number (needed for accurate CCLI reports).')
        if not song.copyright.strip():
            report.add(song.title, 'No copyright details.')

    for titles in by_title.values():
        if len(titles) > 1:
            for title in titles:
                report.add(title, f'{len(titles)} songs have this title; delete the extra copy if it\'s the same '
                                  f'song.')
    return report


def _verse_name(tag: str) -> str:
    names = {'v': 'Verse', 'c': 'Chorus', 'b': 'Bridge', 'p': 'Pre-Chorus', 'i': 'Intro', 'e': 'Ending',
             'o': 'Other'}
    return f'{names.get(tag[:1].lower(), "Part")} {tag[1:]}'.strip()


def _suggest_order(tags: List[str]) -> str:
    """A typical order: each verse followed by the chorus, bridge before the final chorus."""
    verses = [t for t in tags if t[0] == 'v']
    chorus = next((t for t in tags if t[0] == 'c'), None)
    pre = next((t for t in tags if t[0] == 'p'), None)
    bridge = next((t for t in tags if t[0] == 'b'), None)
    order = []
    for verse in verses or ['']:
        order += [v for v in (verse, pre, chorus) if v]
    if bridge:
        order += [bridge] + ([chorus] if chorus else [])
    return ' '.join(t.upper() for t in order) or ' '.join(t.upper() for t in tags)
