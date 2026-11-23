from types import SimpleNamespace

import pytest

from sunday_prep.lib.builder import SundayPrepBuilder, TITLE_PREFIX

OPENING = TITLE_PREFIX + 'Opening loop'
CLOSING = TITLE_PREFIX + 'Closing loop'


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

    def item(self, title):
        return next(e['service_item'] for e in self.service_items if e['service_item'].title == title)


def image_item(paths, title, loop, delay):
    return SimpleNamespace(title=title, paths=list(paths), loop=loop, delay=delay)


def pdf_item(path, title):
    return SimpleNamespace(title=title, path=path)


TEMPLATE = ['Welcome to Sunday', 'Song 1', 'Song 2', 'Tithes & Offerings', 'Communion', 'Welcome to Sunday']


@pytest.fixture
def sunday(tmp_path):
    for sub in ['Opening', 'Sermon', 'Closing']:
        (tmp_path / sub).mkdir()
    (tmp_path / 'Opening' / '1 Youth.png').write_bytes(b'x')
    (tmp_path / 'Opening' / '2 Picnic.png').write_bytes(b'x')
    (tmp_path / 'Closing' / 'Bye.png').write_bytes(b'x')
    (tmp_path / 'Sermon' / 'Hope.pdf').write_bytes(b'x')
    return tmp_path


def test_first_run_places_items(sunday):
    sm = FakeServiceManager(TEMPLATE)
    report = SundayPrepBuilder(sm, image_item, pdf_item).run(sunday, 8)
    assert sm.titles == [OPENING, *TEMPLATE[:-1], TITLE_PREFIX + 'Sermon (Hope.pdf)', TEMPLATE[-1], CLOSING]
    opening = sm.item(OPENING)
    assert opening.loop and opening.delay == 8
    assert [p.name for p in opening.paths] == ['1 Youth.png', '2 Picnic.png']
    assert sm.item(CLOSING).loop
    assert report.placed_new
    assert report.warnings == []


def test_second_run_replaces_in_place(sunday):
    # Operator moved the items where they belong, then saved the template.
    sm = FakeServiceManager([OPENING, 'Welcome to Sunday', 'Song 1', TITLE_PREFIX + 'Sermon (Old.pdf)',
                             'Welcome to Sunday', CLOSING])
    (sunday / 'Closing' / 'Bye2.png').write_bytes(b'x')
    report = SundayPrepBuilder(sm, image_item, pdf_item).run(sunday, 10)
    assert sm.titles == [OPENING, 'Welcome to Sunday', 'Song 1', TITLE_PREFIX + 'Sermon (Hope.pdf)',
                         'Welcome to Sunday', CLOSING]
    assert len(sm.item(CLOSING).paths) == 2
    assert all('updated' in line for line in report.done)


def test_old_announcements_item_is_renamed_in_place(sunday):
    """Templates saved with version 1.0/1.1 have 'Sunday Prep: Announcements'; it becomes the opening loop."""
    sm = FakeServiceManager(['Welcome to Sunday', TITLE_PREFIX + 'Announcements', 'Song 1'])
    SundayPrepBuilder(sm, image_item, pdf_item).run(sunday, 8)
    assert sm.titles[:2] == ['Welcome to Sunday', OPENING]  # same position as the old item
    assert TITLE_PREFIX + 'Announcements' not in sm.titles


def test_old_announcements_folder_still_used(sunday):
    for image in (sunday / 'Opening').iterdir():
        image.unlink()
    (sunday / 'Announcements').mkdir()
    (sunday / 'Announcements' / 'old.png').write_bytes(b'x')
    sm = FakeServiceManager(TEMPLATE)
    report = SundayPrepBuilder(sm, image_item, pdf_item).run(sunday, 8)
    assert [p.name for p in sm.item(OPENING).paths] == ['old.png']
    assert any('"Announcements" folder' in w for w in report.warnings)


def test_empty_closing_is_reported(sunday):
    (sunday / 'Closing' / 'Bye.png').unlink()
    report = SundayPrepBuilder(FakeServiceManager(TEMPLATE), image_item, pdf_item).run(sunday, 8)
    assert any(w.startswith('Closing loop: no images') for w in report.warnings)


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
    assert sm.titles[0] == OPENING
    assert any('PDF support missing' in w for w in report.warnings)


def test_missing_root(tmp_path):
    report = SundayPrepBuilder(FakeServiceManager(TEMPLATE), image_item, pdf_item).run(tmp_path / 'gone', 8)
    assert report.warnings and not report.done


def test_report_text_mentions_saving_template(sunday):
    report = SundayPrepBuilder(FakeServiceManager(TEMPLATE), image_item, pdf_item).run(sunday, 8)
    assert 'save over your template' in report.text
