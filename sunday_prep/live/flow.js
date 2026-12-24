// Changing the service flow: picking several items, dragging items and whole sections (mouse, finger or pen), undo and
// redo, names, notes and minutes, parts without slides, duplicating, and copying from another service.
// OpenLP makes the change (lib/flow.py); app.js draws the list.
(function () {
  'use strict';
  const AL = window.AbundantLife;
  const { state, el, toast, post, api } = AL;
  const $ = (id) => document.getElementById(id);
  const MAC = /Mac|iPhone|iPad/.test(navigator.platform);
  const UNDO_KEY = MAC ? '⌘Z' : 'Ctrl+Z';
  const REDO_KEY = MAC ? '⇧⌘Z' : 'Ctrl+Y';
  const PARTS = ['Prayer', 'Opening prayer', 'Greeting', 'Welcome', 'Tithes & Offering', 'Communion', 'Testimony', 'Notices',
    'Baptism', 'Altar call', 'Benediction', 'Lunch'];
  const picks = new Set();  // ids of the items picked, in no order
  let lastPick = null;
  let picking = false;  // "Select items" (touch): a tap picks instead of previewing
  let past = { undo: null, redo: null };
  const named = (id) => { const item = state.service.find((i) => i.id === id); return item ? AL.cleanTitle(item.title) : ''; };
  const many = (n, what) => n + ' ' + what + (n === 1 ? '' : 's');

  // a presenter (their own PIN) moves slides only; someone watching changes nothing
  const mayChange = () => !/role-(viewer|presenter)/.test(document.documentElement.className);

  // ----- asking OpenLP ------------------------------------------------------------------------------------------------
  // Returns what changed, or null after saying what went wrong
  async function run(action, data, quiet) {
    try {
      const done = await post('/api/sunday-prep/flow', Object.assign({ action }, data));
      if (done && done.history) { past = done.history; }
      AL.refreshService();
      if (!quiet && done && done.lost && done.lost.length) {
        toast('Nothing is left under “' + done.lost.join('”, “') + '”, so that heading is gone', undoChoice());
      }
      return done;
    } catch (e) {
      if (e.message !== 'login') toast(e.reason ? 'Couldn’t do that: ' + e.reason : 'OpenLP did not respond');
      AL.refreshService();
      return null;
    }
  }
  function undoChoice() { return { label: 'Undo', action: undo }; }
  async function undo() {
    const done = await run('undo', {}, true);
    if (done) toast('Undone: ' + done.undone, { label: 'Redo', action: redo });
  }
  async function redo() {
    const done = await run('redo', {}, true);
    if (done) toast('Done again: ' + done.redone, undoChoice());
  }
  // Adding, sections and loops are steps as well: ask what Undo would do whenever the service changes
  async function loadHistory() {
    try { past = (await api('/api/sunday-prep/flow')).history || past; drawBar(); } catch (e) { /* keep the last */ }
  }
  window.addEventListener('al-service', () => { clearTimeout(loadHistory.timer); loadHistory.timer = setTimeout(loadHistory, 150); });

  // ----- picking several ------------------------------------------------------------------------------------------------
  function picked() { return state.service.filter((i) => picks.has(i.id)).map((i) => i.id); }
  function isPicked(id) { return picks.has(id); }
  function clearPicks() { picks.clear(); lastPick = null; picking = false; AL.renderFlow(); }
  // true when the click was for picking, so it doesn't preview
  function click(e, id) {
    if (!mayChange()) return false;
    if (e.shiftKey && lastPick && state.service.some((i) => i.id === lastPick)) {
      const a = state.service.findIndex((i) => i.id === lastPick);
      const b = state.service.findIndex((i) => i.id === id);
      state.service.slice(Math.min(a, b), Math.max(a, b) + 1).forEach((i) => picks.add(i.id));
    } else if (e.metaKey || e.ctrlKey || picking || e.shiftKey) {
      if (picks.has(id)) picks.delete(id); else picks.add(id);
      lastPick = id;
    } else {
      if (picks.size) clearPicks();
      return false;
    }
    AL.renderFlow();
    return true;
  }
  async function remove(ids, what) {
    const wasLive = ids.includes(state.liveId);
    ids.forEach((id) => picks.delete(id));
    const done = await run('remove', { ids }, true);
    if (!done) return;
    const gone = done.lost.length ? ' and the empty heading “' + done.lost.join('”, “') + '”' : '';
    toast('Removed ' + (what || many(ids.length, 'item')) + gone + (wasLive ? ' (still on the projector until you move on)' : ''), undoChoice());
  }
  function removePicked() {
    const ids = picked();
    if (!ids.length) return;
    if (ids.includes(state.liveId)) {
      const after = state.service.slice(state.service.findIndex((i) => i.id === state.liveId) + 1).find((i) => !picks.has(i.id));
      state.removedLive = { id: state.liveId, nextId: after ? after.id : null };
    }
    remove(ids);
    picking = false;
  }

  // ----- the bar under the list ------------------------------------------------------------------------------------------
  function drawBar() {
    const bar = $('flow-bar');
    const ids = picked();
    const button = (label, title, action, off, cls) => el('button', { class: 'fb' + (cls ? ' ' + cls : ''), type: 'button', title, 'aria-label': title, disabled: off,
      onclick: (e) => { e.stopPropagation(); action(e.currentTarget); } }, label);
    if (ids.length || picking) {
      bar.replaceChildren(el('span', { class: 'fb-count', role: 'status', text: ids.length ? ids.length + ' picked' : 'Tap the items' }),
        button('Move…', 'Move these items to another place', (at) => moveMenu(at, ids), !ids.length),
        button('Duplicate', 'Duplicate these items', () => run('duplicate', { ids }), !ids.length),
        button('Remove', 'Remove these items from the service', removePicked, !ids.length),
        button('Done', 'Stop picking items', clearPicks, false, 'fb-done'));
      return;
    }
    bar.replaceChildren(
      button('+ Part', 'Add a part without slides: a prayer, an offering, a greeting', () => openPart()),
      button('↶', past.undo ? 'Undo: ' + past.undo + ' (' + UNDO_KEY + ')' : 'Nothing to undo', undo, !past.undo, 'fb-icon fb-undo'),
      button('↷', past.redo ? 'Redo: ' + past.redo + ' (' + REDO_KEY + ')' : 'Nothing to redo', redo, !past.redo, 'fb-icon fb-redo'),
      button('Select', 'Pick several items to move, duplicate or remove (or Ctrl/⌘-click them)', () => { picking = true; AL.renderFlow(); }, !state.service.length),
      button('Copy from…', 'Copy items from another service', openCopy));
  }
  function drawn() {
    for (const id of picks) if (!state.service.some((i) => i.id === id)) picks.delete(id);
    drawBar();
  }

  // ----- menus --------------------------------------------------------------------------------------------------------------
  // The sections, as places to move things to: [{ title, first, last }]
  function sections() {
    const out = [];
    let key = null;
    for (const item of state.service) {
      const group = AL.groupOf(item.id);
      if (group !== key) { key = group; out.push({ title: item.section || 'Start', first: item, items: [] }); }
      out[out.length - 1].items.push(item);
    }
    return out;
  }
  function moveMenu(anchor, ids, at) {
    const items = [{ heading: 'Move ' + (ids.length === 1 ? named(ids[0]) : many(ids.length, 'item')) + ' to' },
      { label: 'The top', action: () => run('move', { ids, before: state.service[0].id, under: true }) }];
    sections().forEach((section, n, all) => {
      const next = all[n + 1];
      items.push({ label: 'End of ' + section.title, action: () => run('move', { ids, before: next ? next.first.id : null }) });
    });
    AL.showMenu(anchor, items, at);
  }
  function editSong(item, only) { AL.control.editSong(item.edit_id, { item: item.id, onlyHere: only }); }
  function menu(item, row) {
    const place = () => { const r = row.isConnected ? row.getBoundingClientRect() : { left: 40, bottom: 80 }; return { x: r.left + 24, y: r.bottom }; };
    if (picks.size > 1 && picks.has(item.id)) {
      const ids = picked();
      return [{ heading: many(ids.length, 'item') + ' picked' }, { label: 'Move to…', action: () => setTimeout(() => moveMenu(null, ids, place())) },
        { label: 'Duplicate', action: () => run('duplicate', { ids }) }, { label: 'Remove from the service', action: removePicked },
        'sep', { label: 'Stop picking', action: clearPicks }];
    }
    const items = [{ heading: AL.cleanTitle(item.title) }, { text: 'Show now', action: () => AL.goLive(item.id, 0) }];
    if (!mayChange()) return items;
    if (item.kind === 'bible') {
      items.push({ text: 'Edit Bible slides…', action: () => window.AbundantBible && window.AbundantBible.editItem(item.id) });
      if (item.our_bible) items.push({ text: 'Change verses or version…', action: () => window.AbundantBible.repick(item.id) });
    } else if (item.kind === 'song' && item.edit_id) {
      items.push({ text: 'Edit song…', action: () => editSong(item, false) });
      items.push({ text: item.own_words ? 'Edit this service’s own words…' : 'Change the words for this service only…', action: () => editSong(item, true) });
    } else if (item.kind === 'custom' && item.edit_id) {
      items.push({ text: 'Edit slides…', action: () => AL.control.editCustom(item.edit_id) });
    } else if (item.kind === 'video') {
      items.push({ text: 'Loop this video', checked: !!item.loop_video, action: () => AL.setVideoLoop(item, !item.loop_video) });
    }
    items.push({ text: 'Name, notes and words…', action: () => openItem(item) }, 'sep',
      { text: 'Add things after this', checked: state.addAfter === item.id, action: () => { state.addAfter = state.addAfter === item.id ? null : item.id; AL.renderFlow(); } },
      { text: 'Duplicate', action: () => run('duplicate', { ids: [item.id] }) },
      { text: 'Move to…', action: () => setTimeout(() => moveMenu(null, [item.id], place())) },
      { text: 'Pick several…', action: () => { picking = true; picks.add(item.id); lastPick = item.id; AL.renderFlow(); } },
      { text: item.section_break && state.customSections ? 'Edit this section…' : 'New section here…', action: () => AL.openSections(item.id, true) },
      'sep', { text: 'Remove from the service', action: () => AL.askRemove(item, row.isConnected ? row : document.querySelector('#flow .flow-item[data-id="' + CSS.escape(item.id) + '"]')) });
    return items;
  }
  // the extra lines of a heading's menu
  function sectionItems(first, key) {
    if (!mayChange()) return [];
    const inside = AL.groupItems(key);
    const all = sections();
    const at = all.findIndex((s) => s.first.id === key);
    const ids = inside.map((i) => i.id);
    return [
      { label: 'Move section up', disabled: at <= 0, action: () => moveSection(key, at > 0 ? all[at - 1].first.id : null) },
      { label: 'Move section down', disabled: at < 0 || at >= all.length - 1, action: () => moveSection(key, all[at + 2] ? all[at + 2].first.id : null) },
      { label: 'Add things to the end of this section', action: () => { state.addAfter = ids[ids.length - 1]; AL.renderFlow(); } },
      { label: 'Pick everything in it', action: () => { ids.forEach((id) => picks.add(id)); AL.renderFlow(); } },
      { label: 'Remove the section and its ' + many(ids.length, 'item'), action: () => (state.customSections
        ? run('remove-section', { id: key }, true).then((done) => done && toast('Removed “' + first.section + '” and ' + many(done.removed, 'item'), undoChoice()))
        : remove(ids, 'the section')) }];
  }
  // With the operator's own headings the heading goes along; guessed headings follow the items by themselves
  function moveSection(key, beforeKey) {
    if (state.customSections) return run('move-section', { id: key, before: beforeKey });
    return run('move', { ids: AL.groupItems(key).map((i) => i.id), before: beforeKey });
  }

  // ----- dragging (mouse anywhere on the row; finger or pen on the grip) ----------------------------------------------------
  const flow = $('flow');
  let drag = null;
  flow.addEventListener('pointerdown', (e) => {
    if (e.button !== 0 || !mayChange() || e.target.closest('.del, .more, .fh-more, .add-here, .empty')) return;
    if (e.pointerType !== 'mouse' && !e.target.closest('.grip, .fh-chev')) return;
    const node = e.target.closest('.flow-item, .flow-head');
    if (!node) return;
    drag = { x: e.clientX, y: e.clientY, node, head: node.classList.contains('flow-head'), id: node.dataset.id || node.dataset.key, on: false, pointer: e.pointerId };
  });
  function startDrag() {
    drag.on = true;
    state.dragging = true;
    drag.ids = drag.head ? AL.groupItems(drag.id).map((i) => i.id) : isPicked(drag.id) ? picked() : [drag.id];
    const label = drag.head ? 'Section: ' + drag.node.querySelector('.fh-title').textContent : drag.ids.length > 1 ? many(drag.ids.length, 'item') : named(drag.id);
    drag.ghost = el('div', { class: 'drag-ghost', text: label });
    document.body.append(drag.ghost);
    document.body.classList.add('dragging-flow');
    flow.querySelectorAll('.flow-item').forEach((r) => r.classList.toggle('dragging', drag.ids.includes(r.dataset.id)));
    if (drag.head) drag.node.classList.add('dragging');
    drag.scroll = setInterval(() => {  // near the top or bottom edge the list scrolls
      const box = flow.getBoundingClientRect();
      if (drag.y < box.top + 24) flow.scrollTop -= 10; else if (drag.y > box.bottom - 24) flow.scrollTop += 10;
    }, 30);
  }
  function dropPlace(e) {
    AL.clearDropMarks();
    drag.place = null;
    const under = document.elementFromPoint(e.clientX, e.clientY);
    if (!under || !under.closest('.flow-panel')) return;
    let node = under.closest('.flow-item, .flow-head');
    if (!node) {  // the empty space under the last row
      const rows = flow.querySelectorAll('.flow-item, .flow-head');
      node = rows[rows.length - 1];
      if (!node || e.clientY < node.getBoundingClientRect().bottom) return;
    }
    if (drag.head) {  // a whole section goes before or after another section
      const key = node.dataset.key || AL.groupOf(node.dataset.id);
      if (key === drag.id) return;
      const all = sections();
      const at = all.findIndex((s) => s.first.id === key);
      const last = all[at].items[all[at].items.length - 1].id;
      const rows = [flow.querySelector('.flow-head[data-key="' + CSS.escape(key) + '"]'), flow.querySelector('.flow-item[data-id="' + CSS.escape(last) + '"]')];
      const top = (rows[0] || node).getBoundingClientRect().top;
      const bottom = (rows[1] || rows[0] || node).getBoundingClientRect().bottom;
      const after = e.clientY > (top + bottom) / 2;
      (after ? rows[1] || rows[0] || node : rows[0] || node).classList.add(after ? 'drop-after' : 'drop-before');
      drag.place = { before: after ? (all[at + 1] ? all[at + 1].first.id : null) : key };
      if (drag.place.before === drag.id) drag.place = null;
      return;
    }
    const box = node.getBoundingClientRect();
    const after = e.clientY > box.top + box.height / 2;
    const id = node.dataset.id || node.dataset.key;
    if (drag.ids.includes(id) && !node.dataset.key) return;
    node.classList.add(after ? 'drop-after' : 'drop-before');
    if (node.dataset.key) drag.place = { before: id, under: after };  // just under a heading, or at the end of the section above it
    else if (after) {
      const next = state.service[state.service.findIndex((i) => i.id === id) + 1];
      drag.place = { before: next ? next.id : null };
    } else drag.place = { before: id, under: true };
  }
  function endDrag(drop) {
    const was = drag;
    drag = null;
    if (!was || !was.on) return;
    clearInterval(was.scroll);
    was.ghost.remove();
    document.body.classList.remove('dragging-flow');
    AL.clearDropMarks();
    flow.querySelectorAll('.dragging').forEach((n) => n.classList.remove('dragging'));
    state.dragging = false;
    // the click that ends a drag must not preview the item or fold the section
    const swallow = (e) => { e.stopPropagation(); e.preventDefault(); };
    window.addEventListener('click', swallow, { capture: true, once: true });
    setTimeout(() => window.removeEventListener('click', swallow, { capture: true }), 50);
    if (drop && was.place) {
      if (was.head) moveSection(was.id, was.place.before); else run('move', Object.assign({ ids: was.ids }, was.place));
    } else if (state.drawAfterDrag) AL.renderFlow();
    state.drawAfterDrag = false;
  }
  window.addEventListener('pointermove', (e) => {
    if (!drag || e.pointerId !== drag.pointer) return;
    if (!drag.on) {
      if (Math.hypot(e.clientX - drag.x, e.clientY - drag.y) < 5) return;
      if (!drag.node.isConnected) { drag = null; return; }
      startDrag();
    }
    e.preventDefault();
    drag.y = e.clientY;
    drag.ghost.style.transform = 'translate(' + (e.clientX + 12) + 'px,' + (e.clientY + 8) + 'px)';
    dropPlace(e);
  });
  window.addEventListener('pointerup', (e) => { if (drag && e.pointerId === drag.pointer) endDrag(true); });
  window.addEventListener('pointercancel', () => endDrag(false));
  window.addEventListener('blur', () => endDrag(false));

  // ----- keys ------------------------------------------------------------------------------------------------------------------
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape' && drag && drag.on) { e.stopPropagation(); endDrag(false); return; }
    const typing = /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement && document.activeElement.tagName) || (document.activeElement && document.activeElement.isContentEditable);
    if (typing || !mayChange() || document.querySelector('.find:not([hidden])') || (window.AbundantBible && window.AbundantBible.isOpen())) return;
    const key = e.key.toLowerCase();
    if ((e.metaKey || e.ctrlKey) && !e.altKey && (key === 'z' || (key === 'y' && !MAC))) {
      e.preventDefault();
      if (key === 'y' || e.shiftKey) { if (past.redo) redo(); else toast('Nothing to redo'); }
      else if (past.undo) undo(); else toast('Nothing to undo in the service flow');
    } else if (e.key === 'Escape' && (picks.size || picking) && $('menu').hidden) { e.stopImmediatePropagation(); clearPicks(); }
  }, true);

  // ----- a new part, and an item's name, notes, minutes and theme --------------------------------------------------------------------
  let editing = null;  // the item being changed, or null for a new part
  let place = null;
  $('it-ideas').replaceChildren(...PARTS.map((v) => el('option', { value: v })));
  function openPart() {
    editing = null;
    place = AL.placeNext();
    $('it-heading').textContent = 'New part of the service';
    fillItem({ title: '', minutes: 0, notes: '', cue_shown: false }, true);
    $('it-status').textContent = 'For something without slides. It goes ' + (place.words === 'to the service' ? 'at the end of the service' : place.words) + '.';
    $('it-save').textContent = 'Add';
  }
  async function openItem(item) {
    editing = item;
    $('it-heading').textContent = 'Name, notes and words';
    fillItem(item, item.kind === 'cue');
    $('it-status').textContent = item.renamed ? 'In OpenLP this is “' + AL.cleanTitle(item.own_title) + '”. Empty the name to use that again.' : '';
    $('it-save').textContent = 'Save';
    const themed = ['song', 'custom', 'cue', 'text'].includes(item.kind);
    $('it-theme-label').hidden = !themed;
    if (!themed) return;
    try {
      const themes = (await api('/api/sunday-prep/song-edit/themes')).themes || [];
      $('it-theme').replaceChildren(el('option', { value: '', text: 'Same as the rest' }), ...themes.map((t) => el('option', { value: t, text: t, selected: t === item.own_theme })));
    } catch (e) { $('it-theme-label').hidden = true; }
  }
  // the words for the MC: a row for each point, with its topic and what to say (speaker-points.js)
  const MOST_WORDS = 20000;
  let wordsBefore = '';  // as they were when the dialog opened: words nobody touched are saved back as they are
  let formatBefore = '';
  const pointRows = () => [...$('it-points').children];
  const readPoints = () => window.SpeakerPoints.format(pointRows().map((row) => ({ topic: row.querySelector('.pt-topic').value, words: row.querySelector('.pt-words').value })));
  function numberPoints() {
    pointRows().forEach((row, i) => {
      const n = 'Point ' + (i + 1);
      row.querySelector('.pt-n').textContent = String(i + 1);
      row.querySelector('.pt-topic').setAttribute('aria-label', n + ': topic');
      row.querySelector('.pt-words').setAttribute('aria-label', n + ': what to say');
      row.querySelector('.pt-up').setAttribute('aria-label', 'Move point ' + (i + 1) + ' up');
      row.querySelector('.pt-up').disabled = i === 0;
      row.querySelector('.pt-del').setAttribute('aria-label', 'Remove point ' + (i + 1));
    });
  }
  const grow = (box) => { box.style.height = 'auto'; box.style.height = Math.min(320, box.scrollHeight + 2) + 'px'; };
  function pointRow(point) {
    const topic = el('input', { class: 'pt-topic', autocomplete: 'off', maxlength: '80', placeholder: 'Topic, e.g. How to give' });
    const words = el('textarea', { class: 'pt-words', rows: '2', placeholder: 'What to say, word for word' });
    const up = el('button', { class: 'chip small pt-up', type: 'button', title: 'Move up', text: '↑' });
    const del = el('button', { class: 'chip small pt-del', type: 'button', title: 'Remove this point', text: '×' });
    const row = el('li', { class: 'pt' }, el('span', { class: 'pt-n', 'aria-hidden': 'true' }), topic, up, del, words);
    topic.value = point.topic;
    words.value = point.words;
    topic.addEventListener('keydown', (e) => { if (e.key === 'Enter' && !e.isComposing) { e.preventDefault(); words.focus(); } });
    words.addEventListener('input', () => grow(words));
    // a whole script pasted into an empty point: a point for each paragraph
    words.addEventListener('paste', (e) => {
      const text = e.clipboardData ? e.clipboardData.getData('text/plain') : '';
      const points = window.SpeakerPoints.parse(text);
      if (words.value.trim() || points.length < 2) return;
      e.preventDefault();
      if (topic.value.trim() && !points[0].topic) points[0].topic = topic.value;
      const rows = points.map(pointRow);
      row.replaceWith(...rows);
      numberPoints();
      rows.forEach((r) => grow(r.querySelector('.pt-words')));
      rows[0].querySelector('.pt-topic').focus();
    });
    up.addEventListener('click', () => { if (row.previousElementSibling) row.previousElementSibling.before(row); numberPoints(); (up.disabled ? topic : up).focus(); });
    del.addEventListener('click', () => {
      const near = row.nextElementSibling || row.previousElementSibling;
      row.remove();
      if (!near) $('it-points').append(pointRow({ topic: '', words: '' }));
      numberPoints();
      (near || pointRows()[0]).querySelector('.pt-topic').focus();
    });
    return row;
  }
  function fillPoints(text) {
    const points = window.SpeakerPoints.parse(text);
    wordsBefore = text;
    $('it-points').replaceChildren(...(points.length ? points : [{ topic: '', words: '' }]).map(pointRow));
    numberPoints();
    formatBefore = readPoints();
  }
  $('it-add-point').addEventListener('click', () => {
    const row = pointRow({ topic: '', words: '' });
    $('it-points').append(row);
    numberPoints();
    row.querySelector('.pt-topic').focus();
  });
  function fillItem(item, cue) {
    $('it-name').value = item.title ? AL.cleanTitle(item.title) : '';
    $('it-minutes').value = item.minutes || '';
    $('it-notes').value = item.notes || '';
    fillPoints(item.speaker || '');
    $('it-show').checked = !!item.cue_shown;
    $('it-show-label').hidden = !cue;
    $('it-theme-label').hidden = true;
    $('item-dialog').hidden = false;
    pointRows().forEach((row) => grow(row.querySelector('.pt-words')));
    $('it-name').focus();
    $('it-name').select();
  }
  $('it-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    const name = $('it-name').value.trim();
    const minutes = Number($('it-minutes').value) || 0;
    const notes = $('it-notes').value;
    const typed = readPoints();
    const speaker = typed === formatBefore ? wordsBefore : typed;
    if (speaker.length > MOST_WORDS) { $('it-status').textContent = 'The words for the MC are too long to save: ' + speaker.length + ' letters, and ' + MOST_WORDS + ' fit.'; return; }
    if (!editing) {
      if (!name) { $('it-status').textContent = 'Type what this part is, e.g. Prayer.'; $('it-name').focus(); return; }
      const done = await run('cue', { title: name, minutes, notes, speaker, show: $('it-show').checked, where: place.where });
      if (done) { $('item-dialog').hidden = true; toast('Added “' + name + '”', undoChoice()); }
      return;
    }
    // the name is only sent when it was changed: "Sunday Prep: Giving loop" stays that in OpenLP
    const fields = { minutes, notes, speaker };
    if (name !== AL.cleanTitle(editing.title)) fields.title = name;
    if (editing.kind === 'cue') fields.show = $('it-show').checked;
    if (!$('it-theme-label').hidden && $('it-theme').value !== (editing.own_theme || '')) fields.theme = $('it-theme').value;
    if (await run('change', { id: editing.id, fields })) $('item-dialog').hidden = true;
  });

  // ----- copy from another service ----------------------------------------------------------------------------------------------------
  const KIND = { song: 'Song', bible: 'Bible', custom: 'Slide', images: 'Pictures', video: 'Video', presentation: 'Presentation', cue: 'Part', other: '' };
  let found = null;
  async function openCopy() {
    let files;
    try { files = (await api('/api/sunday-prep/service-file')).recent.filter((f) => !f.current); } catch (e) { return; }
    if (!files.length) { toast('There are no other services to copy from yet'); return; }
    place = AL.placeNext();
    $('cp-next').textContent = 'Add ' + place.words;
    $('cp-file').replaceChildren(...files.map((f) => el('option', { value: f.id, text: f.name.replace(/\.oszl?$/, '') })));
    $('copy-dialog').hidden = false;
    $('cp-file').focus();
    loadCopy();
  }
  async function loadCopy() {
    const id = $('cp-file').value;
    $('cp-list').replaceChildren(el('p', { class: 'muted', text: 'Looking inside…' }));
    $('cp-status').textContent = '';
    found = null;
    let data;
    try { data = await api('/api/sunday-prep/service-items?id=' + encodeURIComponent(id)); } catch (e) { data = { items: [], error: e.reason || 'that service couldn’t be read' }; }
    if ($('cp-file').value !== id) return;
    found = data;
    $('cp-list').replaceChildren(...data.items.flatMap((item) => [
      item.section ? el('div', { class: 'cp-head', text: item.section.title }) : null,
      el('label', { class: 'cp-item' }, el('input', { type: 'checkbox', value: String(item.index), onchange: countCopy }), el('span', { class: 'sx-kind', text: KIND[item.kind] || '' }), el('span', { text: AL.cleanTitle(item.title) }))]).filter(Boolean));
    if (!data.items.length) $('cp-list').replaceChildren(el('p', { class: 'muted', text: data.error ? 'Couldn’t open it: ' + data.error : 'That service is empty.' }));
    countCopy();
  }
  const chosen = () => [...$('cp-list').querySelectorAll('input:checked')].map((n) => Number(n.value));
  function countCopy() { const n = chosen().length; $('cp-status').textContent = n ? many(n, 'item') + ' chosen' : ''; $('cp-next').disabled = $('cp-end').disabled = !n; }
  async function copy(where) {
    if (!found) return;
    $('cp-status').textContent = 'Copying…';
    const done = await run('copy-from', { file: $('cp-file').value, indexes: chosen(), sections: $('cp-heads').checked, where });
    if (!done) { countCopy(); return; }
    $('copy-dialog').hidden = true;
    toast('Copied ' + many(done.ids.length, 'item') + ' from ' + done.name + (done.failed ? '; ' + many(done.failed, 'item') + ' couldn’t be read' : ''), undoChoice());
  }
  $('cp-file').addEventListener('change', loadCopy);
  $('cp-all').addEventListener('click', () => { $('cp-list').querySelectorAll('input').forEach((n) => { n.checked = true; }); countCopy(); });
  $('cp-none').addEventListener('click', () => { $('cp-list').querySelectorAll('input').forEach((n) => { n.checked = false; }); countCopy(); });
  $('cp-end').addEventListener('click', () => copy('end'));
  $('cp-next').addEventListener('click', () => copy(place.where));
  for (const [dialog, close] of [['item-dialog', 'it-close'], ['copy-dialog', 'cp-close']]) {
    $(close).addEventListener('click', () => { $(dialog).hidden = true; });
    $(dialog).addEventListener('keydown', (e) => { if (e.key === 'Escape') { e.stopPropagation(); $(dialog).hidden = true; } });
  }

  window.AbundantFlow = { run, undo, redo, undoChoice, click, isPicked, picked, removePicked, remove, menu, sectionItems, drawn };
  drawBar();
})();
