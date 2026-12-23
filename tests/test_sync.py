"""The parts of syncing that can be tried without OpenLP (two real OpenLPs: tests/e2e_sync.py)."""
import json
import sqlite3
from pathlib import Path

import pytest

from sunday_prep.lib import sync
from sunday_prep.lib.setlist import SongHistory


@pytest.mark.parametrize('name, good', [
    ('Morning, 27 December 2026.osz', True), ('ព្រឹក.osz', True), ('a/b', False), ('..', False), ('../x.osz', False),
    ('.hidden', False), ('10:30.osz', False), ('CON.osz', False), ('Concert.osz', True), ('ends.', False), ('', False),
    ('a\\b', False), ('x' * 200, False), (' space', False)])
def test_names_that_work_on_every_computer(name, good):
    assert sync.safe_name(name) is good


def test_a_kept_version_says_where_it_is_from():
    assert sync.with_name('Morning', 'MacBook') == 'Morning (from MacBook)'
    assert sync.with_name('Morning (from iMac)', 'MacBook') == 'Morning (from MacBook)'
    assert sync.safe_name(sync.with_name('Morning', 'Sound/desk: "1" ')) and sync.safe_name(sync.with_name('M', '???'))


def test_words_of_a_song():
    lyrics = ('<?xml version="1.0"?><song version="1.0"><lyrics><verse type="V" label="1"><![CDATA[God  is good\n'
              'ព្រះល្អ]]></verse><verse type="c" label="1">Rock &amp; roll</verse></lyrics></song>')
    assert sync.verses(lyrics) == [('v1', 'God is good\nព្រះល្អ'), ('c1', 'Rock & roll')]


def test_records_from_the_folder_are_checked():
    with pytest.raises(ValueError):
        sync.check_files({'files': {'a': ['../../etc/passwd', 3]}})
    with pytest.raises(ValueError):
        sync.check_files({'files': ['a']})
    assert sync.check_files({'files': {'a': ['0' * 64, 3]}})


def test_cloud_folders_on_a_mac(tmp_path):
    icloud = tmp_path / 'Library' / 'Mobile Documents' / 'com~apple~CloudDocs'
    for folder in (icloud, tmp_path / 'Library' / 'CloudStorage' / 'GoogleDrive-a@b.c' / 'My Drive',
                   tmp_path / 'Library' / 'CloudStorage' / 'OneDrive-Personal', tmp_path / 'Dropbox'):
        folder.mkdir(parents=True)
    found = dict(sync.cloud_places(tmp_path, 'darwin', {}))
    assert set(found) == {'iCloud Drive', 'Google Drive', 'OneDrive', 'Dropbox'}
    assert found['iCloud Drive'] == icloud and found['Google Drive'].name == 'My Drive'


def test_cloud_folders_on_windows(tmp_path):
    (tmp_path / 'iCloudDrive').mkdir()
    (tmp_path / 'Moved Dropbox').mkdir()
    (tmp_path / 'OneDrive').mkdir()
    (tmp_path / 'Local' / 'Dropbox').mkdir(parents=True)
    (tmp_path / 'Local' / 'Dropbox' / 'info.json').write_text(
        json.dumps({'personal': {'path': str(tmp_path / 'Moved Dropbox')}}))
    found = sync.cloud_places(tmp_path, 'win32', {'OneDrive': str(tmp_path / 'OneDrive'),
                                                  'LOCALAPPDATA': str(tmp_path / 'Local')})
    assert [name for name, _ in found] == ['iCloud Drive', 'OneDrive', 'Dropbox']


def test_choosing_a_folder(tmp_path):
    (tmp_path / 'Church').mkdir()
    (tmp_path / '.secret').mkdir()
    listing = sync.list_folder(tmp_path)
    assert listing['folders'] == ['Church'] and not listing['joined']
    root = sync.shared_root(tmp_path)
    assert root == tmp_path / 'ALLive Sync' and sync.shared_root(root) == root
    (root / 'records').mkdir(parents=True)
    (root / 'about.json').write_text('{}')
    assert sync.list_folder(tmp_path)['joined'] and sync.list_folder(root)['joined']
    for bad in ('relative', str(tmp_path / 'gone')):
        with pytest.raises(ValueError):
            sync.list_folder(bad)


def test_a_renamed_shared_folder_is_still_found(tmp_path):
    root = tmp_path / 'ALLive Sync 2'
    (root / 'records').mkdir(parents=True)
    (root / 'about.json').write_text('{}')
    assert sync.shared_root(root) == root


def test_songs_are_read_without_openlp(tmp_path, monkeypatch):
    path = tmp_path / 'songs.sqlite'
    db = sqlite3.connect(str(path))
    db.executescript('''
        CREATE TABLE songs (id INTEGER PRIMARY KEY, title, alternate_title, lyrics, verse_order, copyright, comments,
                            ccli_number, theme_name, create_date, last_modified, temporary);
        CREATE TABLE authors (id INTEGER PRIMARY KEY, display_name, first_name, last_name);
        CREATE TABLE authors_songs (author_id, song_id, author_type);
        CREATE TABLE song_books (id INTEGER PRIMARY KEY, name, publisher);
        CREATE TABLE songs_songbooks (songbook_id, song_id, entry);
        CREATE TABLE topics (id INTEGER PRIMARY KEY, name);
        CREATE TABLE songs_topics (song_id, topic_id);
        CREATE TABLE media_files (id INTEGER PRIMARY KEY, song_id, file_path, weight);
        INSERT INTO songs VALUES (1, 'One', NULL, '<x/>', 'v1', NULL, NULL, '123', NULL, '2024-01-01 00:00:00',
                                  '2026-12-20 01:02:03.5', 0);
        INSERT INTO songs VALUES (2, 'From a service', NULL, '<x/>', '', NULL, NULL, '', NULL, NULL, NULL, 1);
        INSERT INTO authors VALUES (5, 'A Writer', 'A', 'Writer');
        INSERT INTO authors_songs VALUES (5, 1, 'words');
        INSERT INTO topics VALUES (3, 'Christmas');
        INSERT INTO songs_topics VALUES (1, 3);
    ''')
    db.commit()
    db.close()
    monkeypatch.setattr(sync, '_own_folder', lambda: tmp_path)
    (tmp_path / 'timings.json').write_text(json.dumps({'1': [{'slide': 0, 'at': 5}]}))
    songs = sync.Songs(None)._load(Path(path))
    assert list(songs) == [1]  # a song that is only in a service isn't in the library
    content = songs[1].content
    assert content['authors'] == [['A Writer', 'A', 'Writer', 'words']] and content['topics'] == ['Christmas']
    assert content['ccli'] == '123' and content['alternate'] == '' and content['timings'][0]['at'] == 5
    assert songs[1].when == 1797728523 and songs[1].made


def test_history_of_every_computer(tmp_path):
    history = SongHistory(tmp_path / 'h.json')
    from datetime import date
    history.record('Way Maker', date(2026, 12, 20))
    others = [{'d': '2026-12-13', 't': 'Oceans'}, {'d': '2026-12-20', 't': 'way maker'}, {'d': 'x', 't': 'bad'}]
    assert history.merge(others) == 1 and history.merge(others) == 0
    assert [p['t'] for p in history.load()] == ['Oceans', 'Way Maker']
