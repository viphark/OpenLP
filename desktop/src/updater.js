// Automatic updates: the app looks for a newer version on the project's GitHub releases, downloads it in the
// background, and puts it in place when the app restarts (now, if the operator says so, or the next time it quits).
// Nothing is replaced while the app is running a service.
//
// A release is tagged "allive-v<version>" and carries the files the build makes:
//   Abundant-Life-Live-<version>-mac-x64.zip, Abundant-Life-Live-<version>-mac-arm64.zip,
//   Abundant-Life-Live-Setup-<version>.exe
'use strict';

const { app, net } = require('electron');
const { spawn, execFileSync } = require('child_process');
const crypto = require('crypto');
const fs = require('fs');
const path = require('path');
const { Readable } = require('stream');
const { pipeline } = require('stream/promises');

const REPO = 'viphark/openlp';
const TAG_PREFIX = 'allive-v';
const FIRST_CHECK_MS = 30 * 1000;
const EVERY_MS = 4 * 60 * 60 * 1000;

const state = { status: 'idle', current: app.getVersion(), latest: null, error: null, file: null, notes: '', installOnQuit: false };
let timer = null;
let onReady = () => {};
const listeners = [];

const feedUrl = () => process.env.AL_UPDATE_FEED || `https://api.github.com/repos/${REPO}/releases?per_page=30`;
const workDir = () => path.join(app.getPath('userData'), 'update');

function set(changes) {
  Object.assign(state, changes);
  for (const fn of listeners) { try { fn(state); } catch (e) { /* a listener's problem */ } }
}

// ----- versions ---------------------------------------------------------------------------------------------------

function parse(v) {
  const m = /^(\d+)\.(\d+)\.(\d+)$/.exec(String(v || '').trim());
  return m ? m.slice(1).map(Number) : null;
}
function newer(a, b) {  // a newer than b
  const x = parse(a); const y = parse(b);
  if (!x || !y) return false;
  for (let i = 0; i < 3; i++) if (x[i] !== y[i]) return x[i] > y[i];
  return false;
}

function assetFor(release, version) {
  const names = process.platform === 'darwin' ? [`Abundant-Life-Live-${version}-mac-${process.arch}.zip`]
    : process.platform === 'win32' ? [`Abundant-Life-Live-Setup-${version}.exe`]
      : [`Abundant-Life-Live-${version}-linux-${process.arch}.zip`];  // downloaded but not put in place by itself
  return (release.assets || []).find((a) => names.includes(a.name)) || null;
}

// The newest proper release of this app (not a draft or a test release), and its file for this computer.
function pickRelease(releases) {
  let best = null;
  for (const r of releases || []) {
    if (!r || r.draft || r.prerelease || !String(r.tag_name || '').startsWith(TAG_PREFIX)) continue;
    const version = r.tag_name.slice(TAG_PREFIX.length);
    if (!parse(version)) continue;
    if (!best || newer(version, best.version)) best = { version, release: r };
  }
  if (!best) return null;
  return { version: best.version, asset: assetFor(best.release, best.version), notes: best.release.body || '', page: best.release.html_url };
}

// ----- download ---------------------------------------------------------------------------------------------------

async function download(asset, version) {
  fs.rmSync(workDir(), { recursive: true, force: true });
  fs.mkdirSync(workDir(), { recursive: true });
  const file = path.join(workDir(), asset.name);
  const response = await net.fetch(asset.browser_download_url, { headers: { Accept: 'application/octet-stream' }, cache: 'no-store' });
  if (!response.ok) throw new Error(`download failed (${response.status})`);
  await pipeline(Readable.fromWeb(response.body), fs.createWriteStream(file));
  const size = fs.statSync(file).size;
  if (asset.size && size !== asset.size) throw new Error(`download incomplete (${size} of ${asset.size} bytes)`);
  if (asset.digest && String(asset.digest).startsWith('sha256:')) {
    const hash = crypto.createHash('sha256');
    await pipeline(fs.createReadStream(file), hash);
    if ('sha256:' + hash.digest('hex') !== asset.digest) throw new Error('download damaged (checksum does not match)');
  }
  if (process.platform === 'darwin') {
    const unpacked = path.join(workDir(), 'app');
    execFileSync('/usr/bin/ditto', ['-x', '-k', file, unpacked]);
    const bundle = fs.readdirSync(unpacked).find((n) => n.endsWith('.app'));
    if (!bundle || !fs.existsSync(path.join(unpacked, bundle, 'Contents', 'MacOS'))) throw new Error('the download holds no app');
    return path.join(unpacked, bundle);
  }
  return file;
}

// ----- check ------------------------------------------------------------------------------------------------------

async function check({ manual = false } = {}) {
  if (['checking', 'downloading'].includes(state.status)) return state;
  if (state.status === 'ready') return state;
  set({ status: 'checking', error: null });
  try {
    const response = await net.fetch(feedUrl(), {
      headers: { Accept: 'application/vnd.github+json', 'User-Agent': 'AbundantLifeLive-updater' },
      cache: 'no-store', signal: AbortSignal.timeout(20000),
    });
    if (!response.ok) throw new Error(response.status === 404 ? 'no update page found' : `update check failed (${response.status})`);
    const found = pickRelease(await response.json());
    if (!found || !newer(found.version, state.current)) { set({ status: 'up-to-date', latest: found && found.version }); return state; }
    set({ latest: found.version, notes: found.notes, page: found.page });
    if (!found.asset) { set({ status: 'no-file' }); return state; }  // no file for this kind of computer
    set({ status: 'downloading' });
    const file = await download(found.asset, found.version);
    set({ status: 'ready', file });
    onReady(state, { manual });
  } catch (e) {
    set({ status: 'failed', error: String(e && e.message || e) });
    console.error('Update:', state.error);
  }
  return state;
}

function start(options = {}) {
  onReady = options.onReady || onReady;
  if (state.status === 'idle') fs.rmSync(workDir(), { recursive: true, force: true });  // what's left of the last update
  clearTimeout(timer);
  const loop = async () => { await check(); timer = setTimeout(loop, EVERY_MS); };
  timer = setTimeout(loop, options.firstCheckMs != null ? options.firstCheckMs : FIRST_CHECK_MS);
}
function stop() { clearTimeout(timer); timer = null; }

// ----- install ----------------------------------------------------------------------------------------------------

function macAppPath() {
  // …/Abundant Life Live.app/Contents/MacOS/Abundant Life Live
  const bundle = path.resolve(process.execPath, '..', '..', '..');
  return bundle.endsWith('.app') ? bundle : null;
}

// Can this computer put the update in place by itself? (The app's folder must be writable.)
function canInstall() {
  if (state.status !== 'ready') return false;
  if (process.platform === 'win32') return true;
  if (process.platform !== 'darwin') return false;
  const bundle = macAppPath();
  if (!bundle) return false;
  try { fs.accessSync(path.dirname(bundle), fs.constants.W_OK); fs.accessSync(bundle, fs.constants.W_OK); return true; } catch (e) { return false; }
}

// Starts the helper that waits for this app to close, then puts the new version in place (and opens it again
// when relaunch is true). The caller quits the app straight after.
function install({ relaunch }) {
  if (!canInstall()) return false;
  if (process.platform === 'darwin') {
    const script = path.join(workDir(), 'swap.sh');
    fs.copyFileSync(path.join(__dirname, 'swap.sh'), script);
    spawn('/bin/bash', [script, String(process.pid), macAppPath(), state.file, relaunch ? '1' : '0'],
      { detached: true, stdio: 'ignore' }).unref();
    return true;
  }
  // Windows: the installer, silent, into the same folder as before; --force-run opens the app again afterwards
  const args = ['/S', '--updated'];
  if (relaunch) args.push('--force-run');
  spawn(state.file, args, { detached: true, stdio: 'ignore' }).unref();
  return true;
}

module.exports = { state, check, start, stop, canInstall, install, newer, pickRelease, onChange: (fn) => listeners.push(fn), REPO, TAG_PREFIX };
