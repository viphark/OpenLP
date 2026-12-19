"""
OpenLP behind the Abundant Life Live app: while the app is running and asks for it, OpenLP's own window is hidden
(the volunteer only sees the app; the projector is not affected). The app says hello every few seconds; if it stops
(closed, crashed, frozen) OpenLP's window comes back by itself, so nobody is ever left without a way to run the
service.

Everything here runs on OpenLP's main thread.
"""
import logging
import time

log = logging.getLogger(__name__)

TIMEOUT = 12  # seconds without a hello from the app before OpenLP's window comes back

_state = {'last': 0.0, 'hide': False, 'hidden': False, 'timer': None, 'version': '', 'quit_on_last': None}


def _main_window():
    from openlp.core.common.registry import Registry
    return Registry().get('main_window')


def _set_hidden(hidden):
    window = _main_window()
    if window is None or _state['hidden'] == hidden:
        return
    try:
        app = _qt_app()
        if hidden:
            # Qt quits a program when its last visible window closes. With OpenLP's own window hidden, closing any
            # small window (a message, a progress box) would make OpenLP quit: not while it is hidden.
            if app is not None and _state['quit_on_last'] is None:
                _state['quit_on_last'] = app.quitOnLastWindowClosed()
                app.setQuitOnLastWindowClosed(False)
            window.hide()
        else:
            window.show()
            window.raise_()
            if app is not None and _state['quit_on_last'] is not None:
                app.setQuitOnLastWindowClosed(_state['quit_on_last'])
                _state['quit_on_last'] = None
        _state['hidden'] = hidden
    except Exception:
        log.exception('Sunday Prep: could not %s OpenLP\'s window', 'hide' if hidden else 'show')


def _qt_app():
    try:
        from PyQt5 import QtWidgets
    except ImportError:  # pragma: no cover
        from PySide6 import QtWidgets
    return QtWidgets.QApplication.instance()


def _qt():
    try:
        from PyQt5 import QtCore
    except ImportError:  # pragma: no cover
        from PySide6 import QtCore
    return QtCore


def _watch():
    if _state['timer'] is None:
        timer = _qt().QTimer(_qt_app())  # owned by the application, so it is tidied up with it
        timer.setInterval(2000)
        timer.timeout.connect(check)
        timer.start()
        _state['timer'] = timer


def hello(hide_openlp, version=''):
    """The app is running. ``hide_openlp``: keep OpenLP's window out of the way."""
    _state['last'] = time.monotonic()
    _state['hide'] = bool(hide_openlp)
    _state['version'] = str(version or '')[:20]
    _watch()
    _set_hidden(_state['hide'])
    return status()


def goodbye():
    """The app is closing normally: OpenLP's window comes back."""
    _state['last'] = 0.0
    _set_hidden(False)
    return status()


def show_openlp():
    """The volunteer wants OpenLP's own window (e.g. to import a Bible): show it until the app hides it again."""
    _state['hide'] = False
    _set_hidden(False)
    return status()


def check():
    if _state['hidden'] and time.monotonic() - _state['last'] > TIMEOUT:
        log.warning('Sunday Prep: the Abundant Life Live app stopped answering; showing OpenLP again')
        _set_hidden(False)


def stop():
    """OpenLP is closing or the plugin is switched off: OpenLP's window and Qt's normal quitting come back."""
    if _state['timer'] is not None:
        _state['timer'].stop()
    _set_hidden(False)


def status():
    app = _qt_app()
    return {'app': _state['last'] > 0 and time.monotonic() - _state['last'] <= TIMEOUT, 'hidden': _state['hidden'],
            'quit_on_last_window': bool(app.quitOnLastWindowClosed()) if app is not None else None}
