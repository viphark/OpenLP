"""
The Abundant Life Live screen in its own window inside OpenLP: no browser and no login, on any Mac or Windows PC.

It is the same page a browser or iPad shows (``/stage/abundant-life/``), drawn by the web engine OpenLP already
ships with. The window signs itself in with OpenLP's own token, remembers where it was and how big it was, and
keeps the page's own settings (layout, start times, theme) in a profile of its own.
"""
import json
import logging
import sys

if 'PySide6' in sys.modules:
    from PySide6 import QtCore, QtGui, QtWidgets
    from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile, QWebEngineScript
    from PySide6.QtWebEngineWidgets import QWebEngineView
else:
    from PyQt5 import QtCore, QtGui, QtWidgets
    from PyQt5.QtWebEngineWidgets import QWebEnginePage, QWebEngineProfile, QWebEngineScript, QWebEngineView

from . import live_api

log = logging.getLogger(__name__)

TITLE = 'Abundant Life Live'
GEOMETRY_KEY = 'sunday_prep/live window geometry'
_window = {'it': None}


def _registry():
    from openlp.core.common.registry import Registry
    return Registry()


def _local(url):
    return url.scheme() in ('http', 'https') and url.host() in ('localhost', '127.0.0.1', '')


class _Page(QWebEnginePage):
    """Keeps the window on the Live screen: links to other sites open in the normal web browser."""

    def acceptNavigationRequest(self, url, nav_type, is_main_frame):
        if is_main_frame and not _local(url):
            QtGui.QDesktopServices.openUrl(url)
            return False
        return super().acceptNavigationRequest(url, nav_type, is_main_frame)

    def createWindow(self, _type):
        # a link that wants a new window: hand its address to the web browser
        page = QWebEnginePage(self.profile(), self)
        page.urlChanged.connect(lambda url: (QtGui.QDesktopServices.openUrl(url), page.deleteLater()))
        return page

    def javaScriptConsoleMessage(self, level, message, line, source):
        log.debug('Live window: %s (%s:%s)', message, source, line)


class LiveWindow(QtWidgets.QMainWindow):
    def __init__(self):
        # no parent: a window of its own that can sit on another screen, behind or in front of OpenLP.
        # The plugin closes it when OpenLP shuts down.
        super().__init__(None)
        self.setWindowTitle(TITLE)
        icon = live_api.FILES / 'app-icon-512.png'
        if icon.exists():
            self.setWindowIcon(QtGui.QIcon(str(icon)))
        self.profile = self._make_profile()
        self.view = QWebEngineView(self)
        self.view.setPage(_Page(self.profile, self.view))
        self.view.page().titleChanged.connect(lambda title: self.setWindowTitle(title or TITLE))
        self.view.loadFinished.connect(self._loaded)
        self.setCentralWidget(self.view)
        self._stopped = True
        self._retry = QtCore.QTimer(self, singleShot=True, interval=3000, timeout=self.reload)
        for keys, action in ((QtGui.QKeySequence.Refresh, self.reload), ('Ctrl+R', self.reload),
                             ('Ctrl+=', lambda: self._zoom(0.1)), ('Ctrl++', lambda: self._zoom(0.1)),
                             ('Ctrl+-', lambda: self._zoom(-0.1)), ('Ctrl+0', lambda: self._zoom(None))):
            shortcut_class = getattr(QtGui, 'QShortcut', None) or QtWidgets.QShortcut  # PySide6 moved it to QtGui
            shortcut_class(QtGui.QKeySequence(keys), self).activated.connect(action)
        self._restore_geometry()

    def _make_profile(self):
        """A profile of its own, saved on disk, so the page keeps its settings between OpenLP runs."""
        profile = QWebEngineProfile('sunday-prep-live', self)
        try:
            from openlp.core.common.applocation import AppLocation
            folder = AppLocation.get_section_data_path('sunday_prep') / 'live-window'
            folder.mkdir(parents=True, exist_ok=True)
            profile.setPersistentStoragePath(str(folder / 'storage'))
            profile.setCachePath(str(folder / 'cache'))
        except Exception:
            log.debug('Live window: profile folder not set', exc_info=True)
        # the page's own files change with each plugin update; always fetch them fresh from OpenLP
        profile.setHttpCacheType(QWebEngineProfile.NoCache)
        return profile

    def _sign_in_script(self):
        """Hand the page OpenLP's token before it starts, so it never asks for the remote password."""
        settings = _registry().get('settings')
        scripts = self.profile.scripts()
        for old in scripts.findScripts('sunday-prep-sign-in'):
            scripts.remove(old)
        if not settings.value('api/authentication enabled'):
            return
        token = _registry().get('authentication_token')
        if not token:
            return
        script = QWebEngineScript()
        script.setName('sunday-prep-sign-in')
        script.setInjectionPoint(QWebEngineScript.DocumentCreation)
        script.setWorldId(QWebEngineScript.MainWorld)
        script.setRunsOnSubFrames(False)
        script.setSourceCode(f'try {{ localStorage.setItem("al-token", {json.dumps(str(token))}); }} catch (e) {{}}')
        scripts.insert(script)

    def open(self, activate=True):
        self._sign_in_script()
        address = QtCore.QUrl(live_api.url())
        if self._stopped or self.view.url() != address:
            self._stopped = False
            self.view.load(address)
        if not activate:
            # at start-up: show it without taking the focus from OpenLP (switching the active window while OpenLP
            # is busy is what crashes it on the Mac)
            if not self.isVisible():
                self.setAttribute(QtCore.Qt.WA_ShowWithoutActivating, True)
                self.show()
                self.setAttribute(QtCore.Qt.WA_ShowWithoutActivating, False)
            return
        if self.isMinimized():
            self.showNormal()
        self.show()
        self.raise_()
        self.activateWindow()

    def reload(self):
        self._sign_in_script()
        if self.view.url().isEmpty():
            self.view.load(QtCore.QUrl(live_api.url()))
        else:
            self.view.reload()

    def _loaded(self, ok):
        if not ok and self.isVisible():
            # OpenLP's web server may still be starting: try again shortly
            self._retry.start()

    def _zoom(self, step):
        self.view.setZoomFactor(1.0 if step is None else max(0.5, min(2.0, self.view.zoomFactor() + step)))

    def _restore_geometry(self):
        saved = _registry().get('settings').value(GEOMETRY_KEY)
        if saved and self.restoreGeometry(QtCore.QByteArray.fromBase64(str(saved).encode())):
            return
        screen = QtWidgets.QApplication.primaryScreen().availableGeometry()
        self.resize(min(1440, screen.width() - 80), min(900, screen.height() - 80))
        self.move(screen.center() - self.rect().center())

    def _save_geometry(self):
        try:
            _registry().get('settings').setValue(GEOMETRY_KEY, bytes(self.saveGeometry().toBase64()).decode())
        except Exception:
            log.debug('Live window: geometry not saved', exc_info=True)

    def moveEvent(self, event):
        super().moveEvent(event)
        self._save_geometry()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._save_geometry()

    def closeEvent(self, event):
        self._save_geometry()
        # stop the page (it polls OpenLP and holds a websocket) until it is opened again
        self._retry.stop()
        self._stopped = True
        self.view.setUrl(QtCore.QUrl('about:blank'))
        super().closeEvent(event)


def open_window(activate=True):
    """Show the Live window (making it the first time), in front of everything else unless activate is False."""
    if _window['it'] is None:
        _window['it'] = LiveWindow()
    _window['it'].open(activate)
    return _window['it']


def close_window():
    if _window['it'] is not None:
        _window['it'].close()


def current():
    return _window['it']
