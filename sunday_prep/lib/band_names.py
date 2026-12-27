"""
Each song's name, spoken: a short sound the Band page plays into the band's in-ears before the click.

One WAV file for each title in the "song names" folder, named after the title, so that a name follows its song to
any computer (sync.py shares the folder) and a file made elsewhere only needs the song's title as its name.
"""
import io
import os
import re
import unicodedata
import uuid
import wave

BIGGEST = 2 * 1024 * 1024
LONGEST = 10  # seconds
RESERVED = re.compile(r'^(con|prn|aux|nul|com\d|lpt\d)(\..*)?$', re.I)  # Windows won't have files called this


def folder():
    from .sync import _own_folder
    return _own_folder() / 'song names'


def key(title):
    """The same for 'Holy, Holy, Holy' and 'holy holy holy'. Vowel signs count, so Khmer titles stay apart."""
    text = unicodedata.normalize('NFC', str(title or '')).casefold()
    return ''.join(c for c in text if unicodedata.category(c)[0] in 'LMN')


def file_name(title):
    """A name for the title's file that works on every computer."""
    name = ' '.join(re.sub(r'[\\/:*?"<>|\x00-\x1f]', ' ', unicodedata.normalize('NFC', str(title or ''))).split())
    name = name[:80].strip('. ')
    if not key(name):
        raise ValueError('that song has no title to name')
    if key(name) == key(title) and not RESERVED.match(name):
        return f'{name}.wav'
    return f'{name} {uuid.uuid5(uuid.NAMESPACE_OID, key(title)).hex[:8]}.wav'


def stored(where=None):
    """{key: path} of all the names kept here."""
    where = where or folder()
    try:
        return {key(p.stem): p for p in sorted(where.iterdir()) if p.suffix.lower() == '.wav'}
    except OSError:
        return {}


def find(title, where=None, names=None):
    names = stored(where) if names is None else names
    return names.get(key(title)) or names.get(key(file_name(title)[:-4]) if key(title) else '')


def version(path):
    """Changes when the sound does, so that a page knows to read it again."""
    stat = path.stat()
    return f'{stat.st_mtime_ns:x}-{stat.st_size:x}'


def check(data):
    if len(data) > BIGGEST:
        raise ValueError('that recording is too long')
    try:
        with wave.open(io.BytesIO(data)) as sound:
            seconds = sound.getnframes() / sound.getframerate()
    except (wave.Error, EOFError, ZeroDivisionError):
        raise ValueError('that isn’t a sound the Band page can play')
    if not 0 < seconds <= LONGEST:
        raise ValueError(f'a song’s name can be up to {LONGEST} seconds long')


def save(title, data, where=None):
    """Keep this sound (bytes of a WAV file) as the title's name."""
    check(data)
    where = where or folder()
    where.mkdir(parents=True, exist_ok=True)
    old, path = find(title, where), where / file_name(title)
    part = where / f'.{uuid.uuid4().hex[:8]}.part'
    part.write_bytes(data)
    os.replace(str(part), str(path))
    if old and old != path and old.exists() and not old.samefile(path):
        old.unlink()
    return path


def remove(title, where=None):
    path = find(title, where)
    if path:
        path.unlink()
