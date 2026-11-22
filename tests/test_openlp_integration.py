"""
Integration tests against a real OpenLP source tree.

Point OPENLP_SRC at an OpenLP checkout (e.g. the 3.1.2 tag) and install its Python dependencies, then run pytest.
Skipped automatically when OpenLP isn't available.
"""
import os
import shutil
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

if os.environ.get('OPENLP_SRC'):
    sys.path.insert(0, os.environ['OPENLP_SRC'])
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

openlp = pytest.importorskip('openlp')
qt = pytest.importorskip('PySide6' if os.environ.get('OPENLP_QT') == 'PySide6' else 'PyQt5')

from openlp.core.common.registry import Registry  # noqa: E402
from openlp.core.common.settings import Settings  # noqa: E402

REPO = Path(__file__).resolve().parent.parent


@pytest.fixture(scope='module')
def qapp():
    QtWidgets = __import__(qt.__name__ + '.QtWidgets', fromlist=['QtWidgets'])
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    yield app


@pytest.fixture
def registry(tmp_path, qapp):
    from openlp.core.common.applocation import AppLocation
    from openlp.core.state import State
    Registry.create()
    Settings.setDefaultFormat(Settings.IniFormat)
    Settings.set_filename(tmp_path / 'openlp.conf')
    settings = Settings()
    Registry().register('settings', settings)
    Registry().register('settings_thread', settings)
    Registry().register('application', qapp)
    State().load_settings()  # OpenLP does this at start-up
    # Keep OpenLP's data folder (thumbnails etc.) inside the test's temp folder
    with patch.object(AppLocation, 'get_data_path', return_value=tmp_path / 'Data'):
        yield Registry()


@pytest.fixture
def installed_plugin(tmp_path, registry):
    """Install the plugin exactly as the guide says (Data/contrib/plugins/sunday_prep) and let OpenLP find it."""
    from openlp.core.common import extension_loader
    from openlp.core.common.applocation import AppLocation
    from openlp.core.lib.plugin import Plugin

    data_dir = tmp_path / 'Data'
    shutil.copytree(REPO / 'sunday_prep', data_dir / 'contrib' / 'plugins' / 'sunday_prep',
                    ignore=shutil.ignore_patterns('__pycache__'))
    glob_pattern = os.path.join('plugins', '*', '[!.]*plugin.py')
    with patch.object(AppLocation, 'get_directory', return_value=data_dir):
        try:
            extension_loader(glob_pattern, community=True)  # OpenLP 3.1.x signature
        except TypeError:
            extension_loader(data_dir, glob_pattern, community=True)  # newer signature
    classes = [c for c in Plugin.__subclasses__() if c.__name__ == 'SundayPrepPlugin']
    assert classes, 'OpenLP did not find the plugin in Data/contrib/plugins'
    return classes[-1]()


def test_openlp_finds_and_registers_plugin(installed_plugin, registry):
    from openlp.core.common.enum import PluginStatus
    from openlp.core.state import State
    assert type(installed_plugin).__module__ == 'contrib.plugins.sunday_prep.sundayprepplugin'
    # State().list_plugins() looks the plugin up by "<name>_plugin"; the class name must match.
    assert registry.get('sunday_prep_plugin') is installed_plugin
    assert installed_plugin in State().list_plugins()
    installed_plugin.set_status()
    assert installed_plugin.status == PluginStatus.Inactive  # off until enabled in Manage Plugins
    assert registry.get('settings').value('sunday_prep/loop delay') == 8


def test_tools_menu(installed_plugin, qapp):
    QtWidgets = sys.modules[qt.__name__ + '.QtWidgets']
    tools = QtWidgets.QMenu()
    installed_plugin.add_tools_menu_item(tools)
    texts = [a.text() for a in installed_plugin.menu.actions() if a.text()]
    assert texts == ['Prepare this Sunday', 'Choose Sunday folder...', 'Set loop timing...']
    assert not installed_plugin.menu.menuAction().isVisible()


def _png(path, qapp):
    QtGui = __import__(qt.__name__ + '.QtGui', fromlist=['QtGui'])
    image = QtGui.QImage(16, 9, QtGui.QImage.Format.Format_RGB32)
    image.fill(0x336699)
    assert image.save(str(path))
    return path


def _plugin_manager(**plugins):
    manager = MagicMock()
    manager.get_plugin_by_name.side_effect = lambda name: plugins.get(name)
    return manager


def _fake_plugin(name, active=True, media_item=None):
    plugin = MagicMock()
    plugin.name = name
    plugin.is_active.return_value = active
    plugin.media_item = media_item
    return plugin


def test_image_loop_item_saves_like_a_real_one(tmp_path, registry, qapp):
    from sunday_prep.lib.openlp_items import make_image_item
    registry.register('plugin_manager', _plugin_manager(images=_fake_plugin('images')))
    paths = [_png(tmp_path / f'{n}.png', qapp) for n in (1, 2, 3)]

    item = make_image_item(paths, 'Sunday Prep: Announcements', loop=True, delay=8)
    saved = item.get_service_repr(False)

    header = saved['header']
    assert header['name'] == 'images'
    assert header['title'] == 'Sunday Prep: Announcements'
    assert header['auto_play_slides_loop'] is True
    assert header['timed_slide_interval'] == 8
    assert len(saved['data']) == 3
    # Thumbnails live where the Images plugin keeps them, so saving the .osz works
    for entry in saved['data']:
        assert (tmp_path / 'Data' / entry['image']).is_file()
        assert str(entry['image']).startswith('images/thumbnails/')

    # Opening the saved .osz: OpenLP extracts each image as <hash>.<ext> into a temp folder, then loads the item
    from openlp.core.lib.serviceitem import ServiceItem
    extracted = tmp_path / 'extracted'
    (extracted / 'thumbnails').mkdir(parents=True)
    for path, entry in zip(paths, saved['data']):
        shutil.copy(path, extracted / f"{entry['file_hash']}.png")
        shutil.copy(tmp_path / 'Data' / entry['image'], extracted / 'thumbnails')
    reloaded = ServiceItem()
    reloaded.set_from_service({'serviceitem': saved}, path=extracted, version=3)
    assert reloaded.auto_play_slides_loop and reloaded.timed_slide_interval == 8
    assert reloaded.title == 'Sunday Prep: Announcements'
    assert len(reloaded.slides) == 3 and all(Path(s['path']).is_file() for s in reloaded.slides)


def test_switched_off_images_plugin_gives_clear_error(registry):
    from sunday_prep.lib.openlp_items import ItemError, make_image_item
    registry.register('plugin_manager', _plugin_manager(images=_fake_plugin('images', active=False)))
    with pytest.raises(ItemError, match='Manage Plugins'):
        make_image_item([], 'x', True, 8)


def test_pdf_goes_through_openlps_real_presentation_code(tmp_path, registry, qapp):
    """Runs OpenLP's own PresentationMediaItem.generate_slide_data with our file reference."""
    from openlp.plugins.presentations.lib.mediaitem import PresentationMediaItem
    from sunday_prep.lib.openlp_items import make_pdf_item

    pdf = tmp_path / 'Hope.pdf'
    pdf.write_bytes(b'%PDF-1.4')
    thumbs = [_png(tmp_path / f'slide{n}.png', qapp) for n in (1, 2)]

    doc = MagicMock()
    doc.get_thumbnail_path.side_effect = lambda i, check: thumbs[i - 1] if i <= len(thumbs) else None
    doc.get_titles_and_notes.return_value = (['', ''], ['', ''])
    doc.get_sha256_file_hash.return_value = 'abc'
    controller = MagicMock()
    controller.add_document.return_value = doc

    media_item = PresentationMediaItem.__new__(PresentationMediaItem)  # skip building the library UI
    media_item.display_type_combo_box = MagicMock()
    media_item.display_type_combo_box.currentText.return_value = 'Automatic'
    media_item.display_type_combo_box.itemData.return_value = 'automatic'
    media_item.controllers = {'Pdf': controller}
    media_item.find_controller_by_type = MagicMock(return_value='Pdf')

    presentations = _fake_plugin('presentations', media_item=media_item)
    registry.register('plugin_manager', _plugin_manager(presentations=presentations))
    item = make_pdf_item(pdf, 'Sunday Prep: Sermon (Hope.pdf)')

    controller.add_document.assert_called_once_with(pdf)
    assert item.title == 'Sunday Prep: Sermon (Hope.pdf)'
    assert item.processor == 'Pdf'
    assert len(item.slides) == 2
