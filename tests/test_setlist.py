from datetime import date

from sunday_prep.lib import setlist

LIB = [(1, 'Way Maker', ''), (2, 'Goodness Of God', ''), (3, "10,000 Reasons (Bless The Lord)", ''),
       (4, 'Holy Holy Holy', 'Holy, Holy, Holy! Lord God Almighty'), (5, 'Oceans (Where Feet May Fail)', '')]


def test_norm_ignores_punctuation_and_case():
    assert setlist.norm("Way  Maker!") == setlist.norm('way maker')
    assert setlist.norm("Don't") == 'dont'


def test_clean_line_drops_numbers_keys_and_chat_prefixes():
    assert setlist.clean_line('1. Way Maker (E)') == 'Way Maker'
    assert setlist.clean_line('- Goodness of God - G') == 'Goodness of God'
    assert setlist.clean_line('3) Oceans key of D') == 'Oceans'
    assert setlist.clean_line('[12/12/2026, 9:15 pm] Sarah: Way Maker (E)') == 'Way Maker'
    assert setlist.clean_line('12/12/26, 21:15 - Sam: Goodness of God') == 'Goodness of God'


def test_match_lines_finds_songs_with_typos_and_partial_titles():
    text = ('1. way maker (E)\n2. Goodnes of God\n3. Oceans\n4. 10000 reasons\n'
            '5. Holy holy holy lord god almighty\n6. Mystery Song')
    got = setlist.match_lines(text, LIB)
    assert [g['id'] for g in got] == [1, 2, 5, 3, 4, None]
    assert got[5]['line'] == 'Mystery Song' and got[5]['title'] == ''


def test_match_lines_skips_blank_lines_and_duplicates():
    got = setlist.match_lines('Way Maker\n\nway maker!\n  \nGoodness of God', LIB)
    assert [g['id'] for g in got] == [1, 2]


def test_history_records_once_per_day_and_summarises(tmp_path):
    history = setlist.SongHistory(tmp_path / 'sub' / 'history.json')
    assert history.record('Way Maker', date(2026, 11, 29))
    assert not history.record('way maker!', date(2026, 11, 29))
    assert history.record('Way Maker', date(2026, 12, 6))
    assert history.record('Goodness of God', date(2025, 1, 5))
    summary = history.summary(date(2026, 12, 13))
    way = summary[setlist.norm('Way Maker')]
    assert (way['last'], way['days'], way['year'], way['total']) == ('2026-12-06', 7, 2, 2)
    goodness = summary[setlist.norm('Goodness Of God')]
    assert goodness['year'] == 0 and goodness['total'] == 1 and goodness['days'] > 365


def test_history_survives_a_broken_file(tmp_path):
    path = tmp_path / 'history.json'
    path.write_text('not json')
    history = setlist.SongHistory(path)
    assert history.load() == []
    assert history.record('Way Maker', date(2026, 12, 6))
    assert not setlist.SongHistory(tmp_path / 'none.json').summary()
