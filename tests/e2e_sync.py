"""
End-to-end check of "Keep computers the same": two real OpenLPs with their own data share one folder, as two church
computers share one through their cloud. What is changed on one has to arrive on the other.

    OPENLP_SRC=/path/to/openlp-3.1.5 python tests/e2e_sync.py /tmp/some-empty-dir

Starts both with tests/e2e_live.py (E2E_ONLY=serve) under xvfb-run. Needs Node with Playwright. Prints the
checks as JSON; exits 0 when all passed.
E2E_KEEP=1 leaves both open afterwards.
"""
import base64
import io
import json
import os
import signal
import sqlite3
import subprocess
import sys
import time
import urllib.error
import urllib.request
import wave
from pathlib import Path

HERE = Path(__file__).resolve().parent
work = Path(sys.argv[1]).resolve()
checks, notes = {}, {}


class Computer:
    def __init__(self, name, port):
        self.name, self.port, self.dir = name, port, work / name
        self.log = open(work / f'{name}.log', 'w')
        env = dict(os.environ, E2E_ONLY='serve', E2E_PORT=str(port))
        self.process = subprocess.Popen(
            ['xvfb-run', '-a', '-s', '-screen 0 2048x1152x24', sys.executable, str(HERE / 'e2e_live.py'),
             str(self.dir)], env=env, stdout=self.log, stderr=subprocess.STDOUT, start_new_session=True)

    def ask(self, path, body=None):
        request = urllib.request.Request(f'http://127.0.0.1:{self.port}/api/sunday-prep/{path}',
                                         json.dumps(body).encode() if body is not None else None,
                                         {'Content-Type': 'application/json'})
        try:
            with urllib.request.urlopen(request, timeout=60) as reply:
                return json.loads(reply.read() or b'{}')
        except urllib.error.HTTPError as error:
            text = error.read()
            return dict(json.loads(text) if text.startswith(b'{') else {}, status=error.code)

    def click(self, *what):
        """Do it on the Live screen itself. Returns the errors."""
        done = subprocess.run(['node', str(HERE / 'e2e_sync_browser.js'),
                               f'http://127.0.0.1:{self.port}/stage/abundant-life/', *what],
                              capture_output=True, text=True, timeout=90, cwd=str(work))
        return json.loads(done.stdout or 'null') if done.returncode == 0 else [done.stdout, done.stderr]

    def sync(self, live=False):
        """One round, waited for."""
        before = time.time()
        self.ask('sync', {'action': 'now', 'live': live})
        while time.time() < before + 40:
            time.sleep(.25)
            state = self.ask('sync')
            if not state['working'] and state['last'] is not None and state['last'] <= time.time() - before - .3:
                return state
        raise RuntimeError(f'{self.name} did not sync: {state}')

    def rows(self, database, query, *values):
        path = self.dir / 'Data' / database / f'{database}.sqlite'
        connection = sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)
        try:
            return connection.execute(query, values).fetchall()
        finally:
            connection.close()

    def write(self, database, changes):
        connection = sqlite3.connect(str(self.dir / 'Data' / database / f'{database}.sqlite'), timeout=20)
        with connection:
            for query, values in changes:
                connection.execute(query, values)
        connection.close()

    def songs(self):
        return sorted(t for t, in self.rows('songs', 'SELECT title FROM songs WHERE temporary IS NOT 1'))

    def song(self, title):
        return self.rows('songs', 'SELECT id, lyrics FROM songs WHERE title=?', title)[0]

    def edit(self, title, words, **more):
        song = self.ask(f'song-edit/{self.song(title)[0]}')
        song['sections'][0]['text'] = words
        return self.ask('song-edit', dict(song, **more))

    def stop(self):
        try:
            os.killpg(self.process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass


def rounds(*computers):
    out = [c.sync() for c in computers]
    return out[-1]


def check(name, value, note=None):
    checks[name] = bool(value)
    if not value:
        notes[name] = note


def run(a, b):
    cloud = work / 'Cloud Drive'
    cloud.mkdir()
    picture = a.dir / 'Baptism photo.png'

    # what is only on one of them
    a.ask('song-edit', {'title': 'Only on the iMac', 'order': 'v1',
                        'sections': [{'tag': 'v1', 'text': 'ព្រះអង្គល្អ\nGod is good'}], 'authors': ['A Writer']})
    b.ask('song-edit', {'title': 'Only on the MacBook', 'sections': [{'tag': 'v1', 'text': 'Another song'}],
                        'authors': [], 'order': 'v1'})
    check('off_at_first', a.ask('sync')['on'] is False)
    check('folder_must_exist', a.ask('sync', {'action': 'setup', 'folder': str(cloud / 'no')}).get('status') == 400)
    check('not_in_openlps_data',
          a.ask('sync', {'action': 'setup', 'folder': str(a.dir / 'Data')}).get('status') == 400)
    listing = a.ask('sync/places?path=' + urllib.request.quote(str(work)))
    check('folders_to_choose', 'Cloud Drive' in listing.get('folders', []), listing)
    state = a.ask('sync', {'action': 'setup', 'folder': str(cloud), 'name': 'iMac',
                           'services': str(a.dir / 'Services')})
    check('iMac_starts', state.get('on'), state)
    a.sync()
    errors = b.click('join', str(cloud), 'MacBook', str(b.dir / 'Services'))
    check('joining_on_the_screen', not errors, errors)
    for c in (a, b):
        check(f'{c.name}_backed_up_first', list(c.dir.rglob('*ackups/*.zip')))
    state = rounds(a, b, a, b)
    check('same_songs', a.songs() == b.songs() and len(set(a.songs())) == len(a.songs()), [a.songs(), b.songs()])
    check('songs_from_both', {'Only on the iMac', 'Only on the MacBook', 'Way Maker'} <= set(b.songs()), b.songs())
    check('khmer_words', 'ព្រះអង្គល្អ' in b.song('Only on the iMac')[1])
    check('both_computers_listed', sorted(c['name'] for c in state['computers']) == ['MacBook', 'iMac'], state)
    check('nothing_left_out', not state['skipped'] and not state['error'], state)
    check('writers', b.rows('songs', 'SELECT a.display_name FROM authors a JOIN authors_songs s ON s.author_id=a.id '
                                     'WHERE s.song_id=?', b.song('Only on the iMac')[0]) == [('A Writer',)])

    def written():
        return {p: p.stat().st_mtime_ns for p in (cloud / 'ALLive Sync' / 'records').rglob('*.json')}
    records = written()
    rounds(a, b)
    check('then_quiet', records == written())

    # an edit, and the song in the open service follows
    b.edit('Way Maker', 'You are here, new words')
    rounds(b, a)
    check('edit_arrives', 'new words' in a.song('Way Maker')[1])
    service = a.ask('service')
    item = next(i for i in service if i['title'] == 'Way Maker')
    check('open_service_follows', 'new words' in json.dumps(a.ask(f'item/{item["id"]}')), item)
    versions = a.ask(f'song-edit/{a.song("Way Maker")[0]}/versions')
    check('earlier_version_kept', 'moving in our midst' in json.dumps(versions), versions)

    # both at once
    a.edit('Goodness Of God', 'from the iMac')
    time.sleep(1.1)
    b.edit('Goodness Of God', 'from the MacBook')
    state = rounds(a, b, a, b)
    check('later_wins', 'from the MacBook' in a.song('Goodness Of God')[1] and
          'from the MacBook' in b.song('Goodness Of God')[1])
    for c in (a, b):
        check(f'{c.name}_keeps_the_other', 'from the iMac' in json.dumps(
            c.ask(f'song-edit/{c.song("Goodness Of God")[0]}/versions')))
    check('says_so', 'at the same time' in json.dumps(state['notes']), state['notes'])

    # deleting
    a.ask('song-delete', {'id': a.song('Only on the MacBook')[0]})
    rounds(a, b)
    check('delete_arrives', 'Only on the MacBook' not in b.songs() + a.songs(), [a.songs(), b.songs()])

    # a backing track, a songbook number, a topic, and taking them away again
    a.ask('song-edit', {'title': 'With a track', 'sections': [{'tag': 'v1', 'text': 'Sing'}], 'authors': [],
                        'order': 'v1'})
    song_id = a.song('With a track')[0]
    track = a.dir / 'Data' / 'songs' / 'audio' / str(song_id) / 'Backing.mp3'
    track.parent.mkdir(parents=True)
    track.write_bytes(b'not really music' * 1000)
    parts = ['songs', 'audio', str(song_id), 'Backing.mp3']
    a.write('songs', [
        ('INSERT INTO media_files (song_id, file_path, file_hash, type, weight) VALUES (?, ?, ?, ?, 0)',
         (song_id, json.dumps({'parts': parts, 'json_meta': {'class': 'Path', 'version': 1}}), 'x', 'audio')),
        ('INSERT INTO topics (id, name) VALUES (77, ?)', ('Christmas',)),
        ('INSERT INTO songs_topics (song_id, topic_id) VALUES (?, 77)', (song_id,)),
        ('INSERT INTO song_books (id, name, publisher) VALUES (77, ?, ?)', ('Hymnal', 'P')),
        ('INSERT INTO songs_songbooks (songbook_id, song_id, entry) VALUES (77, ?, ?)', (song_id, '12b'))])
    rounds(a, b, a)
    there = b.song('With a track')[0]
    stored = b.rows('songs', 'SELECT file_path FROM media_files WHERE song_id=?', there)
    copy = (b.dir / 'Data').joinpath(*json.loads(stored[0][0])['parts']) if stored else work / 'none'
    check('backing_track', copy.is_file() and copy.read_bytes() == track.read_bytes(), stored)
    check('topic_and_songbook', b.rows('songs', 'SELECT t.name, k.name, e.entry FROM songs_topics s JOIN topics t ON '
                                       't.id=s.topic_id JOIN songs_songbooks e ON e.song_id=s.song_id JOIN '
                                       'song_books k ON k.id=e.songbook_id WHERE s.song_id=?', there)
          == [('Christmas', 'Hymnal', '12b')])
    b.edit('With a track', 'Sing louder')
    rounds(b, a)
    check('edit_keeps_the_track', 'louder' in a.song('With a track')[1] and track.is_file() and len(
        a.rows('songs', 'SELECT id FROM media_files WHERE song_id=?', song_id)) == 1)
    a.write('songs', [('DELETE FROM media_files WHERE song_id=?', (song_id,)),
                      ('DELETE FROM songs WHERE id=?', (song_id,)),
                      ('DELETE FROM songs_topics WHERE song_id=?', (song_id,)),
                      ('DELETE FROM songs_songbooks WHERE song_id=?', (song_id,)),
                      ('DELETE FROM authors_songs WHERE song_id=?', (song_id,))])
    rounds(a, b)
    check('song_with_track_deleted', 'With a track' not in b.songs() and not copy.exists())
    check('its_track_is_kept', list(b.dir.rglob('deleted tracks/With a track/Backing.mp3')))

    # custom slides, a theme with new colours, a Bible look with a picture
    a.ask('custom-slides', {'title': 'Welcome visitors', 'slides': ['Welcome!', 'Coffee is outside']})
    a.ask('theme-edit', {'name': 'Navy Worship', 'fields': {'color': '#ffee00'}, 'new_name': 'Gold'})
    # a theme with a video behind the words, and the words in the lower third
    boundary, clip = 'theme-parts', b'\x1aE\xdf\xa3 not really a video' * 50
    design = {'background': 'video', 'dim': 40, 'area': {'x': 5, 'y': 60, 'w': 90, 'h': 30},
              'motion': {'colors': ['#112233', '#445566'], 'layers': [{'kind': 'glow'}]}}
    parts = [('name', b'Moving'), ('new', b'1'), ('design', json.dumps(design).encode())]
    form = b''.join(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n'.encode() + v + b'\r\n'
                    for k, v in parts)
    form += (f'--{boundary}\r\nContent-Disposition: form-data; name="media"; filename="b.webm"\r\n\r\n'.encode()
             + clip + f'\r\n--{boundary}--\r\n'.encode())
    urllib.request.urlopen(urllib.request.Request(
        f'http://127.0.0.1:{a.port}/api/sunday-prep/theme-design', form,
        {'Content-Type': f'multipart/form-data; boundary={boundary}'}), timeout=60).read()
    a.ask('bible/look', {'look': {'color': '#112233', 'background': 'image', 'bg_image': str(picture)}})
    # a song's name, recorded for the Band page
    sound = io.BytesIO()
    with wave.open(sound, 'wb') as file:
        file.setparams((1, 2, 8000, 0, 'NONE', ''))
        file.writeframes(b'\1\0' * 4000)
    a.ask('band/name', {'title': 'ព្រះអង្គល្អ', 'sound': base64.b64encode(sound.getvalue()).decode()})
    state = rounds(a, b)
    name = [p for p in b.dir.rglob('song names/*.wav')]
    check('spoken_name', len(name) == 1 and name[0].read_bytes() == sound.getvalue(), name)
    b.ask('band/name', {'title': 'ព្រះអង្គល្អ', 'sound': ''})
    rounds(b, a)
    check('spoken_name_removed', not list(a.dir.rglob('song names/*.wav')))
    check('custom_slides', ('Welcome visitors',) in b.rows('custom', 'SELECT title FROM custom_slide'))
    themes = json.dumps(b.ask('themes'))
    check('theme', 'Gold' in themes, themes)
    moving = b.ask('theme-design?name=Moving').get('theme') or {}
    check('video_theme', moving.get('has_file') and moving['dim'] == 40 and moving['area']['y'] == 60
          and moving['motion']['colors'] == ['#112233', '#445566'], moving)
    look = b.ask('bible/look')['look']
    check('bible_look', look['color'] == '#112233', look)
    there = Path(look.get('bg_image') or work / 'none')
    check('look_picture', b.dir in there.parents and there.read_bytes() == picture.read_bytes(), look)

    # services
    check('says_it_is_not_shared', a.ask('sync')['outside'] == 'Morning Service Template')
    a.ask('service-file/save', {'name': 'Morning, 27 December 2026'})
    rounds(a, b)
    recent = {s['name']: s for s in b.ask('service-file')['recent']}
    check('service_arrives', 'Morning, 27 December 2026.osz' in recent, sorted(recent))
    opened = b.ask('service-file/open', {'id': recent['Morning, 27 December 2026.osz']['id'], 'discard': True})
    check('service_opens', opened.get('result') == 'opened' and
          [i['title'] for i in b.ask('service')] == [i['title'] for i in a.ask('service')], opened)
    b.ask('service-file/save', {})
    rounds(b, a, b)
    a.ask('custom-slides', {'title': 'Added at home', 'slides': ['New'], 'where': 'end'})
    a.ask('service-file/save', {})
    a.sync()
    state = b.sync()
    check('open_service_waits', [h['name'] for h in state['held']] == ['Morning, 27 December 2026'], state['held'])
    check('open_service_unchanged', 'Added at home' not in json.dumps(b.ask('service')))
    if state['held']:
        errors = b.click('newer')
        check('newer_opened', not errors and 'Added at home' in json.dumps(b.ask('service')), errors)
        check('nothing_waits', not b.sync()['held'])
    # changed on both: both are kept
    a.ask('custom-slides', {'title': 'iMac slide', 'slides': ['x'], 'where': 'end'})
    a.ask('service-file/save', {})
    time.sleep(1.1)
    b.ask('custom-slides', {'title': 'MacBook slide', 'slides': ['y'], 'where': 'end'})
    b.ask('service-file/save', {})
    rounds(a, b, a, b)
    for c in (a, b):
        names = sorted(p.name for p in (c.dir / 'Services').iterdir())
        check(f'{c.name}_has_both_services', 'Morning, 27 December 2026 (from iMac).osz' in names, names)
    check('the_other_offered', a.ask('sync')['held'], a.ask('sync'))

    # live: nothing changes under the operator
    song = next(i for i in b.ask('service') if i['title'] == 'Way Maker')
    b.ask('go', {'id': song['id'], 'slide': 0})
    time.sleep(2)
    a.edit('Way Maker', 'changed during the service')
    a.sync()
    state = b.sync()
    check('waits_while_live', 'Way Maker' in state['waiting'], state)
    check('untouched_while_live', 'during the service' not in b.song('Way Maker')[1])
    b.sync(live=True)
    check('comes_in_after', 'during the service' in b.song('Way Maker')[1], state)

    # closing sends the last change; a computer that is closed gets everything next time
    b.edit('Way Maker', 'just before closing')
    (b.dir / 'close').write_text('')
    limit = time.time() + 20
    while not (b.dir / 'closed').exists() and time.time() < limit:
        time.sleep(.2)
    a.sync(live=True)
    check('sent_when_closing', 'just before closing' in a.song('Way Maker')[1])

    state = a.ask('sync', {'action': 'off'})
    check('off_again', state.get('on') is False and 'Way Maker' in a.songs(), state)


work.mkdir(parents=True, exist_ok=True)
port = int(os.environ.get('E2E_PORT', 19316))
computers = [Computer('iMac', port), Computer('MacBook', port + 200)]
error = ''
try:
    limit = time.time() + 120
    while not all((c.dir / 'ready').exists() for c in computers):
        if time.time() > limit or any(c.process.poll() is not None for c in computers):
            raise RuntimeError('OpenLP did not start; see the logs')
        time.sleep(.5)
    run(*computers)
except Exception:
    import traceback
    error = traceback.format_exc()
finally:
    if os.environ.get('E2E_KEEP') != '1':
        for computer in computers:
            computer.stop()
failed = [k for k, v in checks.items() if not v]
result = {'passed': len(checks) - len(failed), 'failed': failed, 'notes': notes, 'error': error}
(work / 'result.json').write_text(json.dumps(result, indent=1, ensure_ascii=False))
print(json.dumps(result, indent=1, ensure_ascii=False)[:9000])
sys.exit(1 if failed or error else 0)
