/*
 * Accessibility and sharing: roles (watch only / presenter / operator with a PIN), the keyboard shortcut sheet,
 * number keys to jump to a slide, and a short "Show me around" tour for new volunteers.
 */
(() => {
  'use strict';
  const $ = (id) => document.getElementById(id);
  const AL = window.AbundantLife;
  if (!AL) return;
  const { el, store } = AL;
  const MAC = /Mac|iPhone|iPad/.test(navigator.platform || navigator.userAgent);
  const CMD = MAC ? '⌘' : 'Ctrl ';

  // ----- roles ----------------------------------------------------------------------------------------------------
  let role = 'operator';
  async function checkRole() {
    try { role = (await AL.api('/api/sunday-prep/role')).role || 'operator'; } catch (e) { role = 'operator'; }
    const root = document.documentElement;
    root.classList.toggle('role-viewer', role === 'viewer');
    root.classList.toggle('role-presenter', role === 'presenter');
    const chip = $('role-chip');
    chip.hidden = role === 'operator';
    chip.textContent = role === 'presenter' ? 'Presenter' : 'View only';
    return role;
  }
  $('role-chip').addEventListener('click', () => { $('pin-status').textContent = ''; $('pin-input').value = ''; $('pin-dialog').hidden = false; $('pin-input').focus(); });
  $('pin-close').addEventListener('click', () => { $('pin-dialog').hidden = true; });
  $('pin-forget').addEventListener('click', async () => { store.remove('al-pin'); await checkRole(); $('pin-dialog').hidden = true; });
  $('pin-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    store.set('al-pin', $('pin-input').value.trim());
    const now = await checkRole();
    if (now === 'viewer') { store.remove('al-pin'); $('pin-status').textContent = 'That PIN isn’t right.'; return; }
    $('pin-dialog').hidden = true;
    AL.toast(now === 'operator' ? 'This device can now control ALLive' : 'This device can now move the slides');
  });
  // watching only: the keys that move slides do nothing here (the buttons are switched off by app.css)
  document.addEventListener('keydown', (e) => {
    if (role !== 'viewer') return;
    if (['ArrowRight', 'ArrowDown', 'PageDown', ' ', 'ArrowLeft', 'ArrowUp', 'PageUp', 'b', '.', 'Enter', 'Delete', 'Backspace'].includes(e.key)
      && !/^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement && document.activeElement.tagName)) { e.stopImmediatePropagation(); e.preventDefault(); }
  }, true);
  document.addEventListener('dblclick', (e) => { if (role === 'viewer') { e.stopImmediatePropagation(); e.preventDefault(); } }, true);

  // ----- keyboard shortcuts -----------------------------------------------------------------------------------------
  const KEYS = [
    ['→  ↓  Space  Page Down', 'Next slide'], ['←  ↑  Page Up', 'Previous slide'], ['1 – 9', 'Jump to that slide of the live item'],
    ['B  or  .', 'Blank the projector / show it again'], ['Enter (in the service flow)', 'Show that item on the projector'],
    ['Double-click an item', 'Show it on the projector'], ['Click an item', 'Preview it (not on the projector)'],
    ['Esc', 'Close a window, or stop previewing'], ['Alt ↑ / Alt ↓ (in the service flow)', 'Move the item up or down'],
    ['Delete (in the service flow)', 'Remove the item (asks first)'], [CMD + 'F', 'Find a song, verse or file'],
    [CMD + 'S', 'Save the service (in the song editor: the song)'], [CMD + 'Z', 'Undo the last change to the service'], [CMD + 'B', 'The Bible window'],
    [CMD + 'click (in the service flow)', 'Pick several items'], [CMD + 'Enter (editing Bible slides)', 'A new slide from the cursor'], ['?', 'This list'],
  ];
  function showKeys() {
    $('ks-list').replaceChildren(...KEYS.flatMap(([k, what]) => [el('dt', {}, el('kbd', { text: k })), el('dd', { text: what })]));
    $('keys-sheet').hidden = false;
    $('ks-close').focus();
  }
  $('ks-close').addEventListener('click', () => { $('keys-sheet').hidden = true; });
  $('keys-sheet').addEventListener('keydown', (e) => { if (e.key === 'Escape' || e.key === '?') { e.stopPropagation(); $('keys-sheet').hidden = true; } });
  document.addEventListener('keydown', (e) => {
    const typing = /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement && document.activeElement.tagName);
    if (typing || e.metaKey || e.ctrlKey || e.altKey || document.querySelector('.find:not([hidden])') || !$('menu').hidden) return;
    if (e.key === '?') { e.preventDefault(); showKeys(); return; }
    if (/^[1-9]$/.test(e.key) && role !== 'viewer' && AL.state.liveId && AL.state.live) {
      const n = Number(e.key) - 1;
      if (n < ((AL.state.live.slides || []).length)) { e.preventDefault(); AL.goLive(AL.state.liveId, n); }
    }
  });

  // ----- "Show me around" -------------------------------------------------------------------------------------------
  const STEPS = [
    ['#flow', 'The service flow: everything in today’s service, in order. Click an item to preview it; double-click to put it on the projector.'],
    ['#live-screen', 'Live: exactly what the projector shows right now.'],
    ['#upnext', 'Up next: the slide that NEXT will show.'],
    ['#strip', 'Every slide of the live item. Click one to jump to it. For songs you see the words.'],
    ['#next', 'NEXT and BACK (or the arrow keys, or a clicker) move through the slides.'],
    ['.display-buttons', 'Show, blank (black) or show the desktop. B on the keyboard blanks quickly.'],
    ['#library', 'Libraries: songs, Bible, videos and presentations. Search, then drag or double-click to add.'],
    ['#sync-chip', 'Another computer has a newer version of this service, or there is a question about syncing.'],
    ['#service-chip', 'The service: switch Morning/Afternoon, Save, Open or start a new one.'],
    ['#settings-open', 'Settings: options, PINs for other devices, and these tips again.'],
  ];
  let step = -1;
  function showStep() {
    const [selector, text] = STEPS[step];
    const target = document.querySelector(selector);
    if (!target || !target.offsetParent) { nextStep(); return; }
    target.scrollIntoView({ block: 'nearest' });
    const r = target.getBoundingClientRect();
    const ring = $('tour-ring');
    Object.assign(ring.style, { left: (r.left - 6) + 'px', top: (r.top - 6) + 'px', width: (r.width + 12) + 'px', height: (r.height + 12) + 'px' });
    $('tour-text').textContent = text;
    $('tour-step').textContent = (step + 1) + ' of ' + STEPS.length;
    $('tour-next').textContent = step === STEPS.length - 1 ? 'Finish' : 'Next';
    const box = $('tour-box');
    const below = r.bottom + 12 + 150 < window.innerHeight;
    box.style.top = (below ? r.bottom + 12 : Math.max(8, r.top - 12 - box.offsetHeight)) + 'px';
    box.style.left = Math.max(8, Math.min(window.innerWidth - box.offsetWidth - 8, r.left)) + 'px';
  }
  function nextStep() {
    step += 1;
    if (step >= STEPS.length) { endTour(); return; }
    showStep();
  }
  function startTour() { $('settings').hidden = true; $('tour').hidden = false; step = -1; nextStep(); $('tour-next').focus(); }
  function endTour() { $('tour').hidden = true; step = -1; store.set('al-toured', '1'); }
  $('tour-next').addEventListener('click', nextStep);
  $('tour-skip').addEventListener('click', endTour);
  $('tour').addEventListener('keydown', (e) => { if (e.key === 'Escape') { e.stopPropagation(); endTour(); } });
  $('st-tour').addEventListener('click', startTour);
  $('st-keys').addEventListener('click', () => { $('settings').hidden = true; showKeys(); });

  checkRole();
  setInterval(checkRole, 30000);
  AL.a11y = { checkRole, showKeys, startTour, role: () => role };
})();
