"""The words for the MC or speaker, kept at the end of a service item's notes."""
import pytest

from sunday_prep.lib import speaker
from sunday_prep.lib.live_api import (mark_of, notes_with_mark, notes_with_section, notes_with_user,
                                      notes_without_section, section_of, user_notes)

WORDS = 'Good morning, and welcome.\n\nសូមស្វាគមន៍'


def test_words_live_under_the_team_notes():
    notes = speaker.with_words('Mic 3 on', WORDS)
    assert notes == f'Mic 3 on\n{speaker.SPEAKER_LINE}\n{WORDS}'
    assert speaker.words_of(notes) == WORDS
    assert user_notes(notes) == 'Mic 3 on'
    assert speaker.with_words(notes, '') == 'Mic 3 on'


def test_words_alone():
    notes = speaker.with_words('', WORDS)
    assert user_notes(notes) == ''
    assert speaker.words_of(notes) == WORDS
    assert speaker.words_of('Just a note') == speaker.words_of(None) == ''


def test_other_changes_keep_the_words():
    notes = notes_with_section(speaker.with_words('', WORDS), 'Welcome', '10:00 AM', 'Sam')
    notes = notes_with_mark(notes, 'minutes', '3 min')
    notes = notes_with_user(notes, 'Lights up')
    assert speaker.words_of(notes) == WORDS
    assert user_notes(notes) == 'Lights up'
    assert section_of(notes)['who'] == 'Sam'
    assert mark_of(notes, 'minutes') == '3 min'
    assert speaker.words_of(notes_with_user(notes, '')) == WORDS
    assert speaker.words_of(notes_with_mark(notes_without_section(notes), 'minutes', '')) == WORDS


def test_words_that_look_like_our_own_lines_stay_words():
    tricky = f'Section: not a heading\nPlanned: a picnic\n{speaker.SPEAKER_LINE}\nLast line'
    notes = speaker.with_words('', tricky)
    assert section_of(notes) is None
    assert mark_of(notes, 'minutes') == ''
    assert speaker.words_of(notes) == 'Section: not a heading\nPlanned: a picnic\nLast line'
    assert user_notes(notes_with_user('', f'a\n{speaker.SPEAKER_LINE}\nb')) == 'a'


def test_turning_pages():
    assert speaker.turn_page('mc', 'item', 2) == {'key': 'item', 'page': 2, 'point': 0}
    assert speaker.turn_page('mc', 'item', 1, 3) == {'key': 'item', 'page': 1, 'point': 3}
    assert speaker.turn_page('stage', 'item', -4)['page'] == 0
    with pytest.raises(ValueError):
        speaker.turn_page('projector', 'item', 1)


def test_a_part_that_goes_live_again_starts_at_its_first_point():
    speaker.turn_page('mc', 'item', 0, 2)
    speaker.turn_page('stage', 'item:4', 1)
    speaker.start_again('other')
    assert speaker._pages['mc']['point'] == 2
    speaker.start_again('item')
    assert speaker._pages == {}
