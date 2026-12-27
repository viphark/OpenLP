"""
Integration tests against a real OpenLP source tree.

Point OPENLP_SRC at an OpenLP checkout (e.g. the 3.1.2 tag) and install its Python dependencies, then run pytest.
Skipped automatically when OpenLP isn't available.
"""
import os
import shutil
import sys
from pathlib import Path
from types import SimpleNamespace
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
    assert installed_plugin.status == PluginStatus.Active  # on as soon as it is installed (e.g. by the desktop app)
    assert registry.get('settings').value('sunday_prep/loop delay') == 8


def test_tools_menu(installed_plugin, qapp):
    QtWidgets = sys.modules[qt.__name__ + '.QtWidgets']
    tools = QtWidgets.QMenu()
    installed_plugin.add_tools_menu_item(tools)
    texts = [a.text() for a in installed_plugin.menu.actions() if a.text()]
    assert texts == ['Prepare this Sunday', 'Open Abundant Life Live', 'Open Abundant Life Live when OpenLP starts',
                     'Open Abundant Life Live in a browser', 'Show the projector in Chrome',
                     'Open confidence monitor', 'Open MC screen', 'Claude API key...', 'Add song from text...',
                     'Check song library',
                     'Choose Sunday folder...', 'Set loop timing...', 'Keep OpenLP in the background during loops',
                     'Prepare and save automatically when a template opens',
                     'Presenter remote: arrow keys change slides', 'Keep videos on screen when using other apps',
                     'Keep the projector black between videos']
    assert installed_plugin.black_action.isChecked()
    assert installed_plugin.auto_action.isChecked()
    assert installed_plugin.background_action.isChecked()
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


# ----- songs ---------------------------------------------------------------------------------------------------------

LENS_TEXT = """Goodness Of God

Verse 1
G            C          G
I love You Lord
For Your mercy never fails me

Chorus
All my life You have been faithful
All my life You have been so so good

Verse 2
I love Your voice

Chorus
"""


@pytest.fixture
def songs_db(registry):
    from openlp.core.db.manager import DBManager
    from openlp.plugins.songs.lib.db import init_schema
    manager = DBManager('songs', init_schema)
    songs = SimpleNamespace(manager=manager, is_active=lambda: True)
    registry.register('plugin_manager', _plugin_manager(songs=songs))
    registry.register_function('songs_load_list', lambda: None)
    return manager


def test_save_song_into_real_library(songs_db):
    from openlp.plugins.songs.lib.db import Song
    from openlp.plugins.songs.lib.openlyricsxml import SongXML
    from sunday_prep.lib.lyrics import parse_lyrics
    from sunday_prep.lib.openlp_songs import save_song, songs_with_title

    song_id = save_song(parse_lyrics(LENS_TEXT))
    song = songs_db.get_object(Song, song_id)
    assert song.title == 'Goodness Of God'
    assert song.verse_order == 'v1 c1 v2 c1'
    verses = [(a['type'] + a['label'], text) for a, text in SongXML().get_verses(song.lyrics)]
    assert verses == [('v1', 'I love You Lord\nFor Your mercy never fails me'),
                      ('c1', 'All my life You have been faithful\nAll my life You have been so so good'),
                      ('v2', 'I love Your voice')]
    assert 'G' not in song.search_lyrics.split()  # chord line didn't make it into the lyrics
    assert 'Sunday Prep' in song.comments
    # Duplicate detection ignores case and punctuation, like OpenLP's own search
    assert songs_with_title('goodness of god!') == ['Goodness Of God']
    assert songs_with_title('Goodness') == []


def test_library_check_on_real_library(songs_db):
    from sunday_prep.lib.library_check import check_library
    from sunday_prep.lib.lyrics import parse_lyrics
    from sunday_prep.lib.openlp_songs import load_library, save_song
    save_song(parse_lyrics(LENS_TEXT))
    songs = load_library()
    assert [s.title for s in songs] == ['Goodness Of God']
    assert songs[0].verses[0][0] == 'v1' and songs[0].verse_order == 'v1 c1 v2 c1'
    problems = check_library(songs).problems['Goodness Of God']
    assert any('CCLI' in p for p in problems)
    assert not any('verse order' in p.lower() for p in problems)


def test_new_songs_folder(songs_db, tmp_path):
    from sunday_prep.lib.openlp_songs import import_new_songs
    folder = tmp_path / 'New songs'
    folder.mkdir()
    (folder / 'goodness.txt').write_text(LENS_TEXT, encoding='utf-8')
    (folder / 'Way Maker.txt').write_text('Verse 1\nYou are here\n\nChorus\nWay maker', encoding='utf-16')
    done, warnings = import_new_songs(folder)
    assert len(done) == 2 and warnings == []
    assert sorted(p.name for p in (folder / 'Imported').iterdir()) == ['Way Maker.txt', 'goodness.txt']
    # Title taken from the file name when the text has none
    from sunday_prep.lib.openlp_songs import songs_with_title
    assert songs_with_title('Way Maker') == ['Way Maker']
    # Same song again is not imported twice
    (folder / 'again.txt').write_text(LENS_TEXT, encoding='utf-8')
    done, warnings = import_new_songs(folder)
    assert done == [] and 'already in the library' in warnings[0]
    assert (folder / 'again.txt').exists()


def test_add_song_dialog(qapp, registry):
    from sunday_prep.lib.ui import AddSongDialog
    saved = []
    dialog = AddSongDialog(None, lambda title: [], saved.append)
    assert not dialog.add_button.isEnabled()
    dialog.text_edit.setPlainText(LENS_TEXT)
    assert dialog.title_edit.text() == 'Goodness Of God'
    assert 'Order: V1 C1 V2 C1' in dialog.preview.toPlainText()
    assert 'chord' in dialog.notes_label.text()
    dialog.title_edit.setText('Goodness of God')
    dialog._title_edited('Goodness of God')
    dialog.on_add()
    assert saved and saved[0].title == 'Goodness of God'
    assert dialog.saved_title == 'Goodness of God'


def test_songs_plugin_switched_off(registry):
    from sunday_prep.lib.openlp_songs import SongsUnavailable, check_songs_available
    registry.register('plugin_manager', _plugin_manager(songs=SimpleNamespace(manager=None, is_active=lambda: False)))
    with pytest.raises(SongsUnavailable, match='Manage Plugins'):
        check_songs_available()


def test_loops_no_longer_bring_openlp_to_front():
    """Slide changes made by a running loop skip OpenLP's raise_(); everything else still raises."""
    from openlp.core.display.window import DisplayWindow
    from sunday_prep.lib import quiet_loops

    raised = []
    saved_raise = DisplayWindow.raise_
    DisplayWindow.raise_ = lambda window: raised.append(window)
    saved_state = dict(quiet_loops._state)
    quiet_loops._state.update(installed=False, enabled=True)
    try:
        class FakeLive:
            timer_id = 0

            def on_slide_selected_next(self, wrap=None):
                DisplayWindow.raise_('display')  # what OpenLP does after every slide change

        live = FakeLive()
        assert quiet_loops.install(live)
        live.timer_id = 42                      # loop playing: next slide must not raise
        live.on_slide_selected_next(True)
        assert raised == []
        live.timer_id = 0                       # operator moving slides by hand: raise as normal
        live.on_slide_selected_next()
        assert raised == ['display']
        DisplayWindow.raise_('display')         # anything else (going live, unblanking): raise as normal
        assert raised == ['display', 'display']
        quiet_loops.set_enabled(False)          # menu option switched off: OpenLP's normal behaviour
        live.timer_id = 42
        live.on_slide_selected_next(True)
        assert len(raised) == 3
    finally:
        DisplayWindow.raise_ = saved_raise
        quiet_loops._state.clear()
        quiet_loops._state.update(saved_state)


def test_video_goes_through_openlps_real_media_code(tmp_path, registry):
    """Runs OpenLP's own MediaMediaItem.generate_slide_data with our file reference."""
    import types
    sys.modules.setdefault('dbus', types.ModuleType('dbus'))  # Linux-only import, used just for DVDs
    from openlp.plugins.media.lib.mediaitem import MediaMediaItem
    from sunday_prep.lib.openlp_items import make_video_item

    video = tmp_path / '1 Khmer worship.mp4'
    video.write_bytes(b'not really a video')
    media_item = MediaMediaItem.__new__(MediaMediaItem)  # skip building the library UI
    media_item.clapperboard = None
    controller = MagicMock()
    controller.media_length.return_value = 245000
    registry.register('media_controller', controller)
    media_plugin = _fake_plugin('media', media_item=media_item)
    registry.register('plugin_manager', _plugin_manager(media=media_plugin))

    item = make_video_item(video, 'Sunday Prep: Worship video 1 - 1 Khmer worship')
    assert item.title == 'Sunday Prep: Worship video 1 - 1 Khmer worship'
    assert item.processor == 'vlc'
    assert item.get_frames()[0]['title'] == '1 Khmer worship.mp4'
    controller.media_length.assert_called_once_with(str(video))


def test_black_between_videos(registry, qapp):
    """The black backdrop goes up when a video goes live, stays between videos, and goes for slides/Show Desktop."""
    from openlp.core.ui import HideMode
    sys.path.insert(0, str(REPO))
    from sunday_prep.lib import video_backdrop
    QtCore = __import__(qt.__name__ + '.QtCore', fromlist=['QtCore'])
    QtWidgets = __import__(qt.__name__ + '.QtWidgets', fromlist=['QtWidgets'])

    projector = QtWidgets.QWidget()
    projector.setGeometry(QtCore.QRect(100, 50, 640, 360))
    video = SimpleNamespace(is_media=lambda: True)
    slides = SimpleNamespace(is_media=lambda: False)
    live = SimpleNamespace(is_live=True, displays=[projector], service_item=video, _current_hide_mode=None)
    assert video_backdrop.install(live, force=True)

    def go_live(item):
        live.service_item = item
        video_backdrop._after_process_item(live, None)

    go_live(video)
    assert video_backdrop.is_shown()
    assert video_backdrop._state['window'].geometry() == projector.geometry()
    go_live(video)  # next video
    assert video_backdrop.is_shown()
    go_live(slides)  # waits for OpenLP's fade before going
    assert video_backdrop.is_shown()
    video_backdrop._state['timer'].timeout.emit()
    assert not video_backdrop.is_shown()
    go_live(video)
    live._current_hide_mode = HideMode.Screen  # Show Desktop
    video_backdrop._after_set_hide_mode(live, None, HideMode.Screen)
    assert not video_backdrop.is_shown()
    live._current_hide_mode = None
    video_backdrop._after_set_hide_mode(live, None, None)
    assert video_backdrop.is_shown()
    video_backdrop.set_enabled(False)
    assert not video_backdrop.is_shown()
    video_backdrop.set_enabled(True)


def test_songs_in_and_double_ones_tidied(registry, tmp_path, monkeypatch):
    """Songs read from files go into OpenLP's own library; one of two is kept, with what the other had."""
    from openlp.core.db.manager import DBManager
    from openlp.plugins.songs.lib.db import init_schema
    sys.path.insert(0, str(REPO))
    from sunday_prep.lib import live_api, song_add, song_edit
    manager = DBManager('songs', init_schema, db_file_path=tmp_path / 'songs.sqlite')
    songs = _fake_plugin('songs', media_item=MagicMock())
    songs.manager = manager
    registry.register('songs_manager', manager)
    registry.register('plugin_manager', _plugin_manager(songs=songs))
    registry.register('theme_manager', SimpleNamespace(get_theme_names=lambda: []))
    registry.register('service_manager', SimpleNamespace(service_items=[]))
    monkeypatch.setattr(song_edit, '_store_path', lambda: tmp_path / 'kept' / 'song_versions.json')

    def on_main(work):
        return work()
    text = 'Grace\n\nVerse 1\nAmazing grace how sweet the sound\n\nChorus 1\nMy chains are gone\n\n'
    found = song_add.read([('a.txt', text.encode()), ('b.txt', (
        text + 'CCLI Song # 4768151\nJohn Newton\n© 2006 x\n').encode())], on_main)
    assert [s['twice'] for s in found['songs']] == [False, True] and not any(s['known'] for s in found['songs'])
    first = song_add.add(found['token'], [0], 'Hymns', False, False, on_main)
    again = song_add.add(found['token'], [0], 'Hymns', False, False, on_main)  # the answer got lost: asked twice
    assert first == again and len(song_add.library(on_main)) == 1
    song_add.add(found['token'], [1], 'Old', False, True, on_main)
    with pytest.raises(ValueError):
        song_add.add(found['token'], [1], '', False, True, on_main)

    known = song_add.read([('a.txt', text.encode())], on_main)['songs'][0]['known']
    assert known['kind'] == 'same'
    group, = song_add.duplicates(on_main)['groups']
    better, worse = group['songs']
    assert group['kind'] == 'same' and better['ccli'] == '4768151'  # the fuller one is suggested
    for song_id, comments in ((worse['id'], 'From the old computer'), (better['id'], 'Tempo: 72 bpm, 3/4')):
        song_edit.save_song(dict(song_edit.song_content(song_edit._song(song_id)), id=song_id, comments=comments))
    song_add.keep_one(worse['id'], [better['id']])
    left, = song_add.library(on_main)
    # the click's tempo comes along, though the kept song has notes of its own
    assert left['comments'] == 'From the old computer\nTempo: 72 bpm, 3/4'
    assert left['id'] == worse['id'] and left['ccli'] == '4768151' and left['authors'] == ['John Newton']
    assert left['folders'] == ['Hymns', 'Old'] and left['copyright'] == '2006 x'
    assert [d['title'] for d in song_edit.deleted_songs()] == ['Grace']
    assert song_add.send_out('text', 'Hymns', '', on_main)[0] == 'Hymns.zip'
    assert live_api.song_folders() == ['Hymns', 'Old']


def test_powerpoint_slide_notes(registry):
    from openlp.core.lib import serviceitem
    from sunday_prep.lib import speaker
    item = serviceitem.ServiceItem(None)
    item.slides = [{'title': '1', 'notes': 'Tell the story\r\nSlowly '}, {'title': '2', 'notes': None}]
    assert speaker._slide_notes(SimpleNamespace(selected_row=0), item) == ''  # a presentation without any notes
    item.add_capability(serviceitem.ItemCapabilities.HasNotes)
    assert speaker._slide_notes(SimpleNamespace(selected_row=0), item) == 'Tell the story\nSlowly'
    assert speaker._slide_notes(SimpleNamespace(selected_row=1), item) == ''
    assert speaker._slide_notes(SimpleNamespace(selected_row=9), item) == ''


def test_theme_video_plays_on_every_openlp(registry):
    """OpenLP 3.1.5's service items have no requires_video(): the video behind the words must start there too."""
    from openlp.core.lib.serviceitem import ItemCapabilities
    from sunday_prep.lib import projector
    live = SimpleNamespace(is_live=True, current_hide_mode=None, media_info=SimpleNamespace(is_theme_background=True))
    for has, plays in ((ItemCapabilities.HasBackgroundVideo, True), (ItemCapabilities.HasBackgroundAudio, False)):
        media = SimpleNamespace(will_autoplay_media=False)
        item = SimpleNamespace(is_capable=lambda capability, has=has: capability == has)
        projector._after_decide_autoplay(media, None, item, live)
        assert media.will_autoplay_media is plays
