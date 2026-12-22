import pytest

from sunday_prep.lib.song_edit import check_song


def song(**extra):
    data = {'title': ' Way  Maker ',
            'sections': [{'tag': 'v1', 'text': 'You are here'}, {'tag': 'C1', 'text': 'Way maker'}],
            'order': 'v1 c1 v1 c1', 'authors': ['Sinach', ' '], 'ccli': 'CCLI 7115744'}
    data.update(extra)
    return data


def test_a_good_song_is_tidied():
    checked = check_song(song())
    assert checked['title'] == 'Way Maker'
    assert checked['sections'] == [('v1', 'You are here'), ('c1', 'Way maker')]
    assert checked['order'] == ['v1', 'c1', 'v1', 'c1']
    assert checked['authors'] == ['Sinach'] and checked['ccli'] == '7115744'


def test_empty_sections_are_dropped():
    checked = check_song(song(sections=[{'tag': 'v1', 'text': 'Words'}, {'tag': 'b1', 'text': '  '}], order=''))
    assert checked['sections'] == [('v1', 'Words')]


@pytest.mark.parametrize('bad, reason', [
    ({'title': ''}, 'title'),
    ({'sections': []}, 'words'),
    ({'sections': [{'tag': 'x1', 'text': 'Hi'}]}, 'section name'),
    ({'sections': [{'tag': 'v1', 'text': 'a'}, {'tag': 'v1', 'text': 'b'}], 'order': ''}, 'two sections'),
    ({'order': 'v1 b1'}, 'B1'),
])
def test_problems_are_explained(bad, reason):
    with pytest.raises(ValueError) as error:
        check_song(song(**bad))
    assert reason in str(error.value)


def test_theme_fields_are_checked_and_kept_in_range():
    from sunday_prep.lib.control import check_theme_fields
    clean = check_theme_fields({'size': '500', 'color': '#ff0000', 'bold': 1, 'background': 'gradient',
                                'font': '  Open   Sans ', 'unknown': 'x'})
    assert clean == {'size': 200, 'color': '#FF0000', 'bold': True, 'background': 'gradient', 'font': 'Open Sans'}
    for bad in ({'color': 'red'}, {'size': 'big'}, {'background': 'video'}, {'font': ' '}):
        with pytest.raises(ValueError):
            check_theme_fields(bad)
