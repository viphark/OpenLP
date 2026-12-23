// Finding and starting OpenLP on this computer.
'use strict';

const { spawn } = require('child_process');
const fs = require('fs');
const path = require('path');

function defaultPath() {
  if (process.platform === 'darwin') return '/Applications/OpenLP.app';
  if (process.platform === 'win32') {
    const places = [process.env.ProgramFiles, process.env['ProgramFiles(x86)'], process.env.LOCALAPPDATA && path.join(process.env.LOCALAPPDATA, 'Programs')];
    for (const place of places.filter(Boolean)) {
      const exe = path.join(place, 'OpenLP', 'OpenLP.exe');
      if (fs.existsSync(exe)) return exe;
    }
    return path.join(process.env.ProgramFiles || 'C:\\Program Files', 'OpenLP', 'OpenLP.exe');
  }
  return 'openlp';
}

function resolve(custom) {
  return custom && custom.trim() ? custom.trim() : defaultPath();
}

function canStart(custom) {
  const where = resolve(custom);
  if (process.platform === 'linux' && !custom) return true;  // on the PATH, if installed
  return fs.existsSync(where);
}

function start(custom) {
  const where = resolve(custom);
  try {
    let child;
    if (process.platform === 'darwin') child = spawn('open', where.endsWith('.app') ? ['-g', '-a', where] : ['-g', where], { detached: true, stdio: 'ignore' });
    else child = spawn(where, [], { detached: true, stdio: 'ignore', cwd: path.dirname(where) === '.' ? undefined : path.dirname(where) });
    child.on('error', (e) => console.error('OpenLP did not start:', e.message));
    child.unref();
    return true;
  } catch (e) {
    console.error('OpenLP did not start:', e);
    return false;
  }
}

module.exports = { defaultPath, canStart, start };
