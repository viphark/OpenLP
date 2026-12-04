/*
 * Ask Claude panel: help for volunteers, set list -> service, photo -> song, Khmer drafts.
 * The Claude API key stays in OpenLP on the Mac; this page only talks to OpenLP (/api/sunday-prep/claude/...).
 */
(() => {
  'use strict';
  const $ = (id) => document.getElementById(id);
  const AL = window.AbundantLife;
  const el = (tag, attrs = {}, ...children) => {
    const node = document.createElement(tag);
    Object.entries(attrs).forEach(([k, v]) => { if (k === 'text') node.textContent = v; else node.setAttribute(k, v); });
    children.forEach((c) => node.append(c));
    return node;
  };

  async function claude(path, body) {
    const headers = { 'Content-Type': 'application/json' };
    if (AL.state.token) headers.Authorization = AL.state.token;
    const response = await fetch('/api/sunday-prep/claude/' + path, { method: 'POST', headers, body: JSON.stringify(body || {}) });
    let data = {};
    try { data = await response.json(); } catch (e) { /* not JSON */ }
    if (response.status === 401) throw new Error('Sign in to OpenLP first (reload the page).');
    if (!response.ok) throw new Error(data.error || 'Claude didn\'t answer. Try again.');
    return data;
  }

  // ----- the panel --------------------------------------------------------------------------------------------
  async function checkReady() {
    let ready = false;
    try { ready = (await (await fetch('/api/sunday-prep/claude/status', { cache: 'no-store' })).json()).ready; } catch (e) { ready = false; }
    $('claude').classList.toggle('off', !ready);
    $('claude-off').hidden = ready;
  }

  $('claude-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    const question = $('claude-input').value.trim();
    if (!question) return;
    const box = $('claude-answer');
    box.hidden = false;
    box.classList.add('busy');
    box.textContent = 'Claude is thinking…';
    try {
      box.textContent = (await claude('ask', { question })).answer;
    } catch (error) {
      box.textContent = error.message;
    }
    box.classList.remove('busy');
  });

  // ----- the Claude window ------------------------------------------------------------------------------------
  const d = {
    open(title, help) {
      $('cd-title').textContent = title;
      $('cd-help').textContent = help;
      ['cd-text', 'cd-pick', 'cd-result', 'cd-status', 'cd-secondary'].forEach((id) => { $(id).hidden = true; });
      $('cd-text').value = '';
      $('cd-result').replaceChildren();
      $('cd-pick').replaceChildren();
      $('claude-dialog').hidden = false;
    },
    close() { $('claude-dialog').hidden = true; d.primary = null; d.secondary = null; },
    busy(message) {
      $('cd-status').hidden = !message;
      $('cd-status').textContent = message || '';
      $('cd-primary').disabled = !!message;
    },
    button(text, fn) { $('cd-primary').textContent = text; $('cd-primary').hidden = !text; $('cd-primary').disabled = false; d.primary = fn; },
    second(text, fn) { $('cd-secondary').textContent = text; $('cd-secondary').hidden = !text; d.secondary = fn; },
    async run(message, work) {
      d.busy(message);
      try { await work(); d.busy(''); } catch (error) { d.busy(''); $('cd-status').hidden = false; $('cd-status').textContent = error.message; }
    },
  };
  $('cd-primary').addEventListener('click', () => d.primary && d.primary());
  $('cd-secondary').addEventListener('click', () => d.secondary && d.secondary());
  $('cd-close').addEventListener('click', d.close);
  $('claude-dialog').addEventListener('keydown', (e) => { if (e.key === 'Escape') { e.stopPropagation(); d.close(); } });

  // Shows song text Claude wrote, editable, with "Save to song library"
  function songEditor(text, notes, source, saveLabel) {
    $('cd-text').hidden = false;
    $('cd-text').rows = 14;
    $('cd-text').value = text;
    $('cd-result').hidden = !(notes && notes.length);
    $('cd-result').replaceChildren(...(notes || []).map((n) => el('div', { class: 'cd-note', text: '• ' + n })));
    d.button(saveLabel, () => d.run('Saving…', async () => {
      const saved = await claude('save-song', { text: $('cd-text').value, source });
      const twin = saved.duplicates && saved.duplicates.length ? ' (there was already a song with this title, so check for duplicates)' : '';
      AL.toast(`"${saved.title}" was added to the song library${twin}`);
      d.close();
    }));
  }

  // Set list -> songs in the service
  function setList() {
    d.open('Set list → service', 'Paste the worship leader\'s list (from the group chat is fine). Claude finds each song in the library.');
    $('cd-text').hidden = false;
    $('cd-text').rows = 8;
    $('cd-text').placeholder = 'e.g.\nWay maker (E)\nGoodness of God\nOceans – Khmer';
    $('cd-text').focus();
    d.button('Find the songs', () => d.run('Claude is matching the songs…', async () => {
      const songs = (await claude('setlist', { text: $('cd-text').value })).songs;
      const found = songs.filter((s) => s.id != null);
      $('cd-text').hidden = true;
      $('cd-result').hidden = false;
      $('cd-result').replaceChildren(...songs.map((s) => el('label', { class: 'cd-row' },
        s.id != null ? el('input', { type: 'checkbox', checked: '', 'data-id': String(s.id) }) : el('span', { class: 'missing', text: '✕' }),
        el('span', {},
          el('div', { class: s.id != null ? '' : 'missing', text: s.id != null ? s.title : 'Not in the library' }),
          el('div', { class: 'line', text: 'Set list: ' + s.line + (s.note ? ' · ' + s.note : '') + (s.id == null ? ' · add it with Photo → song or in OpenLP' : '') })))));
      const add = (where) => d.run('Adding…', async () => {
        const ids = [...$('cd-result').querySelectorAll('input[data-id]:checked')].map((c) => c.dataset.id);
        const done = await claude('add-songs', { ids, where });
        AL.toast(`Added ${done.added} song${done.added === 1 ? '' : 's'} to the service`);
        AL.refreshService();
        d.close();
      });
      d.button(found.length ? `Add ${found.length} after the live item` : 'Nothing to add', found.length ? () => add('next') : null);
      if (!found.length) $('cd-primary').disabled = true;
      d.second(found.length ? 'Add at the end' : '', () => add('end'));
    }));
  }

  // Photo of a lyric / chord sheet -> new song
  function shrink(file) {
    return new Promise((resolve, reject) => {
      const url = URL.createObjectURL(file);
      const img = new Image();
      img.onload = () => {
        const scale = Math.min(1, 1600 / Math.max(img.width, img.height));
        const canvas = el('canvas');
        canvas.width = Math.round(img.width * scale);
        canvas.height = Math.round(img.height * scale);
        canvas.getContext('2d').drawImage(img, 0, 0, canvas.width, canvas.height);
        URL.revokeObjectURL(url);
        resolve(canvas.toDataURL('image/jpeg', 0.88));
      };
      img.onerror = () => { URL.revokeObjectURL(url); reject(new Error('That file isn\'t a photo this browser can open.')); };
      img.src = url;
    });
  }

  function photo() {
    d.open('Photo → song', 'Choose a photo of the lyric or chord sheet (AirDrop it to this Mac first). Claude types it out; you check it, then save.');
    $('cd-file').value = '';
    d.button('Choose photo…', () => $('cd-file').click());
  }
  $('cd-file').addEventListener('change', () => {
    const file = $('cd-file').files[0];
    if (!file) return;
    d.run('Claude is reading the photo… (about 20 seconds)', async () => {
      const image = await shrink(file);
      const result = await claude('photo', { image });
      $('cd-help').textContent = 'Check the words and headings (Verse 1, Chorus…), fix anything marked [unclear], then save.';
      songEditor(result.text, result.notes, 'photo', 'Save to song library');
    });
  });

  // Khmer draft of a library song
  async function khmer() {
    d.open('Khmer draft', 'Choose a song. Claude drafts a Khmer version for a Khmer speaker to check and correct before it is used.');
    const filter = el('input', { class: 'claude-input', placeholder: 'Search songs', 'aria-label': 'Search songs' });
    const list = el('div', { class: 'cd-pick' });
    $('cd-pick').hidden = false;
    $('cd-pick').replaceChildren(filter, list);
    d.button('', null);
    let songs = [];
    try { songs = await AL.api('/api/sunday-prep/search/songs?text='); } catch (e) { songs = []; }
    const show = () => {
      const q = filter.value.trim().toLowerCase();
      list.replaceChildren(...songs.filter((s) => !q || String(s[1]).toLowerCase().includes(q)).slice(0, 60)
        .map((s) => { const b = el('button', { type: 'button', text: s[1] }); b.addEventListener('click', () => draft(s)); return b; }));
    };
    filter.addEventListener('input', show);
    show();
    filter.focus();
  }
  function draft(song) {
    $('cd-pick').hidden = true;
    d.run(`Claude is drafting "${song[1]}" in Khmer… (about 30 seconds)`, async () => {
      const result = await claude('khmer', { song_id: song[0] });
      $('cd-help').textContent = 'DRAFT: a Khmer speaker must check every line before this goes on screen. Edit here, then save as a new song.';
      songEditor(result.text, result.notes, 'khmer', 'Save as a new song');
    });
  }

  const flows = { setlist: setList, photo, khmer };
  document.querySelectorAll('[data-claude]').forEach((b) => b.addEventListener('click', () => flows[b.dataset.claude]()));
  checkReady();
  setInterval(checkReady, 30000);
})();
