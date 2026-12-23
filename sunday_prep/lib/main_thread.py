"""
Handing work from the web server to OpenLP's main (Qt) thread, one job at a time, and never while slides are drawn.

OpenLP draws the slides of a song by asking a hidden web page whether the words fit, and handles other events while it
waits. If one of those events needs the slides being drawn (the service list redrawing itself, a second song being
added, a phone asking for the service), OpenLP waits for itself: 10 seconds for each item, with the window frozen.
Adding two songs quickly was enough. OpenLP also draws slides on the web server's thread when a remote asks for an
item first, which its renderer isn't made for.

So: jobs wait their turn here, the service list redraws after the slides are done, and slides are only ever drawn on
the main thread.
"""
import logging
import threading
import time
from collections import deque

try:
    from PyQt5 import QtCore
    Signal = QtCore.pyqtSignal
except ImportError:  # pragma: no cover
    from PySide6 import QtCore
    Signal = QtCore.Signal

log = logging.getLogger(__name__)

WAIT = 15  # milliseconds between looks while OpenLP is busy
JOB_LIMIT = 5  # a job open longer than this is showing a window of OpenLP's: let the others through
DRAW_LIMIT = 30
ANSWER_LIMIT = 300  # seconds a web request waits for its answer

_state = {'drawing': 0, 'drawing_since': 0.0, 'job_since': 0.0, 'installed': False}


def on_main_thread():
    app = QtCore.QCoreApplication.instance()
    return app is None or QtCore.QThread.currentThread() is app.thread()


def is_drawing():
    return _state['drawing'] > 0 and time.monotonic() - _state['drawing_since'] < DRAW_LIMIT


class Jobs(QtCore.QObject):
    """A queue of functions for the main thread. ``add`` can be called from any thread."""
    wake = Signal()

    def __init__(self):
        super().__init__()
        self.queue = deque()
        self.wake.connect(self.run_queue)

    def add(self, fn, waits_for_dialogs=False):
        """waits_for_dialogs: the function may open one of OpenLP's own windows, so nothing should wait for it."""
        self.queue.append((fn, waits_for_dialogs))
        self.wake.emit()

    def busy(self):
        return is_drawing() or (_state['job_since'] and time.monotonic() - _state['job_since'] < JOB_LIMIT)

    def run_queue(self):
        while self.queue:
            if self.busy():
                QtCore.QTimer.singleShot(WAIT, self.run_queue)
                return
            fn, waits_for_dialogs = self.queue.popleft()
            _state['job_since'] = 0.0 if waits_for_dialogs else time.monotonic()
            try:
                fn()
            except Exception:
                log.exception('Sunday Prep: a job for OpenLP failed')
            finally:
                _state['job_since'] = 0.0

    def answer(self, fn):
        """Run fn on the main thread and return its result (or raise its error)."""
        if on_main_thread():
            return fn()
        done, job = threading.Event(), {}

        def work():
            try:
                job['result'] = fn()
            except Exception as error:
                job['error'] = error
            finally:
                done.set()
        self.add(work)
        if not done.wait(ANSWER_LIMIT):
            raise RuntimeError('OpenLP is busy and didn\'t answer')
        if 'error' in job:
            raise job['error']
        return job['result']


def install(jobs):
    """Teach OpenLP to draw slides on its main thread only, and to redraw the service list after them."""
    if _state['installed']:
        return
    from openlp.core.lib.serviceitem import ServiceItem
    from openlp.core.ui.servicemanager import ServiceManager
    if not hasattr(ServiceItem, '_create_slides') or not hasattr(ServiceManager, '_try_run_repaint_service_list'):
        return  # another OpenLP version, made differently
    draw, repaint = ServiceItem._create_slides, ServiceManager._try_run_repaint_service_list

    def draw_now(self):
        if not _state['drawing']:
            _state['drawing_since'] = time.monotonic()
        _state['drawing'] += 1
        try:
            draw(self)
        finally:
            _state['drawing'] -= 1
            self._creating_slides = False  # also after an error, or every later look at this item waits 10 seconds

    def _create_slides(self):
        if on_main_thread():
            draw_now(self)
        else:
            jobs.answer(lambda: self._rendered_slides or draw_now(self))

    def _try_run_repaint_service_list(self):
        if is_drawing():
            self.repaint_service_list_timer.start()  # and look again shortly
            return
        repaint(self)

    ServiceItem._create_slides = _create_slides
    ServiceManager._try_run_repaint_service_list = _try_run_repaint_service_list
    _state['installed'] = True
