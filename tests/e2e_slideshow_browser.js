// The clicks of e2e_slideshow.py: node e2e_slideshow_browser.js <live screen address> <X display> <.pptx item> <.odp item> <a picture item>
const { execFileSync } = require('child_process');
const { chromium } = require('playwright');

const [, , address, display, pptx, odp, picture] = process.argv;
const BOXES = [['1', 255, 0, 0], ['1a', 0, 255, 0], ['2', 0, 0, 255], ['2a', 255, 255, 0], ['2b', 0, 255, 255],
  ['3', 255, 0, 255], ['3a', 255, 128, 0], ['3b', 128, 64, 0]];
const checks = {}, notes = {};
const wait = (ms) => new Promise((r) => setTimeout(r, ms));

// which boxes are on the projector, e.g. "2 2a"
function projector() {
  const raw = execFileSync('ffmpeg', ['-loglevel', 'error', '-f', 'x11grab', '-video_size', '1280x720', '-i', display,
    '-frames:v', '1', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-'], { maxBuffer: 1 << 24 });
  const seen = BOXES.map(() => 0);
  for (let i = 0; i < raw.length; i += 3 * 7) {
    BOXES.forEach(([, r, g, b], n) => { if (Math.abs(raw[i] - r) < 12 && Math.abs(raw[i + 1] - g) < 12 && Math.abs(raw[i + 2] - b) < 12) seen[n] += 1; });
  }
  return BOXES.filter((_, n) => seen[n] > 4000).map((x) => x[0]).join(' ');
}
async function shows(name, wanted) {
  let now;
  for (let i = 0; i < 8; i += 1) {
    now = projector();
    if (now === wanted) { await wait(250); now = projector(); if (now === wanted) break; }
    await wait(200);
  }
  checks[name] = now === wanted;
  if (now !== wanted) notes[name] = { wanted, now };
}

(async () => {
  const browser = await chromium.launch();
  const page = await (await browser.newContext({ viewport: { width: 1440, height: 900 } })).newPage();
  const errors = [];
  page.on('pageerror', (e) => errors.push(e.message));
  const press = async (id) => {
    if (await page.isDisabled('#' + id)) return false;
    await page.click('#' + id);
    await wait(500);
    return true;
  };
  const live = (id, slide = 0) => page.evaluate(([i, s]) => fetch('/api/sunday-prep/go', { method: 'POST',
    headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ id: i, slide: s }) }), [id, slide]);
  const ready = async (id) => {
    await page.waitForFunction(async (i) => ((await (await fetch('/api/sunday-prep/item/' + i)).json()) || {}).live, id, { timeout: 60000 });
    await wait(1500);
  };
  const nowLive = async () => (await page.evaluate(async () => (await (await fetch('/api/sunday-prep/service')).json()).find((i) => i.live) || {})).id;
  const display_ = (what) => page.evaluate((d) => fetch('/api/v2/core/display', { method: 'POST',
    headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ display: d }) }), what);
  try {
    await page.goto(address);
    for (const [kind, id] of [['pptx', pptx], ['odp', odp]]) {
      await live(id);
      await ready(id);
      await shows(kind + '_starts', '1');
      const way = ['1 1a', '2', '2 2a', '2 2a 2b', '3', '3 3a', '3 3a 3b'];
      for (const wanted of way) {
        checks[kind + '_next_on: ' + wanted] = await press('next');
        await shows(kind + '_next: ' + wanted, wanted);
        if (wanted === '2 2a') {
          await display_('blank');
          await shows(kind + '_blank', '');
          await display_('show');
          await shows(kind + '_blank_keeps_its_place', '2 2a');
        }
      }
      for (let i = 0; i < 3; i += 1) await press('next');
      await shows(kind + '_stays_on_the_last', '3 3a 3b');
      checks[kind + '_same_item'] = await nowLive() === id;
      checks[kind + '_can_go_back'] = await press('back');
      await shows(kind + '_back', '3 3a');
      await press('next');
      await shows(kind + '_and_on_again', '3 3a 3b');
      await live(id, 2);
      await shows(kind + '_chosen_slide_starts_over', '3');
      await press('next');
      await shows(kind + '_and_plays_again', '3 3a');
      for (let i = 0; i < 9; i += 1) await press('back');
      await shows(kind + '_back_to_the_start', '1');
      checks[kind + '_still_same_item'] = await nowLive() === id;
      await live(picture);  // Impress can't go straight from one slideshow to another without a hitch
      await ready(picture);
      await live(id, 1);
      await ready(id);
      await shows(kind + '_can_start_at_the_second_slide', '2');
      await live(picture);
      await ready(picture);
    }
    checks.no_script_errors = !errors.length;
  } catch (e) { errors.push(e.stack); await page.screenshot({ path: 'slideshow-problem.png' }).catch(() => {}); }
  const failed = Object.keys(checks).filter((k) => !checks[k]);
  console.log(JSON.stringify({ passed: Object.keys(checks).length - failed.length, failed, notes, errors }, null, 1));
  await browser.close();
  process.exit(failed.length || errors.length ? 1 : 0);
})();
