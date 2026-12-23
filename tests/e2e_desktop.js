// The Abundant Life Live desktop app (desktop/), driven by Playwright against a running OpenLP (see e2e_live.py):
// waiting screen → OpenLP address → Live screen → projector window on a display → stage screen window → quit.
// node e2e_desktop.js <base url> <result.json> <screenshot folder>
const { _electron: electron } = require('playwright');
const fs = require('fs');
const path = require('path');

const [base, outFile, shotDir] = process.argv.slice(2);
const port = new URL(base).port;
const desktop = path.resolve(__dirname, '..', 'desktop');
const result = { checks: {}, notes: {}, page_errors: [] };
const check = (name, value) => { result.checks[name] = value === true; if (value !== true) result.notes[name] = value; };

(async () => {
  const userData = path.join(shotDir, 'desktop-user-data');
  fs.rmSync(userData, { recursive: true, force: true });
  fs.mkdirSync(userData, { recursive: true });
  // first run points at a port where nothing answers: the app must wait, then be told where OpenLP is
  fs.writeFileSync(path.join(userData, 'settings.json'), JSON.stringify({ port: 1, startOpenLP: false }));
  // the app puts the Sunday Prep plugin into OpenLP's data folder (here a test folder)
  const openlpData = path.join(shotDir, 'desktop-openlp-data');
  fs.rmSync(openlpData, { recursive: true, force: true });
  fs.mkdirSync(openlpData, { recursive: true });
  // a stand-in for GitHub's release list: the app should pick 99.0.0 (not the draft, test release, other tags or
  // anything older), download its file for this computer and check it
  const http = require('http');
  const crypto = require('crypto');
  const payload = Buffer.from('new version of the app '.repeat(1000));
  const digest = 'sha256:' + crypto.createHash('sha256').update(payload).digest('hex');
  const assetName = (v) => `Abundant-Life-Live-${v}-linux-${process.arch}.zip`;
  let feedHits = 0;
  const feed = http.createServer((req, res) => {
    const origin = `http://127.0.0.1:${feed.address().port}`;
    if (req.url.startsWith('/releases')) {
      feedHits += 1;
      const rel = (tag, extra = {}) => ({ tag_name: tag, draft: false, prerelease: false, body: 'notes', html_url: origin,
        assets: [{ name: assetName(tag.replace(/^allive-v/, '')), size: payload.length, digest, browser_download_url: `${origin}/file/${tag}` }], ...extra });
      res.setHeader('Content-Type', 'application/json');
      res.end(JSON.stringify([rel('allive-v100.0.0', { draft: true }), rel('allive-v101.0.0', { prerelease: true }), rel('3.1.6'),
        rel('allive-v0.0.1'), rel('allive-v99.0.0')]));
    } else if (req.url === '/file/allive-v99.0.0') {
      res.end(payload);
    } else { res.statusCode = 404; res.end(); }
  });
  await new Promise((r) => feed.listen(0, '127.0.0.1', r));
  const app = await electron.launch({
    executablePath: path.join(desktop, 'node_modules', 'electron', 'dist', process.platform === 'darwin' ? 'Electron.app/Contents/MacOS/Electron' : 'electron'),
    args: ['--no-sandbox', desktop],
    env: { ...process.env, AL_USER_DATA: userData, AL_OPENLP_DATA: openlpData, AL_UPDATE_QUIET: '1',
      AL_UPDATE_FEED: `http://127.0.0.1:${feed.address().port}/releases` },
  });
  const waitFor = async (fn, what, ms = 10000) => {
    const end = Date.now() + ms;
    let last;
    while (Date.now() < end) {
      try { last = await fn(); if (last === true) return true; } catch (e) { last = String(e).slice(0, 200); }
      await new Promise((r) => setTimeout(r, 200));
    }
    return what + ': ' + JSON.stringify(last);
  };
  const windowWith = (part) => app.windows().find((w) => { try { return w.url().includes(part); } catch (e) { return false; } });
  const status = async () => (await fetch(base.replace(/\/stage\/.*$/, '') + '/api/sunday-prep/projector/status')).json();
  const clickMenu = (labels) => app.evaluate(({ Menu }, labels) => {
    let items = Menu.getApplicationMenu().items;
    let item = null;
    for (const label of labels) {
      item = typeof label === 'number' ? items.filter((i) => i.type !== 'separator')[label] : items.find((i) => i.label.replace('&', '') === label);
      if (!item) return 'missing ' + label;
      items = item.submenu ? item.submenu.items : [];
    }
    item.click();
    return item.label;
  }, labels);

  try {
    const live = await app.firstWindow();
    live.on('pageerror', (e) => result.page_errors.push(String(e)));
    check('waiting_screen', await waitFor(async () => (await live.locator('h1').innerText()) === 'Waiting for OpenLP', 'waiting'));
    check('waiting_shows_address', await waitFor(async () => (await live.locator('#address').innerText()) === 'http://localhost:1', 'address'));
    check('app_title', (await app.evaluate(({ app }) => app.getName())) === 'Abundant Life Live' || 'name');
    check('plugin_installed', fs.existsSync(path.join(openlpData, 'contrib', 'plugins', 'sunday_prep', 'sundayprepplugin.py'))
      && fs.existsSync(path.join(openlpData, 'contrib', 'plugins', 'sunday_prep', 'live', 'stage.html')));
    check('waiting_page_has_bridge', await live.evaluate(() => !!(window.abundantLifeApp && window.abundantLifeApp.desktop)));
    await live.screenshot({ path: path.join(shotDir, 'desktop-waiting.png') });

    // ----- OpenLP address… : the settings window -----
    await live.locator('#settings').click();
    let settings = null;
    await waitFor(async () => { settings = windowWith('settings.html'); return !!settings; }, 'settings window');
    check('settings_window', !!settings);
    await settings.waitForLoadState();
    check('settings_filled', await waitFor(async () => (await settings.inputValue('#port')) === '1' && (await settings.inputValue('#host')) === 'localhost', 'filled'));
    await settings.fill('#port', String(port));
    await settings.locator('button[type=submit]').click();

    // ----- the Live screen from OpenLP, in the app -----
    check('live_loaded', await waitFor(async () => live.url().includes('/stage/abundant-life/'), 'live url', 15000));
    await live.waitForLoadState();
    check('openlp_page_gets_no_bridge', await live.evaluate(() => typeof window.abundantLifeApp === 'undefined'));
    // OpenLP's remote password is on in this run: sign in like a volunteer would
    if (await waitFor(async () => await live.locator('#login').isVisible(), 'login', 5000) === true) {
      await live.fill('#login-user', 'desk');
      await live.fill('#login-pass', 'pw-123');
      await live.press('#login-pass', 'Enter');
    }
    check('live_connected', await waitFor(async () => (await live.locator('#conn').getAttribute('class')).includes('ok'), 'conn', 15000));
    check('live_shows_service', await waitFor(async () => (await live.locator('#flow .flow-item').count()) > 0, 'flow'));
    const desktopStatus = async () => (await fetch(base.replace(/\/stage\/.*$/, '') + '/api/sunday-prep/desktop/status')).json();
    check('openlp_hidden_behind_app', await waitFor(async () => { const s = await desktopStatus(); return s.app === true && s.hidden === true; }, 'hidden', 12000));
    check('openlp_wont_quit_while_hidden', (await desktopStatus()).quit_on_last_window === false);
    check('menu_show_openlp', (await clickMenu(['File', 'Show OpenLP window'])) === 'Show OpenLP window');
    check('openlp_shown_on_request', await waitFor(async () => (await desktopStatus()).hidden === false, 'shown'));
    check('openlp_quits_normally_when_shown', (await desktopStatus()).quit_on_last_window === true);
    await clickMenu(['File', 'Keep OpenLP hidden behind this app']);
    check('openlp_hidden_again', await waitFor(async () => (await desktopStatus()).hidden === true, 'hidden again', 12000));
    await live.screenshot({ path: path.join(shotDir, 'desktop-live.png') });

    // ----- OpenLP stops answering while a worship track plays: the page (and the music) stays; then the waiting screen -----
    await live.evaluate(() => { window.stillHere = true; AbundantLife.tracks.playing = () => window.stillHere; });
    const cut = (on) => app.evaluate(({ net }, on) => { if (on) { net.realFetch = net.fetch; net.fetch = () => Promise.reject(new Error('cut')); } else net.fetch = net.realFetch; }, on);
    await cut(true);
    await new Promise((r) => setTimeout(r, 5000));
    check('track_survives_lost_openlp', await live.evaluate(() => window.stillHere === true));
    await cut(false);
    await new Promise((r) => setTimeout(r, 3500));
    check('track_survives_openlp_back', await live.evaluate(() => window.stillHere === true));
    await cut(true);
    await new Promise((r) => setTimeout(r, 3000));
    await live.evaluate(() => { window.stillHere = false; });
    check('waiting_after_track', await waitFor(async () => (await live.locator('h1').first().innerText()) === 'Waiting for OpenLP', 'waiting again'));
    await cut(false);
    check('live_back', await waitFor(async () => live.url().includes('/stage/abundant-life/') && (await live.locator('#conn').getAttribute('class')).includes('ok'), 'back', 15000));

    // ----- automatic updates: found, downloaded, checked -----
    const upd = () => app.evaluate(() => ({ ...global.alUpdater.state }));
    check('update_downloaded', await waitFor(async () => (await upd()).status === 'ready', 'update', 20000));
    const u = await upd();
    result.notes.update = u;
    check('update_picks_newest_release', u.latest === '99.0.0' || u.latest);
    check('update_file_saved', !!u.file && fs.existsSync(u.file) && fs.statSync(u.file).size === payload.length);
    check('update_checked_once', feedHits === 1 || feedHits);
    const menuLabel = await app.evaluate(({ Menu }) => Menu.getApplicationMenu().items.map((i) => (i.submenu ? i.submenu.items : [])).flat().map((i) => i.label));
    check('update_in_menu', menuLabel.includes('Restart to update to 99.0.0') && menuLabel.includes('Update automatically') || menuLabel);
    check('update_not_installed_here', (await app.evaluate(() => global.alUpdater.canInstall())) === false);

    // ----- Screens → Projector → the display: the app draws the projector, OpenLP hides its own -----
    const before = await status();
    result.notes.status_before = before;
    check('openlp_draws_before', before.in_charge === false || before);
    result.notes.menu_projector = await clickMenu(['Screens', 'Projector', 1]);
    let projector = null;
    check('projector_window', await waitFor(async () => { projector = windowWith('projector.html?claim=1'); return !!projector; }, 'projector window'));
    if (projector) {
      projector.on('pageerror', (e) => result.page_errors.push('projector: ' + String(e)));
      check('projector_in_charge', await waitFor(async () => (await status()).in_charge === true, 'in charge'));
      check('projector_draws', await waitFor(async () => {
        const frame = projector.frame({ url: /projector-display\.html/ });
        return !!frame && await frame.evaluate(() => !!document.querySelector('.slides section'));
      }, 'drawn'));
      const fills = await app.evaluate(({ BrowserWindow, screen }) => {
        const w = BrowserWindow.getAllWindows().find((b) => b.webContents.getURL().includes('projector.html'));
        const d = screen.getPrimaryDisplay().bounds;
        const b = w.getBounds();
        return { frameless: !w.isMenuBarVisible(), onTop: w.isAlwaysOnTop(), bounds: b, display: d };
      });
      result.notes.projector_window = fills;
      // (a bare X server with no window manager, as in this test, leaves every window 1 pixel short)
      check('projector_covers_display', fills.onTop && fills.frameless && fills.bounds.x === fills.display.x && fills.bounds.y === fills.display.y
        && fills.bounds.width >= fills.display.width - 1 && fills.bounds.height >= fills.display.height - 1 || fills);
      await projector.screenshot({ path: path.join(shotDir, 'desktop-projector.png') });
    }

    // ----- Screens → Stage screen on the same display: the projector moves off it (one window per display) -----
    result.notes.menu_stage = await clickMenu(['Screens', 'Stage screen', 1]);
    let stage = null;
    check('stage_window', await waitFor(async () => { stage = windowWith('confidence.html'); return !!stage; }, 'stage window'));
    check('projector_closed_for_stage', await waitFor(async () => !windowWith('projector.html'), 'projector closed'));
    check('openlp_takes_projector_back', await waitFor(async () => (await status()).in_charge === false, 'back', 8000));
    if (stage) {
      await stage.waitForLoadState();
      await stage.waitForTimeout(1500);
      await stage.screenshot({ path: path.join(shotDir, 'desktop-stage.png') });
    }
    await clickMenu(['Screens', 'Turn projector and stage screen off']);
    check('all_off', await waitFor(async () => !windowWith('confidence.html') && !windowWith('projector.html'), 'off'));

    // ----- zoom remembered; settings written to disk -----
    await clickMenu(['View', 'Bigger']);
    await new Promise((r) => setTimeout(r, 600));
    const saved = JSON.parse(fs.readFileSync(path.join(userData, 'settings.json'), 'utf8'));
    result.notes.saved = saved;
    check('settings_saved', String(saved.port) === String(port) && saved.zoom === 1.1 && saved.projectorDisplay === null && !!saved.liveBounds || saved);
  } catch (e) {
    result.error = String(e && e.stack || e);
  }
  fs.writeFileSync(outFile, JSON.stringify(result, null, 2));
  await app.close().catch(() => {});
  feed.close();
  process.exit(result.error ? 1 : 0);
})();
