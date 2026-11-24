"""
Sunday Prep: fills this week's announcement loop, sermon slides and closing loop from a shared folder.

Install by copying the whole ``sunday_prep`` folder to OpenLP's community plugins folder; see docs/INSTALL-iMac.md.
"""
import logging
import sys
from pathlib import Path

from openlp.core.common.enum import PluginStatus
from openlp.core.common.i18n import translate
from openlp.core.common.settings import Settings
from openlp.core.lib.plugin import Plugin, StringContent
from openlp.core.lib.ui import create_action
from openlp.core.state import State
from openlp.core.ui.icons import UiIcons

from .lib.builder import SUB_FOLDERS, Report, SundayPrepBuilder

NEW_SONGS_FOLDER = 'New songs'
LIBRARY_REPORT_FILE = 'Song library check.txt'

# Use whichever Qt binding OpenLP itself loaded: PyQt5 in OpenLP 3.1.x, PySide6 in newer versions.
if 'PySide6' in sys.modules:
    from PySide6 import QtCore, QtWidgets
else:
    from PyQt5 import QtCore, QtWidgets

log = logging.getLogger(__name__)

__version__ = '1.7.0'

# Must match de_hump(class name): SundayPrepPlugin -> sunday_prep_plugin
PLUGIN_NAME = 'sunday_prep'
FOLDER_KEY = f'{PLUGIN_NAME}/folder'
DELAY_KEY = f'{PLUGIN_NAME}/loop delay'
BACKGROUND_KEY = f'{PLUGIN_NAME}/loops in background'
AUTO_KEY = f'{PLUGIN_NAME}/auto prepare templates'

Settings.extend_default_settings({
    f'{PLUGIN_NAME}/status': PluginStatus.Inactive,
    FOLDER_KEY: '',
    DELAY_KEY: 8,
    BACKGROUND_KEY: True,
    AUTO_KEY: True,
})


class SundayPrepPlugin(Plugin):
    log.info('Sunday Prep plugin loaded')

    def __init__(self):
        super().__init__(PLUGIN_NAME, version=__version__)
        self.weight = 10
        self.icon_path = UiIcons().clone
        self.icon = self.icon_path
        self.menu = None
        self.background_action = None
        self.auto_action = None
        self._watch_timer = None
        self._last_service_path = None
        self._busy = False
        State().add_service(self.name, self.weight, is_plugin=True)
        State().update_pre_conditions(self.name, self.check_pre_conditions())

    # ----- plugin lifecycle -------------------------------------------------------------------------------------

    def add_tools_menu_item(self, tools_menu):
        self.menu = QtWidgets.QMenu(translate('SundayPrep', 'Sunday Prep'), tools_menu)
        self.menu.addAction(create_action(self.menu, 'sundayPrepRun',
                                          text=translate('SundayPrep', 'Prepare this Sunday'),
                                          statustip=translate('SundayPrep', 'Fill announcements, sermon, giving and '
                                                                            'closing loops from the Sunday folder.'),
                                          triggers=self.on_prepare))
        self.menu.addAction(create_action(self.menu, 'sundayPrepAddSong',
                                          text=translate('SundayPrep', 'Add song from text...'),
                                          statustip=translate('SundayPrep', 'Paste lyrics (e.g. from a photo via '
                                                                            'Google Lens) to add a new song.'),
                                          triggers=self.on_add_song))
        self.menu.addAction(create_action(self.menu, 'sundayPrepCheckSongs',
                                          text=translate('SundayPrep', 'Check song library'),
                                          statustip=translate('SundayPrep', 'List songs that need tidying up.'),
                                          triggers=self.on_check_library))
        self.menu.addSeparator()
        self.menu.addAction(create_action(self.menu, 'sundayPrepFolder',
                                          text=translate('SundayPrep', 'Choose Sunday folder...'),
                                          triggers=self.on_choose_folder))
        self.menu.addAction(create_action(self.menu, 'sundayPrepDelay',
                                          text=translate('SundayPrep', 'Set loop timing...'),
                                          triggers=self.on_set_delay))
        self.background_action = create_action(
            self.menu, 'sundayPrepBackground',
            text=translate('SundayPrep', 'Keep OpenLP in the background during loops'),
            statustip=translate('SundayPrep', 'Stop looping slides from bringing OpenLP to the front.'),
            checked=bool(self.settings.value(BACKGROUND_KEY)), triggers=self.on_toggle_background)
        self.menu.addAction(self.background_action)
        self.auto_action = create_action(
            self.menu, 'sundayPrepAuto',
            text=translate('SundayPrep', 'Prepare and save automatically when a template opens'),
            statustip=translate('SundayPrep', 'Opening e.g. "Morning Service Template" prepares it and saves it as '
                                              '"Morning, <date>".'),
            checked=bool(self.settings.value(AUTO_KEY)), triggers=self.on_toggle_auto)
        self.menu.addAction(self.auto_action)
        tools_menu.addMenu(self.menu)
        self.menu.menuAction().setVisible(False)

    def initialise(self):
        super().initialise()
        if self.menu:
            self.menu.menuAction().setVisible(True)
        self._apply_background_setting()
        self._start_watching_templates()

    def finalise(self):
        if self.menu:
            self.menu.menuAction().setVisible(False)
        if self._watch_timer:
            self._watch_timer.stop()
        from .lib import quiet_loops
        quiet_loops.set_enabled(False)  # back to OpenLP's normal behaviour while the plugin is switched off
        super().finalise()

    def _apply_background_setting(self):
        from .lib import quiet_loops
        enabled = bool(self.settings.value(BACKGROUND_KEY))
        quiet_loops.set_enabled(enabled)
        if enabled and not quiet_loops.is_installed():
            try:
                live = self.live_controller
            except Exception:
                live = None
            if live is None or not quiet_loops.install(live):
                log.warning('Sunday Prep: "Keep OpenLP in the background" is not available in this OpenLP version')

    def on_toggle_background(self, checked=None):
        if checked is None and self.background_action is not None:
            checked = self.background_action.isChecked()
        self.settings.setValue(BACKGROUND_KEY, bool(checked))
        self._apply_background_setting()

    @staticmethod
    def about():
        return translate('SundayPrep', '<strong>Sunday Prep</strong><br />Fills the walk-in announcement loop, '
                                       'the sermon slides and the closing loop from a shared folder, so the service '
                                       'is ready with one click: Tools &gt; Sunday Prep &gt; Prepare this Sunday. '
                                       'Also adds songs from pasted text and checks the song library.')

    def set_plugin_text_strings(self):
        self.text_strings[StringContent.Name] = {
            'singular': translate('SundayPrep', 'Sunday Prep', 'name singular'),
            'plural': translate('SundayPrep', 'Sunday Prep', 'name plural')
        }
        self.text_strings[StringContent.VisibleName] = {
            'title': translate('SundayPrep', 'Sunday Prep', 'container title')
        }

    # ----- menu actions -----------------------------------------------------------------------------------------

    def on_prepare(self):
        report = self._prepare()
        if report is not None:
            self._show_report(report)

    def _prepare(self):
        """Fill the open service from the Sunday folder. Returns the Report, or None if nothing could be done."""
        folder = self._folder()
        if folder is None or not folder.is_dir():
            folder = self.on_choose_folder()
            if folder is None:
                return None
        for name in SUB_FOLDERS + [NEW_SONGS_FOLDER]:  # in case one was deleted or renamed
            try:
                (folder / name).mkdir(exist_ok=True)
            except OSError:
                log.exception('Could not create %s', folder / name)
        if not self.service_manager.service_items:
            from .lib.ui import ask
            if not ask(self.main_window, translate('SundayPrep', 'Sunday Prep'),
                       translate('SundayPrep', 'This service is empty. Did you mean to open your Sunday template '
                                               'first?\n\nOr fill this empty service from the Sunday folder anyway? '
                                               'Items are added in a default order for you to arrange.'),
                       translate('SundayPrep', 'Fill it anyway'), translate('SundayPrep', 'Cancel')):
                return None
        # Imported here so a problem in OpenLP's internals can't stop OpenLP itself from starting.
        from .lib.openlp_items import make_image_item, make_pdf_item
        builder = SundayPrepBuilder(self.service_manager, make_image_item, make_pdf_item)
        from .lib.autorun import service_name
        service = service_name(self.service_manager.file_name())
        report = builder.run(folder, self.settings.value(DELAY_KEY), service=service)
        if service:
            report.done.insert(0, f'{service} service')
        self._import_new_songs(folder, report)
        log.info('Sunday Prep report:\n%s', report.text)
        return report

    def _show_report(self, report, extra=''):
        text = report.text + (f'\n\n{extra}' if extra else '')
        box = QtWidgets.QMessageBox.warning if report.warnings else QtWidgets.QMessageBox.information
        box(self.main_window, translate('SundayPrep', 'Sunday Prep'), text)

    # ----- automatic: opening a template prepares it and saves this week's service --------------------------------

    def _start_watching_templates(self):
        if self._watch_timer is None:
            self._watch_timer = QtCore.QTimer()
            self._watch_timer.setInterval(1000)
            self._watch_timer.timeout.connect(self._check_open_service)
        try:
            self._last_service_path = self.service_manager.file_name()
        except Exception:
            self._last_service_path = None
        self._watch_timer.start()

    def _check_open_service(self):
        """Runs every second: notices when a different service file has been opened."""
        try:
            path = self.service_manager.file_name()
        except Exception:
            return
        if path == self._last_service_path or self._busy:
            return
        self._last_service_path = path
        from .lib.autorun import service_label
        if path and service_label(path) and self.settings.value(AUTO_KEY) and self.service_manager.service_items:
            QtCore.QTimer.singleShot(300, lambda: self.auto_prepare(path))

    def auto_prepare(self, template):
        """Prepare the template that was just opened, then save it as this week's service next to it."""
        from .lib.autorun import weekly_path
        from .lib.folders import upcoming_sunday
        from .lib.ui import ask
        if self.service_manager.file_name() != template or self._busy:
            return
        self._busy = True
        try:
            report = self._prepare()
            if report is None:
                return
            if report.placed_new:
                self._show_report(report, 'This week\'s service was NOT saved automatically, because new items were '
                                          'added. Arrange them, then File > Save to update the template, and open '
                                          'the template again.')
                return
            target = weekly_path(template, upcoming_sunday())
            if target.exists() and not ask(
                    self.main_window, translate('SundayPrep', 'Sunday Prep'),
                    f'"{target.name}" already exists (it may have changes made since it was saved).\n\n'
                    f'Replace it with the freshly prepared service?', 'Replace it', 'Keep the existing one'):
                self.service_manager.load_file(target)
                self._last_service_path = self.service_manager.file_name()
                self._show_report(report, f'Opened the existing "{target.name}" instead; nothing was replaced.')
                return
            self.service_manager.set_file_name(target)
            saved = self.service_manager.save_file()
            self._last_service_path = self.service_manager.file_name()
            if saved is False:
                self._show_report(report, f'Could not save "{target.name}". Use File > Save As.')
            else:
                self._show_report(report, f'Saved as "{target.name}" next to the template. '
                                          f'The template itself was not changed.')
        except Exception as error:
            log.exception('Sunday Prep: automatic prepare failed')
            QtWidgets.QMessageBox.warning(self.main_window, translate('SundayPrep', 'Sunday Prep'),
                                          f'Automatic preparing stopped ({error}). Use Prepare this Sunday and '
                                          f'File > Save As by hand this week.')
        finally:
            self._busy = False

    def on_toggle_auto(self, checked=None):
        if checked is None and self.auto_action is not None:
            checked = self.auto_action.isChecked()
        self.settings.setValue(AUTO_KEY, bool(checked))

    def on_choose_folder(self):
        start = str(self._folder() or Path.home())
        chosen = QtWidgets.QFileDialog.getExistingDirectory(
            self.main_window, translate('SundayPrep', 'Choose the shared Sunday folder'), start)
        if not chosen:
            return None
        folder = Path(chosen)
        for name in SUB_FOLDERS + [NEW_SONGS_FOLDER]:
            try:
                (folder / name).mkdir(exist_ok=True)
            except OSError:
                log.exception('Could not create %s', folder / name)
        self.settings.setValue(FOLDER_KEY, str(folder))
        return folder

    def on_set_delay(self):
        value, ok = QtWidgets.QInputDialog.getInt(
            self.main_window, translate('SundayPrep', 'Loop timing'),
            translate('SundayPrep', 'Seconds each looping slide stays on screen:'),
            int(self.settings.value(DELAY_KEY)), 2, 120, 1)
        if ok:
            self.settings.setValue(DELAY_KEY, value)

    def _import_new_songs(self, folder, report: Report):
        """Add any song text files from the New songs folder to the library."""
        try:
            from .lib.openlp_songs import import_new_songs
            done, warnings = import_new_songs(folder / NEW_SONGS_FOLDER)
        except Exception as error:
            done, warnings = [], [f'New songs: could not be checked ({error}).']
        report.done.extend(done)
        report.warnings.extend(warnings)

    def on_add_song(self):
        from .lib.openlp_songs import check_songs_available, save_song, songs_with_title
        from .lib.ui import AddSongDialog
        try:
            check_songs_available()
        except Exception as error:
            QtWidgets.QMessageBox.warning(self.main_window, translate('SundayPrep', 'Add song'), str(error))
            return
        dialog = AddSongDialog(self.main_window, songs_with_title, save_song)
        if dialog.exec() and dialog.saved_title:
            QtWidgets.QMessageBox.information(
                self.main_window, translate('SundayPrep', 'Add song'),
                f'"{dialog.saved_title}" was added to the song library.\n\nFind it in the Songs list to check '
                f'the slides, or add it to the service.')

    def on_check_library(self):
        from .lib.library_check import check_library
        from .lib.openlp_songs import load_library
        from .lib.ui import ReportDialog
        try:
            report = check_library(load_library())
        except Exception as error:
            QtWidgets.QMessageBox.warning(self.main_window, translate('SundayPrep', 'Check song library'), str(error))
            return
        saved_to = None
        folder = self._folder()
        if folder and folder.is_dir():
            try:
                (folder / LIBRARY_REPORT_FILE).write_text(report.text, encoding='utf-8')
                saved_to = folder / LIBRARY_REPORT_FILE
            except OSError:
                log.exception('Could not save the library report')
        ReportDialog(self.main_window, translate('SundayPrep', 'Song library check'), report.text, saved_to).exec()

    def _folder(self):
        value = self.settings.value(FOLDER_KEY)
        return Path(value) if value else None
