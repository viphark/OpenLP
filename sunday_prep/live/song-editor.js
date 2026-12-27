// The song editor: words, sections and their order, slide breaks, look, folders, earlier versions, and changing a
// song's words for one service only. OpenLP keeps the song (lib/song_edit.py).
(function () {
  'use strict';
  const AL = window.AbundantLife;
  const { el, toast, api } = AL;
  const { send, errorText, guard } = AL.control;
  const $ = (id) => document.getElementById(id);
  const TYPES = [['v', 'Verse'], ['c', 'Chorus'], ['p', 'Pre-Chorus'], ['b', 'Bridge'], ['i', 'Intro'], ['e', 'Ending'], ['o', 'Other']];
  const nameOf = (tag) => { const t = TYPES.find(([v]) => v === tag[0]); return (t ? t[1] : tag[0].toUpperCase()) + ' ' + tag.slice(1); };
  // OpenLP's own marks for slide breaks, and what the editor shows instead
  const BREAK = '--- new slide ---';
  const SOFT = '--- split here if it’s too long ---';
  const shown = (text) => text.replace(/^\[--\}\{--\]$/gm, BREAK).replace(/^\[---\]$/gm, SOFT);
  const real = (text) => text.replace(/^[ \t]*-{2,}\s*(new slide\s*-{2,})?[ \t]*$/gim, '[--}{--]').replace(/^[ \t]*-{2,}\s*split here[^\n]*$/gim, '[---]');
  const MARKS = [['Bold', 'st'], ['Italic', 'it'], ['Underline', 'u']];
  const COLOURS = [['Red', 'r'], ['Yellow', 'y'], ['Green', 'g'], ['Blue', 'bl'], ['Orange', 'o'], ['Pink', 'pk'], ['White', 'w']];
  let editing = { id: null, item: null, scope: 'library', was: '' };

  // ----- words in a box: every change can be undone with Ctrl/⌘ Z --------------------------------------------------
  function put(area, text, from, to) {
    area.focus();
    if (from !== undefined) area.setSelectionRange(from, to);
    if (!document.execCommand('insertText', false, text)) area.setRangeText(text, area.selectionStart, area.selectionEnd, 'end');
    area.dispatchEvent(new Event('input', { bubbles: true }));
  }
  function putBreak(area, mark) {
    const at = area.selectionStart;
    const before = area.value.slice(0, at);
    const after = area.value.slice(at);
    const from = before.replace(/[ \t]*\n*$/, '').length;
    const to = at + after.match(/^[ \t]*\n*/)[0].length;
    put(area, (from ? '\n' : '') + mark + '\n', from, to);
  }
  function mark(area, tag) {
    const from = area.selectionStart;
    const words = area.value.slice(from, area.selectionEnd);
    put(area, '{' + tag + '}' + words + '{/' + tag + '}');
    const start = from + tag.length + 2;
    area.setSelectionRange(start, start + words.length);
  }

  // ----- the sections -----------------------------------------------------------------------------------------------
  const rows = () => [...$('se-sections').children];
  const tagOf = (row) => row.querySelector('select').value + (row.querySelector('.se-num').value || '1');
  const areaOf = (row) => row.querySelector('textarea');
  function nextFreeTag(letter) {
    const used = new Set(rows().map(tagOf));
    let n = 1;
    while (used.has(letter + n)) n += 1;
    return letter + n;
  }
  const orderNow = () => $('se-order').value.trim().toLowerCase().split(/\s+/).filter(Boolean);
  function setOrder(tags) { $('se-order').value = tags.join(' '); drawOrder(); changed(); }

  function sectionRow(tag, text) {
    const select = el('select', { 'aria-label': 'Kind of section' }, ...TYPES.map(([v, name]) => el('option', { value: v, text: name })));
    select.value = (tag || 'v1')[0];
    const number = el('input', { type: 'number', min: '1', max: '20', value: (tag || 'v1').slice(1) || '1', 'aria-label': 'Number', class: 'se-num' });
    const area = el('textarea', { rows: '4', 'aria-label': 'Words', spellcheck: 'true' });
    area.value = shown(text || '');
    const tool = (label, title, action, cls) => el('button', { class: 'se-tool' + (cls ? ' ' + cls : ''), type: 'button', title, 'aria-label': title,
      onmousedown: (e) => e.preventDefault(), onclick: (e) => action(e.currentTarget) }, label);  // mousedown: the words keep their selection
    const row = el('div', { class: 'se-section' }, el('div', { class: 'se-section-head' }, select, number,
      tool('+ Slide break', 'Start a new slide where the cursor is', () => putBreak(area, BREAK)),
      ...MARKS.map(([name, m]) => tool(name[0], name + ': the words you select', () => mark(area, m), 'se-' + m)),
      el('span', { class: 'se-space' }),
      tool('↑', 'Move this section up', () => shift(row, -1)), tool('↓', 'Move this section down', () => shift(row, 1)),
      tool('⋯', 'More for this section', (at) => sectionMenu(at, row, area)),
      tool('Remove', 'Remove this section', () => removeRow(row))), area);
    let old = tagOf(row);
    const renamed = () => {
      const now = tagOf(row);
      // the order follows the new name, unless another section already has it
      if (now !== old && !rows().some((r) => r !== row && tagOf(r) === now)) $('se-order').value = orderNow().map((t) => (t === old ? now : t)).join(' ');
      old = now;
      drawOrder();
      changed();
    };
    select.addEventListener('change', () => { number.value = '1'; number.value = nextNumber(row, select.value); renamed(); });
    number.addEventListener('change', renamed);
    const fit = () => { area.rows = Math.min(16, Math.max(3, area.value.split('\n').length + 1)); };
    area.addEventListener('input', () => { fit(); changed(); });
    fit();
    return row;
  }
  function nextNumber(row, letter) {
    const used = new Set(rows().filter((r) => r !== row).map(tagOf));
    let n = 1;
    while (used.has(letter + n)) n += 1;
    return String(n);
  }
  function shift(row, by) {
    const all = rows();
    const other = all[all.indexOf(row) + by];
    if (!other) return;
    if (by < 0) other.before(row); else other.after(row);
    areaOf(row).focus();
    drawOrder();
    changed();
  }
  function removeRow(row) {
    const tag = tagOf(row);
    const before = snapshot();
    row.remove();
    $('se-order').value = orderNow().filter((t) => t !== tag).join(' ');
    drawOrder();
    changed();
    say('Removed ' + nameOf(tag) + '.', { label: 'Put it back', action: () => restore(before) });
  }
  function addRow(tag, text, after) {
    const row = sectionRow(tag, text);
    if (after) after.after(row); else $('se-sections').append(row);
    drawOrder();
    changed();
    areaOf(row).focus();
    return row;
  }
  function sectionMenu(at, row, area) {
    const all = rows();
    const next = all[all.indexOf(row) + 1];
    AL.showMenu(at, [
      { label: 'Duplicate this section', action: () => addRow(nextFreeTag(tagOf(row)[0]), area.value, row) },
      { label: 'Cut here into a new section', action: () => {
        const cut = area.selectionStart;
        const rest = area.value.slice(cut).replace(/^\s+/, '');
        const tag = nextFreeTag(tagOf(row)[0]);
        put(area, '', area.value.slice(0, cut).trimEnd().length, area.value.length);
        addRow(tag, rest, row);
        // sung straight after the part it was cut from
        if (orderNow().length) setOrder(orderNow().flatMap((t) => (t === tagOf(row) ? [t, tag] : [t])));
      } },
      { label: 'Join with the next section', disabled: !next, action: () => {
        const text = areaOf(next).value;
        const gone = tagOf(next);
        put(area, '\n' + BREAK + '\n' + text, area.value.trimEnd().length, area.value.length);
        next.remove();
        setOrder(orderNow().filter((t) => t !== gone));
      } },
      { label: 'Slide break only if it’s too long', action: () => putBreak(area, SOFT) },
      'sep', { heading: 'Colour the words you select' },
      ...COLOURS.map(([name, m]) => ({ label: name, action: () => mark(area, m) })),
      { label: 'Take the colours and styles off', action: () => put(area, area.value.replace(/\{\/?[a-z]{1,3}\}/g, ''), 0, area.value.length) },
    ]);
  }

  // ----- the order: chips that can be dragged, moved with the arrow keys or taken out ----------------------------------
  function drawOrder() {
    const have = rows().map(tagOf);
    const order = orderNow();
    $('se-order-now').replaceChildren(...order.map((t, i) => {
      const move = (to) => {
        if (to < 0 || to >= order.length) return;
        const list = orderNow();
        list.splice(to, 0, list.splice(i, 1)[0]);
        setOrder(list);
        const chip = $('se-order-now').children[to];
        if (chip) chip.focus();
      };
      return el('span', { class: 'se-chip se-chip-' + t[0] + (have.includes(t) ? '' : ' missing'), role: 'listitem', tabindex: '0', draggable: 'true',
        title: nameOf(t) + (have.includes(t) ? '' : ': there is no such section') + ' · drag it, or use ← →; Delete takes it out',
        ondragstart: (e) => { drawOrder.from = i; e.dataTransfer.setData('text/plain', t); e.dataTransfer.effectAllowed = 'move'; },
        ondragover: (e) => { if (drawOrder.from !== undefined) e.preventDefault(); },
        ondrop: (e) => {
          e.preventDefault();
          if (drawOrder.from === undefined) return;
          const list = orderNow();
          list.splice(i, 0, list.splice(drawOrder.from, 1)[0]);
          drawOrder.from = undefined;
          setOrder(list);
        },
        ondragend: () => { drawOrder.from = undefined; },
        onkeydown: (e) => {
          if (e.key === 'ArrowLeft' || e.key === 'ArrowRight') { e.preventDefault(); move(i + (e.key === 'ArrowLeft' ? -1 : 1)); }
          if (e.key === 'Delete' || e.key === 'Backspace') { e.preventDefault(); setOrder(order.filter((x, n) => n !== i)); }
        } }, t.toUpperCase(), el('button', { type: 'button', tabindex: '-1', 'aria-label': 'Take ' + t.toUpperCase() + ' out of the order', text: '×', onclick: () => setOrder(order.filter((x, n) => n !== i)) }));
    }));
    $('se-order-chips').replaceChildren(...[...new Set(have)].map((t) => el('button', { class: 'chip small', type: 'button', text: '+ ' + t.toUpperCase(), title: 'Sing ' + nameOf(t) + ' next',
      onclick: () => setOrder([...orderNow(), t]) })),
    el('button', { class: 'link-btn small', type: 'button', text: 'Once each, from the top', onclick: () => setOrder(have) }),
    order.length ? el('button', { class: 'link-btn small', type: 'button', text: 'Clear the order', onclick: () => setOrder([]) }) : null);
  }

  // ----- the slides it makes, cut by OpenLP itself ------------------------------------------------------------------------
  function changed() {
    clearTimeout(changed.timer);
    if ($('se-show').checked && !$('song-editor').hidden) changed.timer = setTimeout(preview, 700);
  }
  async function preview() {
    const box = $('se-preview');
    box.hidden = !$('se-show').checked;
    if (box.hidden) return;
    const asked = preview.asked = {};
    try {
      const { slides } = await send('song-edit/preview', { sections: sections(), order: $('se-order').value, theme: $('se-theme').value });
      if (asked !== preview.asked) return;
      box.replaceChildren(el('div', { class: 'muted', text: slides.length + (slides.length === 1 ? ' slide' : ' slides') }),
        ...slides.map((s) => el('div', { class: 'se-slide' }, el('span', { class: 'se-slide-tag', text: s.tag }), el('span', { text: s.text }))));
    } catch (e) { if (asked === preview.asked) box.replaceChildren(el('p', { class: 'muted', text: 'The slides appear here: ' + errorText(e, 'there are no words yet') })); }
  }

  // ----- the whole form ------------------------------------------------------------------------------------------------------
  const sections = () => rows().map((row) => ({ tag: tagOf(row), text: real(areaOf(row).value) }));
  const folders = () => [...$('se-folders').querySelectorAll('input:checked')].map((n) => n.value);
  function snapshot() {
    return { title: $('se-name').value, alternate: $('se-alt').value, authors: $('se-authors').value.split(',').map((a) => a.trim()).filter(Boolean),
      ccli: $('se-ccli').value, copyright: $('se-copy').value, theme: $('se-theme').value, comments: $('se-comments').value, folders: folders(),
      order: orderNow().join(' '), sections: sections() };
  }
  function restore(song) {
    $('se-name').value = song.title || '';
    $('se-alt').value = song.alternate || '';
    $('se-authors').value = (song.authors || []).join(', ');
    $('se-ccli').value = song.ccli || '';
    $('se-copy').value = song.copyright || '';
    $('se-comments').value = song.comments || '';
    $('se-order').value = song.order || '';
    const themes = song.themes || [...$('se-theme').options].map((o) => o.value).filter(Boolean);
    $('se-theme').replaceChildren(el('option', { value: '', text: 'Same as the rest' }), ...themes.map((t) => el('option', { value: t, text: t, selected: t === song.theme })));
    const all = [...new Set([...AL.songFolders(), ...(song.folders || [])])];
    $('se-folders').replaceChildren(...(all.length ? all.map((f) => el('label', { class: 'lp-check' }, el('input', { type: 'checkbox', value: f, checked: (song.folders || []).includes(f) }), f))
      : [el('span', { class: 'muted', text: 'none yet (New folder in Libraries makes one)' })]));
    $('se-sections').replaceChildren(...(song.sections || []).map((s) => sectionRow(s.tag, s.text)));
    drawOrder();
    changed();
  }
  const isChanged = () => !editing.loading && JSON.stringify(snapshot()) !== editing.was;
  function say(text, ...choices) {
    $('se-status').replaceChildren(document.createTextNode(text + ' '), ...choices.map((c) => el('button', { class: 'link-btn small', type: 'button', text: c.label, onclick: () => { $('se-status').textContent = ''; c.action(); } })));
  }
  function scopeChanged() {
    const here = editing.scope === 'here';
    $('se-scope').hidden = !editing.item;
    $('se-scope').querySelectorAll('input').forEach((n) => { n.checked = n.value === editing.scope; });
    $('se-library-words').hidden = !(here && editing.own);
    $('se-details').hidden = here;
    $('se-title').textContent = !editing.id ? 'New song' : here ? 'Words for this service only' : 'Edit song';
    $('se-save').textContent = here ? 'Save for this service' : 'Save song';
    $('se-save-add').hidden = !!editing.id;
    $('se-more').hidden = here;
  }

  // editSong(id, { item, onlyHere }): a library song (or null for a new one), from a place in the service or not
  async function editSong(id, from) {
    from = from || {};
    editing = { id: id || null, item: from.item || null, scope: from.onlyHere ? 'here' : 'library', own: false, was: '', loading: true, versions: 0 };
    const now = editing;
    $('song-editor').querySelectorAll('.leave-bar').forEach((n) => n.remove());
    $('se-paste').hidden = true;
    $('se-paste-open').setAttribute('aria-expanded', 'false');
    $('se-paste-text').value = '';
    $('se-preview').replaceChildren();
    $('se-preview').hidden = !$('se-show').checked;
    const folder = AL.libraryFolder();
    restore({ sections: id ? [] : [{ tag: 'v1', text: '' }, { tag: 'c1', text: '' }], themes: [], folders: !id && AL.songFolders().includes(folder) ? [folder] : [] });
    scopeChanged();
    say(id ? 'Loading…' : '');
    $('song-editor').hidden = false;
    if (id) { if (!await loadSong(now)) return; } else {
      api('/api/sunday-prep/song-edit/themes').then((data) => { if (editing === now) $('se-theme').append(...data.themes.map((t) => el('option', { value: t, text: t }))); }).catch(() => {});
      say('');
    }
    if (editing !== now) return;
    now.loading = false;
    now.was = JSON.stringify(snapshot());
    (now.scope === 'here' && rows()[0] ? areaOf(rows()[0]) : $('se-name')).focus();
  }
  async function loadSong(now) {
    let song;
    try { song = await api('/api/sunday-prep/song-edit/' + now.id + (now.item ? '?item=' + encodeURIComponent(now.item) : '')); } catch (e) {
      if (editing === now) say(e.reason ? 'Couldn’t load the song: ' + e.reason : 'Couldn’t load the song.');
      return false;
    }
    if (editing !== now || $('song-editor').hidden) return false;
    now.own = !!song.own_words;
    if (now.own && now.scope === 'library') {  // the library's own words, not this service's
      try { song = Object.assign({}, await api('/api/sunday-prep/song-edit/' + now.id)); } catch (e) { say('Couldn’t load the song.'); return false; }
    }
    now.versions = song.versions || 0;
    restore(song);
    scopeChanged();
    say(now.own && now.scope === 'library' ? 'In this service the song has its own words, and keeps them.' : '');
    return true;
  }
  $('se-scope').addEventListener('change', async (e) => {
    const kept = isChanged() ? snapshot() : null;  // words typed already go along to the other place
    editing.scope = e.target.value;
    const now = editing;
    now.loading = true;
    if (!await loadSong(now)) return;
    now.loading = false;
    now.was = JSON.stringify(snapshot());
    if (kept) { const all = snapshot(); restore(Object.assign(all, { sections: kept.sections, order: kept.order })); }
  });
  $('se-library-words').addEventListener('click', async () => {
    try {
      await send('song-edit/library-words', { item: editing.item });
      done('The library’s words are back');
    } catch (e) { say(errorText(e, 'Couldn’t do that.')); }
  });
  function done(message) {
    $('song-editor').hidden = true;
    toast(message);
    if (AL.reloadSongs) AL.reloadSongs();
    if (AL.reloadLive) AL.reloadLive();
  }

  let saving = false;
  async function save(options) {
    if (saving || editing.loading) return;
    options = options || {};
    const now = editing;
    const here = now.scope === 'here';
    const body = Object.assign(snapshot(), { id: now.id, allow_duplicate: !!options.duplicate }, here ? { only_here: now.item } : {});
    say('Saving…');
    saving = true;
    try {
      const saved = await send('song-edit', body);
      if (saved.duplicate) {
        say('There is already a song called “' + saved.duplicate[0] + '”.', { label: 'Save this one as well', action: () => save({ add: options.add, duplicate: true }) });
        return;
      }
      let added = '';
      if (options.add) {
        const place = AL.placeNext();
        await AL.post('/api/sunday-prep/add', { plugin: 'songs', id: saved.id, where: place.where });
        added = ' and added it ' + place.words;
      }
      done('Saved “' + saved.title + '”' + (here ? ' for this service only' : now.id ? '. The service and screen use the new words.' : added || ' to the song library.'));
    } catch (e) { say(errorText(e, 'Couldn’t save the song.')); } finally { saving = false; }
  }

  // ----- pasted words, earlier versions, deleting --------------------------------------------------------------------------------
  $('se-paste-open').addEventListener('click', () => {
    $('se-paste').hidden = !$('se-paste').hidden;
    $('se-paste-open').setAttribute('aria-expanded', String(!$('se-paste').hidden));
    if (!$('se-paste').hidden) $('se-paste-text').focus();
  });
  $('se-paste-go').addEventListener('click', async () => {
    const before = snapshot();
    try {
      const got = await send('song-edit/split', { text: $('se-paste-text').value, chords: $('se-paste-chords').checked });
      restore(Object.assign({}, before, { sections: got.sections, order: got.order, title: before.title || got.title,
        authors: before.authors.length ? before.authors : got.authors, ccli: before.ccli || got.ccli, copyright: before.copyright || got.copyright }));
      $('se-paste').hidden = true;
      $('se-paste-open').setAttribute('aria-expanded', 'false');
      say('Cut into ' + got.sections.length + ' sections: check them before you save.' + (got.notes && got.notes.length ? ' ' + got.notes.join(' ') : ''), { label: 'Undo', action: () => restore(before) });
    } catch (e) { say(errorText(e, 'Couldn’t read those words.')); }
  });
  const when = (text) => { const d = new Date(text); return isNaN(d) ? text : d.toLocaleString([], { day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit' }); };
  async function versionsMenu() {
    try {
      const { versions } = await api('/api/sunday-prep/song-edit/' + editing.id + '/versions');
      AL.showMenu($('se-more'), [{ heading: 'The song before it was changed' }, ...versions.map((v) => ({ label: when(v.saved), note: v.sections.length + ' sections', action: () => {
        const before = snapshot();
        restore(Object.assign({}, v, { themes: undefined }));
        say('This is how the song was on ' + when(v.saved) + '. Save the song to keep it.', { label: 'Undo', action: () => restore(before) });
      } }))]);
    } catch (e) { say('Couldn’t load the earlier versions.'); }
  }
  async function deletedMenu(anchor) {
    try {
      const { songs } = await api('/api/sunday-prep/songs-deleted');
      AL.showMenu(anchor, [{ heading: songs.length ? 'Bring back a deleted song' : 'No songs were deleted from ALLive' }, ...songs.slice(0, 60).map((s) => ({ label: s.title, note: when(s.deleted), action: () => bringBack(s) }))]);
    } catch (e) { toast('Couldn’t load the deleted songs'); }
  }
  async function bringBack(song) {
    try {
      await send('songs-deleted', { index: song.index });
      toast('“' + song.title + '” is back in the library');
      if (AL.reloadSongs) AL.reloadSongs();
    } catch (e) { toast(errorText(e, 'Couldn’t bring it back.')); }
  }
  function deleteSong(id, title, anchor) {
    AL.showMenu(anchor || $('lib-new'), [{ heading: 'Delete “' + title + '” from the song library?' },
      { label: 'Delete the song', action: async () => {
        try {
          await send('song-delete', { id });
          $('song-editor').hidden = true;
          toast('Deleted “' + title + '”', { label: 'Undo', action: async () => { const { songs } = await api('/api/sunday-prep/songs-deleted'); const s = songs.find((x) => x.title === title); if (s) bringBack(s); } });
          if (AL.reloadSongs) AL.reloadSongs();
        } catch (e) { toast(errorText(e, 'Couldn’t delete the song.')); }
      } }, { label: 'Keep it' }]);
  }
  $('se-more').addEventListener('click', (e) => {
    e.stopPropagation();
    const at = e.currentTarget;
    AL.showMenu(at, editing.id ? [
      { label: 'Earlier versions…', disabled: !editing.versions, note: editing.versions ? String(editing.versions) : 'none yet', action: () => setTimeout(versionsMenu) },
      { label: 'Make a copy of this song', action: () => { editing.id = editing.item = null; editing.scope = 'library'; $('se-name').value += ' (copy)'; scopeChanged(); say('This is a copy now: give it a name and save it.'); } },
      'sep', { label: 'Delete this song…', action: () => setTimeout(() => deleteSong(editing.id, $('se-name').value, at)) },
    ] : [{ label: 'Bring back a deleted song…', action: () => setTimeout(() => deletedMenu(at)) }]);
  });

  $('se-add').addEventListener('click', () => addRow(nextFreeTag('v'), ''));
  $('se-add-chorus').addEventListener('click', () => addRow(nextFreeTag('c'), ''));
  $('se-add-other').addEventListener('click', (e) => { e.stopPropagation(); AL.showMenu(e.currentTarget, TYPES.slice(2).map(([v, name]) => ({ label: name, action: () => addRow(nextFreeTag(v), '') }))); });
  $('se-order').addEventListener('input', () => { drawOrder(); changed(); });
  $('se-theme').addEventListener('change', changed);
  try { $('se-show').checked = localStorage.getItem('al-song-slides') !== 'off' && window.innerWidth > 900; } catch (e) { /* off */ }
  $('se-show').addEventListener('change', () => { try { localStorage.setItem('al-song-slides', $('se-show').checked ? 'on' : 'off'); } catch (e) { /* this time only */ } preview(); });
  $('se-save').addEventListener('click', () => save());
  $('se-save-add').addEventListener('click', () => save({ add: true }));
  const leave = guard($('song-editor'), { changed: isChanged, save, close: () => { $('song-editor').hidden = true; } });
  $('se-close').addEventListener('click', leave);
  $('song-editor').addEventListener('keydown', (e) => {
    if ((e.metaKey || e.ctrlKey) && !e.shiftKey && !e.altKey && e.key.toLowerCase() === 's') { e.preventDefault(); e.stopPropagation(); save(); }
  });

  Object.assign(AL.control, { editSong, deleteSong, deletedSongs: deletedMenu });
})();
