"""
End-to-end check of the Abundant Life Live screen: start a real OpenLP (portable, with its web server) with Sunday
Prep installed, build a Sunday service, then drive the Live screen in a headless Chrome (Playwright) and check that
OpenLP really does what the buttons say.

    OPENLP_SRC=/path/to/openlp-3.1.5 xvfb-run -a python tests/e2e_live.py /tmp/some-empty-dir
    E2E_ONLY=edit E2E_PORT=15316 ... the same command, for the editing checks alone (can run at the same time)

Needs Node with Playwright (tests/e2e_live_browser.js). Prints a JSON result and exits 0 on success.
"""
import json
import os
import shutil
import socketserver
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

# E2E_PORT: other ports, so two of these can run side by side.
# E2E_ONLY=edit: only the editing checks (service flow, songs, Bible passages; e2e_edit_browser.js).
# E2E_ONLY=early: the Live screen, projector and Claude; E2E_ONLY=late: the Bible window and everything after it.
#   early, late and edit together are all the checks, and can run at the same time on ports of their own.
# E2E_ONLY=band: only the Band page's click (e2e_band_click.js).
# E2E_ONLY=bibles: adding a Bible and taking one out (e2e_bible_add_browser.js); 'late' has these too.
# E2E_ONLY=extras: printing, projector power and the live camera (e2e_extras_browser.js); 'edit' has these too.
# E2E_ONLY=songfiles: songs from and to other programs, and double songs; 'edit' has these too.
# E2E_ONLY=themes: only the theme designer (e2e_themes_browser.js).
# E2E_ONLY=serve: no checks; the test service stays open for trying things by hand.
PORT = int(os.environ.get('E2E_PORT', 14316))
WS_PORT, CLAUDE_PORT = PORT + 1, PORT + 83
ONLY = os.environ.get('E2E_ONLY', '')
os.environ['SUNDAY_PREP_DISPLAY_GUARD'] = '1'  # the Mac's screen guard, here too
os.environ['SUNDAY_PREP_CLAUDE_URL'] = f'http://127.0.0.1:{CLAUDE_PORT}/v1/messages'  # stand-in for the Claude API
os.environ['SUNDAY_PREP_BIBLE_URL'] = f'http://127.0.0.1:{CLAUDE_PORT}/{{}}_usfm.zip'  # and for eBible.org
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
pdf(work / 'Guest speaker.pdf', 2)  # sent from the Live screen's Presentations tab
(work / 'Old slides.pptx').write_bytes(b'PK not really a slideshow')
png(work / 'Baptism photo.png', 'red')  # several files at once from the Media tab
# a lyrics file, added straight into a folder inside a folder
(work / 'Holy Holy Holy.txt').write_text(
    'Holy Holy Holy\n\nVerse 1\nHoly holy holy Lord God Almighty\nEarly in the morning our song shall rise to Thee\n',
    encoding='utf-8')
png(sunday / 'Giving' / '1 Tithes and offerings.png', 'green')
(sunday / 'New songs' / 'way maker.txt').write_text(
    'Way Maker\n\nVerse 1\nYou are here moving in our midst\nI worship You I worship You\n\n'
    'Chorus\nWay maker miracle worker\nPromise keeper light in the darkness\n\n'
    'Verse 2\nYou are here touching every heart\n\nChorus\n\nBridge\nEven when I don\'t see it You\'re working\n',
    encoding='utf-8')
(sunday / 'New songs' / 'goodness of god.txt').write_text(
    'Goodness Of God\n\nVerse 1\nI love You Lord\nFor Your mercy never fails me\n\n'
    'Chorus\nAll my life You have been faithful\n\nBridge\nYour goodness is running after me\n', encoding='utf-8')
(sunday / 'Worship videos').mkdir()
subprocess.run(['ffmpeg', '-loglevel', 'error', '-f', 'lavfi', '-i', 'testsrc=duration=12:size=320x180:rate=10',
                '-pix_fmt', 'yuv420p', str(sunday / 'Worship videos' / '1 Karaoke.mp4')], check=True)
for clip in ('Clip A.mp4', 'Clip B.mp4'):
    shutil.copy(sunday / 'Worship videos' / '1 Karaoke.mp4', work / clip)
subprocess.run(['ffmpeg', '-loglevel', 'error', '-f', 'lavfi', '-i', 'testsrc2=duration=4:size=640x360:rate=15',
                '-c:v', 'libvpx', '-b:v', '1M', str(work / 'Clip.webm')], check=True)
for name in ('Welcome to Sunday', 'Tithes & Offerings', 'Communion'):
    png(template_images / f'{name}.png', 'navy')

Settings.setDefaultFormat(Settings.IniFormat)
Settings.set_filename(data / 'OpenLP.ini')
seed = Settings()
seed.setValue('core/has run wizard', True)
seed.setValue('core/application version', get_version()['full'])
seed.setValue('core/show splash', False)
seed.setValue('core/display on monitor', True)  # one test screen: treat it as the projector
seed.setValue('core/update check', False)
seed.setValue('api/port', PORT)
seed.setValue('api/websocket port', WS_PORT)
seed.setValue('api/update check', False)
for plugin in ('images', 'presentations', 'songs', 'custom', 'media', 'bibles', 'sunday_prep'):
    seed.setValue(f'{plugin}/status', PluginStatus.Active)
if os.environ.get('E2E_IMPRESS'):  # real slideshows (e2e_slideshow.py)
    seed.setValue('presentations/Impress', QtCore.Qt.Checked)
seed.setValue('sunday_prep/folder', str(sunday))
seed.setValue('sunday_prep/auto prepare templates', False)
seed.setValue('sunday_prep/claude api key', 'sk-ant-test-key')
seed.setValue('sunday_prep/open live window at start', False)  # opened on purpose in the last phase
seed.sync()
del seed

# ----- a stand-in for the Claude API: canned answers, and a record of every request ------------------------------
import re  # noqa: E402
import threading  # noqa: E402
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer  # noqa: E402

claude_requests = []
KHMER = 'ព្រះអង្គបើកផ្លូវ (Way Maker)\n\nVerse 1\nព្រះអង្គគង់នៅទីនេះ\n\nChorus\nព្រះអង្គជាអ្នកបើកផ្លូវ\n'
PHOTO = ('Amazing Grace\n\nVerse 1\nAmazing grace how sweet the sound\nThat saved a wretch like me\n\n'
         'Chorus\nMy chains are gone\nI\'ve been set free\n')


CODES = ('GEN EXO LEV NUM DEU JOS JDG RUT 1SA 2SA 1KI 2KI 1CH 2CH EZR NEH EST JOB PSA PRO ECC SNG ISA JER LAM EZK '
         'DAN HOS JOL AMO OBA JON MIC NAM HAB ZEP HAG ZEC MAL MAT MRK LUK JHN ACT ROM 1CO 2CO GAL EPH PHP COL 1TH '
         '2TH 1TI 2TI TIT PHM HEB JAS 1PE 2PE 1JN 2JN 3JN JUD REV').split()


def theme_answer(body):
    """Three designs (or one changed one), with a few values the plugin must not take at their word."""
    asked = body['messages'][0]['content'][-1]['text']
    schema = body['output_config']['format']['schema']['properties']['designs']['items']
    own = schema['properties']['background']['enum']
    art = ('<svg viewBox="0 0 1920 1080"><path fill="#05070F" d="M0 860 Q480 700 960 840 T1920 800 V1080 H0Z"/>'
           '<path fill="#05070F" d="M1700 590h14v230h-14zM1662 645h90v14h-90z"/></svg>')

    def design(name, colours, layers, drawing=''):
        return {'name': name, 'why': f'{name}, calm behind the words.', 'font': 'Comic Sans From Nowhere',
                'khmer_font': 'Battambang', 'size': 60, 'color': '#FFF8E7', 'bold': True, 'italics': False,
                'line_spacing': 20, 'letter_spacing': 0, 'align': 'center', 'valign': 'middle', 'outline': False,
                'outline_color': '#000000', 'outline_size': 2, 'shadow': True, 'shadow_color': '#000000',
                'shadow_size': 4, 'footer_size': 14, 'footer_color': 'white', 'fade': True, 'dim': 50,
                'area': {'x': 5, 'y': 10, 'w': 90, 'h': 90}, 'background': own[0], 'background_color': '#101820',
                'gradient_start': '#101820', 'gradient_end': '#000000', 'gradient_direction': 'vertical',
                'motion': {'colors': colours, 'angle': 180, 'vignette': 30, 'seconds': 1, 'layers': layers,
                           'art': drawing}}

    def layer(kind, colour, **more):
        return dict({'kind': kind, 'color': colour, 'opacity': 40, 'size': 60, 'count': 6, 'speed': 1, 'move': 'up',
                     'behind_art': False}, **more)
    dawn = design('Dawn on the hill', ['#1B1440', '#8A3B4A', '#E08A4A'],
                  [layer('rays', '#FFD9A0', opacity=25, behind_art=True), layer('dust', '#FFE9C8', count=40, size=10)],
                  art)
    if 'exactly one design' in asked:
        return json.dumps({'designs': [dict(dawn, color='#FFD23F')]})
    return json.dumps({'designs': [dawn, design('Still water', ['#04202A', '#0A4A55'], [layer('waves', '#5FE0D0')]),
                                   design('Night sky', ['#02040E', '#101A40'], [layer('dust', '#FFFFFF', count=100)],
                                          '<svg><script>alert(1)</script></svg>')]})


class FakeClaude(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):  # a whole Bible, as eBible.org sends it, with made-up verses
        import io
        import zipfile
        from contrib.plugins.sunday_prep.lib.bible_files import NAMES
        out = io.BytesIO()
        with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as archive:
            for number in range(1, 67):
                book = [f'\\id {CODES[number - 1]}', f'\\h {NAMES[number]}']
                for chapter in range(1, 11):
                    book += [f'\\c {chapter}', '\\p']
                    book += [f'\\v {n} Downloaded words of {NAMES[number]} {chapter} {n}.' for n in range(1, 49)]
                archive.writestr(f'{number:02}.usfm', '\n'.join(book))
        self.send_response(404 if 'asv' in self.path else 200)
        self.send_header('Content-Length', str(len(out.getvalue())))
        self.end_headers()
        self.wfile.write(out.getvalue())

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        claude_requests.append({'headers': {k.lower(): v for k, v in self.headers.items()}, 'body': body})
        system = body.get('system', '')
        content = body['messages'][0]['content']
        text_in = content if isinstance(content, str) else ' '.join(c.get('text', '') for c in content)
        if 'design projector themes' in system:
            answer = theme_answer(body)
        elif 'help volunteers' in system:
            answer = 'Press BLANK at the top, then click the next song in Service flow.'
        elif 'set list' in system:
            ids = dict((title.strip().lower(), int(i)) for i, title in re.findall(r'^(\d+): ([^(\n]+)', text_in, re.M))
            answer = json.dumps({'songs': [{'line': 'way maker (E)', 'id': ids.get('way maker'), 'note': ''},
                                           {'line': 'Oceans', 'id': None, 'note': ''},
                                           {'line': 'made up', 'id': 99999, 'note': ''}]})
        elif 'photo' in system:
            answer = PHOTO
        elif 'Khmer' in system:
            answer = KHMER
        else:
            answer = '?'
        reply = {'id': 'msg_test', 'type': 'message', 'role': 'assistant', 'model': body.get('model'),
                 'content': [{'type': 'text', 'text': answer}], 'stop_reason': 'end_turn',
                 'usage': {'input_tokens': 1, 'output_tokens': 1}}
        data = json.dumps(reply).encode()
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)


threading.Thread(target=ThreadingHTTPServer(('127.0.0.1', CLAUDE_PORT), FakeClaude).serve_forever, daemon=True).start()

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
        # OpenLP rebuilds its screens when a display connects or drops out: the new one loads with the screen guard
        from contrib.plugins.sunday_prep.lib import display_guard
        result['display_guard'] = display_guard._state['installed']
        registry.get('live_controller').setup_displays()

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
        from openlp.core.common.registry import Registry
        display = Registry().get('live_controller').displays[0]
        result['screen_reloaded'] = bool(display._is_initialised)
        if not (result['display_guard'] and result['screen_reloaded']):
            finish(5)
        plugin.on_prepare()  # announcements loop, sermon, giving loop, and imports the two new songs
        from openlp.core.common.registry import Registry
        songs = Registry().get('plugin_manager').get_plugin_by_name('songs').media_item
        position = next(i for i, e in enumerate(sm.service_items) if 'Welcome' in e['service_item'].title) + 1
        for word in ('Goodness', 'Way Maker'):
            hit = songs.search(word, False)[0]
            songs.add_to_service(songs.create_item_from_id(hit[0]), remote=True, position=position)
        result['service'] = [e['service_item'].title for e in sm.service_items]
        # a second theme to choose from the Live screen's theme picker
        from openlp.core.lib.theme import Theme
        from PyQt5 import QtGui
        manager = Registry().get('theme_manager')
        theme = Theme()
        theme.theme_name = 'Navy Worship'
        theme.background_type = 'solid'
        theme.background_color = '#1e3a8a'
        manager.save_theme(theme)
        manager.thumb_path.mkdir(parents=True, exist_ok=True)
        thumb = QtGui.QImage(160, 90, QtGui.QImage.Format_RGB32)
        thumb.fill(QtGui.QColor('#1e3a8a'))
        thumb.save(str(manager.thumb_path / 'Navy Worship.png'))
        manager.load_themes()
        result['themes'] = manager.get_theme_names()
        from contrib.plugins.sunday_prep.lib import projector
        projector.set_enabled(True)  # Chrome may draw the projector (nothing polls until phase 2)
        if ONLY == 'late':
            bible_phase()
        elif ONLY == 'band':
            start_browser('e2e_band_click.js', 'edit.json', page='band.html', then=edit_done)
        elif ONLY == 'bibles':
            install_test_bibles()
            bible_add_phase()
        elif ONLY == 'extras':
            install_test_bibles()
            extras_phase()
        elif ONLY == 'songfiles':
            song_files_phase()
        elif ONLY == 'themes':
            start_browser('e2e_themes_browser.js', 'themes.json', then=themes_done)
        elif ONLY in ('edit', 'serve'):
            edit_phase()
        else:
            start_browser()
    except Exception:
        result['error'] = traceback.format_exc()
        finish(1)


def start_browser(script='e2e_live_browser.js', out_name='browser.json', page='', then=None):
    out = work / out_name
    browser['process'] = subprocess.Popen(
        ['node', str(REPO / 'tests' / script), f'http://127.0.0.1:{PORT}/stage/abundant-life/{page}',
         str(out), str(work)], stdout=open(work / (out_name + '.log'), 'w'), stderr=subprocess.STDOUT)
    browser['out'] = out
    browser['then'] = then or check_browser
    browser['timer'] = QtCore.QTimer()
    browser['timer'].timeout.connect(lambda: browser['process'].poll() is not None and finish_phase())
    browser['timer'].start(500)


def finish_phase():
    browser['timer'].stop()
    browser['then']()


def themes_done():
    from openlp.core.common.registry import Registry
    out = browser['out']
    seen = json.loads(out.read_text()) if out.exists() else {'missing': True}
    result['theme_checks'] = seen
    result['themes_failed'] = [k for k, v in seen.get('checks', {}).items() if v is not True]
    asked = [r['body'] for r in claude_requests if 'design projector themes' in r['body'].get('system', '')]
    result['claude_saw_the_still'] = [any(c['type'] == 'image' for c in b['messages'][0]['content']) for b in asked]
    if result['claude_saw_the_still'] != [False, False, True]:
        result['themes_failed'].append('claude_still')
    manager = Registry().get('theme_manager')
    theme = manager.get_theme_data('Dawn on the hill')
    result['theme_saved'] = [theme.background_type, theme.font_main_name, theme.font_main_x, theme.font_main_width]
    if result['theme_saved'][:2] != ['video', 'Inter, Battambang'] or not theme.font_main_override:
        result['themes_failed'].append('theme_saved')
    bad = browser['process'].returncode or result['themes_failed'] or seen.get('error') or seen.get('page_errors')
    finish(2 if bad or seen.get('missing') else 0)


def projector_phase():
    from openlp.core.common.registry import Registry
    live = Registry().get('live_controller')
    result['openlp_opacity_before'] = live.displays[0].windowOpacity()
    start_browser('e2e_projector_browser.js', 'projector.json', then=projector_done)


def projector_done():
    from openlp.core.common.registry import Registry
    from contrib.plugins.sunday_prep.lib import projector
    process = browser['process']
    result['projector_exit'] = process.returncode
    result['projector'] = json.loads(browser['out'].read_text()) if browser['out'].exists() else None
    live = Registry().get('live_controller')
    result['openlp_opacity_while_chrome'] = live.displays[0].windowOpacity()
    result['in_charge_while_chrome'] = projector.chrome_in_charge()

    def later():
        try:
            result['openlp_opacity_after_chrome_closed'] = live.displays[0].windowOpacity()
            result['in_charge_after'] = projector.chrome_in_charge()
            shots = {}
            import fitz
            for name in ('proj-song', 'proj-blank', 'proj-image'):
                file = work / f'{name}.png'
                if file.exists():
                    pix = fitz.Pixmap(str(file))
                    data = pix.samples
                    n = pix.n
                    count = len(data) // n
                    shots[name] = [round(sum(data[i::n][:count]) / count) for i in range(3)]
                    shots[name + ' bright%'] = round(100 * sum(1 for v in data[0::n] if v > 200) / count, 2)
            result['projector_colours'] = shots
            p = result['projector'] or {}
            checks = dict(p.get('checks', {}))
            checks['openlp_hidden_while_chrome'] = result['openlp_opacity_while_chrome'] == 0
            checks['openlp_back_after_chrome_closed'] = result['openlp_opacity_after_chrome_closed'] == 1
            song, blank, image = (shots.get(k) for k in ('proj-song', 'proj-blank', 'proj-image'))
            checks['blank_is_black'] = bool(blank) and max(blank) < 8
            checks['song_has_words'] = shots.get('proj-song bright%', 0) > 0.5
            checks['blank_has_no_words'] = shots.get('proj-blank bright%', 100) == 0
            checks['image_is_navy'] = bool(image) and image[2] > image[0] + 30
            result['projector_failed'] = [k for k, v in checks.items() if v is not True]
            ok = (result['projector_exit'] == 0 and not result['projector_failed'] and not p.get('page_errors'))
            if not ok:
                finish(2)
            start_browser('e2e_claude_browser.js', 'claude.json', then=claude_done)
        except Exception:
            result['error'] = traceback.format_exc()
            finish(1)
    QtCore.QTimer.singleShot(4500, later)


def check_browser():
    process = browser['process']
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
        if not ok:
            finish(2)
        projector_phase()
    except Exception:
        result['error'] = traceback.format_exc()
        finish(1)


def claude_done():
    try:
        from openlp.core.common.registry import Registry
        process = browser['process']
        result['claude_exit'] = process.returncode
        c = json.loads(browser['out'].read_text()) if browser['out'].exists() else {}
        result['claude'] = c
        checks = dict(c.get('checks', {}))
        first = claude_requests[0] if claude_requests else {'headers': {}, 'body': {}}
        checks['api_key_sent'] = first['headers'].get('x-api-key') == 'sk-ant-test-key'
        checks['api_version'] = first['headers'].get('anthropic-version') == '2026-10-21'
        checks['fallback_beta'] = first['headers'].get('anthropic-beta') == 'server-side-fallback-2026-07-01'
        checks['model'] = all(r['body'].get('model') == 'claude-opus-5-5' for r in claude_requests)
        checks['no_thinking_budget'] = all('thinking' not in r['body'] for r in claude_requests)
        setlist = [r for r in claude_requests if 'set list' in r['body'].get('system', '')]
        checks['setlist_structured'] = bool(setlist) and \
            setlist[0]['body']['output_config']['format']['type'] == 'json_schema'
        photo = [r for r in claude_requests if 'photo' in r['body'].get('system', '')]
        checks['photo_sent_as_image'] = bool(photo) and photo[0]['body']['messages'][0]['content'][0]['type'] == 'image'
        checks['key_never_in_page'] = 'sk-ant-test-key' not in json.dumps(c)
        songs = Registry().get('plugin_manager').get_plugin_by_name('songs').media_item.search('', False)
        titles = [t for _, t, _ in songs]
        result['library_after'] = titles
        checks['photo_song_saved'] = 'Amazing Grace' in titles
        checks['khmer_song_saved'] = any('ព្រះអង្គបើកផ្លូវ' in t for t in titles)
        result['claude_requests'] = len(claude_requests)
        result['claude_failed'] = [k for k, v in checks.items() if v is not True]
        ok = process.returncode == 0 and not result['claude_failed'] and not c.get('page_errors')
        if ok and ONLY != 'early':
            bible_phase()
            return
        finish(0 if ok else 2)
    except Exception:
        result['error'] = traceback.format_exc()
        finish(1)


BIBLE_BOOKS = [  # (book number, name, {chapter: verse count})
    (1, 'Genesis', {1: 5, 2: 3}), (19, 'Psalms', {1: 6, 23: 6}), (43, 'John', {1: 6, 2: 4, 3: 18}),
    (47, '2 Corinthians', {5: 17}), (62, '1 John', {1: 4}), (66, 'Revelation', {22: 21}),
]


def make_test_bible(name, words):
    """A small Bible database, as File → Import → Bible would make (OpenLP's own BibleDB)."""
    from openlp.core.common.registry import Registry
    from openlp.plugins.bibles.lib.db import BibleDB
    manager = Registry().get('plugin_manager').get_plugin_by_name('bibles').manager
    db = BibleDB(manager.parent, path=manager.path, name=name)
    db.save_meta('name', name)
    db.save_meta('copyright', f'{name} test text, not the real translation.')
    db.save_meta('permissions', '')  # the importer always writes these
    db.save_meta('full_license', '')
    for number, book_name, chapters in BIBLE_BOOKS:
        book = db.create_book(book_name, number, 1 if number <= 39 else 2)
        for chapter, count in chapters.items():
            for verse in range(1, count + 1):
                db.create_verse(book.id, chapter, verse, f'{words} {book_name} {chapter}:{verse}.')
    db.session.commit()


def install_test_bibles():
    from openlp.core.common.registry import Registry
    make_test_bible('ESV', 'In the beginning was the test verse of')
    make_test_bible('KJV', 'Verily this be the test verse of')
    make_test_bible('Khmer Standard Version', 'ព្រះបន្ទូលសាកល្បងរបស់')
    plugin = Registry().get('plugin_manager').get_plugin_by_name('bibles')
    plugin.manager.reload_bibles()
    plugin.media_item.reload_bibles()
    result['bibles'] = sorted(plugin.manager.get_bibles())


def edit_phase():
    """Changing everything from the Live screen: the service flow, songs and Bible passages."""
    try:
        install_test_bibles()
        if ONLY == 'serve':
            (work / 'ready').write_text(result['url'])
            browser['close'] = QtCore.QTimer()  # a file called "close": Sunday Prep stops as when OpenLP closes
            browser['close'].timeout.connect(close_when_asked)
            browser['close'].start(300)
            return
        start_browser('e2e_edit_browser.js', 'edit.json', then=edit_done)
    except Exception:
        result['error'] = traceback.format_exc()
        finish(1)


def close_when_asked():
    if (work / 'close').exists():
        from openlp.core.common.registry import Registry
        browser['close'].stop()
        Registry().get('sunday_prep_plugin').finalise()
        (work / 'closed').write_text('')


def edit_done():
    out = browser['out']
    seen = json.loads(out.read_text()) if out.exists() else {'missing': True}
    result['edit'] = seen
    result['edit_failed'] = [k for k, v in seen.get('checks', {}).items() if v is not True]
    bad = browser['process'].returncode or result['edit_failed'] or seen.get('error') or seen.get('page_errors')
    if bad or seen.get('missing') or ONLY == 'band':
        finish(2 if bad or seen.get('missing') else 0)
        return
    extras_phase()


class FakeProjector(socketserver.BaseRequestHandler):
    """A PJLink projector with the password "hall": off, then warming up for one question, then on."""
    power = '0'

    def handle(self):
        import hashlib
        self.request.sendall(b'PJLINK 1 498e4a67\r')
        login = hashlib.md5(b'498e4a67hall').hexdigest()
        first = True
        while True:
            line = b''
            while not line.endswith(b'\r'):
                byte = self.request.recv(1)
                if not byte:
                    return
                line += byte
            line = line.decode().strip()
            if first and not line.startswith(login):
                self.request.sendall(b'PJLINK ERRA\r')
                return
            line = line[len(login):] if first else line
            first = False
            kind = type(self)
            answer = {'%1POWR ?': kind.power, '%1ERST ?': '000010', '%1LAMP ?': '1234 1'}.get(line, 'OK')
            if line == '%1POWR ?' and kind.power in '23':
                kind.power = '1' if kind.power == '3' else '0'
            if line in ('%1POWR 1', '%1POWR 0'):
                kind.power = '3' if line.endswith('1') else '2'
            self.request.sendall(f'{line[:6]}={answer}\r'.encode())


def extras_phase():
    """Printing the order of service, a networked projector on and off, a live camera on the projector."""
    try:
        from openlp.core.common.registry import Registry
        from openlp.core.projectors.db import Projector
        server = socketserver.ThreadingTCPServer(('127.0.0.1', 0), FakeProjector)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        # one set up in OpenLP's own Projector Manager, unplugged
        Registry().get('projector_manager').projectordb.add_projector(
            Projector(ip='127.0.0.1', port='9', name='Foyer', pin='', location='', notes=''))
        (work / 'pjlink-port').write_text(str(server.server_address[1]))
        start_browser('e2e_extras_browser.js', 'extras.json', then=extras_done)
    except Exception:
        result['error'] = traceback.format_exc()
        finish(1)


def extras_done():
    out = browser['out']
    seen = json.loads(out.read_text()) if out.exists() else {'missing': True}
    result['extras'] = seen
    result['extras_failed'] = [k for k, v in seen.get('checks', {}).items() if v is not True]
    bad = browser['process'].returncode or result['extras_failed'] or seen.get('error') or seen.get('page_errors')
    if bad or seen.get('missing') or ONLY == 'extras':
        finish(2 if bad or seen.get('missing') else 0)
        return
    song_files_phase()


def song_files_phase():
    start_browser('e2e_song_files_browser.js', 'song-files.json', then=song_files_done)


def song_files_done():
    out = browser['out']
    seen = json.loads(out.read_text()) if out.exists() else {'missing': True}
    result['song_files'] = seen
    result['song_files_failed'] = [k for k, v in seen.get('checks', {}).items() if v is not True]
    bad = browser['process'].returncode or result['song_files_failed'] or seen.get('error') or seen.get('page_errors')
    finish(2 if bad or seen.get('missing') else 0)


def bible_phase():
    """Two Bibles installed: the Bible window (books, chapters, verses, slide settings, adding to the service)."""
    try:
        install_test_bibles()
        start_browser('e2e_bible_browser.js', 'bible.json', then=bible_done)
    except Exception:
        result['error'] = traceback.format_exc()
        finish(1)


def bible_done():
    try:
        from openlp.core.common.registry import Registry
        out = browser['out']
        b = json.loads(out.read_text()) if out.exists() else {'missing': True}
        result['bible'] = b
        result['bible_exit'] = browser['process'].returncode
        result['bible_failed'] = [k for k, v in b.get('checks', {}).items() if v is not True]
        # OpenLP's own projector screen: our fonts are there and the passage fits the screen
        display = Registry().get('live_controller').displays[0]
        seen = display._run_javascript(
            'JSON.stringify({fonts: !!document.getElementById("al-bible-fonts"), fit: !!window.__alBibleFit,'
            ' inter: document.fonts.check("600 40px Inter"),'
            ' bible: (function(){var b=document.querySelector(".slides .al-bible");'
            ' return b ? [b.offsetHeight, b.parentElement.clientHeight,'
            ' getComputedStyle(b.querySelector(".al-km")).fontFamily] : null;})()})',
            is_sync=True)
        result['bible_screen'] = seen
        try:
            seen = json.loads(seen)
            bible_screen_ok = seen['fonts'] and seen['fit'] and seen['inter'] and seen['bible'] and \
                seen['bible'][0] <= seen['bible'][1] + 2 and 'Hanuman' in seen['bible'][2]
        except Exception:
            bible_screen_ok = False
        theme = Registry().get('theme_manager').get_theme_data('Abundant Life Bible')
        result['bible_theme'] = [theme.theme_name, theme.font_main_size, theme.font_main_name]
        if not bible_screen_ok:
            result['bible_failed'].append('projector_has_fonts_and_fit')
        if theme.font_main_size != 70:
            result['bible_failed'].append('bible_theme_size')
        if result['bible_exit'] or result['bible_failed'] or b.get('error') or b.get('page_errors'):
            finish(2)
            return
        bible_add_phase()
    except Exception:
        result['error'] = traceback.format_exc()
        finish(1)


def bible_add_phase():
    """A free Bible and one from a file, added from the Live screen; then taken out."""
    # Zefania, from the Khmer side: names of the books in Khmer, numbers as usual
    (work / 'Khmer test.xml').write_text(
        '<XMLBIBLE biblename="Khmer Test Bible"><BIBLEBOOK bnumber="43" bname="យ៉ូហាន"><CHAPTER cnumber="3">'
        '<VERS vnumber="16">ព្រះបន្ទូលសាកល្បង</VERS></CHAPTER></BIBLEBOOK></XMLBIBLE>', encoding='utf-8')
    (work / 'Not a Bible.txt').write_text('Amazing Grace\n\nVerse 1\nAmazing grace', encoding='utf-8')
    start_browser('e2e_bible_add_browser.js', 'bible-add.json', then=bible_add_done)


def bible_add_done():
    try:
        from openlp.core.common.registry import Registry
        out = browser['out']
        seen = json.loads(out.read_text()) if out.exists() else {'missing': True}
        result['bible_add'] = seen
        result['bible_add_failed'] = [k for k, v in seen.get('checks', {}).items() if v is not True]
        plugin = Registry().get('plugin_manager').get_plugin_by_name('bibles')
        # OpenLP's own list has the new Bible, its own search works in it, and the one taken out is gone but kept
        combo = plugin.media_item.version_combo_box
        listed = [combo.itemText(i) for i in range(combo.count())]
        folder = Path(str(plugin.manager.path))
        result['bible_add_openlp'] = {
            'listed': listed, 'kept': sorted(p.name for p in (folder / 'removed').iterdir()),
            'files': sorted(p.name for p in folder.iterdir() if p.is_file()),
            'found': len(plugin.manager.verse_search('Berean Standard Bible', 'Romans 8 28') or [])}
        seen_there = result['bible_add_openlp']
        ok = 'Berean Standard Bible' in listed and 'Khmer Test Bible' not in listed and seen_there['found'] == 10 and \
            seen_there['kept'] == ['Khmer Test Bible.sqlite'] and not any('.part' in f for f in seen_there['files'])
        plugin.manager.reload_bibles()  # as after a restart
        ok = ok and 'Berean Standard Bible' in plugin.manager.get_bibles()
        if not ok or result['bible_add_failed'] or browser['process'].returncode or seen.get('error') or \
                seen.get('page_errors') or seen.get('missing'):
            finish(2)
            return
        if ONLY == 'bibles':
            finish(0)
            return
        # edges: OpenLP's remote password switched on, phone/iPad screens, keyboard, end of service
        settings = Registry().get('settings')
        settings.setValue('api/authentication enabled', True)
        settings.setValue('api/user id', 'desk')
        settings.setValue('api/password', 'pw-123')
        start_browser('e2e_explore_browser.js', 'explore.json', then=explore_done)
    except Exception:
        result['error'] = traceback.format_exc()
        finish(1)


def explore_done():
    try:
        out = browser['out']
        result['explore'] = json.loads(out.read_text()) if out.exists() else {'missing': True}
        from openlp.core.common.registry import Registry
        sm = Registry().get('service_manager')
        result['explore_service'] = [e['service_item'].title for e in sm.service_items]
        result['explore_failed'] = [k for k, v in result['explore'].get('checks', {}).items() if v is not True]
        bad = result['explore'].get('error') or result['explore'].get('page_errors') or result['explore_failed']
        if bad:
            finish(2)
            return
        window_phase()
    except Exception:
        result['error'] = traceback.format_exc()
        finish(1)


def window_phase():
    """Tools → Sunday Prep → Open Abundant Life Live: its own window, signed in by itself (password is on)."""
    try:
        from openlp.core.common.registry import Registry
        from contrib.plugins.sunday_prep.lib import live_window
        Registry().get('sunday_prep_plugin').on_open_live()
        window = live_window.current()
        if window is None:
            result['window_failed'] = ['window_made (see openlp.log)']
            finish(2)
            return
        probe = '''JSON.stringify({conn: (document.getElementById('conn') || {}).className || '',
            text: (document.getElementById('conn') || {}).innerText || '',
            login: !!document.getElementById('login') && !document.getElementById('login').hidden,
            flow: document.querySelectorAll('#flow .flow-item').length, title: document.title,
            screen: (function (b) { return b ? [Math.round(b.width), Math.round(b.height)] : null; })(
                document.getElementById('live-screen') &&
                document.getElementById('live-screen').getBoundingClientRect()),
            tile: (function (t) { return t ? Math.round(t.getBoundingClientRect().height) : 0; })(
                document.querySelector('#strip .tile .thumb')),
            card: (function (t) { return t ? Math.round(t.getBoundingClientRect().height) : 0; })(
                document.querySelector('.song-card .thumb')),
            compat: document.documentElement.classList.contains('compat')})'''
        state = {'tries': 0}

        def look():
            state['tries'] += 1
            window.view.page().runJavaScript(probe, seen)

        def seen(value):
            data = json.loads(value) if value else {}
            if ('ok' in data.get('conn', '') and data.get('flow')) or state['tries'] > 40:
                window.grab().save(str(work / 'live-window.png'))
                checks = {
                    'window_shown': window.isVisible() and window.windowTitle().startswith('Abundant Life Live'),
                    'window_connected': 'ok' in data.get('conn', ''),
                    'window_no_login': data.get('login') is False,
                    'window_shows_service': data.get('flow', 0) > 0,
                    # OpenLP's older web engine: picture boxes keep the 16:9 shape (compat.js)
                    'window_live_16x9': bool(data.get('screen')) and data['screen'][1] > 100
                    and abs(data['screen'][0] / data['screen'][1] - 16 / 9) < 0.03,
                    'window_tiles_sized': data.get('tile', 0) > 30 and data.get('card', 0) > 30,
                }
                window.move(window.x() + 7, window.y())
                window.close()
                checks['window_closed_quiet'] = window._stopped
                checks['window_place_saved'] = bool(Registry().get('settings').value(live_window.GEOMETRY_KEY))
                Registry().get('sunday_prep_plugin').on_open_live()
                result['window'] = data

                def reopened(value):
                    again = json.loads(value or '{}')
                    checks['window_reopens'] = window.isVisible() and 'ok' in (again.get('conn') or '')
                    result['window_failed'] = [k for k, v in checks.items() if v is not True]
                    window.close()
                    if result['window_failed']:
                        finish(2)
                        return
                    # not from inside this answer: OpenLP can't measure slides until it is over
                    QtCore.QTimer.singleShot(0, desktop_phase)

                QtCore.QTimer.singleShot(6000, lambda: window.view.page().runJavaScript(probe, reopened))
                return
            QtCore.QTimer.singleShot(500, look)

        QtCore.QTimer.singleShot(1500, look)
    except Exception:
        result['error'] = traceback.format_exc()
        finish(1)


def control_phase():
    """Service files from the Live screen: Save as, New (asks first when there are changes), Open again."""
    result['control_failed'] = []
    try:
        from openlp.core.common.registry import Registry
        from contrib.plugins.sunday_prep.lib import control
        sm = Registry().get('service_manager')
        app = QtWidgets.QApplication.instance()
        titles = [e['service_item'].title for e in sm.service_items]
        checks = {}
        saved = control.save_service('ALLive copy')
        checks['save_as'] = saved == 'ALLive copy.osz' and not sm.is_modified()
        sm.set_modified(True)
        checks['new_asks_first'] = control.new_service() == 'unsaved' and bool(sm.service_items)
        checks['new'] = control.new_service(discard=True) == 'new' and not sm.service_items
        app.processEvents()
        state = control.service_state()
        copy_id = next((r['id'] for r in state['recent'] if r['name'] == 'ALLive copy.osz'), None)
        checks['listed'] = copy_id is not None
        checks['open'] = control.open_service_file(copy_id) == 'opened'
        for _ in range(10):
            app.processEvents()
        checks['same_service'] = [e['service_item'].title for e in sm.service_items] == titles
        result['control'] = checks
        result['control_failed'] = [k for k, v in checks.items() if v is not True]
    except Exception:
        result['control_failed'] = ['error']
        result['control_error'] = traceback.format_exc()


def recovery_phase():
    """OpenLP 'crashes' mid-service: the copy Sunday Prep kept brings back the service and the slide on screen."""
    result['recovery_failed'] = []
    try:
        from openlp.core.common.registry import Registry
        from contrib.plugins.sunday_prep.lib import recovery
        sm, live = Registry().get('service_manager'), Registry().get('live_controller')
        app = QtWidgets.QApplication.instance()
        # put a song on screen, on its second slide
        song = next(i for i, e in enumerate(sm.service_items) if e['service_item'].name == 'songs')
        from contrib.plugins.sunday_prep.lib.live_api import go_live
        go_live(str(sm.service_items[song]['service_item'].unique_identifier), 1)
        app.processEvents()
        before = [e['service_item'].title for e in sm.service_items]
        on_screen = [live.service_item.title if live.service_item else None, live.selected_row]
        checks = {'running_mark': (recovery.folder() / 'running').exists(), 'saved': recovery.save_now()}
        # the crash: the running mark stays; OpenLP starts again with an empty service
        recovery._state['offer'] = recovery.read_offer()
        (recovery.folder() / 'crashed.osz').write_bytes((recovery.folder() / 'service.osz').read_bytes())
        checks['offered'] = bool(recovery.offer()) and recovery.offer()['live_index'] == song
        sm.new_file()
        app.processEvents()
        checks['emptied'] = not sm.service_items
        done = recovery.restore(True)
        for _ in range(20):
            app.processEvents()
        after = [e['service_item'].title for e in sm.service_items]
        checks['restored'] = bool(done.get('restored')) and after == before
        checks['slide_back'] = [live.service_item.title if live.service_item else None, live.selected_row] == on_screen
        checks['offer_cleared'] = recovery.offer() is None
        checks['save_not_lite'] = sm._save_lite is False
        recovery.stop()
        checks['clean_close'] = not (recovery.folder() / 'running').exists() and recovery.read_offer() is None
        result['recovery'] = {'checks': checks, 'before': before, 'after': after, 'on_screen': on_screen,
                              'now': [live.service_item.title if live.service_item else None, live.selected_row]}
        result['recovery_failed'] = [k for k, v in checks.items() if v is not True]
    except Exception:
        result['recovery_failed'] = ['error']
        result['recovery_error'] = traceback.format_exc()


def desktop_phase():
    """The desktop app (desktop/, Electron): its own Live window, projector and stage screen windows."""
    if not (REPO / 'desktop' / 'node_modules' / 'electron').exists():
        result['desktop'] = 'skipped: run npm install in desktop/'
        recovery_phase()
        control_phase()
        finish(2 if result['recovery_failed'] or result['control_failed'] else 0)
        return
    from openlp.core.common.registry import Registry
    from contrib.plugins.sunday_prep.lib import projector
    projector.set_enabled(False)  # the app must switch it on by itself
    live = Registry().get('live_controller')
    result['desktop_opacity_before'] = live.displays[0].windowOpacity()
    start_browser('e2e_desktop.js', 'desktop.json', then=desktop_done)


def desktop_done():
    from openlp.core.common.registry import Registry
    out = browser['out']
    result['desktop'] = json.loads(out.read_text()) if out.exists() else {'missing': True}
    result['desktop_failed'] = [k for k, v in result['desktop'].get('checks', {}).items() if v is not True]
    live = Registry().get('live_controller')

    def later():
        # the app has quit: OpenLP's own projector is back
        result['desktop_opacity_after'] = live.displays[0].windowOpacity()
        # the app said goodbye: OpenLP's own window is back
        main = Registry().get('main_window')
        result['desktop_openlp_window_back'] = bool(main.isVisible())
        if not result['desktop_openlp_window_back']:
            result['desktop_failed'].append('openlp_window_back_after_quit')
        from PyQt5 import QtWidgets
        if not QtWidgets.QApplication.instance().quitOnLastWindowClosed():
            result['desktop_failed'].append('openlp_quits_normally_after_app_quit')
        if result['desktop_opacity_after'] != 1.0:
            result['desktop_failed'].append('openlp_projector_back_after_quit')
        bad = result['desktop'].get('error') or result['desktop'].get('page_errors') or result['desktop_failed']
        recovery_phase()
        control_phase()
        finish(2 if bad or result['recovery_failed'] or result['control_failed'] else 0)

    QtCore.QTimer.singleShot(4500, later)


sys.argv = ['openlp', '--portable', '--portable-path', str(work), '--no-error-form', '-l', 'debug']
import openlp.core.app as openlp_app  # noqa: E402

_original_run = openlp_app.OpenLP.run


def run_then_scenario(self, *args, **kwargs):
    QtCore.QTimer.singleShot(15000, scenario)
    limit = 7200000 if ONLY == 'serve' else 420000
    QtCore.QTimer.singleShot(limit, lambda: (result.setdefault('error', 'timed out'), finish(3)))
    return _original_run(self, *args, **kwargs)


openlp_app.OpenLP.run = run_then_scenario
openlp_app.main()
