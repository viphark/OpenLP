/*
 * Band view: the service's songs with chords, for any phone, tablet or laptop on the church Wi-Fi, and the same page
 * as a single file to practise from at home (the "band pack": the songs are inside it as window.BAND_PACK).
 *
 * Chords are kept in the songs as OpenLP inline chords ("[G]Way maker"). Each musician can transpose and set a
 * capo on their own device; that doesn't change the song for anyone else.
 */
(() => {
  'use strict';
  const $ = (id) => document.getElementById(id);
  const PACK = window.BAND_PACK || null;
  const API = '/api/sunday-prep';
  const store = {
    get(k) { try { return localStorage.getItem(k); } catch (e) { return null; } },
    set(k, v) { try { localStorage.setItem(k, v); } catch (e) { /* private window */ } },
  };
  const el = (tag, attrs = {}, ...children) => {
    const node = document.createElement(tag);
    Object.entries(attrs).forEach(([k, v]) => {
      if (v == null || v === false) return;
      if (k === 'text') node.textContent = v;
      else if (k.startsWith('on')) node.addEventListener(k.slice(2), v);
      else node.setAttribute(k, v === true ? '' : v);
    });
    children.forEach((c) => c != null && node.append(c));
    return node;
  };

  const view = { items: [], now: { item: null, tag: null }, follow: store.get('band.follow') !== 'off', lastPlace: null, editing: null };

  // ----- chords -------------------------------------------------------------------------------------------------
  const SHARP = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B'];
  const FLAT = ['C', 'Db', 'D', 'Eb', 'E', 'F', 'Gb', 'G', 'Ab', 'A', 'Bb', 'B'];
  const FLAT_KEYS = ['F', 'Bb', 'Eb', 'Ab', 'Db', 'Dm', 'Gm', 'Cm', 'Fm', 'Bbm', 'Ebm'];  // F# rather than Gb
  function noteIndex(note) {
    const n = note.replace('♯', '#').replace('♭', 'b');
    let i = SHARP.indexOf(n);
    if (i < 0) i = FLAT.indexOf(n);
    if (i < 0 && n === 'Cb') i = 11;
    if (i < 0 && n === 'Fb') i = 4;
    if (i < 0 && n === 'E#') i = 5;
    if (i < 0 && n === 'B#') i = 0;
    return i;
  }
  function moveNote(note, steps, flats) {
    const i = noteIndex(note);
    if (i < 0) return note;
    return (flats ? FLAT : SHARP)[((i + steps) % 12 + 12) % 12];
  }
  // "D/F#" up 2 -> "E/G#"; anything that isn't a chord is left alone
  function transpose(chord, steps, flats) {
    if (!steps) return chord;
    return chord.replace(/([A-G](?:#|b|♯|♭)?)/g, (m, note, offset, whole) => {
      // only the root and the note after "/" are notes; "add9", "sus", "dim" letters aren't A-G uppercase anyway
      if (offset > 0 && whole[offset - 1] !== '/') return m;
      return moveNote(note, steps, flats);
    });
  }
  const usesFlats = (key) => FLAT_KEYS.includes(key);
  function keyAfter(key, steps) {
    if (!key) return '';
    const minor = /m$/.test(key);
    const root = key.replace(/m$/, '');
    const sharp = moveNote(root, steps, false) + (minor ? 'm' : '');
    const flat = moveNote(root, steps, true) + (minor ? 'm' : '');
    return usesFlats(flat) ? flat : sharp;
  }

  // "[G]Way maker, [D/F#]miracle" -> [{ ch: '', txt: '' }, { ch: 'G', txt: 'Way maker, ' }, ...]
  function segments(line) {
    const parts = String(line).split(/\[([^\]]{1,12})\]/);
    const out = [{ ch: '', txt: parts[0] }];
    for (let i = 1; i < parts.length; i += 2) out.push({ ch: parts[i], txt: parts[i + 1] || '' });
    return out.filter((s, i) => i > 0 || s.txt);
  }

  // ----- per-device settings -----------------------------------------------------------------------------------
  const num = (k, d) => { const v = parseInt(store.get(k), 10); return Number.isFinite(v) ? v : d; };
  const songSteps = (id) => num('band.t.' + id, 0);
  const songCapo = (id) => num('band.c.' + id, 0);
  function applyLook() {
    document.documentElement.style.setProperty('--size', num('band.size', 20) + 'px');
    const light = store.get('band.theme') === 'light';
    document.documentElement.dataset.theme = light ? 'light' : 'dark';
    $('theme-toggle').textContent = light ? 'Dark' : 'Light';
    const chords = store.get('band.chords') !== 'off';
    document.body.classList.toggle('hide-chords', !chords);
    $('chords-toggle').setAttribute('aria-pressed', String(chords));
    $('follow-toggle').setAttribute('aria-pressed', String(view.follow));
  }

  // ----- drawing the set ----------------------------------------------------------------------------------------
  const SHORT = { v: 'V', c: 'C', b: 'B', p: 'PC', i: 'Intro', e: 'End', o: 'Int' };
  const shortTag = (tag) => (SHORT[tag[0]] || tag[0].toUpperCase()) + (tag[0] === 'v' || tag.slice(1) !== '1' ? tag.slice(1) : '');

  function drawLine(line, steps, flats) {
    const segs = segments(line);
    const hasChords = segs.some((s) => s.ch);
    return el('div', { class: 'line' }, ...segs.map((s) => el('span', { class: 'seg' },
      hasChords ? el('span', { class: 'ch', text: s.ch ? transpose(s.ch, steps, flats) : ' ' }) : null,
      el('span', { class: 'ly', text: s.txt || (s.ch ? ' ' : '') }))));
  }

  function drawSections(song, steps, flats) {
    const byTag = new Map(song.sections.map((s) => [s.tag, s]));
    const order = song.order && song.order.length ? song.order : song.sections.map((s) => s.tag);
    return order.filter((t) => byTag.has(t)).map((tag, i) => {
      const s = byTag.get(tag);
      return el('section', { class: 'section', 'data-tag': tag, 'data-pos': String(i) },
        el('h3', { text: s.name }), ...s.lines.map((line) => drawLine(line, steps, flats)));
    });
  }

  function drawSong(song) {
    const steps = songSteps(song.id);
    const capo = songCapo(song.id);
    const soundKey = keyAfter(song.key, steps);
    const shapes = steps - capo;
    const flats = usesFlats(keyAfter(song.key, shapes)) || (!song.key && false);
    const card = el('article', { class: 'song', id: 'song-' + song.item, 'data-item': song.item });
    const redraw = () => { card.replaceWith(drawSong(song)); markLive(); };
    const setSteps = (n) => { store.set('band.t.' + song.id, String(((n + 6) % 12 + 12) % 12 - 6)); redraw(); };
    const capoSelect = el('select', { 'aria-label': 'Capo for ' + song.title, title: 'Capo: the chords change to the shapes you play',
      onchange: (e) => { store.set('band.c.' + song.id, e.target.value); redraw(); } },
    ...Array.from({ length: 8 }, (_, i) => {
      const o = el('option', { value: String(i), text: i ? 'Capo ' + i : 'No capo' });
      if (i === capo) o.selected = true;
      return o;
    }));
    const keyText = soundKey ? 'Key ' + soundKey + (capo ? ' (' + keyAfter(song.key, shapes) + ' shapes)' : '') : (steps ? (steps > 0 ? '+' : '') + steps : 'Key —');
    card.append(...[
      el('div', { class: 'song-head' },
        el('h2', {}, document.createTextNode(song.title), el('span', { class: 'who', text: song.authors && song.authors.length ? song.authors.join(', ') : '' })),
        el('div', { class: 'song-tools' },
          el('button', { class: 'tool', type: 'button', 'aria-label': 'Down a semitone', title: 'Down a semitone', text: '−', onclick: () => setSteps(steps - 1) }),
          el('span', { class: 'key', text: keyText }),
          el('button', { class: 'tool', type: 'button', 'aria-label': 'Up a semitone', title: 'Up a semitone', text: '+', onclick: () => setSteps(steps + 1) }),
          capoSelect,
          song.practice ? el('a', { class: 'tool', href: song.practice, target: '_blank', rel: 'noopener', text: '▶ Practice' }) : null,
          PACK ? null : el('button', { class: 'tool', type: 'button', text: 'Edit chart', onclick: () => openEditor(song) }))),
      el('p', { class: 'order', text: 'Order: ' + (song.order || []).map(shortTag).join(' ') }),
      song.has_chords ? null : el('p', { class: 'no-chords', text: 'No chords in this song yet' + (PACK ? '.' : ': tap Edit chart and paste the chart.') }),
      ...drawSections(song, shapes, flats)].filter(Boolean));
    return card;
  }

  function draw() {
    const set = $('set');
    const songs = view.items.filter((i) => i.kind === 'song');
    if (!view.items.length) { set.replaceChildren(el('p', { class: 'muted empty', text: 'No service is open yet.' })); $('jump').replaceChildren(); return; }
    set.replaceChildren(...view.items.map((item) => (item.kind === 'song' ? drawSong(item) : el('div', { class: 'divider', text: String(item.title || item.kind).replace(/^Sunday Prep:\s*/i, '').replace(/\.[A-Za-z0-9]{2,4}$/, '') }))));
    $('jump').replaceChildren(...songs.map((s) => el('a', { href: '#song-' + s.item, 'data-item': s.item, text: s.title })));
    if (!songs.length) set.append(el('p', { class: 'muted empty', text: 'There are no songs in this service yet.' }));
    markLive();
  }

  // ----- following the screen -------------------------------------------------------------------------------------
  function markLive() {
    document.querySelectorAll('.song.live, .section.live, .jump a.live').forEach((n) => n.classList.remove('live'));
    const { item, tag } = view.now;
    if (!item) return;
    const card = document.getElementById('song-' + item);
    if (!card) return;
    card.classList.add('live');
    const chip = document.querySelector('.jump a[data-item="' + CSS.escape(item) + '"]');
    if (chip) chip.classList.add('live');
    const sections = [...card.querySelectorAll('.section[data-tag="' + CSS.escape(tag || '') + '"]')];
    if (!sections.length) return;
    // a chorus is played several times: take the next one after where we were
    const last = view.lastPlace && view.lastPlace.item === item ? view.lastPlace.pos : -1;
    const target = sections.find((s) => +s.dataset.pos > last) || sections[0];
    target.classList.add('live');
    const place = { item, pos: +target.dataset.pos, tag };
    const moved = !view.lastPlace || view.lastPlace.item !== place.item || view.lastPlace.tag !== place.tag;
    view.lastPlace = place;
    if (moved && view.follow && !view.editing) target.scrollIntoView({ behavior: 'smooth', block: 'center' });
  }

  async function getJson(path) {
    const r = await fetch(API + path, { cache: 'no-store' });
    if (!r.ok) throw new Error(String(r.status));
    return r.json();
  }
  let setKey = '';
  async function loadSet() {
    try {
      const data = await getJson('/band/set');
      const key = JSON.stringify(data.items);
      view.now = data.now || view.now;
      if (key !== setKey) { setKey = key; view.items = data.items; if (!view.editing) draw(); } else markLive();
      $('when').textContent = 'From the church computer · follows the screen';
    } catch (e) { $('when').textContent = 'Can’t reach the church computer. Check the Wi-Fi.'; }
  }
  async function pollNow() {
    try {
      const now = await getJson('/band/now');
      if (now.item !== view.now.item || now.tag !== view.now.tag) { view.now = now; markLive(); }
    } catch (e) { /* the next try will do */ }
  }

  // ----- the chart editor (church Wi-Fi only) -------------------------------------------------------------------
  const EDIT_NAMES = { v: 'Verse', c: 'Chorus', b: 'Bridge', p: 'Pre-Chorus', i: 'Intro', e: 'Ending', o: 'Interlude' };
  const editName = (tag) => EDIT_NAMES[tag[0]] + (tag[0] === 'v' || tag.slice(1) !== '1' ? ' ' + tag.slice(1) : '');
  // inline chords back to the familiar "chords on the line above" layout, sections in play order
  function chartText(song) {
    const byTag = new Map(song.sections.map((s) => [s.tag, s]));
    const done = new Set();
    const out = [];
    (song.order && song.order.length ? song.order : song.sections.map((s) => s.tag)).forEach((tag) => {
      const s = byTag.get(tag);
      if (!s) return;
      out.push(editName(tag));
      if (!done.has(tag)) {
        done.add(tag);
        s.lines.forEach((line) => {
          let chords = '';
          let words = '';
          segments(line).forEach((seg) => {
            if (seg.ch) {
              if (chords.length > words.length) words = words.padEnd(chords.length, ' ');
              chords = chords.padEnd(words.length, ' ') + seg.ch + ' ';
            }
            words += seg.txt;
          });
          if (chords.trim()) out.push(chords.trimEnd());
          out.push(words.trimEnd());
        });
      }
      out.push('');
    });
    return out.join('\n').trim() + '\n';
  }

  let previewTimer = null;
  async function preview() {
    try {
      const r = await fetch(API + '/band/chart-preview', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ text: $('ed-text').value }) });
      const data = await r.json();
      const song = { sections: data.sections || [], order: data.order || [] };
      $('ed-preview').replaceChildren(...drawSections(song, 0, false),
        ...(data.notes || []).map((n) => el('p', { class: 'ed-note', text: n })));
      if (!song.sections.length) $('ed-preview').append(el('p', { class: 'ed-note', text: 'Paste the chart on the left to see it here.' }));
    } catch (e) { /* preview is a nicety */ }
  }

  function openEditor(song) {
    view.editing = song;
    $('ed-title').textContent = 'Chart: ' + song.title;
    $('ed-text').value = song.has_chords || song.sections.length ? chartText(song) : '';
    $('ed-practice').value = song.practice || '';
    $('ed-status').textContent = '';
    $('ed-status').className = 'ed-status';
    $('ed-login').hidden = true;
    $('editor').hidden = false;
    preview();
    $('ed-text').focus();
  }
  function closeEditor() { $('editor').hidden = true; view.editing = null; draw(); }

  async function send(path, body) {
    const headers = { 'Content-Type': 'application/json' };
    const token = store.get('al-token');
    if (token) headers.Authorization = token;
    const r = await fetch(API + path, { method: 'POST', headers, body: JSON.stringify(body) });
    if (r.status === 401) { const e = new Error('sign in'); e.signIn = true; throw e; }
    const data = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(data.error || 'Couldn’t save. Try again.');
    return data;
  }
  async function save() {
    const song = view.editing;
    if (!song) return;
    const status = $('ed-status');
    status.className = 'ed-status';
    status.textContent = 'Saving…';
    $('ed-save').disabled = true;
    try {
      let saved = await send('/band/chart', { song_id: song.id, text: $('ed-text').value });
      if (($('ed-practice').value || '') !== (song.practice || '')) saved = await send('/band/practice', { song_id: song.id, url: $('ed-practice').value });
      view.items.forEach((item, i) => { if (item.kind === 'song' && item.id === song.id) view.items[i] = Object.assign({}, saved, { item: item.item, kind: 'song' }); });
      setKey = '';
      status.textContent = 'Saved. Everyone sees the new chart; the projector still shows just the words.';
      setTimeout(closeEditor, 900);
    } catch (e) {
      status.className = 'ed-status bad';
      if (e.signIn) { $('ed-login').hidden = false; status.textContent = ''; $('ed-user').focus(); } else status.textContent = e.message;
    }
    $('ed-save').disabled = false;
  }
  async function signIn(event) {
    event.preventDefault();
    try {
      const r = await fetch('/api/v2/core/login', { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ username: $('ed-user').value, password: $('ed-pass').value }) });
      if (!r.ok) throw new Error('bad');
      store.set('al-token', (await r.json()).token);
      $('ed-login').hidden = true;
      save();
    } catch (e) { $('ed-status').className = 'ed-status bad'; $('ed-status').textContent = 'That username and password didn’t work.'; }
  }

  // ----- start --------------------------------------------------------------------------------------------------
  $('size-down').addEventListener('click', () => { store.set('band.size', String(Math.max(12, num('band.size', 20) - 2))); applyLook(); });
  $('size-up').addEventListener('click', () => { store.set('band.size', String(Math.min(40, num('band.size', 20) + 2))); applyLook(); });
  $('chords-toggle').addEventListener('click', () => { store.set('band.chords', store.get('band.chords') === 'off' ? 'on' : 'off'); applyLook(); });
  $('theme-toggle').addEventListener('click', () => { store.set('band.theme', store.get('band.theme') === 'light' ? 'dark' : 'light'); applyLook(); });
  $('follow-toggle').addEventListener('click', () => { view.follow = !view.follow; store.set('band.follow', view.follow ? 'on' : 'off'); applyLook(); if (view.follow) { view.lastPlace = null; markLive(); } });
  $('print').addEventListener('click', () => window.print());
  $('ed-close').addEventListener('click', closeEditor);
  $('ed-save').addEventListener('click', save);
  $('ed-login').addEventListener('submit', signIn);
  $('ed-text').addEventListener('input', () => { clearTimeout(previewTimer); previewTimer = setTimeout(preview, 350); });
  $('editor').addEventListener('keydown', (e) => { if (e.key === 'Escape') closeEditor(); });
  applyLook();

  window.Band = { transpose, keyAfter, segments, chartText };
  if (PACK) {
    document.body.classList.add('packed');
    $('when').textContent = 'Band pack · ' + PACK.when;
    view.items = PACK.items || [];
    draw();
  } else {
    loadSet();
    setInterval(loadSet, 20000);
    setInterval(pollNow, 1500);
  }
})();
