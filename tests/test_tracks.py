"""Worship tracks kept with a song (no OpenLP needed)."""
from pathlib import Path

import pytest

from sunday_prep.lib.tracks import Tracks


def put(text):
    return lambda path: Path(path).write_text(text)


def test_add_replace_and_remove(tmp_path):
    tracks = Tracks(tmp_path)
    assert not tracks.has(7)
    tracks.add(7, 'Way Maker', 'click', 'Click.WAV', put('click'))
    info = tracks.add(7, 'Way Maker', 'music', 'C:\\Songs\\Stereo.wav', put('one'))
    assert info['title'] == 'Way Maker'
    assert info['parts']['music']['name'] == 'Stereo.wav'
    assert tracks.path(7, 'music').read_text() == 'one'
    tracks.add(7, 'Way Maker', 'music', 'better.mp3', put('two'))
    assert tracks.path(7, 'music').read_text() == 'two'
    assert len(list((tmp_path / '7').glob('music-*'))) == 1
    tracks.remove(7, 'music')
    assert tracks.path(7, 'music') is None and tracks.has(7)
    tracks.remove(7, 'click')
    assert not (tmp_path / '7').exists()


def test_only_sound_files_and_known_parts(tmp_path):
    tracks = Tracks(tmp_path)
    with pytest.raises(ValueError):
        tracks.add(1, 'x', 'music', 'words.txt', put(''))
    with pytest.raises(ValueError):
        tracks.add(1, 'x', '../music', 'a.wav', put(''))
    assert not tracks.has(1)


def test_failed_upload_leaves_the_old_track(tmp_path):
    tracks = Tracks(tmp_path)
    tracks.add(1, 'x', 'music', 'a.wav', put('good'))

    def broken(path):
        Path(path).write_text('half')
        raise OSError('disk full')
    with pytest.raises(OSError):
        tracks.add(1, 'x', 'music', 'b.wav', broken)
    assert tracks.path(1, 'music').read_text() == 'good'
    assert len(list((tmp_path / '1').glob('music-*'))) == 1


def test_volumes_and_slide_times(tmp_path):
    tracks = Tracks(tmp_path)
    with pytest.raises(ValueError):
        tracks.change(1, volumes={'music': 50})
    tracks.add(1, 'x', 'music', 'a.wav', put(''))
    assert tracks.info(1)['volumes'] == {'music': 80, 'click': 80, 'cues': 80}
    info = tracks.change(1, volumes={'click': 400})
    assert info['volumes'] == {'music': 80, 'click': 100, 'cues': 80}
    with pytest.raises(ValueError):
        tracks.change(1, steps=[{'slide': 0, 'at': 0}])
    steps = [{'slide': 0, 'at': 0}, {'slide': 1, 'at': 900}]
    assert tracks.change(1, steps=steps, order='v1 c1')['steps'] == steps
    tracks.add(1, 'x', 'click', 'c.wav', put(''))
    assert tracks.info(1)['steps'] == steps  # a click doesn't change the music's timing
    tracks.add(1, 'x', 'music', 'b.wav', put(''))
    assert tracks.info(1)['steps'] == []
