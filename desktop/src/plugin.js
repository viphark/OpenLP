// The Sunday Prep plugin travels inside the app and is put into OpenLP by itself: installing a new version of the
// app updates the plugin too (OpenLP uses it from its next start).
'use strict';

const crypto = require('crypto');
const fs = require('fs');
const os = require('os');
const path = require('path');

const MARK = '.allive-bundle';

// OpenLP's own data folder (AppLocation.DataDir) and its community plugins folder inside it
function openlpDataFolder() {
  if (process.env.AL_OPENLP_DATA) return process.env.AL_OPENLP_DATA;  // tests
  const home = os.homedir();
  if (process.platform === 'darwin') return path.join(home, 'Library', 'Application Support', 'openlp', 'Data');
  if (process.platform === 'win32') return path.join(process.env.APPDATA || path.join(home, 'AppData', 'Roaming'), 'openlp', 'data');
  return path.join(process.env.XDG_DATA_HOME || path.join(home, '.local', 'share'), 'openlp');
}
const installedFolder = (dataFolder) => path.join(dataFolder || openlpDataFolder(), 'contrib', 'plugins', 'sunday_prep');

function bundledFolder(resourcesPath) {
  const candidates = [path.join(resourcesPath || process.resourcesPath || '', 'sunday_prep'), path.join(__dirname, '..', '..', 'sunday_prep')];
  return candidates.find((p) => fs.existsSync(path.join(p, 'sundayprepplugin.py'))) || null;
}

function files(folder, base = folder, out = []) {
  for (const name of fs.readdirSync(folder).sort()) {
    if (name === '__pycache__' || name.startsWith('.') || name.endsWith('.pyc')) continue;
    const full = path.join(folder, name);
    if (fs.statSync(full).isDirectory()) files(full, base, out);
    else out.push(path.relative(base, full));
  }
  return out;
}

function fingerprint(folder) {
  const hash = crypto.createHash('sha256');
  for (const rel of files(folder)) {
    hash.update(rel.split(path.sep).join('/'));
    hash.update(fs.readFileSync(path.join(folder, rel)));
  }
  return hash.digest('hex').slice(0, 16);
}

function version(folder) {
  try {
    const m = /__version__\s*=\s*'([^']+)'/.exec(fs.readFileSync(path.join(folder, 'sundayprepplugin.py'), 'utf8'));
    return m ? m[1] : null;
  } catch (e) { return null; }
}

// Copies the bundled plugin into OpenLP when it's missing or different. Returns what happened.
function install({ resourcesPath, dataFolder } = {}) {
  const source = bundledFolder(resourcesPath);
  if (!source) return { result: 'no-bundle' };
  if (!fs.existsSync(dataFolder || openlpDataFolder())) return { result: 'no-openlp-data' };  // OpenLP never run here yet
  const target = installedFolder(dataFolder);
  const wanted = fingerprint(source);
  let have = null;
  try { have = fs.readFileSync(path.join(target, MARK), 'utf8').trim(); } catch (e) { have = null; }
  if (have === wanted) return { result: 'current', version: version(target) };
  const fresh = !fs.existsSync(target);
  const staging = target + '.installing';
  fs.rmSync(staging, { recursive: true, force: true });
  fs.mkdirSync(staging, { recursive: true });
  for (const rel of files(source)) {
    fs.mkdirSync(path.dirname(path.join(staging, rel)), { recursive: true });
    fs.copyFileSync(path.join(source, rel), path.join(staging, rel));
  }
  fs.writeFileSync(path.join(staging, MARK), wanted + '\n');
  const old = target + '.previous';
  fs.rmSync(old, { recursive: true, force: true });
  if (fs.existsSync(target)) fs.renameSync(target, old);
  fs.renameSync(staging, target);
  fs.rmSync(old, { recursive: true, force: true });
  return { result: fresh ? 'installed' : 'updated', version: version(target) };
}

module.exports = { install, openlpDataFolder, installedFolder, bundledFolder, fingerprint };
