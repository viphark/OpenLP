"""Which camera is on the projector (no OpenLP, no camera needed)."""
import pytest

from sunday_prep.lib import camera


@pytest.fixture(autouse=True)
def fresh():
    camera._state.update(camera=None, seq=0, cameras=[], look=0, app=0.0, error=None, showing=False)
    yield


def ready():
    camera.note_app()
    camera.reported({'cameras': [{'id': 'a', 'name': 'Front'}, {'id': 'b', 'name': ''}, {'name': 'no id'}, 'x']})


def test_needs_the_app_and_a_camera_that_is_there():
    with pytest.raises(ValueError, match='Screens'):
        camera.show('a')
    ready()
    assert [c['name'] for c in camera.describe()['cameras']] == ['Front', 'Camera']
    with pytest.raises(ValueError, match='any more'):
        camera.show('gone')


def test_showing_then_replaced_by_a_slide():
    ready()
    camera.show('a')
    seq = camera.news()['show']['seq']
    assert camera.describe()['live']['showing'] is False
    camera.reported({'seq': seq, 'showing': True})
    assert camera.describe()['live']['showing'] is True
    camera.slide_shown(by_itself=True)  # an announcement loop
    assert camera.describe()['live']
    camera.slide_shown()
    assert camera.describe()['live'] is None and camera.news()['show'] is None


def test_an_old_failure_doesnt_stop_the_next_camera():
    ready()
    camera.show('a')
    old = camera.news()['show']['seq']
    camera.show('b')
    camera.reported({'seq': old, 'error': 'unplugged'})
    assert camera.describe()['live']['id'] == 'b' and camera.describe()['error'] is None
    camera.reported({'seq': camera.news()['show']['seq'], 'error': 'unplugged'})
    assert camera.describe()['live'] is None and camera.describe()['error'] == 'unplugged'


def test_the_app_closing_clears_it():
    ready()
    camera.show('a')
    camera._state['app'] -= camera.APP_SECONDS + 1
    assert camera.describe()['live'] is None and camera.describe()['app'] is False
