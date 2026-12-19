"""
End-to-end check: start a real OpenLP (portable mode, no window needed) with the plugin installed in its community
plugins folder, then run "Prepare this Sunday" twice against OpenLP's real service manager.

    OPENLP_SRC=/path/to/openlp-3.1.2 QT_QPA_PLATFORM=offscreen python tests/e2e_openlp.py /tmp/some-empty-dir

Prints a JSON result and exits 0 on success.
"""
import json
import os
import shutil
import sys
import traceback
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
work = Path(sys.argv[1]).resolve()
# OpenLP loads community plugins from the *system* OpenLP data folder, even in portable mode
# (macOS: ~/Library/Application Support/openlp/Data). Sandbox it for the test (Linux: $XDG_DATA_HOME/openlp).
os.environ['XDG_DATA_HOME'] = str(work / 'system-data')
system_data = work / 'system-data' / 'openlp'
sys.path.insert(0, os.environ['OPENLP_SRC'])
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PyQt5 import QtCore, QtWidgets  # noqa: E402

from openlp.core.common.enum import PluginStatus  # noqa: E402
from openlp.core.common.settings import Settings  # noqa: E402
from openlp.core.version import get_version  # noqa: E402

shutil.rmtree(work, ignore_errors=True)
data = work / 'Data'
sunday = work / 'Sunday'
template_images = work / 'template-images'
for folder in (data, sunday / 'Announcements', sunday / 'Sermon', sunday / 'Giving', sunday / 'New songs',
               template_images):
    folder.mkdir(parents=True)

# 1. Install the plugin exactly as the guide says
shutil.copytree(REPO / 'sunday_prep', system_data / 'contrib' / 'plugins' / 'sunday_prep',
                ignore=shutil.ignore_patterns('__pycache__'))


COLOURS = {'orange': (255, 140, 0), 'green': (0, 140, 60), 'navy': (20, 30, 90), 'red': (200, 30, 30)}


def png(path, colour):
    import fitz  # PyMuPDF; Qt can't be started before OpenLP starts it
    pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 320, 180), False)
    pix.set_rect(pix.irect, COLOURS[colour])
    pix.save(str(path))
    return path


def pdf(path, pages):
    import fitz
    doc = fitz.open()
    for n in range(pages):
        page = doc.new_page()
        page.insert_text((72, 72), f'Sermon slide {n + 1}', fontsize=36)
    doc.save(str(path))


png(sunday / 'Announcements' / '1 Youth camp.png', 'orange')
png(sunday / 'Announcements' / '2 Picnic.png', 'green')
pdf(sunday / 'Sermon' / 'Hope.pdf', 3)
# Two short karaoke videos for the afternoon service only
import subprocess  # noqa: E402
(sunday / 'Worship videos' / 'Afternoon').mkdir(parents=True)
for n, name in enumerate(['1 Song A.mp4', '2 Song B.mp4'], 1):
    subprocess.run(['ffmpeg', '-loglevel', 'error', '-f', 'lavfi', '-i', 'testsrc=duration=2:size=320x180:rate=10',
                    '-pix_fmt', 'yuv420p', str(sunday / 'Worship videos' / 'Afternoon' / name)], check=True)
png(sunday / 'Giving' / '1 Tithes and offerings.png', 'green')
png(sunday / 'Giving' / '2 Building fund.png', 'red')
# A new song, as the worship leader would save it (SongSelect-style text)
(sunday / 'New songs' / 'way maker.txt').write_text(
    'Way Maker\n\nVerse 1\nYou are here moving in our midst\n\nChorus\nWay maker miracle worker\n'
    'Promise keeper\n\nVerse 2\nYou are here touching every heart\n\nChorus\n\n'
    'CCLI Song # 7115744\nOsinachi Kalu Okoro Egbu\n\u00a9 2016 Integrity Music Europe\n', encoding='utf-8')
PASTED = '''Goodness Of God

Verse 1
G            C          G
I love You Lord
For Your mercy never fails me

Chorus
All my life You have been faithful (x2)

Bridge
Your goodness is running after me

Chorus
'''
for name in ('Welcome to Sunday', 'Tithes & Offerings', 'Communion'):
    png(template_images / f'{name}.png', 'navy')

# 2. Pre-seed portable settings: skip first-run wizard, enable plugins, point at the Sunday folder
Settings.setDefaultFormat(Settings.IniFormat)
Settings.set_filename(data / 'OpenLP.ini')
seed = Settings()
seed.setValue('core/has run wizard', True)
seed.setValue('core/application version', get_version()['full'])
seed.setValue('core/show splash', False)
seed.setValue('core/update check', False)
for plugin in ('images', 'presentations', 'songs', 'custom', 'media', 'sunday_prep'):
    seed.setValue(f'{plugin}/status', PluginStatus.Active)
seed.setValue('sunday_prep/folder', str(sunday))
seed.setValue('sunday_prep/loop delay', 7)
seed.setValue('sunday_prep/auto prepare templates', False)  # switched on later in the test
seed.sync()
del seed

# 3. Never block on dialogs; record what the plugin shows
messages = []
for kind in ('information', 'warning', 'critical'):
    setattr(QtWidgets.QMessageBox, kind,
            staticmethod(lambda parent, title, text, *a, _k=kind, **k: messages.append((_k, title, text)) or
                         QtWidgets.QMessageBox.Ok))
QtWidgets.QMessageBox.question = staticmethod(lambda *a, **k: QtWidgets.QMessageBox.Yes)

result = {}


def titles(sm):
    return [entry['service_item'].title for entry in sm.service_items]


def scenario():
    try:
        from openlp.core.common.registry import Registry
        from contrib.plugins.sunday_prep.lib.openlp_items import make_image_item
        registry = Registry()
        sm = registry.get('service_manager')
        plugin = registry.get('sunday_prep_plugin')
        result['plugin_active'] = plugin.is_active()
        result['menu_visible'] = plugin.menu.menuAction().isVisible()
        result['menu_in_tools'] = plugin.menu.menuAction() in registry.get('main_window').tools_menu.actions()

        # A template like the church's: welcome image, songs, tithes, communion, welcome image
        def add(name):
            sm.add_service_item(make_image_item([template_images / f'{name}.png'], name, False, 0))
        sm.new_file()
        for name in ('Welcome to Sunday', 'Tithes & Offerings', 'Communion', 'Welcome to Sunday'):
            add(name)
        template = work / 'Sunday Template.osz'
        sm.set_file_name(template)
        sm.save_file()
        result['template_saved'] = template.is_file()

        # Sunday morning: open template, Prepare this Sunday
        sm.load_file(template)
        result['loaded_template'] = titles(sm)
        plugin.on_prepare()
        result['first_run'] = titles(sm)
        giving = next(e['service_item'] for e in sm.service_items if e['service_item'].title.endswith('Giving loop'))
        result['giving'] = [giving.auto_play_slides_loop, giving.timed_slide_interval, len(giving.slides)]
        result['first_run_message'] = messages[-1][2] if messages else None
        ann = next(e['service_item'] for e in sm.service_items if e['service_item'].title.endswith('Announcements'))
        result['announcement_loop'] = [ann.auto_play_slides_loop, ann.timed_slide_interval, len(ann.slides)]
        sermon = next(e['service_item'] for e in sm.service_items if 'Sermon' in e['service_item'].title)
        result['sermon'] = [sermon.name, sermon.processor, len(sermon.slides)]

        # Operator drags announcements after the welcome image, saves over the template
        moved = sm.service_items.pop(0)
        sm.service_items.insert(1, moved)
        sm.save_file()

        # Next week: new sermon + 3 announcements; reopen the template and prepare again
        (sunday / 'Sermon' / 'Hope.pdf').unlink()
        pdf(sunday / 'Sermon' / 'Joy.pdf', 2)
        png(sunday / 'Announcements' / '3 Baptisms.png', 'red')
        sm.load_file(template)
        plugin.on_prepare()
        result['second_run'] = titles(sm)
        ann = next(e['service_item'] for e in sm.service_items if e['service_item'].title.endswith('Announcements'))
        result['second_announcement_slides'] = len(ann.slides)

        # Save as this week's service and open it again: what the operator does on Sunday
        week = work / '2026-11-29.osz'
        sm.set_file_name(week)
        sm.save_file()
        sm.load_file(week)
        result['reopened'] = titles(sm)
        ann = next(e['service_item'] for e in sm.service_items if e['service_item'].title.endswith('Announcements'))
        result['reopened_loop'] = [ann.auto_play_slides_loop, ann.timed_slide_interval]

        # ----- Songs -----
        songs_plugin = registry.get('plugin_manager').get_plugin_by_name('songs')
        songs_media = songs_plugin.media_item

        def song_slides(title_word):
            hits = songs_media.search(title_word, False)
            if not hits:
                return None
            list_item = songs_media.create_item_from_id(hits[0][0])
            item = songs_media.build_service_item(list_item)
            return [hits[0][1], [frame.get('verse', '') for frame in item.slides]]

        result['new_songs_folder'] = {
            'slides': song_slides('way maker'),
            'moved_to_imported': (sunday / 'New songs' / 'Imported' / 'way maker.txt').is_file(),
            'summary_mentions_it': 'New song added: "Way Maker"' in (result['first_run_message'] or ''),
        }

        # "Add song from text": paste into the real dialog and press Add
        import contrib.plugins.sunday_prep.lib.ui as ui

        def fake_exec(dialog):
            dialog.text_edit.setPlainText(PASTED)
            result['dialog_preview'] = dialog.preview.toPlainText()
            dialog.on_add()
            return 1
        ui.AddSongDialog.exec = fake_exec
        plugin.on_add_song()
        result['pasted_song'] = song_slides('goodness')
        result['add_song_message'] = messages[-1][2]

        # Check song library
        reports = []
        ui.ReportDialog.exec = lambda dialog: reports.append(dialog.findChild(QtWidgets.QPlainTextEdit)
                                                             .toPlainText()) or 1
        plugin.on_check_library()
        result['library_report'] = reports[0] if reports else None
        result['library_report_saved'] = (sunday / 'Song library check.txt').is_file()

        # Send the announcements live, the way double-clicking it on Sunday does: does it start looping by itself?
        live = registry.get('live_controller')
        index = next(i for i, e in enumerate(sm.service_items) if e['service_item'].title.endswith('Announcements'))
        sm.service_manager_list.setCurrentItem(sm.service_manager_list.topLevelItem(index))
        sm.make_live()

        from contrib.plugins.sunday_prep.lib import quiet_loops

        def check_live():
            result['live_title'] = live.service_item.title if live.service_item else None
            result['background_installed'] = quiet_loops.is_installed()
            quiet_loops._state['skipped'] = 0
            result['live_auto_loop'] = [live.play_slides_loop.isChecked(), live.delay_spin_box.value(),
                                        bool(live.timer_id)]
            start_row = live.selected_row
            QtCore.QTimer.singleShot(7500, lambda: finish(start_row))

        def presenter_remote_check():
            from PyQt5.QtTest import QTest
            from PyQt5 import QtCore as QC
            live.on_play_slides_loop(False)
            index = next(i for i, e in enumerate(sm.service_items) if 'Sermon' in e['service_item'].title)
            sm.service_manager_list.setCurrentItem(sm.service_manager_list.topLevelItem(index))
            sm.make_live()
            sermon_title = live.service_item.title
            sm.service_manager_list.setFocus()
            rows = [live.selected_row]
            for key in (QC.Qt.Key_Right, QC.Qt.Key_Right, QC.Qt.Key_Left, QC.Qt.Key_PageDown):
                QTest.keyClick(sm.service_manager_list, key)
                QTest.qWait(700)  # a person clicking a remote, not microseconds apart
                rows.append(live.selected_row)
            result['remote_rows'] = rows
            result['remote_still_sermon'] = live.service_item.title == sermon_title
            # Typing in a text box is left alone
            search = registry.get('songs').search_text_edit if hasattr(registry.get('songs'), 'search_text_edit') \
                else None
            if search is not None:
                search.setText('abc')
                search.setFocus()
                search.setCursorPosition(3)
                QTest.keyClick(search, QC.Qt.Key_Left)
                result['textbox_cursor'] = search.cursorPosition()
                result['textbox_slide_unchanged'] = live.selected_row == rows[-1]

        def finish(start_row):
            result['advanced_by_itself'] = live.selected_row != start_row
            try:
                presenter_remote_check()
            except Exception:
                result['remote_error'] = traceback.format_exc()
            result['raises_skipped_during_loop'] = quiet_loops._state['skipped']
            # Known OpenLP behaviour (not Sunday Prep): when the live display window reloads (e.g. the projector is
            # reconnected), OpenLP reloads the live item and the loop switches off. Record it for the docs.
            live._display_after_loaded_callback()
            result['loop_after_display_reload'] = live.play_slides_loop.isChecked()
            result['messages'] = messages
            (work / 'result.json').write_text(json.dumps(result, indent=2, default=str))
            ok = (result['live_auto_loop'][0] and result['advanced_by_itself'] and
                  result['reopened_loop'] == [True, 7] and result['sermon'][2] == 3 and
                  result['new_songs_folder']['slides'] is not None and result['pasted_song'] is not None and
                  result['library_report_saved'] and result['raises_skipped_during_loop'] > 0 and
                  result['giving'] == [True, 7, 2] and
                  result['first_run'].index('Sunday Prep: Giving loop') ==
                  result['first_run'].index('Tithes & Offerings') - 1 and
                  # Joy.pdf has 2 pages: Right, Right (stays on the last page), Left, Page Down
                  result.get('remote_rows') == [0, 1, 1, 0, 1] and result.get('remote_still_sermon') and
                  result.get('textbox_cursor', 2) == 2 and result.get('textbox_slide_unchanged', True))
            result['main_ok'] = bool(ok)

            # ----- Automatic: opening "Morning Service Template" prepares it and saves "Morning, <date>" -----
            from contrib.plugins.sunday_prep.lib.folders import upcoming_sunday
            registry.get('settings').setValue('sunday_prep/auto prepare templates', True)
            morning = work / 'Morning Service Template.osz'
            shutil.copy(template, morning)
            template_mtime = morning.stat().st_mtime
            expected = work / f'Morning, {upcoming_sunday():%d %B %Y}.osz'
            for service, colour in [('Morning', 'orange'), ('Afternoon', 'red')]:
                (sunday / 'Giving' / service).mkdir(exist_ok=True)
                png(sunday / 'Giving' / service / f'3 Tithes {service}.png', colour)
            sm.load_file(morning)

            def giving_files():
                item = next(e['service_item'] for e in sm.service_items
                            if e['service_item'].title.endswith('Giving loop'))
                return [Path(str(s['path'])).name for s in item.slides]

            def first_afternoon():
                # First time: the videos are new to the template, so nothing is saved automatically. The operator
                # arranges them (here: leaves them where they are), saves the template and opens it again.
                result['first_afternoon_titles'] = titles(sm)
                result['first_afternoon_not_saved'] = not (work / f'Afternoon, {upcoming_sunday():%d %B %Y}.osz'
                                                           ).is_file()
                sm.save_file()
                sm.load_file(work / 'Afternoon Service Template.osz')
                QtCore.QTimer.singleShot(6000, check_afternoon)

            def check_afternoon():
                result['afternoon_giving'] = giving_files()
                result['afternoon_titles'] = titles(sm)
                result['morning_has_videos'] = any('Worship video' in t for t in result['auto_titles'])
                weekly = work / f'Afternoon, {upcoming_sunday():%d %B %Y}.osz'
                import zipfile
                result['afternoon_osz_videos'] = sorted(n for n in zipfile.ZipFile(weekly).namelist()
                                                        if n.endswith('.mp4')) if weekly.is_file() else None
                video_items = [e['service_item'] for e in sm.service_items
                               if e['service_item'].title.startswith('Sunday Prep: Worship video')]
                result['video_lengths'] = [getattr(i, 'media_length', None) for i in video_items]
                result['afternoon_saved'] = (work / f'Afternoon, {upcoming_sunday():%d %B %Y}.osz').is_file()
                (work / 'result.json').write_text(json.dumps(result, indent=2, default=str))
                per_service_ok = (result['first_afternoon_not_saved'] and
                                  result['afternoon_saved'] and len(result['afternoon_giving']) == 3 and
                                  len(result['morning_giving']) == 3 and not result['morning_has_videos'] and
                                  len(result['afternoon_osz_videos'] or []) == 2)
                result['per_service_ok'] = per_service_ok
                video_check()

            def video_check():
                from contrib.plugins.sunday_prep.lib import video_window, video_backdrop
                result['video_fix_applied'] = video_window.install(live, force=True)
                result['backdrop_installed'] = video_backdrop.install(live, force=True)
                result['video_attribute'] = live.vlc_widget.testAttribute(video_window._ATTRIBUTE)
                index = next(i for i, e in enumerate(sm.service_items)
                             if e['service_item'].title.startswith('Sunday Prep: Worship video'))
                sm.service_manager_list.setCurrentItem(sm.service_manager_list.topLevelItem(index))
                sm.make_live()
                registry.get('media_controller').media_play(live)  # the operator presses Play
                QtCore.QTimer.singleShot(2500, video_playing)

            def video_playing():
                player = live.vlc_media_player
                result['video_playing'] = bool(player.is_playing()) or player.get_time() > 0
                result['vlc_window_matches'] = player.get_xwindow() == int(live.vlc_widget.winId())
                backdrop_check()

            def backdrop_check():
                from contrib.plugins.sunday_prep.lib import video_backdrop
                window = video_backdrop._state['window']
                result['backdrop_after_play'] = video_backdrop.is_shown()
                result['backdrop_covers_projector'] = bool(window) and window.geometry() == live.displays[0].geometry()
                # Next video: the old one is taken down before the new one starts; the backdrop must stay up
                videos = [i for i, e in enumerate(sm.service_items)
                          if e['service_item'].title.startswith('Sunday Prep: Worship video')]
                others = [i for i, e in enumerate(sm.service_items) if not e['service_item'].is_media()
                          and not e['service_item'].is_command()]
                result['backdrop_items'] = {'videos': videos, 'others': others}
                if len(videos) > 1:
                    sm.service_manager_list.setCurrentItem(sm.service_manager_list.topLevelItem(videos[1]))
                    sm.make_live()
                result['backdrop_between_videos'] = video_backdrop.is_shown()
                sm.service_manager_list.setCurrentItem(sm.service_manager_list.topLevelItem(others[0]))
                sm.make_live()  # a song/image goes live: backdrop goes after OpenLP's fade
                result['backdrop_right_after_slides'] = video_backdrop.is_shown()
                QtCore.QTimer.singleShot(2500, backdrop_after_fade)

            def backdrop_after_fade():
                from contrib.plugins.sunday_prep.lib import video_backdrop
                from openlp.core.ui import HideMode
                result['backdrop_after_slides'] = video_backdrop.is_shown()
                result['backdrop_show_returned'] = video_backdrop.show()
                result['backdrop_before_desktop'] = video_backdrop.is_shown()
                live.set_hide_mode(HideMode.Screen)  # operator presses Show Desktop
                result['backdrop_after_show_desktop'] = video_backdrop.is_shown()
                live.set_hide_mode(None)
                (work / 'result.json').write_text(json.dumps(result, indent=2, default=str))
                backdrop_ok = (result['backdrop_installed'] and result['backdrop_covers_projector'] and
                               result['backdrop_between_videos'] and result['backdrop_right_after_slides'] and
                               not result['backdrop_after_slides'] and not result['backdrop_after_show_desktop'])
                result['backdrop_ok'] = backdrop_ok
                (work / 'result.json').write_text(json.dumps(result, indent=2, default=str))
                # Playback itself needs a real screen/sound card (it doesn't play headless even without the fix), so
                # it's recorded but not required; what matters is VLC still drawing into the re-created window.
                video_ok = result['video_fix_applied'] and result['video_attribute'] and result['vlc_window_matches']
                os._exit(0 if (result['main_ok'] and result['auto_ok'] and result['per_service_ok'] and video_ok and
                               backdrop_ok)
                         else 2)

            def check_auto():
                result['auto_saved_as'] = expected.name if expected.is_file() else None
                result['auto_open_file'] = Path(str(sm.file_name())).name
                result['template_unchanged'] = morning.stat().st_mtime == template_mtime
                result['auto_titles'] = titles(sm)
                result['auto_message'] = messages[-1][2] if messages else None
                result['messages'] = messages
                (work / 'result.json').write_text(json.dumps(result, indent=2, default=str))
                result['auto_ok'] = (result['auto_saved_as'] == expected.name and result['template_unchanged'] and
                                     result['auto_open_file'] == expected.name)
                result['morning_giving'] = giving_files()
                afternoon = work / 'Afternoon Service Template.osz'
                shutil.copy(template, afternoon)
                sm.load_file(afternoon)
                QtCore.QTimer.singleShot(6000, first_afternoon)

            QtCore.QTimer.singleShot(5000, check_auto)

        QtCore.QTimer.singleShot(1500, check_live)
        return
        result['messages'] = messages
    except Exception:
        result['error'] = traceback.format_exc()
        (work / 'result.json').write_text(json.dumps(result, indent=2, default=str))
        os._exit(1)


sys.argv = ['openlp', '--portable', '--portable-path', str(work), '--no-web-server', '--no-error-form', '-l', 'debug']
import openlp.core.app as openlp_app  # noqa: E402

_original_run = openlp_app.OpenLP.run


def run_then_scenario(self, *args, **kwargs):
    # The Qt application exists by now; start the scenario once OpenLP's event loop is running
    QtCore.QTimer.singleShot(15000, scenario)  # let the display window finish loading
    QtCore.QTimer.singleShot(120000, lambda: os._exit(3))  # safety net
    return _original_run(self, *args, **kwargs)


openlp_app.OpenLP.run = run_then_scenario
openlp_app.main()
