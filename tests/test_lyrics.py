from sunday_prep.lib.lyrics import is_chord_line, parse_lyrics


def test_chord_lines():
    for line in ['G  D/F#  Em7  C', '| G | D | Em | C |', 'Csus2   G/B', 'Am7 (x2)', 'F#m  Bbmaj7', 'N.C.', 'D(add9)']:
        assert is_chord_line(line), line
    for line in ['Amazing grace how sweet the sound', 'A mighty fortress', 'Be still my soul', 'Am I a soldier',
                 'Bridge',
                 'Every blessing You pour out', 'Go tell it on the mountain']:
        assert not is_chord_line(line), line


LENS_PHOTO = """GOODNESS OF GOD

Verse 1
G            C          G
I love You Lord
       D              G
For Your mercy never fails me

Chorus
G           C
All my life You have been faithful
G               D
All my life You have been so so good

Verse 2
I love Your voice
You have led me through the fire

Chorus

Bridge x2
Your goodness is running after
It's running after me

Chorus
"""


def test_google_lens_chord_sheet():
    song = parse_lyrics(LENS_PHOTO)
    assert song.title == 'GOODNESS OF GOD'
    assert song.verses == [
        ('v1', 'I love You Lord\nFor Your mercy never fails me'),
        ('c1', 'All my life You have been faithful\nAll my life You have been so so good'),
        ('v2', 'I love Your voice\nYou have led me through the fire'),
        ('b1', "Your goodness is running after\nIt's running after me"),
    ]
    assert song.order == ['v1', 'c1', 'v2', 'c1', 'b1', 'b1', 'c1']
    assert any('chord' in note for note in song.notes)


SONGSELECT = """Way Maker

Verse 1
You are here moving in our midst
I worship You I worship You

Chorus 1
Way maker miracle worker
Promise keeper light in the darkness

Verse 2
You are here touching every heart

Chorus 1

Bridge
Even when I don't see it You're working

CCLI Song # 7115744
Osinachi Kalu Okoro Egbu
© 2016 Integrity Music Europe (Admin. by Integrity Music)
For use solely with the SongSelect® Terms of Use. All rights reserved. www.ccli.com
CCLI License # 1234567
"""


def test_songselect_text():
    song = parse_lyrics(SONGSELECT)
    assert song.title == 'Way Maker'
    assert song.ccli_number == '7115744'
    assert song.copyright == '2016 Integrity Music Europe (Admin. by Integrity Music)'
    assert song.order == ['v1', 'c1', 'v2', 'c1', 'b1']
    assert all('CCLI' not in text and 'SongSelect' not in text for _, text in song.verses)
    assert song.authors == ['Osinachi Kalu Okoro Egbu']


def test_songselect_writers_with_bars():
    song = parse_lyrics('Title\n\nVerse 1\nLine one\n\nCCLI Song # 123456\nChris Tomlin | Ed Cash\n© 2010 Music')
    assert song.authors == ['Chris Tomlin', 'Ed Cash']
    assert song.verses == [('v1', 'Line one')]


def test_bracket_headings_inline_chords_and_repeat_marks():
    text = """Build My Life
[Verse 1]
[G]Worthy of every [C]song we could ever sing
[Pre-Chorus]
Holy there is no one like You
[Chorus]
I will build my life upon Your love (x2)
It is a firm foundation
(Repeat Chorus)
"""
    song = parse_lyrics(text)
    assert song.title == 'Build My Life'
    assert song.verses[0] == ('v1', 'Worthy of every song we could ever sing')
    assert ('p1', 'Holy there is no one like You') in song.verses
    assert ('c1', 'I will build my life upon Your love\nIt is a firm foundation') in song.verses
    assert song.order == ['v1', 'p1', 'c1', 'c1']
    assert any('repeat mark' in n for n in song.notes)


def test_no_headings_blocks_become_verses_and_repeated_block_is_reused():
    text = "Amazing grace how sweet the sound\nThat saved a wretch like me\n\n" \
           "Twas grace that taught my heart to fear\n\n" \
           "Amazing grace how sweet the sound\nThat saved a wretch like me"
    song = parse_lyrics(text, title='Amazing Grace')
    assert [tag for tag, _ in song.verses] == ['v1', 'v2']
    assert song.order == ['v1', 'v2', 'v1']
    assert any('No headings' in n for n in song.notes)


def test_numbered_choruses_and_colons_and_abbreviations():
    text = "T\n\nV1:\nA line\n\nCh:\nChorus line\n\nV2.\nAnother line\n\nChorus 2\nSecond chorus\n\nTag\nEnd line"
    song = parse_lyrics(text)
    assert [tag for tag, _ in song.verses] == ['v1', 'c1', 'v2', 'c2', 'e1']
    assert song.order == ['v1', 'c1', 'v2', 'c2', 'e1']


def test_empty_instrumental_sections_are_skipped():
    song = parse_lyrics("Song\n\nIntro\nG D Em C\n\nVerse\nWords here\n\nInstrumental\n\nChorus\nMore words")
    assert [tag for tag, _ in song.verses] == ['v1', 'c1']
    assert song.order == ['v1', 'c1']


def test_key_and_tempo_lines_dropped_and_missing_title_noted():
    song = parse_lyrics("Verse 1\nKey: G\nTempo: 72\nWords\n")
    assert song.title == ''
    assert song.verses == [('v1', 'Words')]
    assert any('title' in n.lower() for n in song.notes)


def test_title_given_by_operator_wins():
    song = parse_lyrics("Something Else\n\nVerse\nWords", title='Real Title')
    assert song.title == 'Real Title'


def test_lyric_line_that_looks_like_a_word_heading_is_kept():
    song = parse_lyrics("Song\n\nVerse 1\nThe end of the road\nEnding is beginning\nBridge over troubled water")
    assert 'Ending is beginning' in song.verses[0][1]
    assert 'Bridge over troubled water' in song.verses[0][1]


def test_preview_is_readable():
    preview = parse_lyrics(LENS_PHOTO).preview()
    assert 'Order: V1 C1 V2 C1 B1 B1 C1' in preview
    assert '[Bridge 1]' in preview
