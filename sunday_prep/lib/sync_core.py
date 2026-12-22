"""
Keeping several computers the same through one shared folder (iCloud Drive, Dropbox, OneDrive, a network drive).

Nothing here knows OpenLP; sync.py gives it songs, themes, services and so on as "kinds".

How it works. Everything that is shared (a song, a theme, a service) has an id and one small file for each computer
that changed it: records/<kind>/<id>.<computer>.json. A computer only ever writes its own files, so two computers never
write the same one and the cloud never makes "conflicted copies". Each record says which versions it was made from (its
clock: {computer: number of changes}), so everyone can tell "newer" from "changed on two computers at once". In the
second case the later one is used everywhere, and the other is handed to the kind to keep. Pictures and other big files
are stored once, under the hash of what is in them.

What keeps the library safe:
    * joining never deletes anything; the same song on two computers is recognised, not doubled;
    * a file missing from the shared folder never means "deleted" (only a record saying so does);
    * when many things vanish or change on this computer at once (a backup put back, an empty library), nothing is sent
      until someone has said which side is right;
    * a computer that hasn't got all of the folder yet waits before adding its own things to it.
"""
import hashlib
import json
import logging
import os
import re
import time
import unicodedata
import uuid
from pathlib import Path

log = logging.getLogger(__name__)

FORMAT = 1
ROOT_NAME = 'ALLive Sync'
RECORD = re.compile(r'^([0-9a-f]{16,40})\.([0-9a-f]{8})\.json$')
SHA = re.compile(r'^[0-9a-f]{64}$')
MAX_RECORD = 8 * 1024 * 1024
SAME_SONG = 0.85  # two songs with one title are the same song when their words are at least this alike
PATIENCE = 15 * 60  # seconds to wait for a folder that is still arriving
KEEP_FILES = 14 * 24 * 3600  # big files nobody uses any more go after this
MAX_NOTES = 40


class NotReady(Exception):
    """Some of its files haven't arrived in the shared folder yet."""


class Changed(Exception):
    """It was changed on this computer a moment ago: next time."""


class Copied(Exception):
    """Another computer has the same id (this one was set up from a copy of it)."""


class Trouble(Exception):
    """The shared folder can't be used; the text says why."""


# ----- versions ---------------------------------------------------------------------------------------------------

def digest(content):
    text = json.dumps(content, sort_keys=True, ensure_ascii=False, separators=(',', ':'))
    return hashlib.sha256(text.encode('utf-8', 'surrogatepass')).hexdigest()[:32]


def named_uid(kind, name):
    """The same id on every computer for things that go by their name (Mac and Windows write é differently)."""
    name = unicodedata.normalize('NFC', str(name)).casefold()
    return hashlib.sha256(f'{kind}:{name}'.encode('utf-8', 'surrogatepass')).hexdigest()[:24]


def covers(clock, other):
    """Has whoever wrote ``clock`` seen everything in ``other``?"""
    return all(clock.get(who, 0) >= count for who, count in other.items())


def join(clocks):
    out = {}
    for clock in clocks:
        for who, count in clock.items():
            out[who] = max(out.get(who, 0), count)
    return out


def heads(records):
    """The newest versions: one, or several when it was changed on two computers at once."""
    out = []
    for record in sorted(records, key=lambda r: r['device']):
        if any(covers(other['clock'], record['clock']) for other in out):
            continue
        out = [other for other in out if not covers(record['clock'], other['clock'])] + [record]
    return out


def winner(records):
    """The version everyone uses: a change beats a deletion, then the later one. The same answer on every computer."""
    return max(records, key=lambda r: (r['content'] is not None, r['time'], r['device']))


def bigrams(text):
    text = ''.join(c for c in unicodedata.normalize('NFKC', str(text)).casefold() if c.isalnum() or
                   unicodedata.category(c).startswith('M'))
    out = {}
    for i in range(max(1, len(text) - 1)):
        out[text[i:i + 2]] = out.get(text[i:i + 2], 0) + 1
    return out


def alike(one, other):
    """0 to 1: how much two texts share (pairs of letters, so it works for Khmer, which has no spaces)."""
    a, b = bigrams(one), bigrams(other)
    total = sum(a.values()) + sum(b.values())
    return 2 * sum(min(count, b.get(pair, 0)) for pair, count in a.items()) / total if total else 1.0


def plain_title(title):
    return ''.join(c for c in unicodedata.normalize('NFKC', str(title)).casefold()
                   if c.isalnum() or unicodedata.category(c).startswith('M'))


# ----- the folder -------------------------------------------------------------------------------------------------

class SharedFolder:
    def __init__(self, root, device):
        self.root, self.device = Path(root), device
        self.cache = {}
        self.arriving = False  # iCloud shows files it hasn't downloaded yet
        self.wanted = set()  # those files, so iCloud can be asked for them

    def ensure(self):
        if not self.root.parent.is_dir():
            raise Trouble('The shared folder can’t be found. Is the cloud app running and signed in?')
        try:
            for name in ('records', 'files', 'computers', 'history'):
                (self.root / name).mkdir(parents=True, exist_ok=True)
            mark = self.root / 'about.json'
            if mark.is_file():
                found = json.loads(mark.read_text(encoding='utf-8'))
                if int(found.get('format', 1)) > FORMAT:
                    raise Trouble('Another computer has a newer ALLive. Update ALLive on this computer to go on '
                                  'syncing.')
            elif not self._waiting(mark):
                self._write(mark, {'format': FORMAT, 'what': 'Abundant Life Live keeps your computers the same with '
                                                             'this folder. Please don’t change anything in it.'})
        except (OSError, ValueError, AttributeError, TypeError) as error:
            raise Trouble(f'The shared folder can’t be used ({getattr(error, "strerror", None) or error}).')

    @staticmethod
    def _waiting(path):
        return (path.parent / f'.{path.name}.icloud').exists()

    def _write(self, path, data):
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.parent / f'.{path.name}.{self.device}.tmp'
        tmp.write_text(json.dumps(data, ensure_ascii=False, sort_keys=True), encoding='utf-8')
        os.replace(str(tmp), str(path))

    def _list(self, folder):
        """[(name, DirEntry)] of the finished files in a folder; notices the ones still arriving."""
        found = []
        try:
            with os.scandir(str(folder)) as entries:
                for entry in entries:
                    if entry.name.endswith('.icloud'):
                        if folder.name != 'files':  # an old video may stay in iCloud until it's needed
                            self.arriving = True
                            self.wanted.add(entry.path)
                    elif not entry.name.startswith('.') and entry.is_file():
                        found.append((entry.name, entry))
        except FileNotFoundError:
            pass
        return found

    def records(self, kind):
        """{uid: [record]} of a kind."""
        out = {}
        for name, entry in self._list(self.root / 'records' / kind):
            match = RECORD.match(name)
            if not match:
                continue
            try:
                stat = entry.stat()
                key, stamp = (kind, name), (stat.st_mtime_ns, stat.st_size)
                if self.cache.get(key, (None,))[0] != stamp:
                    record = self._read_record(Path(entry.path), kind, *match.groups()) \
                        if stat.st_size <= MAX_RECORD else None
                    self.cache[key] = (stamp, record)
                record = self.cache[key][1]
            except (OSError, ValueError, TypeError, KeyError, AttributeError):
                self.arriving = True  # half written, or not downloaded: it is read again next time
                continue
            if record:
                out.setdefault(record['uid'], []).append(record)
        return out

    @staticmethod
    def _read_record(path, kind, uid, device):
        data = json.loads(path.read_text(encoding='utf-8'))
        content = data.get('content')
        if content is not None and not isinstance(content, dict):
            raise ValueError('not a record')
        return {'uid': uid, 'device': device, 'time': float(data['time']), 'content': content,
                'clock': {str(who): int(count) for who, count in data['clock'].items()},
                'hash': digest(content) if content is not None else '', 'title': str(data.get('title') or '')[:300],
                'by': str(data.get('by') or 'another computer')[:80], 'merged': data.get('merged')}

    def write_record(self, kind, record):
        name = f'{record["uid"]}.{self.device}.json'
        path = self.root / 'records' / kind / name
        self._write(path, {k: record[k] for k in ('time', 'content', 'clock', 'title', 'by', 'merged')})
        stat = path.stat()
        self.cache[(kind, name)] = ((stat.st_mtime_ns, stat.st_size), record)

    def drop_record(self, kind, uid):
        """Forget one of this computer's own records (an old service)."""
        name = f'{uid}.{self.device}.json'
        try:
            (self.root / 'records' / kind / name).unlink()
        except OSError:
            pass
        self.cache.pop((kind, name), None)

    # --- pictures, videos and other files, by what is in them ---

    def files(self):
        """{sha256: DirEntry}"""
        return {name: entry for name, entry in self._list(self.root / 'files') if SHA.match(name)}

    def has_file(self, sha, size):
        path = self.root / 'files' / sha
        try:
            if path.stat().st_size == size:
                return True
        except OSError:
            if self._waiting(path):
                self.wanted.add(str(path.parent / f'.{sha}.icloud'))
        return False

    def add_file(self, sha, size, source):
        """source: an open binary file."""
        if not SHA.match(sha) or self.has_file(sha, size):
            return
        path, seen = self.root / 'files' / sha, hashlib.sha256()
        tmp = path.parent / f'.{sha}.{self.device}.tmp'
        try:
            with open(str(tmp), 'wb') as out:
                for block in iter(lambda: source.read(1024 * 1024), b''):
                    seen.update(block)
                    out.write(block)
            if seen.hexdigest() != sha:
                raise Changed()
            os.replace(str(tmp), str(path))
        finally:
            if tmp.exists():
                tmp.unlink()

    def copy_file(self, sha, size, out):
        """Copy a stored file to an open binary file, checking that it is whole."""
        if not SHA.match(str(sha)) or not self.has_file(sha, size):
            raise NotReady(sha)
        seen = hashlib.sha256()
        with open(str(self.root / 'files' / sha), 'rb') as source:
            for block in iter(lambda: source.read(1024 * 1024), b''):
                seen.update(block)
                out.write(block)
        if seen.hexdigest() != sha:
            raise NotReady(sha)

    # --- the computers ---

    def computers(self):
        out = []
        for name, entry in self._list(self.root / 'computers'):
            if not re.match(r'^[0-9a-f]{8}\.json$', name):
                continue
            try:
                data = json.loads(Path(entry.path).read_text(encoding='utf-8'))
                out.append({'id': name[:8], 'name': str(data.get('name') or 'A computer')[:80],
                            'seen': float(data.get('seen') or 0), 'version': str(data.get('version') or '')[:20],
                            'records': int(data.get('records') or 0)})
            except (OSError, ValueError, TypeError, AttributeError):
                self.arriving = True
        return out

    def my_run(self):
        """(run, seen) this computer's own file has: another run after ours started means a copied computer."""
        try:
            data = json.loads((self.root / 'computers' / f'{self.device}.json').read_text(encoding='utf-8'))
            return str(data.get('run') or ''), float(data.get('seen') or 0)
        except (OSError, ValueError, TypeError, AttributeError):
            return '', 0.0

    def write_computer(self, info):
        self._write(self.root / 'computers' / f'{self.device}.json', info)

    def record_counts(self):
        """{computer: how many of its record files are here}"""
        counts = {}
        for kind in self._folders():
            for name, _ in self._list(kind):
                match = RECORD.match(name)
                if match:
                    counts[match.group(2)] = counts.get(match.group(2), 0) + 1
        return counts

    def _folders(self):
        try:
            return [p for p in (self.root / 'records').iterdir() if p.is_dir()]
        except OSError:
            return []

    # --- which songs were sung when: each computer's list, put together by everyone ---

    def write_history(self, plays):
        self._write(self.root / 'history' / f'{self.device}.json', {'plays': plays})

    def histories(self):
        out = {}
        for name, entry in self._list(self.root / 'history'):
            if name == f'{self.device}.json' or not re.match(r'^[0-9a-f]{8}\.json$', name):
                continue
            try:
                plays = json.loads(Path(entry.path).read_text(encoding='utf-8')).get('plays') or []
                out[name] = [{'d': str(p['d'])[:10], 't': str(p['t'])[:200]} for p in plays[:20000]]
            except (OSError, ValueError, TypeError, KeyError, AttributeError):
                self.arriving = True
        return out


# ----- what is synced ---------------------------------------------------------------------------------------------

class Item:
    """One thing on this computer."""

    def __init__(self, content, title, when=0.0, made=None):
        self.content, self.title, self.when, self.made = content, title, float(when or 0), made
        self.hash = digest(content)


class Kind:
    """A kind of thing. ``key`` is how this computer knows it (a song's number, a file's name)."""
    name = ''
    label = ('thing', 'things')
    named = False  # goes by its name: the same name is the same thing on every computer
    deletes = True  # deleting it on one computer deletes it on all
    kept_note = 'the other one is kept as well'

    def snapshot(self):
        """{key: Item} of everything on this computer, or None if that can't be told just now."""
        raise NotImplementedError

    def read(self, key):
        """The Item as it is now, or None."""
        return (self.snapshot() or {}).get(key)

    def same(self, entry, item):
        """Is this item still the one we knew? (a database may give a deleted song's number to a new one)"""
        return not (entry.get('made') and item.made and entry['made'] != item.made)

    def words(self, content):
        """The text that tells two things with one title apart."""
        return json.dumps(content, sort_keys=True, ensure_ascii=False)

    def show(self, title):
        return title

    def core(self, content):
        """What has to be equal for two things made on two computers to be one."""
        return content

    def before_send(self, key, item):
        """Store its files."""

    def check(self, content):
        """Raise ValueError if the content isn't safe to use, NotReady if its files aren't here yet."""

    def holds(self, uid, key, content):
        """A reason not to put this in place now, or None."""

    def put(self, key, record, expected):
        """Put a version from the folder in place (key None: new here). Returns its key. Raises Changed if what is there
        now isn't ``expected`` (a hash)."""
        raise NotImplementedError

    def remove(self, key):
        """Returns False if it has to stay on this computer."""
        raise NotImplementedError

    def lost(self, key, record):
        """Keep a version that lost to a later one."""

    def repoint(self, old, new):
        """Two copies became one: whatever used the old uses the new."""

    def after(self, keys):
        """Once a batch is in place."""


# ----- the engine -------------------------------------------------------------------------------------------------

class Engine:
    def __init__(self, shared, state, kinds, name='This computer', now=time.time, save=None):
        self.shared, self.state, self.kinds, self.name, self.now = shared, state, kinds, name, now
        self.save = save or (lambda: None)
        self.device, self.run, self.started = shared.device, '', now()
        state.setdefault('items', {})
        state.setdefault('notes', [])
        self.report = {}

    # --- telling the operator ---

    def note(self, text):
        self.state['notes'].insert(0, {'when': self.now(), 'text': text})
        del self.state['notes'][MAX_NOTES:]

    def _name_of(self, record):
        return 'this computer' if record['device'] == self.device else record['by']

    # --- one round ---

    def cycle(self, receive=True, busy=False):
        """Send what changed here, then put in place what changed elsewhere. busy: something is on the projector, so
        nothing here is changed now. Returns what happened."""
        self.report = {'sent': 0, 'got': 0, 'waiting': [], 'held': [], 'fetching': 0, 'skipped': [],
                       'joining': False, 'question': None, 'counts': {}}
        self.shared.arriving = False
        self.shared.ensure()
        run, seen = self.shared.my_run()
        if self.run and run and run != self.run and seen > self.started:
            raise Copied()
        self.report['resigned'] = run != self.run
        computers = self.shared.computers()
        counts = self.shared.record_counts()
        behind = [c for c in computers if c['id'] != self.device and counts.get(c['id'], 0) < c['records']]
        work = []
        for kind in self.kinds:
            items = kind.snapshot()
            records = self.shared.records(kind.name)
            if items is not None:
                work.append((kind, items, records, set()))
        since = self.state.get('arriving_since')
        if behind or self.shared.arriving:
            self.state['arriving_since'] = since = since or self.now()
            self.report['joining'] = self.now() - since < PATIENCE
        else:
            self.state.pop('arriving_since', None)
        self._ask(work)
        for kind, items, records, paused in work:
            self._send(kind, items, records, paused)
            self.save()
        if receive:
            for kind, items, records, paused in work:
                if not kind.named:
                    self._twins(kind, records)
                self._receive(kind, items, records, paused, busy)
                self.save()
        self.state.pop('answer', None)
        for kind, items, records, _ in work:
            self.report['counts'][kind.name] = sum(1 for e in self._entries(kind).values() if e.get('key') is not None)
        mine = self.shared.record_counts().get(self.device, 0)
        self._sign_in(computers, mine)
        self.report['computers'] = self.shared.computers()
        self.save()
        return self.report

    def _sign_in(self, computers, mine):
        me = next((c for c in computers if c['id'] == self.device), None)
        if me is None or me['records'] != mine or me['name'] != self.name or me['version'] != self.version or \
                self.now() - me['seen'] > 3600 or self.report.pop('resigned'):
            self.shared.write_computer({'name': self.name, 'seen': self.now(), 'version': self.version,
                                        'records': mine, 'run': self.run})
        self.report.pop('resigned', None)

    version = ''

    def _entries(self, kind):
        return self.state['items'].setdefault(kind.name, {})

    def _write(self, kind, records, uid, content, clock, title, when=None, merged=None):
        record = {'uid': uid, 'device': self.device, 'time': when or self.now(), 'content': content, 'clock': clock,
                  'hash': digest(content) if content is not None else '', 'title': title, 'by': self.name,
                  'merged': merged}
        self.shared.write_record(kind.name, record)
        records[uid] = [r for r in records.get(uid, []) if r['device'] != self.device] + [record]
        self.report['sent'] += 1

    def _bump(self, clock, records=()):
        """The next version. Also past what this computer wrote before it was switched off half-way."""
        mine = [r['clock'].get(self.device, 0) for r in records if r['device'] == self.device]
        return dict(clock, **{self.device: max([clock.get(self.device, 0)] + mine) + 1})

    # --- many changes at once ---

    @staticmethod
    def _changes(kind, items, entries):
        gone, changed = [], []
        for uid, entry in entries.items():
            if entry.get('key') is None or entry.get('stays'):
                continue
            item = items.get(entry['key'])
            if item is None or not kind.same(entry, item):
                gone.append(uid)
            elif item.hash != entry['hash']:
                changed.append(uid)
        return gone, changed

    def _ask(self, work):
        """A restored backup or an emptied library must not be passed on to everyone without asking."""
        asked, lines = [], []
        for kind, items, records, paused in work:
            entries = self._entries(kind)
            gone, changed = self._changes(kind, items, entries)
            total = sum(1 for e in entries.values() if e.get('key') is not None)
            many_gone = kind.deletes and len(gone) > max(5, total * 0.2)
            many_changed = len(changed) > max(10, total * 0.3)
            if not (many_gone or many_changed):
                continue
            asked.append((kind, items, paused, gone if many_gone else [], changed if many_changed else []))
            if many_gone:
                lines.append(f'{len(gone)} {kind.label[1]} are gone from this computer')
            if many_changed:
                lines.append(f'{len(changed)} {kind.label[1]} changed on this computer at once')
        if not asked:
            return
        answer = self.state.get('answer')
        if answer == 'send':
            return
        for kind, items, paused, gone, changed in asked:
            entries = self._entries(kind)
            if answer == 'shared':
                for uid in gone:
                    entries.pop(uid)  # comes back from the folder
                for uid in changed:
                    entries[uid].update(hash=items[entries[uid]['key']].hash, clock={}, got='')
            else:
                paused.update(gone, changed)
        if answer != 'shared':
            self.report['question'] = {'text': ', and '.join(lines) + '.'}

    # --- sending ---

    def _send(self, kind, items, records, paused):
        entries = self._entries(kind)
        gone, changed = self._changes(kind, items, entries)
        for uid in gone:
            entry = entries[uid]
            if uid in paused:
                continue
            clock = self._bump(entry['clock'], records.get(uid, ()))
            if kind.deletes:
                self._write(kind, records, uid, None, clock, entry.get('title', ''))
                entries[uid] = {'key': None, 'clock': clock}
            else:
                entries[uid] = {'key': None, 'clock': entry['clock']}
        for uid in changed:
            if uid not in paused:
                key, clock = entries[uid]['key'], self._bump(entries[uid]['clock'], records.get(uid, ()))
                self._try(kind, items[key].title, lambda: self._publish(kind, records, uid, key, items[key], clock))
        known = {e['key'] for e in entries.values() if e.get('key') is not None}
        new = [key for key in items if key not in known]
        if new and not self.report['joining']:
            self._send_new(kind, items, records, new)
        # something whose record went missing from the folder is written again
        if not self.shared.arriving and not self.report['joining']:
            for uid, entry in entries.items():
                key = entry.get('key')
                if key in items and uid not in records and not entry.get('old') and uid not in paused \
                        and items[key].hash == entry['hash']:
                    self._try(kind, items[key].title, lambda: self._publish(
                        kind, records, uid, key, items[key], entry['clock'] or self._bump({}), items[key].when))
        for uid, entry in entries.items():  # and so are its files
            key = entry.get('key')
            if key in items and uid in records and items[key].hash == entry['hash']:
                self._try(kind, items[key].title, lambda: kind.before_send(key, items[key]))

    def _try(self, kind, title, work):
        try:
            return work()
        except (Changed, NotReady):
            return None
        except (OSError, ValueError, KeyError, TypeError) as error:
            log.warning('Sunday Prep sync: %s "%s" skipped: %s', kind.name, title, error)
            self.report['skipped'].append({'what': title, 'why': str(error)[:200]})
            return None

    def _publish(self, kind, records, uid, key, item, clock, when=None):
        kind.before_send(key, item)
        self._write(kind, records, uid, item.content, clock, item.title, when)
        self._entries(kind)[uid] = {'key': key, 'hash': item.hash, 'clock': clock, 'title': item.title,
                                    'made': item.made}

    def _send_new(self, kind, items, records, new):
        entries = self._entries(kind)
        free = {}  # what the others have and this computer doesn't, by title
        for uid, found in records.items():
            if entries.get(uid, {}).get('key') is None:
                best = winner(heads(found))
                if best['content'] is not None:
                    free.setdefault(plain_title(best['title']), []).append((uid, best))
        for key in new:
            item = items[key]
            base = {}
            if kind.named:
                uid = named_uid(kind.name, item.title)
                base = entries.get(uid, {}).get('clock', {})
                found = records.get(uid)
                best = winner(heads(found)) if found else None
            else:
                uid, best = self._match(kind, item, free.get(plain_title(item.title), []))
                found = records.get(uid) if uid else None
                uid = uid or self.device + uuid.uuid4().hex[:16]
            if best is not None and best['content'] is not None and best['hash'] == item.hash:
                entries[uid] = {'key': key, 'hash': item.hash, 'title': item.title, 'made': item.made,
                                'clock': join(r['clock'] for r in heads(found))}
                continue
            when = min(item.when, self.now()) if item.when else None
            clock = self._bump(base, found or ())
            self._try(kind, item.title, lambda: self._publish(kind, records, uid, key, item, clock, when))

    def _match(self, kind, item, candidates):
        """The same song on another computer: the same words, or the same title and nearly the same words."""
        words, best, best_score = kind.words(item.content), None, SAME_SONG
        for candidate in candidates:
            uid, record = candidate
            score = 2 if record['hash'] == item.hash else alike(words, kind.words(record['content']))
            if score >= best_score:
                best, best_score = candidate, score
        if best is None:
            return None, None
        candidates.remove(best)
        return best

    def _twins(self, kind, records):
        """The same song added on two computers before they knew of each other becomes one."""
        groups = {}
        for uid, found in records.items():
            top = heads(found)
            if len(top) == 1 and top[0]['content'] is not None:
                groups.setdefault(plain_title(top[0]['title']), []).append(top[0])
        for group in groups.values():
            group.sort(key=lambda r: (r['time'], r['uid']), reverse=True)  # the latest stays
            kept = []
            for record in group:
                twin = next((k for k in kept if self._is_twin(kind, k, record)), None)
                if twin is None:
                    kept.append(record)
                    continue
                self._write(kind, records, record['uid'], None,
                            self._bump(record['clock'], records[record['uid']]), record['title'],
                            merged=twin['uid'])

    @staticmethod
    def _is_twin(kind, one, other):
        if one['uid'][:8] == other['uid'][:8]:
            return False  # two songs with one title on one computer: that is how someone wanted it
        if digest(kind.core(one['content'])) == digest(kind.core(other['content'])):
            return True
        untouched = sum(one['clock'].values()) == 1 and sum(other['clock'].values()) == 1
        return untouched and alike(kind.words(one['content']), kind.words(other['content'])) >= SAME_SONG

    # --- receiving ---

    def _receive(self, kind, items, records, paused, busy):
        entries = self._entries(kind)
        placed = []
        # not sent yet (the folder is still arriving, or it couldn't be read): nothing may be put next to or over those
        known = {e['key'] for e in entries.values() if e.get('key') is not None}
        unsent = [item.title for key, item in items.items() if key not in known]
        unsent = {named_uid(kind.name, t) for t in unsent} if kind.named else {plain_title(t) for t in unsent}
        order = sorted(records, key=lambda uid: not any(r['merged'] for r in records[uid]))  # merged ones first
        for uid in order:
            if uid in paused:
                continue
            top = heads(records[uid])
            best, clock = winner(top), join(r['clock'] for r in top)
            entry = entries.get(uid)
            if entry and covers(entry['clock'], clock) and not (entry.get('key') is None and not entry['clock']):
                continue
            key = entry.get('key') if entry else None
            item = items.get(key) if key is not None else None
            if best['content'] is None:
                if key is None or entry.get('stays'):
                    entries[uid] = dict(entry or {}, key=key, clock=clock)
                elif busy:
                    self._wait(kind, best)
                else:
                    self._try(kind, best['title'], lambda: self._take_away(kind, entries, uid, best, clock))
                continue
            if key is None and (uid in unsent if kind.named else
                                self.report['joining'] and plain_title(best['title']) in unsent):
                self.report['fetching'] += 1
                continue
            losers = [r for r in top if r is not best and r['content'] is not None and r['hash'] != best['hash']]
            in_place = item is not None and best['hash'] in (item.hash, entry.get('got'))
            if not in_place:
                hold = kind.holds(uid, key, best)
                if hold:
                    self.report['held'].append(dict(hold, uid=uid, title=best['title'], by=best['by'],
                                                    when=int(best['time'])))
                    continue
                if busy:
                    self._wait(kind, best)
                    continue
            skipped = len(self.report['skipped'])
            done = self._try(kind, best['title'],
                             lambda: self._place(kind, entries, uid, item, best, losers, clock, in_place))
            if done is None and len(self.report['skipped']) == skipped:
                self.report['fetching'] += 1
            if done and not in_place:
                placed.append(done)
                self.report['got'] += 1
                if len(placed) % 25 == 0:
                    self.save()
        if placed:
            kind.after(placed)

    def _wait(self, kind, record):
        self.report['waiting'].append({'kind': kind.name, 'title': record['title'], 'by': self._name_of(record)})

    def _place(self, kind, entries, uid, item, best, losers, clock, in_place):
        entry = entries.get(uid) or {}
        key = entry.get('key')
        kind.check(best['content'])
        for loser in losers:
            kind.check(loser['content'])
        if not in_place:
            key = kind.put(key, best, item.hash if item else None)
            now = kind.read(key)
            if now is None:
                raise ValueError('OpenLP didn’t keep it')
            entry = {'key': key, 'hash': now.hash, 'got': best['hash'], 'title': now.title, 'made': now.made,
                     'clock': join([entry.get('clock') or {}, best['clock']])}
            entries[uid] = entry
        for loser in losers:
            kind.lost(key, loser)
        entries[uid] = dict(entry, clock=clock)
        if losers:
            names = sorted({self._name_of(r) for r in [best] + losers})
            self.note(f'“{kind.show(best["title"])}” was changed on {" and ".join(names)} at the same time. '
                      f'The version from {self._name_of(best)} is used (it is the later one); {kind.kept_note}.')
        return key

    def _take_away(self, kind, entries, uid, record, clock):
        entry = entries[uid]
        key, keep = entry['key'], record['merged']
        now = kind.read(key)
        if now is not None and now.hash != entry['hash']:
            raise Changed()
        if keep:
            twin = entries.get(keep)
            if twin and twin.get('key') is not None:
                kind.repoint(key, twin['key'])
            else:  # the only copy here: it is now known by the other id
                entries[keep] = dict(entry, clock={}, got='')
                entries[uid] = {'key': None, 'clock': clock}
                return
        if now is not None and kind.remove(key) is False:
            entries[uid] = dict(entry, stays=True, clock=clock)
            return
        entries[uid] = {'key': None, 'clock': clock}
        if not keep:
            self.note(f'“{kind.show(record["title"])}” was deleted on {record["by"]}, so it is deleted here too.')
        self.report['got'] += 1

    # --- old services ---

    def prune(self, kind, older_than, keep=lambda record: False):
        """Take this computer's records of old things out of the folder (they stay on the computers), then the files
        nobody uses."""
        entries = self._entries(kind)
        limit = self.now() - older_than
        for uid, found in self.shared.records(kind.name).items():
            newest = max(r['time'] for r in found)
            if newest < limit and not any(keep(r) for r in found):
                self.shared.drop_record(kind.name, uid)
                if uid in entries:
                    entries[uid]['old'] = True
        if self.shared.arriving or self.report.get('joining'):
            return
        used = set()
        for folder in self.shared._folders():
            for found in self.shared.records(folder.name).values():
                for record in found:
                    used.update(str(f[0]) for f in ((record['content'] or {}).get('files') or {}).values())
        if self.shared.arriving:
            return
        for sha, entry in self.shared.files().items():
            try:
                if sha not in used and self.now() - entry.stat().st_mtime > KEEP_FILES:
                    os.unlink(entry.path)
            except OSError:
                pass
