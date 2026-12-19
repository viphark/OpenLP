"""
Libraries on the Live screen: folders (inside folders) and adding many files at once.

Media, Presentations and Images use OpenLP's own folders (OpenLP 3.1: a Folder table with a parent, and each
item's folder), so what is filed here shows the same way in OpenLP's own panels.

Songs have no folders in OpenLP, only Topics, which the Live screen already uses as folders. A folder inside a
folder is a Topic named with its path, "Christmas / Khmer", so OpenLP still shows something sensible.

Everything here runs on OpenLP's main thread (live_api.on_main).
"""
import logging
from pathlib import Path

log = logging.getLogger(__name__)

FOLDER_PLUGINS = ('media', 'presentations', 'images')
SONG_SEPARATOR = ' / '
SONG_SUFFIXES = {'.txt'}
MAX_NAME = 100


def _registry():
    from openlp.core.common.registry import Registry
    return Registry()


def _later(fn):
    from . import live_api
    bridge = live_api._state.get('bridge')
    if bridge is not None:
        bridge.later.emit(fn)
    else:
        fn()


def media_item(plugin_name):
    if plugin_name not in FOLDER_PLUGINS:
        return None
    plugin = _registry().get('plugin_manager').get_plugin_by_name(plugin_name)
    if plugin is None or not plugin.is_active() or plugin.media_item is None:
        return None
    item = plugin.media_item
    if not hasattr(item, 'folder_class') or not hasattr(item, 'item_class'):
        return None  # an OpenLP without library folders
    return item


def clean_name(name):
    name = ' '.join(str(name or '').replace('/', ' ').replace('\\', ' ').split())
    return name[:MAX_NAME]


# ----- what can be added ------------------------------------------------------------------------------------------

def _suffixes(patterns):
    return {p.lstrip('*').lower() for p in patterns}


def accepted_suffixes(plugin_name):
    """File endings this computer's OpenLP takes for a library, e.g. {'.mp4', '.mov', ...}."""
    if plugin_name == 'songs':
        return set(SONG_SUFFIXES)
    if plugin_name == 'media':
        from openlp.core.ui.media import AUDIO_EXT, VIDEO_EXT
        return _suffixes(AUDIO_EXT) | _suffixes(VIDEO_EXT)
    if plugin_name == 'images':
        try:
            from PyQt5 import QtGui
        except ImportError:  # pragma: no cover
            from PySide6 import QtGui
        found = {'.' + bytes(f).decode().lower() for f in QtGui.QImageReader.supportedImageFormats()}
        return found or {'.jpg', '.jpeg', '.png', '.gif', '.bmp'}
    if plugin_name == 'presentations':
        from .live_api import presentation_types
        return {'.' + t.lower() for t in presentation_types()}
    return set()


def plugin_for_file(name, wanted=None):
    """Which library a file belongs in ('media', 'images', 'presentations', 'songs'), or None."""
    suffix = Path(str(name)).suffix.lower()
    order = [wanted] if wanted else []
    order += [p for p in ('presentations', 'media', 'images', 'songs') if p not in order]
    if wanted == 'media':  # the Media tab shows pictures too
        order.insert(1, 'images')
    for plugin_name in order:
        if plugin_name == 'songs' or media_item(plugin_name) is not None:
            try:
                if suffix in accepted_suffixes(plugin_name):
                    return plugin_name
            except Exception:
                log.debug('Sunday Prep library: file types for %s', plugin_name, exc_info=True)
    return None


def storage_folder(plugin_name):
    """Where files sent from the Live screen are kept: in the Sunday folder if there is one."""
    from .live_api import presentation_folder
    base = presentation_folder().parent  # the Sunday folder, or OpenLP's data folder/sunday_prep
    name = {'presentations': 'Presentations', 'media': 'Media', 'images': 'Pictures'}[plugin_name]
    if base.name == 'sunday_prep':
        name = name.lower()
    return base / name


# ----- Media, Presentations, Images: OpenLP's folders -------------------------------------------------------------

def browse(plugin_name):
    """{'folders': [{id, name, parent}], 'items': [{id, name, folder}]}, or None if the library is off."""
    item = media_item(plugin_name)
    if item is None:
        return None
    Folder, Item = item.folder_class, item.item_class
    folders = [{'id': f.id, 'name': str(f.name), 'parent': f.parent_id}
               for f in item.manager.get_all_objects(Folder)]
    items = [{'id': str(i.file_path), 'name': Path(str(i.file_path)).name, 'folder': i.folder_id}
             for i in item.manager.get_all_objects(Item) if i.file_path]
    return {'folders': folders, 'items': items}


def refresh(plugin_name):
    """Redraw OpenLP's own panel (after the web request has answered)."""
    item = media_item(plugin_name)
    if item is None:
        return
    Item = item.item_class

    def redraw():
        try:
            item.load_list(item.manager.get_all_objects(Item, order_by_ref=Item.file_path))
        except Exception:
            log.exception('Sunday Prep library: could not redraw %s', plugin_name)
    _later(redraw)


def _folder(item, folder_id):
    if folder_id in (None, '', 0, '0'):
        return None
    return item.manager.get_object(item.folder_class, int(folder_id))


def make_folder(plugin_name, name, parent=None):
    """A new folder (inside ``parent``). Returns its id, or None."""
    item = media_item(plugin_name)
    name = clean_name(name)
    if item is None or not name:
        return None
    parent_folder = _folder(item, parent)
    if parent not in (None, '', 0, '0') and parent_folder is None:
        return None
    Folder = item.folder_class
    parent_id = parent_folder.id if parent_folder else None
    for existing in item.manager.get_all_objects(Folder, Folder.parent_id == parent_id):
        if str(existing.name).lower() == name.lower():
            return existing.id
    folder = Folder(name=name, parent_id=parent_id)
    if not item.manager.save_object(folder):
        return None
    refresh(plugin_name)
    return folder.id


def rename_folder(plugin_name, folder_id, name):
    item = media_item(plugin_name)
    name = clean_name(name)
    folder = _folder(item, folder_id) if item else None
    if folder is None or not name:
        return False
    folder.name = name
    item.manager.save_object(folder)
    refresh(plugin_name)
    return True


def _is_inside(item, folder, ancestor_id):
    """True if ``folder`` is ``ancestor_id`` or somewhere inside it."""
    seen = set()
    while folder is not None and folder.id not in seen:
        if folder.id == ancestor_id:
            return True
        seen.add(folder.id)
        folder = _folder(item, folder.parent_id)
    return False


def move(plugin_name, items=(), folders=(), to=None):
    """Put files and folders into folder ``to`` (None: the top). Returns how many moved."""
    item = media_item(plugin_name)
    if item is None:
        return 0
    target = _folder(item, to)
    if to not in (None, '', 0, '0') and target is None:
        return 0
    Item = item.item_class
    moved = 0
    for file_path in items:
        found = item.manager.get_object_filtered(Item, Item.file_path == str(file_path))
        if found is not None:
            found.folder_id = target.id if target else None
            item.manager.save_object(found)
            moved += 1
    for folder_id in folders:
        folder = _folder(item, folder_id)
        if folder is None or (target is not None and _is_inside(item, target, folder.id)):
            continue  # a folder can't go inside itself
        folder.parent_id = target.id if target else None
        item.manager.save_object(folder)
        moved += 1
    if moved:
        refresh(plugin_name)
    return moved


def delete_folder(plugin_name, folder_id):
    """Remove a folder. What was in it moves up one level; no file is deleted."""
    item = media_item(plugin_name)
    folder = _folder(item, folder_id) if item else None
    if folder is None:
        return False
    Folder, Item = item.folder_class, item.item_class
    for child in item.manager.get_all_objects(Folder, Folder.parent_id == folder.id):
        child.parent_id = folder.parent_id
        item.manager.save_object(child)
    for entry in item.manager.get_all_objects(Item, Item.folder_id == folder.id):
        entry.folder_id = folder.parent_id
        item.manager.save_object(entry)
    item.manager.delete_object(Folder, folder.id)
    refresh(plugin_name)
    return True


def add_file(plugin_name, path, folder=None):
    """
    Put a file (already saved on this computer) in a library and folder, like Load in OpenLP's own panel.
    Returns 'added', 'exists', 'off' or 'unsupported'.
    """
    item = media_item(plugin_name)
    if item is None:
        return 'off'
    path = Path(path)
    if path.suffix.lower() not in accepted_suffixes(plugin_name):
        return 'unsupported'
    if plugin_name == 'presentations' and item.find_controller_by_type(path) is None:
        return 'unsupported'
    Item = item.item_class
    target = _folder(item, folder)
    existing = item.manager.get_object_filtered(Item, Item.file_path == str(path))
    if existing is not None:
        if target is not None and existing.folder_id != target.id:
            existing.folder_id = target.id
            item.manager.save_object(existing)
            refresh(plugin_name)
        return 'exists'
    entry = Item(name=str(path), file_path=str(path))
    if target is not None:
        entry.folder_id = target.id
    try:
        from openlp.core.common import sha256_file_hash
        entry.file_hash = sha256_file_hash(path)
    except Exception:
        pass
    item.manager.save_object(entry)
    refresh(plugin_name)  # also makes the slide pictures for presentations
    return 'added'


# ----- Songs: Topics as folders, "Parent / Child" for a folder inside a folder -----------------------------------

def song_folder_path(parent, name):
    name = clean_name(name)
    if not name:
        return ''
    parent = SONG_SEPARATOR.join(clean_name(p) for p in str(parent or '').split(SONG_SEPARATOR) if clean_name(p))
    return (parent + SONG_SEPARATOR + name) if parent else name


def rename_song_folder(old, new_name):
    """Rename a song folder and every folder inside it. Returns the new path, or None."""
    from openlp.plugins.songs.lib.db import Topic
    from .live_api import _songs_plugin
    plugin = _songs_plugin()
    old = str(old or '')
    if plugin is None or not old:
        return None
    parent = old.rsplit(SONG_SEPARATOR, 1)[0] if SONG_SEPARATOR in old else ''
    new = song_folder_path(parent, new_name)
    if not new:
        return None
    manager = plugin.manager
    for topic in manager.get_all_objects(Topic):
        name = str(topic.name)
        if name == old or name.startswith(old + SONG_SEPARATOR):
            topic.name = new + name[len(old):]
            manager.save_object(topic)
    return new


def delete_song_folder(path):
    """Remove a song folder (and the folders inside it). The songs stay in the library."""
    from openlp.plugins.songs.lib.db import Song, Topic
    from .live_api import _songs_plugin
    plugin = _songs_plugin()
    path = str(path or '')
    if plugin is None or not path:
        return False
    manager = plugin.manager
    doomed = [t for t in manager.get_all_objects(Topic)
              if str(t.name) == path or str(t.name).startswith(path + SONG_SEPARATOR)]
    if not doomed:
        return False
    ids = {t.id for t in doomed}
    for song in manager.get_all_objects(Song):
        keep = [t for t in song.topics if t.id not in ids]
        if len(keep) != len(song.topics):
            song.topics = keep
            manager.save_object(song)
    for topic in doomed:
        manager.delete_object(Topic, topic.id)
    return True


def import_song_file(path, folder=''):
    """A lyrics text file (title on the first line) into the song library, filed in ``folder``."""
    from .live_api import create_folder, file_song, save_song_text
    from .openlp_songs import _read_text
    text = _read_text(Path(path))
    saved = save_song_text(text, Path(path).name)
    if folder:
        name = create_folder(folder)
        if name:
            file_song(saved['id'], name, True)
    return saved
