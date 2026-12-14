/*
 * Set list builder: pick the songs for Sunday with when each was last played, or paste the worship leader's list
 * (from the group chat), put them in order and add them all to the service. Also records which songs get played.
 */
(() => {
  'use strict';
  const $ = (id) => document.getElementById(id);
  const AL = window.AbundantLife;
  if (!AL || !$('setlist')) return;
  const { el, store } = AL;
  const DRAFT_KEY = 'al.setlist.draft';
  const RECORD_AFTER_MS = 15000;  // on screen this long before it counts as played

  const view = { songs: [], picked: [], misses: [], sort: 'title', filter: '' };

  // "3 weeks ago", for when a song was last played
  function ago(days) {
    if (days == null) return 'Not played yet';
    if (days <= 0) return 'Played today';
    if (days === 1) return 'Played yesterday';
    if (days < 14) return 'Played ' + days + ' days ago';
    if (days < 60) return 'Played ' + Math.round(days / 7) + ' weeks ago';
    if (days < 730) return 'Played ' + Math.round(days / 30) + ' months ago';
    return 'Played over 2 years ago';
  }
  const meta = (s) => ago(s.days) + (s.year > 1 ? ' · ' + s.year + ' times this year' : '');
  const recent = (s) => s.days != null && s.days < 14;

  function sorted(list) {
    const copy = list.slice();
    if (view.sort === 'rested') copy.sort((a, b) => (b.days == null ? 1e9 : b.days) - (a.days == null ? 1e9 : a.days) || a.title.localeCompare(b.title));
    else if (view.sort === 'popular') copy.sort((a, b) => b.year - a.year || a.title.localeCompare(b.title));
    else copy.sort((a, b) => a.title.localeCompare(b.title));
    return copy;
  }

  function saveDraft() { store.set(DRAFT_KEY, JSON.stringify(view.picked.map((s) => s.id))); }

  function renderSongs() {
    const words = view.filter.toLowerCase().split(/\s+/).filter(Boolean);
    const shown = sorted(view.songs.filter((s) => words.every((w) => s.title.toLowerCase().includes(w))));
    const taken = new Set(view.picked.map((s) => s.id));
    $('sl-songs').replaceChildren(...(shown.length ? shown.map((s) => {
      const row = el('button', { type: 'button', class: 'sl-song' + (recent(s) ? ' recent' : ''), 'data-id': String(s.id),
        title: taken.has(s.id) ? 'Already in the set list' : 'Add to the set list' },
      el('span', { class: 'sl-title', text: s.title }), el('span', { class: 'sl-meta', text: meta(s) }));
      row.disabled = taken.has(s.id);
      row.addEventListener('click', () => add(s));
      return row;
    }) : [el('p', { class: 'muted sl-none', text: view.songs.length ? 'No songs match that.' : 'No songs in the library yet.' })]));
  }

  function renderPicked() {
    const n = view.picked.length;
    $('sl-count').textContent = n ? n + (n === 1 ? ' song' : ' songs') : '';
    $('sl-picked').replaceChildren(...(n ? view.picked.map((s, i) => {
      const btn = (label, text, fn, off) => {
        const b = el('button', { type: 'button', class: 'sl-btn', 'aria-label': label, title: label, text });
        b.disabled = !!off;
        b.addEventListener('click', fn);
        return b;
      };
      return el('li', { class: 'sl-pick' + (recent(s) ? ' recent' : ''), 'data-id': String(s.id) },
        el('span', { class: 'sl-num', text: String(i + 1) }),
        el('span', { class: 'sl-what' }, el('span', { class: 'sl-title', text: s.title }), el('span', { class: 'sl-meta', text: meta(s) })),
        btn('Move up', '↑', () => move(i, -1), i === 0), btn('Move down', '↓', () => move(i, 1), i === n - 1),
        btn('Remove ' + s.title, '×', () => remove(i)));
    }) : [el('li', { class: 'muted sl-none', text: 'Pick songs on the left, or paste a list below.' })]));
    $('sl-misses').replaceChildren(...view.misses.map((line) => el('li', { class: 'sl-miss', text: 'Not in the library: ' + line })));
    $('sl-misses').hidden = !view.misses.length;
    $('sl-add-next').disabled = !n;
    $('sl-add-end').disabled = !n;
    $('sl-add-next').textContent = n ? 'Add ' + n + (n === 1 ? ' song' : ' songs') + ' after the live item' : 'Add after the live item';
    renderSongs();
    saveDraft();
  }

  function add(song) { if (!view.picked.some((s) => s.id === song.id)) view.picked.push(song); renderPicked(); }
  function remove(i) { view.picked.splice(i, 1); renderPicked(); }
  function move(i, by) {
    const j = i + by;
    if (j < 0 || j >= view.picked.length) return;
    [view.picked[i], view.picked[j]] = [view.picked[j], view.picked[i]];
    renderPicked();
  }

  async function open() {
    $('setlist').hidden = false;
    $('sl-status').textContent = '';
    try { view.songs = (await AL.api('/api/sunday-prep/setlist/songs')).songs; } catch (e) { view.songs = []; $('sl-status').textContent = 'Couldn’t load the songs.'; }
    let draft = [];
    try { draft = JSON.parse(store.get(DRAFT_KEY)) || []; } catch (e) { draft = []; }
    if (!view.picked.length) view.picked = draft.map((id) => view.songs.find((s) => s.id === id)).filter(Boolean);
    renderPicked();
    $('sl-search').focus();
  }
  function close() { $('setlist').hidden = true; }

  async function pasteList() {
    const text = $('sl-paste').value;
    if (!text.trim()) return;
    $('sl-status').textContent = 'Finding the songs…';
    try {
      const lines = (await AL.post('/api/sunday-prep/setlist/match', { text })).lines;
      view.misses = [];
      lines.forEach((l) => {
        const song = l.id != null ? view.songs.find((s) => s.id === l.id) : null;
        if (song) { if (!view.picked.some((s) => s.id === song.id)) view.picked.push(song); } else view.misses.push(l.line);
      });
      $('sl-paste').value = '';
      $('sl-status').textContent = '';
      renderPicked();
    } catch (e) { $('sl-status').textContent = 'Couldn’t match the list. Try again.'; }
  }

  async function addToService(where) {
    const ids = view.picked.map((s) => s.id);
    if (!ids.length) return;
    $('sl-status').textContent = 'Adding…';
    try {
      const done = await AL.post('/api/sunday-prep/setlist/add', { ids, where });
      AL.toast('Added ' + done.added + (done.added === 1 ? ' song' : ' songs') + ' to the service');
      view.picked = [];
      view.misses = [];
      saveDraft();
      AL.refreshService();
      close();
    } catch (e) { $('sl-status').textContent = 'Couldn’t add the songs. Try again.'; }
  }

  // ----- keeping the history: a song counts as played after it has been live for a few seconds -----------------
  let timer = null;
  window.addEventListener('al-live', () => {
    clearTimeout(timer);
    const id = AL.state.liveId;
    const item = (AL.state.service || []).find((i) => i.id === id);
    if (!item || item.kind !== 'song') return;
    timer = setTimeout(() => {
      if (AL.state.liveId === id) AL.post('/api/sunday-prep/setlist/played', { title: item.title }).catch(() => {});
    }, RECORD_AFTER_MS);
  });

  $('setlist-open').addEventListener('click', open);
  $('sl-close').addEventListener('click', close);
  $('setlist').addEventListener('mousedown', (e) => { if (e.target === $('setlist')) close(); });
  $('setlist').addEventListener('keydown', (e) => { if (e.key === 'Escape') { e.stopPropagation(); close(); } });
  $('sl-search').addEventListener('input', (e) => { view.filter = e.target.value; renderSongs(); });
  $('sl-sort').addEventListener('change', (e) => { view.sort = e.target.value; renderSongs(); });
  $('sl-paste-go').addEventListener('click', pasteList);
  $('sl-clear').addEventListener('click', () => { view.picked = []; view.misses = []; renderPicked(); });
  $('sl-add-next').addEventListener('click', () => addToService('next'));
  $('sl-add-end').addEventListener('click', () => addToService('end'));
  // ----- Band popup: the address musicians type in, and the take-home file --------------------------------------
  function bandAddress() {
    const st = AL.state.status || {};
    const host = st.lan || location.hostname;
    const port = location.port || st.api_port || '4316';
    return location.protocol + '//' + host + (port ? ':' + port : '') + location.pathname.replace(/[^/]*$/, '') + 'band.html';
  }
  function toggleBand(show) {
    const pop = $('band-pop');
    const open = show == null ? pop.hidden : show;
    pop.hidden = !open;
    $('band-open').setAttribute('aria-expanded', String(open));
    if (!open) return;
    $('band-link').textContent = bandAddress();
    const anchor = $('band-open').offsetParent ? $('band-open') : $('toolbar-more');
    const r = anchor.getBoundingClientRect();
    pop.style.top = Math.round(r.bottom + 6) + 'px';
    pop.style.left = Math.round(Math.max(8, Math.min(r.left, window.innerWidth - pop.offsetWidth - 8))) + 'px';
  }
  $('band-open').addEventListener('click', (e) => { e.stopPropagation(); toggleBand(); });
  $('band-pop').addEventListener('click', (e) => e.stopPropagation());
  document.addEventListener('click', () => { if (!$('band-pop').hidden) toggleBand(false); });
  document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && !$('band-pop').hidden) toggleBand(false); });
  $('band-copy').addEventListener('click', async () => {
    try { await navigator.clipboard.writeText(bandAddress()); AL.toast('Band address copied'); } catch (e) { AL.toast(bandAddress()); }
  });

  AL.setlist = { ago, open, bandAddress };
})();
