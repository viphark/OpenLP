"""
Set list builder: when each song was last played, and matching a pasted list (from a group chat) to the library.

Plain Python, no OpenLP imports, so it is easy to test. The Live screen records a song as played after it has been
on screen for a few seconds; the history is a small JSON file next to OpenLP's data.
"""
import difflib
import json
import logging
import re
from datetime import date, datetime
from pathlib import Path

log = logging.getLogger(__name__)

MAX_PLAYS = 20000


def norm(text):
    """Lower case, no punctuation or accents of spacing: "Way Maker!" and "way  maker" are the same song."""
    text = re.sub(r'(?<=\d),(?=\d)', '', str(text or '').lower())  # 10,000 -> 10000
    text = re.sub(r"[’']", '', text)
    return ' '.join(re.sub(r'[^\w\s]', ' ', text).split())


class SongHistory:
    def __init__(self, path):
        self.path = Path(path)

    def load(self):
        try:
            data = json.loads(self.path.read_text(encoding='utf-8'))
            plays = [p for p in data.get('plays', []) if isinstance(p, dict) and p.get('d') and p.get('t')]
            return plays[-MAX_PLAYS:]
        except (OSError, ValueError, AttributeError):
            return []

    def record(self, title, day=None):
        """Note that a song was played today (once per song per day). Returns True if it was new."""
        title = ' '.join(str(title or '').split())[:200]
        if not title:
            return False
        day = (day or date.today()).isoformat()
        plays = self.load()
        key = norm(title)
        if any(p['d'] == day and norm(p['t']) == key for p in plays):
            return False
        plays.append({'d': day, 't': title})
        try:
            self._write(plays)
        except OSError:
            log.exception('Sunday Prep: could not save the song history')
            return False
        return True

    def merge(self, others):
        """Songs sung on other computers too: [{'d', 't'}]. Returns how many were new."""
        plays = self.load()
        known = {(p['d'], norm(p['t'])) for p in plays}
        new = []
        for p in others:
            if re.match(r'^\d{4}-\d\d-\d\d$', str(p.get('d'))) and p.get('t') and (p['d'], norm(p['t'])) not in known:
                known.add((p['d'], norm(p['t'])))
                new.append({'d': p['d'], 't': p['t']})
        if new:
            plays = sorted(plays + new, key=lambda p: p['d'])
            self._write(plays)
        return len(new)

    def _write(self, plays):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix('.tmp')
        tmp.write_text(json.dumps({'plays': plays[-MAX_PLAYS:]}, ensure_ascii=False), encoding='utf-8')
        tmp.replace(self.path)

    def summary(self, today=None):
        """{normalised title: {'last': 'YYYY-MM-DD', 'days': days since, 'year': plays in 365 days, 'total': n}}"""
        today = today or date.today()
        out = {}
        for p in self.load():
            try:
                played = datetime.strptime(p['d'], '%Y-%m-%d').date()
            except ValueError:
                continue
            entry = out.setdefault(norm(p['t']), {'last': p['d'], 'days': None, 'year': 0, 'total': 0})
            entry['total'] += 1
            if p['d'] >= entry['last']:
                entry['last'] = p['d']
            if 0 <= (today - played).days < 365:
                entry['year'] += 1
        for entry in out.values():
            entry['days'] = (today - datetime.strptime(entry['last'], '%Y-%m-%d').date()).days
        return out


# ----- matching a pasted list --------------------------------------------------------------------------------------

_LEAD = re.compile(r'^\s*(?:[-*•·>]+|\(?\d{1,2}[.):]|\d{1,2}\s*-)\s*')
_TRAIL_KEY = re.compile(r'\s*[\(\[]\s*[A-Ga-g][#b♯♭]?m?\s*[\)\]]\s*$|\s+[-–—]\s*(?:key\s*)?[A-Ga-g][#b♯♭]?m?\s*$|'
                        r'\s+key\s+of\s+[A-Ga-g][#b♯♭]?m?\s*$', re.IGNORECASE)
_CHAT_PREFIX = re.compile(r'^\s*\[?\d{1,2}[/.]\d{1,2}[/.]\d{2,4},?\s+\d{1,2}:\d{2}(?::\d{2})?\s*(?:[ap]m)?\]?'
                          r'\s*-?\s*[^:]{1,40}:\s*', re.IGNORECASE)


def clean_line(line):
    """The song title in one line of a set list: no list number, bullet, chat timestamp or trailing key."""
    line = _CHAT_PREFIX.sub('', str(line or ''))
    line = _LEAD.sub('', line)
    line = _TRAIL_KEY.sub('', line.strip())
    return line.strip(' \t-–—:')


def match_lines(text, library):
    """
    Match each line of a pasted set list to a song. ``library`` is [(id, title, alternate title)].
    Returns [{'line': what was written, 'id': song id or None, 'title': library title or ''}] in the order written.
    """
    index = []
    for song_id, title, alternate in library:
        for name in (title, alternate):
            if norm(name):
                index.append((norm(name), song_id, title))
    results = []
    seen = set()
    for raw in str(text or '').splitlines():
        wanted = clean_line(raw)
        key = norm(wanted)
        if len(key) < 2:
            continue
        hit = next((i for i in index if i[0] == key), None)
        if hit is None and len(key) >= 4:
            near = [i for i in index if i[0].startswith(key) or key.startswith(i[0]) and len(i[0]) >= 4]
            if not near:
                near = [i for i in index if key in i[0]]
            if near:
                hit = min(near, key=lambda i: len(i[0]))
        if hit is None:
            words = set(key.split())
            best, best_score = None, 0.0
            for name, song_id, title in index:
                theirs = set(name.split())
                score = max(len(words & theirs) / max(len(words | theirs), 1),
                            difflib.SequenceMatcher(None, key, name).ratio())  # typos: "Goodnes of God"
                if score > best_score:
                    best, best_score = (name, song_id, title), score
            hit = best if best_score >= 0.8 else None
        if hit is not None and hit[1] in seen:
            continue  # the same song listed twice
        if hit is not None:
            seen.add(hit[1])
        results.append({'line': wanted, 'id': hit[1] if hit else None, 'title': hit[2] if hit else ''})
    return results
