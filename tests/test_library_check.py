from sunday_prep.lib.library_check import SongInfo, check_library


def good(title='Good Song'):
    return SongInfo(title, [('v1', 'Line\nLine'), ('c1', 'All my life')], 'V1 C1', '1234567', '2020 Someone')


def test_clean_library():
    report = check_library([good()])
    assert report.problems == {}
    assert 'Everything looks good' in report.text


def test_missing_order_suggests_one():
    song = SongInfo('S', [('v1', 'a'), ('v2', 'b'), ('c1', 'c'), ('b1', 'd')], '', '1', '2')
    problems = check_library([song]).problems['S']
    assert any('V1 C1 V2 C1 B1 C1' in p for p in problems)


def test_hymn_without_chorus_needs_no_order():
    song = SongInfo('Hymn', [('v1', 'a'), ('v2', 'b')], '', '1', '2')
    assert check_library([song]).problems == {}


def test_long_verse_repeat_note_chords_and_missing_details():
    long_verse = '\n'.join(f'line {n}' for n in range(8))
    song = SongInfo('Messy', [('v1', long_verse), ('c1', 'All my life (x2)'), ('b1', 'G  D  Em\nWords')], 'V1 C1')
    problems = ' | '.join(check_library([song]).problems['Messy'])
    assert 'Verse 1 has 8 lines' in problems
    assert 'Chorus 1 has a note like "x2"' in problems
    assert 'Bridge 1 has chord letters' in problems
    assert 'No CCLI number' in problems and 'No copyright' in problems


def test_split_marker_means_long_verse_is_fine():
    text = '\n'.join(['l'] * 4 + ['[---]'] + ['l'] * 4)
    song = SongInfo('Split', [('v1', text)], '', '1', '2')
    assert check_library([song]).problems == {}


def test_duplicate_titles():
    report = check_library([good('Way Maker'), good('Way maker'), good('Other')])
    assert set(report.problems) == {'Way Maker', 'Way maker'}


def test_report_text_lists_songs_alphabetically():
    report = check_library([SongInfo('b song', [('v1', 'x')]), SongInfo('A song', [('v1', 'x')])])
    text = report.text
    assert text.index('A song') < text.index('b song')
    assert '2 songs checked, 2 need attention' in text
