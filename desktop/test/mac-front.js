// Helper for mac-front.sh: prints the main display's id, and what macOS makes of a program that puts a window on every
// Space the way the app did up to 0.3.1 (for comparison).
const { app, BrowserWindow, screen } = require('electron');
const { execFileSync } = require('child_process');

app.whenReady().then(async () => {
  console.log('DISPLAY ' + screen.getPrimaryDisplay().id);
  const win = new BrowserWindow({ width: 200, height: 200 });
  win.setVisibleOnAllWorkspaces(true, { visibleOnFullScreen: true });
  await new Promise((r) => setTimeout(r, 2000));
  console.log('OLD WAY ' + execFileSync('lsappinfo', ['info', '-only', 'ApplicationType', String(process.pid)]).toString().trim());
  app.exit(0);
});
