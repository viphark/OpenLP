"""
The Abundant Life Live screen: a web page served by OpenLP's own web server, opened in Google Chrome.

OpenLP already has a remote-control web server (Settings > Remote, normally port 4316) and pushes live changes over a
websocket (normally port 4317). The Live screen uses those for next/previous, blanking, searching and so on. This module
adds the few things OpenLP's API is missing, under /api/sunday-prep/:

    GET  /status            church name, ports, loop timing, service file name
    GET  /service           every service item with its type, slide count and a small thumbnail
    GET  /item/<id>         one service item with all its slides (text or thumbnails)
    POST /go                {"id": item id, "slide": n}   make an item live at a given slide
    POST /video-loop        {"id": item id, "on": bool}   this video plays again when it ends (saved in the service)
    POST /sections          {"breaks": [{"id", "title", "time", "who"}], "clear_others": bool}   flow headings
    POST /flow              {"action": "move" | "remove" | "duplicate" | "change" | "undo" | ...}   (flow.py)
    POST /add               {"plugin": "songs", "id": ..., "where": "next" | "end"}   add a search result to the service

and puts the screen's files in OpenLP's "stages" folder, so it is served at  http://<mac>:4316/stage/abundant-life/
Requests that change anything need OpenLP's remote login if that is switched on (same as OpenLP's own remote).
"""
import base64
import logging
import re
import shutil
import tempfile
import sys
import uuid
import zlib
from pathlib import Path

if 'PySide6' in sys.modules:
    from PySide6 import QtCore
else:
    from PyQt5 import QtCore

from . import bible_files, bible_look, bible_ref, main_thread, speaker

log = logging.getLogger(__name__)

STAGE_NAME = 'abundant-life'
URL_PREFIX = '/api/sunday-prep'
FILES = Path(__file__).resolve().parent.parent / 'live'
ADDABLE = ('songs', 'bibles', 'media', 'presentations', 'images', 'custom')

_state = {'registered': False, 'bridge': None, 'status': None, 'active': lambda: True, 'claude_key': lambda: '',
          'folder': lambda: None, 'settings': None}

PRESENTATION_SUFFIXES = ('.pdf', '.pptx', '.ppt', '.pps', '.ppsx', '.key', '.odp')
UPLOAD_LIMIT = 500 * 1024 * 1024


# ----- things that must happen on OpenLP's main (Qt) thread ------------------------------------------------------

class _Bridge:
    """Web requests arrive on the web server's thread; this hands the work to OpenLP's main thread, one job at a time
    and in order (main_thread)."""
    def __init__(self):
        self.jobs = main_thread.Jobs()

    def go(self, item_id, slide):
        self.jobs.add(lambda: go_live(item_id, slide))

    def add(self, plugin_name, item_id, where):
        self.jobs.add(lambda: add_to_service(plugin_name, item_id, where))

    def later(self, fn):
        """Run fn without waiting for it (it may open one of OpenLP's dialogs)."""
        self.jobs.add(fn, waits_for_dialogs=True)


def on_main(fn):
    """Run fn on OpenLP's main thread and return its result (call from the web server's thread)."""
    if main_thread.on_main_thread():
        return fn()
    return _state['bridge'].jobs.answer(fn)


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
    """Add library songs in this order, after the live item ('next'), at the end, or at a place (flow.place_index)."""
    plugin = _registry().get('plugin_manager').get_plugin_by_name('songs')
    if plugin is None or not plugin.is_active() or plugin.media_item is None:
        return 0
    from . import flow
    added = 0
    ids = [int(song_id) for song_id in song_ids]
    with flow.step(f'Add {len(ids)} songs' if len(ids) != 1 else 'Add a song'):
        for song_id in ids:
            flow.add_items(lambda position, i=song_id: plugin.media_item.add_to_service(
                plugin.media_item.create_item_from_id(i), remote=True, position=position), where, 'Add a song')
            added += 1
    return added


def song_library():
    """[(id, title, alternate title)] of every song in the library (main thread)."""
    plugin = _registry().get('plugin_manager').get_plugin_by_name('songs')
    if plugin is None or not plugin.is_active() or plugin.media_item is None:
        return []
    return [(int(song_id), str(title), str(alternate or '')) for song_id, title, alternate
            in plugin.media_item.search('', False)]


KHMER = re.compile('[ក-៿]')
CHORD = re.compile(r'\[([A-G][#b]?)(m(?!aj))?[^\]\s\[<]*\]')  # not the "[CDATA[" in OpenLP's song XML
TAGS = re.compile(r'\[[^\]]*\]|\{/?[a-z0-9]+\}', re.IGNORECASE)


def song_key(lyrics):
    """'G' or 'Em' from the first chord written in the lyrics ([G]...), or None for songs without chords."""
    match = CHORD.search(lyrics or '')
    return (match.group(1) + (match.group(2) or '')) if match else None


def _songs_plugin():
    plugin = _registry().get('plugin_manager').get_plugin_by_name('songs')
    if plugin is None or not plugin.is_active() or plugin.media_item is None:
        return None
    return plugin


def _song_summary(song):
    from openlp.plugins.songs.lib.openlyricsxml import SongXML
    verses = {}
    try:
        for attrib, text in SongXML().get_verses(song.lyrics):
            verses[f'{attrib.get("type", "v").lower()}{attrib.get("label", "1")}'] = text
    except Exception:
        verses = {}
    order = [tag.lower() for tag in (song.verse_order or '').split() if tag.lower() in verses] or list(verses)
    first = TAGS.sub('', verses[order[0]]) if order else ''
    lines = [line.strip() for line in first.splitlines() if line.strip()][:2]
    authors = []
    for author_song in getattr(song, 'authors_songs', None) or []:
        author = getattr(author_song, 'author', None)
        if author is not None and author.display_name and author.display_name not in authors:
            authors.append(str(author.display_name))
    words = (song.title or '') + ' ' + (song.lyrics or '')
    return {
        'id': int(song.id), 'title': str(song.title), 'authors': authors, 'key': song_key(song.lyrics),
        'first': '\n'.join(lines), 'language': 'khmer' if KHMER.search(words) else 'english',
        'folders': sorted(str(topic.name) for topic in (song.topics or [])),
        'added': song.create_date.isoformat() if getattr(song, 'create_date', None) else None,
    }


def song_catalog():
    """Every library song with what the Live screen shows on its card (main thread)."""
    from openlp.plugins.songs.lib.db import Song
    plugin = _songs_plugin()
    if plugin is None:
        return None
    songs = plugin.manager.get_all_objects(Song, Song.temporary.is_(False)) or []
    return sorted((_song_summary(song) for song in songs), key=lambda s: s['title'].lower())


def song_rev():
    """A mark that changes with the library's songs and folders, much quicker to get than the songs (main thread)."""
    from sqlalchemy import text
    plugin = _songs_plugin()
    if plugin is None:
        return ''
    try:
        found = plugin.manager.session.execute(text(
            'SELECT (SELECT COUNT(*) FROM songs), (SELECT MAX(last_modified) FROM songs), (SELECT MAX(id) FROM songs), '
            '(SELECT GROUP_CONCAT(name) FROM topics), (SELECT COUNT(*) FROM songs_topics), '
            '(SELECT SUM(song_id * 1000003 + topic_id) FROM songs_topics), '
            '(SELECT GROUP_CONCAT(display_name) FROM authors), (SELECT COUNT(*) FROM authors_songs)')).one()
    except Exception:
        log.exception('Sunday Prep Live: song list mark')
        return ''
    return str(zlib.crc32(repr(tuple(found)).encode('utf-8')))


def song_folders():
    """OpenLP's song Topics, used as folders (main thread)."""
    from openlp.plugins.songs.lib.db import Topic
    plugin = _songs_plugin()
    if plugin is None:
        return []
    return sorted(str(topic.name) for topic in plugin.manager.get_all_objects(Topic))


def create_folder(name):
    """A new song folder: an OpenLP Topic (main thread). Returns the folder's name."""
    from openlp.plugins.songs.lib.db import Topic
    plugin = _songs_plugin()
    name = ' '.join(str(name).split())[:100]
    if plugin is None or not name:
        return None
    existing = plugin.manager.get_object_filtered(Topic, Topic.name == name)
    if existing is None:
        topic = Topic()
        topic.name = name
        plugin.manager.save_object(topic)
    return name


def file_song(song_id, folder, add=True):
    """Put a song in a folder (OpenLP Topic), or take it out (main thread)."""
    from openlp.plugins.songs.lib.db import Song, Topic
    plugin = _songs_plugin()
    if plugin is None:
        return False
    song = plugin.manager.get_object(Song, int(song_id))
    topic = plugin.manager.get_object_filtered(Topic, Topic.name == str(folder))
    if song is None or topic is None:
        return False
    if add and topic not in song.topics:
        song.topics.append(topic)
    elif not add and topic in song.topics:
        song.topics.remove(topic)
    plugin.manager.save_object(song)
    return True


def open_song_editor():
    """Open OpenLP's New Song window on the computer (runs after the web request has answered)."""
    plugin = _songs_plugin()
    if plugin is None:
        return False
    _state['bridge'].later(plugin.media_item.on_new_click)
    return True


def list_services():
    """The services that have a template next to the open service file, e.g. Morning and Afternoon (main thread)."""
    from .autorun import service_label, service_name, weekly_path
    from .folders import upcoming_sunday
    manager = _registry().get('service_manager')
    current_file = manager.file_name()
    current = service_name(Path(str(current_file))) if current_file else None
    services = []
    if current_file:
        folder = Path(str(current_file)).parent
        try:
            templates = sorted(p for p in folder.iterdir() if p.suffix.lower() == '.osz' and service_label(p))
        except OSError:
            templates = []
        for template in templates:
            weekly = weekly_path(template, upcoming_sunday())
            services.append({'label': service_label(template), 'prepared': weekly.exists(),
                             'file': (weekly if weekly.exists() else template).name})
    return {'current': current, 'modified': bool(manager.is_modified()), 'services': services}


def open_service(label):
    """Open this week's service for a label (or its template, which Sunday Prep then prepares) (main thread)."""
    from .autorun import service_label, weekly_path
    from .folders import upcoming_sunday
    manager = _registry().get('service_manager')
    if manager.is_modified():
        return 'unsaved'
    current_file = manager.file_name()
    if not current_file:
        return 'missing'
    folder = Path(str(current_file)).parent
    for template in folder.glob('*.osz'):
        if service_label(template) == label:
            weekly = weekly_path(template, upcoming_sunday())
            from . import flow
            manager.load_file(weekly if weekly.exists() else template)
            flow.forget()
            return 'prepared' if weekly.exists() else 'template'
    return 'missing'


def presentation_folder():
    """Where presentations sent from the Live screen are kept: "Presentations" in the Sunday folder if there is one."""
    try:
        sunday = _state['folder']()
    except Exception:
        sunday = None
    if sunday and Path(sunday).is_dir():
        return Path(sunday) / 'Presentations'
    from openlp.core.common.applocation import AppLocation
    return AppLocation.get_directory(AppLocation.DataDir) / 'sunday_prep' / 'presentations'


def _presentations_plugin():
    plugin = _registry().get('plugin_manager').get_plugin_by_name('presentations')
    if plugin is None or not plugin.is_active() or plugin.media_item is None:
        return None
    return plugin


def presentation_types():
    """File types this computer's OpenLP can show, e.g. ['pdf', 'pptx'] (main thread)."""
    plugin = _presentations_plugin()
    if plugin is None:
        return []
    types = []
    for controller in plugin.media_item.controllers.values():
        if controller.enabled():
            types += [t for t in list(controller.supports) + list(controller.also_supports) if t not in types]
    return types


def register_presentation(path):
    """
    Add a file to OpenLP's Presentations library, like Load in its Presentations panel but without the folder
    question (main thread). Returns 'added', 'exists', 'off' or 'unsupported'.
    """
    plugin = _presentations_plugin()
    if plugin is None:
        return 'off'
    media_item = plugin.media_item
    if media_item.find_controller_by_type(Path(path)) is None:
        return 'unsupported'
    Item = media_item.item_class
    if media_item.manager.get_object_filtered(Item, Item.file_path == str(path)) is not None:
        return 'exists'
    item = Item(name=str(path), file_path=str(path))
    try:
        from openlp.core.common import sha256_file_hash
        item.file_hash = sha256_file_hash(Path(path))
    except Exception:
        pass
    media_item.manager.save_object(item)

    def refresh():  # redraw OpenLP's panel (and make the slide pictures) after the web request has answered
        media_item.load_list(media_item.manager.get_all_objects(Item, order_by_ref=Item.file_path))
    _state['bridge'].later(refresh)
    return 'added'


def _upload_target(folder, name):
    """A free file name in the folder: "Sermon.pdf", then "Sermon (2).pdf"..."""
    target = folder / name
    n = 2
    while target.exists():
        target = folder / f'{Path(name).stem} ({n}){Path(name).suffix}'
        n += 1
    return target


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
    """Add a search result to the service: 'next' (after the live item), 'end', or a place (flow.place_index)."""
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
    from . import flow
    flow.add_items(lambda position: media_item.add_to_service(item, remote=True, position=position), where,
                   'Add an item')
    return True


# ----- describing service items ----------------------------------------------------------------------------------

def item_kind(service_item):
    name = str(service_item.name)
    try:
        if service_item.is_media():
            return 'video'
        if service_item.is_text():
            from .flow import is_cue
            if is_cue(service_item):
                return 'cue'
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
    from . import flow
    if _find(item_id)[0] < 0:
        return False
    flow.remove([item_id])
    return True


# ----- section breaks in the service flow -------------------------------------------------------------------------
# A break is kept as the first line of the service item's notes ("Section: Christmas Worship | 11:05 AM | Heston"),
# so it is saved in the service file, moves with its item, and reads sensibly in OpenLP's own Notes and printout.

SECTION_PREFIX = 'Section:'
SECTION_MAX = 60


def section_of(notes):
    """{'title', 'time', 'who'} from an item's notes, or None."""
    first = str(notes or '').split('\n', 1)[0].strip()
    if not first.startswith(SECTION_PREFIX):
        return None
    parts = [p.strip() for p in first[len(SECTION_PREFIX):].split('|')]
    if not parts[0]:
        return None
    return {'title': parts[0], 'time': parts[1] if len(parts) > 1 else '', 'who': parts[2] if len(parts) > 2 else ''}


def notes_without_section(notes):
    text = str(notes or '')
    if section_of(text) is None:
        return text
    return text.split('\n', 1)[1] if '\n' in text else ''


def _clean_part(value):
    return ' '.join(str(value or '').replace('|', '/').split())[:SECTION_MAX]


def notes_with_section(notes, title, time='', who=''):
    rest = notes_without_section(notes)
    title = _clean_part(title)
    if not title:
        return rest
    parts = [title, _clean_part(time), _clean_part(who)]
    while parts and not parts[-1]:
        parts.pop()
    line = SECTION_PREFIX + ' ' + ' | '.join(parts)
    return line + ('\n' + rest if rest else '')


# A video that plays again when it ends is marked by a line "Loop: on" in its notes (saved in the service file).
# OpenLP itself has one loop switch for every live video; ALLive sets it from this mark each time a video goes live,
# so a walk-in loop keeps looping and the karaoke videos after it don't.
LOOP_LINE = 'Loop: on'


def _is_loop_line(line):
    return line.strip().lower() == LOOP_LINE.lower()


def item_loops(notes):
    return any(_is_loop_line(line) for line in str(notes or '').split('\n'))


def notes_with_loop(notes, on):
    lines = [line for line in str(notes or '').split('\n') if not _is_loop_line(line)]
    if lines == ['']:
        lines = []
    if on:
        at = 1 if lines and section_of(lines[0]) is not None else 0
        lines.insert(at, LOOP_LINE)
    return '\n'.join(lines)


# Other things ALLive keeps in the notes, one line each, above the operator's own notes
MARKS = {'name': 'Shown as:', 'minutes': 'Planned:'}


def _top_lines(notes):
    """(ALLive's lines at the top of the notes, the operator's own lines)"""
    lines = str(notes or '').split('\n')
    count = 0
    while count < len(lines) and (_is_loop_line(lines[count]) or lines[count].startswith(tuple(MARKS.values()))
                                  or (count == 0 and section_of(lines[0]) is not None)):
        count += 1
    return lines[:count], lines[count:]


def mark_of(notes, name):
    """The value of one of ALLive's lines ('' when it isn't there): mark_of(notes, 'name') -> 'Walk-in video'."""
    prefix = MARKS[name]
    return next((line[len(prefix):].strip() for line in _top_lines(notes)[0] if line.startswith(prefix)), '')


def notes_with_mark(notes, name, value):
    """The notes with one of ALLive's lines set, or taken out when value is empty."""
    top, own = _top_lines(notes)
    top = [line for line in top if not line.startswith(MARKS[name])]
    value = ' '.join(str(value or '').split())
    if value:
        top.append(f'{MARKS[name]} {value}')
    return '\n'.join(top + own) if own != [''] else '\n'.join(top)


def notes_with_user(notes, text):
    """The notes with the operator's own part replaced (the words for the MC or speaker stay)."""
    rest, words = speaker.split(notes)
    top, _ = _top_lines(rest)
    own = speaker.split(str(text or '').replace('\r\n', '\n'))[0].strip()[:4000]
    return speaker.join('\n'.join(top + ([own] if own else [])), words)


def planned_minutes(notes):
    found = re.match(r'\d+', mark_of(notes, 'minutes'))
    return int(found.group(0)) if found else 0


def user_notes(notes):
    """The operator's own notes, without ALLive's lines and the words for the MC or speaker."""
    return '\n'.join(line for line in _top_lines(speaker.split(notes)[0])[1] if not _is_loop_line(line)).strip()


def apply_item_loop(service_item):
    """A video is going live (main thread): OpenLP's live loop switch follows this video's own Loop mark."""
    try:
        if service_item is None or not service_item.is_media():
            return
        settings = _registry().get('settings')
        want = item_loops(service_item.notes)
        if bool(settings.value('media/live loop')) != want:
            settings.setValue('media/live loop', want)
    except Exception:
        log.debug('Sunday Prep Live: video loop not set', exc_info=True)


def set_item_loop(item_id, on):
    """Mark a video in the service to loop (or not), and loop the live one straight away if it's this video."""
    registry = _registry()
    index, service_item = _find(item_id)
    live = registry.get('live_controller')
    live_item = getattr(live, 'service_item', None)
    if service_item is None and live_item is not None and str(live_item.unique_identifier) == str(item_id):
        service_item = live_item
    if service_item is None or not service_item.is_media():
        return False
    new = notes_with_loop(service_item.notes, on)
    if new != (service_item.notes or ''):
        from . import flow
        with flow.step('Loop a video' if on else 'Stop looping a video'):
            service_item.notes = new
            flow.changed(registry.get('service_manager'), index)
    if live_item is not None and str(live_item.unique_identifier) == str(item_id):
        media = registry.get('media_controller')
        from openlp.core.ui.media import is_looping_playback
        if bool(on) != bool(is_looping_playback(live)):
            media.media_loop(live)
    return True


def set_sections(breaks, clear_others=False):
    """Put section breaks on service items (main thread). breaks: [{'id', 'title', 'time', 'who'}]; an empty
    title removes that item's break. clear_others: every other item loses its break. Returns how many changed."""
    from . import flow
    with flow.step('Change the sections'):
        return _set_sections(breaks, clear_others)


def _set_sections(breaks, clear_others):
    manager = _registry().get('service_manager')
    wanted = {str(b.get('id')): b for b in breaks if isinstance(b, dict)}
    changed = 0
    for index, entry in enumerate(manager.service_items):
        item = entry['service_item']
        key = str(item.unique_identifier)
        if key in wanted:
            b = wanted[key]
            new = notes_with_section(item.notes, b.get('title'), b.get('time'), b.get('who'))
        elif clear_others:
            new = notes_without_section(item.notes)
        else:
            continue
        if new != (item.notes or ''):
            item.notes = new
            changed += 1
            try:
                manager.repaint_service_list(index, -1)
            except Exception:
                log.debug('Sunday Prep Live: service list not repainted', exc_info=True)
    if changed:
        manager.set_modified()
        manager.servicemanager_changed.emit()
    return changed


def move_item(item_id, to_index):
    """Move an item to a new position in the service, like OpenLP's up/down buttons (main thread)."""
    from . import flow
    index, _ = _find(item_id)
    if index < 0:
        return False
    others = [str(e['service_item'].unique_identifier) for e in _registry().get('service_manager').service_items]
    others.pop(index)
    to_index = max(0, min(int(to_index), len(others)))
    if to_index != index:
        flow.move([item_id], others[to_index] if to_index < len(others) else None)
    return True


LEVELS = {1: 'global', 2: 'service', 3: 'song'}


def list_themes():
    """OpenLP's themes with their thumbnails, which one is in use, and the theme level (main thread)."""
    import base64
    from . import theme_design
    r = _registry()
    manager, settings = r.get('theme_manager'), r.get('settings')
    level = LEVELS.get(int(settings.value('themes/theme level') or 1), 'global')
    global_theme = settings.value('themes/global theme') or ''
    service_theme = settings.value('servicemanager/service theme') or ''
    current = service_theme if level != 'global' and service_theme else global_theme
    themes = []
    for name in sorted(manager.get_theme_names(), key=str.lower):
        if name.startswith(bible_look.THEME_NAME + ' - '):
            continue  # the theme behind a saved Bible look
        thumbnail = None
        path = manager.thumb_path / f'{name}.png'
        try:
            if path.is_file():
                thumbnail = 'data:image/png;base64,' + base64.b64encode(path.read_bytes()).decode()
        except OSError:
            pass
        themes.append(dict({'name': name, 'thumbnail': thumbnail}, **theme_design.flags(name)))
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
    from . import flow, song_edit
    registry = _registry()
    live = registry.get('live_controller').service_item
    live_id = str(live.unique_identifier) if live is not None else None
    items, firsts = [], {}
    for entry in registry.get('service_manager').service_items:
        service_item = entry['service_item']
        try:
            count = len(service_item.get_frames())
        except Exception:
            count = 0
        rev, uid = _item_rev(service_item), str(service_item.unique_identifier)
        kept = _firsts.get(uid)
        first = kept[1] if kept and kept[0] == rev else _first_slide(service_item)  # reads a picture: only once
        firsts[uid] = (rev, first)
        try:
            loops = bool(service_item.is_capable(_capability('CanLoop')) and service_item.timed_slide_interval)
        except Exception:
            loops = False
        items.append({
            'id': str(service_item.unique_identifier),
            'rev': rev,
            'title': flow.shown_title(service_item),
            'own_title': str(service_item.get_display_title()),
            'renamed': bool(mark_of(service_item.notes, 'name')),
            'plugin': str(service_item.name),
            'kind': item_kind(service_item),
            'slides': count,
            'loops': loops,
            'loop_seconds': getattr(service_item, 'timed_slide_interval', 0) or 0,
            'notes': user_notes(service_item.notes),
            'speaker': speaker.words_of(service_item.notes),
            'minutes': planned_minutes(service_item.notes),
            'edit_id': _edit_id(service_item),
            'own_theme': flow.own_theme(service_item) if service_item.is_text() else None,
            'own_words': bool(song_edit.item_words(service_item)),
            'our_bible': bible_look.is_ours(service_item),
            'cue_shown': bool(flow.is_cue(service_item) and service_item.data_string[flow.CUE_KEY].get('show')),
            'loop_video': bool(service_item.is_media() and item_loops(service_item.notes)),
            'section_break': section_of(service_item.notes),
            'live': str(service_item.unique_identifier) == live_id,
            'thumb': first.get('img'),
            'first_text': first.get('text') if not first.get('img') else None,
            'valid': bool(service_item.is_valid),
            'aspect': _item_aspect(service_item),
        })
    _firsts.clear()
    _firsts.update(firsts)
    return items


_firsts = {}  # {item id: (rev, its first slide)}


def _item_rev(service_item):
    """Changes when anything the Live screen shows of this item changes, so it only asks again for those."""
    raw = [service_item.title, service_item.notes, service_item.theme, service_item.raw_footer,
           getattr(service_item, 'timed_slide_interval', 0), len(getattr(service_item, '_rendered_slides', None) or [])]
    raw += [(s.get('text') or s.get('title'), s.get('verse'), str(s.get('path') or s.get('image') or ''))
            for s in service_item.slides]
    if bible_look.is_ours(service_item):
        raw.append(sorted((service_item.data_string[bible_look.DATA_KEY].get('look') or {}).items()))
    return format(zlib.crc32(repr(raw).encode('utf-8', 'replace')), 'x')


def _edit_id(service_item):
    """The library id of a song or custom slide in the service, or None."""
    value = getattr(service_item, 'edit_id', None)
    return int(value) if str(value or '').isdigit() and str(service_item.name) in ('songs', 'custom') else None


def describe_item(item_id):
    from . import flow, slideshow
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
    data['title'] = flow.shown_title(service_item)
    data['notes'] = user_notes(service_item.notes)
    live_controller = _registry().get('live_controller')
    live = live_controller.service_item
    data['live'] = live is not None and str(live.unique_identifier) == data['id']
    data['live_slide'] = live_controller.selected_row if data['live'] else None
    data['loop_seconds'] = getattr(service_item, 'timed_slide_interval', 0) or 0
    data['slideshow'] = slideshow.describe(service_item)  # PowerPoint or Keynote: animations take clicks too
    if str(service_item.name) == 'songs' and getattr(service_item, 'edit_id', None):
        data['song_id'] = int(service_item.edit_id) if str(service_item.edit_id).isdigit() else None
        try:
            from openlp.plugins.songs.lib.db import Song
            song = _songs_plugin().manager.get_object(Song, int(service_item.edit_id))
            if song is not None:
                summary = _song_summary(song)
                data['key'] = summary['key']
                data['authors'] = summary['authors']
        except Exception:
            log.debug('Sunday Prep Live: no song details', exc_info=True)
    data['aspect'] = _item_aspect(service_item)
    return data


_aspects = {}


def _item_aspect(service_item):
    """Real slide shape of a presentation item (cached per file and modification time), else None."""
    try:
        if item_kind(service_item) != 'presentation' or not service_item.slides:
            return None
        path = Path(str(service_item.get_frame_path(0)))
        key = (str(path), path.stat().st_mtime)
    except Exception:
        return None
    if key not in _aspects:
        _aspects[key] = slide_aspect(path)
    return _aspects[key]


def slide_aspect(path):
    """Width / height of a PowerPoint deck's slides, or None.

    OpenLP's PowerPoint controller saves every slide picture at 320x240 whatever the deck's shape, so a widescreen
    deck's pictures come out squashed. The deck itself knows its real size (ppt/presentation.xml, <p:sldSz>).
    """
    import zipfile
    try:
        if Path(path).suffix.lower() not in ('.pptx', '.ppsx'):
            return None
        with zipfile.ZipFile(path) as deck:
            xml = deck.read('ppt/presentation.xml')[:20000].decode('utf-8', 'replace')
        size = re.search(r'<p:sldSz\b[^>]*?\bcx="(\d+)"[^>]*?\bcy="(\d+)"', xml)
        if size and int(size.group(2)):
            return round(int(size.group(1)) / int(size.group(2)), 4)
    except Exception:
        log.debug('Sunday Prep Live: no slide size for %s', path, exc_info=True)
    return None


SLIDE_TYPES = {'.png': 'image/png', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.gif': 'image/gif',
               '.bmp': 'image/bmp', '.webp': 'image/webp', '.tif': 'image/tiff', '.tiff': 'image/tiff'}


def slide_file(item_id, index):
    """The full-size picture of one slide, or None.

    OpenLP's web API only sends thumbnails (88 pixels tall for pictures and PDF pages), which look blurred on the
    big Live screen. Pictures and PDF pages have the full-size file on disk; PowerPoint and Keynote only have
    OpenLP's own slide picture, so that is the best there is for them.
    """
    service_item = _find(item_id)[1]
    if service_item is None:
        live = _registry().get('live_controller').service_item
        if live is None or str(live.unique_identifier) != str(item_id):
            return None
        service_item = live
    if index < 0 or index >= len(service_item.slides):
        return None
    try:
        if service_item.is_image():
            path = Path(str(service_item.get_frame_path(index)))
        else:
            image = service_item.slides[index].get('image')
            path = Path(str(image)) if image else None
    except Exception:
        log.debug('Sunday Prep Live: no slide file', exc_info=True)
        return None
    if path is None or path.suffix.lower() not in SLIDE_TYPES or not path.is_file():
        return None
    return path


# ----- pictures at the size the page shows them ----------------------------------------------------------------
# Full-size files can be 4000-pixel photos: decoding those on every slide change makes the Live screen lag on an
# older Mac. The page asks for the width it needs; the picture is made once, kept in memory, and sent as a JPEG.
PICTURE_WIDTHS = (240, 480, 960, 1920)
_pictures = {}
_PICTURES_KEPT = 160


def _qt_gui():
    if 'PySide6' in sys.modules:
        from PySide6 import QtGui
    else:
        from PyQt5 import QtGui
    return QtGui


def _jpeg(image, quality=85):
    """QImage -> JPEG bytes, see-through parts on black (as on the projector)."""
    QtGui = _qt_gui()
    if image.hasAlphaChannel():
        flat = QtGui.QImage(image.size(), QtGui.QImage.Format_RGB32)
        flat.fill(QtCore.Qt.black)
        painter = QtGui.QPainter(flat)
        painter.drawImage(0, 0, image)
        painter.end()
        image = flat
    data = QtCore.QByteArray()
    buffer = QtCore.QBuffer(data)
    buffer.open(QtCore.QIODevice.WriteOnly)
    image.save(buffer, 'JPEG', quality)
    buffer.close()
    return bytes(data)


def picture_width(asked):
    """The smallest of PICTURE_WIDTHS that is at least what the page asked for (None: the original file)."""
    try:
        asked = int(asked)
    except (TypeError, ValueError):
        return None
    if asked <= 0:
        return None
    return next((w for w in PICTURE_WIDTHS if w >= asked), PICTURE_WIDTHS[-1])


def sized_picture(path, width):
    """JPEG bytes of the picture at most width pixels wide (never made bigger), or None if it can't be read.
    Safe on the web server's thread: QImage needs no screen."""
    path = Path(path)
    try:
        stamp = path.stat().st_mtime_ns
    except OSError:
        return None
    key = (str(path), stamp, width)
    if key in _pictures:
        return _pictures[key]
    QtGui = _qt_gui()
    reader = QtGui.QImageReader(str(path))
    reader.setAutoTransform(True)
    size = reader.size()
    if size.isValid() and size.width() > width:
        reader.setScaledSize(QtCore.QSize(width, max(1, round(size.height() * width / size.width()))))
    image = reader.read()
    if image.isNull():
        return None
    if image.width() > width:
        image = image.scaledToWidth(width, QtCore.Qt.SmoothTransformation)
    data = _jpeg(image)
    if len(_pictures) >= _PICTURES_KEPT:
        _pictures.pop(next(iter(_pictures)))
    _pictures[key] = data
    return data


def picture_response(path, asked_width):
    """The original file, or a smaller JPEG when the page asked for a width."""
    from flask import Response, send_file
    width = picture_width(asked_width)
    if width is not None:
        data = sized_picture(path, width)
        if data is not None:
            response = Response(data, mimetype='image/jpeg')
            response.headers['Cache-Control'] = 'private, max-age=300'
            return response
    return send_file(str(path), mimetype=SLIDE_TYPES[Path(path).suffix.lower()], max_age=300)


_preview = {'key': None, 'data': None}


def projector_preview(width=480):
    """A small JPEG of what the projector shows now, made on OpenLP's main thread (call it through on_main).

    OpenLP's own /api/v2/core/live-image takes a full-size screenshot from the web server's thread, which is slow
    on an older Mac and not safe there (macOS window code belongs on the main thread)."""
    live = _registry().get('live_controller')
    try:
        loaded = live.is_slide_loaded()
    except Exception:
        loaded = True
    key = (getattr(live, 'slide_count', None), str(getattr(live, 'current_hide_mode', None)),
           id(getattr(live, 'service_item', None)))
    if not loaded:
        return 'wait'  # the slide is still changing (transition): ask again in a moment
    if _preview['key'] == key and _preview['data']:
        return _preview['data']
    try:
        pixmap = live._capture_maindisplay()
    except Exception:
        log.debug('Sunday Prep Live: no projector picture', exc_info=True)
        return None
    if pixmap is None or pixmap.isNull():
        return None
    image = pixmap.toImage()
    if image.width() > width:
        image = image.scaledToWidth(width, QtCore.Qt.SmoothTransformation)
    data = _jpeg(image, 80)
    _preview.update(key=key, data=data)
    return data


# ----- the Bible window: versions, books, chapters, and passages with their own slide settings ------------------

_bible_books = {}


def _bibles_plugin():
    plugin = _registry().get('plugin_manager').get_plugin_by_name('bibles')
    if plugin is None or not plugin.is_active() or plugin.media_item is None:
        return None
    return plugin


def bible_versions():
    """Installed Bibles (OpenLP → File → Import → Bible adds more), with the one OpenLP uses by default."""
    plugin = _bibles_plugin()
    if plugin is None:
        return {'versions': [], 'primary': None, 'off': True}
    manager = plugin.manager
    versions = []
    for name in sorted(manager.get_bibles()):
        try:
            meta = manager.get_meta_data(name, 'name')
            label = meta.value if meta and meta.value else name
        except Exception:
            label = name
        versions.append({'name': name, 'label': label, 'abbr': bible_look.abbreviation(name, label),
                         'guess': bible_look.guess_abbreviation(name, label), 'lang': _bible_language(name, label)})
    primary = str(_registry().get('settings').value('bibles/primary bible') or '')
    return {'versions': versions, 'primary': primary if primary in manager.get_bibles() else
            (versions[0]['name'] if versions else None)}


def _bible_stamp(plugin, version):
    """Changes when a Bible is imported again, so its book list is read afresh."""
    try:
        path = plugin.manager.db_cache[version].file_path
        stat = Path(str(path)).stat()
        return stat.st_mtime_ns, stat.st_size
    except Exception:
        return None


def bible_books(version):
    """The version's books in Bible order: Old Testament (book ids 1-39), New (40-66), then any others."""
    plugin = _bibles_plugin()
    if plugin is None or version not in plugin.manager.get_bibles():
        return None
    stamp = _bible_stamp(plugin, version)
    if _bible_books.get(version, (None, None))[0] != stamp or version not in _bible_books:
        books = []
        for book in plugin.manager.get_books(version):
            ref = int(book['book_reference_id'])
            if not book['chapters']:
                continue
            books.append({'id': ref, 'name': book['name'], 'chapters': int(book['chapters']),
                          'testament': 'old' if ref <= 39 else 'new' if ref <= 66 else 'other'})
        _bible_books[version] = (stamp, sorted(books, key=lambda b: b['id']))
        _bible_langs.pop(version, None)
    return _bible_books[version][1]


def bible_verse_count(version, book_id, chapter):
    """The last verse number of a chapter in this version (0 if it has no such chapter)."""
    plugin = _bibles_plugin()
    try:
        return int(plugin.manager.get_verse_count_by_book_ref_id(version, int(book_id), int(chapter)) or 0)
    except Exception:
        return 0


def bible_passage(version, text):
    """What a typed reference means: its parts, and the reference written out. ValueError says what is wrong."""
    books = bible_books(version)
    if books is None:
        raise ValueError('that Bible isn\'t installed any more')

    def count(book_id, chapter):
        return bible_verse_count(version, book_id, chapter)
    parts = bible_ref.parse(text, books, count)
    return {'parts': parts, 'reference': bible_ref.write(parts, {b['id']: b['name'] for b in books}, count)}


def bible_find(version, text, limit=120):
    """Verses with all these words, or with an exact phrase in "quotes", in Bible order."""
    plugin = _bibles_plugin()
    books = {b['id']: b['name'] for b in bible_books(version) or []}
    text = ' '.join(str(text or '').split())
    if plugin is None or not books or len(text) < 2:
        return {'verses': [], 'more': False}
    phrases = re.findall(r'[\u201c"]([^\u201d"]+)[\u201d"]', text)
    words = re.sub(r'[\u201c"][^\u201d"]*[\u201d"]?', ' ', text).split()
    wanted = [w.strip() for w in phrases + words if w.strip()][:12]
    database = plugin.manager.db_cache[version]
    if getattr(database, 'is_web_bible', False):
        raise ValueError('this Bible is read from the internet a chapter at a time, so its words can\'t be searched')
    query = database.session.query(database.Verse)
    for word in wanted:
        like = word.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_')
        query = query.filter(database.Verse.text.like(f'%{like}%', escape='\\'))
    found = []
    for verse in query.limit(2000).all():
        ref = int(verse.book.book_reference_id)
        if ref in books:
            found.append({'book': ref, 'book_name': books[ref], 'chapter': int(verse.chapter),
                          'verse': int(verse.verse), 'text': str(verse.text)})
    found.sort(key=lambda v: (v['book'], v['chapter'], v['verse']))
    return {'verses': found[:limit], 'more': len(found) > limit, 'count': len(found), 'words': wanted}


def bible_chapter(version, book_id, chapter):
    """Every verse of one chapter, for reading and choosing verses."""
    plugin = _bibles_plugin()
    books = bible_books(version)
    if books is None:
        return None
    book = next((b for b in books if b['id'] == int(book_id)), None)
    if book is None or not 1 <= int(chapter) <= book['chapters']:
        return None
    verses = plugin.manager.get_verses(version, [(str(book['id']), int(chapter), 1, -1)], False)
    copyright = ''
    try:
        meta = plugin.manager.get_meta_data(version, 'copyright')
        copyright = meta.value if meta else ''
    except Exception:
        pass
    return {'version': version, 'book': book, 'chapter': int(chapter), 'copyright': copyright,
            'verses': [{'n': int(v.verse), 'text': str(v.text)} for v in verses]}


_bible_langs = {}


def _bible_language(version, label=''):
    """'km' for a Khmer Bible (its words, or failing that its name), else 'en'."""
    if version not in _bible_langs:
        lang = None
        plugin = _bibles_plugin()
        try:
            for ref in (('43', 1, 1, 3), ('1', 1, 1, 3), ('19', 23, 1, 3), ('40', 1, 1, 3)):
                found = plugin.manager.get_verses(version, [ref], False) if plugin else None
                if found:
                    lang = 'km' if bible_look.is_khmer(' '.join(str(v.text) for v in found)) else 'en'
                    break
        except Exception:
            log.debug('Sunday Prep Live: Bible language not found', exc_info=True)
        if lang is None:
            lang = 'km' if re.search('khmer|ខ្មែរ', f'{version} {label}', re.I) else 'en'
        _bible_langs[version] = lang
    return _bible_langs[version]


def _version_label(manager, name):
    try:
        meta = manager.get_meta_data(name, 'name')
        return meta.value if meta and meta.value else name
    except Exception:
        return name


def _copyright(manager, name):
    try:
        meta = manager.get_meta_data(name, 'copyright')
        return str(meta.value).strip() if meta and meta.value else ''
    except Exception:
        return ''


def bible_reference(book, chapter, verses):
    """'1 Corinthians', 10, [12, 13, 14, 16] -> '1 Corinthians 10:12–14, 16'"""
    parts = [str(a) if a == b else f'{a}\u2013{b}' for a, b in bible_ref.ranges(verses)]
    return f'{book} {chapter}:{", ".join(parts)}'


def _group_verses(numbers, per_slide):
    """Verse numbers in slides of per_slide verses (0: about as many as fit, by length)."""
    numbers = list(numbers)
    if per_slide > 0:
        return [numbers[i:i + per_slide] for i in range(0, len(numbers), per_slide)]
    return [[n] for n in numbers]


def make_bible_item(version, parts, *, others=(), per_slide=1, numbers=True, layout=None, order=None,
                    reference_mode=None, reference_text=None, slides=None, groups=None, verse_lines=False, look=None):
    """
    One service item of ours from chosen verses: any verses of any chapters, in up to three versions (English and
    Khmer stacked or side by side), in the Bible look or one of the saved looks. None if there is nothing to show.

    parts: [{'book': 43, 'chapter': 3, 'verses': [16, 17]}]. others: more versions shown with each verse.
    slides: the slides as edited on the Live screen ([{blocks:[{lang, text}]}]); used instead of the Bible text.
    groups: verse numbers per slide (one chapter), when the Live screen fitted them to the screen itself.
    """
    plugin = _bibles_plugin()
    books = bible_books(version)
    parts = bible_ref.clean_parts(parts)
    if plugin is None or books is None or not parts:
        return None
    manager = plugin.manager
    bibles = manager.get_bibles()
    versions = [version]
    for name in others:
        if name and name in bibles and name not in versions and len(versions) < 3:
            versions.append(name)
    chosen_look = bible_look.named_look(look)
    settings = chosen_look or bible_look.load_look()
    layout = layout if layout in ('stacked', 'side') else settings['layout']
    order = order if order in ('en', 'km') else settings['order']
    reference_mode = reference_mode if reference_mode in ('footer', 'slide', 'off') else settings['reference']
    names = {b['id']: b['name'] for b in books}
    texts = {name: {} for name in versions}  # {version: {(book, chapter, verse): words}}
    for part in parts:
        if part['book'] not in names:
            return None
        refs = [(str(part['book']), part['chapter'], a, b) for a, b in bible_ref.ranges(part['verses'])]
        for name in versions:
            for verse in manager.get_verses(name, refs, False) or []:
                texts[name][(part['book'], part['chapter'], int(verse.verse))] = str(verse.text)
        part['verses'] = [n for n in part['verses'] if (part['book'], part['chapter'], n) in texts[version]]
    parts = [p for p in parts if p['verses']]
    if not parts:
        return None
    slides = bible_look.clean_slides(slides) if slides else None
    if not slides:
        slides = _bible_slides(manager, versions, parts, texts, order, per_slide, groups, verse_lines)
    if not numbers:
        for slide in slides:
            for block in slide['blocks']:
                block['text'] = re.sub(r'[ ]*\[\[[\d:]+\]\][ ]*', ' ', block['text']).strip()
    if not slides:
        return None
    abbrs = [bible_look.abbreviation(name, _version_label(manager, name)) for name in versions]
    reference = bible_ref.write(parts, names, lambda book, chapter: bible_verse_count(version, book, chapter))
    shown = '{} ({})'.format(reference, ' \u00b7 '.join(abbrs))
    text = ' '.join(str(reference_text or '').split())[:200] or shown
    footer = [text] + [c for c in dict.fromkeys(_copyright(manager, name) for name in versions) if c]
    first = parts[0]
    meta = {'version': version, 'second': versions[1] if len(versions) > 1 else None, 'versions': versions,
            'parts': parts, 'book': first['book'], 'book_name': names[first['book']], 'chapter': first['chapter'],
            'verses': first['verses'], 'abbrs': abbrs, 'order': order, 'numbers': bool(numbers),
            'verse_lines': bool(verse_lines), 'per_slide': int(per_slide), 'reference_own': text != shown}
    return bible_look.build_item(slides, title=shown, footer=footer, layout=layout, reference_mode=reference_mode,
                                 reference=text, meta=meta, look=settings, look_called=look if chosen_look else None)


def _bible_slides(manager, versions, parts, texts, order, per_slide, groups, verse_lines):
    """The Bible's own words on slides of per_slide verses (or the groups given)."""
    verses = [(p['book'], p['chapter'], n) for p in parts for n in p['verses']]
    if groups and len(parts) == 1:
        first = parts[0]
        groups = [[(first['book'], first['chapter'], int(n)) for n in g if int(n) in first['verses']] for g in groups]
        groups = [g for g in groups if g]
    if not groups or len(parts) > 1:
        groups = _group_verses(verses, max(0, min(12, int(per_slide))))
    starts = {(p['book'], p['chapter'], p['verses'][0]) for p in parts[1:]}
    rows = []
    for group in groups[:200]:
        row = []
        for name in versions:
            # the first verse of another chapter says so: "4:1"
            pairs = [(f'{v[1]}:{v[2]}' if v in starts else v[2], texts[name][v]) for v in group if v in texts[name]]
            if pairs:
                row.append({'lang': _bible_language(name, _version_label(manager, name)), 'verses': pairs})
        if row:
            rows.append(row)
    return bible_look.verses_to_slides(rows, order, verse_lines)


def add_bible_passage(version, book_id=None, chapter=None, verses=None, where='next', per_slide=1, numbers=True,
                      second=None, parts=None, others=None, replace=None, **options):
    """Add chosen verses to the service (or put them in the place of a passage already there: ``replace``).
    Returns the item's id, or None."""
    from . import flow
    parts = parts or [{'book': book_id, 'chapter': chapter, 'verses': verses or []}]
    service_item = make_bible_item(version, parts, others=others or ([second] if second else []),
                                   per_slide=per_slide, numbers=numbers, **options)
    if service_item is None:
        return None
    if replace:
        _, old = _find(replace)
        if old is None:
            return None
        with flow.step(f'Change “{flow.shown_title(old)}”'):
            flow.replace_item(old, service_item)
            service_item.theme = bible_look.theme_of(service_item.data_string[bible_look.DATA_KEY].get('look_name'))
        bible_look.refresh_items([service_item])
        return str(service_item.unique_identifier)
    manager_ui = _registry().get('service_manager')
    flow.add_items(lambda position: manager_ui.add_service_item(service_item, position=position), where,
                   f'Add “{service_item.title}”')
    item_id = str(service_item.unique_identifier)
    if where == 'now':
        go_live(item_id, 0)
    return item_id


def edit_bible_item(item_id, slides, layout=None, reference_mode=None, reference=None, look=False):
    """Change the slides (and how they are laid out) of a Bible passage of ours already in the service.
    look: a saved look's name, None for the usual look, False to leave it."""
    from . import flow
    index, service_item = _find(item_id)
    if service_item is None:
        live = _registry().get('live_controller').service_item
        if live is not None and str(live.unique_identifier) == str(item_id):
            service_item = live
    if service_item is None or not bible_look.is_ours(service_item):
        return None
    slides = bible_look.clean_slides(slides)
    if not slides:
        return False
    data = service_item.data_string[bible_look.DATA_KEY]
    with flow.step(f'Change “{flow.shown_title(service_item)}”'):
        data['slides'] = slides
        if layout in ('stacked', 'side'):
            data['layout'] = layout
        if not data.get('footer'):  # added by an older ALLive: the versions' copyright lines are looked up again
            plugin = _bibles_plugin()
            names = [n for n in (data.get('version'), data.get('second')) if n]
            data['footer'] = [data.get('reference', '')] + [c for c in dict.fromkeys(
                _copyright(plugin.manager, name) for name in names if plugin) if c]
        if reference is not None and ' '.join(str(reference).split()):
            data['reference'] = ' '.join(str(reference).split())[:200]
            data['footer'][0] = data['reference']
            data['reference_own'] = data['reference'] != service_item.title
        if reference_mode in ('footer', 'slide', 'off'):
            data['reference_mode'] = reference_mode
        service_item.raw_footer = list(data['footer']) if data.get('reference_mode') == 'footer' else []
        service_item.footer_html = ''
        if look is False:
            bible_look.fill_item(service_item)
        else:
            bible_look.use_look(service_item, look)
        _registry().get('service_manager').set_modified()
    bible_look.refresh_items([service_item])
    return True


def _look_pictures():
    """Pictures in OpenLP's Images library, to use behind Bible passages."""
    from . import library
    try:
        found = library.browse('images') or {'items': []}
    except Exception:
        log.debug('Sunday Prep Live: pictures not listed', exc_info=True)
        return []
    return sorted(({'id': i['id'], 'name': i['name']} for i in found['items']), key=lambda i: i['name'].lower())[:500]


def bible_look_info():
    """The look, the HTML it draws with, and the fonts to choose from."""
    look = bible_look.load_look()
    installed = []
    try:
        if 'PySide6' in sys.modules:
            from PySide6.QtGui import QFontDatabase
            families = QFontDatabase.families()
        else:
            from PyQt5.QtGui import QFontDatabase
            families = QFontDatabase().families()
        installed = sorted({str(f) for f in families if not str(f).startswith('.')})[:600]
    except Exception:
        log.debug('Sunday Prep Live: installed fonts not listed', exc_info=True)
    theme = None
    try:
        data = _registry().get('theme_manager').get_theme_data(bible_look.THEME_NAME)
        theme = {'width': data.font_main_width, 'height': data.font_main_height, 'x': data.font_main_x,
                 'y': data.font_main_y, 'override': bool(data.font_main_override)}
    except Exception:
        pass
    return {'look': look, 'defaults': bible_look.DEFAULT_LOOK, 'tags': bible_look.tag_html(look),
            'saved': [{'name': name, 'look': saved, 'tags': bible_look.tag_html(saved)}
                      for name, saved in sorted(bible_look.saved_looks().items(), key=lambda kv: kv[0].lower())],
            'pictures': _look_pictures(),
            'fonts': {'english': bible_look.ENGLISH_FONTS, 'khmer': bible_look.KHMER_FONTS,
                      'installed': installed},
            'theme': theme}


def set_bible_look(look, abbreviations=None):
    if abbreviations is not None:
        bible_look.save_abbreviations(abbreviations)
    bible_look.apply_look(look)
    return bible_look_info()


# ----- pre-roll from the Sunday folder, when the service has none ----------------------------------------------

def preroll_images():
    """This week's announcement pictures in the Sunday folder (the same ones Prepare this Sunday would use)."""
    folder = _state['folder']()
    if folder is None or not Path(str(folder)).is_dir():
        return None, []
    from .autorun import service_name
    from .builder import ANNOUNCEMENTS
    from .folders import find_images
    try:
        current = _registry().get('service_manager').file_name()
        service = service_name(Path(str(current))) if current else None
    except Exception:
        service = None
    root = Path(str(folder))
    images = find_images(root / ANNOUNCEMENTS.folder, None, service)
    if not images and ANNOUNCEMENTS.old_folder:
        images = find_images(root / ANNOUNCEMENTS.old_folder, None, service)
    return root / ANNOUNCEMENTS.folder, images


def start_preroll(slide=0):
    """Put the announcement loop at the top of the service (or use the one already there) and start it."""
    from .builder import ANNOUNCEMENTS, find_existing
    manager = _registry().get('service_manager')
    existing = find_existing(manager.service_items, ANNOUNCEMENTS)
    if existing < 0:
        _, images = preroll_images()
        if not images:
            return None
        from .openlp_items import make_image_item
        delay = int(_registry().get('settings').value('sunday_prep/loop delay') or 8)
        from . import flow
        with flow.step('Add the announcements'):
            manager.add_service_item(make_image_item(images, ANNOUNCEMENTS.title, True, delay), position=0)
        existing = find_existing(manager.service_items, ANNOUNCEMENTS)
    if existing < 0:
        return None
    item = manager.service_items[existing]['service_item']
    item_id = str(item.unique_identifier)
    go_live(item_id, max(0, min(int(slide), len(item.slides) - 1)))
    return item_id


def set_loop_seconds(item_id, seconds, every=False):
    """
    How long each slide of a looping item stays up (main thread). ``every``: all the loops in this service, and the
    loops Sunday Prep makes from now on. A loop that is playing now carries on at the new speed.
    """
    seconds = max(2, min(int(seconds), 300))
    registry = _registry()
    manager = registry.get('service_manager')
    changed = []
    for entry in manager.service_items:
        item = entry['service_item']
        loops = bool(getattr(item, 'timed_slide_interval', 0)) or getattr(item, 'auto_play_slides_loop', False)
        if str(item.unique_identifier) == str(item_id) or (every and loops):
            item.timed_slide_interval = seconds
            changed.append(item)
    if not changed:
        return 0
    if every:
        registry.get('settings').setValue('sunday_prep/loop delay', seconds)
    manager.set_modified(True)
    live = registry.get('live_controller')
    on_screen = live.service_item
    if on_screen is not None and any(i.unique_identifier == on_screen.unique_identifier for i in changed):
        try:
            live.service_item.timed_slide_interval = seconds
            live.delay_spin_box.setValue(seconds)
            if live.play_slides_loop.isChecked() or live.play_slides_once.isChecked():
                live.on_stop_loop()
                live.on_toggle_loop()  # restart the timer at the new speed
        except Exception:
            log.exception('Sunday Prep Live: loop speed not applied to the live loop')
    return len(changed)


# ----- live video (OpenLP 3.1's web API has no media control) ----------------------------------------------------

def _live_video():
    """(media_controller, live_controller) when the live item is a video/audio file, else (None, None)."""
    registry = _registry()
    live = registry.get('live_controller')
    item = getattr(live, 'service_item', None) if live is not None else None
    if item is None or not item.is_media():
        return None, None
    return registry.get('media_controller'), live


def media_state():
    """Where the live video is: playing or not, position and length in milliseconds, volume, loop."""
    media, live = _live_video()
    if live is None:
        return {'video': False}
    info = live.media_info
    position = int(getattr(info, 'timer', 0) or 0)
    player = getattr(live, 'vlc_media_player', None)
    try:
        if player is not None and player.get_time() >= 0:
            position = int(player.get_time())
    except Exception:
        pass
    length = int(getattr(info, 'end_time', 0) or getattr(info, 'length', 0) or 0)
    start = int(getattr(info, 'start_time', 0) or 0)
    try:
        from openlp.core.ui.media import get_volume, is_looping_playback
        volume, loop = int(get_volume(live) or 0), bool(is_looping_playback(live))
    except Exception:
        volume, loop = None, False
    return {'video': True, 'playing': bool(getattr(info, 'is_playing', False)),
            'position': max(0, min(position, length) if length else position), 'start': start, 'length': length,
            'volume': volume, 'loop': loop, 'id': str(live.service_item.unique_identifier)}


def media_action(action, value=None):
    """play | pause | stop | seek (ms) | volume (0-100) | loop on the live video. False when nothing to control."""
    media, live = _live_video()
    if live is None or media is None:
        return False
    if action == 'play':
        return media.media_play(live) is not False
    if action == 'pause':
        return bool(media.media_pause(live))
    if action == 'stop':
        return bool(media.media_stop(live))
    if action == 'seek':
        length = int(getattr(live.media_info, 'end_time', 0) or 0)
        target = max(0, int(value))
        media.media_seek(live, min(target, length) if length else target)
        return True
    if action == 'volume':
        media.media_volume(live, max(0, min(100, int(value))))
        return True
    if action == 'loop':
        from openlp.core.ui.media import is_looping_playback
        on = (not is_looping_playback(live)) if value is None else bool(value)
        # remembered for this video (saved in the service file), not for every video
        return set_item_loop(str(live.service_item.unique_identifier), on)
    return False


def _capability(name):
    from openlp.core.lib.serviceitem import ItemCapabilities
    return getattr(ItemCapabilities, name)


# ----- the web endpoints -----------------------------------------------------------------------------------------

def good_place(where):
    """'next', 'end', 'at:3', or 'after:' / 'before:' / 'under:' an item's id."""
    return bool(re.fullmatch(r'next|end|at:\d{1,4}|(after|before|under):[0-9a-fA-F-]{1,40}', str(where)))


def _blueprint():
    from flask import Blueprint, Response, abort, jsonify, request
    from openlp.core.api.lib import login_required

    views = Blueprint('sunday-prep-live', __name__)

    @views.before_request
    def roles_guard():
        # Roles: with PINs set in Settings, another device needs the operator PIN to change things (the presenter PIN
        # only moves slides and plays videos); without a PIN it can look but not touch. The church computer itself
        # is always the operator.
        if request.method != 'POST':
            return None
        role = request_role()
        if role == 'operator' or (role == 'presenter' and request.path.rstrip('/').endswith(PRESENTER_ALLOWED)):
            return None
        return jsonify({'error': 'This device can only watch. Enter the operator PIN (top left) to control.'
                        if role == 'viewer' else 'The presenter PIN can move slides only.'}), 403

    @views.route('/role')
    def role_route():
        return jsonify({'role': request_role(), 'pins': roles_configured()})

    def active():
        if not _state['active']():
            abort(404)

    @views.before_app_request
    def keep_openlp_behind():
        # a remote (Abundant Life Live, a phone, the stage screen) changing what's shown: OpenLP stays behind
        if request.method == 'POST':
            try:
                from . import quiet_loops
                quiet_loops.quiet_for()
            except Exception:
                pass

    @views.route('/status')
    def status():
        active()
        settings = _registry().get('settings_thread')
        data = {'church': 'Abundant Life', 'stage': STAGE_NAME,
                'api_port': settings.value('api/port'), 'ws_port': settings.value('api/websocket port'),
                'login_required': bool(settings.value('api/authentication enabled')),
                'bible_version': str(settings.value('bibles/primary bible') or ''), 'lan': lan_address()}
        if _state['status'] is not None:
            try:
                data.update(_state['status']())
            except Exception:
                log.exception('Sunday Prep Live: status')
        return jsonify(data)

    @views.route('/service')
    def service():
        active()
        return jsonify(on_main(describe_service))

    @views.route('/item/<item_id>')
    def item(item_id):
        active()
        data = on_main(lambda: describe_item(item_id))
        if data is None:
            abort(404)
        from openlp.core.common.json import OpenLPJSONEncoder
        import json
        return Response(json.dumps(data, cls=OpenLPJSONEncoder), mimetype='application/json')

    @views.route('/slide/<item_id>/<int:index>')
    def slide(item_id, index):
        # a plain picture (like OpenLP's own /api/v2/core/live-image), so <img> can load it without a token
        active()
        path = on_main(lambda: slide_file(item_id, index))
        if path is None:
            abort(404)
        return picture_response(path, request.args.get('w'))

    @views.route('/projector-preview')
    def projector_preview_route():
        # what the projector shows now, small, for the Live screen's Projector box
        active()
        data = on_main(projector_preview)
        if data == 'wait':
            return Response(status=202)
        if data is None:
            return Response(status=204)
        response = Response(data, mimetype='image/jpeg')
        response.headers['Cache-Control'] = 'no-store'
        return response

    @views.route('/bible/versions')
    def bible_versions_route():
        active()
        return jsonify(on_main(bible_versions))

    @views.route('/bible/books')
    def bible_books_route():
        active()
        version = request.args.get('version', '')
        books = on_main(lambda: bible_books(version))
        if books is None:
            abort(404)
        return jsonify(books)

    @views.route('/bible/chapter')
    def bible_chapter_route():
        active()
        version = request.args.get('version', '')
        try:
            book_id, chapter = int(request.args.get('book', '')), int(request.args.get('chapter', ''))
        except ValueError:
            abort(400)
        data = on_main(lambda: bible_chapter(version, book_id, chapter))
        if data is None:
            abort(404)
        return jsonify(data)

    @views.route('/bible/passage')
    def bible_passage_route():
        # what a typed reference means: "John 3:16-4:2; Rom 8:28" -> its chapters and verses
        active()
        version, text = request.args.get('version', ''), request.args.get('text', '')[:300]
        try:
            return jsonify(on_main(lambda: bible_passage(version, text)))
        except ValueError as error:
            return jsonify({'error': str(error)})

    @views.route('/bible/find')
    def bible_find_route():
        active()
        version, text = request.args.get('version', ''), request.args.get('text', '')[:200]
        try:
            return jsonify(on_main(lambda: bible_find(version, text)))
        except ValueError as error:
            return jsonify({'error': str(error), 'verses': []})

    @views.route('/bible/looks', methods=['POST'])
    @login_required
    def bible_looks_route():
        # save a look under a name, or forget it
        active()
        data = request.get_json(silent=True) or {}
        name = str(data.get('name') or '')
        try:
            if data.get('delete'):
                if not on_main(lambda: bible_look.delete_named_look(name)):
                    abort(404)
            else:
                look = data.get('look') if isinstance(data.get('look'), dict) else {}
                name = on_main(lambda: bible_look.save_named_look(name, look))
        except ValueError as error:
            return jsonify({'error': str(error)}), 400
        return jsonify(dict(on_main(bible_look_info), name=name))

    @views.route('/library-picture')
    def library_picture():
        # a picture from OpenLP's Images library (only from there), for choosing a background
        active()
        wanted = request.args.get('id', '')
        if not on_main(lambda: any(p['id'] == wanted for p in _look_pictures())):
            abort(404)
        path = Path(wanted)
        if not path.is_file() or path.suffix.lower() not in SLIDE_TYPES:
            abort(404)
        return picture_response(path, request.args.get('w'))

    @views.route('/bible/add', methods=['POST'])
    @login_required
    def bible_add_route():
        active()
        data = request.get_json(silent=True) or {}
        try:
            parts = data.get('parts')
            if not isinstance(parts, list):
                parts = [{'book': data['book'], 'chapter': data['chapter'], 'verses': data['verses']}]
            others = data.get('versions') if isinstance(data.get('versions'), list) else [data.get('second')]
            args = dict(version=str(data['version']), parts=bible_ref.clean_parts(parts),
                        others=[str(v) for v in others if v and str(v) != str(data['version'])][:2],
                        where=str(data.get('where', 'next')), replace=str(data.get('replace') or '') or None,
                        per_slide=int(data.get('per_slide', 1)), numbers=bool(data.get('numbers', True)),
                        layout=data.get('layout'), order=data.get('order'), reference_mode=data.get('reference'),
                        reference_text=data.get('reference_text'), verse_lines=bool(data.get('verse_lines')),
                        look=str(data.get('look') or '') or None,
                        slides=data.get('slides') if isinstance(data.get('slides'), list) else None,
                        groups=[[int(n) for n in g] for g in data['groups']][:200]
                        if isinstance(data.get('groups'), list) else None)
        except (KeyError, TypeError, ValueError):
            abort(400)
        if args['where'] != 'now' and not good_place(args['where']):
            abort(400)
        item_id = on_main(lambda: add_bible_passage(**args))
        if item_id is None:
            return jsonify({'result': 'none'}), 404
        return jsonify({'result': 'added', 'id': item_id})

    @views.route('/bible/look', methods=['GET'])
    def bible_look_route():
        active()
        return jsonify(on_main(bible_look_info))

    @views.route('/bible/look', methods=['POST'])
    @login_required
    def bible_look_save_route():
        active()
        data = request.get_json(silent=True) or {}
        look = data.get('look') if isinstance(data.get('look'), dict) else {}
        abbreviations = data.get('abbreviations') if isinstance(data.get('abbreviations'), dict) else None
        return jsonify(on_main(lambda: set_bible_look(look, abbreviations)))

    @views.route('/bible/look/tags', methods=['POST'])
    def bible_look_tags_route():
        # the HTML a look would draw with, for the Live screen's preview while choosing (nothing is saved)
        active()
        data = request.get_json(silent=True) or {}
        look = bible_look.clean_look(data.get('look') if isinstance(data.get('look'), dict) else {})
        return jsonify({'look': look, 'tags': bible_look.tag_html(look)})

    @views.route('/bible/edit', methods=['POST'])
    @login_required
    def bible_edit_route():
        active()
        data = request.get_json(silent=True) or {}
        if not isinstance(data.get('slides'), list):
            abort(400)
        look = (str(data['look'] or '') or None) if 'look' in data else False
        done = on_main(lambda: edit_bible_item(str(data.get('id', '')), data['slides'], data.get('layout'),
                                               data.get('reference'), data.get('reference_text'), look))
        if done is None:
            abort(404)
        if not done:
            abort(400)
        return jsonify({'result': 'edited'})

    @views.route('/preroll')
    def preroll():
        active()
        folder, images = on_main(preroll_images)
        return jsonify({'folder': str(folder) if folder else None,
                        'files': [{'name': p.name, 'version': int(p.stat().st_mtime)} for p in images]})

    @views.route('/preroll/<int:index>')
    def preroll_picture(index):
        # a plain picture like /slide, so the tiles' <img> can load it
        active()
        _, images = on_main(preroll_images)
        if index < 0 or index >= len(images) or images[index].suffix.lower() not in SLIDE_TYPES:
            abort(404)
        return picture_response(images[index], request.args.get('w'))

    @views.route('/preroll/start', methods=['POST'])
    @login_required
    def preroll_start():
        active()
        data = request.get_json(silent=True) or {}
        try:
            slide = int(data.get('slide', 0))
        except (TypeError, ValueError):
            abort(400)
        item_id = on_main(lambda: start_preroll(slide))
        if item_id is None:
            return jsonify({'result': 'none'}), 404
        return jsonify({'result': 'started', 'id': item_id})

    @views.route('/media')
    def media():
        active()
        return jsonify(on_main(media_state))

    @views.route('/media', methods=['POST'])
    @login_required
    def media_control():
        active()
        data = request.get_json(silent=True) or {}
        action = str(data.get('action', ''))
        if action not in ('play', 'pause', 'stop', 'seek', 'volume', 'loop'):
            abort(400)
        value = data.get('value')
        if action in ('seek', 'volume'):
            try:
                value = int(value)
            except (TypeError, ValueError):
                abort(400)
        if not on_main(lambda: media_action(action, value)):
            return jsonify({'result': 'nothing to control'}), 409
        return jsonify(on_main(media_state))

    @views.route('/video-loop', methods=['POST'])
    @login_required
    def video_loop():
        active()
        data = request.get_json(silent=True) or {}
        if not on_main(lambda: set_item_loop(str(data.get('id', '')), bool(data.get('on')))):
            abort(404)
        return jsonify({'loop': bool(data.get('on'))})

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
        live = _registry().get('live_controller').service_item
        if on_main(lambda: _find(item_id)[0]) < 0 and (live is None or str(live.unique_identifier) != item_id):
            abort(404)  # it was taken out of the service
        _state['bridge'].go(item_id, slide)
        return '', 204

    @views.route('/step', methods=['POST'])
    @login_required
    def slideshow_step():
        """NEXT and BACK in a live PowerPoint or Keynote: one animation or slide, never out of the item."""
        active()
        data = request.get_json(silent=True) or {}
        if data.get('action') not in ('next', 'previous'):
            abort(400)
        from . import slideshow
        moved = on_main(lambda: slideshow.step(data['action'] == 'next'))
        if moved is None:
            abort(409)
        return jsonify({'moved': moved})

    @views.route('/loop', methods=['POST'])
    @login_required
    def loop_speed():
        active()
        data = request.get_json(silent=True) or {}
        try:
            seconds = int(data.get('seconds', 0))
        except (TypeError, ValueError):
            abort(400)
        if seconds < 2 or seconds > 300:
            abort(400)
        changed = on_main(lambda: set_loop_seconds(str(data.get('id', '')), seconds, bool(data.get('all'))))
        return jsonify({'changed': changed, 'seconds': seconds})

    @views.route('/add', methods=['POST'])
    @login_required
    def add():
        active()
        data = request.get_json(silent=True) or {}
        plugin = str(data.get('plugin', ''))
        where = str(data.get('where', 'next'))
        if 'position' in data:
            try:
                where = 'at:' + str(max(0, int(data['position'])))
            except (TypeError, ValueError):
                abort(400)
        if plugin not in ADDABLE or not good_place(where) or data.get('id') in (None, ''):
            abort(400)
        _state['bridge'].add(plugin, str(data['id']), where)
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

    @views.route('/flow', methods=['GET'])
    def flow_state():
        active()
        from . import flow
        return jsonify({'history': on_main(flow.history)})

    @views.route('/flow', methods=['POST'])
    @login_required
    def flow_route():
        active()
        from . import flow
        data = request.get_json(silent=True) or {}
        if data.get('where') and not good_place(str(data['where'])):
            abort(400)
        try:
            return jsonify(on_main(lambda: flow.run(data)))
        except (ValueError, TypeError) as error:
            return jsonify({'error': str(error)}), 400

    @views.route('/service-items')
    def service_items_route():
        # what is in another service file, for copying from it
        active()
        from . import flow
        wanted = request.args.get('id', '')
        try:
            return jsonify(on_main(lambda: flow.look_inside(wanted)))
        except ValueError as error:
            return jsonify({'error': str(error)}), 400

    @views.route('/sections', methods=['POST'])
    @login_required
    def sections():
        active()
        data = request.get_json(silent=True) or {}
        breaks = data.get('breaks')
        if not isinstance(breaks, list) or len(breaks) > 500:
            abort(400)
        changed = on_main(lambda: set_sections(breaks, bool(data.get('clear_others'))))
        return jsonify({'changed': changed})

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

    @views.route('/songs')
    def songs():
        active()
        rev = on_main(song_rev)
        if rev and rev == request.args.get('have'):
            return jsonify({'same': True, 'rev': rev, 'available': True})
        songs = on_main(song_catalog)
        if songs is None:
            return jsonify({'songs': [], 'folders': [], 'available': False})
        return jsonify({'songs': songs, 'folders': on_main(song_folders), 'available': True, 'rev': rev})

    @views.route('/folder', methods=['POST'])
    @login_required
    def folder():
        active()
        wanted = str((request.get_json(silent=True) or {}).get('name', ''))  # read here: the main thread has no request
        name = on_main(lambda: create_folder(wanted))
        if not name:
            abort(400)
        return jsonify({'name': name})

    @views.route('/file-song', methods=['POST'])
    @login_required
    def file_song_route():
        active()
        data = request.get_json(silent=True) or {}
        try:
            song_id = int(data.get('id'))
        except (TypeError, ValueError):
            abort(400)
        if not on_main(lambda: file_song(song_id, str(data.get('folder', '')), bool(data.get('add', True)))):
            abort(404)
        return '', 204

    @views.route('/new-song', methods=['POST'])
    @login_required
    def new_song():
        active()
        if not on_main(open_song_editor):
            abort(404)
        return '', 204

    @views.route('/upload-presentation', methods=['POST'])
    @login_required
    def upload_presentation():
        active()
        upload = request.files.get('file')
        if upload is None or not upload.filename:
            abort(400)
        if (request.content_length or 0) > UPLOAD_LIMIT:
            return jsonify({'result': 'too-big'}), 413
        name = Path(upload.filename.replace('\\', '/')).name.strip()
        name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '', name).lstrip('.') or 'Presentation.pdf'
        if Path(name).suffix.lower() not in PRESENTATION_SUFFIXES:
            return jsonify({'result': 'unsupported', 'types': on_main(presentation_types)}), 415
        folder = presentation_folder()
        folder.mkdir(parents=True, exist_ok=True)
        target = _upload_target(folder, name)
        upload.save(str(target))
        result = on_main(lambda: register_presentation(target))
        if result in ('off', 'unsupported'):
            target.unlink(missing_ok=True)
            return jsonify({'result': result, 'types': on_main(presentation_types)}), 415
        return jsonify({'result': result, 'id': str(target), 'name': target.name})

    # ----- libraries: folders inside folders, and many files at once (library.py) -----
    from . import library

    def _json():
        return request.get_json(silent=True) or {}

    @views.route('/library/<plugin_name>')
    def library_browse(plugin_name):
        active()
        if plugin_name not in library.FOLDER_PLUGINS:
            abort(404)
        data = on_main(lambda: library.browse(plugin_name))
        if data is None:
            return jsonify({'available': False, 'folders': [], 'items': []})
        data['available'] = True
        return jsonify(data)

    @views.route('/library/<plugin_name>/folder', methods=['POST'])
    @login_required
    def library_folder(plugin_name):
        active()
        data = _json()
        name, parent = data.get('name', ''), data.get('parent')
        if plugin_name == 'songs':
            path = library.song_folder_path(parent, name)
            made = on_main(lambda: create_folder(path)) if path else None
            return (jsonify({'id': made, 'name': made}), 200) if made else ('', 400)
        folder_id = on_main(lambda: library.make_folder(plugin_name, name, parent))
        if folder_id is None:
            abort(400)
        return jsonify({'id': folder_id, 'name': library.clean_name(name)})

    @views.route('/library/<plugin_name>/rename', methods=['POST'])
    @login_required
    def library_rename(plugin_name):
        active()
        data = _json()
        if plugin_name == 'songs':
            new = on_main(lambda: library.rename_song_folder(data.get('id'), data.get('name')))
            return jsonify({'id': new}) if new else ('', 400)
        if not on_main(lambda: library.rename_folder(plugin_name, data.get('id'), data.get('name'))):
            abort(400)
        return '', 204

    @views.route('/library/<plugin_name>/delete-folder', methods=['POST'])
    @login_required
    def library_delete_folder(plugin_name):
        active()
        folder_id = _json().get('id')
        if plugin_name == 'songs':
            done = on_main(lambda: library.delete_song_folder(folder_id))
        else:
            done = on_main(lambda: library.delete_folder(plugin_name, folder_id))
        if not done:
            abort(404)
        return '', 204

    @views.route('/library/<plugin_name>/move', methods=['POST'])
    @login_required
    def library_move(plugin_name):
        active()
        data = _json()
        items = [str(i) for i in (data.get('items') or [])][:500]
        folders = list(data.get('folders') or [])[:500]
        moved = on_main(lambda: library.move(plugin_name, items, folders, data.get('to')))
        return jsonify({'moved': moved})

    @views.route('/library/upload', methods=['POST'])
    @login_required
    def library_upload():
        """One file (the Live screen sends several one after another), into the library and folder asked for."""
        active()
        upload = request.files.get('file')
        if upload is None or not upload.filename:
            abort(400)
        if (request.content_length or 0) > UPLOAD_LIMIT:
            return jsonify({'result': 'too-big'}), 413
        wanted = request.form.get('plugin') or None
        folder = request.form.get('folder') or None
        name = Path(upload.filename.replace('\\', '/')).name.strip()
        name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '', name).lstrip('.') or 'File'
        plugin_name = on_main(lambda: library.plugin_for_file(name, wanted))
        if plugin_name is None:
            return jsonify({'result': 'unsupported', 'name': name}), 415
        if plugin_name == 'songs':
            target = Path(tempfile.mkdtemp(prefix='sunday-prep-song-')) / name
            upload.save(str(target))
            try:
                saved = on_main(lambda: library.import_song_file(target, folder if wanted == 'songs' else ''))
            except ValueError as error:
                return jsonify({'result': 'not-a-song', 'name': name, 'message': str(error)}), 422
            finally:
                shutil.rmtree(target.parent, ignore_errors=True)
            return jsonify({'result': 'added', 'plugin': 'songs', 'id': saved['id'], 'name': saved['title'],
                            'duplicates': len(saved.get('duplicates') or [])})
        store = library.storage_folder(plugin_name)
        store.mkdir(parents=True, exist_ok=True)
        target = _upload_target(store, name)
        upload.save(str(target))
        folder_for = folder if plugin_name == wanted else None  # a picture sent to Videos goes to Images' top
        result = on_main(lambda: library.add_file(plugin_name, target, folder_for))
        if result in ('off', 'unsupported'):
            target.unlink(missing_ok=True)
            return jsonify({'result': result, 'name': name}), 415
        return jsonify({'result': result, 'plugin': plugin_name, 'id': str(target), 'name': target.name})

    @views.route('/services')
    def services():
        active()
        return jsonify(on_main(list_services))

    @views.route('/open-service', methods=['POST'])
    @login_required
    def open_service_route():
        active()
        label = str((request.get_json(silent=True) or {}).get('label', ''))
        if not label:
            abort(400)
        return jsonify({'result': on_main(lambda: open_service(label))})

    from . import projector
    projector.add_routes(views, active)
    _bible_file_routes(views, active)
    _song_file_routes(views, active)
    _claude_routes(views, active)
    _setlist_routes(views, active)
    _band_routes(views, active)
    _recovery_routes(views, active)
    _control_routes(views, active)
    from . import theme_design
    theme_design.add_routes(views, active)
    speaker.add_routes(views, active, on_main)
    return views


def _timings_path():
    from openlp.core.common.applocation import AppLocation
    return AppLocation.get_directory(AppLocation.DataDir) / 'sunday_prep' / 'timings.json'


def _timings():
    """Rehearsal timings: {song id: [{'slide': n, 'at': ms from the start of the song}]}"""
    import json
    try:
        data = json.loads(_timings_path().read_text(encoding='utf-8'))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_timings(data):
    import json
    path = _timings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(data), encoding='utf-8')
    tmp.replace(path)


def _history():
    from openlp.core.common.applocation import AppLocation
    from .setlist import SongHistory
    return SongHistory(AppLocation.get_directory(AppLocation.DataDir) / 'sunday_prep' / 'song_history.json')


def _setlist_routes(views, active):
    """The set list builder: songs with when they were last played, matching a pasted list, adding to the service."""
    from flask import jsonify, request
    from openlp.core.api.lib import login_required
    from . import setlist

    @views.route('/setlist/songs')
    def setlist_songs():
        active()
        library = on_main(song_library)
        played = _history().summary()
        songs = []
        for song_id, title, alternate in library:
            seen = played.get(setlist.norm(title)) or (played.get(setlist.norm(alternate)) if alternate else None) or {}
            songs.append({'id': song_id, 'title': title, 'last': seen.get('last'), 'days': seen.get('days'),
                          'year': seen.get('year', 0), 'total': seen.get('total', 0)})
        return jsonify({'songs': songs})

    @views.route('/setlist/played', methods=['POST'])
    @login_required
    def setlist_played():
        active()
        title = str((request.get_json(silent=True) or {}).get('title', ''))
        return jsonify({'recorded': _history().record(title)})

    @views.route('/setlist/match', methods=['POST'])
    @login_required
    def setlist_match():
        active()
        text = str((request.get_json(silent=True) or {}).get('text', ''))[:20000]
        return jsonify({'lines': setlist.match_lines(text, on_main(song_library))})

    @views.route('/setlist/add', methods=['POST'])
    @login_required
    def setlist_add():
        active()
        data = request.get_json(silent=True) or {}
        ids = [int(i) for i in data.get('ids', []) if str(i).isdigit()]
        where = str(data.get('where') or 'next')
        where = where if good_place(where) else 'next'
        return jsonify({'added': on_main(lambda: add_songs(ids, where))})


def band_pack_html(items, when):
    """band.html with its style, script and this Sunday's songs inside it: one file that works offline at home."""
    import html as html_lib
    import json
    folder = FILES
    page = (folder / 'band.html').read_text(encoding='utf-8')
    css = (folder / 'band.css').read_text(encoding='utf-8')
    script = (folder / 'band.js').read_text(encoding='utf-8')
    data = json.dumps({'items': items, 'when': when}, ensure_ascii=False).replace('</', '<\\/')
    page = page.replace('<link rel="stylesheet" href="band.css">', '<style>\n' + css + '\n</style>')
    script = script.replace('</script', '<\\/script')
    page = page.replace('<script src="band.js"></script>',
                        '<script>window.BAND_PACK = ' + data + ';</script>\n<script>\n' + script + '\n</script>')
    return page.replace('<title>Band</title>', '<title>Band pack · ' + html_lib.escape(when) + '</title>')


def _band_routes(views, active):
    """Band view: the service's songs with chords for musicians, a chart editor, and a take-home copy."""
    from flask import Response, jsonify, request
    from openlp.core.api.lib import login_required
    from . import band, band_names
    from .folders import upcoming_sunday
    from .lyrics import parse_lyrics

    def answer(work):
        active()
        try:
            return jsonify(work(request.get_json(silent=True) or {}))
        except ValueError as error:
            return jsonify({'error': str(error)}), 400
        except Exception as error:
            log.exception('Sunday Prep band')
            return jsonify({'error': f'Something went wrong: {error}'}), 500

    @views.route('/band/set')
    def band_set():
        active()
        return jsonify({'items': on_main(band.service_set), 'now': on_main(band.now)})

    @views.route('/band/now')
    def band_now():
        active()
        return jsonify(on_main(band.now))

    @views.route('/band/chart-preview', methods=['POST'])
    def band_chart_preview():
        def work(data):
            parsed = parse_lyrics(str(data.get('text', ''))[:50000], keep_chords=True)
            return {'sections': [{'tag': tag, 'name': band.tag_name(tag), 'lines': text.splitlines()}
                                 for tag, text in parsed.verses],
                    'order': parsed.order, 'notes': parsed.notes}
        return answer(work)

    @views.route('/band/chart', methods=['POST'])
    @login_required
    def band_chart():
        return answer(lambda data: on_main(lambda: band.save_chart(int(data.get('song_id', 0)),
                                                                   str(data.get('text', ''))[:50000])))

    @views.route('/band/tempo', methods=['POST'])
    @login_required
    def band_tempo():
        return answer(lambda data: on_main(lambda: band.set_tempo(int(data.get('song_id', 0)), data.get('bpm'),
                                                                  str(data.get('time', '')))))

    @views.route('/band/name')
    def band_name():
        active()
        path = band_names.find(str(request.args.get('title', '')))
        if path is None:
            return jsonify({'error': 'That song\'s name isn\'t recorded.'}), 404
        return Response(path.read_bytes(), mimetype='audio/wav')

    @views.route('/band/name', methods=['POST'])
    @login_required
    def band_name_save():
        def work(data):
            title, sound = str(data.get('title', '')), str(data.get('sound') or '')
            if not sound:
                band_names.remove(title)
                return {'spoken': ''}
            if len(sound) > band_names.BIGGEST * 2:
                raise ValueError('that recording is too long')
            return {'spoken': band_names.version(band_names.save(title, base64.b64decode(sound)))}
        return answer(work)

    @views.route('/band/practice', methods=['POST'])
    @login_required
    def band_practice():
        return answer(lambda data: on_main(lambda: band.set_practice_link(int(data.get('song_id', 0)),
                                                                          str(data.get('url', ''))[:500])))

    @views.route('/band/pack')
    def band_pack():
        active()
        sunday = upcoming_sunday()
        when = f'{sunday:%A} {sunday.day} {sunday:%B %Y}'
        items = on_main(band.service_set)
        for item in items:  # the file has to work without the church computer, so the names go inside it
            path = band_names.find(item['title']) if item.get('spoken') else None
            item['sound'] = base64.b64encode(path.read_bytes()).decode('ascii') if path else ''
        page = band_pack_html(items, when)
        name = f'Band pack {sunday:%Y-%m-%d}.html'
        return Response(page, mimetype='text/html',
                        headers={'Content-Disposition': f'attachment; filename="{name}"'})


def _control_routes(views, active):
    """Full control without OpenLP's window: service files, song editing, custom slides, messages."""
    from flask import jsonify, request
    from openlp.core.api.lib import login_required
    from . import camera, control, pjlink, song_edit, sync

    def answer(work):
        active()
        try:
            return jsonify(work(request.get_json(silent=True) or {}))
        except ValueError as error:
            return jsonify({'error': str(error)}), 400
        except Exception as error:
            log.exception('Sunday Prep control')
            return jsonify({'error': f'Something went wrong: {error}'}), 500

    sync.add_routes(views, answer)
    camera.add_routes(views, answer, login_required, on_main)
    pjlink.add_routes(views, answer, login_required, on_main)

    @views.route('/service-file')
    def service_file_state():
        active()
        return jsonify(on_main(control.service_state))

    @views.route('/service-file/save', methods=['POST'])
    @login_required
    def service_file_save():
        def work(data):
            name, replace = str(data.get('name') or '') or None, bool(data.get('replace'))
            saved = on_main(lambda: control.save_service(name, replace))
            if saved == 'exists':
                return {'exists': name}
            if not saved:
                raise ValueError('OpenLP couldn\'t save the service (a file may be missing)')
            return {'saved': saved}
        return answer(work)

    @views.route('/service-file/new', methods=['POST'])
    @login_required
    def service_file_new():
        return answer(lambda data: {'result': on_main(lambda: control.new_service(bool(data.get('discard'))))})

    @views.route('/service-file/open', methods=['POST'])
    @login_required
    def service_file_open():
        def work(data):
            wanted, discard = str(data.get('id', '')), bool(data.get('discard'))
            return {'result': on_main(lambda: control.open_service_file(wanted, discard))}
        return answer(work)

    @views.route('/song-edit/<int:song_id>')
    def song_edit_get(song_id):
        item_id = request.args.get('item') or None
        return answer(lambda data: on_main(lambda: song_edit.song_for_editing(song_id, item_id)))

    @views.route('/song-edit', methods=['POST'])
    @login_required
    def song_edit_save():
        def work(data):
            saved = on_main(lambda: song_edit.save_song(data))
            sync.nudge()
            return saved
        return answer(work)

    @views.route('/song-edit/themes')
    def song_edit_themes():
        return answer(lambda data: {'themes': on_main(song_edit.theme_names)})

    @views.route('/song-edit/split', methods=['POST'])
    def song_edit_split():
        return answer(lambda data: song_edit.split_text(data.get('text'), data.get('chords')))

    @views.route('/song-edit/preview', methods=['POST'])
    def song_edit_preview():
        return answer(lambda data: on_main(lambda: song_edit.preview(data)))

    @views.route('/song-edit/library-words', methods=['POST'])
    @login_required
    def song_edit_library_words():
        return answer(lambda data: on_main(lambda: song_edit.use_library_words(str(data.get('item', '')))))

    @views.route('/song-edit/<int:song_id>/versions')
    def song_edit_versions(song_id):
        return answer(lambda data: {'versions': on_main(lambda: song_edit.versions(song_id))})

    @views.route('/song-delete', methods=['POST'])
    @login_required
    def song_delete():
        return answer(lambda data: on_main(lambda: song_edit.delete_song(int(data.get('id', 0)))))

    @views.route('/songs-deleted')
    def songs_deleted():
        return answer(lambda data: {'songs': on_main(song_edit.deleted_songs)})

    @views.route('/songs-deleted', methods=['POST'])
    @login_required
    def songs_restore():
        return answer(lambda data: on_main(lambda: song_edit.restore_deleted(int(data.get('index', -1)))))

    @views.route('/custom-slides/<int:custom_id>')
    def custom_slides_get(custom_id):
        return answer(lambda data: on_main(lambda: song_edit.custom_for_editing(custom_id)))

    @views.route('/custom-slides', methods=['POST'])
    @login_required
    def custom_slides():
        def work(data):
            where = str(data.get('where') or 'next')
            return on_main(lambda: song_edit.save_custom(dict(data, where=where if good_place(where) else 'next')))
        return answer(work)

    @views.route('/theme-edit/<path:name>')
    def theme_edit_get(name):
        return answer(lambda data: on_main(lambda: control.theme_for_editing(name)))

    @views.route('/theme-edit', methods=['POST'])
    @login_required
    def theme_edit_save():
        return answer(lambda data: on_main(lambda: control.save_theme_edit(
            str(data.get('name', '')), data.get('fields') or {}, str(data.get('new_name') or '') or None)))

    @views.route('/settings')
    def settings_get():
        def work(data):
            if _state['settings'] is None:
                raise ValueError('settings aren\'t available')
            return dict(on_main(_state['settings']['get']), screens=on_main(control.screens))
        return answer(work)

    @views.route('/settings', methods=['POST'])
    @login_required
    def settings_set():
        def work(data):
            name, value = str(data.get('name', '')), data.get('value')
            if name == 'screen':
                return {'note': on_main(lambda: control.set_projector_screen(int(value)))}
            if _state['settings'] is None:
                raise ValueError('settings aren\'t available')
            return {'note': on_main(lambda: _state['settings']['set'](name, value))}
        return answer(work)

    @views.route('/backup')
    def backup_get():
        from . import backup
        return answer(lambda data: {'last': on_main(lambda: backup.backup_status(_state['folder']()))})

    @views.route('/backup', methods=['POST'])
    @login_required
    def backup_now():
        from . import backup
        return answer(lambda data: {'last': on_main(lambda: backup.openlp_backup(_state['folder'](), force=True))})

    @views.route('/report/songs')
    def report_songs():
        from datetime import date
        from flask import Response
        from . import backup
        active()
        try:
            start = date.fromisoformat(request.args.get('from', ''))
            end = date.fromisoformat(request.args.get('to', ''))
        except ValueError:
            return jsonify({'error': 'choose the dates'}), 400
        text = backup.songs_report(_history().load(), on_main(backup.library_for_report), start, end)
        name = f'Songs used {start.isoformat()} to {end.isoformat()}.csv'
        return Response('\ufeff' + text, mimetype='text/csv',
                        headers={'Content-Disposition': f'attachment; filename="{name}"'})

    @views.route('/timings/<int:song_id>')
    def timings_get(song_id):
        active()
        return jsonify({'steps': _timings().get(str(song_id), [])})

    @views.route('/timings', methods=['POST'])
    @login_required
    def timings_save():
        def work(data):
            song_id = int(data.get('song_id', 0))
            steps = []
            for step in (data.get('steps') or [])[:500]:
                slide, at = int(step.get('slide', -1)), int(step.get('at', -1))
                if slide >= 0 and 0 <= at <= 30 * 60 * 1000:
                    steps.append({'slide': slide, 'at': at})
            if song_id <= 0 or len(steps) < 2:
                raise ValueError('nothing to keep: move through at least two slides while recording')
            all_timings = _timings()
            all_timings[str(song_id)] = steps
            _save_timings(all_timings)
            return {'saved': len(steps)}
        return answer(work)

    @views.route('/desktop/status')
    def desktop_status():
        from . import desktop
        active()
        return jsonify(on_main(desktop.status))

    @views.route('/desktop/hello', methods=['POST'])
    def desktop_hello():
        # the Abundant Life Live app on this computer only (never a phone on the Wi-Fi)
        from . import desktop
        from .projector import is_local_address
        active()
        if not is_local_address(request.remote_addr):
            return jsonify({'error': 'only the app on this computer'}), 403
        data = request.get_json(silent=True) or {}
        if data.get('goodbye'):
            return jsonify(on_main(desktop.goodbye))
        if data.get('show_openlp'):
            return jsonify(on_main(desktop.show_openlp))
        return jsonify(on_main(lambda: desktop.hello(bool(data.get('hide_openlp')), str(data.get('version', '')))))

    @views.route('/message', methods=['POST'])
    @login_required
    def message():
        return answer(lambda data: on_main(lambda: control.show_message(data.get('text', ''))))


def _recovery_routes(views, active):
    """After a crash: what can be put back, and putting it back."""
    from flask import jsonify, request
    from openlp.core.api.lib import login_required
    from . import recovery

    @views.route('/recovery')
    def recovery_offer():
        active()
        return jsonify({'offer': on_main(recovery.offer)})

    @views.route('/recovery/restore', methods=['POST'])
    @login_required
    def recovery_restore():
        active()
        go = bool((request.get_json(silent=True) or {}).get('go_live', True))
        try:
            return jsonify(on_main(lambda: recovery.restore(go)))
        except Exception as error:
            log.exception('Sunday Prep recovery')
            return jsonify({'restored': False, 'error': str(error)}), 500

    @views.route('/recovery/dismiss', methods=['POST'])
    @login_required
    def recovery_dismiss():
        active()
        on_main(recovery.dismiss)
        return jsonify({'ok': True})


def _bible_file_routes(views, active):
    """Adding a Bible from a file or from eBible.org, and taking one out."""
    from flask import jsonify, request
    from openlp.core.api.lib import login_required
    from . import bible_add

    def answer(work):
        active()
        try:
            return jsonify(work(request.get_json(silent=True) or {}))
        except ValueError as error:
            return jsonify({'error': str(error)}), 400
        except Exception as error:
            log.exception('Sunday Prep Bible file')
            return jsonify({'error': f'Something went wrong: {error}'}), 500

    @views.route('/bible/free')
    def bible_free():
        return answer(lambda data: {'free': bible_add.FREE})

    @views.route('/bible/read-file', methods=['POST'])
    @login_required
    def bible_read_file():
        def work(data):
            upload = request.files.get('file')
            if upload is None or not upload.filename:
                raise ValueError('Choose a file.')
            if (request.content_length or 0) > bible_files.MAX_BYTES:
                raise ValueError('This file is too big to be a Bible.')
            return bible_add.read_file(Path(upload.filename.replace('\\', '/')).name, upload.read())
        return answer(work)

    @views.route('/bible/download', methods=['POST'])
    @login_required
    def bible_download():
        return answer(lambda data: bible_add.download(str(data.get('id', ''))))

    @views.route('/bible/save', methods=['POST'])
    @login_required
    def bible_save():
        return answer(lambda data: bible_add.save(str(data.get('token', '')), data.get('name'), data.get('copyright'),
                                                  on_main))

    @views.route('/bible/remove', methods=['POST'])
    @login_required
    def bible_remove():
        return answer(lambda data: {'kept': on_main(lambda: bible_add.remove(str(data.get('name', ''))))})


def _song_file_routes(views, active):
    """Songs from and to other programs, and songs that are in the library twice (song_add.py)."""
    from flask import Response, jsonify, request
    from urllib.parse import quote
    from openlp.core.api.lib import login_required
    from . import song_add, song_files, sync

    def answer(work):
        active()
        try:
            return jsonify(work(request.get_json(silent=True) or {}))
        except ValueError as error:
            return jsonify({'error': str(error)}), 400
        except Exception as error:
            log.exception('Sunday Prep song files')
            return jsonify({'error': f'Something went wrong: {error}'}), 500

    @views.route('/song-files/read', methods=['POST'])
    @login_required
    def song_files_read():
        def work(data):
            if (request.content_length or 0) > song_files.MAX_BYTES:
                raise ValueError('That is too much for one time. Send the files in parts.')
            files = [(f.filename.replace('\\', '/'), f.read()) for f in request.files.getlist('file') if f.filename]
            if not files:
                raise ValueError('Choose a file.')
            return song_add.read(files, on_main)
        return answer(work)

    @views.route('/song-files/look', methods=['POST'])
    def song_files_look():
        return answer(lambda data: song_add.look(data.get('token'), data.get('n', -1)))

    @views.route('/song-files/add', methods=['POST'])
    @login_required
    def song_files_add():
        def work(data):
            done = song_add.add(data.get('token'), list(data.get('songs') or []), str(data.get('folder') or ''),
                                bool(data.get('own_folders')), bool(data.get('last')), on_main)
            if data.get('last'):
                sync.nudge()
            return done
        return answer(work)

    @views.route('/song-files/export')
    def song_files_export():
        active()
        try:
            name, body = song_add.send_out(request.args.get('kind', ''), request.args.get('folder', ''),
                                           request.args.get('id', ''), on_main)
        except ValueError as error:
            return jsonify({'error': str(error)}), 400
        return Response(body, mimetype='application/octet-stream', headers={
            'Content-Disposition': f"attachment; filename*=UTF-8''{quote(name)}"})

    @views.route('/song-duplicates')
    def song_duplicates_get():
        return answer(lambda data: song_add.duplicates(on_main))

    @views.route('/song-duplicates/different', methods=['POST'])
    @login_required
    def song_duplicates_different():
        return answer(lambda data: song_add.different(list(data.get('ids') or []), on_main))

    @views.route('/song-duplicates/keep', methods=['POST'])
    @login_required
    def song_duplicates_keep():
        def work(data):
            done = on_main(lambda: song_add.keep_one(data.get('keep', 0), list(data.get('remove') or [])))
            sync.nudge()
            return done
        return answer(work)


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
    for source in list(FILES.iterdir()) + list((FILES / 'fonts').glob('*')):
        if not source.is_file():
            continue
        destination = target / source.relative_to(FILES)
        destination.parent.mkdir(parents=True, exist_ok=True)
        if not destination.exists() or destination.read_bytes() != source.read_bytes():
            shutil.copyfile(source, destination)
            copied += 1
    return copied


PRESENTER_ALLOWED = ('/go', '/media', '/speaker/page')


def _pins():
    settings = _registry().get('settings_thread') or _registry().get('settings')
    return (str(settings.value('sunday_prep/operator pin') or '').strip(),
            str(settings.value('sunday_prep/presenter pin') or '').strip())


def roles_configured():
    return bool(_pins()[0])


def request_role():
    """'operator', 'presenter' or 'viewer' for the device making this request."""
    from flask import request
    from .projector import is_local_address
    operator, presenter = _pins()
    if not operator or is_local_address(request.remote_addr):
        return 'operator'
    pin = str(request.headers.get('X-AL-Pin', '')).strip()
    if pin and pin == operator:
        return 'operator'
    if pin and presenter and pin == presenter:
        return 'presenter'
    return 'viewer'


def lan_address():
    """This computer's address on the church Wi-Fi (e.g. 192.168.1.20), for phones and tablets, or None."""
    import socket
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.connect(('10.255.255.255', 1))  # no packet is sent; it only picks the network the Wi-Fi uses
            address = probe.getsockname()[0]
        return None if address.startswith('127.') else address
    except OSError:
        return None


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


def install(is_active=None, status=None, claude_key=None, folder=None, settings=None):
    """Set up the Live screen: web endpoints, main-thread bridge and screen files. Call on the main thread."""
    if settings is not None:
        _state['settings'] = settings  # {'get': fn() -> dict, 'set': fn(name, value) -> message or None}
    if is_active is not None:
        _state['active'] = is_active
    if status is not None:
        _state['status'] = status
    if claude_key is not None:
        _state['claude_key'] = claude_key
    if folder is not None:
        _state['folder'] = folder
    if _state['bridge'] is None:
        _state['bridge'] = _Bridge()
        try:
            main_thread.install(_state['bridge'].jobs)
        except Exception:
            log.exception('Sunday Prep Live: OpenLP draws slides its own way')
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
