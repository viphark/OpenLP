"""
Adding and removing Bibles from the Live screen: a file someone has, or a free one from eBible.org.

Reading a file takes a second or two, so it's done on the web server's thread, away from the slides. The operator
then sees what was found (name, books, a verse) and says yes before anything is kept. Only the last step, telling
OpenLP about the new Bible, runs on its main thread.

Only Bibles in the public domain are offered for download. For any other, the operator chooses a file they are allowed
to use, and its copyright line has to be filled in: it's shown with every passage.
"""
import gc
import logging
import os
import re
import secrets
import threading
import time
from pathlib import Path

from . import bible_files

log = logging.getLogger(__name__)

# (tests use a stand-in)
SOURCE = os.environ.get('SUNDAY_PREP_BIBLE_URL', 'https://ebible.org/Scriptures/{}_usfm.zip')
# Each is marked "public domain" in eBible.org's own list (https://ebible.org/Scriptures/translations.csv)
FREE = [
    {'id': 'engbsb', 'name': 'Berean Standard Bible', 'about': 'Modern English (2023)'},
    {'id': 'engwebpb', 'name': 'World English Bible', 'about': 'Modern English, British and Australian spelling'},
    {'id': 'eng-kjv2006', 'name': 'King James Version', 'about': 'Traditional English'},
    {'id': 'eng-asv', 'name': 'American Standard Version', 'about': 'Traditional English (1901)'},
]
DOWNLOAD_LIMIT = 40 * 1024 * 1024
KEEP_FOR = 30 * 60  # seconds a Bible that was read waits for the yes
REMOVED = 'removed'  # in OpenLP's bibles folder: a Bible taken out is moved here, not deleted
TAKEN = re.compile(r'[<>:"/\\|?*\x00-\x1f]')  # characters a file name can't have
RESERVED = re.compile(r'(con|prn|aux|nul|com\d|lpt\d|alternative_book_names)$', re.I)

_lock = threading.Lock()  # one Bible is read at a time
_pending = {}


def _manager():
    from openlp.core.common.registry import Registry
    plugin = Registry().get('plugin_manager').get_plugin_by_name('bibles')
    if plugin is None or not plugin.is_active() or plugin.media_item is None:
        raise ValueError('the Bibles plugin is switched off (in OpenLP: Settings > Manage Plugins)')
    return plugin


# ----- step 1: read it (any thread) ---------------------------------------------------------------------------------

def read_file(name, data):
    """What this file holds, for the operator to check. ValueError if it isn't a Bible."""
    if len(data) > bible_files.MAX_BYTES:
        raise ValueError('This file is too big to be a Bible.')
    with _lock:
        _pending.clear()
        return _keep(bible_files.read(name, data), Path(name).stem)


def download(which, get=None):
    """One of the free Bibles, from eBible.org."""
    free = next((f for f in FREE if f['id'] == which), None)
    if free is None:
        raise ValueError('That Bible isn\'t in the list.')
    with _lock:
        _pending.clear()
        bible = bible_files.read(which + '.zip', (get or _get)(SOURCE.format(which)))
        # these are complete Bibles: anything less means the download, or the site, changed
        if bible_files.count(bible)['verses'] < 31000:
            raise ValueError('The Bible that arrived isn\'t complete. Try again later.')
        bible.update(name=free['name'], copyright='Public domain')
        return _keep(bible, free['name'])


def _get(url):
    import requests
    try:
        with requests.get(url, timeout=(15, 30), stream=True) as answer:
            if answer.status_code != 200:
                raise ValueError(f'eBible.org couldn\'t send this Bible (HTTP {answer.status_code}). Try again later.')
            data = bytearray()
            for piece in answer.iter_content(65536):
                data += piece
                if len(data) > DOWNLOAD_LIMIT:
                    raise ValueError('The Bible that arrived is too big. Try again later.')
            return bytes(data)
    except requests.RequestException as error:
        log.warning('Sunday Prep: Bible download: %s', error)
        raise ValueError('Couldn\'t reach eBible.org. Is the internet connected?')


def _keep(bible, fallback):
    bible['name'] = bible['name'] or ' '.join(fallback.replace('_', ' ').split())[:120]
    token = secrets.token_hex(8)
    _pending.update(token=token, bible=bible, until=time.monotonic() + KEEP_FOR)
    return dict(bible_files.count(bible), token=token, name=bible['name'], copyright=bible['copyright'],
                format=bible['format'], skipped=bible['skipped'][:8], sample=bible_files.sample(bible))


# ----- step 2: keep it ----------------------------------------------------------------------------------------------

def save(token, name, copyright, on_main):
    """Add the Bible that was read. ``on_main`` runs a function on OpenLP's main thread."""
    name, copyright = ' '.join(str(name or '').split())[:120], ' '.join(str(copyright or '').split())[:250]
    if not name:
        raise ValueError('Give this Bible a name.')
    if not copyright:
        raise ValueError('Fill in the copyright line (or “Public domain”).')
    with _lock:
        if not token or token != _pending.get('token') or time.monotonic() > _pending['until']:
            _pending.clear()
            raise ValueError('That was too long ago. Choose the file again.')
        folder = on_main(lambda: _check_name(name))
        # OpenLP opens every .sqlite in this folder, so it only gets that name when it's complete
        part, target = folder / (_file_name(name) + '.part'), folder / (_file_name(name) + '.sqlite')
        part.unlink(missing_ok=True)
        try:
            bible_files.write(_pending['bible'], part, name, copyright)
            on_main(lambda: _check_name(name))
            part.rename(target)
        finally:
            part.unlink(missing_ok=True)
        try:
            on_main(lambda: _open(name, target))
        except Exception:
            target.unlink(missing_ok=True)
            raise
        _pending.clear()
    return {'name': name}


def _file_name(name):
    clean = TAKEN.sub('_', name).strip(' .')[:100] or 'Bible'
    return clean + '_' if RESERVED.match(clean) else clean


def _check_name(name):
    manager = _manager().manager
    folder = Path(str(manager.path))
    if any(str(n).lower() == name.lower() for n in manager.get_bibles()) or \
            (folder / (_file_name(name) + '.sqlite')).exists():
        raise ValueError(f'There is already a Bible called “{name}”. Give this one another name.')
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def _open(name, path):
    """OpenLP takes it up without opening its other Bibles again (a passage may be on the screen)."""
    from openlp.plugins.bibles.lib.db import BibleDB
    plugin = _manager()
    bible = BibleDB(plugin, path=plugin.manager.path, file=Path(path.name))
    if not bible.session or bible.get_name() != name:
        raise ValueError('OpenLP couldn\'t open the new Bible.')
    plugin.manager.db_cache[name] = bible
    plugin.media_item.populate_bible_combo_boxes()


# ----- taking one out -------------------------------------------------------------------------------------------------

def remove(name):
    """Take a Bible out of OpenLP (main thread). Its file is kept in the 'removed' folder. Returns where."""
    plugin = _manager()
    manager = plugin.manager
    bible = manager.get_bibles().get(name)
    if bible is None:
        raise ValueError('That Bible isn\'t installed any more.')
    folder = Path(str(manager.path))
    source = folder / Path(str(bible.file_path)).name
    kept = folder / REMOVED
    kept.mkdir(exist_ok=True)
    target, n = kept / source.name, 2
    while target.exists():
        target, n = kept / f'{source.stem} ({n}){source.suffix}', n + 1
    # Windows won't move a file that is open
    engine = bible.session.get_bind()
    bible.session.close()
    engine.dispose()
    del manager.db_cache[name]
    gc.collect()
    try:
        source.rename(target)
    except OSError:
        log.exception('Sunday Prep: Bible not removed')
        _open(name, source)
        raise ValueError('The Bible\'s file is in use. Restart OpenLP and try again.')
    plugin.media_item.populate_bible_combo_boxes()
    return str(target)
