"""
Keep OpenLP in the background while a loop is playing.

Why: OpenLP "raises" its projector window after every slide change (DisplayWindow._run_javascript ends with
``self.raise_()``, in 3.1.x and the development version). On a Mac, raising a window brings the whole app to the
front, so a looping announcement pulls OpenLP in front of whatever you are doing every few seconds.

What this does: while a loop moves to the next slide by itself, that one raise is skipped. The same goes for a few
seconds after Abundant Life Live (or any remote: phone, iPad, stage screen) changes the slide, starts the pre-roll or
blanks the screen, so clicking in Abundant Life Live keeps you in Abundant Life Live. The projector window is already
"always on top", so the slides keep showing. Anything you do in OpenLP's own window is untouched.

It changes OpenLP's behaviour from the outside, so it is switchable (Tools > Sunday Prep) and installs only if the
parts of OpenLP it relies on are where it expects; otherwise it does nothing.
"""
import logging
import time

log = logging.getLogger(__name__)

_state = {'enabled': True, 'auto_advancing': False, 'installed': False, 'skipped': 0, 'allowed': 0,
          'quiet_until': 0.0}
QUIET_SECONDS = 3


def quiet_for(seconds=QUIET_SECONDS):
    """Don't bring OpenLP to the front for the next few seconds (a remote is changing what is shown)."""
    _state['quiet_until'] = max(_state['quiet_until'], time.monotonic() + seconds)


def _quiet():
    return _state['auto_advancing'] or time.monotonic() < _state['quiet_until']


def set_enabled(enabled: bool):
    _state['enabled'] = bool(enabled)


def is_installed() -> bool:
    return _state['installed']


def install(live_controller) -> bool:
    """Install once. Returns True if active, False if this OpenLP version doesn't look as expected."""
    if _state['installed']:
        return True
    try:
        from openlp.core.display.window import DisplayWindow
        original_raise = DisplayWindow.raise_
        # The loop timer calls this through the instance (SlideController.timerEvent), so wrapping it on the
        # live controller instance catches exactly the "next slide" moves (loop ticks and the Next key).
        original_next = live_controller.on_slide_selected_next
        if not callable(original_raise) or not callable(original_next):
            return False
    except Exception:
        log.exception('Sunday Prep: could not install background loops')
        return False

    def raise_unless_looping(window, *args, **kwargs):
        if _state['enabled'] and _quiet():
            _state['skipped'] += 1
            return None
        _state['allowed'] += 1
        return original_raise(window, *args, **kwargs)

    def next_slide(*args, **kwargs):
        timer_running = bool(getattr(live_controller, 'timer_id', 0))
        _state['auto_advancing'] = timer_running
        try:
            return original_next(*args, **kwargs)
        finally:
            _state['auto_advancing'] = False

    DisplayWindow.raise_ = raise_unless_looping
    original_show = getattr(DisplayWindow, 'show_display', None)
    if callable(original_show):
        def show_display(window, *args, **kwargs):
            # showing the projector again (after a blank) must not bring OpenLP to the front either
            if _state['enabled'] and _quiet():
                try:
                    from PyQt5 import QtCore
                except ImportError:  # PySide6 builds
                    from PySide6 import QtCore
                window.setAttribute(QtCore.Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
            return original_show(window, *args, **kwargs)
        DisplayWindow.show_display = show_display
    live_controller.on_slide_selected_next = next_slide
    _state['installed'] = True
    log.info('Sunday Prep: loops and remotes will no longer bring OpenLP to the front')
    return True
