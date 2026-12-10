from sunday_prep.lib.lyrics import merge_chord_lines, parse_lyrics

CHART = """Way Maker
Key: E

Intro
E    B    C#m   A

Verse 1
E                    B
You are here, moving in our midst
C#m                A
I worship You, I worship You

Chorus
E          B
Way maker, miracle worker
"""


def test_chords_go_into_the_lyric_line_below():
    lines, dropped = merge_chord_lines(['G          D/F#', 'Way maker, miracle worker'])
    assert lines == ['[G]Way maker, [D/F#]miracle worker'] and dropped == 0


def test_chord_past_the_end_of_the_words_is_added_at_the_end():
    lines, _ = merge_chord_lines(['G            D           Em', 'Holy holy'])
    assert lines == ['[G]Holy holy [D] [Em]']


def test_chart_keeps_chords_and_drops_chord_only_lines():
    song = parse_lyrics(CHART, keep_chords=True)
    assert song.title == 'Way Maker'
    verses = dict(song.verses)
    assert verses['v1'].splitlines()[0] == '[E]You are here, moving [B]in our midst'
    assert verses['c1'] == '[E]Way maker, [B]miracle worker'
    assert any('Left out 1 line' in note for note in song.notes)
    assert song.order == ['v1', 'c1']


def test_without_keep_chords_chords_are_still_removed():
    song = parse_lyrics(CHART)
    assert '[' not in dict(song.verses)['v1']


def test_chordpro_file():
    text = '{title: Goodness of God}\n{start_of_verse: Verse 1}\n[A]I love You, [D]Lord\n{end_of_verse}\n' \
           '{c: Chorus}\n[A]All my life\n'
    song = parse_lyrics(text, keep_chords=True)
    assert song.title == 'Goodness of God'
    assert dict(song.verses) == {'v1': '[A]I love You, [D]Lord', 'c1': '[A]All my life'}
