"""
Keeping this computer the same as the others (Settings > Keep computers the same): songs with their backing tracks,
custom slides, themes, Bible looks, services and when songs were last sung. sync_core has the rules; this file knows
where OpenLP keeps those things.

Reading and copying happens on a thread of its own, so a slow cloud folder never holds up a slide; only putting
something into OpenLP is done on OpenLP's main thread, one thing at a time, and never while something is live.
"""
import calendar
import contextlib
import hashlib
import json
import logging
import os
import platform
import re
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
import uuid
import zipfile
from datetime import datetime
from pathlib import Path

from . import band_names
from . import sync_core as core

log = logging.getLogger(__name__)

EVERY = 45  # seconds between looks at the shared folder
QUIET = 10 * 60  # nothing moved on the projector for this long: changes may come in
RECENT_SERVICES = 60 * 24 * 3600  # older services stay on the computer that has them
FORGET_SERVICES = 90 * 24 * 3600
BIGGEST = 2 * 1024 ** 3
AT_CLOSING = 60 * 1024 ** 2  # bigger services are sent the next time OpenLP is open

FOLDER_KEY, NAME_KEY = 'sunday_prep/sync folder', 'sunday_prep/sync name'
DEVICE_KEY, SERVICES_KEY = 'sunday_prep/sync device', 'sunday_prep/sync services'

_WINDOWS_NAMES = re.compile(r'^(con|prn|aux|nul|com\d|lpt\d)(\..*)?$', re.IGNORECASE)


def _registry():
    from openlp.core.common.registry import Registry
    return Registry()


def _settings():
    return _registry().get('settings')


def _on_main(work):
    from .live_api import on_main
    return on_main(work)


def _data_folder():
    from openlp.core.common.applocation import AppLocation
    return Path(str(AppLocation.get_data_path()))


def _own_folder():
    from openlp.core.common.applocation import AppLocation
    return Path(str(AppLocation.get_directory(AppLocation.DataDir))) / 'sunday_prep'


def safe_name(name):
    """Can this be a file's or folder's name on every computer?"""
    name = str(name)
    return bool(name) and len(name) <= 180 and name == name.strip() and not name.startswith('.') and \
        not name.endswith('.') and not re.search(r'[\\/:*?"<>|\x00-\x1f]', name) and not _WINDOWS_NAMES.match(name)


def need_name(name):
    if not safe_name(name):
        raise ValueError(f'the name “{str(name)[:60]}” has characters some computers can’t use. Rename it')
    return str(name)


def with_name(name, by):
    """'Morning' and 'MacBook' -> 'Morning (from MacBook)', a name that works on every computer."""
    by = ' '.join(re.sub(r'[\\/:*?"<>|{}\x00-\x1f]', ' ', str(by)).split())[:40].strip('. ')
    base = re.sub(r' \(from [^()]*\)$', '', str(name))
    return f'{base} (from {by or "another computer"})'


def check_files(content):
    files = content.get('files') or {}
    if not isinstance(files, dict):
        raise ValueError('it isn’t readable')
    for entry in files.values():
        if not (isinstance(entry, list) and len(entry) == 2 and core.SHA.match(str(entry[0]))
                and isinstance(entry[1], int)):
            raise ValueError('it isn’t readable')
    return files


class Hashes:
    """The hash of what is in a file, worked out again only when the file changed."""

    def __init__(self, kept):
        self.kept, self.used = kept, set()

    def of(self, path):
        """[sha256, size]"""
        stat, key = path.stat(), str(path)
        stamp = [stat.st_mtime_ns, stat.st_size]
        found = self.kept.get(key)
        if not found or found[:2] != stamp:
            if stat.st_size > BIGGEST:
                raise ValueError('it is too big to share (over 2 GB)')
            seen = hashlib.sha256()
            with open(str(path), 'rb') as source:
                for block in iter(lambda: source.read(1024 * 1024), b''):
                    seen.update(block)
            found = stamp + [seen.hexdigest()]
            self.kept[key] = found
        self.used.add(key)
        return [found[2], found[1]]

    def tidy(self):
        for key in list(self.kept):
            if key not in self.used and not os.path.exists(key):
                del self.kept[key]


class Shared(core.Kind):
    def __init__(self, sync):
        self.sync = sync

    def send_file(self, path, entry):
        if not self.sync.shared.has_file(*entry):
            with open(str(path), 'rb') as source:
                self.sync.shared.add_file(entry[0], entry[1], source)

    def fetch(self, entry, folder, suffix=''):
        """A file from the shared folder, copied and checked, ready to be moved into place."""
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f'.{entry[0][:16]}-{uuid.uuid4().hex[:6]}{suffix}.part'
        try:
            with open(str(path), 'wb') as out:
                self.sync.shared.copy_file(entry[0], entry[1], out)
        except BaseException:
            path.unlink()
            raise
        return path

    def check(self, content):
        for sha, size in check_files(content).values():
            if not self.sync.shared.has_file(sha, size):
                raise core.NotReady()


# ----- OpenLP's databases, read without disturbing it ------------------------------------------------------------

def _database(plugin_name, attribute):
    """The SQLite file of a plugin that is switched on, or None."""
    def find():
        plugin = _registry().get('plugin_manager').get_plugin_by_name(plugin_name)
        if plugin is None or not plugin.is_active():
            return None
        manager = getattr(plugin, attribute)
        if getattr(manager, 'session', None) is None or not str(manager.db_url).startswith('sqlite'):
            return None
        return _data_folder() / plugin_name / f'{plugin_name}.sqlite'
    path = _on_main(find)
    return path if path is not None and path.is_file() else None


@contextlib.contextmanager
def _reading(path):
    connection = sqlite3.connect(path.absolute().as_uri() + '?mode=ro', uri=True, timeout=5)
    try:
        yield connection
    finally:
        connection.close()


def _stamp(*paths):
    out = []
    for path in paths:
        try:
            stat = path.stat()
            out.append((stat.st_mtime_ns, stat.st_size))
        except OSError:
            out.append(None)
    return out


def _when(text):
    """OpenLP's UTC times, as seconds."""
    try:
        return float(calendar.timegm(datetime.strptime(str(text)[:19], '%Y-%m-%d %H:%M:%S').timetuple()))
    except (TypeError, ValueError):
        return 0.0


_VERSE = re.compile(r'<verse\b([^>]*)>(.*?)</verse>', re.DOTALL)
_ATTRIBUTE = re.compile(r'(\w+)="([^"]*)"')


def verses(lyrics):
    """[(tag, words)] from OpenLP's lyrics, without OpenLP."""
    from html import unescape
    out = []
    for attributes, text in _VERSE.findall(str(lyrics)):
        found = dict(_ATTRIBUTE.findall(attributes))
        cdata = re.findall(r'<!\[CDATA\[(.*?)\]\]>', text, re.DOTALL)
        text = ''.join(cdata) if cdata else unescape(re.sub(r'<[^>]+>', '', text))
        out.append((f'{found.get("type", "v")}{found.get("label", "1")}'.lower(),
                    '\n'.join(' '.join(line.split()) for line in text.strip().splitlines())))
    return out


class Songs(Shared):
    name, label = 'songs', ('song', 'songs')
    kept_note = 'the other one is in the song’s earlier versions'

    def __init__(self, sync):
        super().__init__(sync)
        self.cache = (None, None)
        self.tracks = {}  # {song id: {name: path}}

    def _timings(self):
        return _own_folder() / 'timings.json'

    def snapshot(self):
        path = _database('songs', 'manager')
        if path is None:
            return None
        stamp = _stamp(path, self._timings())
        if self.cache[0] != stamp:
            self.cache = (stamp, self._load(path))
        return self.cache[1]

    def read(self, key):
        path = _database('songs', 'manager')
        return self._load(path, int(key)).get(int(key)) if path is not None else None

    def _load(self, path, only=None):
        where, one = ('', ()) if only is None else (' WHERE {}=?', (only,))
        with _reading(path) as db:
            songs = db.execute('SELECT id, title, alternate_title, lyrics, verse_order, copyright, comments, '
                               'ccli_number, theme_name, create_date, last_modified, temporary FROM songs'
                               + where.format('id'), one).fetchall()
            authors = db.execute('SELECT s.song_id, a.display_name, a.first_name, a.last_name, s.author_type '
                                 'FROM authors_songs s JOIN authors a ON a.id = s.author_id'
                                 + where.format('s.song_id') + ' ORDER BY a.display_name, s.author_type',
                                 one).fetchall()
            books = db.execute('SELECT e.song_id, b.name, b.publisher, e.entry FROM songs_songbooks e '
                               'JOIN song_books b ON b.id = e.songbook_id' + where.format('e.song_id')
                               + ' ORDER BY b.name, e.entry', one).fetchall()
            topics = db.execute('SELECT s.song_id, t.name FROM songs_topics s JOIN topics t ON t.id = s.topic_id'
                                + where.format('s.song_id') + ' ORDER BY t.name', one).fetchall()
            media = db.execute('SELECT song_id, file_path FROM media_files' + where.format('song_id')
                               + ' ORDER BY weight, id', one).fetchall()

        def group(rows):
            out = {}
            for song_id, *rest in rows:
                out.setdefault(song_id, []).append([str(x) if x is not None else '' for x in rest])
            return out
        authors, books, topics, media = group(authors), group(books), group(topics), group(media)
        try:
            timings = json.loads(self._timings().read_text(encoding='utf-8'))
        except (OSError, ValueError):
            timings = {}
        out = {}
        for row in songs:
            song_id, title, alternate, lyrics, order, rights, comments, ccli, theme, made, changed, temporary = row
            if temporary or not str(title or '').strip():
                continue
            content = {'title': str(title), 'alternate': str(alternate or ''),
                       'lyrics': lyrics.decode('utf-8', 'replace') if isinstance(lyrics, bytes) else str(lyrics or ''),
                       'order': str(order or ''), 'copyright': str(rights or ''), 'comments': str(comments or ''),
                       'ccli': str(ccli or ''), 'theme': str(theme or ''), 'authors': authors.get(song_id, []),
                       'books': books.get(song_id, []), 'topics': [t[0] for t in topics.get(song_id, [])],
                       'files': {}, 'tracks': []}
            steps = timings.get(str(song_id)) if isinstance(timings, dict) else None
            if steps:
                content['timings'] = steps
            self.tracks[song_id] = {}
            for (stored,) in media.get(song_id, []):
                self._track(content, song_id, stored)
            out[song_id] = core.Item(content, str(title), _when(changed), str(made) if made else None)
        return out

    def _track(self, content, song_id, stored):
        try:
            parts = json.loads(stored)['parts']
            path = _data_folder().joinpath(*parts)
            entry = self.sync.hashes.of(path)
        except (OSError, ValueError, KeyError, TypeError):
            return  # the file is gone, or too big: the song goes without it
        if path.name in content['files']:
            return
        content['files'][path.name] = entry
        content['tracks'].append(path.name)
        self.tracks[song_id][path.name] = path

    def words(self, content):
        return '\n'.join(text for _, text in verses(content.get('lyrics', '')))

    def core(self, content):
        return [core.plain_title(content['title']), verses(content['lyrics']),
                sorted({a[0] for a in content['authors']}), sorted(content['files'].values())]

    def before_send(self, key, item):
        for name, entry in item.content['files'].items():
            self.send_file(self.tracks[key][name], entry)

    def check(self, content):
        for field in ('title', 'alternate', 'lyrics', 'order', 'copyright', 'comments', 'ccli', 'theme'):
            if not isinstance(content.get(field), str):
                raise ValueError('it isn’t readable')
        if not content['title'].strip() or not all(isinstance(content.get(f), list)
                                                   for f in ('authors', 'books', 'topics', 'tracks')):
            raise ValueError('it isn’t readable')
        for name in content.get('files') or {}:
            need_name(name)
        super().check(content)

    def put(self, key, record, expected):
        content, ready = record['content'], {}
        try:
            for name, entry in content['files'].items():
                if key is None or self.tracks.get(key, {}).get(name) is None or \
                        self.sync.hashes.of(self.tracks[key][name]) != entry:
                    ready[name] = self.fetch(entry, _own_folder() / 'arriving')
            return _on_main(lambda: self._put(key, content, expected, ready))
        finally:
            for path in ready.values():
                if path.exists():
                    path.unlink()

    def _put(self, key, content, expected, ready):
        from openlp.plugins.songs.lib import clean_song
        from openlp.plugins.songs.lib.db import Song
        from . import song_edit
        manager = song_edit._songs().manager
        song = manager.get_object(Song, int(key)) if key is not None else Song()
        if key is not None:
            now = self.read(key)
            if song is None or now is None or now.hash != expected:
                raise core.Changed()
            before = song_edit.song_content(song)
        try:
            song.title, song.alternate_title = content['title'], content['alternate']
            song.lyrics, song.verse_order = content['lyrics'], content['order']
            song.copyright, song.comments = content['copyright'], content['comments']
            song.ccli_number, song.theme_name = content['ccli'], content['theme'] or None
            self._people(manager, song, content['authors'])
            self._books_and_topics(manager, song, content)
            clean_song(manager, song)
            if not manager.save_object(song):
                raise ValueError('OpenLP couldn’t save the song')
            self._put_tracks(manager, song, content, ready)
        except Exception:
            manager.session.rollback()
            raise
        song_id = int(song.id)
        if key is not None and before != song_edit.song_content(song):
            song_edit._keep_version(song_id, before)
        from . import live_api
        timings = live_api._timings()
        if timings.get(str(song_id)) != content.get('timings'):
            timings.pop(str(song_id), None)
            if content.get('timings'):
                timings[str(song_id)] = content['timings']
            live_api._save_timings(timings)
        return song_id

    @staticmethod
    def _people(manager, song, wanted):
        from openlp.plugins.songs.lib.db import Author
        wanted = [[str(x) for x in person] for person in wanted if len(person) == 4 and str(person[0]).strip()]
        keys = {(p[0], p[3]) for p in wanted}
        for link in list(song.authors_songs):
            if (str(link.author.display_name), str(link.author_type or '')) not in keys:
                song.authors_songs.remove(link)
        have = {(str(link.author.display_name), str(link.author_type or '')) for link in song.authors_songs}
        made = {}
        for name, first, last, kind in wanted:
            if (name, kind) in have:
                continue
            have.add((name, kind))
            author = made.get(name) or manager.get_object_filtered(Author, Author.display_name == name) or \
                Author(first_name=first, last_name=last, display_name=name)
            made[name] = author
            song.add_author(author, kind or None)

    @staticmethod
    def _books_and_topics(manager, song, content):
        from openlp.plugins.songs.lib.db import SongBook, Topic
        topics = {str(t) for t in content['topics']}
        for topic in list(song.topics):
            if str(topic.name) not in topics:
                song.topics.remove(topic)
        for name in sorted(topics - {str(t.name) for t in song.topics}):
            song.topics.append(manager.get_object_filtered(Topic, Topic.name == name) or Topic(name=name))
        books = {(str(b[0]), str(b[1]), str(b[2])) for b in content['books'] if len(b) == 3}
        for entry in list(song.songbook_entries):
            if (str(entry.songbook.name), str(entry.songbook.publisher or ''), str(entry.entry)) not in books:
                song.songbook_entries.remove(entry)
        have = {(str(e.songbook.name), str(e.songbook.publisher or ''), str(e.entry)) for e in song.songbook_entries}
        made = {}
        for name, publisher, entry in sorted(books - have):
            book = made.get(name) or manager.get_object_filtered(SongBook, SongBook.name == name) or \
                SongBook(name=name, publisher=publisher)
            made[name] = book
            song.add_songbook_entry(book, entry)

    def _put_tracks(self, manager, song, content, ready):
        from openlp.plugins.songs.lib.db import MediaFile
        tracks = [t for t in content['tracks'] if t in content['files']]
        old = list(song.media_files)
        if not ready and [Path(str(m.file_path)).name for m in old] == tracks:
            return
        folder = _data_folder() / 'songs' / 'audio' / str(song.id)
        folder.mkdir(parents=True, exist_ok=True)
        for name, path in ready.items():
            os.replace(str(path), str(folder / name))
        paths = {Path(str(m.file_path)).name: Path(str(m.file_path)) for m in old}
        song.media_files = []
        manager.save_object(song)
        for media in old:
            manager.delete_object(MediaFile, media.id)
        song.media_files = [
            MediaFile(file_path=folder / name if name in ready else paths.get(name, folder / name),
                      file_hash=content['files'][name][0], type='audio', weight=weight)
            for weight, name in enumerate(tracks)]
        manager.save_object(song)

    def remove(self, key):
        def work():
            from openlp.plugins.songs.lib.db import MediaFile
            from . import song_edit
            song = song_edit._song(key)
            manager, title = song_edit._songs().manager, str(song.title)
            tracks = list(song.media_files)
            if tracks:  # OpenLP deletes the files; they are kept here
                kept = _own_folder() / 'deleted tracks' / (re.sub(r'[\\/:*?"<>|]', ' ', title).strip('. ') or 'song')
                kept.mkdir(parents=True, exist_ok=True)
                for media in tracks:
                    path = Path(str(media.file_path))
                    if path.is_file():
                        shutil.move(str(path), str(kept / path.name))
                song.media_files = []
                manager.save_object(song)
                for media in tracks:
                    manager.delete_object(MediaFile, media.id)
            song_edit.delete_song(key)
        _on_main(work)

    def lost(self, key, record):
        def work():
            from openlp.plugins.songs.lib.openlyricsxml import SongXML
            from . import song_edit
            c = record['content']
            sections = [{'tag': re.sub(r'\s+', '', f'{a.get("type", "v").lower()[:1]}{a.get("label", "1").lower()}'),
                         'text': str(text)} for a, text in SongXML().get_verses(c['lyrics'])]
            other = {'title': c['title'], 'alternate': c['alternate'], 'authors': [str(a[0]) for a in c['authors']],
                     'ccli': c['ccli'], 'copyright': c['copyright'],
                     'order': ' '.join(t.lower() for t in c['order'].split()), 'sections': sections,
                     'folders': sorted(str(t) for t in c['topics']), 'theme': c['theme'], 'comments': c['comments']}
            if other != song_edit.song_content(song_edit._song(key)):
                song_edit._keep_version(key, other)
        _on_main(work)

    def repoint(self, old, new):
        def work():
            for entry in _registry().get('service_manager').service_items:
                item = entry['service_item']
                if str(item.name) == 'songs' and str(item.edit_id) == str(old):
                    item.edit_id = new
        _on_main(work)

    def after(self, keys):
        from . import song_edit
        ids = {str(k) for k in keys}

        def work():
            plugin = song_edit._songs()
            _registry().execute('songs_load_list')
            in_service = {str(e['service_item'].edit_id) for e in _registry().get('service_manager').service_items
                          if str(e['service_item'].name) == 'songs'}
            for song_id in ids & in_service:
                song_edit.refresh_song_everywhere(plugin, int(song_id))
        _on_main(work)


class CustomSlides(Shared):
    name, label = 'custom', ('custom slide', 'custom slides')

    def __init__(self, sync):
        super().__init__(sync)
        self.cache = (None, None)

    def snapshot(self):
        path = _database('custom', 'db_manager')
        if path is None:
            return None
        stamp = _stamp(path)
        if self.cache[0] != stamp:
            self.cache = (stamp, self._load(path))
        return self.cache[1]

    def read(self, key):
        path = _database('custom', 'db_manager')
        return self._load(path, int(key)).get(int(key)) if path is not None else None

    @staticmethod
    def _load(path, only=None):
        with _reading(path) as db:
            rows = db.execute('SELECT id, title, text, credits, theme_name FROM custom_slide'
                              + (' WHERE id=?' if only is not None else ''),
                              (only,) if only is not None else ()).fetchall()
        out = {}
        for custom_id, title, text, credit, theme in rows:
            if str(title or '').strip():
                out[custom_id] = core.Item({'title': str(title), 'credits': str(credit or ''),
                                            'theme': str(theme or ''), 'text': text.decode('utf-8', 'replace')
                                            if isinstance(text, bytes) else str(text or '')}, str(title))
        return out

    def words(self, content):
        return '\n'.join(text for _, text in verses(content['text'])) or content['text']

    def core(self, content):
        return [core.plain_title(content['title']), verses(content['text']) or content['text']]

    def check(self, content):
        if not all(isinstance(content.get(f), str) for f in ('title', 'text', 'credits', 'theme')) or \
                not content['title'].strip():
            raise ValueError('it isn’t readable')

    def put(self, key, record, expected):
        def work():
            from openlp.plugins.custom.lib.db import CustomSlide
            from . import song_edit
            manager, content = song_edit._custom().db_manager, record['content']
            custom = manager.get_object(CustomSlide, int(key)) if key is not None else CustomSlide()
            if key is not None:
                now = self.read(key)
                if custom is None or now is None or now.hash != expected:
                    raise core.Changed()
            custom.title, custom.text = content['title'], content['text']
            custom.credits, custom.theme_name = content['credits'], content['theme'] or None
            if not manager.save_object(custom):
                raise ValueError('OpenLP couldn’t save the slides')
            return int(custom.id)
        return _on_main(work)

    def remove(self, key):
        def work():
            from openlp.plugins.custom.lib.db import CustomSlide
            from . import song_edit
            song_edit._custom().db_manager.delete_object(CustomSlide, int(key))
            self._show()
        _on_main(work)

    def lost(self, key, record):
        content = dict(record['content'], title=with_name(record['content']['title'], record['by'])[:255])
        wanted = core.digest(self.core(content))
        if not any(core.digest(self.core(i.content)) == wanted for i in (self.snapshot() or {}).values()):
            self.put(None, dict(record, content=content), None)

    @staticmethod
    def _show():
        from . import song_edit
        try:
            song_edit._custom().media_item.on_search_text_button_clicked()
        except Exception:
            log.debug('Sunday Prep sync: the custom slides list', exc_info=True)

    def after(self, keys):
        ids = {str(k) for k in keys}

        def work():
            from . import flow, song_edit
            media_item = song_edit._custom().media_item
            for entry in list(_registry().get('service_manager').service_items):
                old = entry['service_item']
                if str(old.name) == 'custom' and str(old.edit_id) in ids and not flow.is_cue(old):
                    new = media_item.build_service_item(media_item.create_item_from_id(int(old.edit_id)))
                    if new:
                        flow.replace_item(old, new)
            self._show()
        _on_main(work)


class Themes(Shared):
    name, label, named = 'themes', ('theme', 'themes'), True
    FITS_THE_SCREEN = {'font_main_override': ('font_main_x', 'font_main_y', 'font_main_width', 'font_main_height'),
                       'font_footer_override': ('font_footer_x', 'font_footer_y', 'font_footer_width',
                                                'font_footer_height')}

    @staticmethod
    def _folder():
        return _data_folder() / 'themes'

    @staticmethod
    def _ours(name):
        from .bible_look import THEME_NAME  # made from the Bible looks on each computer
        return name == THEME_NAME or name.startswith(THEME_NAME + ' - ')

    def snapshot(self):
        folder = self._folder()
        if not folder.is_dir():
            return None
        out = {}
        for path in folder.iterdir():
            if path.is_dir() and not self._ours(path.name) and (path / f'{path.name}.json').is_file():
                try:
                    out[path.name] = self.read(path.name)
                except (OSError, ValueError, TypeError, AttributeError) as error:
                    log.warning('Sunday Prep sync: theme %s not read: %s', path.name, error)
        return out

    def read(self, key):
        path = self._folder() / key / f'{key}.json'
        if not path.is_file():
            return None
        data = json.loads(path.read_text(encoding='utf-8'))
        picture = self._picture(data.get('background_filename'))
        for own in ('theme_name', 'background_filename', 'background_source', 'version'):
            data.pop(own, None)
        for override, places in self.FITS_THE_SCREEN.items():
            # worked out by each computer for its own screen
            if not data.get(override) or override == 'font_main_override' and data.get('allive_area'):
                for place in places:
                    data.pop(place, None)
        content = {'name': key, 'theme': data, 'files': {}}
        if picture is not None and picture.is_file():
            content['files'][picture.name] = self.sync.hashes.of(picture)
        return core.Item(content, key, path.stat().st_mtime)

    def _picture(self, stored):
        if isinstance(stored, dict) and stored.get('parts'):
            return self._folder().joinpath(*[str(p) for p in stored['parts']])
        return None

    def before_send(self, key, item):
        need_name(key)
        for entry in item.content['files'].values():
            path = self._picture(json.loads((self._folder() / key / f'{key}.json').read_text(encoding='utf-8'))
                                 .get('background_filename'))
            self.send_file(path, entry)

    def check(self, content):
        need_name(content.get('name'))
        if self._ours(content['name']) or not isinstance(content.get('theme'), dict):
            raise ValueError('it isn’t readable')
        for name in content.get('files') or {}:
            need_name(name)
        super().check(content)

    def put(self, key, record, expected):
        content = record['content']
        name = key or content['name']
        folder = self._folder() / name
        now = self.read(name)
        if (now.hash if now else None) != expected:
            raise core.Changed()
        ready = {file: self.fetch(entry, _own_folder() / 'arriving', Path(file).suffix)
                 for file, entry in content['files'].items()}
        try:
            def work():
                folder.mkdir(parents=True, exist_ok=True)
                data = dict(content['theme'], theme_name=name, version=2, background_filename=None,
                            background_source=None)
                for file, path in ready.items():
                    os.replace(str(path), str(folder / file))
                    data['background_filename'] = data['background_source'] = {
                        'parts': [name, file], 'json_meta': {'class': 'Path', 'version': 1}}
                tmp = folder / f'{name}.json.part'
                tmp.write_text(json.dumps(data), encoding='utf-8')
                os.replace(str(tmp), str(folder / f'{name}.json'))
            _on_main(work)
        finally:
            for path in ready.values():
                if path.exists():
                    path.unlink()
        return name

    def remove(self, key):
        def work():
            manager = _registry().get('theme_manager')
            settings = _settings()
            if key in (str(settings.value('themes/global theme')), str(settings.value('servicemanager/service theme'))):
                return False  # it is in use here
            if key in manager.get_theme_names():
                manager.delete_theme(key)
                manager.load_themes()
            return True
        return _on_main(work)

    def lost(self, key, record):
        name = with_name(record['content']['name'], record['by'])
        if self.read(name) is None:
            self.put(None, dict(record, content=dict(record['content'], name=name)), None)
            self.after([name])

    def after(self, keys):
        def load():
            manager = _registry().get('theme_manager')
            manager.load_themes()
            from . import theme_design
            theme_design.refit()  # words that go in a part of the screen: that part of this computer's screen
            names = [k for k in keys if k in manager.get_theme_names()]
            if names:
                manager.update_preview_images(names)
            from .live_api import list_themes, set_theme
            current = list_themes().get('current')
            if current in names:
                set_theme(current)
        _on_main(load)


class Looks(Shared):
    """The look of Bible passages: the usual one, the saved ones, and the church's names for the Bible's books."""
    name, label, named = 'looks', ('Bible look', 'Bible looks'), True
    USUAL, BOOKS, SAVED = 'Usual Bible look', 'Bible book names', 'Bible look: '

    def _look(self, title, look):
        look = dict(look)
        content = {'title': title, 'look': look, 'files': {}}
        picture = str(look.pop('bg_image', '') or '')
        if picture and Path(picture).is_file():
            content['files']['picture' + Path(picture).suffix.lower()] = self.sync.hashes.of(Path(picture))
        return core.Item(content, title)

    def _now(self):
        from . import bible_look

        def work():
            return (bible_look.load_look() if str(_settings().value(bible_look.LOOK_KEY) or '').strip() else None,
                    bible_look.saved_looks(), bible_look._stored(bible_look.ABBR_KEY))
        return _on_main(work)

    def snapshot(self):
        usual, saved, books = self._now()
        out = {}
        if usual is not None:
            out[self.USUAL] = self._look(self.USUAL, usual)
        for name, look in saved.items():
            out[self.SAVED + name] = self._look(self.SAVED + name, look)
        if books:
            out[self.BOOKS] = core.Item({'title': self.BOOKS, 'look': dict(books), 'files': {}}, self.BOOKS)
        return out

    def before_send(self, key, item):
        if not item.content['files']:
            return
        usual, saved, _ = self._now()
        look = usual if key == self.USUAL else saved.get(key[len(self.SAVED):])
        for entry in item.content['files'].values():
            self.send_file(look['bg_image'], entry)

    def check(self, content):
        title = content.get('title')
        if not isinstance(content.get('look'), dict) or not isinstance(title, str) or not (
                title in (self.USUAL, self.BOOKS) or title.startswith(self.SAVED)):
            raise ValueError('it isn’t readable')
        for name in content.get('files') or {}:
            need_name(name)
        super().check(content)

    def put(self, key, record, expected):
        from . import bible_look
        content = record['content']
        title, look = key or content['title'], dict(content['look'], bg_image='')
        for name, entry in content['files'].items():
            path = _own_folder() / 'look pictures' / (entry[0][:24] + Path(name).suffix)
            if not path.is_file():
                os.replace(str(self.fetch(entry, path.parent, path.suffix)), str(path))
            look['bg_image'] = str(path)

        def work():
            now = self.snapshot().get(title)
            if (now.hash if now else None) != expected:
                raise core.Changed()
            if title == self.USUAL:
                bible_look.apply_look(look)
            elif title == self.BOOKS:
                _settings().setValue(bible_look.ABBR_KEY, json.dumps(content['look']))
            else:
                bible_look.save_named_look(title[len(self.SAVED):], look)
        _on_main(work)
        return title

    def remove(self, key):
        from . import bible_look
        if not key.startswith(self.SAVED):
            return False
        _on_main(lambda: bible_look.delete_named_look(key[len(self.SAVED):]))

    def lost(self, key, record):
        from . import bible_look
        content, title = record['content'], record['content']['title']
        if title == self.BOOKS:
            return
        name = 'Usual' if title == self.USUAL else title[len(self.SAVED):]
        title = self.SAVED + bible_look.look_name(with_name(name, record['by'])[:40])
        if title not in self.snapshot():
            self.put(None, dict(record, content=dict(content, title=title)), None)


class SongNames(Shared):
    """The songs' names, spoken, for the Band page (band_names.py)."""
    name, label, named = 'names', ('spoken song name', 'spoken song names'), True

    def snapshot(self):
        out = {}
        for key, path in band_names.stored().items():
            out[key] = core.Item({'title': path.stem, 'files': {'name.wav': self.sync.hashes.of(path)}}, path.stem)
        return out

    def before_send(self, key, item):
        self.send_file(band_names.stored()[key], item.content['files']['name.wav'])

    def check(self, content):
        if not isinstance(content.get('title'), str) or not band_names.key(content['title']) or \
                list(content.get('files') or {}) != ['name.wav']:
            raise ValueError('it isn’t readable')
        super().check(content)

    def put(self, key, record, expected):
        content = record['content']
        path = self.fetch(content['files']['name.wav'], band_names.folder())
        try:
            data = path.read_bytes()
        finally:
            path.unlink()
        key = key or band_names.key(content['title'])
        now = self.snapshot().get(key)
        if (now.hash if now else None) != expected:
            raise core.Changed()
        band_names.save(content['title'], data)
        return key

    def remove(self, key):
        path = band_names.stored().get(key)
        if path:
            path.unlink()


class Services(Shared):
    name, label, named, deletes = 'services', ('service', 'services'), True, False
    kept_note = 'the other one is saved next to it'

    def __init__(self, sync):
        super().__init__(sync)
        self.take = None  # the operator asked for the newer version of the open service
        self.closing = False

    def show(self, title):
        return re.sub(r'\.osz$', '', title, flags=re.IGNORECASE)

    @property
    def folder(self):
        return self.sync.services

    def snapshot(self):
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            paths = [p for p in self.folder.iterdir() if p.suffix.lower() == '.osz' and not p.name.startswith('.')]
        except OSError:
            return None
        out = {}
        for path in paths:
            try:
                stat = path.stat()
                if time.time() - stat.st_mtime > RECENT_SERVICES and not self._template(path):
                    continue
                if self.closing and stat.st_size > AT_CLOSING:
                    return None
                item = self.read(path.name)
                if item is not None:
                    out[path.name] = item
            except (OSError, ValueError) as error:
                log.warning('Sunday Prep sync: %s not read: %s', path.name, error)
                self.sync.unreadable.append({'what': self.show(path.name), 'why': str(error)[:200]})
                entry = self.sync.state['items'].get(self.name, {}).get(core.named_uid(self.name, path.name))
                if entry and entry.get('key'):
                    return None  # not "gone": it just can't be read now
        return out

    @staticmethod
    def _template(path):
        from .autorun import service_label
        return service_label(path) is not None

    def read(self, key):
        path = self.folder / key
        if not path.is_file():
            return None
        return core.Item({'name': key, 'files': {'service': self.sync.hashes.of(path)}}, key, path.stat().st_mtime)

    def before_send(self, key, item):
        need_name(key)
        self.send_file(self.folder / key, item.content['files']['service'])

    def check(self, content):
        need_name(content.get('name'))
        if not content['name'].lower().endswith('.osz') or list(content.get('files') or {}) != ['service']:
            raise ValueError('it isn’t an OpenLP service')
        super().check(content)

    def _open_now(self):
        current = _on_main(lambda: _registry().get('service_manager').file_name())
        return Path(str(current)) if current else None

    def holds(self, uid, key, record):
        current = self._open_now()
        if key is None or self.take == uid or current is None or current.name != key:
            return None
        try:
            here = current.exists() and current.samefile(self.folder / key)
        except OSError:
            here = current == self.folder / key
        return {'name': self.show(key)} if here else None

    def put(self, key, record, expected):
        content = record['content']
        name = key or content['name']
        path = self.folder / name
        ready = self.fetch(content['files']['service'], self.folder)
        try:
            with zipfile.ZipFile(str(ready)) as archive:
                if not any(n.endswith('.osj') for n in archive.namelist()):
                    raise ValueError('it isn’t an OpenLP service')
            when = min(record['time'], time.time())
            os.utime(str(ready), (when, when))
            now = self.read(name)
            if (now.hash if now else None) != expected:
                raise core.Changed()
            os.replace(str(ready), str(path))
        except zipfile.BadZipFile:
            raise ValueError('it isn’t an OpenLP service')
        finally:
            if ready.exists():
                ready.unlink()
        return name

    def lost(self, key, record):
        name = with_name(self.show(record['content']['name']), record['by']) + '.osz'
        if not (self.folder / name).exists():
            self.put(None, dict(record, content=dict(record['content'], name=name)), None)


# ----- the folder other computers can see ---------------------------------------------------------------------------

def cloud_places(home=None, system=None, env=None):
    """[(name, path)] of the cloud folders found on this computer."""
    home, system = Path(home or Path.home()), system or sys.platform
    env = os.environ if env is None else env
    found = []

    def add(name, path):
        try:
            if path and Path(path).is_dir() and str(path) not in [str(p) for _, p in found]:
                found.append((name, Path(path)))
        except OSError:
            pass
    if system == 'darwin':
        add('iCloud Drive', home / 'Library' / 'Mobile Documents' / 'com~apple~CloudDocs')
        try:
            stores = sorted((home / 'Library' / 'CloudStorage').iterdir())
        except OSError:
            stores = []
        for store in stores:
            name, _, account = store.name.partition('-')
            name = {'GoogleDrive': 'Google Drive'}.get(name, name)
            add(name, store / 'My Drive' if (store / 'My Drive').is_dir() else store)
    if system == 'win32':
        add('iCloud Drive', home / 'iCloudDrive')
        for key in ('OneDrive', 'OneDriveCommercial', 'OneDriveConsumer'):
            add('OneDrive', env.get(key))
        add('Google Drive', 'G:\\My Drive')
    info = Path(env.get('LOCALAPPDATA') or home) / 'Dropbox' / 'info.json' if system == 'win32' else \
        home / '.dropbox' / 'info.json'
    try:
        for account in json.loads(info.read_text(encoding='utf-8')).values():
            add('Dropbox', account.get('path'))
    except (OSError, ValueError, AttributeError):
        pass
    add('Dropbox', home / 'Dropbox')
    add('OneDrive', home / 'OneDrive')
    add('Google Drive', home / 'Google Drive')
    return found


def list_folder(path):
    """The folders in a folder, to choose from (names only)."""
    path = Path(path).expanduser()
    if not path.is_absolute() or not path.is_dir():
        raise ValueError('that folder isn’t there')
    try:
        inside = sorted((p.name for p in path.iterdir() if p.is_dir() and not p.name.startswith('.')),
                        key=str.casefold)
    except OSError:
        raise ValueError('this computer doesn’t let OpenLP look in that folder')
    parent = str(path.parent) if path.parent != path else ''
    return {'path': str(path), 'parent': parent, 'folders': inside[:500],
            'joined': shared_root(path).joinpath('about.json').is_file()}


def shared_root(folder):
    folder = Path(folder)
    if folder.name == core.ROOT_NAME or (folder / 'about.json').is_file() and (folder / 'records').is_dir():
        return folder
    return folder / core.ROOT_NAME


def computer_name():
    if sys.platform == 'darwin':
        try:
            name = subprocess.run(['/usr/sbin/scutil', '--get', 'ComputerName'], capture_output=True, text=True,
                                  timeout=5).stdout.strip()
            if name:
                return name[:60]
        except (OSError, subprocess.SubprocessError):
            pass
    return re.sub(r'\.(local|lan|home)$', '', platform.node() or '', flags=re.IGNORECASE)[:60] or 'This computer'


# ----- the running sync ------------------------------------------------------------------------------------------

class Sync:
    def __init__(self, version=''):
        self.version = version
        self.lock = threading.Lock()  # one round at a time
        self.wake = threading.Event()
        self.stopping = False
        self.thread = None
        self.run = uuid.uuid4().hex[:12]
        self.engine = self.shared = self.services = None
        self.unreadable = []
        self.status = {'last': 0, 'error': '', 'working': False, 'report': {}}
        self.moved = (None, 0.0)
        self.force = False
        self.state, self.hashes = {}, Hashes({})
        self.pruned = 0.0

    # --- settings ---

    def settings(self):
        def read():
            value = _settings().value
            return {'folder': str(value(FOLDER_KEY) or ''), 'name': str(value(NAME_KEY) or ''),
                    'device': str(value(DEVICE_KEY) or ''), 'services': str(value(SERVICES_KEY) or '')}
        return _on_main(read)

    @staticmethod
    def _set(key, value):
        _on_main(lambda: _settings().setValue(key, value))

    @staticmethod
    def default_services():
        from . import control
        folder = control._service_folder()
        if folder is None or folder.name == 'recovery' or not folder.is_dir():
            return _own_folder() / 'services'
        return folder

    def setup(self, folder, name='', services=''):
        folder = Path(str(folder).strip()).expanduser()
        if not folder.is_absolute() or not folder.is_dir():
            raise ValueError('that folder isn’t there')
        data = _on_main(_data_folder)
        if data == shared_root(folder) or data in shared_root(folder).parents:
            raise ValueError('choose a folder outside OpenLP’s own data folder')
        services = Path(str(services).strip()).expanduser() if str(services).strip() else \
            _on_main(self.default_services)
        root = shared_root(folder)
        if not services.is_absolute() or root == services or root in services.parents:
            raise ValueError('choose another folder for the services on this computer')
        with self.lock:
            before = self.settings()
            shared = core.SharedFolder(root, before['device'] or uuid.uuid4().hex[:8])
            try:
                shared.ensure()
                services.mkdir(parents=True, exist_ok=True)
            except (core.Trouble, OSError) as error:
                raise ValueError(str(error))
            if before['folder'] != str(root):
                from . import backup, live_api
                try:
                    _on_main(lambda: backup.openlp_backup(live_api._state['folder'](), force=True))
                except Exception:
                    log.exception('Sunday Prep sync: no backup before joining')
                    raise ValueError('a backup of this computer’s songs couldn’t be made first, so nothing was joined')
                self._save_state({})  # a new group: nothing known yet, so nothing can be deleted
            self._set(DEVICE_KEY, shared.device)
            self._set(NAME_KEY, ' '.join(str(name).split())[:60] or before['name'] or computer_name())
            self._set(SERVICES_KEY, str(services))
            self._set(FOLDER_KEY, str(root))
            self.engine = None
        self.start()
        self.wake.set()

    def rename(self, name):
        name = ' '.join(str(name).split())[:60]
        if not name:
            raise ValueError('give this computer a name')
        self._set(NAME_KEY, name)
        if self.engine is not None:
            self.engine.name = name
        self.wake.set()

    def off(self):
        self._set(FOLDER_KEY, '')
        self.engine = None
        self.status.update(error='', report={})

    # --- what is known from last time ---

    def _state_path(self):
        return _own_folder() / 'sync.json'

    def _save_state(self, state=None):
        if state is not None:
            self.state = state
        path = self._state_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix('.tmp')
        tmp.write_text(json.dumps(self.state, ensure_ascii=False), encoding='utf-8')
        os.replace(str(tmp), str(path))

    def _load(self, settings):
        try:
            self.state = json.loads(self._state_path().read_text(encoding='utf-8'))
            if not isinstance(self.state, dict) or not isinstance(self.state.get('items', {}), dict):
                raise ValueError('not a sync file')
        except FileNotFoundError:
            self.state = {}
        except (OSError, ValueError):
            log.exception('Sunday Prep sync: starting afresh')  # which never deletes anything
            self.state = {}
        self.state.pop('answer', None)
        self.hashes = Hashes(self.state.setdefault('hashes', {}))
        self.services = Path(settings['services']) if settings['services'] else _own_folder() / 'services'
        self.shared = core.SharedFolder(settings['folder'], settings['device'])
        self.service_kind = Services(self)
        kinds = [Themes(self), Looks(self), Songs(self), CustomSlides(self), SongNames(self),
                 self.service_kind]
        self.engine = core.Engine(self.shared, self.state, kinds, settings['name'], save=self._save_state)
        self.engine.version, self.engine.run = self.version, self.run

    # --- the thread ---

    def start(self):
        if self.thread is None or not self.thread.is_alive():
            self.stopping = False
            self.thread = threading.Thread(target=self._go, name='ALLive sync', daemon=True)
            self.thread.start()

    def _go(self):
        while not self.stopping:
            try:
                if not self.round():
                    return  # switched off
            except Exception:
                log.exception('Sunday Prep sync')
            self.wake.wait(EVERY)
            if self.wake.is_set():
                time.sleep(.3)  # several changes in a row go together
                self.wake.clear()

    def busy(self):
        """Is something live that a change could disturb? An item left on screen for a while isn't."""
        def look():
            live = _registry().get('live_controller')
            if live.service_item is None:
                return None
            from .live_api import media_state
            media = media_state()
            if media.get('video') and media.get('playing'):
                return True
            return [str(live.service_item.unique_identifier), int(live.selected_row or 0)]
        now = _on_main(look)
        if now is None or now is True:
            return bool(now)
        if self.moved[0] != now:
            self.moved = (now, time.monotonic())
        return time.monotonic() - self.moved[1] < QUIET

    def round(self, receive=True):
        """One look at everything. False when syncing is switched off."""
        with self.lock:
            return self._round(receive)

    def _round(self, receive):
        settings = self.settings()
        if not settings['folder'] or self.stopping and receive:
            return False
        self.status['working'] = True
        started = time.monotonic()
        try:
            if self.engine is None:
                self._load(settings)
            force, self.force = self.force, False
            self.unreadable = []
            report = self.engine.cycle(receive=receive, busy=receive and not force and self.busy())
            report['skipped'] = (report['skipped'] + self.unreadable)[:50]
            if receive:
                self._history()
                if time.time() - self.pruned > 24 * 3600:
                    self.engine.prune(self.service_kind, FORGET_SERVICES,
                                      lambda r: self.service_kind._template(Path(r['title'])))
                    self.hashes.tidy()
                    self.pruned = time.time()
                    self._save_state()
            self._ask_icloud()
            self.status.update(last=time.time(), error='', report=report)
        except core.Copied:
            log.warning('Sunday Prep sync: another computer has this one\'s id; taking a new one')
            self._set(DEVICE_KEY, uuid.uuid4().hex[:8])
            self.engine = None
            self.wake.set()
        except core.Trouble as error:
            self.status['error'] = str(error)
        except Exception as error:
            log.exception('Sunday Prep sync')
            self.status['error'] = f'Syncing stopped half-way ({str(error)[:150] or type(error).__name__}). It tries ' \
                                   f'again by itself.'
        finally:
            self.status['working'] = False
            log.debug('Sunday Prep sync: %.2f seconds', time.monotonic() - started)
        return True

    def _history(self):
        """When songs were last sung, from every computer."""
        from .live_api import _history
        history = _history()
        others = [play for plays in self.shared.histories().values() for play in plays]
        if others:
            _on_main(lambda: history.merge(others))
        plays = history.load()
        stamp = core.digest(plays)
        if plays and (self.state.get('history') != stamp
                      or not (self.shared.root / 'history' / f'{self.shared.device}.json').exists()):
            self.shared.write_history(plays)
            self.state['history'] = stamp
            self._save_state()

    def _ask_icloud(self):
        wanted, self.shared.wanted = sorted(self.shared.wanted)[:200], set()
        if not wanted or sys.platform != 'darwin':
            return
        try:
            for stub in wanted:
                stub = Path(stub)
                subprocess.run(['/usr/bin/brctl', 'download', str(stub.with_name(stub.name[1:-len('.icloud')]))],
                               capture_output=True, timeout=20)
        except (OSError, subprocess.SubprocessError):
            log.debug('Sunday Prep sync: iCloud not asked', exc_info=True)

    def stop(self):
        """OpenLP is closing: send what was just changed, but never hold up the closing."""
        self.stopping = True
        self.wake.set()
        if self.engine is None or not self.lock.acquire(timeout=1):
            return
        try:
            self.service_kind.closing = True
            self._round(receive=False)
        finally:
            self.lock.release()

    # --- for the Live screen ---

    def describe(self):
        settings = self.settings()
        report = self.status['report']
        if not settings['folder']:
            return {'on': False, 'name': settings['name'] or computer_name(),
                    'services': settings['services'] or str(_on_main(self.default_services))}
        now = time.time()
        return {'on': True, 'folder': settings['folder'], 'name': settings['name'], 'services': settings['services'],
                'outside': _on_main(self.outside), 'working': self.status['working'], 'error': self.status['error'],
                'last': int(now - self.status['last']) if self.status['last'] else None,
                'computers': [{'name': c['name'], 'me': c['id'] == settings['device'],
                               'seen': int(max(0, now - c['seen']))} for c in report.get('computers', [])],
                'counts': report.get('counts', {}), 'question': report.get('question'),
                'joining': bool(report.get('joining')), 'fetching': report.get('fetching', 0),
                'waiting': [w['title'] for w in report.get('waiting', [])][:100],
                'held': [{key: h[key] for key in ('uid', 'name', 'by', 'when')} for h in report.get('held', [])],
                'skipped': report.get('skipped', [])[:20],
                'notes': [{'ago': int(max(0, now - n['when'])), 'text': n['text']}
                          for n in list(self.state.get('notes', []))[:12]]}

    def outside(self):
        """The open service's name when it is saved somewhere the other computers don't get it from (main thread)."""
        folder, current = services_folder(), _registry().get('service_manager').file_name()
        if folder is None or not current or Path(str(current)).parent.name == 'recovery':
            return ''
        current = Path(str(current))
        try:
            return '' if current.parent.samefile(folder) else current.stem
        except OSError:
            return ''

    def answer(self, choice):
        if choice not in ('send', 'shared'):
            raise ValueError('choose one of the two')
        with self.lock:
            self.state['answer'] = choice
        self.force = True
        self.wake.set()

    def open_newer(self, uid, discard=False):
        """Put the newer version of the open service in place and open it."""
        manager = _registry().get('service_manager')
        with self.lock:
            entry = self.state.get('items', {}).get('services', {}).get(str(uid)) if self.engine else None
            if not entry or not entry.get('key'):
                raise ValueError('that service isn’t there any more')
            if _on_main(manager.is_modified) and not discard:
                return {'unsaved': True}
            self.service_kind.take, self.force = str(uid), True
            try:
                self._round(receive=True)
            finally:
                self.service_kind.take = None
            if self.status['error']:
                raise ValueError(self.status['error'])
            if any(h['uid'] == uid for h in self.status['report'].get('held', [])):
                raise ValueError('the newer version hasn’t arrived yet. Try again in a minute')
            path = self.services / entry['key']

        def load():
            from . import flow
            if manager.load_file(path) is False:
                raise ValueError('OpenLP couldn’t open it')
            flow.forget()
        _on_main(load)
        return {'opened': self.service_kind.show(path.name)}


_state = {'sync': None}


def start(version=''):
    """At start-up (main thread)."""
    if _state['sync'] is None:
        _state['sync'] = Sync(version)
    if str(_settings().value(FOLDER_KEY) or ''):
        _state['sync'].start()


def stop():
    if _state['sync'] is not None:
        _state['sync'].stop()
        _state['sync'] = None


def services_folder():
    """Where services are kept while syncing is on, or None (main thread)."""
    settings = _settings()
    if _state['sync'] is None or not str(settings.value(FOLDER_KEY) or ''):
        return None
    folder = str(settings.value(SERVICES_KEY) or '')
    return Path(folder) if folder else None


def nudge():
    """Something was saved: send it soon."""
    sync = _state['sync']
    if sync is not None and sync.engine is not None:
        sync.wake.set()


def add_routes(views, answer):
    from flask import request
    from openlp.core.api.lib import login_required
    from .projector import is_local_address

    def running():
        if _state['sync'] is None:
            raise ValueError('syncing starts when OpenLP has finished opening')
        return _state['sync']

    def here():
        if not is_local_address(request.remote_addr):
            raise ValueError('set this up on the computer itself, not from another device')

    @views.route('/sync')
    def sync_get():
        return answer(lambda data: dict(running().describe(), here=is_local_address(request.remote_addr)))

    @views.route('/sync/places')
    def sync_places():
        def work(data):
            here()
            path = request.args.get('path', '')
            if path:
                return list_folder(path)
            found = [{'name': name, 'path': str(place), 'joined': shared_root(place).joinpath('about.json').is_file()}
                     for name, place in cloud_places()]
            return {'places': found, 'home': str(Path.home())}
        return answer(work)

    @views.route('/sync', methods=['POST'])
    @login_required
    def sync_post():
        def work(data):
            sync, action = running(), str(data.get('action', ''))
            if action in ('setup', 'off', 'answer'):
                here()
            if action == 'setup':
                sync.setup(data.get('folder', ''), data.get('name', ''), data.get('services', ''))
            elif action == 'off':
                sync.off()
            elif action == 'rename':
                sync.rename(data.get('name', ''))
            elif action == 'now':
                sync.force = bool(data.get('live'))
                sync.wake.set()
            elif action == 'answer':
                sync.answer(data.get('choice'))
            elif action == 'share':
                from . import control
                name = _on_main(sync.outside)
                saved = _on_main(lambda: control.save_service(name, bool(data.get('replace')))) if name else None
                if saved == 'exists':
                    raise ValueError('there is already a service with that name in the shared services. Save it with '
                                     'another name')
                if not saved:
                    raise ValueError('the service couldn’t be saved')
            elif action == 'open':
                return sync.open_newer(str(data.get('uid', '')), bool(data.get('discard')))
            else:
                raise ValueError('unknown action')
            return sync.describe()
        return answer(work)
