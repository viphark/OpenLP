// The desktop app (desktop/) being opened again while it is still starting: the Mac sends "activate" as the app
// launches, and a second double-click sends "second-instance". Then the projector, stage and MC screens are turned on
// and off from the Screens menu: each on its own, and on a Mac the app must keep its Dock icon and menu bar. Needs no OpenLP (a small stand-in answers for it).
// node e2e_desktop_start.js      (on Linux without a screen: xvfb-run -a node e2e_desktop_start.js)
const { spawn } = require('child_process');
const fs = require('fs');
const http = require('http');
const os = require('os');
const path = require('path');

const desktop = path.resolve(__dirname, '..', 'desktop');
const folder = fs.mkdtempSync(path.join(os.tmpdir(), 'allive-start-'));

// loaded into the app before its own code
const early = `
const { app, BrowserWindow, Menu, screen } = require('electron');
const say = (what) => process.stdout.write('TEST ' + JSON.stringify(what) + '\\n');
process.on('uncaughtException', (e) => { say({ error: String(e.message || e) }); app.exit(1); });
const mac = process.platform === 'darwin';
const wait = (ms) => new Promise((r) => setTimeout(r, ms));
const find = (part) => BrowserWindow.getAllWindows().find((w) => w.webContents.getURL().includes(part));
const showing = () => ({ projector: !!find('projector.html') && find('projector.html').isVisible(),
  stage: !!find('confidence.html') && find('confidence.html').isVisible(),
  mc: !!find('mc.html') && find('mc.html').isVisible() });
// the real menu, as the operator uses it: Screens > Projector, Stage screen or MC screen > the nth choice (0 is Off)
const inMenu = (items, label) => items.find((i) => i.label.replace('&', '') === label);
const screensMenu = () => inMenu(Menu.getApplicationMenu().items, 'Screens').submenu.items;
const choose = (which, n) => inMenu(screensMenu(), which).submenu.items.filter((i) => i.type !== 'separator')[n].click();
async function screens() {
  // three more displays, made up: the projector, the stage monitor and the MC's
  const real = screen.getAllDisplays()[0];
  screen.getAllDisplays = () => [real, { ...real, id: 9001, label: 'P' }, { ...real, id: 9002, label: 'S' }, { ...real, id: 9003, label: 'M' }];
  screen.emit('display-added', {}, {});  // the app builds its Screens menu again
  const dock_before = mac ? app.dock.isVisible() : null;
  choose('Projector', 2);
  choose('Stage screen', 3);
  choose('MC screen', 4);
  await wait(2500);
  say({ all_on: showing(), dock_before, dock_with_screens: mac ? app.dock.isVisible() : null });
  choose('Stage screen', 0);
  await wait(700);
  say({ stage_off: showing() });
  choose('Stage screen', 3);
  await wait(1500);
  choose('Projector', 0);
  await wait(700);
  say({ projector_off: showing() });
  choose('Projector', 2);
  await wait(1500);
  choose('MC screen', 0);
  await wait(700);
  say({ mc_off: showing() });
  choose('MC screen', 4);
  await wait(1500);
  inMenu(screensMenu(), 'Turn projector, stage and MC screens off').click();
  await wait(700);
  say({ all_off: showing(), live_still_open: BrowserWindow.getAllWindows().length === 1 });
  if (mac) {  // for comparison only: what the same call does to the Dock icon without skipTransformProcessType
    BrowserWindow.getAllWindows()[0].setVisibleOnAllWorkspaces(true, { visibleOnFullScreen: true });
    await wait(1500);
    say({ dock_without_skip: app.dock.isVisible() });
  }
}
const openedAgain = () => { app.emit('activate', {}, false); app.emit('second-instance', {}, [], ''); };
process.nextTick(() => setImmediate(() => { say({ before_ready: !app.isReady() }); openedAgain(); }));
app.whenReady().then(() => setTimeout(openedAgain, 300));  // while the app waits for OpenLP's first answer
setTimeout(() => {
  const urls = () => BrowserWindow.getAllWindows().map((w) => w.webContents.getURL());
  const started = urls();
  openedAgain();  // once started, it still brings the window forward (and never makes a second one)
  say({ started, later: urls().length, focusable: BrowserWindow.getAllWindows().every((w) => w.isVisible()) });
  screens().then(() => app.exit(0), (e) => { say({ error: String(e.message || e) }); app.exit(1); });
}, 6000);
`;

(async () => {
  const server = http.createServer((req, res) => {
    setTimeout(() => { res.setHeader('Content-Type', 'text/html'); res.end('<h1>Live</h1>'); }, req.url.startsWith('/api/v2/core/system') ? 900 : 0);
  });
  await new Promise((r) => server.listen(0, '127.0.0.1', r));
  const userData = path.join(folder, 'user-data');
  const openlpData = path.join(folder, 'openlp-data');
  fs.mkdirSync(userData);
  fs.mkdirSync(openlpData);
  fs.writeFileSync(path.join(userData, 'settings.json'),
    JSON.stringify({ host: '127.0.0.1', port: server.address().port, startOpenLP: false, autoUpdate: false }));
  fs.writeFileSync(path.join(folder, 'early.js'), early);
  const electron = path.join(desktop, 'node_modules', 'electron', 'dist', process.platform === 'darwin' ? 'Electron.app/Contents/MacOS/Electron' : 'electron');
  const child = spawn(electron, ['--no-sandbox', '-r', path.join(folder, 'early.js'), desktop],
    { env: { ...process.env, AL_USER_DATA: userData, AL_OPENLP_DATA: openlpData } });
  let output = '';
  child.stdout.on('data', (d) => { output += d; });
  const killer = setTimeout(() => child.kill('SIGKILL'), 60000);
  await new Promise((r) => child.on('close', r));
  clearTimeout(killer);
  server.close();
  fs.rmSync(folder, { recursive: true, force: true });

  const said = Object.assign({}, ...output.split('\n').filter((l) => l.startsWith('TEST ')).map((l) => JSON.parse(l.slice(5))));
  const is = (seen, projector, stage, mc) => !!seen && seen.projector === projector && seen.stage === stage && seen.mc === mc;
  const checks = {
    asked_before_ready: said.before_ready === true,
    no_error: !said.error && !!said.started,
    one_live_window: !!said.started && said.started.length === 1 && said.later === 1,
    shows_live_not_waiting: !!said.started && /\/stage\/abundant-life\/$/.test(said.started[0] || ''),
    window_visible: said.focusable === true,
    all_screens_on: is(said.all_on, true, true, true),
    stage_off_alone: is(said.stage_off, true, false, true),
    projector_off_alone: is(said.projector_off, false, true, true),
    mc_off_alone: is(said.mc_off, true, true, false),
    all_off_together: is(said.all_off, false, false, false) && said.live_still_open === true,
    mac_dock_icon_stays: process.platform !== 'darwin' || (said.dock_before === true && said.dock_with_screens === true),
  };
  console.log(JSON.stringify({ checks, said }, null, 2));
  process.exit(Object.values(checks).every(Boolean) ? 0 : 1);
})();
