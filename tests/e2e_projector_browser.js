// Drives the Chrome projector page (projector.html) against a running OpenLP (see e2e_live.py).
// node e2e_projector_browser.js <base url> <result.json> <screenshot folder>
const { chromium } = require('playwright');
const fs = require('fs');
const path = require('path');

const [base, outFile, shotDir] = process.argv.slice(2);
const result = { checks: {}, notes: {}, page_errors: [], console_errors: [] };
const check = (name, value) => { result.checks[name] = value === true; if (value !== true) result.notes[name] = value; };

(async () => {
  const browser = await chromium.launch({ args: ['--autoplay-policy=no-user-gesture-required'] });
  const context = await browser.newContext({ viewport: { width: 1920, height: 1080 } });
  let page = await context.newPage();
  const watch = (p) => {
    p.on('pageerror', (e) => result.page_errors.push(String(e)));
    p.on('console', (m) => { if (m.type() === 'error') result.console_errors.push(m.text()); });
  };
  watch(page);
  const api = (p, body) => page.evaluate(async ([p, body]) => {
    const r = await fetch(p, body ? { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) } : { cache: 'no-store' });
    const text = await r.text();
    try { return JSON.parse(text); } catch (e) { return { status: r.status, text: text.slice(0, 100) }; }
  }, [p, body]);
  const fetchStatus = (p, headers) => page.evaluate(async ([p, headers]) => (await fetch(p, { headers: headers || {} })).status, [p, headers]);
  const waitFor = async (fn, what, ms = 8000) => {
    const end = Date.now() + ms;
    let last;
    while (Date.now() < end) {
      try { last = await fn(); if (last === true) return true; } catch (e) { last = String(e); }
      await page.waitForTimeout(150);
    }
    return what + ': ' + JSON.stringify(last);
  };
  const display = () => page.frame({ url: /projector-display\.html/ });
  const present = async () => {
    const frame = display();
    if (!frame) return '(no frame)';
    return frame.evaluate(() => { const s = document.querySelector('.slides section.present section.present, .slides section.present'); return s ? s.innerText : '(none)'; });
  };
  const itemId = async (word) => (await api('/api/sunday-prep/service')).find((i) => i.title.includes(word)).id;

  try {
    await page.goto(base + 'projector.html');
    check('frame_loaded', await waitFor(async () => !!(display() && await display().evaluate(() => !!window.sundayPrepReady)), 'frame'));
    check('chrome_in_charge', await waitFor(async () => (await api('/api/sunday-prep/projector/status')).in_charge === true, 'in charge'));

    await api('/api/sunday-prep/go', { id: await itemId('Way Maker'), slide: 0 });
    check('song_verse', await waitFor(async () => (await present()).includes('moving in our midst') || await present(), 'verse'));
    await api('/api/v2/controller/progress', { action: 'next' });
    check('song_next', await waitFor(async () => (await present()).toLowerCase().includes('miracle worker') || await present(), 'chorus'));
    await page.waitForTimeout(900);
    await page.screenshot({ path: path.join(shotDir, 'proj-song.png') });
    const grab = await api('/api/v2/core/live-image');  // what OpenLP's own (now invisible) projector window shows
    if (grab && grab.binary_image) fs.writeFileSync(path.join(shotDir, 'openlp-song.png'), Buffer.from(grab.binary_image.split(',')[1], 'base64'));

    await api('/api/v2/core/display', { display: 'blank' });
    await page.waitForTimeout(1500);
    await page.screenshot({ path: path.join(shotDir, 'proj-blank.png') });
    await api('/api/v2/core/display', { display: 'show' });
    await page.waitForTimeout(1200);
    check('shows_again', (await present()).toLowerCase().includes('miracle worker') || await present());

    // Reloading the projector page rebuilds the same picture
    await page.reload();
    check('reload_restores', await waitFor(async () => (await present()).toLowerCase().includes('miracle worker') || await present(), 'reload'));

    // A picture (announcement loop)
    await api('/api/sunday-prep/go', { id: await itemId('Announcements'), slide: 1 });
    check('image_shown', await waitFor(async () => {
      const src = await display().evaluate(() => { const img = document.querySelector('.slides section.present img'); return img ? img.getAttribute('src') : ''; });
      return src.startsWith('/api/sunday-prep/file?u=') || src;
    }, 'image'));
    const imgSrc = await display().evaluate(() => document.querySelector('.slides section.present img').getAttribute('src'));
    check('image_served', (await fetchStatus(imgSrc)) === 200);
    await api('/api/v2/core/display', { display: 'show' });
    await page.waitForTimeout(1500);
    await page.screenshot({ path: path.join(shotDir, 'proj-image.png') });

    // Only files OpenLP put on the projector are served
    check('no_other_files', (await fetchStatus('/api/sunday-prep/file?u=' + encodeURIComponent('file:///etc/passwd'))) === 404);
    check('display_files_only', (await fetchStatus('/api/sunday-prep/display/..%2F..%2Fapp.py')) === 404);

    // A video: Chrome loads it itself (ranges, so it can seek)
    const video = (await api('/api/sunday-prep/service')).find((i) => i.kind === 'video');
    if (video) {
      await api('/api/sunday-prep/go', { id: video.id, slide: 0 });
      check('video_loaded', await waitFor(async () => {
        const v = await page.evaluate(() => { const el = document.getElementById('video'); return { src: el.getAttribute('src') || '', hidden: el.hidden }; });
        return (v.src.startsWith('/api/sunday-prep/file?u=') && !v.hidden) || v;
      }, 'video'));
      const videoSrc = await page.evaluate(() => document.getElementById('video').getAttribute('src'));
      check('video_range', (await fetchStatus(videoSrc, { Range: 'bytes=0-99' })) === 206);
      result.notes.video_poll = (await api('/api/sunday-prep/projector/poll?after=999999999')).video;
      // Then a song again: the video goes away
      await api('/api/sunday-prep/go', { id: await itemId('Goodness'), slide: 0 });
      check('video_cleared', await waitFor(async () => await page.evaluate(() => document.getElementById('video').hidden), 'video cleared'));
    } else {
      check('video_item_in_service', 'no video item');
    }

    // Confidence monitor
    const conf = await context.newPage();
    watch(conf);
    await conf.goto(base + 'confidence.html');
    check('confidence', await waitFor(async () => (await conf.locator('#title').innerText()) === 'Goodness Of God' || await conf.locator('#title').innerText(), 'confidence title'));
    check('confidence_text', await waitFor(async () => (await conf.locator('#current').innerText()).toLowerCase().includes('i love you lord') || await conf.locator('#current').innerText(), 'confidence text'));
    check('confidence_next', (await conf.locator('#next-text').innerText()).length > 3 || await conf.locator('#next-text').innerText());
    await conf.screenshot({ path: path.join(shotDir, 'confidence.png') });
    await conf.close();
  } catch (e) {
    result.error = String(e && e.stack || e);
  }
  fs.writeFileSync(outFile, JSON.stringify(result, null, 2));
  await browser.close();
  process.exit(result.error ? 1 : 0);
})();
