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

_state = {'registered': False, 'bridge': None, 'status': None, 'active': lambda: True, 'claude_key': lambda: ''}


# ----- things that must happen on OpenLP's main (Qt) thread ------------------------------------------------------

class _Bridge(QtCore.QObject):
    """Web requests arrive on the web server's thread; these signals hand the work to OpenLP's main thread."""
    go = Signal(str, int)
    add = Signal(str, str, str)
    run = Signal(object)  # a job {'fn': ...}; the web thread waits for it (see on_main)

    def __init__(self):
        super().__init__()
        self.go.connect(self.on_go)
        self.add.connect(self.on_add)
        blocking = getattr(QtCore.Qt, 'ConnectionType', QtCore.Qt).BlockingQueuedConnection
        self.run.connect(self.on_run, blocking)

    def on_run(self, job):
        try:
            job['result'] = job['fn']()
        except Exception as error:
            job['error'] = error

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


def on_main(fn):
    """Run fn on OpenLP's main thread and return its result (call from the web server's thread)."""
    if QtCore.QThread.currentThread() is QtCore.QCoreApplication.instance().thread():
        return fn()
    job = {'fn': fn}
    _state['bridge'].run.emit(job)
    if 'error' in job:
        raise job['error']
    return job.get('result')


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


def add_songs(song_ids, where='next'):
    """Add library songs in this order, just after the live item ('next') or at the end (main thread)."""
    plugin = _registry().get('plugin_manager').get_plugin_by_name('songs')
    if plugin is None or not plugin.is_active() or plugin.media_item is None:
        return 0
    live = _live_index()
    added = 0
    for song_id in song_ids:
        position = live + 1 + added if (where == 'next' and live >= 0) else -1
        plugin.media_item.add_to_service(plugin.media_item.create_item_from_id(int(song_id)), remote=True,
                                         position=position)
        added += 1
    return added


def song_library():
    """[(id, title, alternate title)] of every song in the library (main thread)."""
    plugin = _registry().get('plugin_manager').get_plugin_by_name('songs')
    if plugin is None or not plugin.is_active() or plugin.media_item is None:
        return []
    return [(int(song_id), str(title), str(alternate or '')) for song_id, title, alternate
            in plugin.media_item.search('', False)]


def song_sections(song_id):
    """(title, [(heading, text)]) of a library song, in the order sung (main thread)."""
    from openlp.plugins.songs.lib.db import Song
    from openlp.plugins.songs.lib.openlyricsxml import SongXML
    from .claude import heading
    plugin = _registry().get('plugin_manager').get_plugin_by_name('songs')
    song = plugin.manager.get_object(Song, int(song_id)) if plugin is not None else None
    if song is None:
        return None, []
    verses = {}
    for attrib, text in SongXML().get_verses(song.lyrics):
        verses[f'{attrib.get("type", "v").lower()}{attrib.get("label", "1")}'] = text
    order = [tag.lower() for tag in (song.verse_order or '').split()] or list(verses)
    seen, sections = set(), []
    for tag in order + list(verses):
        if tag in verses and tag not in seen:  # each section once; the verse order is kept when saved
            seen.add(tag)
            sections.append((heading(tag), verses[tag]))
    return song.title, sections


def save_song_text(text, source):
    """Parse song text (title, headings, lyrics) and add it to the library (main thread)."""
    from .lyrics import parse_lyrics
    from .openlp_songs import check_songs_available, save_song, songs_with_title
    check_songs_available()
    parsed = parse_lyrics(text)
    if not parsed.title or not parsed.verses:
        raise ValueError('it needs a title on the first line and some lyrics')
    duplicates = songs_with_title(parsed.title)
    song_id = save_song(parsed, source)
    return {'id': song_id, 'title': parsed.title, 'duplicates': duplicates}


def preview_song_text(text):
    from .lyrics import parse_lyrics
    parsed = parse_lyrics(text)
    return {'title': parsed.title, 'preview': parsed.preview(), 'notes': list(parsed.notes),
            'sections': len(parsed.verses)}


def service_summary():
    """A few lines describing the open service and what's live, for Ask Claude (main thread)."""
    lines = []
    for item in describe_service():
        mark = '  <- LIVE NOW' if item['live'] else ''
        lines.append(f'- {item["title"]} ({item["kind"]}, {item["slides"]} slides){mark}')
    return '\n'.join(lines) or '(no service open)'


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


SEARCHABLE = ('songs', 'bibles', 'media', 'presentations', 'images', 'custom')


def search_library(plugin_name, text):
    """A plugin's own search, run on OpenLP's main thread so it never reads the database while OpenLP writes to it."""
    plugin = _registry().get('plugin_manager').get_plugin_by_name(plugin_name)
    if plugin is None or not plugin.is_active() or plugin.media_item is None:
        return []
    return plugin.media_item.search(text, False) or []


def remove_item(item_id):
    """Take an item out of the service, like Delete in OpenLP's Service panel (main thread)."""
    manager = _registry().get('service_manager')
    index, _ = _find(item_id)
    if index < 0:
        return False
    manager.service_items.pop(index)
    manager.repaint_service_list(max(index - 1, 0) if manager.service_items else -1, -1)
    manager.set_modified()
    manager.servicemanager_changed.emit()
    return True


def move_item(item_id, to_index):
    """Move an item to a new position in the service, like OpenLP's up/down buttons (main thread)."""
    manager = _registry().get('service_manager')
    index, _ = _find(item_id)
    if index < 0:
        return False
    to_index = max(0, min(int(to_index), len(manager.service_items) - 1))
    if to_index != index:
        entry = manager.service_items.pop(index)
        manager.service_items.insert(to_index, entry)
        manager.repaint_service_list(to_index, -1)
        manager.set_modified()
        manager.servicemanager_changed.emit()
    return True


LEVELS = {1: 'global', 2: 'service', 3: 'song'}


def list_themes():
    """OpenLP's themes with their thumbnails, which one is in use, and the theme level (main thread)."""
    import base64
    r = _registry()
    manager, settings = r.get('theme_manager'), r.get('settings')
    level = LEVELS.get(int(settings.value('themes/theme level') or 1), 'global')
    global_theme = settings.value('themes/global theme') or ''
    service_theme = settings.value('servicemanager/service theme') or ''
    current = service_theme if level != 'global' and service_theme else global_theme
    themes = []
    for name in sorted(manager.get_theme_names(), key=str.lower):
        thumbnail = None
        path = manager.thumb_path / f'{name}.png'
        try:
            if path.is_file():
                thumbnail = 'data:image/png;base64,' + base64.b64encode(path.read_bytes()).decode()
        except OSError:
            pass
        themes.append({'name': name, 'thumbnail': thumbnail})
    live = r.get('live_controller').service_item
    own = getattr(live, 'theme', None) if live is not None and level == 'song' else None
    return {'level': level, 'current': current, 'global': global_theme, 'themes': themes,
            'live_item': getattr(live, 'title', None) if live is not None else None, 'live_item_theme': own or None}


def set_theme(name):
    """Use a theme for the service, the way OpenLP's own theme menus do (main thread). Returns the new list."""
    r = _registry()
    manager, settings = r.get('theme_manager'), r.get('settings')
    if name not in manager.get_theme_names():
        raise ValueError(name)
    level = LEVELS.get(int(settings.value('themes/theme level') or 1), 'global')
    if level == 'global':
        settings.setValue('themes/global theme', name)
        manager.on_update_global_theme()
    else:  # service level, or song level where it's the theme for songs that don't have their own
        settings.setValue('servicemanager/service theme', name)
        r.get('service_manager').on_service_theme_change()
    # OpenLP only uses the new theme when the next item goes live; redraw the live words now. Not for videos or
    # presentations, which would restart.
    live = r.get('live_controller')
    item = live.service_item
    if item is not None and item.is_text():
        try:
            live.refresh_service_item()
        except Exception:
            log.exception('Sunday Prep Live: could not redraw the live item with the new theme')
    return list_themes()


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
        # still on the projector after being removed from the service: describe what's on screen
        live = _registry().get('live_controller').service_item
        if live is None or str(live.unique_identifier) != str(item_id):
            return None
        service_item = live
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

    @views.route('/search/<plugin_name>')
    def search(plugin_name):
        active()
        if plugin_name not in SEARCHABLE:
            abort(404)
        text = request.args.get('text', '')
        from openlp.core.common.json import OpenLPJSONEncoder
        import json
        results = on_main(lambda: search_library(plugin_name, text))
        return Response(json.dumps(results, cls=OpenLPJSONEncoder), mimetype='application/json')

    @views.route('/remove', methods=['POST'])
    @login_required
    def remove():
        active()
        item_id = str((request.get_json(silent=True) or {}).get('id', ''))
        if not on_main(lambda: remove_item(item_id)):
            abort(404)
        return '', 204

    @views.route('/move', methods=['POST'])
    @login_required
    def move():
        active()
        data = request.get_json(silent=True) or {}
        item_id = str(data.get('id', ''))
        try:
            to_index = int(data.get('to'))
        except (TypeError, ValueError):
            abort(400)
        if not on_main(lambda: move_item(item_id, to_index)):
            abort(404)
        return '', 204

    @views.route('/themes')
    def themes():
        active()
        return jsonify(on_main(list_themes))

    @views.route('/theme', methods=['POST'])
    @login_required
    def theme():
        active()
        name = str((request.get_json(silent=True) or {}).get('name', ''))
        try:
            return jsonify(on_main(lambda: set_theme(name)))
        except ValueError:
            abort(400)

    from . import projector
    projector.add_routes(views, active)
    _claude_routes(views, active)
    return views


def _claude_routes(views, active):
    from flask import jsonify, request
    from openlp.core.api.lib import login_required
    from . import claude

    def answer(work):
        active()
        try:
            return jsonify(work(request.get_json(silent=True) or {}))
        except claude.ClaudeError as error:
            return jsonify({'error': str(error)}), 400
        except Exception as error:
            log.exception('Sunday Prep Claude')
            return jsonify({'error': f'Something went wrong: {error}'}), 500

    def key():
        return _state['claude_key']() or ''

    @views.route('/claude/status')
    def claude_status():
        active()
        return jsonify({'ready': bool(key())})

    @views.route('/claude/ask', methods=['POST'])
    @login_required
    def claude_ask():
        return answer(lambda data: {'answer': claude.ask(key(), str(data.get('question', '')),
                                                         on_main(service_summary))})

    @views.route('/claude/setlist', methods=['POST'])
    @login_required
    def claude_setlist():
        return answer(lambda data: {'songs': claude.match_setlist(key(), str(data.get('text', '')),
                                                                  on_main(song_library))})

    @views.route('/claude/add-songs', methods=['POST'])
    @login_required
    def claude_add_songs():
        def work(data):
            ids = [int(i) for i in data.get('ids', []) if str(i).isdigit()]
            where = 'end' if data.get('where') == 'end' else 'next'
            return {'added': on_main(lambda: add_songs(ids, where))}
        return answer(work)

    @views.route('/claude/photo', methods=['POST'])
    @login_required
    def claude_photo():
        def work(data):
            text = claude.photo_to_lyrics(key(), str(data.get('image', '')))
            return dict(preview_song_text(text), text=text)
        return answer(work)

    @views.route('/claude/khmer', methods=['POST'])
    @login_required
    def claude_khmer():
        def work(data):
            title, sections = on_main(lambda: song_sections(int(data.get('song_id', 0))))
            if not title:
                raise claude.ClaudeError('That song isn\'t in the library.')
            text = claude.khmer_draft(key(), title, sections)
            return dict(preview_song_text(text), text=text)
        return answer(work)

    @views.route('/claude/preview', methods=['POST'])
    def claude_preview():
        return answer(lambda data: preview_song_text(str(data.get('text', ''))))

    @views.route('/claude/save-song', methods=['POST'])
    @login_required
    def claude_save_song():
        def work(data):
            sources = {'photo': 'a photo (Claude)', 'khmer': 'a Khmer draft (Claude)'}
            source = sources.get(data.get('source'), 'Claude')
            try:
                return on_main(lambda: save_song_text(str(data.get('text', '')), source))
            except ValueError as error:
                raise claude.ClaudeError(f'Couldn\'t save the song: {error}.')
        return answer(work)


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


def install(is_active=None, status=None, claude_key=None):
    """Set up the Live screen: web endpoints, main-thread bridge and screen files. Call on the main thread."""
    if is_active is not None:
        _state['active'] = is_active
    if status is not None:
        _state['status'] = status
    if claude_key is not None:
        _state['claude_key'] = claude_key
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
