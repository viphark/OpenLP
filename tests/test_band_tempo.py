"""The click's tempo, kept as a line in the song's comments (no OpenLP needed)."""
import pytest

from sunday_prep.lib.band import comments_with_tempo, song_tempo


def test_kept_with_the_other_comments():
    comments = 'Practice: https://example.com/a\nSlow start'
    kept = comments_with_tempo(comments, 72, '4/4')
    assert kept == comments + '\nTempo: 72 bpm, 4/4'
    assert song_tempo(kept) == {'bpm': 72, 'time': '4/4'}
    changed = comments_with_tempo(kept, 140, '6/8')
    assert changed == comments + '\nTempo: 140 bpm, 6/8'
    assert comments_with_tempo(changed, 0, '') == comments


def test_no_tempo():
    assert song_tempo(None) is None
    assert song_tempo('Tempo: quite slow') is None
    assert song_tempo('Tempo: 72 bpm, 7/8') is None
    assert comments_with_tempo(None, 60, '3/4') == 'Tempo: 60 bpm, 3/4'


@pytest.mark.parametrize('bpm, time', [(10, '4/4'), (999, '4/4'), (80, '5/4'), (80, '')])
def test_refused(bpm, time):
    with pytest.raises(ValueError):
        comments_with_tempo('', bpm, time)
