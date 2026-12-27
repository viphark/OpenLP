// The app's own settings, kept as JSON in its user-data folder (one file per computer).
'use strict';

const { app } = require('electron');
const fs = require('fs');
const path = require('path');

const DEFAULTS = {
  host: 'localhost',
  port: 4316,             // OpenLP's remote / web server port (OpenLP: Settings → Remote)
  startOpenLP: true,      // start OpenLP when the app opens and OpenLP isn't running
  hideOpenLP: true,       // keep OpenLP's own window out of the way while the app runs (it comes back if the app stops)
  autoUpdate: true,       // look for a new version of the app now and then, and put it in place on restart
  openlpPath: '',         // empty: the usual place for this kind of computer
  zoom: 1,
  liveBounds: null,
  liveMaximized: false,
  projectorDisplay: null, // display id, or null for off
  confidenceDisplay: null,
  mcDisplay: null,
};

let values = null;
const file = () => path.join(app.getPath('userData'), 'settings.json');

function load() {
  if (values) return values;
  values = { ...DEFAULTS };
  try {
    const saved = JSON.parse(fs.readFileSync(file(), 'utf8'));
    for (const key of Object.keys(DEFAULTS)) if (key in saved) values[key] = saved[key];
  } catch (e) { /* first run, or a damaged file: start from the defaults */ }
  return values;
}

function writeNow() {
  try {
    fs.mkdirSync(path.dirname(file()), { recursive: true });
    const temp = file() + '.tmp';
    fs.writeFileSync(temp, JSON.stringify(values, null, 2));
    fs.renameSync(temp, file());
  } catch (e) { console.error('Settings not saved:', e); }
}

let pending = null;
function save() {
  clearTimeout(pending);
  pending = setTimeout(writeNow, 200);
}

module.exports = {
  get: (key) => load()[key],
  set: (key, value) => { load()[key] = value; save(); },
  all: () => ({ ...load() }),
  flush: () => { clearTimeout(pending); if (values) writeNow(); },
  DEFAULTS,
};
