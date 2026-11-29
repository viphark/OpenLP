from types import SimpleNamespace

import pytest

from sunday_prep.lib.builder import SundayPrepBuilder, TITLE_PREFIX


class FakeServiceManager:
    """Mimics the two bits of OpenLP's ServiceManager the builder uses, including its insert/replace behaviour."""

    def __init__(self, titles):
        self.service_items = [{'service_item': SimpleNamespace(title=t)} for t in titles]

    def add_service_item(self, item, replace=-1, position=-1, **kwargs):
        entry = {'service_item': item}
        if replace > -1:
            self.service_items[replace] = entry
        elif position == -1:
            self.service_items.append(entry)
        else:
            self.service_items.insert(position, entry)

    @property
    def titles(self):
        return [e['service_item'].title for e in self.service_items]


def image_item(paths, title, loop, delay):
    return SimpleNamespace(title=title, paths=list(paths), loop=loop, delay=delay)


def pdf_item(path, title):
    return SimpleNamespace(title=title, path=path)


TEMPLATE = ['Welcome to Sunday', 'Song 1', 'Song 2', 'Tithes & Offerings', 'Communion', 'Welcome to Sunday']


@pytest.fixture
def sunday(tmp_path):
    for sub in ['Announcements', 'Sermon', 'Closing']:
        (tmp_path / sub).mkdir()
    (tmp_path / 'Announcements' / '1 Youth.png').write_bytes(b'x')
    (tmp_path / 'Announcements' / '2 Picnic.png').write_bytes(b'x')
    (tmp_path / 'Sermon' / 'Hope.pdf').write_bytes(b'x')
    return tmp_path


def test_first_run_places_items(sunday):
    sm = FakeServiceManager(TEMPLATE)
    report = SundayPrepBuilder(sm, image_item, pdf_item).run(sunday, 8)
    assert sm.titles == [TITLE_PREFIX + 'Announcements', *TEMPLATE[:-1], TITLE_PREFIX + 'Sermon (Hope.pdf)',
                         TEMPLATE[-1]]
    announcements = sm.service_items[0]['service_item']
    assert announcements.loop and announcements.delay == 8
    assert [p.name for p in announcements.paths] == ['1 Youth.png', '2 Picnic.png']
    assert report.placed_new
    # Closing folder is empty and optional: no complaint
    assert report.warnings == []


def test_second_run_replaces_in_place(sunday):
    # Operator moved the sermon after communion and the announcements after the welcome image, then saved.
    sm = FakeServiceManager(['Welcome to Sunday', TITLE_PREFIX + 'Announcements', 'Song 1',
                             TITLE_PREFIX + 'Sermon (Old.pdf)', 'Welcome to Sunday'])
    (sunday / 'Closing' / 'Bye.png').write_bytes(b'x')
    report = SundayPrepBuilder(sm, image_item, pdf_item).run(sunday, 10)
    assert sm.titles == ['Welcome to Sunday', TITLE_PREFIX + 'Announcements', 'Song 1',
                         TITLE_PREFIX + 'Sermon (Hope.pdf)', 'Welcome to Sunday', TITLE_PREFIX + 'Closing loop']
    assert any('updated' in line for line in report.done)


def test_missing_sermon_keeps_old_item_and_warns(sunday):
    (sunday / 'Sermon' / 'Hope.pdf').unlink()
    sm = FakeServiceManager(['Song', TITLE_PREFIX + 'Sermon (Old.pdf)'])
    report = SundayPrepBuilder(sm, image_item, pdf_item).run(sunday, 8)
    assert TITLE_PREFIX + 'Sermon (Old.pdf)' in sm.titles
    assert any('left as it was' in w for w in report.warnings)


def test_one_failure_does_not_stop_the_rest(sunday):
    def broken_pdf(path, title):
        raise RuntimeError('PDF support missing')

    sm = FakeServiceManager(TEMPLATE)
    report = SundayPrepBuilder(sm, image_item, broken_pdf).run(sunday, 8)
    assert sm.titles[0] == TITLE_PREFIX + 'Announcements'
    assert any('PDF support missing' in w for w in report.warnings)


def test_missing_root(tmp_path):
    report = SundayPrepBuilder(FakeServiceManager(TEMPLATE), image_item, pdf_item).run(tmp_path / 'gone', 8)
    assert report.warnings and not report.done


def test_report_text_mentions_saving_template(sunday):
    report = SundayPrepBuilder(FakeServiceManager(TEMPLATE), image_item, pdf_item).run(sunday, 8)
    assert 'save over your template' in report.text


def test_items_and_folder_from_version_1_2_are_taken_over(tmp_path):
    """1.2 briefly used 'Sunday Prep: Opening loop' and an Opening folder; 1.3 goes back to Announcements."""
    (tmp_path / 'Opening').mkdir()
    (tmp_path / 'Opening' / 'welcome.png').write_bytes(b'x')
    sm = FakeServiceManager(['Welcome to Sunday', TITLE_PREFIX + 'Opening loop', 'Song 1'])
    report = SundayPrepBuilder(sm, image_item, pdf_item).run(tmp_path, 8)
    assert sm.titles[:2] == ['Welcome to Sunday', TITLE_PREFIX + 'Announcements']
    assert [p.name for p in sm.service_items[1]['service_item'].paths] == ['welcome.png']
    assert any('"Opening" folder' in w for w in report.warnings)


def test_giving_loop_goes_before_tithes_item_then_updates_in_place(sunday):
    (sunday / 'Giving').mkdir()
    (sunday / 'Giving' / '1 Tithes and offerings.png').write_bytes(b'x')
    (sunday / 'Giving' / '2 Building fund.png').write_bytes(b'x')
    sm = FakeServiceManager(TEMPLATE)
    report = SundayPrepBuilder(sm, image_item, pdf_item).run(sunday, 8)
    giving = TITLE_PREFIX + 'Giving loop'
    assert sm.titles.index(giving) == sm.titles.index('Tithes & Offerings') - 1
    item = sm.service_items[sm.titles.index(giving)]['service_item']
    assert item.loop and [p.name for p in item.paths] == ['1 Tithes and offerings.png', '2 Building fund.png']
    assert any(line.startswith('Giving loop: 2 images') for line in report.done)
    # Next week: replaced where it is
    (sunday / 'Giving' / '3 Missions.png').write_bytes(b'x')
    before = list(sm.titles)
    SundayPrepBuilder(sm, image_item, pdf_item).run(sunday, 8)
    assert sm.titles == before
    assert len(sm.service_items[sm.titles.index(giving)]['service_item'].paths) == 3


def test_giving_without_tithes_item_goes_before_last_and_empty_folder_is_quiet(sunday):
    sm = FakeServiceManager(['Welcome', 'Song', 'Welcome'])
    report = SundayPrepBuilder(sm, image_item, pdf_item).run(sunday, 8)
    assert TITLE_PREFIX + 'Giving loop' not in sm.titles          # no Giving folder: nothing added, no warning
    assert not any('Giving' in w for w in report.warnings)
    (sunday / 'Giving').mkdir()
    (sunday / 'Giving' / 'give.png').write_bytes(b'x')
    sm = FakeServiceManager(['Welcome', 'Song', 'Welcome'])
    SundayPrepBuilder(sm, image_item, pdf_item).run(sunday, 8)
    assert sm.titles[-2:] == [TITLE_PREFIX + 'Giving loop', 'Welcome']  # just before the last item


def test_own_folder_like_communion_goes_before_matching_item(sunday):
    from datetime import date
    (sunday / 'Communion' / '29 November 2026').mkdir(parents=True)
    (sunday / 'Communion' / '29 November 2026' / 'communion.png').write_bytes(b'x')
    (sunday / 'New songs').mkdir()                      # never a slide folder
    (sunday / 'New songs' / 'song.png').write_bytes(b'x')
    sm = FakeServiceManager(TEMPLATE)
    report = SundayPrepBuilder(sm, image_item, pdf_item).run(sunday, 8, sunday=date(2026, 11, 29))
    communion = TITLE_PREFIX + 'Communion'
    assert sm.titles.index(communion) == sm.titles.index('Communion') - 1
    assert not any('New songs' in t for t in sm.titles)
    assert any(line.startswith('Communion: 1 image (added)') for line in report.done)
    # The next Sunday has no communion images yet: the old item stays and you're told
    report = SundayPrepBuilder(sm, image_item, pdf_item).run(sunday, 8, sunday=date(2026, 12, 6))
    assert communion in sm.titles
    assert any(w.startswith('Communion: no images') for w in report.warnings)


def test_expired_announcements_reported(sunday):
    from datetime import date
    (sunday / 'Announcements' / '3 Old until 1 November 2026.png').write_bytes(b'x')
    report = SundayPrepBuilder(FakeServiceManager(TEMPLATE), image_item, pdf_item).run(
        sunday, 8, sunday=date(2026, 11, 29))
    assert any('Announcements: 2 images' in line and '1 past its "until" date' in line for line in report.done)


def test_empty_service_gets_a_sensible_default_order(sunday):
    (sunday / 'Giving').mkdir()
    (sunday / 'Giving' / 'give.png').write_bytes(b'x')
    (sunday / 'Communion').mkdir()
    (sunday / 'Communion' / 'bread.png').write_bytes(b'x')
    sm = FakeServiceManager([])
    report = SundayPrepBuilder(sm, image_item, pdf_item).run(sunday, 8)
    assert sm.titles == [TITLE_PREFIX + 'Announcements', TITLE_PREFIX + 'Giving loop', TITLE_PREFIX + 'Communion',
                         TITLE_PREFIX + 'Sermon (Hope.pdf)']  # no closing images in this test folder
    assert report.placed_new


def test_morning_and_afternoon_get_their_own_giving_and_communion(sunday):
    for service, text in [('Morning', 'english'), ('Afternoon', 'khmer')]:
        (sunday / 'Giving' / service).mkdir(parents=True)
        (sunday / 'Giving' / service / f'tithes {text}.png').write_bytes(b'x')
    (sunday / 'Giving' / 'building fund.png').write_bytes(b'x')
    (sunday / 'Morning').mkdir()                              # a stray top-level service folder is not a loop
    (sunday / 'Morning' / 'x.png').write_bytes(b'x')
    morning = FakeServiceManager(TEMPLATE)
    report = SundayPrepBuilder(morning, image_item, pdf_item).run(sunday, 8, service='Morning')
    afternoon = FakeServiceManager(TEMPLATE)
    SundayPrepBuilder(afternoon, image_item, pdf_item).run(sunday, 8, service='Afternoon')
    giving = TITLE_PREFIX + 'Giving loop'
    paths = lambda sm: [p.name for p in sm.service_items[sm.titles.index(giving)]['service_item'].paths]  # noqa
    assert paths(morning) == ['building fund.png', 'tithes english.png']
    assert paths(afternoon) == ['building fund.png', 'tithes khmer.png']
    assert TITLE_PREFIX + 'Morning' not in morning.titles
    assert not any('Morning' in w for w in report.warnings)


# ----- worship videos ----------------------------------------------------------------------------------------------

def video_item(path, title):
    return SimpleNamespace(title=title, path=path)


def test_afternoon_videos_added_as_a_block_then_replaced_in_place(sunday):
    videos = sunday / 'Worship videos' / 'Afternoon'
    videos.mkdir(parents=True)
    for name in ['2 Song B.mp4', '1 Song A.mp4', '10 Song C.MP4', 'notes.txt']:
        (videos / name).write_bytes(b'x')
    video = TITLE_PREFIX + 'Worship video'
    sm = FakeServiceManager(['Welcome', 'Song', 'Communion', 'Welcome'])
    report = SundayPrepBuilder(sm, image_item, pdf_item, video_item).run(sunday, 8, service='Afternoon')
    vids = [t for t in sm.titles if t.startswith(video)]
    assert vids == [video + ' 1 - 1 Song A', video + ' 2 - 2 Song B', video + ' 3 - 10 Song C']
    assert any(line.startswith('Worship videos: 3 videos (added)') for line in report.done)

    # Operator moves the block after "Song" and saves; next week there are 2 different videos
    for t in vids:
        sm.service_items.pop(sm.titles.index(t))
    at = sm.titles.index('Song') + 1
    for offset, t in enumerate(vids):
        sm.service_items.insert(at + offset, {'service_item': SimpleNamespace(title=t)})
    for f in videos.iterdir():
        f.unlink()
    (videos / '1 New song.mp4').write_bytes(b'x')
    (videos / '2 Other song.mov').write_bytes(b'x')
    before_block = sm.titles[:at]
    report = SundayPrepBuilder(sm, image_item, pdf_item, video_item).run(sunday, 8, service='Afternoon')
    assert sm.titles[:at] == before_block
    assert sm.titles[at:at + 2] == [video + ' 1 - 1 New song', video + ' 2 - 2 Other song']
    assert len([t for t in sm.titles if t.startswith(video)]) == 2
    assert any(line.startswith('Worship videos: 2 videos (updated)') for line in report.done)


def test_morning_ignores_afternoon_videos(sunday):
    (sunday / 'Worship videos' / 'Afternoon').mkdir(parents=True)
    (sunday / 'Worship videos' / 'Afternoon' / 'song.mp4').write_bytes(b'x')
    sm = FakeServiceManager(TEMPLATE)
    report = SundayPrepBuilder(sm, image_item, pdf_item, video_item).run(sunday, 8, service='Morning')
    assert not any('Worship video' in t for t in sm.titles)
    assert not any('video' in w.lower() for w in report.warnings)


def test_no_videos_this_week_keeps_old_ones_and_warns(sunday):
    (sunday / 'Worship videos' / 'Afternoon').mkdir(parents=True)
    sm = FakeServiceManager(['Welcome', TITLE_PREFIX + 'Worship video 1 - old', 'Welcome'])
    report = SundayPrepBuilder(sm, image_item, pdf_item, video_item).run(sunday, 8, service='Afternoon')
    assert TITLE_PREFIX + 'Worship video 1 - old' in sm.titles
    assert any(w.startswith('Worship videos: no videos') for w in report.warnings)


def test_broken_video_leaves_old_block_untouched(sunday):
    videos = sunday / 'Worship videos'
    videos.mkdir()
    (videos / 'a.mp4').write_bytes(b'x')
    (videos / 'b.mp4').write_bytes(b'x')

    def broken(path, title):
        if path.name == 'b.mp4':
            raise RuntimeError('cannot read b.mp4')
        return SimpleNamespace(title=title)

    old = TITLE_PREFIX + 'Worship video 1 - old'
    sm = FakeServiceManager(['Welcome', old, 'Welcome'])
    report = SundayPrepBuilder(sm, image_item, pdf_item, broken).run(sunday, 8)
    assert old in sm.titles
    assert any('cannot read b.mp4' in w for w in report.warnings)
