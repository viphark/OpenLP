"""
Building OpenLP service items, the same way OpenLP's own Images and Presentations plugins do.

Works with OpenLP 3.1.x (PyQt5) and the newer development versions (PySide6): it only uses OpenLP APIs that are the
same in both.
"""
from pathlib import Path
from types import SimpleNamespace
from typing import List

from openlp.core.common import sha256_file_hash
from openlp.core.common.applocation import AppLocation
from openlp.core.common.enum import ImageThemeMode
from openlp.core.common.path import create_paths
from openlp.core.common.registry import Registry
from openlp.core.lib import ItemCapabilities, ServiceItemContext, create_thumb, validate_thumb
from openlp.core.lib.serviceitem import ServiceItem


class ItemError(Exception):
    pass


def _active_plugin(name: str, friendly: str):
    plugin = Registry().get('plugin_manager').get_plugin_by_name(name)
    if plugin is None or not plugin.is_active():
        raise ItemError(f'the {friendly} plugin is switched off (Settings > Manage Plugins)')
    return plugin


def make_image_item(paths: List[Path], title: str, loop: bool, delay: int) -> ServiceItem:
    """An Images-plugin service item, optionally set to auto-play in a loop when it goes live."""
    plugin = _active_plugin('images', 'Images')
    item = ServiceItem(plugin)
    item.add_icon()
    item.title = title
    for capability in (ItemCapabilities.CanMaintain, ItemCapabilities.CanPreview, ItemCapabilities.CanLoop,
                       ItemCapabilities.CanAppend, ItemCapabilities.CanEditTitle, ItemCapabilities.HasThumbnails,
                       ItemCapabilities.ProvidesOwnTheme):
        item.add_capability(capability)
    # Follow the Images plugin's own background setting, as if the images were added by hand.
    settings = Registry().get('settings')
    if settings.value('images/background mode') == ImageThemeMode.CustomTheme:
        item.theme = settings.value('images/theme')
    else:
        item.theme = -1
    for path in paths:
        file_hash = sha256_file_hash(path)
        item.add_from_image(path, path.name, _thumbnail(path, file_hash), file_hash)
    if loop:
        item.auto_play_slides_loop = True
        item.auto_play_slides_once = False
        item.timed_slide_interval = int(delay)
    return item


def _thumbnail(path: Path, file_hash: str) -> Path:
    """
    Make the thumbnail exactly where the Images plugin keeps its own (Data/images/thumbnails/<hash>.<ext>).
    OpenLP needs it when saving the service file.
    """
    folder = AppLocation.get_section_data_path('images') / 'thumbnails'
    create_paths(folder)
    thumbnail = folder / f'{file_hash}{path.suffix.lower()}'
    if not validate_thumb(path, thumbnail):
        create_thumb(path, thumbnail, return_icon=False)
    return thumbnail


class _FileRef:
    """Stands in for a row of a library list (Presentations, Media), which is all ``generate_slide_data`` reads."""

    def __init__(self, path: Path, record=None):
        self._data = record if record is not None else SimpleNamespace(file_path=str(path))

    def data(self, *args):
        return self._data


def make_pdf_item(path: Path, title: str) -> ServiceItem:
    """
    A Presentations-plugin service item for a PDF: exactly what you get by dragging the PDF into the service, using
    whatever PDF handling is set up in OpenLP's Presentations settings.
    """
    plugin = _active_plugin('presentations', 'Presentations')
    item = ServiceItem(plugin)
    item.add_icon()
    built = plugin.media_item.generate_slide_data(item, item=_FileRef(path), remote=True,
                                                  context=ServiceItemContext.Service, file_path=path)
    if not built:
        raise ItemError(f'OpenLP could not open "{path.name}" as a presentation')
    item.title = title
    return item


def make_video_item(path: Path, title: str) -> ServiceItem:
    """
    A Media-plugin service item for a video: exactly what you get by dragging the video into the service. It plays
    once (no loop); whether it starts by itself when sent live follows OpenLP's Media settings.
    """
    plugin = _active_plugin('media', 'Media')
    from openlp.plugins.media.lib.db import Item as MediaRecord
    record = MediaRecord(name=path.name, file_path=str(path))
    item = ServiceItem(plugin)
    item.add_icon()
    built = plugin.media_item.generate_slide_data(item, item=_FileRef(path, record), remote=True,
                                                  context=ServiceItemContext.Service)
    if not built:
        raise ItemError(f'OpenLP could not open the video "{path.name}"')
    item.title = title
    return item
