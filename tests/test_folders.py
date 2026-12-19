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


# ----- preparing weeks ahead ---------------------------------------------------------------------------------------

from datetime import date  # noqa: E402

from sunday_prep.lib.folders import find_date, upcoming_sunday  # noqa: E402

SUNDAY = date(2026, 11, 29)


def test_date_formats():
    for text in ['29 November 2026', '29 Nov 2026', '29th November, 2026', '2026-11-29', '29-11-2026', '29.11.2026',
                 'November 29, 2026', 'Communion 29 Nov 2026 v2']:
        assert find_date(text) == SUNDAY, text
    assert find_date('Youth camp') is None
    assert find_date('2 Youth camp') is None
    assert find_date('31 February 2026') is None


def test_upcoming_sunday():
    assert upcoming_sunday(date(2026, 11, 24)) == SUNDAY   # Tuesday
    assert upcoming_sunday(date(2026, 11, 28)) == SUNDAY   # Saturday
    assert upcoming_sunday(SUNDAY) == SUNDAY               # on the day
    assert upcoming_sunday(date(2026, 11, 30)) == date(2026, 12, 6)


def test_dated_subfolder_used_only_on_its_sunday(tmp_path):
    touch(tmp_path / '1 Welcome.png')
    (tmp_path / '29 November 2026').mkdir()
    touch(tmp_path / '29 November 2026' / '2 Communion.png')
    (tmp_path / '6 December 2026').mkdir()
    touch(tmp_path / '6 December 2026' / '2 Christmas.png')
    assert [p.name for p in find_images(tmp_path, SUNDAY)] == ['1 Welcome.png', '2 Communion.png']
    assert [p.name for p in find_images(tmp_path, date(2026, 12, 6))] == ['1 Welcome.png', '2 Christmas.png']
    assert [p.name for p in find_images(tmp_path, date(2026, 12, 13))] == ['1 Welcome.png']


def test_until_date_expires_images(tmp_path):
    touch(tmp_path / '1 Youth camp until 29 November 2026.png')
    touch(tmp_path / '2 Carols until 2026-12-20.png')
    touch(tmp_path / '3 Christmas Day service 25 December 2026.png')  # a date but no "until": always shown
    assert len(find_images(tmp_path, SUNDAY)) == 3                     # "until" includes the day itself
    assert [p.name[0] for p in find_images(tmp_path, date(2026, 12, 6))] == ['2', '3']
    assert [p.name[0] for p in find_images(tmp_path, date(2026, 12, 27))] == ['3']


def test_sermon_saved_ahead_in_dated_folder(tmp_path):
    touch(tmp_path / 'last week.pdf', days_ago=1)
    (tmp_path / '29 November 2026').mkdir()
    touch(tmp_path / '29 November 2026' / 'Hope.pdf', days_ago=20)  # saved weeks ago: no "last week's?" warning
    pick = find_sermon(tmp_path, now=datetime(2026, 11, 28, 9, 0))
    assert pick.pdf.name == 'Hope.pdf'
    assert pick.warnings == []


# ----- morning / afternoon -----------------------------------------------------------------------------------------

def test_service_subfolders_keep_morning_and_afternoon_apart(tmp_path):
    touch(tmp_path / '3 Building fund.png')                      # both services
    (tmp_path / 'Morning').mkdir()
    touch(tmp_path / 'Morning' / '1 Tithes English.png')
    (tmp_path / 'Afternoon').mkdir()
    touch(tmp_path / 'Afternoon' / '1 Tithes Khmer.png')
    (tmp_path / 'Afternoon' / '29 November 2026').mkdir()
    touch(tmp_path / 'Afternoon' / '29 November 2026' / '2 Khmer communion.png')
    names = lambda service, sunday=SUNDAY: [p.name for p in find_images(tmp_path, sunday, service)]  # noqa: E731
    assert names('Morning') == ['1 Tithes English.png', '3 Building fund.png']
    assert names('afternoon') == ['1 Tithes Khmer.png', '2 Khmer communion.png', '3 Building fund.png']
    assert names('Afternoon', date(2026, 12, 6)) == ['1 Tithes Khmer.png', '3 Building fund.png']
    assert names(None) == ['3 Building fund.png']               # not a morning/afternoon file: shared only


def test_sermon_per_service(tmp_path):
    touch(tmp_path / 'shared.pdf', days_ago=1)
    (tmp_path / 'Afternoon').mkdir()
    touch(tmp_path / 'Afternoon' / 'Khmer sermon.pdf', days_ago=1)
    assert find_sermon(tmp_path, service='Morning').pdf.name == 'shared.pdf'
    assert find_sermon(tmp_path, service='Afternoon').pdf.name == 'Khmer sermon.pdf'
