"""
Keep OpenLP 3.1 on the Mac from crashing when it (re)loads a screen.

When one of OpenLP's screens finishes loading (at start-up, or when a projector, TV or dock display connects or
drops out), OpenLP waits for the page inside the "page finished loading" signal by spinning the event loop by hand.
If two screens load at once, or macOS switches the active app during that wait (clicking another window, a dialog
closing, the Abundant Life Live app coming forward), Qt on macOS can crash inside its own window code. The church
iMac's crash reports show exactly that: two screens loading, then an "app became active" event, then the crash.

This replaces that one wait with a timer: OpenLP's start-up steps for the screen run the same, in the same order,
a moment later, from the normal event loop instead of a nested one. Only on the Mac (where the crash happens),
unless SUNDAY_PREP_DISPLAY_GUARD=1 (used by the tests on Linux).
"""
import logging
import os
import sys
import time

if 'PySide6' in sys.modules:
    from PySide6 import QtCore
else:
    from PyQt5 import QtCore

log = logging.getLogger(__name__)
TIMEOUT = 10  # seconds, as OpenLP's own wait
_state = {'installed': False}


def needed():
    flag = os.environ.get('SUNDAY_PREP_DISPLAY_GUARD')
    if flag in ('0', '1'):
        return flag == '1'
    return sys.platform == 'darwin'


def _finish(window, deadline):
    """OpenLP's after_loaded, from "if self.scale != 1" on, once the page says it is ready."""
    try:
        ready = window._is_initialised
    except RuntimeError:
        return  # the screen was closed meanwhile
    if not ready and time.monotonic() < deadline:
        QtCore.QTimer.singleShot(20, lambda: _finish(window, deadline))
        return
    if not ready:
        log.error('Sunday Prep: a screen did not finish loading in %s seconds', TIMEOUT)
    try:
        if window.scale != 1:
            window.set_scale(window.scale)
        if window._can_show_startup_screen:
            window.set_startup_screen()
        if window.after_loaded_callback:
            window.after_loaded_callback()
    except RuntimeError:
        pass  # closed meanwhile
    except Exception:
        log.exception('Sunday Prep: finishing a screen after it loaded')


def install():
    """Patch DisplayWindow.after_loaded once. Screens made from then on use it. False if not patched."""
    if _state['installed']:
        return True
    if not needed():
        return False
    try:
        from openlp.core.display.window import DisplayWindow
    except Exception:
        log.debug('Sunday Prep: no DisplayWindow to guard', exc_info=True)
        return False
    original = DisplayWindow.after_loaded
    if getattr(original, '_sunday_prep', False):
        _state['installed'] = True
        return True
    # only the after_loaded this was written for (OpenLP 3.1): the steps it calls must all be there
    if not all(hasattr(DisplayWindow, name) for name in ('run_in_display', 'set_scale', 'set_startup_screen')):
        log.info('Sunday Prep: this OpenLP\'s screens are different; screen guard not installed')
        return False

    def after_loaded(self, *args):
        try:
            settings = self.settings
            self.run_in_display('init', {
                'isDisplay': self.is_display,
                'doItemTransitions': settings.value('themes/item transitions'),
                'slideNumbersInFooter': settings.value('advanced/slide numbers in footer'),
                'hideMouse': bool(settings.value('advanced/hide mouse') and self.is_display),
                'displayTitle': self.window_title,
            })
        except AttributeError:
            # something this OpenLP does differently: its own way, as before
            return original(self, *args)
        _finish(self, time.monotonic() + TIMEOUT)

    after_loaded._sunday_prep = True
    after_loaded._original = original
    DisplayWindow.after_loaded = after_loaded
    _state['installed'] = True
    log.info('Sunday Prep: screen guard installed (no nested wait when a screen loads)')
    return True
