import os
import time
from datetime import datetime, timedelta

from sunday_prep.lib.folders import find_images, find_sermon


def touch(path, days_ago=0.0):
    path.write_bytes(b'x')
    stamp = time.time() - days_ago * 86400
    os.utime(path, (stamp, stamp))
    return path


def test_images_natural_order_and_junk_skipped(tmp_path):
    for name in ['10 Picnic.png', '2 Youth.JPG', '1 Welcome.jpeg', '.DS_Store', '~$lock.png', 'notes.txt',
                 'upload.png.tmp']:
        touch(tmp_path / name)
    (tmp_path / 'subfolder.png').mkdir()
    assert [p.name for p in find_images(tmp_path)] == ['1 Welcome.jpeg', '2 Youth.JPG', '10 Picnic.png']


def test_missing_folder_is_empty(tmp_path):
    assert find_images(tmp_path / 'nope') == []
    assert not find_sermon(tmp_path / 'nope').found


def test_newest_pdf_wins_and_warns_about_extras(tmp_path):
    touch(tmp_path / 'old.pdf', days_ago=3)
    touch(tmp_path / 'new.pdf', days_ago=1)
    pick = find_sermon(tmp_path)
    assert pick.pdf.name == 'new.pdf'
    assert any('2 PDFs' in w for w in pick.warnings)


def test_stale_pdf_warning(tmp_path):
    touch(tmp_path / 'sermon.pdf', days_ago=8)
    pick = find_sermon(tmp_path)
    assert pick.pdf.name == 'sermon.pdf'
    assert any('this week' in w for w in pick.warnings)


def test_fresh_pdf_no_warnings(tmp_path):
    touch(tmp_path / 'sermon.pdf', days_ago=1)
    assert find_sermon(tmp_path).warnings == []


def test_powerpoint_without_pdf_warns_and_falls_back_to_images(tmp_path):
    touch(tmp_path / 'Sermon.pptx')
    touch(tmp_path / '1.png')
    pick = find_sermon(tmp_path)
    assert pick.pdf is None
    assert [p.name for p in pick.images] == ['1.png']
    assert any('export' in w.lower() for w in pick.warnings)


def test_powerpoint_newer_than_pdf_warns(tmp_path):
    touch(tmp_path / 'sermon.pdf', days_ago=2)
    touch(tmp_path / 'sermon-v2.pptx', days_ago=0)
    assert any('sermon-v2.pptx' in w for w in find_sermon(tmp_path).warnings)


def test_older_powerpoint_alongside_pdf_is_fine(tmp_path):
    touch(tmp_path / 'sermon.pptx', days_ago=2)
    touch(tmp_path / 'sermon.pdf', days_ago=1)
    assert find_sermon(tmp_path).warnings == []


def test_stale_uses_given_now(tmp_path):
    touch(tmp_path / 'sermon.pdf', days_ago=1)
    later = datetime.now() + timedelta(days=10)
    assert find_sermon(tmp_path, now=later).warnings
