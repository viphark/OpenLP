"""The songs' names, spoken, for the Band page (no OpenLP needed)."""
import io
import wave

import pytest

from sunday_prep.lib import band_names


def sound(seconds=0.5):
    out = io.BytesIO()
    with wave.open(out, 'wb') as file:
        file.setnchannels(1)
        file.setsampwidth(2)
        file.setframerate(8000)
        file.writeframes(b'\1\0' * int(8000 * seconds))
    return out.getvalue()


def test_found_however_the_title_is_written(tmp_path):
    band_names.save('Holy, Holy, Holy!', sound(), tmp_path)
    assert band_names.find('holy holy HOLY', tmp_path).name == 'Holy, Holy, Holy!.wav'
    assert band_names.find('Holy', tmp_path) is None
    assert band_names.find('', tmp_path) is None


def test_khmer_titles_stay_apart(tmp_path):
    band_names.save('ព្រះ', sound(), tmp_path)
    assert band_names.find('ព្រះ', tmp_path)
    assert band_names.find('ព្រា', tmp_path) is None


@pytest.mark.parametrize('title', ['Who? Me: "Yes/No" <1>', '../../etc/passwd', 'x' * 300, '.hidden', 'CON'])
def test_any_title_is_a_safe_file(tmp_path, title):
    path = band_names.save(title, sound(), tmp_path)
    assert path.parent == tmp_path and len(path.name) < 110
    assert band_names.find(title, tmp_path) == path


def test_long_titles_stay_apart(tmp_path):
    band_names.save('x' * 300, sound(), tmp_path)
    assert band_names.find('x' * 301, tmp_path) is None


def test_replaced_and_removed(tmp_path):
    first = band_names.version(band_names.save('Amazing Grace', sound(), tmp_path))
    assert band_names.version(band_names.save('amazing grace', sound(1), tmp_path)) != first
    assert len(list(tmp_path.iterdir())) == 1
    band_names.remove('AMAZING GRACE', tmp_path)
    band_names.remove('AMAZING GRACE', tmp_path)
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize('data', [b'', b'not a sound', sound(0), sound(11)])
def test_refused(tmp_path, data):
    with pytest.raises(ValueError):
        band_names.save('Amazing Grace', data, tmp_path)
    assert not list(tmp_path.iterdir())


def test_a_song_without_a_title(tmp_path):
    with pytest.raises(ValueError):
        band_names.save('?!', sound(), tmp_path)
