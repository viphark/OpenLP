"""
Full control from the Live screen, so nobody needs OpenLP's own window on a Sunday: service files (save, open, new),
editing songs, custom slides and on-screen messages.

Everything here runs on OpenLP's main thread (live_api.on_main). Nothing here opens an OpenLP dialog: a web request
must never leave a window waiting for a click on the Mac.
"""
import logging
import re
from pathlib import Path

log = logging.getLogger(__name__)

TAG = re.compile(r'^[vcbpieo]\d{1,2}$')
MAX_RECENT = 30


def _registry():
    from openlp.core.common.registry import Registry
    return Registry()


# ----- service files ------------------------------------------------------------------------------------------------

def _service_folder():
    manager = _registry().get('service_manager')
    current = manager.file_name()
    if current:
        return Path(str(current)).parent
    last = _registry().get('settings').value('servicemanager/last directory')
    return Path(str(last)) if last else None


def recent_services():
    """Services that can be opened: OpenLP's recent list and the other services in the same folder, newest first."""
    settings = _registry().get('settings')
    seen, found = set(), []

    def add(path):
        try:
            path = Path(str(path))
            if path.suffix.lower() in ('.osz', '.oszl') and path.is_file() and str(path) not in seen:
                seen.add(str(path))
                found.append(path)
        except (OSError, ValueError):
            pass
    for path in settings.value('core/recent files') or []:
        add(path)
    folder = _service_folder()
    if folder and folder.is_dir():
        try:
            for path in folder.iterdir():
                add(path)
        except OSError:
            pass
    found.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return found[:MAX_RECENT]


def service_state():
    manager = _registry().get('service_manager')
    current = manager.file_name()
    return {'file': Path(str(current)).name if current else '', 'modified': bool(manager.is_modified()),
            'folder': str(_service_folder() or ''),
            'recent': [{'name': p.name, 'id': str(i), 'current': bool(current) and str(p) == str(current)}
                       for i, p in enumerate(recent_services())]}


def save_service(name=None):
    """Save the open service (to its own file, or as ``name`` in the service folder). Returns the file name or None."""
    manager = _registry().get('service_manager')
    current = manager.file_name()
    recovery_copy = current and Path(str(current)).parent.name == 'recovery'
    if name or not current or recovery_copy:
        folder = _service_folder()
        clean = ' '.join(re.sub(r'[\\/:*?"<>|]', ' ', str(name or 'Service')).split())[:120] or 'Service'
        if not clean.lower().endswith('.osz'):
            clean += '.osz'
        if folder is None or recovery_copy:
            from openlp.core.common.applocation import AppLocation
            folder = AppLocation.get_directory(AppLocation.DataDir) / 'sunday_prep' / 'services'
        folder.mkdir(parents=True, exist_ok=True)
        manager.set_file_name(folder / clean)
    if not manager.save_file():
        return None
    return Path(str(manager.file_name())).name


def new_service(discard=False):
    manager = _registry().get('service_manager')
    if manager.is_modified() and not discard:
        return 'unsaved'
    manager.new_file()
    return 'new'


def open_service_file(index, discard=False):
    """Open one of recent_services() by its place in the list (never a path typed into a web page)."""
    manager = _registry().get('service_manager')
    if manager.is_modified() and not discard:
        return 'unsaved'
    files = recent_services()
    if not 0 <= int(index) < len(files):
        return 'missing'
    manager.load_file(files[int(index)])
    return 'opened'


# ----- songs ----------------------------------------------------------------------------------------------------------

def _songs():
    plugin = _registry().get('plugin_manager').get_plugin_by_name('songs')
    if plugin is None or not plugin.is_active() or plugin.media_item is None:
        raise ValueError('the Songs plugin is switched off')
    return plugin


def song_for_editing(song_id):
    from openlp.plugins.songs.lib.db import Song
    from openlp.plugins.songs.lib.openlyricsxml import SongXML
    song = _songs().manager.get_object(Song, int(song_id))
    if song is None:
        raise ValueError('that song isn\'t in the library')
    sections = [{'tag': f'{a.get("type", "v").lower()}{a.get("label", "1")}', 'text': str(text)}
                for a, text in SongXML().get_verses(song.lyrics)]
    return {'id': int(song.id), 'title': str(song.title), 'alternate': str(song.alternate_title or ''),
            'authors': [str(a.display_name) for a in song.authors],
            'ccli': str(song.ccli_number or ''), 'copyright': str(song.copyright or ''),
            'order': ' '.join(t.lower() for t in (song.verse_order or '').split()), 'sections': sections}


def check_song(data):
    """The song as sent from the editor, checked. Raises ValueError with a plain reason."""
    title = ' '.join(str(data.get('title', '')).split())[:255]
    if not title:
        raise ValueError('the song needs a title')
    sections, tags = [], set()
    for section in data.get('sections') or []:
        tag = str(section.get('tag', '')).lower().strip()
        text = str(section.get('text', '')).replace('\r\n', '\n').strip('\n')
        if not TAG.match(tag):
            raise ValueError(f'"{tag}" isn\'t a section name (v1, c1, b1, p1, i1, e1, o1)')
        if tag in tags:
            raise ValueError(f'there are two sections called {tag.upper()}')
        if not text.strip():
            continue
        tags.add(tag)
        sections.append((tag, text))
    if not sections:
        raise ValueError('the song needs some words')
    order = [t for t in str(data.get('order', '')).lower().split() if t]
    unknown = [t for t in order if t not in tags]
    if unknown:
        raise ValueError('the order uses ' + ', '.join(t.upper() for t in unknown) + ', which isn\'t a section')
    authors = [' '.join(str(a).split())[:255] for a in data.get('authors') or [] if str(a).strip()]
    return {'title': title, 'alternate': ' '.join(str(data.get('alternate', '')).split())[:255],
            'sections': sections, 'order': order, 'authors': authors,
            'ccli': re.sub(r'\D', '', str(data.get('ccli', '')))[:20],
            'copyright': ' '.join(str(data.get('copyright', '')).split())[:255]}


def save_song(data):
    """Create or update a song (words, sections, order, writers, CCLI, copyright) and refresh it in the service."""
    from openlp.plugins.songs.lib import clean_song
    from openlp.plugins.songs.lib.db import Author, Song
    from openlp.plugins.songs.lib.openlyricsxml import SongXML
    plugin = _songs()
    manager = plugin.manager
    song_id = data.get('id')
    checked = check_song(data)
    if song_id:
        song = manager.get_object(Song, int(song_id))
        if song is None:
            raise ValueError('that song isn\'t in the library')
    else:
        song = Song()
    song.title = checked['title']
    song.alternate_title = checked['alternate']
    xml = SongXML()
    for tag, text in checked['sections']:
        xml.add_verse_to_lyrics(tag[0], tag[1:], text)
    song.lyrics = str(xml.extract_xml(), 'utf-8')
    song.verse_order = ' '.join(checked['order'])
    song.ccli_number = checked['ccli']
    song.copyright = checked['copyright']
    wanted = checked['authors']
    for author_song in list(song.authors_songs):
        if str(author_song.author.display_name) not in wanted:
            song.authors_songs.remove(author_song)
    have = {str(a.display_name) for a in song.authors}
    for name in wanted:
        if name in have:
            continue  # already a writer of this song
        author = manager.get_object_filtered(Author, Author.display_name == name)
        if author is None:
            parts = name.split(' ')
            author = Author(first_name=' '.join(parts[:-1]) or name, last_name=parts[-1] if len(parts) > 1 else '',
                            display_name=name)
        song.add_author(author)
    clean_song(manager, song)
    manager.save_object(song)
    _refresh_song_everywhere(plugin, song.id)
    return {'id': int(song.id), 'title': song.title}


def _refresh_song_everywhere(plugin, song_id):
    """OpenLP's song list, and the song in the open service (and on screen), show the new words."""
    try:
        _registry().execute('songs_load_list')
    except Exception:
        pass
    try:
        media_item = plugin.media_item
        from openlp.core.lib import ServiceItemContext
        list_item = media_item.create_item_from_id(song_id)
        item = media_item.build_service_item(list_item, context=ServiceItemContext.Service)
        if item:
            item.edit_id = song_id
            _registry().get('service_manager').replace_service_item(item)
    except Exception:
        log.exception('Sunday Prep: the service could not be updated with the edited song')


# ----- custom slides and on-screen messages -------------------------------------------------------------------------

def add_custom_slides(title, slides, where='next'):
    """A quick slide or slides ("Please silence your phones") into the service; also kept in Custom Slides."""
    from openlp.plugins.custom.lib.customxmlhandler import CustomXML
    from openlp.plugins.custom.lib.db import CustomSlide
    from .live_api import add_to_service
    plugin = _registry().get('plugin_manager').get_plugin_by_name('custom')
    if plugin is None or not plugin.is_active():
        raise ValueError('the Custom Slides plugin is switched off (Settings > Manage Plugins)')
    title = ' '.join(str(title or '').split())[:255]
    slides = [str(s).replace('\r\n', '\n').strip() for s in slides or [] if str(s).strip()]
    if not slides:
        raise ValueError('type the words for the slide')
    title = title or slides[0].split('\n')[0][:60]
    xml = CustomXML()
    for number, text in enumerate(slides, 1):
        xml.add_verse_to_lyrics('custom', str(number), text)
    custom = CustomSlide(title=title, text=str(xml.extract_xml(), 'utf-8'), credits='')
    plugin.db_manager.save_object(custom)
    added = add_to_service('custom', custom.id, where)
    try:
        plugin.media_item.on_search_text_button_clicked()
    except Exception:
        pass
    return {'added': bool(added), 'title': title}


def show_message(text):
    """A message across the bottom of the projector (OpenLP's Alerts) without leaving the slide."""
    text = ' '.join(str(text or '').split())[:200]
    if not text:
        raise ValueError('type the message')
    plugin = _registry().get('plugin_manager').get_plugin_by_name('alerts')
    if plugin is None or not plugin.is_active():
        raise ValueError('the Alerts plugin is switched off (Settings > Manage Plugins)')
    _registry().get('alerts_manager').alerts_text.emit([text])  # as OpenLP's own web remote does
    return {'shown': text}
