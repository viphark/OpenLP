"""
Keep the projector black (not the Mac desktop) when going from one video to the next.

Why: OpenLP plays a live video in its own video window and makes the projector window see-through so the video shows.
Going from one video to the next, the old video window is hidden before the new one appears. For that moment nothing
is behind the see-through projector window, so the desktop (wallpaper, icons) flashes up on the projector.

What this does: puts a plain black window on the projector screen, underneath OpenLP's projector and video windows,
while a video is live. It sits at the bottom of the window stack, so it never covers OpenLP or any other app's
window; it only covers the bare desktop. It is taken away when:
  * the operator chooses "Show Desktop" (the desktop is then shown on purpose),
  * a presentation (Keynote/PowerPoint/PDF) or a song/image goes live (after OpenLP's own fade, so nothing flashes).
Nothing in OpenLP itself is changed; if this is switched off, OpenLP behaves exactly as normal.
"""
import logging
import sys

if 'PySide6' in sys.modules:
    from PySide6 import QtCore, QtGui, QtWidgets
else:
    from PyQt5 import QtCore, QtGui, QtWidgets

log = logging.getLogger(__name__)

_Qt = QtCore.Qt
_WA = getattr(_Qt, 'WidgetAttribute', _Qt)
_WT = getattr(_Qt, 'WindowType', _Qt)

HIDE_DELAY_MS = 1500  # longer than OpenLP's fade from see-through back to slides
_state = {'enabled': True, 'paused': False, 'patched': False, 'force': False, 'window': None, 'timer': None,
          'live': None}


def set_enabled(enabled: bool):
    _state['enabled'] = bool(enabled)
    if not enabled:
        hide(now=True)


def set_paused(paused: bool):
    """Not needed while Chrome draws the projector (its window is black underneath anyway)."""
    _state['paused'] = bool(paused)
    if paused:
        hide(now=True)


def is_shown() -> bool:
    window = _state['window']
    return bool(window is not None and window.isVisible())


def _screen_geometry():
    """Where the projector is: the live projector window's screen, or None if there is no separate projector."""
    live = _state['live']
    displays = list(getattr(live, 'displays', None) or [])
    if not displays:
        return None
    display = displays[0]
    if not _state['force']:
        try:
            from openlp.core.display.screens import ScreenList
            if len(ScreenList()) < 2:
                return None  # one screen only: the "projector" is the operator's own screen, leave it alone
        except Exception:
            return None
    try:
        geometry = display.geometry()
    except Exception:
        return None
    return geometry if geometry.width() > 0 and geometry.height() > 0 else None


def _window():
    window = _state['window']
    if window is None:
        window = QtWidgets.QWidget(None, _WT.FramelessWindowHint | _WT.Tool | _WT.WindowDoesNotAcceptFocus)
        window.setObjectName('sundayPrepVideoBackdrop')
        window.setWindowTitle('Sunday Prep: projector backdrop')
        # Stay visible when OpenLP is not the active app (macOS hides inactive apps' tool windows otherwise)
        window.setAttribute(_WA.WA_MacAlwaysShowToolWindow, True)
        window.setAttribute(_WA.WA_ShowWithoutActivating, True)
        window.setAttribute(_WA.WA_TransparentForMouseEvents, True)
        palette = window.palette()
        role = QtGui.QPalette.ColorRole.Window if hasattr(QtGui.QPalette, 'ColorRole') else QtGui.QPalette.Window
        palette.setColor(role, QtGui.QColor('black'))
        window.setPalette(palette)
        window.setAutoFillBackground(True)
        _state['window'] = window
    return window


def _timer():
    timer = _state['timer']
    if timer is None:
        timer = QtCore.QTimer(QtCore.QCoreApplication.instance())  # owned by the application
        timer.setSingleShot(True)
        timer.timeout.connect(lambda: hide(now=True))
        _state['timer'] = timer
    return timer


def show():
    """Put the black backdrop under the projector (no-op if switched off or there is no separate projector)."""
    if not _state['enabled'] or _state['paused']:
        return False
    if _state['timer'] is not None:
        _state['timer'].stop()
    geometry = _screen_geometry()
    if geometry is None:
        return False
    window = _window()
    window.setGeometry(geometry)
    if not window.isVisible():
        window.show()
    window.lower()  # bottom of the stack: under OpenLP's projector/video windows and every other app's windows
    return True


def hide(now=False):
    """Take the backdrop away, straight away or after OpenLP's fade has finished."""
    window = _state['window']
    if window is None or not window.isVisible():
        return
    if now:
        if _state['timer'] is not None:
            _state['timer'].stop()
        window.hide()
    else:
        _timer().start(HIDE_DELAY_MS)


def _live_item_is_video(live) -> bool:
    item = getattr(live, 'service_item', None)
    try:
        return bool(item is not None and item.is_media())
    except Exception:
        return False


def _user_wants_desktop(live) -> bool:
    from openlp.core.ui import HideMode
    return getattr(live, '_current_hide_mode', None) == HideMode.Screen


# ----- hooks into OpenLP -----------------------------------------------------------------------------------------

def _after_media_play(media, result, controller, *args, **kwargs):
    if result and getattr(controller, 'is_live', False) and \
            not getattr(getattr(controller, 'media_info', None), 'is_background', False) and \
            not _user_wants_desktop(controller):
        show()


def _after_process_item(controller, result, *args, **kwargs):
    if not getattr(controller, 'is_live', False):
        return
    if _live_item_is_video(controller):
        if not _user_wants_desktop(controller):
            show()  # covers the moment the old video is taken down and the new one starts
    elif is_shown():
        hide()  # song, image or presentation: OpenLP takes over the screen again (after its fade)


def _after_set_hide_mode(controller, result, *args, **kwargs):
    if not getattr(controller, 'is_live', False):
        return
    if _user_wants_desktop(controller):
        hide(now=True)  # "Show Desktop" pressed: show it
    elif not is_shown() and _live_item_is_video(controller):
        show()


def _run_hook(hook, owner, result, args, kwargs):
    try:
        hook(owner, result, *args, **kwargs)
    except Exception:
        log.exception('Sunday Prep: video backdrop')


def _hook_class(cls, name, hook):
    original = getattr(cls, name)

    def wrapper(owner, *args, **kwargs):
        result = original(owner, *args, **kwargs)
        _run_hook(hook, owner, result, args, kwargs)
        return result
    wrapper.__name__ = name
    setattr(cls, name, wrapper)


def _hook_instance(instance, name, hook):
    """
    With debug logging on, OpenLP copies some methods onto each object (LogMixin) when it starts, so the object keeps
    calling the original. Hook that copy too.
    """
    if instance is None or name not in getattr(instance, '__dict__', {}):
        return
    bound = instance.__dict__[name]
    if getattr(bound, '_sunday_prep_backdrop', False):
        return

    def wrapper(*args, **kwargs):
        result = bound(*args, **kwargs)
        _run_hook(hook, instance, result, args, kwargs)
        return result
    wrapper._sunday_prep_backdrop = True
    wrapper.__name__ = name
    setattr(instance, name, wrapper)


HOOKS = (('openlp.core.ui.media.mediacontroller', 'MediaController', 'media_play', _after_media_play),
         ('openlp.core.ui.slidecontroller', 'SlideController', '_process_item', _after_process_item),
         ('openlp.core.ui.slidecontroller', 'SlideController', 'set_hide_mode', _after_set_hide_mode))


def install(live_controller, force: bool = False) -> bool:
    """Hook into OpenLP. macOS only, unless ``force`` (tests, which also allow a single screen)."""
    from openlp.core.common.platform import is_macosx
    if not (is_macosx() or force):
        return False
    _state['live'] = live_controller
    _state['force'] = bool(force)
    try:
        classes = [getattr(__import__(module, fromlist=[cls]), cls) for module, cls, _, _ in HOOKS]
        if not all(hasattr(cls, name) for cls, (_, _, name, _) in zip(classes, HOOKS)):
            raise AttributeError
    except Exception:
        log.warning('Sunday Prep: black-between-videos is not available in this OpenLP version')
        return False
    if not _state['patched']:
        for cls, (_, _, name, hook) in zip(classes, HOOKS):
            _hook_class(cls, name, hook)
        _state['patched'] = True
    try:
        from openlp.core.common.registry import Registry
        media = Registry().get('media_controller')
    except Exception:
        media = None
    for (_, _, name, hook) in HOOKS:
        _hook_instance(media if name == 'media_play' else live_controller, name, hook)
    return True
