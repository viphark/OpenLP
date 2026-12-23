// Abundant Life Live, the desktop app.
//
// Stage 1: the Live control screen in a window of its own (no browser), talking to OpenLP on this computer.
// Stage 2: the app also draws the projector and the stage (confidence) screen, full screen on the displays the
//          operator picks. OpenLP keeps the service and decides what is live; while the app's projector window is
//          running, OpenLP hides its own projector, and takes it back by itself if the app closes or stops.
'use strict';

const { app, BrowserWindow, Menu, dialog, ipcMain, net, screen, shell } = require('electron');
const path = require('path');
const settings = require('./store');
const openlp = require('./openlp');
const plugin = require('./plugin');
const updater = require('./updater');

const TITLE = 'Abundant Life Live';
const ICON = path.join(__dirname, 'icon.png');
const PRELOAD = path.join(__dirname, 'preload.js');
const OUTPUT_PRELOAD = path.join(__dirname, 'output-preload.js');
const PAGE = { live: '', projector: 'projector.html?claim=1', confidence: 'confidence.html' };
const CHECK_MS = 2000;
const HELLO_MS = 4000;

// the projector plays videos and sound without anyone clicking first, and keeps going in the background
app.commandLine.appendSwitch('autoplay-policy', 'no-user-gesture-required');
app.commandLine.appendSwitch('disable-background-timer-throttling');
app.commandLine.appendSwitch('disable-renderer-backgrounding');
if (process.env.AL_USER_DATA) app.setPath('userData', process.env.AL_USER_DATA);  // tests

const windows = { live: null, projector: null, confidence: null };
let connected = false;
let checkTimer = null;
let startedOpenLP = false;
let pluginResult = { result: 'not-checked' };
let helloTimer = null;
let frontOnConnect = true;  // OpenLP takes the front while it starts: take it back once, when it is ready

const base = () => `http://${settings.get('host')}:${settings.get('port')}`;
const pageUrl = (which) => `${base()}/stage/abundant-life/${PAGE[which]}`;
const isLocal = (url) => { try { return new URL(url).origin === base(); } catch (e) { return false; } };

// ----- OpenLP: is it there? ---------------------------------------------------------------------------------------

async function openlpAnswers() {
  try {
    const response = await net.fetch(`${base()}/api/v2/core/system`, { cache: 'no-store', signal: AbortSignal.timeout(1500) });
    return response.ok;
  } catch (e) {
    return false;
  }
}

async function check() {
  clearTimeout(checkTimer);
  if (pluginResult.result === 'no-openlp-data') {
    // OpenLP's first start makes its data folder: put Sunday Prep in as soon as it's there
    try { pluginResult = plugin.install(); } catch (e) { pluginResult = { result: 'failed' }; }
    if (pluginResult.result === 'installed') {
      dialog.showMessageBox({ type: 'info', buttons: ['OK'], message: 'Sunday Prep is installed',
        detail: 'Quit OpenLP and open it again once, and Abundant Life Live will carry on by itself.' });
    }
  }
  const ok = await openlpAnswers();
  if (ok !== connected) {
    connected = ok;
    if (ok) onConnected(); else onLost();
  }
  if (!ok) sendWaiting();
  checkTimer = setTimeout(check, CHECK_MS);
}

// ----- OpenLP behind the app: its own window hidden while the app runs (it comes back if the app stops) --------

async function tellOpenLP(body) {
  try {
    await net.fetch(`${base()}/api/sunday-prep/desktop/hello`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
      cache: 'no-store', signal: AbortSignal.timeout(1500),
    });
    return true;
  } catch (e) { return false; }
}
function hello() {
  clearTimeout(helloTimer);
  helloTimer = setTimeout(hello, HELLO_MS);
  return connected ? tellOpenLP({ hide_openlp: settings.get('hideOpenLP') !== false, version: app.getVersion() }) : Promise.resolve(false);
}
// The Mac shows the menus of the program at the front, which can be OpenLP even with its window hidden
function comeToFront() {
  if (process.platform === 'darwin') app.focus({ steal: true });
  if (windows.live && !windows.live.isDestroyed()) windows.live.focus();
}
function showOpenLP() {
  settings.set('hideOpenLP', false);
  tellOpenLP({ show_openlp: true });
  buildMenu();
}
function toggleHideOpenLP(item) {
  settings.set('hideOpenLP', item.checked);
  if (item.checked) hello(); else tellOpenLP({ show_openlp: true });
}

function onConnected() {
  const front = frontOnConnect;
  frontOnConnect = false;
  hello().then(() => { if (front) comeToFront(); });
  if (windows.live) windows.live.loadURL(pageUrl('live'));
  for (const which of ['projector', 'confidence']) {
    if (windows[which]) windows[which].loadURL(pageUrl(which));
  }
  buildMenu();
}

function onLost() {
  // the Live window shows the waiting screen; the projector and stage screen keep their last picture (their pages
  // keep asking and pick up again when OpenLP is back)
  if (windows.live) windows.live.loadFile(path.join(__dirname, 'waiting.html'));
  buildMenu();
}

function sendWaiting() {
  const win = windows.live;
  if (!win || win.isDestroyed()) return;
  win.webContents.send('waiting', { address: base(), startedOpenLP, canStart: openlp.canStart(settings.get('openlpPath')), plugin: pluginResult.result });
}

// ----- windows ----------------------------------------------------------------------------------------------------

function keepLinksOutside(win) {
  win.webContents.setWindowOpenHandler(({ url }) => {
    if (/^https?:/.test(url)) shell.openExternal(url);
    return { action: 'deny' };
  });
  win.webContents.on('will-navigate', (event, url) => {
    if (url.startsWith('file:') || isLocal(url)) return;
    event.preventDefault();
    if (/^https?:/.test(url)) shell.openExternal(url);
  });
}

function onScreen(bounds) {
  return bounds && screen.getAllDisplays().some((d) => {
    const a = d.workArea;
    return bounds.x < a.x + a.width - 40 && bounds.x + bounds.width > a.x + 40 && bounds.y >= a.y - 20 && bounds.y < a.y + a.height - 40;
  });
}

function openLive() {
  if (windows.live && !windows.live.isDestroyed()) {
    if (windows.live.isMinimized()) windows.live.restore();
    windows.live.show();
    comeToFront();
    return windows.live;
  }
  const saved = settings.get('liveBounds');
  const area = screen.getPrimaryDisplay().workArea;
  const bounds = onScreen(saved) ? saved : {
    width: Math.min(1440, area.width - 80), height: Math.min(900, area.height - 80),
  };
  const win = new BrowserWindow({
    ...bounds, minWidth: 640, minHeight: 480, title: TITLE, icon: ICON, backgroundColor: '#111111', show: false,
    webPreferences: { preload: PRELOAD, contextIsolation: true, sandbox: true, backgroundThrottling: false },
  });
  windows.live = win;
  keepLinksOutside(win);
  win.once('ready-to-show', () => { if (settings.get('liveMaximized')) win.maximize(); win.show(); comeToFront(); });
  const save = () => {
    if (win.isDestroyed()) return;
    settings.set('liveMaximized', win.isMaximized());
    if (!win.isMaximized() && !win.isMinimized() && !win.isFullScreen()) settings.set('liveBounds', win.getBounds());
  };
  win.on('resize', save);
  win.on('move', save);
  win.webContents.on('did-fail-load', (event, code, description, url, isMain) => {
    if (isMain && code !== -3 && !url.startsWith('file:')) { connected = false; onLost(); }
  });
  win.webContents.setZoomFactor(settings.get('zoom'));
  win.on('closed', () => { windows.live = null; });
  if (connected) win.loadURL(pageUrl('live'));
  else win.loadFile(path.join(__dirname, 'waiting.html'));
  return win;
}

function displayFor(which) {
  const id = settings.get(which + 'Display');
  if (id == null) return null;
  return screen.getAllDisplays().find((d) => String(d.id) === String(id)) || null;
}

// The projector and the stage screen: no frame, full screen on their display, black behind, no cursor.
function openOutput(which) {
  const display = displayFor(which);
  const old = windows[which];
  if (!display) { if (old && !old.isDestroyed()) old.close(); return null; }
  if (old && !old.isDestroyed()) {
    old.setBounds(display.bounds);
    return old;
  }
  const win = new BrowserWindow({
    ...display.bounds, frame: false, show: false, backgroundColor: '#000000', title: which === 'projector' ? 'Projector' : 'Stage screen',
    icon: ICON, skipTaskbar: true, fullscreenable: true, hasShadow: false, resizable: false, movable: false,
    enableLargerThanScreen: true, autoHideMenuBar: true,
    webPreferences: { ...(which === 'confidence' ? { preload: OUTPUT_PRELOAD } : {}), contextIsolation: true, sandbox: true, backgroundThrottling: false },
  });
  windows[which] = win;
  keepLinksOutside(win);
  win.setAlwaysOnTop(true, which === 'projector' ? 'screen-saver' : 'floating');
  // skipTransformProcessType: without it Electron turns the whole app into a background helper on the Mac, with no
  // menu bar, no Dock icon and no line in Force Quit (so no Screens menu to turn this window off again)
  win.setVisibleOnAllWorkspaces(true, { visibleOnFullScreen: true, skipTransformProcessType: true });
  win.webContents.on('context-menu', () => Menu.buildFromTemplate([
    ...otherPlaces(which).map((d) => ({ label: `Move to ${d.name}`, click: () => pickDisplay(which, d.id) })),
    { type: 'separator' },
    { label: which === 'projector' ? 'Turn projector off here' : 'Close stage screen', click: () => chooseDisplay(which, null) },
  ]).popup({ window: win }));
  if (which === 'confidence') win.webContents.on('before-input-event', (event, input) => {
    if (input.type === 'keyDown' && input.key === 'Escape') { event.preventDefault(); chooseDisplay(which, null); }
  });
  win.once('ready-to-show', () => {
    win.showInactive();  // don't take the keyboard from the operator
    if (process.platform !== 'darwin') win.setFullScreen(true);  // the Mac: exact bounds, no extra Space
  });
  win.webContents.on('did-fail-load', (event, code, description, url, isMain) => {
    if (isMain && code !== -3) setTimeout(() => { if (!win.isDestroyed()) win.loadURL(pageUrl(which)); }, CHECK_MS);
  });
  win.webContents.on('render-process-gone', () => setTimeout(() => { if (!win.isDestroyed()) win.reload(); }, 500));
  win.on('closed', () => { windows[which] = null; });
  win.loadURL(connected ? pageUrl(which) : `data:text/html,<body style="background:#000"></body>`);
  return win;
}

function chooseDisplay(which, id) {
  if (id != null && which === 'projector' && String(id) === String(settings.get('confidenceDisplay'))) settings.set('confidenceDisplay', null);
  if (id != null && which === 'confidence' && String(id) === String(settings.get('projectorDisplay'))) settings.set('projectorDisplay', null);
  settings.set(which + 'Display', id);
  openOutput('projector');
  openOutput('confidence');
  buildMenu();
}

function displayName(d, i) {
  const primary = d.id === screen.getPrimaryDisplay().id;
  const label = d.label && !/^(Built-in|Unknown)/i.test(d.label) ? d.label : `Display ${i + 1}`;
  return `${label} — ${d.size.width}×${d.size.height}${primary ? ' (this screen)' : ''}`;
}

// chosen by hand: ask first if it would cover the Live screen
function pickDisplay(which, id) {
  if (id === screen.getPrimaryDisplay().id && screen.getAllDisplays().length > 1) {
    const answer = dialog.showMessageBoxSync(windows.live || undefined, {
      type: 'question', buttons: ['Cancel', 'Use this screen'], defaultId: 0, cancelId: 0,
      message: `Show the ${which === 'projector' ? 'projector' : 'stage screen'} on this screen?`,
      detail: 'It will cover the Live screen. Turn it off again from the Screens menu (or press ' +
        (process.platform === 'darwin' ? '⌘' : 'Ctrl+') + 'Shift+P).',
    });
    if (answer !== 1) { buildMenu(); return; }
  }
  chooseDisplay(which, id);
}

// where this window could go: every screen but its own and the one the other output is on
function otherPlaces(which) {
  const other = settings.get((which === 'projector' ? 'confidence' : 'projector') + 'Display');
  return screen.getAllDisplays().map((d, i) => ({ id: d.id, name: displayName(d, i) }))
    .filter((d) => String(d.id) !== String(settings.get(which + 'Display')) && String(d.id) !== String(other));
}

function screensChanged() {
  // a projector unplugged: its window closes; plugged back in: it comes back on its own
  openOutput('projector');
  openOutput('confidence');
  buildMenu();
}

// ----- menus ------------------------------------------------------------------------------------------------------

function zoom(step) {
  const z = step === null ? 1 : Math.max(0.5, Math.min(2, Math.round((settings.get('zoom') + step) * 10) / 10));
  settings.set('zoom', z);
  if (windows.live) windows.live.webContents.setZoomFactor(z);
}

function outputMenu(which, label) {
  const displays = screen.getAllDisplays();
  const current = settings.get(which + 'Display');
  return {
    label,
    submenu: [
      { label: 'Off', type: 'radio', checked: current == null || !displayFor(which), click: () => chooseDisplay(which, null) },
      { type: 'separator' },
      ...displays.map((d, i) => ({
        label: displayName(d, i), type: 'radio', checked: String(current) === String(d.id) && !!displayFor(which),
        click: () => pickDisplay(which, d.id),
      })),
    ],
  };
}

function buildMenu() {
  const mac = process.platform === 'darwin';
  const template = [
    ...(mac ? [{ label: app.name, submenu: [{ role: 'about' }, ...updateMenuItems(), { type: 'separator' }, { role: 'hide' }, { role: 'hideOthers' }, { role: 'unhide' }, { type: 'separator' }, { role: 'quit' }] }] : []),
    {
      label: mac ? 'File' : '&File',
      submenu: [
        { label: 'Live screen', accelerator: 'CmdOrCtrl+1', click: openLive },
        { label: 'Open in web browser', click: () => shell.openExternal(pageUrl('live')) },
        { type: 'separator' },
        { label: 'OpenLP address and start-up…', accelerator: 'CmdOrCtrl+,', click: openSettings },
        { label: 'Start OpenLP', enabled: !connected && openlp.canStart(settings.get('openlpPath')), click: startOpenLP },
        { label: 'Show OpenLP window', enabled: connected, click: showOpenLP },
        { label: 'Keep OpenLP hidden behind this app', type: 'checkbox', checked: settings.get('hideOpenLP') !== false, click: toggleHideOpenLP },
        ...(mac ? [] : [{ type: 'separator' }, { role: 'quit' }]),
      ],
    },
    { label: mac ? 'Edit' : '&Edit', submenu: [{ role: 'undo' }, { role: 'redo' }, { type: 'separator' }, { role: 'cut' }, { role: 'copy' }, { role: 'paste' }, { role: 'selectAll' }] },
    {
      label: mac ? 'View' : '&View',
      submenu: [
        { label: 'Reload', accelerator: 'CmdOrCtrl+R', click: () => { if (windows.live) windows.live.reload(); } },
        { type: 'separator' },
        { label: 'Bigger', accelerator: 'CmdOrCtrl+=', click: () => zoom(0.1) },
        { label: 'Smaller', accelerator: 'CmdOrCtrl+-', click: () => zoom(-0.1) },
        { label: 'Actual size', accelerator: 'CmdOrCtrl+0', click: () => zoom(null) },
        { type: 'separator' },
        { role: 'togglefullscreen' },
        { label: 'Developer tools', accelerator: mac ? 'Alt+Cmd+I' : 'Ctrl+Shift+I', click: () => { const w = BrowserWindow.getFocusedWindow(); if (w) w.webContents.toggleDevTools(); } },
      ],
    },
    {
      label: mac ? 'Screens' : '&Screens',
      submenu: [
        outputMenu('projector', 'Projector'),
        outputMenu('confidence', 'Stage screen'),
        { type: 'separator' },
        { label: 'Turn projector and stage screen off', accelerator: 'CmdOrCtrl+Shift+P', click: () => { chooseDisplay('projector', null); chooseDisplay('confidence', null); } },
      ],
    },
    { role: 'windowMenu' },
    ...(mac ? [] : [{ label: '&Help', submenu: [...updateMenuItems(), { type: 'separator' }, { label: `Version ${app.getVersion()}`, enabled: false }] }]),
  ];
  Menu.setApplicationMenu(Menu.buildFromTemplate(template));
}

// ----- settings window, starting OpenLP ---------------------------------------------------------------------------

let settingsWindow = null;
function openSettings() {
  if (settingsWindow && !settingsWindow.isDestroyed()) { settingsWindow.focus(); return; }
  settingsWindow = new BrowserWindow({
    width: 520, height: 430, resizable: false, minimizable: false, title: 'OpenLP address', icon: ICON,
    parent: windows.live || undefined, backgroundColor: '#1b1b1b', autoHideMenuBar: true,
    webPreferences: { preload: PRELOAD, contextIsolation: true, sandbox: true },
  });
  settingsWindow.loadFile(path.join(__dirname, 'settings.html'));
  settingsWindow.on('closed', () => { settingsWindow = null; });
}

function startOpenLP() {
  startedOpenLP = openlp.start(settings.get('openlpPath'));
  frontOnConnect = true;
  sendWaiting();
  return startedOpenLP;
}

// only the app's own pages (file:) may use these; pages from OpenLP's web server never get the bridge anyway
const handle = (name, work) => ipcMain.handle(name, (event, ...args) => {
  const url = event.senderFrame ? event.senderFrame.url : '';
  if (!url.startsWith('file:')) throw new Error('not allowed');
  return work(event, ...args);
});

handle('settings:get', () => ({ ...settings.all(), defaultOpenLP: openlp.defaultPath() }));
handle('settings:save', (event, values) => {
  const before = base();
  const port = parseInt(values.port, 10);
  if (port > 0 && port < 65536) settings.set('port', port);
  if (typeof values.host === 'string' && /^[\w.-]+$/.test(values.host.trim())) settings.set('host', values.host.trim());
  settings.set('startOpenLP', !!values.startOpenLP);
  settings.set('openlpPath', typeof values.openlpPath === 'string' ? values.openlpPath.trim() : '');
  if (base() !== before) { connected = false; check(); }
  buildMenu();
  return true;
});
handle('settings:pick-openlp', async () => {
  const result = await dialog.showOpenDialog(settingsWindow || undefined, {
    title: 'Where is OpenLP?', properties: ['openFile'],
    filters: process.platform === 'win32' ? [{ name: 'OpenLP', extensions: ['exe'] }] : [],
    defaultPath: process.platform === 'darwin' ? '/Applications' : undefined,
  });
  return result.canceled ? null : result.filePaths[0];
});
handle('waiting:retry', () => { check(); return true; });
handle('waiting:start-openlp', () => startOpenLP());
handle('waiting:settings', () => { openSettings(); return true; });
handle('app:info', () => ({ version: app.getVersion(), address: base(), plugin: pluginResult }));

// the bar on the stage screen (output-preload.js): only that window may ask, and only about itself
const fromStage = (name, work) => ipcMain.handle(name, (event, ...args) => {
  if (!windows.confidence || event.sender !== windows.confidence.webContents) throw new Error('not allowed');
  return work(...args);
});
fromStage('output:places', () => otherPlaces('confidence'));
fromStage('output:move', (id) => { if (otherPlaces('confidence').some((d) => d.id === id)) setImmediate(pickDisplay, 'confidence', id); });
fromStage('output:close', () => { setImmediate(chooseDisplay, 'confidence', null); });

// ----- updates ----------------------------------------------------------------------------------------------------

const quietUpdates = () => !!process.env.AL_UPDATE_QUIET;  // tests: no questions

async function updateReady(state, { manual }) {
  buildMenu();
  if (quietUpdates()) return;
  if (!updater.canInstall()) {
    const answer = await dialog.showMessageBox({ type: 'info', buttons: ['Show the download', 'Later'], defaultId: 0,
      message: `Abundant Life Live ${state.latest} has been downloaded`,
      detail: 'This computer won\'t let the app replace itself (it may not be in the Applications folder). Quit the app and drag the new one into Applications.' });
    if (answer.response === 0) shell.showItemInFolder(state.file);
    return;
  }
  const answer = await dialog.showMessageBox({ type: 'info', buttons: ['Restart now', 'When I quit'], defaultId: 1, cancelId: 1,
    message: `Abundant Life Live ${state.latest} is ready`,
    detail: (manual ? '' : 'It was downloaded in the background. ') + 'Restarting takes a few seconds and the projector goes back to OpenLP meanwhile, so wait until there\'s no service running.' +
      '\n\nIf you choose "When I quit", it is put in place the next time the app closes.' });
  if (answer.response === 0) restartToUpdate(); else { updater.state.installOnQuit = true; buildMenu(); }
}

let updating = false;
function restartToUpdate() {
  if (!updater.canInstall()) return;
  updating = 'relaunch';
  app.quit();
}

async function checkForUpdatesNow() {
  const before = updater.state.status;
  if (before === 'ready') return updateReady(updater.state, { manual: true });
  const state = await updater.check({ manual: true });
  if (state.status === 'ready' || quietUpdates()) return;  // updateReady asked already
  const messages = {
    'up-to-date': ['You have the newest version', `Abundant Life Live ${state.current}.`],
    'no-file': [`Version ${state.latest} is out`, 'There is no automatic update for this kind of computer: download it from the project page.'],
    failed: ['Couldn\'t check for updates', `${state.error}. Check the internet connection and try again.`],
  };
  const [message, detail] = messages[state.status] || ['Checking for updates…', ''];
  dialog.showMessageBox({ type: state.status === 'failed' ? 'warning' : 'info', buttons: ['OK'], message, detail });
}

function toggleAutoUpdate(item) {
  settings.set('autoUpdate', item.checked);
  if (item.checked) updater.start({ onReady: updateReady }); else updater.stop();
}

function updateMenuItems() {
  const s = updater.state;
  const label = s.status === 'ready' ? `Restart to update to ${s.latest}` : s.status === 'downloading' ? `Downloading ${s.latest}…` : 'Check for updates…';
  return [
    { label, enabled: s.status !== 'downloading' && s.status !== 'checking', click: () => (s.status === 'ready' ? updateReady(s, { manual: true }) : checkForUpdatesNow()) },
    { label: 'Update automatically', type: 'checkbox', checked: settings.get('autoUpdate') !== false, click: toggleAutoUpdate },
  ];
}

// ----- start ------------------------------------------------------------------------------------------------------

if (!app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.on('second-instance', openLive);
  app.whenReady().then(async () => {
    app.setName(TITLE);
    // the Mac's Dock wants a rounded icon with a margin, like every other Mac app
    if (process.platform === 'darwin' && app.dock) app.dock.setIcon(path.join(__dirname, 'icon-mac.png'));
    buildMenu();
    screen.on('display-added', screensChanged);
    screen.on('display-removed', screensChanged);
    screen.on('display-metrics-changed', screensChanged);
    try { pluginResult = plugin.install(); } catch (e) { pluginResult = { result: 'failed', error: String(e && e.message || e) }; console.error('Sunday Prep plugin not installed:', e); }
    connected = await openlpAnswers();
    if (connected && pluginResult.result === 'updated') {
      dialog.showMessageBox({ type: 'info', buttons: ['OK'], message: 'Sunday Prep was updated',
        detail: 'Quit OpenLP and open it again (or restart this app) to use the new version.' });
    }
    if (!connected && settings.get('startOpenLP')) startOpenLP();
    openLive();
    openOutput('projector');
    openOutput('confidence');
    buildMenu();
    check();
    updater.onChange(() => buildMenu());
    if (settings.get('autoUpdate') !== false) updater.start({ onReady: updateReady, firstCheckMs: process.env.AL_UPDATE_FEED ? 0 : undefined });
  });
  app.on('activate', openLive);
  app.on('window-all-closed', () => app.quit());
  let saidGoodbye = false;
  app.on('before-quit', (event) => {
    clearTimeout(checkTimer);
    clearTimeout(helloTimer);
    settings.flush();
    if (!saidGoodbye && connected) {
      // OpenLP's window comes back before the app goes
      event.preventDefault();
      saidGoodbye = true;
      tellOpenLP({ goodbye: true }).finally(() => app.quit());
      return;
    }
    // a downloaded update goes in once the app has closed (and the app opens again if the operator asked for it)
    if (updating || updater.state.installOnQuit) {
      const relaunch = updating === 'relaunch';
      updating = false;
      updater.state.installOnQuit = false;
      if (!updater.install({ relaunch }) && relaunch) app.relaunch();
    }
  });
}

global.alUpdater = updater;  // tests
module.exports = { windows };
