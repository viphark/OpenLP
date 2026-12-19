"""
A looping video goes straight back to its start, with no black in between.

When a video reaches its end, OpenLP 3.1 stops it, which blanks the projector, and then starts it again. That stop
is the black flash before each loop. While the live video is set to loop, this jumps it back to the start a moment
before the end, so it never ends and nothing is stopped or blanked. If it reaches the end all the same (a very short
video, a slow computer), it is started again without OpenLP's blanking stop. A video that isn't looping ends as before.
"""
import logging

log = logging.getLogger(__name__)

LEAD_MS = 600       # how long before the end to go back to the start
RESTART_MS = 250    # after an end anyway: how long before starting again

_state = {'media': None, 'installed': False}


def _qt():
    try:
        from PyQt5 import QtCore
    except ImportError:  # pragma: no cover
        from PySide6 import QtCore
    return QtCore


def _loops(media):
    """True when the live item is a video that should loop (not a song's video background: that loops by itself)."""
    from openlp.core.ui.media import is_looping_playback
    live = media.live_controller
    info = live.media_info
    if info.is_theme_background or info.is_background:
        return False
    if live.controller_type not in media.current_media_players:
        return False
    return bool(is_looping_playback(live))


def _span(live):
    info = live.media_info
    start = int(info.start_time or 0)
    end = int(info.end_time or info.length or 0)
    return start, end


def on_live_tick(media):
    """The live video moved on (VLC's time signal, main thread): near the end of a looping video, back to the start."""
    try:
        live = media.live_controller
        if not live.media_info.is_playing or not _loops(media):
            return
        start, end = _span(live)
        now = int(live.vlc_media_player.get_time() or 0)
        if end - start > 2 * LEAD_MS and now >= end - LEAD_MS:
            media.media_seek(live, start)
    except Exception:
        log.debug('Sunday Prep: seamless loop tick failed', exc_info=True)


def _restart(media):
    try:
        live = media.live_controller
        player = media.current_media_players.get(live.controller_type)
        if player is None:
            return
        player.stop(live)  # the player only: OpenLP's media_stop would blank the projector
        _qt().QTimer.singleShot(RESTART_MS, lambda: media.media_play(live))
    except Exception:
        log.exception('Sunday Prep: looping video could not be restarted')
        media.live_media_stopped()


def on_live_end(media):
    """The live video reached its end (VLC's signal, main thread)."""
    try:
        if _loops(media):
            log.debug('Sunday Prep: looping video reached its end; starting it again without blanking')
            _qt().QTimer.singleShot(0, lambda: _restart(media))
            return
    except Exception:
        log.exception('Sunday Prep: seamless loop check failed')
    media.live_media_stopped()  # OpenLP's own handling: stop, and loop the old way if needed


def install():
    """Main thread, once OpenLP's media controller is set up. Safe to call more than once."""
    if _state['installed']:
        return True
    try:
        from openlp.core.common.registry import Registry
        media = Registry().get('media_controller')
        end_signal = media.vlc_live_media_stop
        tick_signal = media.vlc_live_media_tick
    except Exception:
        log.debug('Sunday Prep: no media controller for seamless loops', exc_info=True)
        return False
    try:
        end_signal.disconnect()  # OpenLP's live_media_stopped, which blanks before looping
    except TypeError:
        pass  # nothing connected yet
    end_signal.connect(lambda: on_live_end(media))
    tick_signal.connect(lambda: on_live_tick(media))
    _state.update(media=media, installed=True)
    log.info('Sunday Prep: looping videos start over without a black flash')
    return True
