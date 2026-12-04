"""Small pure helpers in the Live screen's API (no OpenLP needed)."""
from sunday_prep.lib.live_api import KHMER, TAGS, song_key


def test_key_from_first_chord():
    assert song_key('[G]Bless the Lord [C]O my soul') == 'G'
    assert song_key('{su}x{/su} [Em7]Way maker [C]miracle') == 'Em'
    assert song_key('[F#m]Oceans') == 'F#m'
    assert song_key('[Bb]Holy') == 'Bb'


def test_major_seventh_is_not_minor():
    assert song_key('[Cmaj7]Goodness') == 'C'


def test_no_chords_no_key():
    assert song_key('Amazing grace how sweet the sound') is None
    assert song_key('') is None
    assert song_key(None) is None


def test_card_text_drops_chords_and_formatting():
    assert TAGS.sub('', '[G]Bless the {r}Lord{/r}') == 'Bless the Lord'


def test_khmer_detected():
    assert KHMER.search('ព្រះយេស៊ូ')
    assert not KHMER.search('Way Maker')
