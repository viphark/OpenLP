"""
The Abundant Life Live screen: a web page served by OpenLP's own web server, opened in Google Chrome.

OpenLP already has a remote-control web server (Settings > Remote, normally port 4316) and pushes live changes over a
websocket (normally port 4317). The Live screen uses those for next/previous, blanking, searching and so on. This module
adds the few things OpenLP's API is missing, under /api/sunday-prep/:

    GET  /status            church name, ports, loop timing, service file name
    GET  /service           every service item with its type, slide count and a small thumbnail
    GET  /item/<id>         one service item with all its slides (text or thumbnails)
    POST /go                {"id": item id, "slide": n}   make an item live at a given slide
    POST /add               {"plugin": "songs", "id": ..., "where": "next" | "end"}   add a search result to the service

and puts the screen's files in OpenLP's "stages" folder, so it is served at  http://<mac>:4316/stage/abundant-life/
Requests that change anything need OpenLP's remote login if that is switched on (same as OpenLP's own remote).
"""
import logging
import shutil
import sys
import uuid
from pathlib import Path

if 'PySide6' in sys.modules:
    from PySide6 import QtCore
    Signal = QtCore.Signal
else:
    from PyQt5 import QtCore
    Signal = QtCore.pyqtSignal

log = logging.getLogger(__name__)

STAGE_NAME = 'abundant-life'
URL_PREFIX = '/api/sunday-prep'
FILES = Path(__file__).resolve().parent.parent / 'live'
ADDABLE = ('songs', 'bibles', 'media', 'presentations', 'images', 'custom')

_state = {'registered': False, 'bridge': None, 'status': None, 'active': lambda: True}


# ----- things that must happen on OpenLP's main (Qt) thread ------------------------------------------------------

class _Bridge(QtCore.QObject):
    """Web requests arrive on the web server's thread; these signals hand the work to OpenLP's main thread."""
    go = Signal(str, int)
    add = Signal(str, str, str)

    def __init__(self):
        super().__init__()
        self.go.connect(self.on_go)
        self.add.connect(self.on_add)

    def on_go(self, item_id, slide):
        try:
            go_live(item_id, slide)
        except Exception:
            log.exception('Sunday Prep Live: could not go live')

    def on_add(self, plugin_name, item_id, where):
        try:
            add_to_service(plugin_name, item_id, where)
        except Exception:
            log.exception('Sunday Prep Live: could not add to the service')


def _registry():
    from openlp.core.common.registry import Registry
    return Registry()


def _find(item_id):
    """(index, service_item) for a service item id, or (-1, None)."""
    for index, entry in enumerate(_registry().get('service_manager').service_items):
        if str(entry['service_item'].unique_identifier) == str(item_id):
            return index, entry['service_item']
    return -1, None


def _live_index():
    live = _registry().get('live_controller').service_item
    if live is None:
        return -1
    return _find(live.unique_identifier)[0]


def go_live(item_id, slide=0):
    """Make a service item live at a slide (main thread)."""
    registry = _registry()
    live_controller = registry.get('live_controller')
    current = live_controller.service_item
    slide = max(0, int(slide))
    if current is not None and str(current.unique_identifier) == str(item_id):
        live_controller.slidecontroller_live_set.emit([slide])  # already live: just change slide
        return True
    index, _ = _find(item_id)
    if index < 0:
        return False
    service_manager = registry.get('service_manager')
    service_manager.service_manager_list.setCurrentItem(service_manager.service_manager_list.topLevelItem(index))
    service_manager.make_live(row=slide)
    return True


def add_to_service(plugin_name, item_id, where='next'):
    """Add a search result to the service, just after the live item ('next') or at the end (main thread)."""
    plugin = _registry().get('plugin_manager').get_plugin_by_name(plugin_name)
    if plugin is None or not plugin.is_active() or plugin.media_item is None:
        return False
    media_item = plugin.media_item
    if plugin_name == 'songs':
        try:
            item_id = int(item_id)
        except (TypeError, ValueError):
            return False
    item = media_item.create_item_from_id(item_id)
    position = -1
    if where == 'next':
        live = _live_index()
        position = live + 1 if live >= 0 else -1
    media_item.add_to_service(item, remote=True, position=position)
    return True


# ----- describing service items ----------------------------------------------------------------------------------

def item_kind(service_item):
    name = str(service_item.name)
    try:
        if service_item.is_media():
            return 'video'
        if service_item.is_text():
            return {'songs': 'song', 'bibles': 'bible', 'custom': 'custom'}.get(name, 'text')
        if service_item.is_image():
            return 'images'
        if service_item.is_command():
            return 'presentation'
    except Exception:
        pass
    return 'other'


def _first_slide(service_item):
    try:
        slides = service_item.to_dict(True, 0)['slides']
        return slides[0] if slides else {}
    except Exception:
        return {}


def describe_service():
    registry = _registry()
    live = registry.get('live_controller').service_item
    live_id = str(live.unique_identifier) if live is not None else None
    items = []
    for entry in registry.get('service_manager').service_items:
        service_item = entry['service_item']
        first = _first_slide(service_item)
        try:
            count = len(service_item.get_frames())
        except Exception:
            count = 0
        try:
            loops = bool(service_item.is_capable(_capability('CanLoop')) and service_item.timed_slide_interval)
        except Exception:
            loops = False
        items.append({
            'id': str(service_item.unique_identifier),
            'title': str(service_item.get_display_title()),
            'plugin': str(service_item.name),
            'kind': item_kind(service_item),
            'slides': count,
            'loops': loops,
            'loop_seconds': getattr(service_item, 'timed_slide_interval', 0) or 0,
            'notes': str(service_item.notes or ''),
            'live': str(service_item.unique_identifier) == live_id,
            'thumb': first.get('img'),
            'first_text': first.get('text') if not first.get('img') else None,
            'valid': bool(service_item.is_valid),
        })
    return items


def describe_item(item_id):
    index, service_item = _find(item_id)
    if service_item is None:
        return None
    data = service_item.to_dict()
    data['id'] = str(service_item.unique_identifier)
    data['index'] = index
    data['kind'] = item_kind(service_item)
    data['title'] = str(service_item.get_display_title())
    live_controller = _registry().get('live_controller')
    live = live_controller.service_item
    data['live'] = live is not None and str(live.unique_identifier) == data['id']
    data['live_slide'] = live_controller.selected_row if data['live'] else None
    data['loop_seconds'] = getattr(service_item, 'timed_slide_interval', 0) or 0
    return data


def _capability(name):
    from openlp.core.lib.serviceitem import ItemCapabilities
    return getattr(ItemCapabilities, name)


# ----- the web endpoints -----------------------------------------------------------------------------------------

def _blueprint():
    from flask import Blueprint, Response, abort, jsonify, request
    from openlp.core.api.lib import login_required

    views = Blueprint('sunday-prep-live', __name__)

    def active():
        if not _state['active']():
            abort(404)

    @views.route('/status')
    def status():
        active()
        settings = _registry().get('settings_thread')
        data = {'church': 'Abundant Life', 'stage': STAGE_NAME,
                'api_port': settings.value('api/port'), 'ws_port': settings.value('api/websocket port'),
                'login_required': bool(settings.value('api/authentication enabled'))}
        if _state['status'] is not None:
            try:
                data.update(_state['status']())
            except Exception:
                log.exception('Sunday Prep Live: status')
        return jsonify(data)

    @views.route('/service')
    def service():
        active()
        return jsonify(describe_service())

    @views.route('/item/<item_id>')
    def item(item_id):
        active()
        data = describe_item(item_id)
        if data is None:
            abort(404)
        from openlp.core.common.json import OpenLPJSONEncoder
        import json
        return Response(json.dumps(data, cls=OpenLPJSONEncoder), mimetype='application/json')

    @views.route('/go', methods=['POST'])
    @login_required
    def go():
        active()
        data = request.get_json(silent=True) or {}
        item_id = str(data.get('id', ''))
        try:
            uuid.UUID(item_id)
            slide = int(data.get('slide', 0))
        except (ValueError, TypeError):
            abort(400)
        _state['bridge'].go.emit(item_id, slide)
        return '', 204

    @views.route('/add', methods=['POST'])
    @login_required
    def add():
        active()
        data = request.get_json(silent=True) or {}
        plugin = str(data.get('plugin', ''))
        where = str(data.get('where', 'next'))
        if plugin not in ADDABLE or where not in ('next', 'end') or data.get('id') in (None, ''):
            abort(400)
        _state['bridge'].add.emit(plugin, str(data['id']), where)
        return '', 204

    from . import projector
    projector.add_routes(views, active)
    return views


def stage_folder():
    from openlp.core.common.applocation import AppLocation
    return AppLocation.get_section_data_path('stages') / STAGE_NAME


def deploy_files():
    """Copy the screen's files into OpenLP's stages folder (only what changed)."""
    target = stage_folder()
    target.mkdir(parents=True, exist_ok=True)
    copied = 0
    for source in FILES.iterdir():
        if not source.is_file():
            continue
        destination = target / source.name
        if not destination.exists() or destination.read_bytes() != source.read_bytes():
            shutil.copyfile(source, destination)
            copied += 1
    return copied


def url(host='localhost', page=''):
    port = _registry().get('settings').value('api/port')
    return f'http://{host}:{port}/stage/{STAGE_NAME}/{page}'


def register_routes():
    """Add the endpoints to OpenLP's web server. Must happen before the server answers its first request."""
    if _state['registered']:
        return True
    try:
        from openlp.core.api import app  # OpenLP's Flask app (its register_blueprint helper drops the prefix)
        app.register_blueprint(_blueprint(), url_prefix=URL_PREFIX)
    except Exception:
        log.exception('Sunday Prep Live: could not add to OpenLP\'s web server')
        return False
    _state['registered'] = True
    return True


def install(is_active=None, status=None):
    """Set up the Live screen: web endpoints, main-thread bridge and screen files. Call on the main thread."""
    if is_active is not None:
        _state['active'] = is_active
    if status is not None:
        _state['status'] = status
    if _state['bridge'] is None:
        _state['bridge'] = _Bridge()
    ok = register_routes()
    try:
        deploy_files()
    except Exception:
        log.exception('Sunday Prep Live: could not copy the Live screen files')
        return False
    return ok


def open_in_chrome(host='localhost', page=''):
    """Open the Live screen (or another page) in its own Google Chrome window (Mac), or the default browser."""
    import subprocess
    from openlp.core.common.platform import is_macosx
    address = url(host, page)
    if is_macosx():
        try:
            done = subprocess.run(['open', '-na', 'Google Chrome', '--args', f'--app={address}'],
                                  capture_output=True, timeout=15)
            if done.returncode == 0:
                return 'chrome'
            log.warning('Sunday Prep Live: Google Chrome did not open (%s)', done.stderr.decode(errors='replace'))
        except Exception:
            log.exception('Sunday Prep Live: could not start Google Chrome')
    if 'PySide6' in sys.modules:
        from PySide6 import QtGui
    else:
        from PyQt5 import QtGui
    QtGui.QDesktopServices.openUrl(QtCore.QUrl(address))
    return 'browser'
