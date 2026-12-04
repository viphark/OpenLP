"""
End-to-end check of the Abundant Life Live screen: start a real OpenLP (portable, with its web server) with Sunday
Prep installed, build a Sunday service, then drive the Live screen in a headless Chrome (Playwright) and check that
OpenLP really does what the buttons say.

    OPENLP_SRC=/path/to/openlp-3.1.5 xvfb-run -a python tests/e2e_live.py /tmp/some-empty-dir

Needs Node with Playwright (tests/e2e_live_browser.js). Prints a JSON result and exits 0 on success.
"""
import json
import os
import shutil
import subprocess
import sys
import traceback
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
work = Path(sys.argv[1]).resolve()
os.environ['XDG_DATA_HOME'] = str(work / 'system-data')
system_data = work / 'system-data' / 'openlp'
sys.path.insert(0, os.environ['OPENLP_SRC'])

from PyQt5 import QtCore, QtWidgets  # noqa: E402

from openlp.core.common.enum import PluginStatus  # noqa: E402
from openlp.core.common.settings import Settings  # noqa: E402
from openlp.core.version import get_version  # noqa: E402

PORT, WS_PORT = 14316, 14317
shutil.rmtree(work, ignore_errors=True)
data = work / 'Data'
sunday = work / 'Sunday'
template_images = work / 'template-images'
for folder in (data, sunday / 'Announcements', sunday / 'Sermon', sunday / 'Giving', sunday / 'New songs',
               template_images):
    folder.mkdir(parents=True)
shutil.copytree(REPO / 'sunday_prep', system_data / 'contrib' / 'plugins' / 'sunday_prep',
                ignore=shutil.ignore_patterns('__pycache__'))

COLOURS = {'orange': (255, 140, 0), 'green': (0, 140, 60), 'navy': (20, 30, 90), 'red': (200, 30, 30),
           'purple': (90, 40, 130)}


def png(path, colour):
    import fitz
    pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 320, 180), False)
    pix.set_rect(pix.irect, COLOURS[colour])
    pix.save(str(path))


def pdf(path, pages):
    import fitz
    doc = fitz.open()
    for n in range(pages):
        doc.new_page().insert_text((72, 72), f'Sermon slide {n + 1}', fontsize=36)
    doc.save(str(path))


for n, (name, colour) in enumerate([('Welcome', 'navy'), ('Youth camp', 'purple'), ('Picnic', 'green'),
                                    ('Countdown', 'orange')], 1):
    png(sunday / 'Announcements' / f'{n} {name}.png', colour)
pdf(sunday / 'Sermon' / 'Hope.pdf', 3)
png(sunday / 'Giving' / '1 Tithes and offerings.png', 'green')
(sunday / 'New songs' / 'way maker.txt').write_text(
    'Way Maker\n\nVerse 1\nYou are here moving in our midst\nI worship You I worship You\n\n'
    'Chorus\nWay maker miracle worker\nPromise keeper light in the darkness\n\n'
    'Verse 2\nYou are here touching every heart\n\nChorus\n\nBridge\nEven when I don\'t see it You\'re working\n',
    encoding='utf-8')
(sunday / 'New songs' / 'goodness of god.txt').write_text(
    'Goodness Of God\n\nVerse 1\nI love You Lord\nFor Your mercy never fails me\n\n'
    'Chorus\nAll my life You have been faithful\n\nBridge\nYour goodness is running after me\n', encoding='utf-8')
for name in ('Welcome to Sunday', 'Tithes & Offerings', 'Communion'):
    png(template_images / f'{name}.png', 'navy')

Settings.setDefaultFormat(Settings.IniFormat)
Settings.set_filename(data / 'OpenLP.ini')
seed = Settings()
seed.setValue('core/has run wizard', True)
seed.setValue('core/application version', get_version()['full'])
seed.setValue('core/show splash', False)
seed.setValue('core/update check', False)
seed.setValue('api/port', PORT)
seed.setValue('api/websocket port', WS_PORT)
seed.setValue('api/update check', False)
for plugin in ('images', 'presentations', 'songs', 'custom', 'media', 'sunday_prep'):
    seed.setValue(f'{plugin}/status', PluginStatus.Active)
seed.setValue('sunday_prep/folder', str(sunday))
seed.setValue('sunday_prep/auto prepare templates', False)
seed.sync()
del seed

messages = []
for kind in ('information', 'warning', 'critical'):
    setattr(QtWidgets.QMessageBox, kind,
            staticmethod(lambda parent, title, text, *a, _k=kind, **k: messages.append((_k, title, text)) or
                         QtWidgets.QMessageBox.Ok))
QtWidgets.QMessageBox.question = staticmethod(lambda *a, **k: QtWidgets.QMessageBox.Yes)

result = {}
browser = {}


def finish(code):
    (work / 'result.json').write_text(json.dumps(result, indent=2, default=str))
    print(json.dumps(result, indent=2, default=str))
    os._exit(code)


def scenario():
    try:
        from openlp.core.common.registry import Registry
        from contrib.plugins.sunday_prep.lib.openlp_items import make_image_item
        from contrib.plugins.sunday_prep.lib import live_api
        registry = Registry()
        sm = registry.get('service_manager')
        plugin = registry.get('sunday_prep_plugin')
        result['stage_files'] = sorted(p.name for p in live_api.stage_folder().iterdir())
        result['url'] = live_api.url('127.0.0.1')

        sm.new_file()
        for name in ('Welcome to Sunday', 'Tithes & Offerings', 'Communion', 'Welcome to Sunday'):
            sm.add_service_item(make_image_item([template_images / f'{name}.png'], name, False, 0))
        template = work / 'Morning Service Template.osz'
        sm.set_file_name(template)
        sm.save_file()
        sm.load_file(template)
        QtCore.QTimer.singleShot(4000, lambda: prepare(sm, plugin, live_api))
    except Exception:
        result['error'] = traceback.format_exc()
        finish(1)


def prepare(sm, plugin, live_api):
    try:
        plugin.on_prepare()  # announcements loop, sermon, giving loop, and imports the two new songs
        from openlp.core.common.registry import Registry
        songs = Registry().get('plugin_manager').get_plugin_by_name('songs').media_item
        position = next(i for i, e in enumerate(sm.service_items) if 'Welcome' in e['service_item'].title) + 1
        for word in ('Goodness', 'Way Maker'):
            hit = songs.search(word, False)[0]
            songs.add_to_service(songs.create_item_from_id(hit[0]), remote=True, position=position)
        result['service'] = [e['service_item'].title for e in sm.service_items]
        start_browser()
    except Exception:
        result['error'] = traceback.format_exc()
        finish(1)


def start_browser():
    out = work / 'browser.json'
    browser['process'] = subprocess.Popen(
        ['node', str(REPO / 'tests' / 'e2e_live_browser.js'), f'http://127.0.0.1:{PORT}/stage/abundant-life/',
         str(out), str(work)], stdout=open(work / 'browser.log', 'w'), stderr=subprocess.STDOUT)
    browser['out'] = out
    browser['timer'] = QtCore.QTimer()
    browser['timer'].timeout.connect(check_browser)
    browser['timer'].start(500)


def check_browser():
    process = browser['process']
    if process.poll() is None:
        return
    browser['timer'].stop()
    try:
        from openlp.core.common.registry import Registry
        result['browser_exit'] = process.returncode
        result['browser'] = json.loads(browser['out'].read_text()) if browser['out'].exists() else None
        sm = Registry().get('service_manager')
        live = Registry().get('live_controller')
        result['final_service'] = [e['service_item'].title for e in sm.service_items]
        result['final_live'] = [live.service_item.title if live.service_item else None, live.selected_row]
        b = result['browser'] or {}
        checks = b.get('checks', {})
        result['failed_checks'] = [k for k, v in checks.items() if v is not True]
        ok = process.returncode == 0 and checks and not result['failed_checks'] and not b.get('page_errors')
        finish(0 if ok else 2)
    except Exception:
        result['error'] = traceback.format_exc()
        finish(1)


sys.argv = ['openlp', '--portable', '--portable-path', str(work), '--no-error-form', '-l', 'debug']
import openlp.core.app as openlp_app  # noqa: E402

_original_run = openlp_app.OpenLP.run


def run_then_scenario(self, *args, **kwargs):
    QtCore.QTimer.singleShot(15000, scenario)
    QtCore.QTimer.singleShot(240000, lambda: (result.setdefault('error', 'timed out'), finish(3)))
    return _original_run(self, *args, **kwargs)


openlp_app.OpenLP.run = run_then_scenario
openlp_app.main()
