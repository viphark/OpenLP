// The order of service on paper (or a PDF): opened from the run sheet and the service menu. ?start=10:00&name=Morning
(() => {
  'use strict';
  const $ = (id) => document.getElementById(id);
  const params = new URLSearchParams(location.search);
  const KINDS = { songs: 'Song', bibles: 'Bible', media: 'Video', presentations: 'Presentation', images: 'Pictures' };
  const VERSES = { v: 'Verse', c: 'Chorus', b: 'Bridge', p: 'Pre-chorus', i: 'Intro', e: 'Ending', o: 'Other' };
  let service = [];
  const words = new Map();  // item id -> its slides' words

  const el = (tag, className, text) => {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text != null) node.textContent = text;
    return node;
  };
  const get = async (path) => {
    const r = await fetch('/api/sunday-prep/' + path, { cache: 'no-store' });
    if (!r.ok) throw new Error('HTTP ' + r.status);
    return r.json();
  };
  const clock = (d) => d.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' });
  const remember = (key, value) => { try { localStorage.setItem('al-print-' + key, value); } catch (e) { /* only for next time */ } };
  const recall = (key) => { try { return localStorage.getItem('al-print-' + key); } catch (e) { return null; } };

  function verseName(tag) {
    const m = /^([a-z])(\d+)[a-z]?$/i.exec(tag || '');
    return m && VERSES[m[1].toLowerCase()] ? VERSES[m[1].toLowerCase()] + ' ' + m[2] : '';
  }
  // the words as they are on the slides, without OpenLP's {formatting} tags; the same verse shown twice is printed once
  function slideWords(item) {
    const seen = new Set();
    const out = [];
    (item.slides || []).forEach((s) => {
      const text = String(s.text || '').replace(/<br\s*\/?>/gi, '\n').replace(/<[^>]+>|\{\/?[a-z0-9]+\}|\[-+\]/gi, '').replace(/\n{2,}/g, '\n').trim();
      const name = item.name === 'songs' ? verseName(s.tag) : '';
      if (!text || seen.has(name + text)) return;
      seen.add(name + text);
      const last = out[out.length - 1];
      if (last && name && last.name === name) last.text += '\n' + text; else out.push({ name, text });
    });
    // "Chorus", not "Chorus 1", when there is only the one
    const kind = (n) => n.replace(/ \d+$/, '');
    out.forEach((v) => { if (new Set(out.filter((o) => kind(o.name) === kind(v.name)).map((o) => o.name)).size === 1) v.title = kind(v.name); });
    return out;
  }

  function draw() {
    const sheet = $('sheet');
    const showWords = $('opt-words').checked;
    const planned = service.some((i) => i.minutes);
    sheet.classList.toggle('no-times', !$('opt-times').checked || !planned);
    sheet.classList.toggle('no-notes', !$('opt-notes').checked);
    $('opt-times').disabled = !planned;
    $('opt-times').parentElement.title = planned ? '' : 'Type minutes in the run sheet first';
    document.documentElement.style.setProperty('--size', $('opt-size').value + 'px');
    const [h, m] = (params.get('start') || '10:00').split(':').map(Number);
    const at = new Date();
    at.setHours(h || 0, m || 0, 0, 0);
    let last = '';
    $('items').replaceChildren(...service.flatMap((item) => {
      const rows = [];
      const section = item.section_break;
      if (section) {
        const heading = el('h2', '', section.title);
        const more = [section.time, section.who].filter(Boolean).join(' · ');
        if (more) heading.append(el('span', '', more));
        rows.push(heading);
      }
      const row = el('section', 'item');
      const main = el('div');
      const name = el('div', 'name', String(item.title || '').replace(/^Sunday Prep:\s*/, '').replace(/\.[A-Za-z0-9]{2,4}$/, ''));
      if (KINDS[item.plugin]) name.append(el('span', 'kind', ' · ' + KINDS[item.plugin]));
      main.append(name);
      if (item.notes) main.append(el('div', 'notes', item.notes));
      if (showWords && (words.get(item.id) || []).length) {
        const box = el('div', 'words');
        words.get(item.id).forEach((v) => { const p = el('p', 'verse'); if (v.name) p.append(el('b', '', v.title || v.name)); p.append(v.text); box.append(p); });
        main.append(box);
      }
      const time = clock(at);  // items without planned minutes don't repeat the time above them
      row.append(el('div', 'time', time === last ? '' : time), main, el('div', 'minutes', item.minutes ? item.minutes + ' min' : ''));
      last = time;
      at.setMinutes(at.getMinutes() + (item.minutes || 0));
      rows.push(row);
      return rows;
    }));
    if (!service.length) $('items').append(el('p', 'empty', 'The service is empty.'));
  }

  async function loadWords() {
    const wanted = service.filter((i) => ['songs', 'bibles', 'custom'].includes(i.plugin) && !words.has(i.id));
    if (!wanted.length) return;
    $('say').textContent = 'Getting the words…';
    $('print').disabled = true;
    let missed = 0;
    for (const item of wanted) {
      try { words.set(item.id, slideWords(await get('item/' + encodeURIComponent(item.id)))); } catch (e) { missed += 1; }
    }
    $('print').disabled = false;
    $('say').textContent = missed ? 'The words of ' + missed + (missed === 1 ? ' item' : ' items') + ' didn’t load. Reload this page to try again.' : '';
  }
  async function change() {
    ['times', 'notes', 'words'].forEach((k) => remember(k, $('opt-' + k).checked ? '1' : '0'));
    remember('size', $('opt-size').value);
    if ($('opt-words').checked) await loadWords();
    draw();
  }

  ['times', 'notes', 'words'].forEach((k) => { if (recall(k)) $('opt-' + k).checked = recall(k) === '1'; $('opt-' + k).addEventListener('change', change); });
  if ([...$('opt-size').options].some((o) => o.value === recall('size'))) $('opt-size').value = recall('size');
  $('opt-size').addEventListener('change', change);
  $('print').addEventListener('click', () => window.print());

  const name = params.get('name');
  if (name) document.title = 'Order of service: ' + name;  // also the name a saved PDF gets
  $('when').textContent = [name, new Date().toLocaleDateString([], { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' })].filter(Boolean).join(' · ');
  get('service').then((items) => { service = Array.isArray(items) ? items : items.items || []; return change(); })
    .catch(() => { $('say').textContent = 'OpenLP didn’t answer. Check it is open, then reload this page.'; });
})();
