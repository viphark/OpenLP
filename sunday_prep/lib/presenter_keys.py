"""
Presenter remote support: make the remote's buttons change slides instead of service items.

Presenter remotes send Right/Left arrow (some send Page Down/Page Up). In OpenLP those keys mean "next/previous
service item" (Right/Left) or "move the service item up/down" (Page Up/Down), and the slide keys (Down/Up) only work
while the Live panel has the keyboard focus. While OpenLP is the active app, this sends those keys to the Live
panel's next/previous slide instead, whichever part of OpenLP has the focus. For a presentation that is live
(PowerPoint, Keynote, PDF), next/previous slide moves the presentation.

Not touched: typing in text boxes, dialogs, menus, and key combinations (e.g. with Cmd or Shift).
"""
import logging
import sys

if 'PySide6' in sys.modules:
    from PySide6 import QtCore, QtWidgets
else:
    from PyQt5 import QtCore, QtWidgets

log = logging.getLogger(__name__)

_KEY = QtCore.Qt.Key if hasattr(QtCore.Qt, 'Key') else QtCore.Qt
NEXT_KEYS = {int(_KEY.Key_Right), int(_KEY.Key_PageDown)}
PREVIOUS_KEYS = {int(_KEY.Key_Left), int(_KEY.Key_PageUp)}
_EVENT = QtCore.QEvent.Type if hasattr(QtCore.QEvent, 'Type') else QtCore.QEvent
_TEXT_INPUTS = (QtWidgets.QLineEdit, QtWidgets.QTextEdit, QtWidgets.QPlainTextEdit, QtWidgets.QAbstractSpinBox)


def _modifiers(event) -> int:
    """Modifier keys held, ignoring the 'keypad' flag (arrow keys report it on some keyboards)."""
    mods = event.modifiers()
    keypad = QtCore.Qt.KeyboardModifier.KeypadModifier if hasattr(QtCore.Qt, 'KeyboardModifier') \
        else QtCore.Qt.KeypadModifier
    try:
        return int(mods) & ~int(keypad)
    except TypeError:
        return mods.value & ~keypad.value


class PresenterKeys(QtCore.QObject):
    def __init__(self, live_controller, is_enabled):
        super().__init__()
        self.live = live_controller
        self.is_enabled = is_enabled
        self.moves = 0  # for tests

    def _applies(self, event) -> bool:
        if not self.is_enabled():
            return False
        if event.key() not in NEXT_KEYS | PREVIOUS_KEYS or _modifiers(event):
            return False
        app = QtWidgets.QApplication
        if app.activeModalWidget() is not None or app.activePopupWidget() is not None:
            return False
        focus = app.focusWidget()
        if isinstance(focus, _TEXT_INPUTS):
            return False
        if isinstance(focus, QtWidgets.QComboBox) and focus.isEditable():
            return False
        return getattr(self.live, 'service_item', None) is not None

    def eventFilter(self, obj, event):
        try:
            kind = event.type()
            if kind == _EVENT.ShortcutOverride:
                # Claim the key before OpenLP's own Left/Right/Page shortcuts can use it
                if self._applies(event):
                    event.accept()
                    return True
            elif kind == _EVENT.KeyPress and self._applies(event):
                if not event.isAutoRepeat():
                    if event.key() in NEXT_KEYS:
                        self.live.on_slide_selected_next()
                    else:
                        self.live.on_slide_selected_previous()
                    self.moves += 1
                return True
        except Exception:
            log.exception('Sunday Prep: presenter key handling failed')
        return False


_installed = {}


def install(live_controller, is_enabled) -> PresenterKeys:
    """Install once on the whole application. ``is_enabled()`` is checked on every key press."""
    if 'filter' not in _installed:
        keys = PresenterKeys(live_controller, is_enabled)
        QtWidgets.QApplication.instance().installEventFilter(keys)
        _installed['filter'] = keys
    return _installed['filter']
