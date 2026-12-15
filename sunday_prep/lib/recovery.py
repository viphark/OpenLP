"""
Getting the service back after OpenLP crashes (or the Mac restarts) in the middle of a service.

While OpenLP runs, Sunday Prep keeps a light copy of the open service (the same "lite" service file OpenLP can save:
the items, with links to their files) and which item and slide are on the screen. A "running" mark is left while
OpenLP is open and removed when it closes normally. If OpenLP starts and finds the mark (so it didn't close
normally) and the copy is recent, the Live screen offers to put the service back, and the slide back on screen.

Nothing here touches the church's own service files. Everything runs on OpenLP's main thread.
"""
import json
import logging
import time
import zipfile
from pathlib import Path

log = logging.getLogger(__name__)

OFFER_HOURS = 6          # a copy older than this is from another day: don't offer it
SAVE_DELAY_MS = 3000     # wait for a burst of changes to settle before saving
POSITION_EVERY_MS = 5000

_state = {'folder': None, 'offer': None, 'manager': None, 'live': None, 'timer': None, 'tick': None,
          'last_position': None, 'service_dirty': True}


def folder():
    if _state['folder'] is None:
        from openlp.core.common.applocation import AppLocation
        _state['folder'] = AppLocation.get_directory(AppLocation.DataDir) / 'sunday_prep' / 'recovery'
    return Path(_state['folder'])


def _paths():
    base = folder()
    return base / 'running', base / 'service.osz', base / 'state.json'


def read_offer(now=None, base=None):
    """What can be restored after a crash, or None. Pure enough to test with a folder."""
    if base is not None:
        _state['folder'] = Path(base)
    running, service, state_file = _paths()
    if not running.exists() or not service.exists() or not state_file.exists():
        return None
    try:
        state = json.loads(state_file.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None
    saved = float(state.get('saved_at') or 0)
    if not state.get('items') or (now or time.time()) - saved > OFFER_HOURS * 3600:
        return None
    return {'saved_at': saved, 'items': int(state['items']), 'live_title': state.get('live_title') or '',
            'live_index': state.get('live_index'), 'live_slide': int(state.get('live_slide') or 0),
            'service_file': state.get('service_file') or ''}


# ----- keeping the copy -------------------------------------------------------------------------------------------

def _qt():
    try:
        from PyQt5 import QtCore
    except ImportError:  # pragma: no cover
        from PySide6 import QtCore
    return QtCore


def start(service_manager, live_controller):
    """Call once when the plugin starts: note any crash, then keep the copy up to date."""
    _state['manager'], _state['live'] = service_manager, live_controller
    running, service, _ = _paths()
    _state['offer'] = read_offer()
    if _state['offer'] is not None:
        # keep the crashed service aside: the service OpenLP opens now will be saved over the copy
        try:
            (folder() / 'crashed.osz').write_bytes(service.read_bytes())
        except OSError:
            log.exception('Sunday Prep recovery: could not keep the crashed copy')
            _state['offer'] = None
    try:
        running.parent.mkdir(parents=True, exist_ok=True)
        running.write_text(str(time.time()), encoding='utf-8')
    except OSError:
        log.exception('Sunday Prep recovery: could not write the running mark')
    QtCore = _qt()
    app = QtCore.QCoreApplication.instance()
    timer = QtCore.QTimer(app)  # owned by the application, so it is tidied up with it
    timer.setSingleShot(True)
    timer.setInterval(SAVE_DELAY_MS)
    timer.timeout.connect(save_now)
    _state['timer'] = timer
    tick = QtCore.QTimer(app)
    tick.setInterval(POSITION_EVERY_MS)
    tick.timeout.connect(save_position)
    tick.start()
    _state['tick'] = tick
    try:
        service_manager.servicemanager_changed.connect(service_changed)
    except Exception:
        log.exception('Sunday Prep recovery: could not follow service changes')


def stop():
    """OpenLP is closing normally (or the plugin is switched off): nothing to recover next time."""
    for key in ('timer', 'tick'):
        if _state[key] is not None:
            _state[key].stop()
    running, _, _ = _paths()
    try:
        running.unlink()
    except OSError:
        pass


def service_changed():
    _state['service_dirty'] = True
    if _state['timer'] is not None:
        _state['timer'].start()


def _position():
    manager, live = _state['manager'], _state['live']
    item = getattr(live, 'service_item', None)
    index = None
    if item is not None:
        for i, entry in enumerate(manager.service_items):
            if entry['service_item'].unique_identifier == item.unique_identifier:
                index = i
                break
    return {'live_index': index, 'live_slide': int(getattr(live, 'selected_row', 0) or 0) if index is not None else 0,
            'live_title': str(item.get_display_title()) if index is not None else ''}


def _write_state(position):
    manager = _state['manager']
    _, _, state_file = _paths()
    try:
        file_name = manager.file_name()
    except Exception:
        file_name = None
    state = dict(position, saved_at=time.time(), items=len(manager.service_items),
                 service_file=str(file_name) if file_name else '')
    tmp = state_file.with_suffix('.tmp')
    tmp.write_text(json.dumps(state), encoding='utf-8')
    tmp.replace(state_file)


def save_now():
    """Write the light copy of the service (items with links to their files) and where we are."""
    manager = _state['manager']
    if manager is None:
        return False
    _, service, _ = _paths()
    try:
        if _state['service_dirty']:
            content = [{'openlp_core': {'lite-service': True, 'service-theme': getattr(manager, 'service_theme', ''),
                                        'openlp-servicefile-version': 3}}]
            for entry in manager.service_items:
                content.append({'serviceitem': entry['service_item'].get_service_repr(True)})
            from openlp.core.common.json import OpenLPJSONEncoder
            service.parent.mkdir(parents=True, exist_ok=True)
            tmp = service.with_suffix('.saving')
            with zipfile.ZipFile(str(tmp), 'w', zipfile.ZIP_DEFLATED) as zip_file:
                zip_file.writestr('service_data.osj', json.dumps(content, cls=OpenLPJSONEncoder))
            tmp.replace(service)
            _state['service_dirty'] = False
        position = _position()
        _write_state(position)
        _state['last_position'] = position
        return True
    except Exception:
        log.exception('Sunday Prep recovery: could not save the copy')
        return False


def save_position():
    """Every few seconds: if the slide on screen moved, note it (cheap); save the service if it changed."""
    if _state['manager'] is None:
        return
    if _state['service_dirty']:
        save_now()
        return
    position = _position()
    if position != _state['last_position']:
        try:
            _write_state(position)
            _state['last_position'] = position
        except Exception:
            log.debug('Sunday Prep recovery: position not saved', exc_info=True)


# ----- putting it back ----------------------------------------------------------------------------------------------

def offer():
    return _state['offer']


def dismiss():
    _state['offer'] = None


def restore(go_live=True):
    """Open the copy as the service (keeping its real file name for Save), and put the slide back on screen."""
    from .live_api import go_live as show
    found = _state['offer']
    if found is None:
        return {'restored': False}
    manager = _state['manager']
    copy = folder() / 'restoring.osz'
    copy.write_bytes((folder() / 'crashed.osz').read_bytes())
    # (OpenLP's load_file returns False when it can't read the file, and nothing in particular when it can)
    if manager.load_file(copy) is False or not manager.service_items:
        return {'restored': False}
    manager._save_lite = False  # the church's own Save keeps working as before (with the files inside)
    original = found.get('service_file')
    try:
        if original and Path(original).exists():
            manager.set_file_name(Path(original))
        manager.set_modified(True)
    except Exception:
        log.debug('Sunday Prep recovery: file name not restored', exc_info=True)
    _state['offer'] = None
    shown = None
    index = found.get('live_index')
    if go_live and index is not None and 0 <= index < len(manager.service_items):
        item_id = str(manager.service_items[index]['service_item'].unique_identifier)
        show(item_id, found.get('live_slide', 0))
        shown = found.get('live_title')
    service_changed()
    return {'restored': True, 'shown': shown, 'items': len(manager.service_items)}
