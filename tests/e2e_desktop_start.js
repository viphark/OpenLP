// The desktop app (desktop/) being opened again while it is still starting: the Mac sends "activate" as the app
// launches, and a second double-click sends "second-instance". Then the projector is turned on: on a Mac the app must
// keep its Dock icon and menu bar. Needs no OpenLP (a small stand-in answers for it).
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
const { app, BrowserWindow, Menu } = require('electron');
const say = (what) => process.stdout.write('TEST ' + JSON.stringify(what) + '\\n');
process.on('uncaughtException', (e) => { say({ error: String(e.message || e) }); app.exit(1); });
const openedAgain = () => { app.emit('activate', {}, false); app.emit('second-instance', {}, [], ''); };
process.nextTick(() => setImmediate(() => { say({ before_ready: !app.isReady() }); openedAgain(); }));
app.whenReady().then(() => setTimeout(openedAgain, 300));  // while the app waits for OpenLP's first answer
setTimeout(() => {
  const urls = () => BrowserWindow.getAllWindows().map((w) => w.webContents.getURL());
  const started = urls();
  openedAgain();  // once started, it still brings the window forward (and never makes a second one)
  say({ started, later: urls().length, focusable: BrowserWindow.getAllWindows().every((w) => w.isVisible()) });
  const mac = process.platform === 'darwin';
  const item = (items, label) => items.find((i) => i.label.replace('&', '') === label).submenu.items;
  const dockBefore = mac ? app.dock.isVisible() : null;
  item(item(Menu.getApplicationMenu().items, 'Screens'), 'Projector').filter((i) => i.type !== 'separator')[1].click();
  setTimeout(() => {
    const projector = BrowserWindow.getAllWindows().find((w) => w.webContents.getURL().includes('projector.html'));
    say({ projector: !!projector && projector.isVisible(), dock_before: dockBefore, dock_with_projector: mac ? app.dock.isVisible() : null });
    if (!mac || !projector) { app.exit(0); return; }
    // for comparison only: what the same call does to the Dock icon without skipTransformProcessType
    projector.setVisibleOnAllWorkspaces(true, { visibleOnFullScreen: true });
    setTimeout(() => { say({ dock_without_skip: app.dock.isVisible() }); app.exit(0); }, 1500);
  }, 2500);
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
  const killer = setTimeout(() => child.kill('SIGKILL'), 30000);
  await new Promise((r) => child.on('close', r));
  clearTimeout(killer);
  server.close();
  fs.rmSync(folder, { recursive: true, force: true });

  const said = Object.assign({}, ...output.split('\n').filter((l) => l.startsWith('TEST ')).map((l) => JSON.parse(l.slice(5))));
  const checks = {
    asked_before_ready: said.before_ready === true,
    no_error: !said.error && !!said.started,
    one_live_window: !!said.started && said.started.length === 1 && said.later === 1,
    shows_live_not_waiting: !!said.started && /\/stage\/abundant-life\/$/.test(said.started[0] || ''),
    window_visible: said.focusable === true,
    projector_opens: said.projector === true,
    mac_dock_icon_stays: process.platform !== 'darwin' || (said.dock_before === true && said.dock_with_projector === true),
  };
  console.log(JSON.stringify({ checks, said }, null, 2));
  process.exit(Object.values(checks).every(Boolean) ? 0 : 1);
})();
