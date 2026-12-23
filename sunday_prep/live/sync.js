/*
 * Settings > Keep computers the same: one folder in the church's own cloud (iCloud Drive, Dropbox, OneDrive) keeps
 * songs, services, themes and Bible looks the same on every computer. Also the small button beside the service name
 * when something needs a person: a newer version of the open service, or a question.
 */
(() => {
  'use strict';
  const $ = (id) => document.getElementById(id);
  const AL = window.AbundantLife;
  if (!AL || !$('sync')) return;
  const { el } = AL;
  const box = $('sync');
  let now = null, setup = null, kept = new Set(), timer = null;

  async function send(body) {
    const headers = { 'Content-Type': 'application/json' };
    if (AL.state.token) headers.Authorization = AL.state.token;
    const r = await fetch('/api/sunday-prep/sync', { method: 'POST', headers, body: JSON.stringify(body) });
    const data = await r.json().catch(() => ({}));
    if (r.status === 401) throw new Error('Sign in to OpenLP first (reload the page).');
    if (!r.ok) throw new Error(data.error || 'That didn’t work. Try again.');
    return data;
  }
  async function places(path) {
    const r = await fetch('/api/sunday-prep/sync/places' + (path ? '?path=' + encodeURIComponent(path) : ''));
    const data = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(data.error || 'Couldn’t look for folders.');
    return data;
  }
  const say = (text) => { $('sync-say').textContent = text || ''; };
  const cap = (e) => { const t = e.message || 'That didn’t work.'; return t.charAt(0).toUpperCase() + t.slice(1) + (/[.!?]$/.test(t) ? '' : '.'); };
  const button = (text, onclick, cls) => el('button', { class: cls || 'chip', type: 'button', text, onclick });
  const line = (text, cls) => el('p', { class: cls || 'muted', text });

  function ago(s) {
    if (s < 90) return 'just now';
    if (s < 5400) return Math.round(s / 60) + ' minutes ago';
    if (s < 129600) { const h = Math.round(s / 3600); return h + (h === 1 ? ' hour ago' : ' hours ago'); }
    return Math.round(s / 86400) + ' days ago';
  }
  const plural = (n, one, many) => n + ' ' + (n === 1 ? one : many);

  async function act(body, done) {
    say('');
    try {
      now = await send(body);
      if (done) say(done);
    } catch (e) { say(cap(e)); }
    draw();
    soon();
  }

  // ----- setting it up ----------------------------------------------------------------------------------------------
  async function startSetup() {
    setup = { places: null, folder: '', name: now.name || '', services: now.services || '', browse: null };
    draw();
    try {
      const found = await places();
      setup.places = found.places;
      setup.home = found.home;
      const joined = found.places.find((p) => p.joined);
      if (joined || found.places.length === 1) setup.folder = (joined || found.places[0]).path;
    } catch (e) { setup.places = []; say(cap(e)); }
    draw();
  }
  async function browse(path) {
    try { setup.browse = await places(path); setup.folder = setup.browse.path; say(''); } catch (e) { say(cap(e)); }
    draw();
  }
  function setupView() {
    if (!setup.places) return [line('Looking for cloud folders…')];
    const pick = (p) => {
      const radio = el('input', { type: 'radio', name: 'sync-place', value: p.path });
      radio.checked = !setup.browse && setup.folder === p.path;
      radio.addEventListener('change', () => { setup.folder = p.path; setup.browse = null; draw(); });
      return el('label', { class: 'st-switch' }, radio, el('span', {}, el('strong', { text: p.name }),
        el('span', { class: 'muted sync-path', text: p.joined ? 'Already used by another computer: choose this one to join it' : p.path })));
    };
    const other = el('input', { type: 'radio', name: 'sync-place', value: 'other' });
    other.checked = !!setup.browse;
    other.addEventListener('change', () => browse(setup.home));
    const rows = [
      el('strong', { class: 'sync-step', text: '1. Which folder do the computers share?' }),
      el('div', { class: 'st-screens', role: 'radiogroup', 'aria-label': 'Shared folder' }, ...setup.places.map(pick),
        el('label', { class: 'st-switch' }, other, el('span', {}, el('strong', { text: 'Another folder…' }),
          el('span', { class: 'muted', text: 'A folder someone shared with you, or a network drive' })))),
    ];
    if (!setup.browse && !setup.places.some((p) => p.joined)) {
      rows.push(line('Is another computer syncing already? Then wait until its “ALLive Sync” folder has arrived here, and open this again.', 'muted st-hint'));
    }
    if (setup.browse) {
      const b = setup.browse;
      rows.push(el('div', { class: 'sync-browse' },
        el('div', { class: 'st-row' }, b.parent ? button('↑ Up', () => browse(b.parent), 'chip small') : null, el('code', { class: 'st-code', text: b.path })),
        b.folders.length ? el('div', { class: 'sync-folders' }, ...b.folders.map((name) =>
          button(name, () => browse(b.path.replace(/[\\/]$/, '') + (b.path.includes('\\') ? '\\' : '/') + name), 'chip small')))
          : line('No folders in here.'),
        line(b.joined ? 'Another computer already uses this folder: start below to join it.' : 'This folder will be used. Click one of the folders to go into it.', 'muted st-hint')));
    }
    const name = el('input', { type: 'text', value: setup.name, maxlength: '60', 'aria-label': 'This computer’s name' });
    name.addEventListener('input', () => { setup.name = name.value; });
    const services = el('input', { type: 'text', value: setup.services, class: 'sync-wide', 'aria-label': 'Folder for services on this computer' });
    services.addEventListener('input', () => { setup.services = services.value; });
    const start = button('Start', async () => {
      start.disabled = true;
      say('Starting…');
      try {
        now = await send({ action: 'setup', folder: setup.folder, name: setup.name, services: setup.services });
        setup = null;
        say('');
      } catch (e) { say(cap(e)); }
      draw();
      soon();
    }, 'chip sync-go');
    start.disabled = !setup.folder;
    rows.push(el('strong', { class: 'sync-step', text: '2. This computer' }),
      el('label', { class: 'st-row' }, 'Its name ', name),
      el('label', { class: 'st-row' }, 'Services are kept in ', services),
      line('Nothing is deleted when a computer joins. The same song on two computers becomes one.', 'muted st-hint'),
      el('div', { class: 'st-row' }, start, button('Cancel', () => { setup = null; say(''); draw(); }, 'link-btn small')));
    return rows;
  }

  // ----- while it is on ---------------------------------------------------------------------------------------------
  function heldRow(h) {
    return el('div', { class: 'sync-ask' }, line('A newer version of the open service “' + h.name + '” came from ' + h.by + '.', ''),
      el('div', { class: 'st-row' }, button('Open the newer version', () => openNewer(h))));
  }
  function onView() {
    const c = now.counts || {}, rows = [];
    const state = now.error ? now.error : now.question ? 'Waiting for your answer:' : now.last === null ? 'Starting…'
      : now.joining ? 'Waiting for the rest of the shared folder to arrive…' : 'In step. Last look: ' + ago(now.last) + '.';
    rows.push(el('p', { id: 'sync-state', class: now.error ? 'sync-bad' : '', role: 'status', text: state }));
    if (now.question) {
      rows.push(el('div', { class: 'sync-ask' }, line(now.question.text + ' Nothing was sent to the other computers yet.', ''),
        el('div', { class: 'st-row' }, button('Undo it: use the shared ones', () => act({ action: 'answer', choice: 'shared' }, 'Bringing them back…')),
          button('It was meant: do the same on every computer', () => act({ action: 'answer', choice: 'send' }, 'Sending…'), 'link-btn small'))));
    }
    rows.push(...now.held.map(heldRow));
    if (now.outside) {
      rows.push(el('div', { class: 'sync-ask' }, line('The open service “' + now.outside + '” is saved in another folder, so the other computers don’t get it.', ''),
        el('div', { class: 'st-row' }, button('Share this service', () => act({ action: 'share' }, 'Saved with the shared services.')))));
    }
    if (now.waiting.length) {
      rows.push(el('div', { class: 'sync-ask' }, line(plural(now.waiting.length, 'change is', 'changes are') + ' waiting until nothing is live: ' + now.waiting.slice(0, 5).join(', ').replace(/\.osz/gi, '') + (now.waiting.length > 5 ? '…' : ''), ''),
        el('div', { class: 'st-row' }, button('Bring them in now', () => act({ action: 'now', live: true }, 'Bringing them in…'), 'chip small'))));
    }
    if (now.fetching) rows.push(line(plural(now.fetching, 'item is', 'items are') + ' still arriving in the shared folder.'));
    if (now.last !== null) {
      rows.push(line('Shared: ' + [plural(c.songs || 0, 'song', 'songs'), plural(c.custom || 0, 'custom slide', 'custom slides'), plural(c.themes || 0, 'theme', 'themes'),
        plural(c.looks || 0, 'Bible setting', 'Bible settings'), plural(c.services || 0, 'service', 'services')].join(' · ')));
      rows.push(el('ul', { class: 'sync-list', 'aria-label': 'Computers' }, ...now.computers.map((p) =>
        el('li', { text: p.name + (p.me ? ' (this computer)' : ' · last here ' + ago(p.seen)) }))));
      if (now.computers.length < 2) rows.push(line('No other computer has joined yet. Do the same there and choose the same folder.', 'muted st-hint'));
    }
    if (now.skipped.length) {
      rows.push(el('details', {}, el('summary', { text: plural(now.skipped.length, 'item was', 'items were') + ' left out' }),
        el('ul', { class: 'sync-list' }, ...now.skipped.map((s) => el('li', { text: s.what.replace(/\.osz$/i, '') + ': ' + s.why })))));
    }
    if (now.notes.length) {
      rows.push(el('details', { id: 'sync-notes' }, el('summary', { text: 'What happened lately' }),
        el('ul', { class: 'sync-list' }, ...now.notes.map((n) => el('li', { text: n.text + ' (' + ago(n.ago) + ')' })))));
    }
    rows.push(line('Folder: ' + now.folder, 'muted st-hint sync-path'), line('Services on this computer: ' + now.services, 'muted st-hint sync-path'));
    rows.push(el('div', { class: 'st-row' }, button('Sync now', () => act({ action: 'now' }, 'Looking…')),
      now.here ? button('Stop on this computer', (e) => AL.showMenu(e.currentTarget, [{ heading: 'Everything stays on this computer; it just stops following the others' },
        { label: 'Stop syncing here', action: () => act({ action: 'off' }, 'Stopped. Everything is still on this computer.') }]), 'link-btn small') : null));
    return rows;
  }

  function draw() {
    if (!now) return;
    chip();
    if ($('settings').hidden) return;
    const open = [...box.querySelectorAll('details[open]')].map((d) => d.id);
    let rows;
    if (now.on) rows = onView();
    else if (setup) rows = setupView();
    else {
      rows = [line('Songs, custom slides, themes, Bible looks and services stay the same on every computer, through a folder in your own iCloud Drive, Dropbox or OneDrive.')];
      rows.push(now.here ? el('div', { class: 'st-row' }, button('Set it up…', startSetup)) : line('Set it up on the computer itself.', 'muted st-hint'));
    }
    box.replaceChildren(...rows.filter(Boolean));
    open.forEach((id) => { if (id && $(id)) $(id).open = true; });
  }

  // ----- the open service ------------------------------------------------------------------------------------------
  async function openNewer(h, discard) {
    say('');
    try {
      const done = await send({ action: 'open', uid: h.uid, discard: !!discard });
      if (done.unsaved) {
        AL.showMenu($('service-chip'), [{ heading: 'You changed this service too, and didn’t save it' },
          { label: 'Save mine (both versions are kept)', action: async () => { if (await AL.control.save()) refresh(); } },
          { label: 'Open the newer version, without my changes', action: () => openNewer(h, true) }]);
        return;
      }
      AL.toast('Opened the newer version of ' + done.opened);
      $('settings').hidden = true;
      AL.refreshService();
    } catch (e) { AL.toast(cap(e)); }
    refresh();
  }
  function chip() {
    const button = $('sync-chip');
    const held = now.on && now.held.find((h) => !kept.has(h.uid + h.when));
    const text = !now.on ? '' : held ? 'Newer version' : now.question ? 'Sync question' : '';
    button.hidden = !text;
    button.textContent = text;
    button.title = held ? 'A newer version of this service came from ' + held.by : 'Songs or services changed here all at once: is that right?';
    button.onclick = (e) => {
      e.stopPropagation();
      if (!held) { $('settings-open').click(); setTimeout(() => $('st-h-sync').scrollIntoView({ block: 'start' }), 400); return; }
      AL.showMenu(button, [{ heading: 'A newer version came from ' + held.by },
        { label: 'Open the newer version', action: () => openNewer(held) },
        { label: 'Not now', action: () => { kept.add(held.uid + held.when); chip(); } }]);
    };
  }

  async function refresh() {
    try { now = await AL.api('/api/sunday-prep/sync'); } catch (e) { return; }
    if (!setup) draw(); else chip();
  }
  function soon() { clearTimeout(timer); timer = setTimeout(tick, 1200); }
  async function tick() {
    clearTimeout(timer);
    await refresh();
    timer = setTimeout(tick, $('settings').hidden ? 30000 : 3000);
  }
  $('settings-open').addEventListener('click', () => { setup = null; say(''); tick(); });
  timer = setTimeout(tick, 4000);
  AL.sync = { refresh };
})();
