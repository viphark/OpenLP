"""
Bringing songs in from files, sending them out, and tidying up double ones, from the Live screen.

Files are read and compared off OpenLP's main thread, so the slides keep moving. The operator sees what was found, and
which songs the library already has, before anything is added; the songs then go in a few at a time.
"""
import json
import logging
import secrets
import threading
import time

from . import song_duplicates, song_files

log = logging.getLogger(__name__)

KEEP_FOR = 60 * 60  # seconds the songs that were read wait for the yes
AT_ONCE = 25

_lock = threading.Lock()
_pending = {}


# ----- the library ----------------------------------------------------------------------------------------------------

def _rows():
    """The library's songs as plain rows (main thread; quick, as nothing is worked out here)."""
    from sqlalchemy import text

    from .song_edit import _songs
    session = _songs().manager.session
    songs = [dict(r._mapping) for r in session.execute(text(
        'SELECT id, title, alternate_title, lyrics, verse_order, copyright, comments, ccli_number, create_date, '
        'temporary FROM songs'))]
    authors = [tuple(r) for r in session.execute(text(
        'SELECT DISTINCT j.song_id, a.display_name FROM authors_songs j JOIN authors a ON a.id = j.author_id'))]
    topics = [tuple(r) for r in session.execute(text(
        'SELECT j.song_id, t.name FROM songs_topics j JOIN topics t ON t.id = j.topic_id'))]
    return songs, authors, topics


def library(on_main):
    songs, authors, topics = on_main(_rows)
    added = {row['id']: str(row['create_date'] or '')[:10] for row in songs}
    found = song_files.from_rows(songs, authors, topics)
    for song in found:
        song['added'] = added[song['id']]
    return found


# ----- bringing in ----------------------------------------------------------------------------------------------------

def read(files, on_main):
    """What these files hold: every song with its first words, and the library's own song if it has it already."""
    if sum(len(data) for _, data in files) > song_files.MAX_BYTES:
        raise ValueError('That is too much for one time. Send the files in parts.')
    with _lock:
        _pending.clear()
        songs, problems = song_files.read(files)
        if not songs:
            raise ValueError(' '.join(problems[:5]) or 'No songs were found.')
        have = library(on_main)
        index = song_duplicates.Index(song_duplicates.Print(s) for s in have)
        listed, seen = [], song_duplicates.Index([])
        for n, song in enumerate(songs):
            mark = song_duplicates.Print(song)
            place, kind = index.best(mark)
            known = {'kind': kind, 'title': have[place]['title'], 'id': have[place]['id']} if kind else None
            twice = next((m for m in seen.near(mark)
                          if song_duplicates.compare(mark, seen.prints[m])[0] == 'same'), None)
            seen.add(mark)
            listed.append({'n': n, 'title': song['title'], 'authors': song['authors'], 'file': song['file'],
                           'format': song['format'], 'sections': len(song['sections']), 'words': _first(song),
                           'known': known, 'twice': twice is not None, 'folders': song['folders'],
                           'copyright': song['copyright'], 'ccli': song['ccli']})
        token = secrets.token_hex(8)
        _pending.update(token=token, songs=songs, added={}, until=time.monotonic() + KEEP_FOR)
    return {'token': token, 'songs': listed, 'problems': problems[:200], 'folders': on_main(_folders)}


def _first(song):
    from .live_api import TAGS
    rows = [TAGS.sub('', r).strip() for r in song['sections'][0]['text'].split('\n')]
    return '\n'.join([r for r in rows if r and not r.startswith('[-')][:2])


def _folders():
    from .live_api import song_folders
    return song_folders()


def look(token, n):
    """All the words of a song that was read."""
    with _lock:
        song = _waiting(token)[int(n)]
        return {'title': song['title'], 'sections': song['sections'], 'order': song['order']}


def _waiting(token):
    if not token or token != _pending.get('token') or time.monotonic() > _pending['until']:
        _pending.clear()
        raise ValueError('That was too long ago. Choose the files again.')
    return _pending['songs']


def add(token, picks, folder, own_folders, last, on_main):
    """Add some of the songs that were read (at most AT_ONCE). Asking for the same song again doesn't add it twice."""
    picks = [int(n) for n in picks]
    if len(picks) > AT_ONCE:
        raise ValueError('too many songs at once')
    problems = []
    with _lock:
        songs, added = _waiting(token), _pending['added']
        for n in picks:
            if n in added or not 0 <= n < len(songs):
                continue
            song = songs[n]
            folders = ([folder] if folder else []) + (song['folders'] if own_folders else [])
            try:
                added[n] = on_main(lambda: _add_one(song, folders))
            except ValueError as error:
                problems.append(f'“{song["title"]}”: {error}.')
            except Exception as error:
                log.exception('Sunday Prep: song not added')
                problems.append(f'“{song["title"]}”: OpenLP couldn\'t save it ({error}).')
        _pending['until'] = time.monotonic() + KEEP_FOR
        ids = [added[n] for n in picks if n in added]
        if last:
            on_main(_refresh)
            _pending.clear()
    return {'added': ids, 'problems': problems}


def _add_one(song, folders):
    from .live_api import create_folder
    from .song_edit import save_song
    names = [name for name in (create_folder(f) for f in folders) if name]
    data = {k: song[k] for k in ('title', 'alternate', 'authors', 'ccli', 'copyright', 'comments', 'sections', 'order')}
    return save_song(dict(data, folders=names, allow_duplicate=True), refresh=False)['id']


def _refresh():
    from openlp.core.common.registry import Registry
    Registry().execute('songs_load_list')


# ----- sending out ----------------------------------------------------------------------------------------------------

def send_out(kind, folder, song_id, on_main):
    """(file name, bytes) of one song, or a zip of a folder's songs or all of them."""
    if kind not in song_files.WRITERS:
        raise ValueError('choose a kind of file')
    songs = library(on_main)
    if song_id:
        song = next((s for s in songs if str(s['id']) == str(song_id)), None)
        if song is None:
            raise ValueError('that song isn\'t in the library any more')
        return song_files.write_one(song, kind)
    if folder:
        songs = [s for s in songs if any(f == folder or f.startswith(folder + ' / ') for f in s['folders'])]
    songs = [s for s in songs if s['sections']]
    if not songs:
        raise ValueError('there are no songs there')
    name = song_files.file_name(folder.replace(' / ', ' - ') if folder else 'All songs')
    return f'{name}.zip', song_files.write_zip(songs, kind)


# ----- double ones ----------------------------------------------------------------------------------------------------

def _ignored_path():
    from .song_edit import _store_path
    return _store_path().with_name('different_songs.json')


def _ignored():
    try:
        data = json.loads(_ignored_path().read_text(encoding='utf-8'))
        return [tuple(pair) for pair in data if isinstance(pair, list) and len(pair) == 4]
    except (OSError, ValueError, TypeError):
        return []


def duplicates(on_main):
    """Groups of songs that look the same, with what is needed to choose between them."""
    songs = library(on_main)
    title = {s['id']: s['title'] for s in songs}
    # with their titles, as OpenLP uses the number of a deleted song again
    ignored = [(a, b) for a, b, one, two in _ignored() if title.get(a) == one and title.get(b) == two]
    groups = []
    for group in song_duplicates.find(songs, ignored):
        members = [songs[n] for n in group['songs']]
        details = [{'id': s['id'], 'title': s['title'], 'authors': s['authors'], 'ccli': s['ccli'],
                    'copyright': s['copyright'], 'folders': s['folders'], 'added': s['added'],
                    'order': s['order'], 'sections': [{'tag': x['tag'], 'text': x['text']} for x in s['sections']],
                    'chords': any(song_files._CHORD.search(x['text']) for x in s['sections'])} for s in members]
        # the one with most to it first: that is the one to keep, unless the operator chooses another
        details.sort(key=lambda s: (-(bool(s['ccli']) + bool(s['copyright']) + bool(s['authors']) + bool(s['order']) +
                                      s['chords']), -len(s['sections']), s['id']))
        groups.append({'kind': group['kind'], 'songs': details})
    return {'groups': groups, 'songs': len(songs)}


def different(ids, on_main):
    """The operator says these are different songs: they aren't shown together again."""
    title = {s['id']: s['title'] for s in library(on_main)}
    ids = sorted({int(i) for i in ids} & set(title))
    pairs = [list(p) for p in _ignored()]
    for n, a in enumerate(ids):
        pairs += [[a, b, title[a], title[b]] for b in ids[n + 1:]]
    path = _ignored_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(pairs[-5000:], ensure_ascii=False), encoding='utf-8')
    tmp.replace(path)
    return {'kept': len(ids)}


def keep_one(keep, remove):
    """
    Keep one song and take the others out (main thread). The one kept also gets their folders, and their writers, CCLI
    number, copyright, order, notes and click tempo where it has none. The others stay with the deleted songs, to
    bring back.
    """
    from . import band, song_edit
    keep = int(keep)
    remove = [int(i) for i in dict.fromkeys(remove) if int(i) != keep]
    if not remove:
        raise ValueError('there is no other song to take out')
    kept = song_edit._song(keep)
    others = [song_edit._song(i) for i in remove]
    for other in others:
        if other.media_files:
            raise ValueError(f'“{other.title}” has a backing track. Keep that one, or delete it in OpenLP')
    content = song_edit.song_content(kept)
    before = dict(content)
    for other in map(song_edit.song_content, others):
        content['folders'] = sorted(set(content['folders']) | set(other['folders']))
        unknown = [a.lower() for a in content['authors']] in ([], ['author unknown'])
        if unknown and other['authors']:
            content['authors'] = other['authors']
        for field in ('ccli', 'copyright', 'comments', 'alternate'):
            content[field] = content[field] or other[field]
        tempo = band.song_tempo(other['comments'])  # a line the kept song may lack though it has notes
        if tempo and not band.song_tempo(content['comments']):
            content['comments'] = band.comments_with_tempo(content['comments'], **tempo)
        if not content['order'] and set(other['order'].split()) <= {s['tag'] for s in content['sections']}:
            content['order'] = other['order']
    if content != before:
        song_edit.save_song(dict(content, id=keep))
    for other in remove:
        song_edit.delete_song(other)
    return {'kept': content['title'], 'removed': len(remove)}
