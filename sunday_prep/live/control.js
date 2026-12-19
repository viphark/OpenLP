/*
 * Full control from the Live screen: service files (save, save as, new, open), the song editor, quick custom slides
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

  async function save(asName) {
    try {
      const done = await send('service-file/save', asName ? { name: asName } : {});
      AL.toast('Saved: ' + done.saved);
      loadFileState();
    } catch (e) { AL.toast(errorText(e, 'Couldn’t save the service.')); }
  }
  function saveAs() {
    AL.askText($('service-chip'), { label: 'Save the service as', value: (fileState.file || 'Service').replace(/\.oszl?$/i, ''), okText: 'Save' }, (name) => save(name));
  }
  // New and Open need the service saved (or a clear "don't keep the changes")
  function whenSaved(what, run) {
    if (!fileState.modified) { run(false); return; }
    AL.showMenu($('service-chip'), [{ heading: 'This service has changes that aren’t saved' },
      { label: 'Save, then ' + what, action: async () => { await save(); run(false); } },
      { label: 'Don’t keep the changes', action: () => run(true) }]);
  }
  async function newService() {
    whenSaved('start a new service', async (discard) => {
      try { await send('service-file/new', { discard }); AL.toast('New, empty service'); AL.refreshService(); loadFileState(); } catch (e) { AL.toast(errorText(e, 'Couldn’t start a new service.')); }
    });
  }
  async function openService(item) {
    whenSaved('open “' + item.name + '”', async (discard) => {
      try {
        const done = await send('service-file/open', { index: Number(item.id), discard });
        AL.toast(done.result === 'opened' ? 'Opened ' + item.name : 'Couldn’t open ' + item.name);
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
  function fileMenuItems(modified) {
    const key = MAC ? '⌘S' : 'Ctrl S';
    return ['sep', { heading: (fileState.file || 'Untitled service').replace(/\.oszl?$/i, '') + (modified ? ' · not saved' : '') },
      { label: 'Save (' + key + ')', action: () => save() },
      { label: 'Save as…', action: saveAs },
      { label: 'Open…', action: openMenu },
      { label: 'New service', action: newService }];
  }
  document.addEventListener('keydown', (e) => {
    if ((e.metaKey || e.ctrlKey) && !e.shiftKey && !e.altKey && e.key.toLowerCase() === 's') { e.preventDefault(); save(); }
  });
  window.addEventListener('al-service', () => setTimeout(loadFileState, 300));
  setInterval(loadFileState, 8000);
  loadFileState();

  // ----- song editor --------------------------------------------------------------------------------------------
  const TYPES = [['v', 'Verse'], ['c', 'Chorus'], ['p', 'Pre-Chorus'], ['b', 'Bridge'], ['i', 'Intro'], ['e', 'Ending'], ['o', 'Other']];
  const editing = { id: null };
  const tagOf = (row) => row.querySelector('select').value + (row.querySelector('input').value || '1');
  function sectionRow(tag, text) {
    const select = el('select', { 'aria-label': 'Section' }, ...TYPES.map(([v, name]) => el('option', { value: v, text: name })));
    select.value = (tag || 'v1')[0];
    const number = el('input', { type: 'number', min: '1', max: '20', value: (tag || 'v1').slice(1) || '1', 'aria-label': 'Number', class: 'se-num' });
    const area = el('textarea', { rows: '4', 'aria-label': 'Words', spellcheck: 'true' });
    area.value = text || '';
    const split = el('button', { class: 'link-btn small', type: 'button', text: 'Split slide here', title: 'Put a slide break where the cursor is' });
    split.addEventListener('click', () => {
      const at = area.selectionStart || area.value.length;
      area.value = area.value.slice(0, at).replace(/\n*$/, '') + '\n[---]\n' + area.value.slice(at).replace(/^\n*/, '');
      area.focus();
    });
    const remove = el('button', { class: 'link-btn small', type: 'button', text: 'Remove', 'aria-label': 'Remove this section' });
    const row = el('div', { class: 'se-section' }, el('div', { class: 'se-section-head' }, select, number, split, remove), area);
    remove.addEventListener('click', () => { row.remove(); orderChips(); });
    [select, number].forEach((x) => x.addEventListener('change', orderChips));
    return row;
  }
  function orderChips() {
    const tags = [...$('se-sections').children].map(tagOf);
    $('se-order-chips').replaceChildren(...tags.map((t) => {
      const b = el('button', { class: 'chip small', type: 'button', text: '+ ' + t.toUpperCase(), title: 'Add ' + t.toUpperCase() + ' to the order' });
      b.addEventListener('click', () => { $('se-order').value = ($('se-order').value.trim() + ' ' + t).trim(); });
      return b;
    }), el('button', { class: 'link-btn small', type: 'button', text: 'Clear the order', onclick: () => { $('se-order').value = ''; } }));
  }
  async function editSong(id) {
    editing.id = id || null;
    $('se-status').textContent = id ? 'Loading…' : '';
    $('se-title').textContent = id ? 'Edit song' : 'New song';
    let song = { title: '', alternate: '', authors: [], ccli: '', copyright: '', order: '', sections: [{ tag: 'v1', text: '' }, { tag: 'c1', text: '' }] };
    $('song-editor').hidden = false;
    if (id) {
      try { song = await AL.api('/api/sunday-prep/song-edit/' + id); } catch (e) { $('se-status').textContent = 'Couldn’t load the song.'; return; }
    }
    $('se-name').value = song.title;
    $('se-alt').value = song.alternate;
    $('se-authors').value = (song.authors || []).join(', ');
    $('se-ccli').value = song.ccli;
    $('se-copy').value = song.copyright;
    $('se-order').value = song.order;
    $('se-sections').replaceChildren(...song.sections.map((s) => sectionRow(s.tag, s.text)));
    orderChips();
    $('se-status').textContent = '';
    $('se-name').focus();
  }
  function nextFreeTag(letter) {
    const used = new Set([...$('se-sections').children].map(tagOf));
    let n = 1;
    while (used.has(letter + n)) n += 1;
    return letter + n;
  }
  async function saveSong() {
    const body = {
      id: editing.id, title: $('se-name').value, alternate: $('se-alt').value, ccli: $('se-ccli').value, copyright: $('se-copy').value,
      authors: $('se-authors').value.split(',').map((a) => a.trim()).filter(Boolean), order: $('se-order').value,
      sections: [...$('se-sections').children].map((row) => ({ tag: tagOf(row), text: row.querySelector('textarea').value })),
    };
    $('se-status').textContent = 'Saving…';
    try {
      const saved = await send('song-edit', body);
      AL.toast('Saved “' + saved.title + '”' + (editing.id ? '. The service and screen use the new words.' : ' to the song library.'));
      $('song-editor').hidden = true;
      if (AL.reloadSongs) AL.reloadSongs();
      if (AL.reloadLive) AL.reloadLive();
    } catch (e) { $('se-status').textContent = errorText(e, 'Couldn’t save the song.'); }
  }
  $('se-add').addEventListener('click', () => {
    const row = sectionRow(nextFreeTag('v'), '');
    $('se-sections').append(row);
    orderChips();
    row.querySelector('textarea').focus();
  });
  $('se-save').addEventListener('click', saveSong);
  $('se-close').addEventListener('click', () => { $('song-editor').hidden = true; });
  $('song-editor').addEventListener('keydown', (e) => { if (e.key === 'Escape') { e.stopPropagation(); $('song-editor').hidden = true; } });

  // ----- quick custom slides and messages --------------------------------------------------------------------------
  function openCustom() {
    $('cs-name').value = '';
    $('cs-text').value = '';
    $('cs-status').textContent = '';
    $('custom-dialog').hidden = false;
    $('cs-text').focus();
  }
  async function addCustom(where) {
    const slides = $('cs-text').value.split(/\n\s*\n/).map((s) => s.trim()).filter(Boolean);
    if (!slides.length) { $('cs-status').textContent = 'Type the words for the slide.'; return; }
    $('cs-status').textContent = 'Adding…';
    try {
      const done = await send('custom-slides', { title: $('cs-name').value, slides, where });
      AL.toast('Added “' + done.title + '” to the service');
      $('custom-dialog').hidden = true;
      AL.refreshService();
    } catch (e) { $('cs-status').textContent = errorText(e, 'Couldn’t add the slide.'); }
  }
  $('custom-open').addEventListener('click', openCustom);
  $('cs-next').addEventListener('click', () => addCustom('next'));
  $('cs-end').addEventListener('click', () => addCustom('end'));
  $('cs-close').addEventListener('click', () => { $('custom-dialog').hidden = true; });
  $('custom-dialog').addEventListener('keydown', (e) => { if (e.key === 'Escape') { e.stopPropagation(); $('custom-dialog').hidden = true; } });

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
      { label: 'Band (chord charts)', action: () => $('band-open').click() },
    ]);
  });

  AL.control = { fileMenuItems, editSong, save, loadFileState, fileName: () => fileState.file };
})();
