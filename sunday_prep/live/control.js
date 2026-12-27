/*
 * Full control from the Live screen: service files (save, save as, new, open), quick custom slides
 * and on-screen messages. Nothing here needs OpenLP's own window.
 */
(() => {
  'use strict';
  const $ = (id) => document.getElementById(id);
  const AL = window.AbundantLife;
  if (!AL) return;
  const { el } = AL;
  const MAC = /Mac|iPhone|iPad/.test(navigator.platform || navigator.userAgent);
  const errorText = (e, fallback) => (e && e.message && !/^\d+$/.test(e.message) ? e.message : fallback);

  async function send(path, body) {
    const headers = { 'Content-Type': 'application/json' };
    if (AL.state.token) headers.Authorization = AL.state.token;
    const r = await fetch('/api/sunday-prep/' + path, { method: 'POST', headers, body: JSON.stringify(body || {}) });
    let data = {};
    try { data = await r.json(); } catch (e) { /* not JSON */ }
    if (r.status === 401) throw new Error('Sign in to OpenLP first (reload the page).');
    if (!r.ok) throw new Error(data.error || 'That didn’t work. Try again.');
    return data;
  }

  // ----- service files ------------------------------------------------------------------------------------------
  let fileState = { file: '', modified: false, recent: [] };
  async function loadFileState() {
    try { fileState = await AL.api('/api/sunday-prep/service-file'); } catch (e) { return fileState; }
    const chip = $('service-chip');
    if (chip) {
      chip.classList.toggle('unsaved', !!fileState.modified);
      chip.title = (fileState.file || 'Untitled service') + (fileState.modified ? ' · not saved yet' : '') + ' · click for Save, Open, New';
    }
    return fileState;
  }

  // true once the service is really saved: "Save, then open…" goes on only then
  async function save(asName, replace) {
    try {
      const done = await send('service-file/save', asName ? { name: asName, replace: !!replace } : {});
      if (done.exists) {
        AL.showMenu($('service-chip'), [{ heading: 'There is already a service called ' + done.exists.replace(/\.oszl?$/i, '') },
          { label: 'Use another name…', action: () => setTimeout(saveAs) },
          { label: 'Replace it', action: () => save(asName, true) }]);
        return false;
      }
      AL.toast('Saved: ' + done.saved);
      loadFileState();
      return true;
    } catch (e) { AL.toast(errorText(e, 'Couldn’t save the service.')); return false; }
  }
  function saveAs() {
    AL.askText($('service-chip'), { label: 'Save the service as', value: (fileState.file || 'Service').replace(/\.oszl?$/i, ''), okText: 'Save' }, (name) => save(name));
  }
  // New and Open need the service saved (or a clear "don't keep the changes")
  function whenSaved(what, run) {
    if (!fileState.modified) { run(false); return; }
    AL.showMenu($('service-chip'), [{ heading: 'This service has changes that aren’t saved' },
      { label: 'Save, then ' + what, action: async () => { if (await save()) run(false); } },
      { label: 'Don’t keep the changes', action: () => run(true) }]);
  }
  async function newService() {
    whenSaved('start a new service', async (discard) => {
      try {
        const done = await send('service-file/new', { discard });
        AL.toast(done.result === 'unsaved' ? 'The service has changes that aren’t saved yet, so it stays open' : 'New, empty service');
        AL.refreshService();
        loadFileState();
      } catch (e) { AL.toast(errorText(e, 'Couldn’t start a new service.')); }
    });
  }
  async function openService(item) {
    whenSaved('open “' + item.name + '”', async (discard) => {
      try {
        const done = await send('service-file/open', { id: item.id, discard });
        AL.toast(done.result === 'opened' ? 'Opened ' + item.name
          : done.result === 'unsaved' ? 'The service has changes that aren’t saved yet, so it stays open' : 'Couldn’t open ' + item.name);
        AL.refreshService();
        loadFileState();
      } catch (e) { AL.toast(errorText(e, 'Couldn’t open the service.')); }
    });
  }
  async function openMenu() {
    await loadFileState();
    const items = fileState.recent.filter((r) => !r.current).map((r) => ({ label: r.name.replace(/\.oszl?$/i, ''), action: () => openService(r) }));
    AL.showMenu($('service-chip'), [{ heading: 'Open a service' }, ...(items.length ? items : [{ label: 'No other services found', disabled: true }])]);
  }
  // the page to print is a plain page of its own: the app and OpenLP's window hand it to the web browser, which can print
  const printAddress = () => new URL('print.html?start=' + encodeURIComponent(AL.startTime()) + '&name=' + encodeURIComponent((fileState.file || '').replace(/\.oszl?$/i, '')), location.href).href;
  $('rs-print').addEventListener('click', () => { $('rs-print').href = printAddress(); });
  function fileMenuItems(modified) {
    const key = MAC ? '⌘S' : 'Ctrl S';
    return ['sep', { heading: (fileState.file || 'Untitled service').replace(/\.oszl?$/i, '') + (modified ? ' · not saved' : '') },
      { label: 'Save (' + key + ')', action: () => save() },
      { label: 'Save as…', action: saveAs },
      { label: 'Open…', action: openMenu },
      { label: 'Print…', action: () => window.open(printAddress(), '_blank', 'noopener') },
      { label: 'New service', action: newService }];
  }
  document.addEventListener('keydown', (e) => {
    if ((e.metaKey || e.ctrlKey) && !e.shiftKey && !e.altKey && e.key.toLowerCase() === 's') { e.preventDefault(); save(); }
  });
  window.addEventListener('al-service', () => setTimeout(loadFileState, 300));
  setInterval(loadFileState, 8000);
  loadFileState();

  // ----- leaving a window with changes in it: ask first ------------------------------------------------------------
  // guard(dialog, { changed(), save(), close() }) -> leave(): closes, or asks when something would be lost
  function guard(dialog, how) {
    const leave = () => {
      dialog.querySelectorAll('.leave-bar').forEach((n) => n.remove());
      if (!how.changed()) { how.close(); return; }
      const keep = el('button', { class: 'chip', type: 'button', text: 'Keep editing', onclick: () => bar.remove() });
      const bar = el('div', { class: 'leave-bar', role: 'alertdialog', 'aria-label': 'Changes not saved' }, el('span', { text: 'Your changes aren’t saved yet.' }),
        el('button', { class: 'link-btn small', type: 'button', text: 'Close without saving', onclick: () => { bar.remove(); how.close(); } }), keep,
        el('button', { class: 'nav next cd-primary', type: 'button', text: 'Save', onclick: () => { bar.remove(); how.save(); } }));
      (dialog.querySelector('.find-box') || dialog).append(bar);
      bar.scrollIntoView({ block: 'nearest' });
      keep.focus();
    };
    dialog.addEventListener('keydown', (e) => {
      if (e.key !== 'Escape' || !$('menu').hidden) return;
      e.stopPropagation();
      const bar = dialog.querySelector('.leave-bar');
      if (bar) bar.remove(); else leave();
    });
    window.addEventListener('beforeunload', (e) => { if (!dialog.hidden && how.changed()) e.preventDefault(); });
    return leave;
  }

  // ----- quick custom slides, and changing the ones already made ---------------------------------------------------
  const custom = { id: null, was: '', where: 'next' };
  const customNow = () => JSON.stringify([$('cs-name').value, $('cs-text').value, $('cs-theme').value]);
  function fillCustom(data) {
    // a blank line starts a slide; slides with a blank line of their own are kept apart by a line of ---
    const apart = data.slides.some((s) => /\n\s*\n/.test(s)) ? '\n---\n' : '\n\n';
    $('cs-name').value = data.title;
    $('cs-text').value = data.slides.join(apart);
    $('cs-theme').replaceChildren(el('option', { value: '', text: 'Same as the rest' }), ...(data.themes || []).map((t) => el('option', { value: t, text: t, selected: t === data.theme })));
    $('cs-status').textContent = '';
    $('cs-title').textContent = custom.id ? 'Edit slides' : 'Quick slide';
    $('cs-end').hidden = !!custom.id;
    custom.where = AL.placeNext ? AL.placeNext() : { where: 'next', words: 'after the live item' };
    $('cs-next').textContent = custom.id ? 'Save' : 'Add ' + custom.where.words;
    custom.was = customNow();
    $('custom-dialog').hidden = false;
    $('cs-text').focus();
  }
  async function openCustom() {
    custom.id = null;
    fillCustom({ title: '', slides: [], theme: '' });
    try {
      const themes = (await AL.api('/api/sunday-prep/song-edit/themes')).themes;
      if (custom.id || $('custom-dialog').hidden) return;
      $('cs-theme').append(...themes.map((t) => el('option', { value: t, text: t })));
    } catch (e) { /* only the usual theme then */ }
  }
  async function editCustom(id) {
    try {
      const data = await AL.api('/api/sunday-prep/custom-slides/' + id);
      custom.id = id;
      fillCustom(data);
    } catch (e) { AL.toast(e.reason ? 'Couldn’t open it: ' + e.reason : 'Couldn’t open those slides'); }
  }
  async function addCustom(where) {
    const text = $('cs-text').value;
    const slides = text.split(/^[ \t]*---+[ \t]*$/m.test(text) ? /^[ \t]*---+[ \t]*$/m : /\n\s*\n/).map((s) => s.trim()).filter(Boolean);
    if (!slides.length) { $('cs-status').textContent = 'Type the words for the slide.'; return; }
    $('cs-status').textContent = custom.id ? 'Saving…' : 'Adding…';
    try {
      const done = await send('custom-slides', Object.assign({ title: $('cs-name').value, slides, theme: $('cs-theme').value }, custom.id ? { id: custom.id } : { where }));
      AL.toast(custom.id ? 'Saved “' + done.title + '”. The service uses the new words.' : 'Added “' + done.title + '” to the service');
      $('custom-dialog').hidden = true;
      if (AL.reloadLive) AL.reloadLive(); else AL.refreshService();
    } catch (e) { $('cs-status').textContent = errorText(e, custom.id ? 'Couldn’t save the slides.' : 'Couldn’t add the slide.'); }
  }
  const leaveCustom = guard($('custom-dialog'), { changed: () => customNow() !== custom.was, save: () => addCustom(custom.where.where), close: () => { $('custom-dialog').hidden = true; } });
  $('custom-open').addEventListener('click', openCustom);
  $('cs-next').addEventListener('click', () => addCustom(custom.where.where));
  $('cs-end').addEventListener('click', () => addCustom('end'));
  $('cs-close').addEventListener('click', leaveCustom);

  $('message-open').addEventListener('click', (e) => {
    e.stopPropagation();
    AL.askText($('message-open').offsetParent ? $('message-open') : $('toolbar-more'), { label: 'Message across the bottom of the screen', placeholder: 'e.g. Car ABC123, your lights are on', okText: 'Show' }, async (text) => {
      try { await send('message', { text }); AL.toast('Showing the message on the projector'); } catch (err) { AL.toast(errorText(err, 'Couldn’t show the message.')); }
    });
  });

  // narrower screens: the toolbar's extra buttons in one menu
  $('toolbar-more').addEventListener('click', (e) => {
    e.stopPropagation();
    AL.showMenu($('toolbar-more'), [
      { label: 'Set list', action: () => $('setlist-open').click() },
      { label: '+ Slide (quick text slide)', action: () => $('custom-open').click() },
      { label: 'Message on the projector', action: () => $('message-open').click() },
      { label: 'Camera on the projector', action: () => $('camera-open').click() },
      { label: 'Band (chord charts)', action: () => $('band-open').click() },
    ]);
  });

  AL.control = { fileMenuItems, editCustom, guard, send, errorText, save, loadFileState, fileName: () => fileState.file };
})();
