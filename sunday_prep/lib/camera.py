"""
A live camera (USB webcam, or an HDMI capture box) on the projector.

The Abundant Life Live app draws it: its projector window opens the camera itself, on top of the slides, so nothing
passes through OpenLP. This module only remembers which camera is wanted. The app's projector page hears it each time
it asks for news, and tells back which cameras the computer has and whether the camera opened.

The next slide or item that goes live takes the projector back, and so does Blank. A camera has no sound here: that is
the sound desk's job, and a camera's microphone would feed back through the speakers.
"""
import logging
import threading
import time

log = logging.getLogger(__name__)

APP_SECONDS = 3.0
MAX_CAMERAS = 20

_lock = threading.Lock()
_state = {'camera': None, 'seq': 0, 'cameras': [], 'look': 0, 'app': 0.0, 'error': None, 'showing': False}


def note_app():
    """The app's projector window asked for news."""
    _state['app'] = time.time()


def app_is_drawing():
    return time.time() - _state['app'] < APP_SECONDS


def look_for_cameras():
    """The app's projector page looks again which cameras there are."""
    with _lock:
        _state['look'] += 1
        _state['error'] = None


def reported(data):
    """What the app's projector page tells: its cameras, that a camera is showing, or why one isn't."""
    with _lock:
        if isinstance(data.get('cameras'), list):
            _state['cameras'] = [{'id': str(c.get('id', ''))[:200], 'name': str(c.get('name') or 'Camera')[:80]}
                                 for c in data['cameras'][:MAX_CAMERAS] if isinstance(c, dict) and c.get('id')]
        now = _state['camera']
        about_now = now is not None and data.get('seq') == now['seq']
        if data.get('showing') and about_now:
            _state['showing'] = True
        if data.get('error') and (about_now or data.get('seq') is None):
            _state['error'] = str(data['error'])[:200]
            if about_now:
                _state['camera'], _state['showing'] = None, False


def show(camera_id):
    if not app_is_drawing():
        raise ValueError('The Abundant Life Live app isn\'t drawing the projector. In the app, choose Screens → '
                         'Projector first.')
    with _lock:
        camera = next((c for c in _state['cameras'] if c['id'] == camera_id), None)
        if camera is None:
            raise ValueError('That camera isn\'t there any more. Look for cameras again.')
        _state['seq'] += 1
        _state.update(camera=dict(camera, seq=_state['seq']), error=None, showing=False)


def stop():
    with _lock:
        _state.update(camera=None, showing=False)


def slide_shown(by_itself=False):
    """OpenLP put a slide on the projector. One the operator chose replaces the camera; a loop turning over doesn't."""
    if not by_itself and _state['camera'] is not None:
        stop()


def news():
    """For the projector page, with everything else it asks for."""
    with _lock:
        return {'show': dict(_state['camera']) if _state['camera'] else None, 'look': _state['look']}


def describe():
    if _state['camera'] is not None and not app_is_drawing():
        stop()  # the app was closed: it doesn't come back with a camera on
    with _lock:
        camera = _state['camera']
        return {'app': app_is_drawing(), 'cameras': list(_state['cameras']), 'error': _state['error'],
                'live': dict(camera, showing=_state['showing']) if camera else None}


def add_routes(views, answer, login_required, on_main):
    from flask import jsonify, request

    @views.route('/camera')
    def camera_state():
        return answer(lambda data: describe())

    @views.route('/camera', methods=['POST'])
    @login_required
    def camera_change():
        def work(data):
            if data.get('look'):
                look_for_cameras()
            elif data.get('off'):
                stop()
            else:
                on_main(_ready_for_camera)
                show(str(data.get('id', '')))
            return describe()
        return answer(work)

    @views.route('/projector/camera', methods=['POST'])
    def camera_reported():
        # only the projector page of the app on this computer
        from .projector import is_local_address
        if not is_local_address(request.remote_addr):
            return jsonify({'error': 'only the app on this computer'}), 403

        def work(data):
            reported(data)
            return {'ok': True}
        return answer(work)


def _ready_for_camera():
    """Main thread: PowerPoint and Keynote hold the projector themselves; a video playing stops, sound and all."""
    from . import live_api, projector
    if projector.is_external():
        raise ValueError('PowerPoint, Keynote or a stream has the projector. Show another item first, then the camera.')
    video = projector.current_video()
    if video and video.get('playing') and not video.get('background'):
        live_api.media_action('pause')
