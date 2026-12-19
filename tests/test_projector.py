"""The Chrome projector's record of what OpenLP drew (no OpenLP needed)."""
import pytest

from sunday_prep.lib import projector


@pytest.fixture(autouse=True)
def fresh():
    projector._state.update(seq=0, snapshot={}, files=set(), video=None, video_seq=0, external=False,
                            enabled=False, last_poll=0.0)
    projector._state['events'].clear()
    yield


def theme():
    return "requestAction('setTheme', {\"background_filename\": \"file:///Users/av/Themes/Blue%20sky.jpg\"})"


def test_snapshot_keeps_the_latest_of_each_part_in_order():
    projector.record("requestAction('init', {\"isDisplay\": true})")
    projector.record(theme())
    projector.record("requestAction('setTextSlides', [{\"verse\": \"V1\"}])")
    projector.record("requestAction('goToSlide', \"V1\")")
    projector.record("requestAction('goToSlide', \"C1\")")
    projector.record("requestActionAsync('toBlack', 'event_1')")
    seq, scripts = projector.snapshot()
    assert seq == 6
    assert [s.split("'")[1] for s in scripts] == ['init', 'setTheme', 'setTextSlides', 'goToSlide', 'toBlack']
    assert '"C1"' in scripts[3]


def test_new_content_forgets_the_old_slide_position():
    projector.record("requestAction('setTextSlides', [])")
    projector.record("requestAction('goToSlide', \"C1\")")
    projector.record("requestAction('setImageSlides', [])")
    _, scripts = projector.snapshot()
    assert not any('goToSlide' in s for s in scripts)
    assert scripts[0] == projector.DEFAULT_INIT  # no init seen yet: Chrome still gets one


def test_events_after_and_falling_behind():
    for n in range(5):
        projector.record(f"requestAction('goToSlide', \"{n}\")")
    seq, scripts, complete = projector.events_after(3)
    assert (seq, complete) == (5, True) and len(scripts) == 2
    assert projector.events_after(5) == (5, [], True)
    for n in range(projector.MAX_EVENTS + 5):
        projector.record("Display.alert(\"hi\", {})")
    _, _, complete = projector.events_after(3)
    assert complete is False  # too far behind: the page starts again from the snapshot
    answer = projector.poll_answer(3)
    assert answer['reset'] is True and answer['scripts'][0] == projector.DEFAULT_INIT


def test_only_files_openlp_showed_are_allowed():
    projector.record(theme())
    projector.record("requestAction('setStartupSplashScreen', \"#000\", "
                     "\"openlp-library://local-file//Users/av/Logo.png\")")
    assert projector.allowed_file('/Users/av/Themes/Blue sky.jpg')
    assert projector.allowed_file('/Users/av/Logo.png')
    assert not projector.allowed_file('/etc/passwd')


def test_chrome_counts_as_connected_only_while_it_keeps_asking():
    projector.set_enabled(True)
    assert not projector.chrome_in_charge()
    projector.poll_answer(0)
    assert projector.chrome_in_charge()
    projector._state['external'] = True  # Keynote/PowerPoint live: OpenLP keeps the screen
    assert not projector.chrome_in_charge()
    projector._state['external'] = False
    projector._state['last_poll'] -= projector.ALIVE_SECONDS + 1
    assert not projector.chrome_in_charge()
    projector._state['enabled'] = False


def test_chrome_command_is_kiosk_on_the_projector():
    args = projector.chrome_command('http://localhost:4316/stage/abundant-life/projector.html', '/tmp/p',
                                    (1440, 0, 1920, 1080))
    assert '--kiosk' in args and args[-1].endswith('projector.html')
    assert '--window-position=1440,0' in args and '--user-data-dir=/tmp/p' in args
    assert '--autoplay-policy=no-user-gesture-required' in args


def test_each_video_gets_a_new_id():
    projector._set_video({'src': 'file:///a.mp4'})
    first = projector._state['video']['id']
    projector._set_video({'src': 'file:///a.mp4'})
    assert projector._state['video']['id'] == first + 1
    projector._update_video(playing=True)
    assert projector.poll_answer(0)['video']['playing'] is True
    projector._set_video(None)
    assert projector.poll_answer(0)['video'] is None
