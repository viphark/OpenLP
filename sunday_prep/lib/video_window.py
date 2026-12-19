"""
Keep the live video on the projector when you click into another app (macOS).

Why: OpenLP plays live video in its own small "tool" window (VlcPlayer.setup in core/ui/media/vlcplayer.py). macOS
hides an app's tool windows whenever that app is not the active one, so clicking anywhere outside OpenLP makes the
video vanish from the projector. OpenLP already exempts its projector window from this
(WA_MacAlwaysShowToolWindow in core/display/window.py) but not the video window.

What this does: gives the live video window the same exemption. The setting only takes effect when the window is
created, so the window is re-created and VLC is re-attached to it (exactly what OpenLP itself does at start-up). It is
only done while no video is playing, and later video windows (e.g. after a screen change) get it straight away.
"""
import logging
import sys

if 'PySide6' in sys.modules:
    from PySide6 import QtCore
else:
    from PyQt5 import QtCore

log = logging.getLogger(__name__)

_ATTRIBUTE = (QtCore.Qt.WidgetAttribute.WA_MacAlwaysShowToolWindow if hasattr(QtCore.Qt, 'WidgetAttribute')
              else QtCore.Qt.WA_MacAlwaysShowToolWindow)
_state = {'enabled': True, 'patched': False}


def set_enabled(enabled: bool):
    _state['enabled'] = bool(enabled)


def _is_playing(controller) -> bool:
    player = getattr(controller, 'vlc_media_player', None)
    try:
        return bool(player and player.is_playing())
    except Exception:
        return False


def fix_controller(controller, player=None) -> bool:
    """Give ``controller``'s live video window the always-show setting. Returns True if it was (already) applied."""
    widget = getattr(controller, 'vlc_widget', None)
    if not _state['enabled'] or widget is None or not getattr(controller, 'is_live', False):
        return False
    if widget.testAttribute(_ATTRIBUTE):
        return True
    if _is_playing(controller):
        return False  # don't interrupt a video; tried again later
    widget.setAttribute(_ATTRIBUTE, True)
    visible = widget.isVisible()
    widget.setWindowFlags(widget.windowFlags())  # re-create the window so macOS picks the setting up
    if visible:
        widget.show()
    if player is None:
        from openlp.core.common.registry import Registry
        media = Registry().get('media_controller')
        player = (getattr(media, 'vlc_playerpl', None) or getattr(media, 'vlc_player', None)) if media else None
    if player is not None and getattr(controller, 'vlc_media_player', None) is not None:
        player.add_display(controller)  # VLC was drawing into the old window; point it at the new one
    log.info('Sunday Prep: live video window now stays visible when OpenLP is not the active app')
    return True


def _wrap_setup(cls):
    original_setup = cls.setup

    def setup(player, controller, display, *args, **kwargs):
        result = original_setup(player, controller, display, *args, **kwargs)
        try:
            fix_controller(controller, player)
        except Exception:
            log.exception('Sunday Prep: could not update the new video window')
        return result
    cls.setup = setup


def install(live_controller, force: bool = False) -> bool:
    """
    Apply to the existing live video window and to any created later. macOS only, unless ``force`` (tests).
    """
    from openlp.core.common.platform import is_macosx
    if not (is_macosx() or force):
        return False
    if not _state['patched']:
        patched = 0
        # OpenLP sets up two VLC players on the live panel; the second replaces the first one's window.
        for module, name in (('openlp.core.ui.media.vlcplayer', 'VlcPlayer'),
                             ('openlp.core.ui.media.vlcplayerpl', 'VlcPlayerPL')):
            try:
                cls = getattr(__import__(module, fromlist=[name]), name)
            except Exception:
                continue
            _wrap_setup(cls)
            patched += 1
        if not patched:
            log.warning('Sunday Prep: video window fix not available in this OpenLP version')
            return False
        _state['patched'] = True
    try:
        return fix_controller(live_controller)
    except Exception:
        log.exception('Sunday Prep: could not update the video window')
        return False
