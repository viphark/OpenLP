"""
Stage 2: the Abundant Life projector output, drawn by Google Chrome instead of OpenLP's own projector window.

How it works
------------
OpenLP draws the projector with a web page of its own (display.html + display.js) and drives it by running small bits
of JavaScript in it ("show these verses", "go to slide 3", "black screen"...). This module copies every one of those
instructions, as they happen, to a Chrome window on the projector that has loaded the very same display page. So
Chrome shows exactly what OpenLP would: the same themes, fonts, transitions, alerts and logo.

Videos play in Chrome too (OpenLP's VLC keeps running silently in the background, so OpenLP still knows when a video
ends, loops or is paused). Because Chrome's projector window is black underneath, the desktop never shows between
videos.

Safety net: while the Chrome projector window is open and answering, OpenLP's own projector and video windows are
made invisible (not closed). If Chrome is closed, crashes or stops answering for 3 seconds, OpenLP's own output simply
becomes visible again; nothing has to be restarted. Items Chrome can't show (Keynote/PowerPoint run in their own app,
live streams, DVDs) are left to OpenLP: Chrome's window is hidden while they're live.
"""
import collections
import logging
import re
import subprocess
import sys
import threading
import time
from pathlib import Path
from urllib.parse import unquote, urlparse

if 'PySide6' in sys.modules:
    from PySide6 import QtCore
else:
    from PyQt5 import QtCore

from . import camera  # noqa: E402

log = logging.getLogger(__name__)

ALIVE_SECONDS = 3.0        # Chrome must have asked for news within this long, or OpenLP's own output comes back
MAX_EVENTS = 300
MAX_EVENT_CHARS = 4_000_000
DISPLAY_FILES = ('reveal.css', 'display.css', 'reveal.js', 'display.js', 'display-init.js', 'textFit.js',
                 'openlp-splash-screen.png', 'checkerboard.png', 'black.css')

ACTION = re.compile(r"^\s*requestAction(?:Async)?\(\s*'(\w+)'")
FILE_URL = re.compile(r"""(?:file://|openlp-library://local-file/)([^"'\\\s)]+)""")
# Which part of the picture each OpenLP instruction sets; the latest of each is enough to rebuild the screen.
GROUPS = {'init': 'init', 'setScale': 'scale', 'setItemTransition': 'transition', 'setTheme': 'theme',
          'setTextSlides': 'content', 'setTextSlide': 'content', 'setImageSlides': 'content',
          'setFullscreenImage': 'content', 'setFullscreenImageFromData': 'content',
          'setStartupSplashScreen': 'content', 'clearSlides': 'content', 'setVideo': 'content',
          'setBackgroundImage': 'background', 'goToSlide': 'slide',
          'show': 'mode', 'toBlack': 'mode', 'toTheme': 'mode', 'toTransparent': 'mode'}
REPLAY_ORDER = ('init', 'scale', 'transition', 'theme', 'content', 'background', 'slide', 'mode')
DEFAULT_INIT = ("requestAction('init', {\"isDisplay\": true, \"doItemTransitions\": false, "
                "\"slideNumbersInFooter\": false, \"hideMouse\": true, \"displayTitle\": \"Abundant Life\"})")

_lock = threading.Lock()
_state = {
    'patched': False, 'enabled': False, 'live': None, 'media': None,
    'seq': 0, 'events': collections.deque(), 'snapshot': {}, 'files': set(),
    'last_poll': 0.0, 'video': None, 'video_seq': 0,
    'applied': None, 'timer': None, 'chrome': None, 'external': False, 'hidden_chrome': False,
    'blanked': False,
}


# ----- recording what OpenLP tells its projector ------------------------------------------------------------------

def _is_live_display(display):
    live = _state['live']
    displays = list(getattr(live, 'displays', None) or [])
    if displays:
        return display is displays[0]
    return bool(getattr(display, 'is_display', False))


def record(script):
    """Keep one JavaScript instruction OpenLP sent to its live projector (any thread)."""
    if not isinstance(script, str):
        return
    match = ACTION.match(script)
    action = match.group(1) if match else None
    group = GROUPS.get(action)
    with _lock:
        for found in FILE_URL.findall(script):
            _state['files'].add(_url_path(found))
        _state['seq'] += 1
        seq = _state['seq']
        events = _state['events']
        events.append((seq, script if len(script) <= MAX_EVENT_CHARS else None))
        while len(events) > MAX_EVENTS:
            events.popleft()
        if group:
            snapshot = _state['snapshot']
            if group == 'content':
                snapshot.pop('slide', None)
                snapshot.pop('background', None)
            if group == 'init':
                snapshot.clear()
            snapshot[group] = script


def _url_path(rest):
    """'/Users/x/a%20b.png' (the part after file://) -> '/Users/x/a b.png'."""
    rest = unquote(rest)
    if re.match(r'^/?[A-Za-z]:/', rest):     # Windows: file:///C:/...
        rest = rest.lstrip('/')
    return str(Path(rest))


def snapshot():
    """(seq, scripts) that rebuild the current picture from scratch."""
    with _lock:
        scripts = [_state['snapshot'][g] for g in REPLAY_ORDER if g in _state['snapshot']]
        if 'init' not in _state['snapshot']:
            scripts.insert(0, DEFAULT_INIT)
        return _state['seq'], scripts


def events_after(after):
    """(seq, scripts, complete) with every instruction after ``after``. complete=False means start again."""
    with _lock:
        seq = _state['seq']
        events = list(_state['events'])
    if after >= seq:
        return seq, [], True
    newer = [(s, script) for s, script in events if s > after]
    complete = bool(newer) and newer[0][0] == after + 1 and all(script is not None for _, script in newer)
    return seq, [script for _, script in newer], complete


def allowed_file(path):
    with _lock:
        return str(Path(path)) in _state['files']


# ----- videos -----------------------------------------------------------------------------------------------------

def _video_url(path):
    return Path(path).resolve().as_uri()


def _controller_is_live(controller):
    return bool(getattr(controller, 'is_live', False))


def _media_kind(controller):
    """'video' (Chrome can play it), 'audio' (background audio: VLC only) or 'other' (stream, DVD: OpenLP only)."""
    try:
        from openlp.core.ui.media import MediaType
        info = controller.media_info
        if info.media_type == MediaType.Audio:
            return 'audio'
        if info.media_type != MediaType.Video:
            return 'other'
        files = info.file_info if isinstance(info.file_info, (list, tuple)) else []
        if len(files) == 1 and Path(str(files[0])).is_file():
            return 'video'
    except Exception:
        log.exception('Sunday Prep projector: media type')
    return 'other'


def _set_video(video):
    """A new video (or None). Each one gets a new id, so Chrome restarts even the same file played twice."""
    with _lock:
        if video is not None:
            _state['video_seq'] += 1
            video['id'] = _state['video_seq']
        _state['video'] = video


def _update_video(**changes):
    with _lock:
        if _state['video'] is not None:
            _state['video'].update(changes)


def _after_load_video(media, result, source=None, service_item=None, *args, **kwargs):
    try:
        controller = media._display_controllers(source)
    except Exception:
        return
    if not _controller_is_live(controller):
        return
    kind = _media_kind(controller)
    with _lock:
        _state['external'] = kind == 'other'
    if kind != 'video':
        _set_video(None)
        return
    info = controller.media_info
    path = Path(str(info.file_info[0]))
    with _lock:
        _state['files'].add(str(path))
    _set_video({'src': _video_url(path), 'start': int(info.start_time or 0), 'end': int(info.end_time or 0),
                'background': bool(info.is_background or info.is_theme_background),
                'playing': bool(info.is_playing),  # OpenLP may have started it already, while loading it
                'position': int(info.start_time or 0), 'loop': _looping(controller), 'volume': _volume(controller),
                'dim': _dim(controller, service_item)})
    _apply_mute()


def _dim(controller, service_item):
    """How much a theme's video is darkened behind the words, in percent (set in the theme designer)."""
    try:
        if controller.media_info.is_theme_background and service_item is not None:
            return max(0, min(90, int(getattr(service_item.get_theme_data(), 'allive_dim', 0) or 0)))
    except Exception:
        log.debug('Sunday Prep projector: darkening not read', exc_info=True)
    return 0


def _looping(controller):
    try:
        from openlp.core.ui.media import is_looping_playback
        return bool(is_looping_playback(controller) or controller.media_info.is_theme_background)
    except Exception:
        return False


def _volume(controller):
    try:
        from openlp.core.ui.media import get_volume
        return int(get_volume(controller))
    except Exception:
        return 100


def _after_media_play(media, result, controller=None, *args, **kwargs):
    if _controller_is_live(controller) and result:
        _update_video(playing=True, position=int(controller.media_info.timer or 0), loop=_looping(controller),
                      volume=_volume(controller))
        _apply_mute()


def _after_media_pause(media, result, controller=None, *args, **kwargs):
    if _controller_is_live(controller):
        _update_video(playing=False, position=int(controller.media_info.timer or 0))


def _after_media_stop(media, result, controller=None, *args, **kwargs):
    if _controller_is_live(controller):
        _update_video(playing=False, position=int(controller.media_info.start_time or 0))


def _after_media_reset(media, result, controller=None, delayed=False, *args, **kwargs):
    if _controller_is_live(controller) and not delayed:
        _set_video(None)


def _after_media_seek(media, result, controller=None, seek_value=0, *args, **kwargs):
    if _controller_is_live(controller):
        _update_video(position=int(seek_value or 0), seek=time.time())


def _after_media_volume(media, result, controller=None, volume=100, *args, **kwargs):
    if _controller_is_live(controller):
        _update_video(volume=int(volume))
        _apply_mute()


def _after_media_loop(media, result, controller=None, *args, **kwargs):
    if _controller_is_live(controller):
        _update_video(loop=_looping(controller))


def _after_decide_autoplay(media, result, service_item=None, controller=None, *args, **kwargs):
    """
    A video behind the words always plays. OpenLP only starts it when "Start Live items automatically" is ticked, which
    is off by default and about videos of their own; without this the background would stand still.
    """
    from openlp.core.ui import HideMode
    # (not service_item.requires_video(): OpenLP 3.1.5 doesn't have it)
    has_video = service_item.is_capable(_capability('HasBackgroundVideo')) or \
        service_item.is_capable(_capability('HasBackgroundStream'))
    if _controller_is_live(controller) and controller.media_info.is_theme_background and has_video:
        media.will_autoplay_media_hidden = controller.current_hide_mode in (HideMode.Blank, HideMode.Screen)
        media.will_autoplay_media = True


def _before_process_item(controller, result, service_item=None, *args, **kwargs):
    """
    A new item is going live. Keynote/PowerPoint draw the projector themselves, so OpenLP (and that app) get the
    screen while one is live. A video, or a song's video background, is picked up when it loads (inside this call).
    """
    if not _controller_is_live(controller) or service_item is None:
        return
    from . import live_api
    camera.slide_shown()  # whatever goes live takes the projector back from a camera
    live_api.apply_item_loop(service_item)  # this video's own loop choice, before OpenLP loads it
    try:
        external = bool(service_item.is_capable(_capability('ProvidesOwnDisplay')) and not service_item.is_media())
    except Exception:
        external = False
    with _lock:
        _state['external'] = external
        _state['video'] = None


def _capability(name):
    from openlp.core.lib.serviceitem import ItemCapabilities
    return getattr(ItemCapabilities, name)


# ----- deciding who draws the projector ---------------------------------------------------------------------------

def chrome_alive():
    return _state['enabled'] and (time.time() - _state['last_poll']) < ALIVE_SECONDS


def chrome_in_charge():
    """True while Chrome is drawing the projector (OpenLP's own windows are invisible)."""
    return chrome_alive() and not _state['external']


def note_poll():
    _state['last_poll'] = time.time()


def _windows():
    live = _state['live']
    windows = list(getattr(live, 'displays', None) or [])[:1]
    vlc_widget = getattr(live, 'vlc_widget', None)
    if vlc_widget is not None:
        windows.append(vlc_widget)
    return windows


def _apply_mute():
    live = _state['live']
    player = getattr(live, 'vlc_media_player', None)
    if player is None:
        return
    with _lock:
        video = _state['video']
    mute = bool(chrome_in_charge() and video is not None and not video.get('background'))
    try:
        player.audio_set_mute(mute)
    except Exception:
        pass


def is_external():
    """True while something Chrome can't draw is live (PowerPoint, Keynote, a stream, a DVD)."""
    return bool(_state['external'])


def current_video():
    with _lock:
        return dict(_state['video']) if _state['video'] else None


def _blanked():
    """Main thread: is the projector blanked (black, theme only or desktop)?"""
    live = _state['live']
    try:
        return any(getattr(live, name).isChecked() for name in ('blank_screen', 'theme_screen', 'desktop_screen'))
    except Exception:
        return False


def tick():
    """Main thread, 4 times a second: hand the projector to Chrome or back to OpenLP, and keep video time."""
    _state['blanked'] = _blanked()
    in_charge = chrome_in_charge()
    if in_charge != _state['applied']:
        for window in _windows():
            try:
                window.setWindowOpacity(0.0 if in_charge else 1.0)
            except Exception:
                log.exception('Sunday Prep projector: window opacity')
        _state['applied'] = in_charge
        _apply_mute()
        try:
            from . import video_backdrop
            video_backdrop.set_paused(in_charge)
        except Exception:
            pass
        log.info('Sunday Prep projector: %s draws the projector', 'Chrome' if in_charge else 'OpenLP')
    _hide_chrome_for_external_apps()
    live = _state['live']
    info = getattr(live, 'media_info', None)
    if info is not None and _state['video'] is not None:
        _update_video(position=int(getattr(info, 'timer', 0) or 0), at=time.time())


def poll_answer(after, watching=False):
    """
    What the Chrome projector page gets each time it asks. ``watching``: a copy on the Live screen that only shows
    what the projector shows; it never counts as a projector, so OpenLP keeps its own window.
    """
    if not watching:
        note_poll()
    if after <= 0:
        seq, scripts = snapshot()
        reset = True
    else:
        seq, scripts, complete = events_after(after)
        reset = not complete
        if reset:
            seq, scripts = snapshot()
    with _lock:
        video = dict(_state['video']) if _state['video'] else None
        external = _state['external']
    return {'seq': seq, 'reset': reset, 'scripts': scripts, 'video': video, 'external': external,
            'now': time.time(), 'camera': camera.news(), 'blanked': _state['blanked']}


# ----- Chrome on the projector ------------------------------------------------------------------------------------

CHROME_APP = '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'


def projector_geometry():
    """
    (x, y, width, height) of the projector screen, or None when there is no separate projector screen (Chrome must
    never cover the operator's own screen; OpenLP itself doesn't show its projector there either, unless told to).
    """
    try:
        from openlp.core.common.registry import Registry
        from openlp.core.display.screens import ScreenList
        screens = ScreenList()
        if len(screens) < 2 and not Registry().get('settings').value('core/display on monitor'):
            return None
        display = screens.current
        geometry = display.display_geometry
        return geometry.x(), geometry.y(), geometry.width(), geometry.height()
    except Exception:
        log.exception('Sunday Prep projector: screen size')
        return None


def chrome_command(url, profile_dir, geometry=None):
    args = [CHROME_APP, f'--user-data-dir={profile_dir}', '--no-first-run', '--no-default-browser-check',
            '--disable-session-crashed-bubble', '--noerrdialogs', '--disable-infobars', '--hide-scrollbars',
            '--autoplay-policy=no-user-gesture-required', '--disable-features=Translate,TranslateUI',
            '--disable-background-timer-throttling', '--disable-renderer-backgrounding']
    if geometry:
        x, y, width, height = geometry
        args += [f'--window-position={x},{y}', f'--window-size={width},{height}']
    args += ['--kiosk', url]
    return args


def open_chrome(url, profile_dir):
    """Start a separate Chrome (own profile, never mixed with the Live screen) full screen on the projector."""
    from openlp.core.common.platform import is_macosx
    close_chrome()
    if not is_macosx() or not Path(CHROME_APP).exists():
        return False
    geometry = projector_geometry()
    if geometry is None:
        log.info('Sunday Prep projector: no projector screen, Chrome not opened')
        return False
    Path(profile_dir).mkdir(parents=True, exist_ok=True)
    try:
        _state['chrome'] = subprocess.Popen(chrome_command(url, profile_dir, geometry),
                                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True
    except Exception:
        log.exception('Sunday Prep projector: could not start Chrome')
        return False


def is_mac_without_chrome():
    from openlp.core.common.platform import is_macosx
    return is_macosx() and not Path(CHROME_APP).exists()


def close_chrome():
    process = _state.get('chrome')
    _state['chrome'] = None
    if process is not None and process.poll() is None:
        try:
            process.terminate()
        except Exception:
            pass


def _running_app():
    process = _state.get('chrome')
    if process is None or process.poll() is not None:
        return None
    try:
        from AppKit import NSRunningApplication
        return NSRunningApplication.runningApplicationWithProcessIdentifier_(process.pid)
    except Exception:
        return None


def _hide_chrome_for_external_apps():
    """While Keynote/PowerPoint is showing, tuck the Chrome projector window away (and bring it back afterwards)."""
    want_hidden = bool(_state['enabled'] and _state['external'])
    if want_hidden == _state['hidden_chrome']:
        return
    process = _state.get('chrome')
    if process is None or process.poll() is not None:
        _state['hidden_chrome'] = False
        return
    _state['hidden_chrome'] = want_hidden
    app = _running_app()
    try:
        if app is not None:
            app.hide() if want_hidden else app.unhide()
            return
    except Exception:
        log.exception('Sunday Prep projector: hide/unhide Chrome')
    # No AppKit: ask macOS to hide that one Chrome (may ask once for permission to control System Events)
    visible = 'false' if want_hidden else 'true'
    script = (f'tell application "System Events" to set visible of (first process whose unix id is {process.pid}) '
              f'to {visible}')
    try:
        subprocess.Popen(['osascript', '-e', script], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception:
        log.exception('Sunday Prep projector: osascript')


# ----- switching on and off ---------------------------------------------------------------------------------------

def _hook(cls, name, hook):
    original = getattr(cls, name)
    if getattr(original, '_sunday_prep_projector', False):
        return

    def wrapper(owner, *args, **kwargs):
        if hook in BEFORE:
            _run_hook(hook, owner, None, args, kwargs)
            return original(owner, *args, **kwargs)
        result = original(owner, *args, **kwargs)
        _run_hook(hook, owner, result, args, kwargs)
        return result
    wrapper._sunday_prep_projector = True
    wrapper.__name__ = name
    setattr(cls, name, wrapper)


def _hook_instance(instance, name, hook):
    """OpenLP's debug logging copies public methods onto objects; hook those copies too."""
    if instance is None or name not in getattr(instance, '__dict__', {}):
        return
    bound = instance.__dict__[name]
    if getattr(bound, '_sunday_prep_projector', False):
        return

    def wrapper(*args, **kwargs):
        if hook in BEFORE:
            _run_hook(hook, instance, None, args, kwargs)
            return bound(*args, **kwargs)
        result = bound(*args, **kwargs)
        _run_hook(hook, instance, result, args, kwargs)
        return result
    wrapper._sunday_prep_projector = True
    wrapper.__name__ = name
    setattr(instance, name, wrapper)


def _run_hook(hook, owner, result, args, kwargs):
    try:
        hook(owner, result, *args, **kwargs)
    except Exception:
        log.exception('Sunday Prep projector')


def _before_run_javascript(display, result, script=None, *args, **kwargs):
    if _is_live_display(display):
        record(script)
        match = ACTION.match(script) if isinstance(script, str) else None
        if match and match.group(1) == 'goToSlide':
            camera.slide_shown(by_itself=_turning_by_itself())


def _turning_by_itself():
    """True while OpenLP moves the live item's slides on a timer (an announcement loop)."""
    live = _state['live']
    try:
        return bool(live.play_slides_loop.isChecked() or live.play_slides_once.isChecked())
    except Exception:
        return False


BEFORE = set()
MEDIA_HOOKS = (('load_video', _after_load_video), ('media_play', _after_media_play),
               ('media_pause', _after_media_pause), ('media_stop', _after_media_stop),
               ('media_reset', _after_media_reset), ('media_seek', _after_media_seek),
               ('media_volume', _after_media_volume), ('media_loop', _after_media_loop),
               ('decide_autoplay', _after_decide_autoplay))


BEFORE.update({_before_run_javascript, _before_process_item})


def start_recording():
    """Hook OpenLP's projector as early as possible (plugin load), so the very first picture is caught too."""
    if _state['patched']:
        return True
    try:
        from openlp.core.display.window import DisplayWindow
        from openlp.core.ui.media.mediacontroller import MediaController
        from openlp.core.ui.slidecontroller import SlideController
        _hook(DisplayWindow, '_run_javascript', _before_run_javascript)
        for name, hook in MEDIA_HOOKS:
            _hook(MediaController, name, hook)
        _hook(SlideController, '_process_item', _before_process_item)
    except Exception:
        log.exception('Sunday Prep projector: not available in this OpenLP version')
        return False
    _state['patched'] = True
    return True


def install(live_controller):
    """Main thread, once OpenLP is up."""
    if not start_recording():
        return False
    _state['live'] = live_controller
    try:
        from openlp.core.common.registry import Registry
        media = Registry().get('media_controller')
    except Exception:
        media = None
    _state['media'] = media
    for name, hook in MEDIA_HOOKS:
        _hook_instance(media, name, hook)
    _hook_instance(live_controller, '_process_item', _before_process_item)
    if _state['timer'] is None:
        timer = QtCore.QTimer(QtCore.QCoreApplication.instance())  # owned by the application
        timer.setInterval(250)
        timer.timeout.connect(tick)
        timer.start()
        _state['timer'] = timer
    return True


def set_enabled(enabled):
    _state['enabled'] = bool(enabled)
    if not enabled:
        close_chrome()
        tick()


def is_enabled():
    return _state['enabled']


def projector_size():
    """(width, height) the projector draws at, so a copy can lay the words out exactly the same."""
    try:
        from openlp.core.display.screens import ScreenList
        geometry = ScreenList().current.display_geometry
        if geometry.width() > 0 and geometry.height() > 0:
            return geometry.width(), geometry.height()
    except Exception:
        pass
    return 1920, 1080


def status():
    live = _state['live']
    display = {}
    for key, button in (('blank', 'blank_screen'), ('theme', 'theme_screen'), ('desktop', 'desktop_screen')):
        try:
            display[key] = bool(getattr(live, button).isChecked())
        except Exception:
            display[key] = False
    return {'enabled': _state['enabled'], 'chrome_connected': chrome_alive(), 'in_charge': chrome_in_charge(),
            'external': _state['external'], 'display': display, 'size': list(projector_size())}


# ----- web endpoints (added to the Live screen's blueprint) --------------------------------------------------------

def display_folder():
    from openlp.core.common.applocation import AppLocation
    return AppLocation.get_directory(AppLocation.AppDir) / 'core' / 'display' / 'html'


def is_local_address(address):
    """Only a projector page on this same computer may take over the projector (not a phone or iPad on the network)."""
    return address in ('127.0.0.1', '::1', '::ffff:127.0.0.1')


def add_routes(views, active):
    from flask import abort, jsonify, request, send_file

    @views.route('/projector/poll')
    def projector_poll():
        active()
        try:
            after = int(request.args.get('after', '0'))
        except ValueError:
            after = 0
        if request.args.get('claim') == '1' and is_local_address(request.remote_addr):
            # the Abundant Life Live desktop app draws the projector on this computer: hand it over (OpenLP takes
            # its own window back by itself 3 seconds after the app stops asking)
            _state['enabled'] = True
            camera.note_app()
        return jsonify(poll_answer(after, watching=request.args.get('watch') == '1'))

    @views.route('/projector/status')
    def projector_status():
        active()
        return jsonify(status())

    @views.route('/display/<name>')
    def display_file(name):
        active()
        if name not in DISPLAY_FILES:
            abort(404)
        path = display_folder() / name
        if not path.is_file():
            abort(404)
        return send_file(str(path), max_age=0)

    @views.route('/file')
    def local_file():
        active()
        url = request.args.get('u', '')
        parsed = urlparse(url)
        if parsed.scheme != 'file':
            abort(404)
        path = _url_path(parsed.path)
        if not allowed_file(path) or not Path(path).is_file():
            abort(404)
        return send_file(path, conditional=True, max_age=0)
