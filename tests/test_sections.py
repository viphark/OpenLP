"""Section breaks in the service flow, kept as the first line of an item's notes."""
from types import SimpleNamespace

from sunday_prep.lib import live_api
from sunday_prep.lib.live_api import (item_loops, notes_with_loop, notes_with_section, notes_without_section,
                                      section_of, user_notes)


def test_read_a_break():
    assert section_of('Section: Christmas Praise & Worship | 11:05 AM | Heston & Team') == {
        'title': 'Christmas Praise & Worship', 'time': '11:05 AM', 'who': 'Heston & Team'}
    assert section_of('Section: Sermon') == {'title': 'Sermon', 'time': '', 'who': ''}
    assert section_of('Section: Sermon\nBring the PDF') == {'title': 'Sermon', 'time': '', 'who': ''}


def test_ordinary_notes_are_not_breaks():
    assert section_of('') is None
    assert section_of(None) is None
    assert section_of('Play the intro twice') is None
    assert section_of('Section:   ') is None


def test_writing_keeps_the_operators_own_notes():
    notes = notes_with_section('Play the intro twice', 'Welcoming', '11:00 AM', 'Pastor Makara & Sennea')
    assert notes == 'Section: Welcoming | 11:00 AM | Pastor Makara & Sennea\nPlay the intro twice'
    assert notes_without_section(notes) == 'Play the intro twice'
    again = notes_with_section(notes, 'Welcome', '', '')
    assert again == 'Section: Welcome\nPlay the intro twice'
    assert notes_with_section(again, '') == 'Play the intro twice'


def test_bars_and_spaces_cleaned():
    assert notes_with_section('', '  Tithes | Offering ', '', 'A  B') == 'Section: Tithes / Offering |  | A B'
    assert section_of(notes_with_section('', 'x' * 200))['title'] == 'x' * live_api.SECTION_MAX


class _Manager:
    def __init__(self, notes):
        self.service_items = [{'service_item': SimpleNamespace(unique_identifier=f'id{i}', notes=n)}
                              for i, n in enumerate(notes)]
        self.modified = 0
        self.servicemanager_changed = SimpleNamespace(emit=lambda: None)

    def repaint_service_list(self, *args):
        pass

    def set_modified(self, modified=True):
        self.modified += 1

    def notes(self):
        return [e['service_item'].notes for e in self.service_items]


def _with(monkeypatch, manager):
    monkeypatch.setattr(live_api, '_registry', lambda: SimpleNamespace(get=lambda name: manager))


def test_set_sections(monkeypatch):
    manager = _Manager(['', 'keep me', 'Section: Old', ''])
    _with(monkeypatch, manager)
    changed = live_api.set_sections([{'id': 'id0', 'title': 'Welcoming', 'time': '11:00 AM'},
                                     {'id': 'id1', 'title': 'Worship'}], clear_others=True)
    assert changed == 3
    assert manager.notes() == ['Section: Welcoming | 11:00 AM', 'Section: Worship\nkeep me', '', '']
    assert manager.modified == 1
    assert live_api.set_sections([{'id': 'id1', 'title': 'Worship'}]) == 0


def test_moving_the_first_item_leaves_the_heading(monkeypatch):
    manager = _Manager(['Section: Worship', '', 'Section: Sermon', ''])
    _with(monkeypatch, manager)

    def find(item_id):
        for i, e in enumerate(manager.service_items):
            if e['service_item'].unique_identifier == item_id:
                return i, e['service_item']
        return -1, None
    monkeypatch.setattr(live_api, '_find', find)
    assert live_api.move_item('id0', 1)
    assert [e['service_item'].unique_identifier for e in manager.service_items] == ['id1', 'id0', 'id2', 'id3']
    assert manager.notes() == ['Section: Worship', '', 'Section: Sermon', '']
    assert live_api.remove_item('id2')
    assert manager.notes() == ['Section: Worship', '', 'Section: Sermon']


def test_video_loop_mark_lives_with_the_section_and_notes():
    notes = notes_with_section('Start at 0:05', 'Welcoming', '11:00 AM')
    looped = notes_with_loop(notes, True)
    assert looped == 'Section: Welcoming | 11:00 AM\nLoop: on\nStart at 0:05'
    assert item_loops(looped) and section_of(looped)['title'] == 'Welcoming'
    assert user_notes(looped) == 'Start at 0:05'
    assert notes_with_loop(looped, True) == looped
    assert notes_with_loop(looped, False) == notes
    assert notes_with_loop('', True) == 'Loop: on' and notes_with_loop('Loop: on', False) == ''
    # renaming the section keeps the loop
    assert item_loops(notes_with_section(looped, 'Welcome'))
    assert not item_loops('Play once') and not item_loops(None)


def test_live_loop_follows_each_video(monkeypatch):
    settings = {'media/live loop': True}
    fake = SimpleNamespace(value=settings.get, setValue=settings.__setitem__)
    monkeypatch.setattr(live_api, '_registry', lambda: SimpleNamespace(get=lambda name: fake))
    video = SimpleNamespace(is_media=lambda: True, notes='')
    live_api.apply_item_loop(video)
    assert settings['media/live loop'] is False  # a karaoke video after a looping one plays once
    video.notes = 'Loop: on'
    live_api.apply_item_loop(video)
    assert settings['media/live loop'] is True
    song = SimpleNamespace(is_media=lambda: False, notes='')
    live_api.apply_item_loop(song)
    assert settings['media/live loop'] is True  # songs don't touch it
