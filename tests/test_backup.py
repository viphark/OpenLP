import sqlite3
import zipfile
from datetime import date

from sunday_prep.lib import backup


def _db(path):
    con = sqlite3.connect(str(path))
    con.execute('create table songs (title text)')
    con.execute("insert into songs values ('Way Maker')")
    con.commit()
    con.close()


def test_backup_zip_has_the_databases_and_themes_and_keeps_14(tmp_path):
    _db(tmp_path / 'songs.sqlite')
    themes = tmp_path / 'themes' / 'Navy'
    themes.mkdir(parents=True)
    (themes / 'Navy.json').write_text('{}')
    out = tmp_path / 'Backups'
    for day in range(1, 20):
        backup.make_backup(out, {'songs.sqlite': tmp_path / 'songs.sqlite', 'missing.sqlite': tmp_path / 'nope.sqlite'},
                           tmp_path / 'themes', today=date(2026, 12, day))
    files = sorted(out.glob('*.zip'))
    assert len(files) == 14 and files[-1].name == 'OpenLP backup 2026-12-19.zip'
    with zipfile.ZipFile(files[-1]) as z:
        assert set(z.namelist()) == {'songs.sqlite', 'themes/Navy/Navy.json'}
        z.extract('songs.sqlite', tmp_path / 'check')
    con = sqlite3.connect(str(tmp_path / 'check' / 'songs.sqlite'))
    assert con.execute('select title from songs').fetchall() == [('Way Maker',)]
    con.close()
    assert not backup.needs_backup(out, date(2026, 12, 19)) and backup.needs_backup(out, date(2026, 12, 20))
    assert backup.last_backup(out)['count'] == 14


def test_backup_folder_prefers_the_sunday_folder(tmp_path):
    assert backup.backup_folder(tmp_path, '/data') == tmp_path / 'Backups'
    assert backup.backup_folder(None, tmp_path) == tmp_path / 'sunday_prep' / 'backups'


def test_songs_report():
    plays = [{'d': '2026-11-29', 't': 'Way Maker'}, {'d': '2026-12-06', 't': 'way maker'},
             {'d': '2026-12-06', 't': 'Goodness of God'}, {'d': '2025-01-05', 't': 'Old Song'}]
    songs = {'way maker': {'title': 'Way Maker', 'ccli': '7115744', 'authors': 'Sinach', 'copyright': '2015 Integrity'}}
    text = backup.songs_report(plays, songs, date(2026, 11, 1), date(2026, 12, 31))
    lines = text.strip().splitlines()
    assert lines[0].startswith('Song,CCLI song number')
    assert lines[1] == 'Goodness of God,,,,1,2026-12-06'
    assert lines[2] == 'Way Maker,7115744,Sinach,2015 Integrity,2,2026-11-29 2026-12-06'
    assert len(lines) == 3
