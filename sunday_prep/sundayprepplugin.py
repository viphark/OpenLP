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

# Before OpenLP makes its screens: on the Mac, a screen loading must not spin a nested event loop (see display_guard)
try:
    from .lib import display_guard
    display_guard.install()
except Exception:
    log.exception('Sunday Prep: screen guard')

__version__ = '2.5.7'

# Must match de_hump(class name): SundayPrepPlugin -> sunday_prep_plugin
PLUGIN_NAME = 'sunday_prep'
FOLDER_KEY = f'{PLUGIN_NAME}/folder'
DELAY_KEY = f'{PLUGIN_NAME}/loop delay'
BACKGROUND_KEY = f'{PLUGIN_NAME}/loops in background'
AUTO_KEY = f'{PLUGIN_NAME}/auto prepare templates'
REMOTE_KEY = f'{PLUGIN_NAME}/presenter remote keys'
VIDEO_KEY = f'{PLUGIN_NAME}/keep video visible'
BLACK_KEY = f'{PLUGIN_NAME}/black between videos'
PROJECTOR_KEY = f'{PLUGIN_NAME}/chrome projector'
CLAUDE_KEY = f'{PLUGIN_NAME}/claude api key'
LIVE_AT_START_KEY = f'{PLUGIN_NAME}/open live window at start'
STAGE_NOTES_KEY = f'{PLUGIN_NAME}/speaker notes on stage'

Settings.extend_default_settings({
    f'{PLUGIN_NAME}/status': PluginStatus.Active,  # on by itself once installed (e.g. by the desktop app)
    FOLDER_KEY: '',
    DELAY_KEY: 8,
    BACKGROUND_KEY: True,
    AUTO_KEY: True,
    REMOTE_KEY: True,
    VIDEO_KEY: True,
    BLACK_KEY: True,
    PROJECTOR_KEY: False,
    CLAUDE_KEY: '',
    LIVE_AT_START_KEY: True,
    STAGE_NOTES_KEY: True,
    f'{PLUGIN_NAME}/live window geometry': '',
    f'{PLUGIN_NAME}/operator pin': '',
    f'{PLUGIN_NAME}/presenter pin': '',
    f'{PLUGIN_NAME}/bible look': '',
    f'{PLUGIN_NAME}/bible looks': '',
    f'{PLUGIN_NAME}/bible abbreviations': '',
    f'{PLUGIN_NAME}/sync folder': '',  # shared with the church's other computers; empty: not syncing
    f'{PLUGIN_NAME}/sync name': '',
    f'{PLUGIN_NAME}/sync device': '',
    f'{PLUGIN_NAME}/sync services': '',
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
        self.remote_action = None
        self.video_action = None
        self.black_action = None
        self.projector_action = None
        self.live_at_start_action = None
        self._loads = 0
        self._busy = False
        State().add_service(self.name, self.weight, is_plugin=True)
        State().update_pre_conditions(self.name, self.check_pre_conditions())
        # The Live screen's web endpoints must be added before OpenLP's web server answers its first request
        try:
            from .lib import live_api
            live_api.register_routes()
        except Exception:
            log.exception('Sunday Prep: Live screen not available')
        try:
            from .lib import bible_look
            bible_look.initialise()  # the Bible passages' tags and fonts, before any saved service opens
        except Exception:
            log.exception('Sunday Prep: Bible look not available')
        try:
            from .lib import projector
            projector.start_recording()  # early, so Chrome can show the very first picture OpenLP draws
        except Exception:
            log.exception('Sunday Prep: Chrome projector not available')

    # ----- plugin lifecycle -------------------------------------------------------------------------------------

    def add_tools_menu_item(self, tools_menu):
        self.menu = QtWidgets.QMenu(translate('SundayPrep', 'Sunday Prep'), tools_menu)
        self.menu.addAction(create_action(self.menu, 'sundayPrepRun',
                                          text=translate('SundayPrep', 'Prepare this Sunday'),
                                          statustip=translate('SundayPrep', 'Fill announcements, sermon, giving and '
                                                                            'closing loops from the Sunday folder.'),
                                          triggers=self.on_prepare))
        self.menu.addAction(create_action(self.menu, 'sundayPrepOpenLive',
                                          text=translate('SundayPrep', 'Open Abundant Life Live'),
                                          statustip=translate('SundayPrep', 'Open the Live screen in its own window '
                                                                            '(no browser needed).'),
                                          triggers=self.on_open_live))
        self.live_at_start_action = create_action(
            self.menu, 'sundayPrepLiveAtStart',
            text=translate('SundayPrep', 'Open Abundant Life Live when OpenLP starts'),
            statustip=translate('SundayPrep', 'The Live window opens by itself, where it was last time.'),
            checked=bool(self.settings.value(LIVE_AT_START_KEY)), triggers=self.on_toggle_live_at_start)
        self.menu.addAction(self.live_at_start_action)
        self.menu.addAction(create_action(self.menu, 'sundayPrepOpenLiveBrowser',
                                          text=translate('SundayPrep', 'Open Abundant Life Live in a browser'),
                                          statustip=translate('SundayPrep', 'Open the Live screen in Google Chrome '
                                                                            '(or the default browser).'),
                                          triggers=self.on_open_live_browser))
        self.projector_action = create_action(
            self.menu, 'sundayPrepChromeProjector',
            text=translate('SundayPrep', 'Show the projector in Chrome'),
            statustip=translate('SundayPrep', 'Chrome draws the projector (same themes; videos with no desktop '
                                              'flash). OpenLP takes over again by itself if Chrome closes.'),
            checked=bool(self.settings.value(PROJECTOR_KEY)), triggers=self.on_toggle_projector)
        self.menu.addAction(self.projector_action)
        self.menu.addAction(create_action(self.menu, 'sundayPrepConfidence',
                                          text=translate('SundayPrep', 'Open confidence monitor'),
                                          statustip=translate('SundayPrep', 'Words now and next, with a clock, for '
                                                                            'a stage screen or an iPad.'),
                                          triggers=self.on_open_confidence))
        self.menu.addAction(create_action(self.menu, 'sundayPrepMC',
                                          text=translate('SundayPrep', 'Open MC screen'),
                                          statustip=translate('SundayPrep', 'The order of service and the words to '
                                                                            'say, for the MC\'s screen or iPad.'),
                                          triggers=self.on_open_mc))
        self.menu.addAction(create_action(self.menu, 'sundayPrepClaudeKey',
                                          text=translate('SundayPrep', 'Claude API key...'),
                                          statustip=translate('SundayPrep', 'Switch on Ask Claude, set list, photo '
                                                                            'to song and Khmer drafts.'),
                                          triggers=self.on_claude_key))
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
        self.menu.addSeparator()
        self.remote_action = create_action(
            self.menu, 'sundayPrepRemote',
            text=translate('SundayPrep', 'Presenter remote: arrow keys change slides'),
            statustip=translate('SundayPrep', 'Left/Right and Page Up/Down go to the previous/next slide of what is '
                                              'live, instead of changing service items.'),
            checked=bool(self.settings.value(REMOTE_KEY)), triggers=self.on_toggle_remote)
        self.menu.addAction(self.remote_action)
        self.video_action = create_action(
            self.menu, 'sundayPrepVideo',
            text=translate('SundayPrep', 'Keep videos on screen when using other apps'),
            statustip=translate('SundayPrep', 'Stop the live video disappearing from the projector when you click '
                                              'into another app (Mac).'),
            checked=bool(self.settings.value(VIDEO_KEY)), triggers=self.on_toggle_video)
        self.menu.addAction(self.video_action)
        self.black_action = create_action(
            self.menu, 'sundayPrepBlackVideos',
            text=translate('SundayPrep', 'Keep the projector black between videos'),
            statustip=translate('SundayPrep', 'Show black instead of the desktop when going from one video to the '
                                              'next (Mac). Show Desktop still shows the desktop.'),
            checked=bool(self.settings.value(BLACK_KEY)), triggers=self.on_toggle_black)
        self.menu.addAction(self.black_action)
        tools_menu.addMenu(self.menu)
        self.menu.menuAction().setVisible(False)

    def initialise(self):
        super().initialise()
        if self.menu:
            self.menu.menuAction().setVisible(True)
        self._apply_background_setting()
        self._start_watching_templates()
        self._install_presenter_keys()
        self._install_slideshow()
        self._apply_video_setting()
        self._apply_black_setting()
        self._install_live_screen()
        self._install_projector()
        self._start_recovery()
        # today's backup of the song library, custom slides and themes, once OpenLP has settled
        self.when_screens_ready(lambda: QtCore.QTimer.singleShot(20000, self._daily_backup))
        # the same songs and services on the church's other computers, a little after that
        self.when_screens_ready(lambda: QtCore.QTimer.singleShot(8000, self._start_sync))
        try:
            from .lib import bible_look
            bible_look.initialise()
            self.when_screens_ready(bible_look.start_theme)
        except Exception:
            log.exception('Sunday Prep: Bible look not available')
        try:
            from .lib import theme_design
            self.when_screens_ready(theme_design.refit)  # themes with the words in one part of the screen
        except Exception:
            log.exception('Sunday Prep: theme designer not available')
        try:
            from .lib import seamless_loop
            self.when_screens_ready(seamless_loop.install)  # no black flash each time a looping video starts over
        except Exception:
            log.exception('Sunday Prep: seamless video loops not available')
        if self.settings.value(LIVE_AT_START_KEY):
            # once OpenLP's screens have loaded; shown behind OpenLP, without taking the focus at start-up
            self.when_screens_ready(lambda: self.is_active() and self._open_live_window(quiet=True, activate=False))

    def finalise(self):
        if self.menu:
            self.menu.menuAction().setVisible(False)
        try:
            from .lib import sync
            sync.stop()  # the last changes go to the shared folder
        except Exception:
            log.exception('Sunday Prep: syncing not stopped')
        try:
            from .lib import desktop
            desktop.stop()  # OpenLP's own window back before it closes
        except Exception:
            log.debug('Sunday Prep: desktop link not stopped', exc_info=True)
        try:
            from .lib import recovery
            recovery.stop()  # a normal close: nothing to recover next time
        except Exception:
            log.debug('Sunday Prep: recovery not stopped', exc_info=True)
        from .lib import quiet_loops
        quiet_loops.set_enabled(False)  # back to OpenLP's normal behaviour while the plugin is switched off
        from .lib import video_backdrop
        video_backdrop.set_enabled(False)
        from .lib import projector
        projector.set_enabled(False)  # OpenLP draws the projector again
        try:
            from .lib import live_window
            live_window.close_window()  # it has no parent, so OpenLP closing would not close it
        except Exception:
            log.debug('Sunday Prep: Live window not closed', exc_info=True)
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

    def _install_presenter_keys(self):
        try:
            from .lib import presenter_keys
            presenter_keys.install(self.live_controller,
                                   lambda: self.is_active() and bool(self.settings.value(REMOTE_KEY)))
        except Exception:
            log.exception('Sunday Prep: presenter remote keys not available')

    def _install_slideshow(self):
        try:
            from .lib import slideshow
            slideshow.install()
        except Exception:
            log.exception('Sunday Prep: animation steps not available')

    def on_toggle_remote(self, checked=None):
        if checked is None and self.remote_action is not None:
            checked = self.remote_action.isChecked()
        self.settings.setValue(REMOTE_KEY, bool(checked))

    def _apply_video_setting(self):
        from .lib import video_window
        enabled = bool(self.settings.value(VIDEO_KEY))
        video_window.set_enabled(enabled)
        if enabled:
            try:
                video_window.install(self.live_controller)
            except Exception:
                log.exception('Sunday Prep: video window fix not available')

    def on_toggle_video(self, checked=None):
        if checked is None and self.video_action is not None:
            checked = self.video_action.isChecked()
        self.settings.setValue(VIDEO_KEY, bool(checked))
        self._apply_video_setting()
        if not checked:
            QtWidgets.QMessageBox.information(
                self.main_window, translate('SundayPrep', 'Sunday Prep'),
                translate('SundayPrep', 'Videos will behave as normal in OpenLP from the next time OpenLP starts.'))

    def _apply_black_setting(self):
        from .lib import video_backdrop
        enabled = bool(self.settings.value(BLACK_KEY))
        video_backdrop.set_enabled(enabled)
        if enabled:
            try:
                video_backdrop.install(self.live_controller)
            except Exception:
                log.exception('Sunday Prep: black-between-videos not available')

    def on_toggle_black(self, checked=None):
        if checked is None and self.black_action is not None:
            checked = self.black_action.isChecked()
        self.settings.setValue(BLACK_KEY, bool(checked))
        self._apply_black_setting()

    def _daily_backup(self):
        try:
            from .lib import backup
            backup.openlp_backup(self._folder())
        except Exception:
            log.exception('Sunday Prep: daily backup failed')

    def _start_sync(self):
        if not self.is_active():
            return
        try:
            from .lib import sync
            sync.start(__version__)
        except Exception:
            log.exception('Sunday Prep: syncing between computers not available')

    def _start_recovery(self):
        """Keep a copy of the service and the slide on screen, to put back if OpenLP crashes mid-service."""
        try:
            from .lib import recovery
            recovery.start(self.service_manager, self.live_controller)
        except Exception:
            log.exception('Sunday Prep: crash recovery not available')

    def _install_live_screen(self):
        try:
            from .lib import live_api
            live_api.install(is_active=self.is_active, status=self._live_status,
                             claude_key=lambda: str(self.settings.value(CLAUDE_KEY) or '').strip(),
                             folder=self._folder, settings={'get': self._settings_for_live, 'set': self._set_from_live})
        except Exception:
            log.exception('Sunday Prep: Live screen not available')

    # ----- the Live screen's Settings window (the same switches as Tools > Sunday Prep) ---------------------------

    def _settings_for_live(self):
        value = self.settings.value
        return {'background_loops': bool(value(BACKGROUND_KEY)), 'auto_prepare': bool(value(AUTO_KEY)),
                'presenter_keys': bool(value(REMOTE_KEY)), 'keep_video': bool(value(VIDEO_KEY)),
                'black_between': bool(value(BLACK_KEY)), 'chrome_projector': bool(value(PROJECTOR_KEY)),
                'stage_notes': bool(value(STAGE_NOTES_KEY)),
                'live_at_start': bool(value(LIVE_AT_START_KEY)), 'loop_delay': int(value(DELAY_KEY) or 8),
                'claude': bool(str(value(CLAUDE_KEY) or '').strip()), 'folder': str(self._folder() or ''),
                'operator_pin': bool(str(value(f'{PLUGIN_NAME}/operator pin') or '').strip()),
                'presenter_pin': bool(str(value(f'{PLUGIN_NAME}/presenter pin') or '').strip())}

    def _set_from_live(self, name, value):
        """Change one setting from the Live screen. Returns a note for the operator, or None."""
        switches = {'background_loops': (BACKGROUND_KEY, self.background_action, self._apply_background_setting),
                    'auto_prepare': (AUTO_KEY, self.auto_action, None),
                    'presenter_keys': (REMOTE_KEY, self.remote_action, None),
                    'keep_video': (VIDEO_KEY, self.video_action, self._apply_video_setting),
                    'black_between': (BLACK_KEY, self.black_action, self._apply_black_setting),
                    'stage_notes': (STAGE_NOTES_KEY, None, None),
                    'live_at_start': (LIVE_AT_START_KEY, self.live_at_start_action, None)}
        if name in switches:
            key, action, apply = switches[name]
            self.settings.setValue(key, bool(value))
            if action is not None:
                action.setChecked(bool(value))
            if apply is not None:
                apply()
            if name == 'keep_video' and not value:
                return 'Videos behave as normal in OpenLP from the next time OpenLP starts.'
            return None
        if name == 'chrome_projector':
            from .lib import projector
            self.settings.setValue(PROJECTOR_KEY, bool(value))
            if self.projector_action is not None:
                self.projector_action.setChecked(bool(value))
            if not value:
                projector.set_enabled(False)
                return 'OpenLP draws the projector again.'
            if self._start_projector():
                return 'Chrome is drawing the projector.'
            if projector.is_mac_without_chrome():
                return 'Google Chrome isn\'t installed in Applications, so OpenLP keeps drawing the projector.'
            return 'Chrome will draw the projector when one is connected (or when OpenLP next starts).'
        if name == 'loop_delay':
            self.settings.setValue(DELAY_KEY, max(2, min(300, int(value))))
            return None
        if name in ('operator_pin', 'presenter_pin'):
            pin = str(value or '').strip()
            if pin and not (pin.isdigit() and 4 <= len(pin) <= 8):
                raise ValueError('a PIN is 4 to 8 numbers')
            if name == 'presenter_pin' and pin and not str(self.settings.value(f'{PLUGIN_NAME}/operator pin') or ''):
                raise ValueError('set the operator PIN first')
            self.settings.setValue(f'{PLUGIN_NAME}/{name.replace("_", " ")}', pin)
            if name == 'operator_pin' and not pin:
                self.settings.setValue(f'{PLUGIN_NAME}/presenter pin', '')
                return 'No PINs: every device on the church Wi-Fi can control ALLive.'
            return ('Other devices now need this PIN to control ALLive.' if name == 'operator_pin'
                    else 'The presenter PIN moves slides and plays videos only.') if pin else 'Presenter PIN removed.'
        if name == 'claude_key':
            key = str(value or '').strip()
            if key and not key.startswith('sk-ant-'):
                raise ValueError('a Claude API key starts with "sk-ant-"')
            self.settings.setValue(CLAUDE_KEY, key)
            return 'Claude is switched on.' if key else 'Claude is switched off.'
        raise ValueError('unknown setting ' + name)

    def _live_status(self):
        from .lib.autorun import service_name
        try:
            file_name = self.service_manager.file_name()
        except Exception:
            file_name = None
        bibles = None
        try:
            from openlp.core.common.registry import Registry
            plugin = Registry().get('plugin_manager').get_plugin_by_name('bibles')
            if plugin is not None and plugin.is_active():
                bibles = len(plugin.manager.get_bibles())
        except Exception:
            bibles = None
        return {'version': __version__, 'loop_delay': int(self.settings.value(DELAY_KEY) or 8), 'bibles': bibles,
                'service_file': Path(str(file_name)).stem if file_name else '',
                'service': service_name(Path(str(file_name))) if file_name else None}

    def _live_screen_ready(self, quiet=False):
        from .lib import live_api
        self._install_live_screen()
        if not self.settings.value('api/port') or not live_api._state['registered']:
            if not quiet:
                QtWidgets.QMessageBox.warning(
                    self.main_window, translate('SundayPrep', 'Sunday Prep'),
                    translate('SundayPrep', 'The Live screen needs OpenLP\'s web server. Restart OpenLP and try '
                                            'again.'))
            return False
        return True

    def when_screens_ready(self, fn, started=None):
        """
        Run fn once OpenLP's screens have finished loading and no dialog is open (at least 2.5 s after start-up).
        Opening windows or dialogs while OpenLP is still loading its screens is what crashes it on the Mac.
        """
        import time
        now = time.monotonic()
        started = started or now
        if now - started < 30:
            busy = now - started < 2.5 or QtWidgets.QApplication.activeModalWidget() is not None
            try:
                displays = list(getattr(self.live_controller, 'displays', None) or [])
                busy = busy or any(not getattr(d, '_is_initialised', True) for d in displays)
                renderer = self.renderer
                busy = busy or (renderer is not None and not getattr(renderer, '_is_initialised', True))
            except Exception:
                pass
            if busy:
                QtCore.QTimer.singleShot(500, lambda: self.when_screens_ready(fn, started))
                return
        QtCore.QTimer.singleShot(1000, fn)

    def _open_live_window(self, quiet=False, activate=True):
        if not self._live_screen_ready(quiet):
            return
        try:
            from .lib import live_window
            live_window.open_window(activate=activate)
        except Exception:
            # no web engine in this OpenLP: fall back to the browser
            log.exception('Sunday Prep: Live window not available')
            if not quiet:
                from .lib import live_api
                live_api.open_in_chrome()

    def on_open_live(self):
        self._open_live_window()

    def on_open_live_browser(self):
        if self._live_screen_ready():
            from .lib import live_api
            live_api.open_in_chrome()

    def on_toggle_live_at_start(self, checked):
        self.settings.setValue(LIVE_AT_START_KEY, bool(checked))

    # ----- Stage 2: Chrome draws the projector ------------------------------------------------------------------

    def _install_projector(self):
        try:
            from .lib import projector
            if not projector.install(self.live_controller):
                return
        except Exception:
            log.exception('Sunday Prep: Chrome projector not available')
            return
        if self.settings.value(PROJECTOR_KEY):
            self.when_screens_ready(self._start_projector)

    def _projector_profile(self):
        from openlp.core.common.applocation import AppLocation
        return AppLocation.get_section_data_path(PLUGIN_NAME) / 'chrome-projector'

    def _start_projector(self):
        from .lib import live_api, projector
        if not self.is_active() or not self.settings.value(PROJECTOR_KEY):
            return False
        projector.set_enabled(True)
        if not live_api._state['registered']:
            return False
        return projector.open_chrome(live_api.url('localhost', 'projector.html'), self._projector_profile())

    def on_toggle_projector(self, checked=None):
        from .lib import projector
        if checked is None and self.projector_action is not None:
            checked = self.projector_action.isChecked()
        self.settings.setValue(PROJECTOR_KEY, bool(checked))
        if not checked:
            projector.set_enabled(False)
            return
        from openlp.core.common.platform import is_macosx
        if not is_macosx():
            self.settings.setValue(PROJECTOR_KEY, False)
            if self.projector_action is not None:
                self.projector_action.setChecked(False)
            QtWidgets.QMessageBox.information(
                self.main_window, translate('SundayPrep', 'Sunday Prep'),
                translate('SundayPrep', 'Showing the projector in Chrome is for the church Mac. On this computer, '
                                        'open http://localhost:4316/stage/abundant-life/projector.html in a browser '
                                        'window to see the projector picture.'))
            return
        self._install_live_screen()
        if self._start_projector():
            return
        if projector.is_mac_without_chrome():
            message = translate('SundayPrep', 'Google Chrome was not found in Applications. Install Chrome, or '
                                              'untick "Show the projector in Chrome".')
        elif projector.projector_geometry() is None:
            message = translate('SundayPrep', 'No projector screen is connected, so OpenLP is showing the projector '
                                              'as normal. Chrome opens on the projector when OpenLP next starts with '
                                              'the projector connected.')
        else:
            return
        QtWidgets.QMessageBox.information(self.main_window, translate('SundayPrep', 'Sunday Prep'), message)

    def on_open_confidence(self):
        from .lib import live_api
        self._install_live_screen()
        live_api.open_in_chrome(page='confidence.html')

    def on_open_mc(self):
        from .lib import live_api
        self._install_live_screen()
        live_api.open_in_chrome(page='mc.html')

    def on_claude_key(self):
        current = str(self.settings.value(CLAUDE_KEY) or '')
        text, ok = QtWidgets.QInputDialog.getText(
            self.main_window, translate('SundayPrep', 'Claude API key'),
            translate('SundayPrep', 'Paste the church\'s Claude API key (from platform.claude.com, starts with '
                                    '"sk-ant-").\nIt stays on this Mac. Leave empty to switch the Claude features '
                                    'off.'),
            QtWidgets.QLineEdit.EchoMode.Password if hasattr(QtWidgets.QLineEdit, 'EchoMode')
            else QtWidgets.QLineEdit.Password, current)
        if ok:
            self.settings.setValue(CLAUDE_KEY, text.strip())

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
        from .lib.openlp_items import make_image_item, make_pdf_item, make_video_item
        builder = SundayPrepBuilder(self.service_manager, make_image_item, make_pdf_item, make_video_item)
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
        """
        React every time a service file is opened (File > Open, Recent Services, or OpenLP opening the last service
        at start-up), including opening the same template again after saving it.
        """
        sm = self.service_manager
        original = getattr(sm, 'load_file', None)
        if callable(original) and not getattr(original, '_sunday_prep', False):
            def load_file(*args, **kwargs):
                result = original(*args, **kwargs)
                self._loads += 1
                try:
                    self._on_service_loaded()
                except Exception:
                    log.exception('Sunday Prep: could not check the opened service')
                return result
            load_file._sunday_prep = True
            sm.load_file = load_file
        # A service OpenLP opened before Sunday Prep was ready
        self.when_screens_ready(lambda: self._loads == 0 and self._on_service_loaded())

    def _on_service_loaded(self):
        from .lib.autorun import service_label
        if self._busy or not self.settings.value(AUTO_KEY):
            return
        path = self.service_manager.file_name()
        if path and service_label(path) and self.service_manager.service_items:
            # (OpenLP may open the last service while it is still loading its screens at start-up)
            self.when_screens_ready(lambda: self.auto_prepare(path))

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
                self._show_report(report, f'Opened the existing "{target.name}" instead; nothing was replaced.')
                return
            self.service_manager.set_file_name(target)
            saved = self.service_manager.save_file()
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
