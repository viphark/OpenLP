"""
End-to-end check of slideshows with animations: OpenLP plays a real .pptx in LibreOffice Impress, NEXT, BACK and BLANK
are clicked on the Live screen, and the colours on the (virtual) projector tell which animations have played.

    OPENLP_SRC=/path/to/openlp-3.1.5 python tests/e2e_slideshow.py /tmp/some-empty-dir

Needs LibreOffice Impress with its Python bridge (uno), python-pptx, Xvfb, ffmpeg, and Node with Playwright. Prints the
checks as JSON; exits 0 when all passed. E2E_KEEP=1: no checks, open until Enter is pressed. PowerPoint and Keynote
can't be tested this way.
"""
import json
import os
import signal
import subprocess
import sys
import time
import urllib.request
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
work = Path(sys.argv[1]).resolve()
work.mkdir(parents=True, exist_ok=True)
PORT, DISPLAY = int(os.environ.get('E2E_PORT', 21316)), os.environ.get('E2E_DISPLAY', ':87')
# per slide: the box that is always there, then the boxes that come in one click at a time
SLIDES = [('FF0000', ['00FF00']), ('0000FF', ['FFFF00', '00FFFF']), ('FF00FF', ['FF8000', '804000'])]

CLICK = ('<p:par><p:cTn id="{a}" fill="hold"><p:stCondLst><p:cond delay="indefinite"/></p:stCondLst><p:childTnLst>'
         '<p:par><p:cTn id="{b}" fill="hold"><p:stCondLst><p:cond delay="0"/></p:stCondLst><p:childTnLst><p:par>'
         '<p:cTn id="{c}" presetID="1" presetClass="entr" presetSubtype="0" fill="hold" nodeType="clickEffect">'
         '<p:stCondLst><p:cond delay="0"/></p:stCondLst><p:childTnLst><p:set><p:cBhvr><p:cTn id="{d}" dur="1" '
         'fill="hold"><p:stCondLst><p:cond delay="0"/></p:stCondLst></p:cTn><p:tgtEl><p:spTgt spid="{shape}"/>'
         '</p:tgtEl><p:attrNameLst><p:attrName>style.visibility</p:attrName></p:attrNameLst></p:cBhvr><p:to>'
         '<p:strVal val="visible"/></p:to></p:set></p:childTnLst></p:cTn></p:par></p:childTnLst></p:cTn></p:par>'
         '</p:childTnLst></p:cTn></p:par>')
TIMING = ('<p:timing xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"><p:tnLst><p:par>'
          '<p:cTn id="1" dur="indefinite" restart="never" nodeType="tmRoot"><p:childTnLst>'
          '<p:seq concurrent="1" nextAc="seek"><p:cTn id="2" dur="indefinite" nodeType="mainSeq"><p:childTnLst>'
          '{clicks}</p:childTnLst></p:cTn>'
          '<p:prevCondLst><p:cond evt="onPrev" delay="0"><p:tgtEl><p:sldTgt/></p:tgtEl></p:cond></p:prevCondLst>'
          '<p:nextCondLst><p:cond evt="onNext" delay="0"><p:tgtEl><p:sldTgt/></p:tgtEl></p:cond></p:nextCondLst>'
          '</p:seq></p:childTnLst></p:cTn></p:par></p:tnLst></p:timing>')


def make_deck(path):
    from lxml import etree
    from pptx import Presentation
    from pptx.dml.color import RGBColor
    from pptx.util import Inches
    deck = Presentation()
    deck.slide_width, deck.slide_height = Inches(16), Inches(9)
    for still, coming in SLIDES:
        slide = deck.slides.add_slide(deck.slide_layouts[6])
        clicks = ''
        for n, colour in enumerate([still] + coming):
            box = slide.shapes.add_shape(1, Inches(1 + 5 * n), Inches(2), Inches(4), Inches(5))
            box.fill.solid()
            box.fill.fore_color.rgb = RGBColor.from_string(colour)
            box.line.fill.background()
            if n:
                clicks += CLICK.format(a=4 * n, b=4 * n + 1, c=4 * n + 2, d=4 * n + 3, shape=box.shape_id)
        slide._element.append(etree.fromstring(TIMING.format(clicks=clicks)))
    deck.save(str(path))


def ask(path, body=None, raw=None, kind='application/json'):
    data = raw if raw is not None else json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(f'http://127.0.0.1:{PORT}/api/sunday-prep/{path}', data, {'Content-Type': kind})
    with urllib.request.urlopen(request, timeout=90) as reply:
        return json.loads(reply.read() or b'null')


def upload(path):
    edge = uuid.uuid4().hex
    body = (f'--{edge}\r\nContent-Disposition: form-data; name="file"; filename="{path.name}"\r\n'
            'Content-Type: application/octet-stream\r\n\r\n').encode()
    body += path.read_bytes() + f'\r\n--{edge}--\r\n'.encode()
    return ask('upload-presentation', raw=body, kind=f'multipart/form-data; boundary={edge}')


def main():
    make_deck(work / 'Animated.pptx')
    # the same slides in a format that doesn't tell how many clicks a slide takes, as with Keynote
    subprocess.run(['soffice', f'-env:UserInstallation={(work / "convert").as_uri()}', '--headless', '--convert-to',
                    'odp', '--outdir', str(work), str(work / 'Animated.pptx')],
                   check=True, capture_output=True, timeout=90)
    (work / 'Animated.odp').rename(work / 'Unknown.odp')
    env = dict(os.environ, DISPLAY=DISPLAY, E2E_ONLY='serve', E2E_PORT=str(PORT), E2E_IMPRESS='1', HOME=str(work))
    log = open(work / 'openlp.log', 'w')
    own = {'stdout': log, 'stderr': subprocess.STDOUT, 'start_new_session': True}
    screen = subprocess.Popen(['Xvfb', DISPLAY, '-screen', '0', '1280x720x24'], **own)
    time.sleep(1)
    openlp = subprocess.Popen([sys.executable, str(HERE / 'e2e_live.py'), str(work / 'openlp')], env=env, **own)
    try:
        for _ in range(240):
            if (work / 'openlp' / 'ready').exists():
                break
            if openlp.poll() is not None:
                raise RuntimeError('OpenLP did not start: see openlp.log')
            time.sleep(.25)
        ids = []
        for name in ('Animated.pptx', 'Unknown.odp'):
            added = upload(work / name)
            ask('add', {'plugin': 'presentations', 'id': added['id'], 'where': 'end'})
            for _ in range(120):
                found = [i['id'] for i in ask('service') if Path(name).stem in i['title']]
                if found:
                    break
                time.sleep(.25)
            ids += found
        ids.append(next(i['id'] for i in ask('service') if i['kind'] == 'images'))
        (work / 'ids').write_text(' '.join(ids))
        if os.environ.get('E2E_KEEP'):
            input()
            return 0
        ran = subprocess.run(['node', str(HERE / 'e2e_slideshow_browser.js'),
                              f'http://127.0.0.1:{PORT}/stage/abundant-life/', DISPLAY, *ids],
                             capture_output=True, text=True, timeout=200, cwd=str(work))
        print(ran.stdout, ran.stderr[-2000:])
        return ran.returncode
    finally:
        for process in (openlp, screen):
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        subprocess.run(['pkill', '-KILL', '-f', f'soffice.*{work}'])


sys.exit(main())
