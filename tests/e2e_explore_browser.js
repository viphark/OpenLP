// Edge cases (run as the last phase of e2e_live.py): records what happens in situations the main
// tests don't cover, so a person can read the findings. OpenLP's remote password is on (desk / pw-123).
const { chromium, devices } = require('playwright');
const fs = require('fs');
const path = require('path');

const [base, outFile, shotDir] = process.argv.slice(2);
const found = { notes: {}, checks: {}, page_errors: [], console_errors: [] };
const note = (k, v) => { found.notes[k] = v; };
const check = (k, ok) => { found.checks[k] = ok === true; };

(async () => {
  const browser = await chromium.launch();
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
  const page = await ctx.newPage();
  page.on('pageerror', (e) => found.page_errors.push(String(e)));
  page.on('console', (m) => { if (m.type() === 'error') found.console_errors.push(m.text().slice(0, 200)); });
  const raw = (p, opts) => page.evaluate(async ([p, o]) => { const r = await fetch(p, o); return { status: r.status, body: await r.text() }; }, [p, opts || {}]);
  const json = (p) => page.evaluate(async (p) => window.AbundantLife.api(p), p);
  const wait = (ms) => page.waitForTimeout(ms);
  try {
    // ----- 1. password on: what does a fresh volunteer see? -----
    await page.goto(base);
    await wait(2500);
    note('login_prompt_shown', await page.locator('#login').isVisible());
    // do read-only things work before signing in? (GET endpoints are open in OpenLP itself)
    note('service_readable_without_login', (await raw('/api/sunday-prep/service')).status);
    note('search_readable_without_login', (await raw('/api/sunday-prep/search/songs?text=way')).status);
    note('item_readable_without_login', (await raw('/api/sunday-prep/themes')).status);
    note('claude_status_without_login', (await raw('/api/sunday-prep/claude/status')).status);
    note('claude_preview_without_login', (await raw('/api/sunday-prep/claude/preview', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ text: 'Song\n\nVerse 1\nla la' }) })).status);
    note('move_without_login', (await raw('/api/sunday-prep/move', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ id: 'x', to: 0 }) })).status);
    note('remove_without_login', (await raw('/api/sunday-prep/remove', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ id: 'x' }) })).status);
    note('theme_without_login', (await raw('/api/sunday-prep/theme', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ name: 'x' }) })).status);
    await page.screenshot({ path: path.join(shotDir, 'x-login.png') });
    // wrong password, then right one
    if (await page.locator('#login').isVisible()) {
      await page.fill('#login-user', 'desk'); await page.fill('#login-pass', 'nope'); await page.click('#login-form button');
      await wait(700);
      note('wrong_password_message', await page.locator('#login-error').isVisible());
      await page.fill('#login-pass', 'pw-123'); await page.click('#login-form button');
      await wait(900);
      note('login_closes', !(await page.locator('#login').isVisible()));
    }
    const live0 = await json('/api/v2/controller/live-items');
    await page.locator('#flow .flow-item', { hasText: 'Way Maker' }).first().locator('.go').dblclick();
    await wait(1200);
    note('go_live_after_login', (await json('/api/v2/controller/live-items')).title);
    // token kept after reload?
    await page.reload(); await wait(2000);
    note('login_remembered_after_reload', !(await page.locator('#login').isVisible()));
    check('login_prompt', found.notes.login_prompt_shown && found.notes.wrong_password_message && found.notes.login_closes);
    check('login_remembered', found.notes.login_remembered_after_reload);
    check('edits_need_login', [found.notes.move_without_login, found.notes.remove_without_login, found.notes.theme_without_login].every((s) => s === 401));

    // ----- 2. keyboard on a focused Service flow row -----
    const before = await json('/api/v2/controller/live-items');
    const sel0 = (before.slides || []).findIndex((s) => s.selected);
    await page.locator('#flow .flow-item', { hasText: 'Communion' }).first().locator('.go').focus();
    await page.keyboard.press('Space');
    await wait(900);
    const afterSpace = await json('/api/v2/controller/live-items');
    note('space_on_focused_row', { live_before: before.title + ' #' + sel0, live_after: afterSpace.title + ' #' + (afterSpace.slides || []).findIndex((s) => s.selected) });
    await page.keyboard.press('Enter');
    await wait(900);
    note('enter_on_focused_row_goes_live', (await json('/api/v2/controller/live-items')).title);
    await page.keyboard.press('ArrowDown');
    await wait(700);
    note('arrow_down_on_focused_row', { live: (await json('/api/v2/controller/live-items')).title, focus: await page.evaluate(() => document.activeElement && document.activeElement.className) });

    // ----- 3. end of the service: NEXT on the last slide of the last item -----
    const service = await json('/api/sunday-prep/service');
    const last = service[service.length - 1];
    await page.evaluate(async (id) => { await window.AbundantLife.post('/api/sunday-prep/go', { id, slide: 0 }); }, last.id);
    await wait(1500);
    const lastLive = await json('/api/v2/controller/live-items');
    const n = (lastLive.slides || []).length;
    for (let i = 0; i < n + 1 && !(await page.locator('#next').isDisabled()); i++) { await page.click('#next'); await wait(400); }
    const endLive = await json('/api/v2/controller/live-items');
    check('end_of_service_shown', (await page.locator('#next').innerText()) === 'NEXT' && await page.locator('#next').isDisabled());
    note('next_at_end_of_service', { item: endLive.title, next_label: await page.locator('#next').innerText(), disabled: await page.locator('#next').isDisabled(), toast: await page.locator('#toast').isVisible() ? await page.locator('#toast').innerText() : null });

    // ----- 4. remove the item that is live -----
    await page.locator('#flow .flow-item', { hasText: 'Way Maker' }).first().locator('.go').dblclick();
    await wait(1200);
    const svc = await json('/api/sunday-prep/service');
    const wmAt = svc.findIndex((i) => i.title === 'Way Maker');
    const after = svc[wmAt + 1];
    const row = page.locator('#flow .flow-item.live');
    await row.hover(); await row.locator('.del').click(); await row.locator('.del').click();
    await wait(1500);
    note('after_removing_live_item', { live_in_openlp: (await json('/api/v2/controller/live-items')).title, live_title_on_screen: await page.locator('#live-title').innerText(), next_label: await page.locator('#next').innerText(), flow_has_live: await page.locator('#flow .flow-item.live').count() });
    check('removed_live_still_shown', found.notes.after_removing_live_item.live_title_on_screen === 'Way Maker');
    check('removed_live_next_continues', found.notes.after_removing_live_item.next_label === 'NEXT');
    // NEXT runs to the last slide and stops there: it never moves on to another item by itself
    const wm = await json('/api/v2/controller/live-items');
    for (let i = 0; i < (wm.slides || []).length && !(await page.locator('#next').isDisabled()); i++) { await page.click('#next'); await wait(350); }
    note('next_after_removing_live', { live: (await json('/api/v2/controller/live-items')).title, next_disabled: await page.locator('#next').isDisabled(), following: after && after.title });
    check('next_after_removing_live', (found.notes.next_after_removing_live.live === 'Way Maker' && found.notes.next_after_removing_live.next_disabled) || found.notes.next_after_removing_live);
    await page.screenshot({ path: path.join(shotDir, 'x-removed-live.png') });

    // ----- 5. odd input -----
    await page.keyboard.press('Control+f');
    await page.fill('#find-input', 'ព្រះអង្គ');
    await wait(1200);
    note('find_khmer', await page.locator('#find-results').innerText());
    await page.fill('#find-input', 'zzzzqqq');
    await wait(1000);
    note('find_nothing', await page.locator('#find-results').innerText());
    await page.fill('#find-input', '%');
    await wait(1000);
    note('find_percent', (await page.locator('#find-results .result').count()) + ' results');
    await page.keyboard.press('Escape');
    note('search_slow_ms', await page.evaluate(async () => { const t = performance.now(); await window.AbundantLife.api('/api/sunday-prep/search/songs?text='); return Math.round(performance.now() - t); }));
    note('file_traversal', [(await raw('/api/sunday-prep/file?u=' + encodeURIComponent('file:///etc/passwd'))).status,
      (await raw('/api/sunday-prep/file?u=' + encodeURIComponent('../../../../etc/passwd'))).status,
      (await raw('/api/sunday-prep/display/..%2F..%2Fapp.py')).status]);
    note('bad_go_id', (await page.evaluate(async () => { try { await window.AbundantLife.post('/api/sunday-prep/go', { id: 'not-a-uuid' }); return 'ok'; } catch (e) { return e.message; } })));
    note('bad_move', (await page.evaluate(async () => { try { await window.AbundantLife.post('/api/sunday-prep/move', { id: 'x', to: 'top' }); return 'ok'; } catch (e) { return e.message; } })));

    // ----- 6. light theme: contrast of quiet text -----
    const contrast = await page.evaluate(() => {
      const lum = (c) => { const v = c.match(/\d+(\.\d+)?/g).slice(0, 3).map(Number).map((x) => { x /= 255; return x <= 0.03928 ? x / 12.92 : Math.pow((x + 0.055) / 1.055, 2.4); }); return 0.2126 * v[0] + 0.7152 * v[1] + 0.0722 * v[2]; };
      const ratio = (a, b) => { const [x, y] = [lum(a), lum(b)].sort((p, q) => q - p); return Math.round((x + 0.05) / (y + 0.05) * 10) / 10; };
      const out = {};
      for (const theme of ['dark', 'light']) {
        document.documentElement.dataset.theme = theme;
        const panel = getComputedStyle(document.querySelector('.panel')).backgroundColor;
        out[theme] = { muted: ratio(getComputedStyle(document.querySelector('.crumb')).color, panel), text: ratio(getComputedStyle(document.querySelector('.panel-title')).color, panel),
          tip: ratio(getComputedStyle(document.querySelector('#lib-count')).color, panel) };
      }
      document.documentElement.dataset.theme = 'dark';
      return out;
    });
    note('contrast', contrast);

    // ----- 7. other screens -----
    for (const [name, opts] of [['phone', devices['iPhone 13']], ['ipad', devices['iPad (gen 7)']], ['ipad-landscape', devices['iPad (gen 7) landscape']], ['small-laptop', { viewport: { width: 1280, height: 720 } }]]) {
      const c = await browser.newContext(opts);
      await c.addInitScript((t) => { try { localStorage.setItem('al-token', t); } catch (e) { /* */ } }, await page.evaluate(() => window.AbundantLife.state.token));
      const p = await c.newPage();
      p.on('pageerror', (e) => found.page_errors.push(name + ': ' + String(e)));
      await p.goto(base); await p.waitForTimeout(2500);
      note('screen_' + name, await p.evaluate(() => {
        const next = document.getElementById('next').getBoundingClientRect();
        const flow = document.getElementById('flow').getBoundingClientRect();
        return { w: innerWidth, h: innerHeight, sideways_scroll: document.documentElement.scrollWidth > innerWidth + 1,
          next_visible: next.bottom <= innerHeight && next.width > 40, flow_visible: flow.width > 40 && flow.height > 40,
          live_w: Math.round(document.getElementById('live-screen').getBoundingClientRect().width) };
      }));
      const s = found.notes['screen_' + name];
      check('screen_' + name, !s.sideways_scroll && s.next_visible && s.flow_visible && s.live_w > 250 && s.w === (opts.viewport || {}).width);
      check('buttons_fit_' + name, await p.evaluate(() => ['back', 'next'].every((id) => { const b = document.getElementById(id); return b.scrollHeight <= b.clientHeight + 1; })));
      check('toolbar_fits_' + name, await p.evaluate(() => [...document.querySelectorAll('.toolbar > *')].filter((n) => n.offsetParent).every((n) => n.getBoundingClientRect().right <= innerWidth + 1)));
      await p.screenshot({ path: path.join(shotDir, 'x-' + name + '.png') });
      await c.close();
    }
    const cc = await browser.newContext(devices['iPad (gen 7) landscape']);
    const cp = await cc.newPage();
    await page.locator('#flow .flow-item', { hasText: 'Announcements' }).first().locator('.go').dblclick();
    await wait(1200);
    await cp.goto(base + 'confidence.html'); await cp.waitForTimeout(2500);
    check('confidence_picture_shown', (await cp.locator('#current .media img').count()) === 1);
    check('confidence_title_clean', !(await cp.locator('#title').innerText()).startsWith('Sunday Prep'));
    await cp.screenshot({ path: path.join(shotDir, 'x-confidence-ipad.png') });
    await cc.close();
  } catch (e) {
    found.error = String(e && e.stack || e);
  }
  fs.writeFileSync(outFile, JSON.stringify(found, null, 2));
  await browser.close();
  process.exit(0);
})();
