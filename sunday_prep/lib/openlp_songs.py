"""
Reading and adding songs in OpenLP's song library, using OpenLP's own song import code (the same code every built-in
song importer uses), so songs added here are exactly like songs imported through File > Import.
"""
import shutil
from datetime import date
from pathlib import Path
from typing import List

from openlp.core.common.registry import Registry
from openlp.plugins.songs.lib import clean_string
from openlp.plugins.songs.lib.db import Song
from openlp.plugins.songs.lib.importers.songimport import SongImport
from openlp.plugins.songs.lib.openlyricsxml import SongXML

from .library_check import SongInfo
from .lyrics import ParsedSong, find_song_title, parse_lyrics

TEXT_SUFFIXES = {'.txt'}
IMPORTED_FOLDER = 'Imported'


class SongsUnavailable(Exception):
    pass


def _manager():
    plugin = Registry().get('plugin_manager').get_plugin_by_name('songs')
    if plugin is None or not plugin.is_active():
        raise SongsUnavailable('the Songs plugin is switched off (Settings > Manage Plugins)')
    return plugin.manager


def check_songs_available():
    """Raises SongsUnavailable with a plain-English reason if songs can't be added right now."""
    _manager()


def load_library() -> List[SongInfo]:
    songs = []
    for song in _manager().get_all_objects(Song):
        if song.temporary:  # songs only in a loaded service file, not really in the library
            continue
        verses = [(f'{attrib.get("type", "v")}{attrib.get("label", "1")}', text)
                  for attrib, text in SongXML().get_verses(song.lyrics)]
        songs.append(SongInfo(song.title, verses, song.verse_order or '', song.ccli_number or '',
                              song.copyright or ''))
    return songs


def songs_with_title(title: str) -> List[str]:
    """Titles of library songs with the same title (ignoring case and punctuation)."""
    key = clean_string(title).strip()
    if not key:
        return []
    candidates = _manager().get_all_objects(Song, Song.search_title.startswith(key))
    return [song.title for song in candidates
            if not song.temporary and song.search_title.split('@')[0].strip() == key]


def save_song(parsed: ParsedSong, source: str = 'pasted text') -> int:
    """Add the song to OpenLP's library. Returns the new song's id."""
    importer = SongImport(_manager(), file_path=None)
    importer.title = parsed.title
    for tag, text in parsed.verses:
        importer.add_verse(text, tag)
    importer.verse_order_list = list(parsed.order)
    importer.copyright = parsed.copyright
    importer.ccli_number = parsed.ccli_number
    for author in parsed.authors:
        importer.add_author(author)
    importer.comments = f'Added by Sunday Prep from {source} on {date.today():%d %B %Y}.'
    song_id = importer.finish()
    if not song_id:
        raise ValueError('the song needs a title and some lyrics')
    Registry().execute('songs_load_list')  # refresh the Songs list on screen
    return song_id


def _read_text(path: Path) -> str:
    data = path.read_bytes()
    for encoding in ('utf-8-sig', 'utf-16'):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode('cp1252', errors='replace')


def import_new_songs(folder: Path):
    """
    Import every .txt file in ``folder``, then move it into ``folder/Imported`` so it isn't imported twice.
    Returns (done lines, warning lines) for the Sunday Prep summary.
    """
    done, warnings = [], []
    if not folder.is_dir():
        return done, warnings
    files = sorted(p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in TEXT_SUFFIXES
                   and not p.name.startswith('.'))
    for path in files:
        try:
            parsed = parse_lyrics(_read_text(path))
            parsed.title = find_song_title(parsed, path.stem)
            if parsed.title:
                parsed.notes = [note for note in parsed.notes if not note.startswith('No title')]
            existing = songs_with_title(parsed.title)
            if existing:
                warnings.append(f'New songs: "{parsed.title}" is already in the library, so "{path.name}" was not '
                                f'imported. Delete the file, or rename the song in OpenLP first if it is different.')
                continue
            if not parsed.verses:
                warnings.append(f'New songs: no lyrics found in "{path.name}".')
                continue
            save_song(parsed, source=f'the file "{path.name}"')
            imported = folder / IMPORTED_FOLDER
            imported.mkdir(exist_ok=True)
            shutil.move(str(path), str(_unique(imported / path.name)))
            done.append(f'New song added: "{parsed.title}" (order {parsed.order_text}). Check it in Songs.')
            warnings.extend(f'"{parsed.title}": {note}' for note in parsed.notes if not note.startswith('Removed'))
        except Exception as error:
            warnings.append(f'New songs: could not import "{path.name}" ({error}).')
    return done, warnings


def _unique(path: Path) -> Path:
    candidate, n = path, 2
    while candidate.exists():
        candidate = path.with_name(f'{path.stem} ({n}){path.suffix}')
        n += 1
    return candidate
