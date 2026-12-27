/*
 * Abundant Life Live: Bibles on this computer (Bible window → Add a Bible…).
 *
 * Get a free Bible from eBible.org or choose a file; the server reads it and says what it found; the operator checks
 * its name, its copyright line and a verse, and only then is it added. A Bible can be taken out here too: its file is
 * moved aside, not deleted.
 */
(() => {
  'use strict';
  const app = window.AbundantLife;
  const bibles = window.AbundantBible;
  if (!app || !bibles) return;
  const { el, toast, state } = app;
  const $ = (id) => document.getElementById(id);
  const PATH = '/api/sunday-prep/bible/';
  const view = { free: [], found: null, fromFile: false, busy: '', problem: '' };

  // body: JSON, or a form with a file in it
  async function send(path, body) {
    const form = body instanceof FormData;
    const headers = form ? {} : { 'Content-Type': 'application/json' };
    if (state.token) headers.Authorization = state.token;
    let answer;
    try {
      answer = await fetch(PATH + path, body ? { method: 'POST', headers, body: form ? body : JSON.stringify(body) } : { headers });
    } catch (e) { throw new Error('OpenLP did not answer. Try again.'); }
    const data = await answer.json().catch(() => ({}));
    if (answer.status === 401) throw new Error('Sign in first: this needs the remote password.');
    if (!answer.ok) throw new Error(data.error || 'That didn’t work.');
    return data;
  }
  const sentence = (e) => { const t = String(e.message || e); return t.charAt(0).toUpperCase() + t.slice(1); };

  async function run(busy, work) {
    if (view.busy) return;
    Object.assign(view, { busy, problem: '' });
    draw();
    try { await work(); } catch (e) { view.problem = sentence(e); }
    view.busy = '';
    draw();
  }

  const read = (busy, path, body, fromFile) => run(busy, async () => { view.found = await send(path, body); view.fromFile = fromFile; });
  const download = (free) => read('Getting the ' + free.name + ' from eBible.org…', 'download', { id: free.id }, false);
  function readFile(file) {
    const form = new FormData();
    form.append('file', file);
    read('Reading “' + file.name + '”…', 'read-file', form, true);
  }
  function save(name, copyright) {
    run('Adding ' + name + '…', async () => {
      const saved = await send('save', { token: view.found.token, name, copyright });
      view.found = null;
      await bibles.reload(saved.name);
      close();
      toast(saved.name + ' is ready to use');
    });
  }
  function remove(version, button) {
    if (!button.dataset.sure) {  // asks once, on the button itself
      button.dataset.sure = '1';
      button.textContent = 'Really remove it?';
      setTimeout(() => { if (button.isConnected) { delete button.dataset.sure; button.textContent = 'Remove'; } }, 4000);
      return;
    }
    run('Removing ' + version.label + '…', async () => {
      await send('remove', { name: version.name });
      await bibles.reload();
      toast(version.label + ' is removed. Passages already in a service keep their words.');
    });
  }

  function what(found) {
    const parts = [];
    if (found.old) parts.push(found.old === 39 ? 'the whole Old Testament' : found.old + ' of 39 Old Testament books');
    if (found.new) parts.push(found.new === 27 ? 'the whole New Testament' : found.new + ' of 27 New Testament books');
    if (found.other) parts.push(found.other + ' other book' + (found.other === 1 ? '' : 's'));
    return 'Found ' + parts.join(' and ') + ': ' + found.verses.toLocaleString() + (found.verses === 1 ? ' verse.' : ' verses.');
  }
  function checkView() {
    const found = view.found;
    const name = el('input', { type: 'text', id: 'bf-name', maxlength: '120', autocomplete: 'off', value: found.name });
    const copyright = el('input', { type: 'text', id: 'bf-copyright', maxlength: '250', autocomplete: 'off', value: found.copyright, placeholder: 'As the publisher writes it, or “Public domain”' });
    const allowed = el('input', { type: 'checkbox', id: 'bf-allowed' });
    const add = el('button', { type: 'button', id: 'bf-add', class: 'bbtn bible-add', onclick: () => save(name.value.trim(), copyright.value.trim()) }, 'Add this Bible');
    const ready = () => { add.disabled = !name.value.trim() || !copyright.value.trim() || (view.fromFile && !allowed.checked) || !!view.busy; };
    [name, copyright, allowed].forEach((input) => input.addEventListener('input', ready));
    ready();
    return [
      el('h3', { text: 'Is this the right Bible?' }),
      el('p', { id: 'bf-found', text: what(found) }),
      found.skipped.length ? el('p', { class: 'muted', text: 'Left out, because they aren’t Bible books: ' + found.skipped.join(', ') + '.' }) : null,
      el('blockquote', { class: 'bf-verse' }, el('b', { text: found.sample.reference }), found.sample.text),
      el('label', { class: 'bf-field' }, 'Name', name),
      el('label', { class: 'bf-field' }, 'Copyright line (shown with its passages)', copyright),
      view.fromFile ? el('label', { class: 'bible-check' }, allowed, ' Our church is allowed to use this version') : null,
      el('div', { class: 'bf-actions' }, add, el('button', { type: 'button', class: 'bbtn', onclick: () => { view.found = null; view.problem = ''; draw(); } }, 'Cancel')),
    ];
  }
  function listView() {
    const have = bibles.versions();
    return [
      have.length ? el('h3', { text: 'Installed' }) : null,
      ...have.map((v) => el('div', { class: 'bf-row bf-have' }, el('span', { text: v.label }),
        el('button', { type: 'button', class: 'link-btn small', disabled: !!view.busy, onclick: (e) => remove(v, e.currentTarget) }, 'Remove'))),
      el('h3', { text: 'Get a free Bible' }),
      el('p', { class: 'muted', text: 'These are in the public domain, so any church may use them. They come from eBible.org.' }),
      ...view.free.map((f) => el('div', { class: 'bf-row bf-free' }, el('span', {}, f.name, el('small', { text: f.about })),
        have.some((v) => v.label === f.name) ? el('small', { text: 'Added' })
          : el('button', { type: 'button', class: 'bbtn', disabled: !!view.busy, 'aria-label': 'Get ' + f.name, onclick: () => download(f) }, 'Get'))),
      el('h3', { text: 'Add one from a file' }),
      el('p', { class: 'muted', text: 'For the NIV, ESV, NLT, Khmer and other versions under copyright, ask the publisher or Bible Society for a file your church may use. ALLive reads OSIS, Zefania, OpenSong, USFX and USFM files, and a Bible (.sqlite) copied from another computer’s OpenLP.' }),
      el('button', { type: 'button', id: 'bf-choose', class: 'bbtn', disabled: !!view.busy, onclick: () => $('bible-file').click() }, 'Choose a file…'),
    ];
  }
  function draw() {
    const typed = ['bf-name', 'bf-copyright', 'bf-allowed'].map((id) => $(id));  // keep what was typed when a save fails
    const say = el('p', { id: 'bf-say', class: 'bf-say' + (view.problem ? ' bad' : ''), role: 'status', text: view.busy || view.problem });
    const keep = view.found && typed[0] ? [typed[0].value, typed[1].value, !!typed[2] && typed[2].checked] : null;
    $('bible-files-body').replaceChildren(say, ...(view.found ? checkView() : listView()).filter(Boolean));
    if (keep && $('bf-name')) {
      $('bf-name').value = keep[0];
      $('bf-copyright').value = keep[1];
      if ($('bf-allowed')) $('bf-allowed').checked = keep[2];
      $('bf-name').dispatchEvent(new Event('input'));
    }
    if (view.busy || view.problem) $('bible-files-body').scrollTop = 0;
  }

  async function open() {
    Object.assign(view, { found: null, problem: '' });
    $('bible-files').hidden = false;
    draw();
    $('bible-files-close').focus();
    if (!view.free.length) {
      try { view.free = (await send('free')).free; } catch (e) { view.problem = sentence(e); }
      draw();
    }
  }
  function close() { $('bible-files').hidden = true; $('bible-search').focus(); }

  $('bible-manage').addEventListener('click', open);
  $('bible-files-close').addEventListener('click', close);
  $('bible-file').addEventListener('change', () => { const file = $('bible-file').files[0]; $('bible-file').value = ''; if (file) readFile(file); });
})();
