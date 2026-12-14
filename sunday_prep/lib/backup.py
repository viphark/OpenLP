"""
Daily backups and the songs report.

Backups: once a day (when OpenLP starts, and from Settings), a copy of the song library, custom slides, song usage
history and the themes goes into one dated zip file, in the Sunday folder's "Backups" folder if there is one (so it
is copied wherever that folder is synced), else in OpenLP's data folder. The last 14 are kept.

Report: which songs were used between two dates, with their CCLI numbers, for the church's CCLI copy report.
"""
import csv
import io
import logging
import sqlite3
import tempfile
import zipfile
from datetime import date, datetime
from pathlib import Path

log = logging.getLogger(__name__)

KEEP = 14
PREFIX = 'OpenLP backup '


def backup_folder(sunday_folder, data_folder):
    if sunday_folder and Path(sunday_folder).is_dir():
        return Path(sunday_folder) / 'Backups'
    return Path(data_folder) / 'sunday_prep' / 'backups'


def _copy_sqlite(source, zip_file, name):
    """A consistent copy of a database even while OpenLP has it open (SQLite's own backup)."""
    with tempfile.TemporaryDirectory() as tmp:
        target = Path(tmp) / name
        src = sqlite3.connect(f'file:{source}?mode=ro', uri=True)
        try:
            dst = sqlite3.connect(str(target))
            try:
                src.backup(dst)
            finally:
                dst.close()
        finally:
            src.close()
        zip_file.write(str(target), name)


def make_backup(folder, files, theme_folder=None, today=None):
    """Write today's backup zip (if not already made today) and prune old ones. Returns the zip path or None."""
    today = today or date.today()
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f'{PREFIX}{today.isoformat()}.zip'
    tmp = target.with_suffix('.partial')
    with zipfile.ZipFile(str(tmp), 'w', zipfile.ZIP_DEFLATED) as zip_file:
        for name, path in files.items():
            path = Path(path)
            if not path.is_file():
                continue
            try:
                if path.suffix == '.sqlite':
                    _copy_sqlite(path, zip_file, name)
                else:
                    zip_file.write(str(path), name)
            except (OSError, sqlite3.Error):
                log.exception('Sunday Prep backup: could not copy %s', path)
        if theme_folder and Path(theme_folder).is_dir():
            for path in Path(theme_folder).rglob('*'):
                if path.is_file() and path.suffix.lower() in ('.json', '.png', '.jpg', '.jpeg'):
                    zip_file.write(str(path), 'themes/' + path.relative_to(theme_folder).as_posix())
    tmp.replace(target)
    for old in sorted(folder.glob(PREFIX + '*.zip'))[:-KEEP]:
        try:
            old.unlink()
        except OSError:
            pass
    return target


def last_backup(folder):
    found = sorted(Path(folder).glob(PREFIX + '*.zip')) if Path(folder).is_dir() else []
    if not found:
        return None
    latest = found[-1]
    return {'name': latest.name, 'when': datetime.fromtimestamp(latest.stat().st_mtime).isoformat(timespec='minutes'),
            'folder': str(folder), 'count': len(found)}


def needs_backup(folder, today=None):
    today = today or date.today()
    return not (Path(folder) / f'{PREFIX}{today.isoformat()}.zip').exists()


# ----- songs report -----------------------------------------------------------------------------------------------

def songs_report(plays, songs, start, end):
    """
    CSV text: one row per song used between ``start`` and ``end`` (dates, inclusive).
    ``plays``: [{'d': 'YYYY-MM-DD', 't': title}];
    ``songs``: {normalised title: {'title', 'ccli', 'authors', 'copyright'}}.
    """
    from .setlist import norm
    used = {}
    for play in plays:
        if start.isoformat() <= play['d'] <= end.isoformat():
            key = norm(play['t'])
            entry = used.setdefault(key, {'title': play['t'], 'dates': []})
            entry['dates'].append(play['d'])
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(['Song', 'CCLI song number', 'Writers', 'Copyright', 'Times used', 'Dates'])
    for key, entry in sorted(used.items(), key=lambda kv: kv[1]['title'].lower()):
        info = songs.get(key, {})
        writer.writerow([info.get('title') or entry['title'], info.get('ccli', ''), info.get('authors', ''),
                         info.get('copyright', ''), len(entry['dates']), ' '.join(sorted(entry['dates']))])
    return out.getvalue()


# ----- with OpenLP ------------------------------------------------------------------------------------------------

def openlp_backup(sunday_folder, force=False):
    """Back up OpenLP's song library, custom slides, song history and themes (main thread). Returns last_backup()."""
    from openlp.core.common.applocation import AppLocation
    data = AppLocation.get_directory(AppLocation.DataDir)
    folder = backup_folder(sunday_folder, data)
    if force or needs_backup(folder):
        files = {'songs.sqlite': AppLocation.get_section_data_path('songs') / 'songs.sqlite',
                 'custom.sqlite': AppLocation.get_section_data_path('custom') / 'custom.sqlite',
                 'song_history.json': data / 'sunday_prep' / 'song_history.json'}
        make_backup(folder, files, AppLocation.get_section_data_path('themes'))
    return last_backup(folder)


def backup_status(sunday_folder):
    from openlp.core.common.applocation import AppLocation
    return last_backup(backup_folder(sunday_folder, AppLocation.get_directory(AppLocation.DataDir)))


def library_for_report():
    """{normalised title: {'title', 'ccli', 'authors', 'copyright'}} for every song (main thread)."""
    from openlp.core.common.registry import Registry
    from openlp.plugins.songs.lib.db import Song
    from .setlist import norm
    plugin = Registry().get('plugin_manager').get_plugin_by_name('songs')
    if plugin is None or not plugin.is_active():
        return {}
    out = {}
    for song in plugin.manager.get_all_objects(Song):
        info = {'title': str(song.title), 'ccli': str(song.ccli_number or ''), 'copyright': str(song.copyright or ''),
                'authors': ', '.join(str(a.display_name) for a in song.authors)}
        out.setdefault(norm(song.title), info)
        if song.alternate_title:
            out.setdefault(norm(song.alternate_title), info)
    return out
