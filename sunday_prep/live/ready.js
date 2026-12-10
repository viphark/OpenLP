/*
 * Sunday check panel (for the sound desk): what is wrong with the service right now, plus a tick-off checklist
 * for set-up and pack-down. Problems are worked out from the open service and the projector (no extra requests);
 * the checklist lives in this browser, ticks start again each day.
 */
(() => {
  'use strict';
  const $ = (id) => document.getElementById(id);
  const AL = window.AbundantLife;
  if (!AL || !$('ready')) return;
  const { el, store } = AL;

  const DEFAULT_ITEMS = ['Power on: desk, speakers, projector', 'Test every microphone', 'Check the projector picture is sharp',
    'Play a few seconds of a video to check the sound', 'Recording / livestream running', 'Fold-back and in-ear mix checked'];
  const ITEMS_KEY = 'al.check.items';
  const TICKS_KEY = 'al.check.ticks';
  const today = () => { const d = new Date(); return d.getFullYear() + '-' + String(d.getMonth() + 1).padStart(2, '0') + '-' + String(d.getDate()).padStart(2, '0'); };

  function readJson(key, fallback) { try { const v = JSON.parse(store.get(key)); return v == null ? fallback : v; } catch (e) { return fallback; } }
  const items = () => { const v = readJson(ITEMS_KEY, null); return Array.isArray(v) && v.length ? v.map(String) : DEFAULT_ITEMS.slice(); };
  const ticks = () => { const v = readJson(TICKS_KEY, {}); return v && v.day === today() && Array.isArray(v.done) ? v.done : []; };
  const saveTicks = (done) => store.set(TICKS_KEY, JSON.stringify({ day: today(), done }));

  // What is wrong with the service: [{ text, bad }], worst first. Pure: used by the panel and the tests.
  function problems(service) {
    const list = [];
    if (!service.length) list.push({ bad: true, text: 'The service is empty' });
    service.forEach((it) => {
      const name = String(it.title || 'An item').replace(/\.[A-Za-z0-9]{2,4}$/, '');
      if (it.valid === false) list.push({ bad: true, text: name + ': a file is missing or can’t be opened' });
      else if (!it.slides) list.push({ bad: true, text: name + ' has nothing to show' });
    });
    return list;
  }

  let loaded = false;  // don't call the service empty before it has been fetched
  function render() {
    const service = AL.state.service || [];
    const found = loaded ? problems(service) : [];
    const done = ticks();
    const list = items();
    const left = list.filter((t) => !done.includes(t)).length;
    const pill = $('ready-pill');
    const bad = found.length > 0;
    pill.textContent = bad ? found.length + (found.length === 1 ? ' problem' : ' problems') : (left ? left + ' to tick off' : 'All good');
    pill.className = 'ready-pill ' + (bad ? 'bad' : (left ? 'todo' : 'ok'));
    $('ready-problems').replaceChildren(...found.map((p) => el('li', { class: 'bad', text: p.text })));
    $('ready-problems').hidden = !found.length;
    $('ready-list').replaceChildren(...list.map((text, i) => {
      const box = el('input', { type: 'checkbox', id: 'ready-c' + i });
      box.checked = done.includes(text);
      box.addEventListener('change', () => {
        const now = ticks().filter((t) => t !== text);
        if (box.checked) now.push(text);
        saveTicks(now);
        render();
      });
      const remove = el('button', { type: 'button', class: 'link-btn small', title: 'Remove this from the list', 'aria-label': 'Remove ' + text, text: '×' });
      remove.addEventListener('click', () => { store.set(ITEMS_KEY, JSON.stringify(items().filter((t) => t !== text))); render(); });
      const label = el('label', { for: 'ready-c' + i, text });
      return el('li', {}, box, label, remove);
    }));
  }

  $('ready-form').addEventListener('submit', (e) => {
    e.preventDefault();
    const input = $('ready-new');
    const text = input.value.trim().slice(0, 80);
    if (!text) return;
    const list = items();
    if (!list.includes(text)) store.set(ITEMS_KEY, JSON.stringify(list.concat(text)));
    input.value = '';
    render();
  });
  $('ready-reset').addEventListener('click', () => { saveTicks([]); render(); });

  window.addEventListener('al-service', () => { loaded = true; render(); });
  AL.ready = { problems };
  render();
  setInterval(render, 3000);
})();
