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

from .lib.builder import SUB_FOLDERS, SundayPrepBuilder

# Use whichever Qt binding OpenLP itself loaded: PyQt5 in OpenLP 3.1.x, PySide6 in newer versions.
if 'PySide6' in sys.modules:
    from PySide6 import QtWidgets
else:
    from PyQt5 import QtWidgets

log = logging.getLogger(__name__)

__version__ = '1.0.0'

# Must match de_hump(class name): SundayPrepPlugin -> sunday_prep_plugin
PLUGIN_NAME = 'sunday_prep'
FOLDER_KEY = f'{PLUGIN_NAME}/folder'
DELAY_KEY = f'{PLUGIN_NAME}/loop delay'

Settings.extend_default_settings({
    f'{PLUGIN_NAME}/status': PluginStatus.Inactive,
    FOLDER_KEY: '',
    DELAY_KEY: 8,
})


class SundayPrepPlugin(Plugin):
    log.info('Sunday Prep plugin loaded')

    def __init__(self):
        super().__init__(PLUGIN_NAME, version=__version__)
        self.weight = 10
        self.icon_path = UiIcons().clone
        self.icon = self.icon_path
        self.menu = None
        State().add_service(self.name, self.weight, is_plugin=True)
        State().update_pre_conditions(self.name, self.check_pre_conditions())

    # ----- plugin lifecycle -------------------------------------------------------------------------------------

    def add_tools_menu_item(self, tools_menu):
        self.menu = QtWidgets.QMenu(translate('SundayPrep', 'Sunday Prep'), tools_menu)
        self.menu.addAction(create_action(self.menu, 'sundayPrepRun',
                                          text=translate('SundayPrep', 'Prepare this Sunday'),
                                          statustip=translate('SundayPrep', 'Fill announcements, sermon and closing '
                                                                            'loop from the Sunday folder.'),
                                          triggers=self.on_prepare))
        self.menu.addSeparator()
        self.menu.addAction(create_action(self.menu, 'sundayPrepFolder',
                                          text=translate('SundayPrep', 'Choose Sunday folder...'),
                                          triggers=self.on_choose_folder))
        self.menu.addAction(create_action(self.menu, 'sundayPrepDelay',
                                          text=translate('SundayPrep', 'Set loop timing...'),
                                          triggers=self.on_set_delay))
        tools_menu.addMenu(self.menu)
        self.menu.menuAction().setVisible(False)

    def initialise(self):
        super().initialise()
        if self.menu:
            self.menu.menuAction().setVisible(True)

    def finalise(self):
        if self.menu:
            self.menu.menuAction().setVisible(False)
        super().finalise()

    @staticmethod
    def about():
        return translate('SundayPrep', '<strong>Sunday Prep</strong><br />Fills the walk-in announcement loop, '
                                       'the sermon slides and the closing loop from a shared folder, so the service '
                                       'is ready with one click: Tools &gt; Sunday Prep &gt; Prepare this Sunday.')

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
        folder = self._folder()
        if folder is None or not folder.is_dir():
            folder = self.on_choose_folder()
            if folder is None:
                return
        if not self.service_manager.service_items:
            QtWidgets.QMessageBox.information(
                self.main_window, translate('SundayPrep', 'Sunday Prep'),
                translate('SundayPrep', 'Open your Sunday template first, then choose Prepare this Sunday again.'))
            return
        # Imported here so a problem in OpenLP's internals can't stop OpenLP itself from starting.
        from .lib.openlp_items import make_image_item, make_pdf_item
        builder = SundayPrepBuilder(self.service_manager, make_image_item, make_pdf_item)
        report = builder.run(folder, self.settings.value(DELAY_KEY))
        log.info('Sunday Prep report:\n%s', report.text)
        box = QtWidgets.QMessageBox.warning if report.warnings else QtWidgets.QMessageBox.information
        box(self.main_window, translate('SundayPrep', 'Sunday Prep'), report.text)

    def on_choose_folder(self):
        start = str(self._folder() or Path.home())
        chosen = QtWidgets.QFileDialog.getExistingDirectory(
            self.main_window, translate('SundayPrep', 'Choose the shared Sunday folder'), start)
        if not chosen:
            return None
        folder = Path(chosen)
        for name in SUB_FOLDERS:
            try:
                (folder / name).mkdir(exist_ok=True)
            except OSError:
                log.exception('Could not create %s', folder / name)
        self.settings.setValue(FOLDER_KEY, str(folder))
        return folder

    def on_set_delay(self):
        value, ok = QtWidgets.QInputDialog.getInt(
            self.main_window, translate('SundayPrep', 'Loop timing'),
            translate('SundayPrep', 'Seconds each announcement stays on screen:'),
            int(self.settings.value(DELAY_KEY)), 2, 120, 1)
        if ok:
            self.settings.setValue(DELAY_KEY, value)

    def _folder(self):
        value = self.settings.value(FOLDER_KEY)
        return Path(value) if value else None
