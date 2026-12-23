"""
Finding songs that are in the library twice (no OpenLP code, easy to test).

Songs are compared by their words, not their titles: "Amazing Grace" and "Amazing Grace (My Chains Are Gone)" may
share a verse or be the same song, and a Khmer translation has the same title and CCLI number but other words. Khmer is
written without spaces between words, so nothing here depends on words: only on runs of letters. The order of the
sections, capitals, punctuation, chords, colours and spaces (also invisible ones) make no difference.
"""
import re
import unicodedata
from collections import Counter

RUN = 6            # letters in a run
NEARLY = 0.75      # so much of all their runs in common: the same song with a few different words
INSIDE = 0.85      # so much of the shorter song is in the longer one
ENOUGH = 40        # runs a song needs before "it's inside another" means something
FEWER = 4          # one run in so many is used to look for pairs, which is quicker; all of them to compare
COMMON = 150       # a run in more songs than this ("hallelujah") doesn't help to find pairs

_MARKS = re.compile(r'\[[^\]\n]*\]|\{/?[a-z0-9]+\}|\[--\}\{--\]', re.I)


def letters(text):
    """Only the letters, vowel signs and numbers. (Khmer vowels are "marks", which \\w leaves out.)"""
    text = unicodedata.normalize('NFKC', text).casefold()
    return ''.join(c for c in text if unicodedata.category(c)[0] in 'LMN' and c not in '\u17b4\u17b5')


class Print:
    """What is compared of a song."""

    def __init__(self, song):
        self.sections = sorted({letters(_MARKS.sub('', s['text'])) for s in song['sections']} - {''})
        self.runs = {s[i:i + RUN] for s in self.sections for i in range(max(1, len(s) - RUN + 1))}
        self.marks = {r for r in self.runs if not hash(r) % FEWER}
        self.title = letters(re.sub(r'\([^)]*\)', '', song['title'])) or letters(song['title'])
        self.ccli = str(song.get('ccli') or '')


def compare(one, two):
    """'same', 'nearly', 'part' (one has all the other's words, and more), 'title', 'ccli' or None; and how much of
    the words they share (0 to 1)."""
    if one.sections and one.sections == two.sections:
        return 'same', 1.0
    shared = len(one.runs & two.runs)
    everything = len(one.runs) + len(two.runs) - shared
    alike = shared / everything if everything else 0.0
    least = min(len(one.runs), len(two.runs))
    if one.runs == two.runs and one.runs:
        return 'same', 1.0
    if alike >= NEARLY:
        return 'nearly', alike
    if least >= ENOUGH and shared / least >= INSIDE:
        return 'part', alike
    if one.title and one.title == two.title:
        return 'title', alike
    if one.ccli and one.ccli == two.ccli:
        return 'ccli', alike
    return None, alike


class Index:
    """Finds the songs worth comparing with a song, without comparing it with every one."""

    def __init__(self, prints):
        self.prints = list(prints)
        self.marks, self.keys = {}, {}
        for n, one in enumerate(self.prints):
            self._enter(n, one)

    def add(self, one):
        self.prints.append(one)
        self._enter(len(self.prints) - 1, one)

    def _enter(self, n, one):
        for mark in one.marks:
            self.marks.setdefault(mark, []).append(n)
        for key in self._keys(one):
            self.keys.setdefault(key, []).append(n)

    @staticmethod
    def _keys(one):
        """What two songs can have in common besides runs of letters."""
        every = (('title', one.title), ('ccli', one.ccli), ('words', tuple(one.sections)))
        return [key for key in every if key[1]]

    def near(self, one):
        seen = Counter()
        useful = 0
        for mark in one.marks:
            places = self.marks.get(mark, ())
            if len(places) <= COMMON:
                useful += 1
                seen.update(places)
        found = {n for n, times in seen.items() if times >= min(useful, len(self.prints[n].marks)) * 0.4}
        for key in self._keys(one):
            found.update(self.keys.get(key, ()))
        return found

    def best(self, one):
        """The library's song most like this one: (its place, how it compares), or (None, None)."""
        order = {'same': 0, 'nearly': 1, 'part': 2, 'title': 3, 'ccli': 4}
        found = []
        for n in self.near(one):
            kind, alike = compare(one, self.prints[n])
            if kind:
                found.append((order[kind], -alike, n, kind))
        return (min(found)[2], min(found)[3]) if found else (None, None)


def find(songs, ignored=()):
    """
    [{'kind': ..., 'songs': [places in the list given]}], the surest first. 'same' and 'nearly' groups can have more
    than two songs; the other kinds are always pairs. ``ignored``: pairs of ids the operator said are different songs.
    """
    prints = [Print(s) for s in songs]
    index = Index(prints)
    ignored = {frozenset(map(str, pair)) for pair in ignored}
    parent = list(range(len(songs)))

    def top(n):
        while parent[n] != n:
            parent[n] = parent[parent[n]]
            n = parent[n]
        return n
    pairs = []
    for n, one in enumerate(prints):
        for m in index.near(one):
            if m <= n or frozenset((str(songs[n]['id']), str(songs[m]['id']))) in ignored:
                continue
            kind, alike = compare(one, prints[m])
            if kind:
                pairs.append((kind, n, m))
    exact = {}
    for kind, n, m in pairs:
        if kind in ('same', 'nearly'):
            parent[top(m)] = top(n)
    for kind, n, m in pairs:
        if kind == 'nearly':
            exact[top(n)] = False
    groups = {}
    for n in range(len(songs)):
        groups.setdefault(top(n), []).append(n)
    found = [{'kind': 'same' if exact.get(root, True) else 'nearly', 'songs': members}
             for root, members in groups.items() if len(members) > 1]
    told = set()
    for kind, n, m in pairs:
        key = frozenset((top(n), top(m)))
        if kind in ('part', 'title', 'ccli') and len(key) == 2 and key not in told:
            told.add(key)
            found.append({'kind': kind, 'songs': [n, m]})
    order = ('same', 'nearly', 'part', 'title', 'ccli')
    return sorted(found, key=lambda g: (order.index(g['kind']), songs[g['songs'][0]]['title'].lower()))
