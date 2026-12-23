// The stage screen has no title bar. Move the mouse over it and a small bar appears: move it to another screen, or
// close it. (The projector gets no bar, the congregation would see it: right-click it instead.)
'use strict';

const { ipcRenderer } = require('electron');

window.addEventListener('DOMContentLoaded', () => {
  let bar = null;
  let timer = null;

  const button = (label, id, run) => {
    const b = document.createElement('button');
    b.type = 'button';
    b.id = id;
    b.textContent = label;
    b.style.cssText = 'font:600 16px system-ui,sans-serif;padding:10px 18px;border:0;border-radius:8px;cursor:pointer;color:#fff;background:#444';
    b.addEventListener('click', run);
    return b;
  };
  const hide = () => {
    if (bar) bar.remove();
    bar = null;
  };
  async function show() {
    clearTimeout(timer);
    timer = setTimeout(hide, 4000);
    if (bar) return;
    bar = document.createElement('div');
    bar.id = 'al-output-bar';
    bar.style.cssText = 'position:fixed;top:16px;left:50%;transform:translateX(-50%);z-index:2147483647;display:flex;gap:8px;padding:10px;border-radius:12px;background:#1b1b1b;box-shadow:0 4px 24px #000;cursor:default';
    const mine = bar;
    const places = await ipcRenderer.invoke('output:places').catch(() => []);
    if (bar !== mine) return;
    for (const place of places) mine.append(button('Move to ' + place.name, 'al-move-' + place.id, () => ipcRenderer.invoke('output:move', place.id)));
    const close = button('Close stage screen (Esc)', 'al-output-close', () => ipcRenderer.invoke('output:close'));
    close.style.background = '#b3261e';
    mine.append(close);
    document.documentElement.append(mine);
  }
  // the page hides the cursor; it comes back while the bar is there
  const style = document.createElement('style');
  style.textContent = 'html:has(#al-output-bar) body { cursor: default !important; }';
  document.documentElement.append(style);
  window.addEventListener('keydown', (e) => { if (e.key === 'Escape') ipcRenderer.invoke('output:close'); }, true);
  let last = null;
  window.addEventListener('mousemove', (e) => {
    // a window opening under a resting mouse also reports a "move": only a real one counts
    if (last && (last.x !== e.screenX || last.y !== e.screenY)) show();
    last = { x: e.screenX, y: e.screenY };
  }, true);
});
