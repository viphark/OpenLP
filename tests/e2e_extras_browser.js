// Printing the order of service, turning a networked projector on and off, and a live camera on the projector
// (run by e2e_live.py). The camera is Chromium's pretend one; the projector is a stand-in that speaks PJLink.
const { chromium } = require('playwright');
const fs = require('fs');
const path = require('path');

const [base, outFile, workDir] = process.argv.slice(2);
const result = { checks: {}, notes: {}, page_errors: [] };
const check = (name, value) => { result.checks[name] = value === true; if (value !== true) result.notes[name] = value; };

(async () => {
  const browser = await chromium.launch({ args: ['--use-fake-device-for-media-stream', '--use-fake-ui-for-media-stream', '--autoplay-policy=no-user-gesture-required'] });
  const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 2 });
  const page = await context.newPage();
  page.on('pageerror', (e) => result.page_errors.push(String(e)));
  const waitFor = async (fn, what, ms = 12000) => {
    const end = Date.now() + ms;
    let last;
    while (Date.now() < end) { try { last = await fn(); if (last === true) return true; } catch (e) { last = String(e).slice(0, 200); } await page.waitForTimeout(150); }
    return what + ': ' + JSON.stringify(last);
  };
  const text = async (sel, on = page) => (await on.locator(sel).first().innerText()).trim();
  const api = (p, body) => page.evaluate(async ([p, body]) => {
    const r = await fetch(p, body ? { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) } : { cache: 'no-store' });
    return r.json().catch(() => ({ status: r.status }));
  }, [p, body]);
  const service = () => api('/api/sunday-prep/service');
  const shot = (name, on = page) => on.screenshot({ path: path.join(workDir, name) });
  try {
    await page.goto(base);
    check('connected', await waitFor(async () => (await page.locator('#conn').getAttribute('class')).includes('ok'), 'connected'));

    // ----- printing -----
    const items = await service();
    const song = items.find((i) => i.plugin === 'songs');
    await api('/api/sunday-prep/flow', { action: 'change', id: song.id, fields: { minutes: 5, notes: 'Key change <b>last</b> chorus' } });
    await page.waitForTimeout(800);
    await page.locator('#run-open').click();
    const [print] = await Promise.all([context.waitForEvent('page'), page.locator('#rs-print').click()]);
    print.on('pageerror', (e) => result.page_errors.push('print: ' + e));
    check('print_lists_everything', await waitFor(async () => (await print.locator('.item').count()) === items.length, 'items'));
    check('print_note_as_typed', (await text('.notes', print)).includes('<b>last</b>'));
    check('print_minutes', (await print.locator('.minutes').allInnerTexts()).includes('5 min'));
    check('print_no_words_yet', (await print.locator('.words').count()) === 0);
    await print.locator('#opt-words').check();
    check('print_words', await waitFor(async () => (await print.locator('.words').count()) > 0 && (await print.locator('.verse b').allInnerTexts()).includes('Chorus'), 'words'));
    const all = await print.locator('.words').allInnerTexts();
    check('print_words_clean', !all.some((t) => /[{}<>]/.test(t)) || all.find((t) => /[{}<>]/.test(t)));
    await shot('print-page.png', print);
    await print.evaluate(() => { window.printed = 0; window.print = () => { window.printed += 1; }; });
    await print.locator('#print').click();
    check('print_button', (await print.evaluate(() => window.printed)) === 1);
    await print.pdf({ path: path.join(workDir, 'order-of-service.pdf'), format: 'A4' });
    await print.close();
    await page.locator('#rs-close').click();

    // ----- projector power -----
    const port = Number(fs.readFileSync(path.join(workDir, 'pjlink-port'), 'utf8'));
    check('openlp_projector_listed', await waitFor(async () => (await text('#pj-row')).includes('Foyer') && (await text('#pj-row')).includes('Not answering'), 'foyer', 20000));
    const wrong = await api('/api/sunday-prep/projector-power/add', { name: 'Hall', host: '127.0.0.1', port, password: 'nope' });
    check('wrong_password_explained', /password/.test(wrong.error || '') || wrong);
    const outside = await api('/api/sunday-prep/projector-power/add', { name: 'Hall', host: '8.8.8.8' });
    check('internet_refused', /own network/.test(outside.error || '') || outside);
    const added = await api('/api/sunday-prep/projector-power/add', { name: 'Hall', host: '127.0.0.1', port, password: 'hall' });
    check('added', (added.projectors || []).some((p) => p.name === 'Hall' && p.power === 'off' && p.lamp_hours === 1234 && p.faults[0] === 'filter') || added);
    check('password_never_shown', !JSON.stringify(await api('/api/sunday-prep/projector-power')).includes('password'));
    await page.locator('#settings-open').click();
    const hall = page.locator('#pj-list .pj-item', { hasText: 'Hall' });
    check('in_settings', await waitFor(async () => (await hall.innerText()).includes('1234 hours'), 'settings'));
    await page.locator('#st-h-power').scrollIntoViewIfNeeded();
    await shot('projector-settings.png');
    await page.locator('#st-close').click();
    const row = page.locator('#pj-row .pj-item', { hasText: 'Hall' });
    await row.locator('button').click();
    check('warming', await waitFor(async () => (await row.innerText()).includes('Warming up'), 'warming'));
    check('on', await waitFor(async () => (await row.innerText()).includes('Turn off'), 'on', 25000));
    await shot('projector-on.png');
    await row.locator('button').click();
    check('off_asks_first', (await text('#pj-row .pj-item:last-child button', page).catch(() => '')) !== '' && (await row.innerText()).includes('Turn off?'));
    check('still_on', (await api('/api/sunday-prep/projector-power')).projectors.find((p) => p.name === 'Hall').power === 'on');
    await row.locator('button').click();
    check('off', await waitFor(async () => (await row.innerText()).includes('Turn on'), 'off', 25000));

    // ----- live camera -----
    await page.locator('#camera-open').click();
    check('camera_needs_app', await waitFor(async () => (await text('#cam-say')).includes('Screens → Projector'), 'no app'));
    await page.keyboard.press('Escape');
    const projector = await context.newPage();
    projector.on('pageerror', (e) => result.page_errors.push('projector: ' + e));
    await projector.setViewportSize({ width: 1920, height: 1080 });
    await projector.goto(base + 'projector.html?claim=1');
    await page.bringToFront();
    await api('/api/sunday-prep/go', { id: song.id, slide: 0 });
    await page.waitForTimeout(1000);
    await page.locator('#camera-open').click();
    check('cameras_found', await waitFor(async () => (await page.locator('#cam-list button').count()) > 0, 'cameras'));
    await shot('camera-choose.png');
    await page.locator('#cam-list button').first().click();
    const playing = () => projector.evaluate(() => { const v = document.getElementById('camera'); return !v.hidden && v.videoWidth > 0 && !v.paused && v.srcObject.getAudioTracks().length === 0; });
    check('camera_on_projector', await waitFor(playing, 'camera'));
    check('live_screen_says_so', await waitFor(async () => (await text('#camera-open')) === 'Stop camera' && (await text('#cam-say')) === 'On the projector now.', 'button'));
    await page.keyboard.press('Escape');
    const mirror = () => page.frames().find((f) => /projector\.html\?.*watch=1/.test(f.url()));
    check('copy_names_camera', await waitFor(async () => (await mirror().locator('#camera-note').innerText()).startsWith('Camera: '), 'copy'));
    check('copy_opens_no_camera', await mirror().evaluate(() => !document.getElementById('camera').srcObject));
    await shot('camera-live.png');
    await shot('camera-projector.png', projector);
    await api('/api/v2/core/display', { display: 'blank' });
    check('blank_hides_camera', await waitFor(() => projector.evaluate(() => document.getElementById('camera').hidden), 'blank'));
    await api('/api/v2/core/display', { display: 'show' });
    check('show_brings_it_back', await waitFor(playing, 'show'));
    await projector.reload();
    check('reload_keeps_camera', await waitFor(playing, 'reload'));
    await page.locator('#next').click();
    check('next_slide_replaces_camera', await waitFor(async () => (await api('/api/sunday-prep/camera')).live === null && !(await playing()), 'next'));
    check('camera_let_go', await projector.evaluate(() => !document.getElementById('camera').srcObject));
    check('button_back', await waitFor(async () => (await text('#camera-open')) === 'Camera', 'button back'));

    // an announcement loop turning over doesn't take the projector from the camera; a new item does
    const cams = (await api('/api/sunday-prep/camera')).cameras;
    const loop = (await service()).find((i) => i.loops);
    if (loop) {
      await api('/api/sunday-prep/loop', { id: loop.id, seconds: 2 });
      await api('/api/sunday-prep/go', { id: loop.id, slide: 0 });
      await page.waitForTimeout(800);
      await api('/api/sunday-prep/camera', { id: cams[0].id });
      await page.waitForTimeout(5000);
      check('loop_leaves_camera', !!(await api('/api/sunday-prep/camera')).live);
    } else result.notes.loop = 'no loop in the service';
    await api('/api/sunday-prep/go', { id: song.id, slide: 0 });
    check('new_item_replaces_camera', (await api('/api/sunday-prep/camera')).live === null);
    // unplugged
    await waitFor(async () => !(await playing()), 'closed first');
    await api('/api/sunday-prep/camera', { id: cams[0].id });
    await waitFor(playing, 'again');
    await projector.evaluate(() => document.getElementById('camera').srcObject.getVideoTracks()[0].dispatchEvent(new Event('ended')));
    check('unplugged_explained', await waitFor(async () => { const c = await api('/api/sunday-prep/camera'); return c.live === null && /unplugged/.test(c.error); }, 'unplugged'));
    // the app closes with a camera on
    await api('/api/sunday-prep/camera', { id: cams[0].id });
    await projector.close();
    check('app_closed_clears', await waitFor(async () => (await api('/api/sunday-prep/camera')).live === null, 'closed'));
  } catch (e) {
    result.error = String((e && e.stack) || e);
  }
  fs.writeFileSync(outFile, JSON.stringify(result, null, 2));
  await browser.close();
  process.exit(result.error ? 1 : 0);
})();
