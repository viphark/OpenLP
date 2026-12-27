/*
 * Abundant Life Live: the sound desk screen. Talks to OpenLP's own remote API (Settings > Remote) plus Sunday Prep's
 * small additions under /api/sunday-prep. OpenLP keeps doing the projecting; this page only tells it what to do.
 */
(() => {
  'use strict';

  const $ = (id) => document.getElementById(id);
  const API = location.origin;
  const MAC = /Mac|iPhone|iPad/.test(navigator.platform || navigator.userAgent || '');
  const FIND_KEY = MAC ? '⌘F' : 'Ctrl F';
  const TAGS = { V: ['Verse', '#2563EB'], C: ['Chorus', '#C9302C'], B: ['Bridge', '#7C3AED'], P: ['Pre-Chorus', '#0E7490'],
    I: ['Intro', '#4B5563'], E: ['Ending', '#A15C07'], O: ['Other', '#4B5563'] };
  const store = {
    get(key) { try { return localStorage.getItem(key); } catch (e) { return null; } },
    set(key, value) { try { localStorage.setItem(key, value); } catch (e) { /* private window */ } },
    remove(key) { try { localStorage.removeItem(key); } catch (e) { /* ignore */ } },
  };

  const state = {
    status: {}, token: '', plugins: [],
    ws: null, wsOpen: false, serviceKey: null, service: [], sections: {}, details: new Map(), collapsed: new Set(), collapsedFor: null,
    liveId: '', live: null, slide: 0, display: { blank: false, theme: false, desktop: false }, twelve: true,
    library: { tab: 'songs', rows: [], folder: 'All songs', sort: 'az', lang: 'all', seq: 0, folders: [] }, find: { results: [], sel: 0, seq: 0 },
    imageSeq: 0, prerollId: null,
  };

  // ----- small helpers -------------------------------------------------------------------------------------------
  function el(tag, attrs, ...children) {
    const node = document.createElement(tag);
    for (const [key, value] of Object.entries(attrs || {})) {
      if (value === undefined || value === null || value === false) continue;
      if (key === 'class') node.className = value;
      else if (key === 'text') node.textContent = value;
      else if (key.startsWith('on')) node.addEventListener(key.slice(2), value);
      else node.setAttribute(key, value === true ? '' : value);
    }
    for (const child of children.flat()) if (child !== null && child !== undefined) node.append(child);
    return node;
  }
  // choice: { label, action } puts a button in the message ("Removed 2 items" · Undo)
  function toast(message, choice) {
    const box = $('toast');
    box.replaceChildren(document.createTextNode(message));
    if (choice) box.append(el('button', { class: 'chip small toast-do', type: 'button', text: choice.label, onclick: () => { box.hidden = true; choice.action(); } }));
    box.hidden = false;
    clearTimeout(toast.timer);
    toast.timer = setTimeout(() => { box.hidden = true; }, choice ? 7000 : Math.max(2600, Math.min(5000, message.length * 55)));
  }
  function plain(html) {
    const div = document.createElement('div');
    div.innerHTML = String(html || '').replace(/<br\s*\/?>/gi, '\n');
    return div.textContent.trim();
  }
  function tagInfo(tag) {
    const text = String(tag || '');
    const letter = text.charAt(0).toUpperCase();
    if (TAGS[letter] && /^[A-Za-z]\d*$/.test(text)) {
      const number = text.slice(1);
      return { name: TAGS[letter][0] + (number && number !== '1' || letter === 'V' ? ' ' + (number || '1') : ''), colour: TAGS[letter][1] };
    }
    return { name: text ? 'Slide ' + text : '', colour: '#4B5563' };
  }
  // Songs: a readable card per slide (section, number and the words) instead of a tiny picture
  function lyricCard(slide, i, attrs) {
    const info = tagInfo(slide.tag);
    return el('button', Object.assign({ class: 'tile lyric', type: 'button', role: 'listitem' }, attrs),
      el('span', { class: 'lyric-head' }, el('i', { style: 'background:' + info.colour }), info.name || 'Slide ' + (i + 1), el('b', { text: String(i + 1) })),
      el('span', { class: 'lyric-words', text: slideText(slide) }));
  }
  // "V2", "C", "B" for the confidence monitor's next line
  function shortTag(tag) {
    const text = String(tag || '').toUpperCase();
    if (!/^[A-Z]\d*$/.test(text)) return '';
    return text.charAt(0) === 'V' ? (text.length > 1 ? text : 'V1') : (text.slice(1) === '1' ? text.charAt(0) : text);
  }
  function slideText(slide) { return slide ? (slide.text ? plain(slide.text) : plain(slide.html || slide.title || '')) : ''; }
  // "14:05" or "90:00": minutes and seconds, for timers that run longer than an hour
  function minutes(ms) {
    const s = Math.max(0, Math.floor(ms / 1000));
    return Math.floor(s / 60) + ':' + String(s % 60).padStart(2, '0');
  }
  function clockText(date, twelve) {
    let h = date.getHours();
    const m = String(date.getMinutes()).padStart(2, '0');
    if (!twelve) return String(h).padStart(2, '0') + ':' + m;
    const suffix = h >= 12 ? 'PM' : 'AM';
    h = h % 12 || 12;
    return h + ':' + m + ' ' + suffix;
  }
  function duration(ms) {
    const s = Math.max(0, Math.floor(ms / 1000));
    const h = Math.floor(s / 3600);
    const mm = String(Math.floor((s % 3600) / 60)).padStart(2, '0');
    const ss = String(s % 60).padStart(2, '0');
    return h ? h + ':' + mm + ':' + ss : mm + ':' + ss;
  }

  // ----- talking to OpenLP ---------------------------------------------------------------------------------------
  async function api(path, options = {}) {
    const headers = { 'Content-Type': 'application/json' };
    if (state.token) headers.Authorization = state.token;
    // OpenLP can be busy for a while (opening a service, a big PowerPoint); after this it isn't answering at all
    const stop = new AbortController();
    const timer = setTimeout(() => stop.abort(), options.wait || 45000);
    let response;
    try {
      response = await fetch(API + path, {
        method: options.method || 'GET', headers, cache: 'no-store', signal: stop.signal,
        body: options.body ? JSON.stringify(options.body) : undefined,
      });
    } finally { clearTimeout(timer); }
    if (response.status === 401) { showLogin(); throw new Error('login'); }
    if (!response.ok) {
      const error = new Error(path + ' ' + response.status);
      try { error.reason = (await response.json()).error || ''; } catch (e) { error.reason = ''; }
      throw error;
    }
    if (response.status === 204) return null;
    const type = response.headers.get('content-type') || '';
    return type.includes('json') ? response.json() : response.text();
  }
  const post = (path, body) => api(path, { method: 'POST', body: body || {} });

  async function act(promise, failMessage) {
    try { await promise; } catch (e) { if (e.message !== 'login') toast(failMessage || 'OpenLP did not respond'); }
  }

  function connectSocket() {
    const port = state.status.ws_port || 4317;
    let socket;
    try { socket = new WebSocket('ws://' + location.hostname + ':' + port); } catch (e) { return retrySocket(); }
    state.ws = socket;
    socket.onopen = () => { state.wsOpen = true; setConnection(true); };
    socket.onmessage = async (event) => {
      try {
        // OpenLP sends its updates as binary frames
        const text = typeof event.data === 'string' ? event.data : await event.data.text();
        const data = JSON.parse(text);
        if (data && data.results) onState(data.results);
      } catch (e) { /* not for us */ }
    };
    socket.onclose = () => { state.wsOpen = false; setConnection(false); retrySocket(); };
    socket.onerror = () => socket.close();
  }
  function retrySocket() {
    clearTimeout(retrySocket.timer);
    retrySocket.timer = setTimeout(connectSocket, 2000);
  }
  // If the websocket can't connect (e.g. blocked port), ask OpenLP every 1.5 s instead.
  async function pollFallback() {
    if (!state.wsOpen) {
      try {
        const live = await api('/api/v2/controller/live-items');
        const slides = (live && live.slides) || [];
        const index = Math.max(0, slides.findIndex((s) => s.selected));
        const service = await api('/api/sunday-prep/service');
        onState({ item: live && live.id || '', slide: index, service: JSON.stringify(service.map((i) => i.id)),
          blank: state.display.blank, theme: state.display.theme, display: state.display.desktop, twelve: state.twelve }, service);
        setConnection(true, true);
      } catch (e) { setConnection(false); }
    }
    setTimeout(pollFallback, 1500);
  }
  function setConnection(ok, polling) {
    state.connected = ok;
    state.polling = !!polling;
    renderDisplay();
  }

  function onState(r, preloadedService) {
    state.twelve = r.twelve !== false;
    state.display = { blank: !!r.blank, theme: !!r.theme, desktop: !!r.display };
    renderDisplay();
    const serviceKey = String(r.service);
    if (serviceKey !== state.serviceKey) {
      state.serviceKey = serviceKey;
      refreshService(preloadedService);
    }
    const itemId = String(r.item || '');
    const slide = Number(r.slide) || 0;
    if (itemId !== state.liveId) {
      state.liveId = itemId;
      state.slide = slide;
      window.dispatchEvent(new Event('al-live'));
      loadLive();
    } else if (slide !== state.slide) {
      state.slide = slide;
      renderLive();
    }
    refreshLiveImage();
  }

  // ----- service flow --------------------------------------------------------------------------------------------
  function sectionFor(item, previous) {
    const t = item.title.toLowerCase();
    if (/announce|welcome|pre.?roll|countdown|walk.?in|pre.?service/.test(t)) {
      // the same welcome image is often shown again at the end: then it belongs to the closing
      if (!previous || previous === 'PRE-SERVICE') return 'PRE-SERVICE';
      return previous === 'MESSAGE' || previous === 'CLOSING' ? 'CLOSING' : previous;
    }
    if (/giving|tithe|offering|building fund|donat|communion|lord'?s supper/.test(t)) return 'GIVING & COMMUNION';
    if (/closing|benediction|dismiss|goodbye/.test(t)) return 'CLOSING';
    if (/sermon|message|preach/.test(t) || item.kind === 'bible' || item.kind === 'presentation') return 'MESSAGE';
    if (item.kind === 'song' || item.kind === 'video' || /worship|karaoke/.test(t)) return 'WORSHIP';
    return previous || 'PRE-SERVICE';
  }

  // One change in OpenLP asks for this two or three times (our own refresh, and OpenLP's news of it): one request
  // at a time, and one more afterwards if something changed meanwhile.
  function refreshService(preloaded) {
    if (preloaded) return showService(preloaded);
    if (state.refreshing) { state.refreshAgain = true; return state.refreshing; }
    state.refreshing = (async () => {
      do {
        state.refreshAgain = false;
        let items;
        try { items = await api('/api/sunday-prep/service'); } catch (e) { return; }
        if (!state.refreshAgain) await showService(items);
      } while (state.refreshAgain);
    })().finally(() => { state.refreshing = null; });
    return state.refreshing;
  }
  async function showService(items) {
    state.service = items || [];
    window.dispatchEvent(new Event('al-service'));
    // keep the slides of items that haven't changed (rev), so clicking through the service is instant
    const revs = new Map(state.service.map((i) => [i.id, i.rev]));
    for (const [id, kept] of state.details) if (revs.has(id) ? kept.rev !== revs.get(id) : id !== state.liveId) state.details.delete(id);
    state.sections = {};
    state.autoSections = {};
    // the operator's own section breaks (kept in the service file); without any, sections are guessed from titles
    state.customSections = state.service.some((i) => i.section_break);
    let previous = null;
    let head = null;
    for (const item of state.service) {
      item.auto = sectionFor(item, previous);
      previous = item.auto;
      state.autoSections[item.id] = item.auto;
      if (state.customSections) {
        if (item.section_break) head = item.section_break;
        item.head = head;
        item.section = head ? head.title : '';
      } else {
        item.head = null;
        item.section = item.auto;
      }
      state.sections[item.id] = item.section;
    }
    if (!state.liveId) renderFlow();
    loadStatus();
    renderPreroll();
    if (state.liveId) loadLive(); else renderLive();
  }

  function bindFlowDrop() {
    const flow = $('flow');
    flow.addEventListener('dragover', (e) => { if (state.libDrag) { e.preventDefault(); clearDropMarks(); const last = flow.querySelector('.flow-item:last-child, .flow-item:last-of-type'); if (last) last.classList.add('drop-after'); } });
    flow.addEventListener('drop', (e) => { if (state.libDrag) { e.preventDefault(); clearDropMarks(); addTo(state.libDrag, 'end', 'at the end'); endLibraryDrag(); } });
  }

  // ----- sections in the flow: headings that can be folded away, named and timed by the operator ----------------
  // The first item of each section stands for the section (its id is the section's key).
  function groupOf(id) {
    let key = null;
    let section = null;
    for (let i = 0; i < state.service.length; i++) {
      const item = state.service[i];
      if (i === 0 || item.section !== section || (state.customSections && item.section_break)) { section = item.section; key = item.id; }
      if (item.id === id) return key;
    }
    return null;
  }
  function groupItems(key) {
    const start = state.service.findIndex((i) => i.id === key);
    if (start < 0) return [];
    const out = [state.service[start]];
    for (let i = start + 1; i < state.service.length; i++) {
      const item = state.service[i];
      if (item.section !== state.service[start].section || (state.customSections && item.section_break)) break;
      out.push(item);
    }
    return out;
  }
  function flowHead(item, key, hasLive) {
    const head = state.customSections ? item.head : null;
    const folded = state.collapsed.has(key) && !hasLive;
    const count = groupItems(key).length;
    const toggle = () => { if (state.collapsed.has(key)) state.collapsed.delete(key); else state.collapsed.add(key); saveCollapsed(); renderFlow(); };
    return el('div', {
      class: 'flow-head' + (head ? ' custom' : '') + (folded ? ' folded' : '') + (hasLive ? ' has-live' : ''),
      role: 'button', tabindex: '0', 'aria-expanded': folded ? 'false' : 'true', 'data-key': key,
      title: (folded ? 'Show' : 'Fold away') + ' this section · drag it to move the whole section · right-click for more',
      onclick: (e) => { if (!e.target.closest('.fh-more')) toggle(); },
      onkeydown: (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); toggle(); } },
      oncontextmenu: (e) => { e.preventDefault(); showMenu(null, sectionMenu(item), { x: e.clientX, y: e.clientY }); },
      ondragover: (e) => { if (state.libDrag) { e.preventDefault(); e.stopPropagation(); markDrop(e, e.currentTarget); } },
      ondrop: (e) => {
        if (!state.libDrag) return;
        e.preventDefault(); e.stopPropagation();
        const after = e.currentTarget.classList.contains('drop-after');
        clearDropMarks();
        addTo(state.libDrag, (after ? 'under:' : 'before:') + item.id, after ? 'first in ' + item.section : 'before ' + item.section);
        endLibraryDrag();
      },
    },
    el('span', { class: 'fh-chev', 'aria-hidden': 'true', text: folded ? '▸' : '▾' }),
    el('span', { class: 'fh-title', text: item.section }),
    el('span', { class: 'fh-meta' },
      head && head.time ? el('span', { class: 'fh-time', text: head.time }) : null,
      head && head.who ? el('span', { class: 'fh-who', text: head.who }) : null,
      folded ? el('span', { class: 'fh-count', text: count + (count === 1 ? ' item' : ' items') }) : null,
      el('span', { class: 'fh-status', 'aria-live': 'polite' })),
    el('button', { class: 'fh-more', type: 'button', 'aria-label': 'Section options for ' + item.section, title: 'Rename, time, move or remove this section',
      onclick: (e) => { e.stopPropagation(); showMenu(e.currentTarget, sectionMenu(item)); } }, '⋯'));
  }
  function collapsedReady() { if (state.collapsedFor !== collapsedKey()) { state.collapsedFor = collapsedKey(); loadCollapsed(); } }
  function collapsedKey() { return 'al-folded:' + (state.status.service_file || state.status.service || ''); }
  function loadCollapsed() { try { state.collapsed = new Set(JSON.parse(store.get(collapsedKey()) || '[]')); } catch (e) { state.collapsed = new Set(); } }
  function saveCollapsed() { store.set(collapsedKey(), JSON.stringify([...state.collapsed])); }
  function sectionMenu(item) {
    const key = groupOf(item.id);
    const first = state.service.find((i) => i.id === key) || item;
    const items = [{ heading: item.section || 'Section' }];
    items.push({ label: 'Edit sections…', action: () => openSections(first.id) });
    const Flow = window.AbundantFlow;
    if (state.customSections && first.section_break) {
      items.push({ label: 'Remove this section break', note: 'keeps the items', action: () => saveBreaks([{ id: first.id, title: '' }]) });
    }
    if (Flow) items.push(...Flow.sectionItems(first, key));
    items.push('sep',
      { label: 'Fold every section', action: () => { state.collapsed = new Set(state.service.map((i) => groupOf(i.id))); saveCollapsed(); renderFlow(); } },
      { label: 'Unfold every section', action: () => { state.collapsed.clear(); saveCollapsed(); renderFlow(); } });
    return items;
  }
  async function saveBreaks(breaks, clearOthers) {
    try {
      await post('/api/sunday-prep/sections', { breaks, clear_others: !!clearOthers });
      await refreshService();
      return true;
    } catch (e) { if (e.message !== 'login') toast('OpenLP could not change the sections'); return false; }
  }

  // Edit sections: the whole order of service in one list, a heading (name, time, who) above any item
  const SECTION_IDEAS = ['Pre-service', 'Welcome', 'Praise & Worship', 'Announcements', 'Tithes & Offering', 'Bible reading',
    'Sermon', 'Response', 'Communion', 'Prayer', 'Special item', 'Closing'];
  function openSections(focusId, startNew) {
    const list = $('sx-list');
    const rows = state.service.map((item) => {
      const brk = state.customSections ? item.section_break
        : (groupOf(item.id) === item.id ? { title: titleCase(item.auto), time: '', who: '' } : null);
      return { item, brk: brk ? { ...brk } : null };
    });
    if (startNew) {
      const row = rows.find((r) => r.item.id === focusId);
      if (row && !row.brk) row.brk = { title: '', time: '', who: '' };
    }
    const draw = (focus) => {
      list.replaceChildren(...rows.map((row, i) => {
        const field = (key, label, placeholder, cls) => el('input', { class: cls, value: row.brk[key] || '', placeholder, 'aria-label': label, maxlength: '60',
          list: key === 'title' ? 'sx-ideas' : null, oninput: (e) => { row.brk[key] = e.target.value; } });
        const head = row.brk
          ? el('div', { class: 'sx-break', 'data-id': row.item.id },
            field('title', 'Section name', 'Section name, e.g. Praise & Worship', 'sx-title'),
            field('time', 'Time', 'Time', 'sx-time'),
            field('who', 'Who leads it', 'Who (optional)', 'sx-who'),
            el('button', { class: 'chip small', type: 'button', title: 'Remove this section break', 'aria-label': 'Remove this section break',
              onclick: () => { row.brk = null; draw(); } }, '✕'))
          : el('button', { class: 'sx-add', type: 'button', onclick: () => { row.brk = { title: '', time: '', who: '' }; draw(row.item.id); } },
            '+ New section here');
        return el('div', { class: 'sx-row' + (i === 0 && !row.brk ? ' first' : '') }, head,
          el('div', { class: 'sx-item' }, el('span', { class: 'sx-kind', text: kindLabel(row.item.kind) }), el('span', { text: cleanTitle(row.item.title) })));
      }));
      const target = focus && list.querySelector('.sx-break[data-id="' + CSS.escape(focus) + '"] .sx-title');
      if (target) { target.focus(); target.scrollIntoView({ block: 'center' }); }
    };
    $('sx-status').textContent = state.customSections ? ''
      : 'These are the sections ALLive guessed from the titles. Rename them, add your own, then Save.';
    $('sx-save').onclick = async () => {
      const breaks = rows.filter((r) => r.brk && r.brk.title.trim()).map((r) => ({ id: r.item.id, title: r.brk.title.trim(), time: r.brk.time || '', who: r.brk.who || '' }));
      $('sx-status').textContent = 'Saving…';
      if (await saveBreaks(breaks, true)) {
        $('sections-dialog').hidden = true;
        toast(breaks.length ? 'Sections saved in the service. Save the service to keep them.' : 'Back to automatic sections');
      } else $('sx-status').textContent = 'Couldn’t save the sections.';
    };
    $('sx-auto').onclick = async () => {
      if (await saveBreaks([], true)) { $('sections-dialog').hidden = true; toast('Back to automatic sections'); }
    };
    $('sx-auto').hidden = !state.customSections;
    $('sections-dialog').hidden = false;
    draw(focusId);
    if (!focusId) { const f = list.querySelector('input, .sx-add'); if (f) f.focus(); }
  }
  function titleCase(text) { return String(text || '').toLowerCase().replace(/(^|[\s&-])([a-z])/g, (m, a, b) => a + b.toUpperCase()); }
  function kindLabel(kind) { return { song: 'Song', bible: 'Bible', custom: 'Slide', images: 'Pictures', video: 'Video', presentation: 'Sermon', cue: 'Part' }[kind] || ''; }

  // Section times: the live section's heading says how long is left before the next section is due, or how far over
  function clockOf(text) {
    const m = /^\s*(\d{1,2})[:.](\d{2})\s*(am|pm|a\.m\.|p\.m\.)?\s*$/i.exec(String(text || ''));
    if (!m) return null;
    let h = Number(m[1]);
    const min = Number(m[2]);
    if (h > 23 || min > 59) return null;
    const pm = m[3] && /^p/i.test(m[3]);
    if (m[3] && h === 12) h = pm ? 12 : 0; else if (pm) h += 12;
    const d = new Date(); d.setHours(h, min, 0, 0);
    return d;
  }
  function paintSectionTimes() {
    document.querySelectorAll('#flow .flow-head .fh-status').forEach((n) => { n.textContent = ''; n.className = 'fh-status'; });
    if (!state.customSections || !state.liveId) return;
    const key = groupOf(state.liveId);
    const items = groupItems(key);
    // due: when the next heading that has a time starts
    const from = state.service.indexOf(items[items.length - 1]) + 1;
    const after = state.service.slice(from).find((i) => i.section_break && clockOf(i.section_break.time));
    const due = after && clockOf(after.section_break.time);
    const node = document.querySelector('#flow .flow-head[data-key="' + CSS.escape(key || '') + '"] .fh-status');
    if (!node || !due) return;
    const left = Math.round((due - Date.now()) / 60000);
    node.textContent = left >= 0 ? left + ' min left' : -left + ' min over';
    node.classList.toggle('over', left < 0);
    node.classList.toggle('soon', left >= 0 && left <= 2);
  }

  function renderFlow() {
    if (state.dragging) { state.drawAfterDrag = true; return; }  // the row being dragged must not vanish
    const flow = $('flow');
    const Flow = window.AbundantFlow;
    const active = document.activeElement && document.activeElement.closest && document.activeElement.closest('#flow .flow-item');
    const keepFocus = active ? active.dataset.id : null;  // keyboard users stay on their row when the list redraws
    flow.replaceChildren();
    if (!state.service.length) {
      flow.append(el('div', { class: 'empty' }, 'This service is empty. Add songs, Bible passages, videos and slides from Libraries, or open a service.',
        el('span', { class: 'empty-do' }, el('button', { class: 'chip', type: 'button', text: 'Open a service…', onclick: (e) => { e.stopPropagation(); serviceMenu(); } }))));
      if (window.AbundantFlow) window.AbundantFlow.drawn();
      return;
    }
    let section = null;
    let groupKey = null;
    collapsedReady();
    const liveGroup = groupOf(state.liveId);
    state.service.forEach((item, index) => {
      if (index === 0 || item.section !== section || (state.customSections && item.section_break)) {
        section = item.section;
        groupKey = item.id;
        if (section) flow.append(flowHead(item, groupKey, liveGroup === groupKey));
      }
      if (state.collapsed.has(groupKey) && liveGroup !== groupKey) return;
      const live = item.id === state.liveId;
      const cue = item.kind === 'cue';
      const row = el('div', {
        class: 'flow-item' + (live ? ' live' : '') + (item.id === state.previewId ? ' selected' : '') + (item.valid ? '' : ' invalid')
          + (cue ? ' cue' : '') + (Flow && Flow.isPicked(item.id) ? ' picked' : ''), role: 'listitem',
        ondblclick: (e) => { if (!e.target.closest('.del, .more') && !(e.metaKey || e.ctrlKey || e.shiftKey)) { e.preventDefault(); showItem(item.id, 0); } },
        'aria-current': live ? 'true' : null, 'data-id': item.id,
        oncontextmenu: (e) => { e.preventDefault(); showMenu(null, flowMenu(item, row), { x: e.clientX, y: e.clientY }); },
        ondragover: (e) => { if (state.libDrag) { e.preventDefault(); e.stopPropagation(); markDrop(e, row); } },
        ondrop: (e) => {
          if (!state.libDrag) return;
          e.preventDefault();
          e.stopPropagation();
          const after = row.classList.contains('drop-after');
          clearDropMarks();
          // on the first item of a section: between its heading and the item
          addTo(state.libDrag, (after ? 'after:' : item.section_break && state.customSections ? 'under:' : 'before:') + item.id, (after ? 'after ' : 'before ') + cleanTitle(item.title));
          endLibraryDrag();
        },
      },
      el('span', { class: 'grip', 'aria-hidden': 'true', title: 'Drag to move' }),
      el('button', {
        class: 'go', type: 'button', title: 'Click to preview · double-click (or Enter) to show ' + cleanTitle(item.title) + ' on the projector · Alt+↑/↓ moves it · Delete removes it',
        onclick: (e) => { if (!Flow || !Flow.click(e, item.id)) previewItem(item.id); },
        onkeydown: (e) => {
          if (e.key === 'Enter') {
            e.preventDefault(); e.stopPropagation();
            showItem(item.id, 0);
          } else if (e.altKey && (e.key === 'ArrowUp' || e.key === 'ArrowDown')) {
            e.preventDefault(); e.stopPropagation();
            moveBy(item.id, e.key === 'ArrowUp' ? -1 : 1);
          } else if (e.key === 'ContextMenu' || (e.shiftKey && e.key === 'F10')) {
            e.preventDefault(); e.stopPropagation();
            const r = row.getBoundingClientRect();
            showMenu(null, flowMenu(item, row), { x: r.left + 24, y: r.bottom });
          } else if (e.key === 'Delete' || e.key === 'Backspace') {
            e.preventDefault(); e.stopPropagation();
            if (Flow && Flow.picked().length > 1 && Flow.isPicked(item.id)) Flow.removePicked(); else askRemove(item, row);
          }
        },
      }, el('span', { class: 't', text: cleanTitle(item.title) + (live ? ' · LIVE' : '') }),
      item.notes ? el('span', { class: 'note-mark', title: item.notes, 'aria-label': 'has notes', text: '✎' }) : null,
      item.speaker ? el('span', { class: 'say-mark', title: 'Words for the MC or speaker: ' + item.speaker.slice(0, 300), text: 'words' }) : null,
      item.own_words ? el('span', { class: 'own-mark', title: 'The words are changed for this service only', text: 'own words' }) : null,
      item.loop_video ? el('span', { class: 'loop-mark', title: 'Plays again when it ends', 'aria-label': 'loops', text: '⟳' }) : null,
      item.minutes ? el('span', { class: 'mins', title: 'Planned: ' + item.minutes + ' minutes', text: item.minutes + ' min' }) : null,
      el('span', { class: 'n', text: item.slides > 1 ? String(item.slides) : '' })),
      el('button', { class: 'more', type: 'button', 'aria-label': 'Options for ' + cleanTitle(item.title), title: 'Edit, notes, duplicate, move…',
        onclick: (e) => { e.stopPropagation(); showMenu(e.currentTarget, flowMenu(item, row)); } }, '⋯'),
      el('button', { class: 'del', type: 'button', 'aria-label': 'Remove ' + cleanTitle(item.title) + ' from the service',
        title: 'Remove from the service', onclick: (e) => { e.stopPropagation(); askRemove(item, row); } }, '×'));
      flow.append(row);
      if (state.addAfter === item.id) flow.append(el('div', { class: 'add-here', role: 'status' }, el('span', { text: 'New items go here' }),
        el('button', { class: 'link-btn small', type: 'button', text: 'Cancel', onclick: () => { state.addAfter = null; renderFlow(); } })));
    });
    if (state.addAfter && !state.service.some((i) => i.id === state.addAfter)) state.addAfter = null;
    if (Flow) Flow.drawn();
    const current = flow.querySelector('.flow-item.live');
    if (current) current.scrollIntoView({ block: 'nearest' });
    const target = (state.focusId && state.service.some((i) => i.id === state.focusId)) ? state.focusId : keepFocus;
    if (target) {
      const again = flow.querySelector(`.flow-item[data-id="${target}"] .go`);
      if (again) { again.focus(); if (target === state.focusId) state.focusId = null; }
    }
  }

  // ----- editing the service: move and remove (OpenLP does the change; the screen follows) ------------------------
  function clearDropMarks() { document.querySelectorAll('.drop-before, .drop-after').forEach((n) => n.classList.remove('drop-before', 'drop-after')); }
  function markDrop(e, node) {
    const box = node.getBoundingClientRect();
    clearDropMarks();
    node.classList.add(e.clientY > box.top + box.height / 2 ? 'drop-after' : 'drop-before');
  }
  async function moveBy(id, step) {
    const Flow = window.AbundantFlow;
    state.focusId = id;
    await Flow.run('nudge', { ids: Flow.isPicked(id) ? Flow.picked() : [id], by: step });
  }
  function askRemove(item, row) {
    const button = row.querySelector('.del');
    if (!row.classList.contains('confirm')) {
      row.classList.add('confirm');
      button.textContent = 'Remove?';
      button.focus();
      clearTimeout(askRemove.timer);
      askRemove.timer = setTimeout(() => { row.classList.remove('confirm'); button.textContent = '×'; }, 4000);
      return;
    }
    clearTimeout(askRemove.timer);
    const index = state.service.findIndex((i) => i.id === item.id);
    const neighbour = state.service[index + 1] || state.service[index - 1];
    if (item.id === state.liveId) state.removedLive = { id: item.id, nextId: state.service[index + 1] ? state.service[index + 1].id : null };
    state.focusId = neighbour ? neighbour.id : null;
    refreshService(state.service.filter((i) => i.id !== item.id));
    window.AbundantFlow.remove([item.id], '“' + cleanTitle(item.title) + '”');
  }
  const cleanTitle = (title) => String(title).replace(/^Sunday Prep:\s*/, '');

  async function detail(id) {
    if (!id) return null;
    if (state.details.has(id)) return state.details.get(id).promise;
    const promise = api('/api/sunday-prep/item/' + encodeURIComponent(id)).catch(() => null);
    const item = state.service.find((i) => i.id === id);
    state.details.set(id, { rev: item && item.rev, promise });
    const result = await promise;
    if (!result) state.details.delete(id);
    return result;
  }

  // ----- pre-roll ------------------------------------------------------------------------------------------------
  async function renderPreroll() {
    const candidates = state.service.filter((i) => i.auto === 'PRE-SERVICE' && (i.kind === 'images' || i.kind === 'video'));
    const item = candidates.find((i) => /announce|pre.?roll|welcome/i.test(i.title)) || candidates[0];
    state.prerollId = item ? item.id : null;
    if (!item) return renderFolderPreroll();
    state.prerollFolder = null;
    const data = await detail(item.id);
    if (!data || state.prerollId !== item.id) return;
    const seconds = item.loop_seconds || state.status.loop_delay || 8;
    $('preroll-chip').textContent = item.kind === 'video' ? 'Video' : 'Slide show · ' + seconds + 's · Loop';
    $('preroll-chip').disabled = item.kind === 'video';
    $('preroll-chip').onclick = (e) => { e.stopPropagation(); loopEditor($('preroll-chip'), item.id, seconds); };
    const grid = $('preroll-grid');
    grid.replaceChildren();
    grid.classList.toggle('many', data.slides.length > 6);
    data.slides.forEach((slide, index) => {
      grid.append(el('button', { class: 'tile', 'data-index': index, title: 'Show this slide', onclick: () => goLive(item.id, index) },
        el('div', { class: 'thumb' }, sizedImg(data, index, 480, data.aspect) || slideImg(slide, data.aspect) || slideText(slide).slice(0, 40)),
        el('span', { class: 'cap', text: prerollName(slide, index, item) })));
    });
    markPreroll();
  }
  // No pre-roll in this service: keep the section and show this week's pictures from the Sunday folder's
  // Announcements folder. Clicking one puts the announcement loop at the top of the service and starts it there.
  async function renderFolderPreroll() {
    let data = null;
    try { data = await api('/api/sunday-prep/preroll'); } catch (e) { /* keep the last list */ }
    if (state.prerollId) return;  // the service gained a pre-roll while we were asking
    if (!data) data = state.prerollFolder || { files: [] };
    const key = JSON.stringify(data.files);
    const grid = $('preroll-grid');
    $('preroll-chip').textContent = 'Not in the service';
    $('preroll-chip').disabled = true;
    $('preroll-next').textContent = data.files.length ? 'Click a picture to start the loop' : '';
    if (state.prerollFolder && state.prerollFolderKey === key && grid.childElementCount) return;
    state.prerollFolder = data;
    state.prerollFolderKey = key;
    grid.replaceChildren();
    grid.classList.toggle('many', data.files.length > 6);
    if (!data.files.length) {
      grid.append(el('p', { class: 'muted preroll-empty', text: data.folder
        ? 'No announcement pictures this week. Put them in the Sunday folder’s Announcements folder (1 Welcome.png, 2 …).'
        : 'Choose the Sunday folder in OpenLP (Tools → Sunday Prep → Choose Sunday folder) to show its announcements here.' }));
      return;
    }
    data.files.forEach((file, index) => {
      grid.append(el('button', { class: 'tile', 'data-index': index, title: 'Add the announcement loop to the top of the service and start it here',
        onclick: () => startFolderPreroll(index) },
      el('div', { class: 'thumb' }, el('img', { src: API + '/api/sunday-prep/preroll/' + index + '?v=' + file.version + '&w=480', alt: '', loading: 'lazy', decoding: 'async' })),
      el('span', { class: 'cap', text: /^\d+[\s._-]/.test(file.name) ? file.name : (index + 1) + ' ' + file.name })));
    });
  }

  async function startFolderPreroll(index) {
    try {
      await api('/api/sunday-prep/preroll/start', { method: 'POST', body: { slide: index } });
      toast('Announcements added to the top of the service and started');
    } catch (e) {
      toast('Couldn’t start the announcements. Check the Announcements folder, then try again.');
    }
  }

  // "1 Welcome.png": the file's own number when it has one, otherwise its place in the loop
  function prerollName(slide, index, item) {
    const name = String(slide.text || slide.title || cleanTitle(item.title)).split(/[\\/]/).pop();
    return /^\d+[\s._-]/.test(name) ? name : (index + 1) + ' ' + name;
  }
  function markPreroll() {
    if (!state.prerollId) return;  // the Sunday folder's pictures, not in the service yet
    const live = state.liveId && state.liveId === state.prerollId;
    const tiles = $('preroll-grid').querySelectorAll('.tile');
    tiles.forEach((tile, index) => {
      tile.classList.toggle('live', live && index === state.slide);
      tile.classList.toggle('next', live && tiles.length > 1 && index === (state.slide + 1) % tiles.length);
    });
    $('preroll-next').textContent = live ? 'Next up · slide ' + ((state.slide + 1) % Math.max(tiles.length, 1) + 1) + ' of ' + tiles.length
      : (tiles.length ? 'Not showing · click a slide to start' : '');
  }

  // ----- live item -----------------------------------------------------------------------------------------------
  async function loadLive() {
    const id = state.liveId;
    if (!id) { state.live = null; renderLive(); renderFlow(); return; }
    if (!state.service.some((i) => i.id === id)) state.details.delete(id);
    const data = await detail(id);
    if (id !== state.liveId) return;
    state.live = data;
    renderFlow();
    renderLive();
  }

  // The live item can be missing from the service (it was removed while on screen): carry on from where it was
  function resumeIndex() {
    if (!state.removedLive || state.removedLive.id !== state.liveId) return -1;
    const at = state.service.findIndex((i) => i.id === state.removedLive.nextId);
    return at >= 0 ? at : (state.removedLive.nextId ? -1 : state.service.length);
  }
  function nextItem() {
    const index = state.service.findIndex((i) => i.id === state.liveId);
    if (index >= 0) return state.service[index + 1];
    if (!state.live) return state.service.find((i) => i.valid !== false);  // nothing live: start at the top
    const resume = resumeIndex();
    return resume >= 0 ? state.service[resume] : undefined;
  }

  // What to do when nothing is live: open a service, prepare one, or start it
  function renderGuide() {
    const idle = !state.live;
    $('main-card').classList.toggle('idle', idle);
    const guide = $('guide');
    guide.hidden = !idle;
    if (!idle) return;
    const empty = !state.service.length;
    const step = (n, title, text) => el('li', {}, el('b', { text: title }), el('span', { text }));
    guide.replaceChildren(
      el('h2', { text: empty ? 'No service open yet' : 'Ready when you are' }),
      empty
        ? el('ol', { class: 'guide-steps' },
          step(1, 'Open a service', 'Click the service name at the top of Service flow, then Open. Your Morning / Afternoon template is there too.'),
          step(2, 'Or let Sunday Prep build it', 'In OpenLP: Tools → Sunday Prep → Prepare this Sunday (announcements, sermon PDF, giving).'),
          step(3, 'Or build it here', 'Press ' + FIND_KEY + ' and type a song title, use + in Libraries, or + Part under Service flow for a prayer or offering.'))
        : el('p', { class: 'muted', text: 'Nothing is on the projector yet. Click any item in Service flow, a Pre-roll tile to start the walk-in loop, or NEXT to start at the top.' }),
      el('div', { class: 'guide-actions' },
        empty ? el('button', { class: 'nav next guide-go', type: 'button', onclick: openFind, text: 'Find a song (' + FIND_KEY + ')' }) : null,
        empty ? el('button', { class: 'chip', type: 'button', onclick: (e) => { e.stopPropagation(); serviceMenu(); }, text: 'Open a service…' }) : null));
  }

  async function renderLive() {
    // the previewed item went live (or left the service): the preview has done its job
    if (state.previewId && (state.previewId === state.liveId || !state.service.some((i) => i.id === state.previewId))) closePreview(false);
    const live = state.live;
    markPreroll();
    renderTimers();
    renderGuide();
    if (!live) {
      const first = nextItem();
      $('live-section').textContent = 'LIVE';
      $('live-title').textContent = 'Nothing live yet';
      $('live-meta').textContent = state.service.length ? 'Click an item in the service flow, or press NEXT to start' : '';
      $('live-pos').textContent = '';
      $('strip').replaceChildren();
      $('app').classList.remove('song-mode');
      setScreen('live', null, '');
      if (!state.previewId) {
        setScreen('next', null, '');
        $('next-label').textContent = '';
      }
      $('conf-now').textContent = '';
      $('conf-tag').textContent = '';
      $('conf-next').textContent = '';
      $('back').textContent = 'BACK';
      $('next').textContent = 'NEXT';
      $('live-edit').hidden = true;
      $('live-loop').hidden = true;
      $('live-song-edit').hidden = true;
      showMedia(null);
      $('next').disabled = !first;
      $('back').disabled = true;
      return;
    }
    $('next').disabled = false;
    $('back').disabled = false;
    const slides = live.slides || [];
    const index = Math.min(state.slide, Math.max(slides.length - 1, 0));
    const current = slides[index];
    $('live-section').textContent = state.sections[live.id] || 'LIVE';
    $('live-title').textContent = cleanTitle(live.title);
    const kindName = { song: 'Song', bible: 'Bible', custom: 'Custom slide', cue: 'Part without slides', images: 'Images', video: 'Video', presentation: 'Presentation' }[live.kind] || '';
    const kindText = live.kind === 'song' && live.key ? 'Key ' + live.key : kindName;
    $('live-meta').textContent = [kindText, slides.length > 1 ? slides.length + ' slides' : ''].filter(Boolean).join(' · ');
    const tag = current ? tagInfo(live.kind === 'song' ? current.tag : '').name : '';
    $('live-pos').textContent = slides.length ? [tag, 'slide ' + (index + 1) + ' of ' + slides.length].filter(Boolean).join(' · ') : '';

    // strip of every slide in the item: built once per item; a slide change only moves the live/next marks
    // (rebuilding every tile and picture on each slide change made the page lag on older Macs)
    const strip = $('strip');
    const songMode = live.kind === 'song';
    $('app').classList.toggle('song-mode', songMode);
    strip.classList.toggle('lyrics', songMode);
    if (state.stripFor !== live || strip.childElementCount !== slides.length) {
      state.stripFor = live;
      strip.replaceChildren();
      slides.forEach((slide, i) => {
        if (songMode) { strip.append(lyricCard(slide, i, { onclick: () => goLive(live.id, i), title: 'Show this slide' })); return; }
        const info = tagInfo(live.kind === 'song' ? slide.tag : '');
        strip.append(el('button', { class: 'tile', role: 'listitem', title: 'Show this slide', onclick: () => goLive(live.id, i) },
          el('div', { class: 'thumb' }, sizedImg(live, i, 480, live.aspect) || slideImg(slide, live.aspect) || bibleStage(live, slide) || slideText(slide).slice(0, 80)),
          el('span', { class: 'cap' }, info.name ? el('i', { style: 'background:' + info.colour }) : null, info.name || String(i + 1))));
      });
    }
    Array.from(strip.children).forEach((tile, i) => {
      tile.classList.toggle('live', i === index);
      tile.classList.toggle('next', i === index + 1);
    });
    const liveTile = strip.children[index];
    if (liveTile) liveTile.scrollIntoView({ block: 'nearest', inline: 'nearest' });

    // big live slide: the slide's own words or picture (the small Projector preview shows the real output)
    const text = slideText(current);
    const picture = current && current.img;
    setScreen('live', picture, picture ? '' : (live.kind === 'video' ? '▶ ' + cleanTitle(live.title) : text), live.aspect,
      fullSlide(live, index), bibleHtml(live, current), bibleLook(live));
    $('live-edit').hidden = !isOurBible(live);
    $('live-loop').hidden = !live.loop_seconds;
    $('live-song-edit').hidden = !(live.kind === 'song' && live.song_id);
    $('live-song-edit').onclick = () => window.AbundantLife.control.editSong(live.song_id, { item: live.id });
    if (live.loop_seconds) {
      $('live-loop').textContent = 'Loop · ' + live.loop_seconds + 's';
      $('live-loop').onclick = (e) => { e.stopPropagation(); loopEditor($('live-loop'), live.id, live.loop_seconds); };
    }
    showMedia(live);

    // up next: next slide, or the first slide of the next item
    let nextSlide = slides[index + 1];
    let nextAspect = live.aspect;
    let nextFull = fullSlide(live, index + 1);
    let nextItemData = live;
    let nextLabel = nextSlide ? (tagInfo(live.kind === 'song' ? nextSlide.tag : '').name || 'Slide ' + (index + 2)) : '';
    const following = nextItem();
    const atEnd = !nextSlide;
    // BACK and NEXT stay inside the live item: at its last (or first) slide they stop. Another item goes live by
    // double-clicking it in the service flow, so a song can't run on into the next one by accident.
    // A PowerPoint or Keynote has animations on those slides too (null: this file type can't tell how many).
    const show = live.slideshow;
    const lastSlide = atEnd && !live.loop_seconds && !(show && show.last !== 0);
    const firstSlide = index === 0 && !live.loop_seconds && !(show && show.first !== 0);
    $('next').textContent = 'NEXT';
    $('next').disabled = lastSlide;
    $('back').textContent = 'BACK';
    $('back').disabled = firstSlide;
    $('back').title = firstSlide ? 'First slide of this item' : show ? 'Back one animation or slide' : 'Back one slide';
    $('next').title = lastSlide ? 'Last slide of this item · double-click the next item in the service flow to show it' : show ? 'Next animation or slide' : 'Next slide';
    // the slide after next, ready before it is needed
    if (slides[index + 2] && fullSlide(live, index + 2)) new Image().src = fullSlide(live, index + 2);
    if (atEnd && following) {
      nextLabel = 'Next item · ' + cleanTitle(following.title);
      const data = await detail(following.id);
      if (state.live !== live) return;
      nextSlide = data && data.slides && data.slides[0];
      nextAspect = data && data.aspect;
      nextFull = fullSlide(data, 0);
      nextItemData = data;
    }
    if (!state.previewId) {
      setScreen('next', nextSlide && nextSlide.img, nextSlide ? slideText(nextSlide) : (atEnd ? 'End of service' : ''), nextAspect,
        nextFull, bibleHtml(nextItemData, nextSlide), bibleLook(nextItemData));
      $('next-label').textContent = nextLabel;
    }
    $('conf-tag').textContent = live.kind === 'song' && tag ? tag.toUpperCase() : '';
    // Words for songs, Bible and custom slides; for pictures, PDFs and videos say where we are instead of a file name
    const words = ['song', 'bible', 'custom'].includes(live.kind);
    const place = (i) => (live.kind === 'images' ? 'Picture ' : 'Slide ') + (i + 1) + ' of ' + slides.length;
    $('conf-now').textContent = words ? text.split('\n').slice(0, 3).join('\n') : (live.kind === 'video' ? '▶ Video' : place(index));
    const nextBits = atEnd && following ? [cleanTitle(following.title)]
      : [live.kind === 'song' ? shortTag(nextSlide && nextSlide.tag) : '', nextSlide ? (words ? slideText(nextSlide).split('\n')[0] : place(index + 1)) : ''];
    $('conf-next').textContent = nextSlide || following ? 'Next · ' + nextBits.filter(Boolean).join(' · ') : '';
  }

  // ----- video playback (OpenLP's web API has no media control, so Sunday Prep adds /media) ----------------------
  // Shown under the live screen whenever a video is live. Polls OpenLP twice a second while it is shown.
  const media = { id: null, timer: null, seeking: false, length: 0, busy: false };
  function showMedia(live) {
    const isVideo = !!(live && live.kind === 'video');
    $('media-bar').hidden = !isVideo;
    if (!isVideo) {
      media.id = null;
      clearInterval(media.timer); media.timer = null;
      return;
    }
    if (media.id !== live.id) {
      media.id = live.id;
      media.length = 0;
      paintMedia({ playing: false, position: 0, length: 0 });
    }
    if (!media.timer) media.timer = setInterval(pollMedia, 500);
    pollMedia();
  }
  async function pollMedia() {
    if (media.busy || !media.id) return;
    media.busy = true;
    try { paintMedia(await api('/api/sunday-prep/media')); } catch (e) { /* the next poll tries again */ } finally { media.busy = false; }
  }
  function paintMedia(m) {
    if (!m || m.video === false) return;
    const bar = $('media-bar');
    bar.classList.toggle('playing', !!m.playing);
    const play = $('media-play');
    play.title = m.playing ? 'Pause the video' : 'Play the video';
    play.setAttribute('aria-label', m.playing ? 'Pause' : 'Play');
    media.length = m.length || 0;
    const seek = $('media-seek');
    seek.max = String(media.length);
    seek.disabled = !media.length;
    if (!media.seeking) {
      seek.value = String(m.position || 0);
      $('media-time').textContent = duration(m.position || 0);
    }
    $('media-length').textContent = duration(media.length);
    if (m.loop !== undefined) $('media-loop').setAttribute('aria-pressed', String(!!m.loop));
    const volume = $('media-volume');
    if (m.volume != null && document.activeElement !== volume) volume.value = String(m.volume);
  }
  async function mediaDo(action, value) {
    try {
      paintMedia(await post('/api/sunday-prep/media', value === undefined ? { action } : { action, value }));
    } catch (e) {
      if (e.message !== 'login') toast(e.message.endsWith('409') ? 'No video is live' : 'OpenLP did not respond');
    }
  }
  function toggleMedia() { mediaDo($('media-bar').classList.contains('playing') ? 'pause' : 'play'); }

  // OpenLP saves PowerPoint slide pictures at 4:3 whatever the deck's shape; draw them back at the deck's real
  // shape inside the 16:9 boxes (aspect comes from the server; null leaves the picture as it is)
  function fitAspect(img, aspect) {
    if (!img) return img;
    const box = 16 / 9;
    const wide = aspect >= box;
    Object.assign(img.style, aspect ? { objectFit: 'fill', inset: '0', margin: 'auto',
      width: wide ? '100%' : (aspect / box * 100) + '%', height: wide ? (box / aspect * 100) + '%' : '100%' }
      : { objectFit: '', inset: '', margin: '', width: '', height: '' });
    return img;
  }

  function slideImg(slide, aspect) {
    return slide.img ? fitAspect(el('img', { src: slide.img, alt: '' }), aspect) : null;
  }

  // OpenLP's API only gives thumbnails (88px tall for pictures and PDF pages): fetch the slide's own picture
  // for the big screens, showing the thumbnail until it has arrived. OpenLP sends it at the width asked for
  // (1920 for the big screens), so a 4000-pixel photo doesn't have to be decoded on every slide change.
  function slideUrl(item, index, width) {
    return item && item.id != null && index >= 0 && (item.kind === 'images' || item.kind === 'presentation')
      ? API + '/api/sunday-prep/slide/' + encodeURIComponent(item.id) + '/' + index + '?w=' + width : '';
  }
  function fullSlide(item, index) { return slideUrl(item, index, 1920); }
  // a sharp tile picture (pictures and PDF pages); null for songs and other words
  function sizedImg(item, index, width, aspect) {
    const src = item && item.slides && item.slides[index] && item.slides[index].img ? slideUrl(item, index, width) : '';
    return src ? fitAspect(el('img', { src, alt: '', loading: 'lazy', decoding: 'async' }), aspect) : null;
  }

  // Bible passages from the Bible window: drawn in their real look (fonts, English and Khmer, layout), not as plain words
  function isOurBible(item) { return !!(item && item.kind === 'bible' && item.data && item.data.sunday_prep_bible); }
  function bibleHtml(item, slide) {
    return item && item.kind === 'bible' && slide && slide.html && slide.html.includes('al-bible') && window.AbundantBible ? slide.html : '';
  }
  // the look of its own a passage may have (undefined: the usual one)
  const bibleLook = (item) => (isOurBible(item) && item.data.sunday_prep_bible.look) || undefined;
  function bibleStage(item, slide) {
    const html = bibleHtml(item, slide);
    return html ? window.AbundantBible.stage(html, { footer: false, look: bibleLook(item) }) : null;
  }

  function setScreen(which, image, text, aspect, full, html, look) {
    const img = $(which + '-image');
    img.dataset.full = full && image ? full : '';
    if (image) {
      // keep the sharp picture if it's already the one showing; otherwise show the thumbnail first
      if (!(full && img.src === full)) img.src = image;
      if (full && img.src !== full) {
        const sharp = new Image();
        sharp.onload = () => { if (img.dataset.full === full) img.src = full; };
        sharp.src = full;
      }
    } else img.removeAttribute('src');
    fitAspect(img, image ? aspect : null);
    const box = $(which + '-text');
    box.classList.toggle('staged', !image && !!html);
    if (!image && html) box.replaceChildren(window.AbundantBible.stage(html, { footer: false, look }));
    else box.textContent = image ? '' : (text || '');
  }

  // The small Projector box: a small picture of what the projector shows, made by OpenLP after the slide has
  // settled. One at a time, and not for every step when someone clicks through slides quickly.
  function refreshLiveImage(delay = 600, tries = 0) {
    clearTimeout(refreshLiveImage.timer);
    refreshLiveImage.timer = setTimeout(async () => {
      const box = $('proj-screen');
      if (box && box.classList.contains('mirrored')) return;  // the live copy is showing: no screenshot needed
      if (state.previewLoading) { state.previewAgain = true; return; }
      state.previewLoading = true;
      state.previewAgain = false;
      let retry = false;
      try {
        const response = await fetch(API + '/api/sunday-prep/projector-preview?n=' + (++state.imageSeq), { cache: 'no-store' });
        if (response.status === 202) retry = tries < 12;  // the slide is still changing
        else if (response.status === 200) {
          const url = URL.createObjectURL(await response.blob());
          const img = $('proj-image');
          if (img.dataset.blob) URL.revokeObjectURL(img.dataset.blob);
          img.dataset.blob = url;
          img.src = url;
        }
      } catch (e) { /* OpenLP busy: keep the last picture */ }
      state.previewLoading = false;
      if (state.previewAgain) refreshLiveImage();
      else if (retry) refreshLiveImage(400, tries + 1);
    }, delay);
  }

  // ----- actions -------------------------------------------------------------------------------------------------
  // PREVIEW: one click on a service flow item shows it in the Up Next box only; a double-click (or Enter, or
  // Show on projector) puts it on the projector. Nothing reaches the projector by accident.
  function previewItem(id) {
    if (id === state.liveId) { closePreview(); return; }  // it's already showing: the Live screen is its preview
    if (state.previewId !== id) state.previewSlide = 0;
    state.previewId = id;
    document.querySelectorAll('#flow .flow-item').forEach((r) => r.classList.toggle('selected', r.dataset.id === id));
    renderPreview();
  }
  function closePreview(rerender = true) {
    if (!state.previewId) return;
    state.previewId = null;
    $('app').classList.remove('previewing');
    $('upnext-label').textContent = 'UP NEXT';
    $('upnext-tip').textContent = 'Click any slide below to jump to it';
    $('preview-tools').hidden = true;
    $('preview-wrap').hidden = true;
    state.previewStripFor = null;
    document.querySelectorAll('#flow .flow-item.selected').forEach((r) => r.classList.remove('selected'));
    if (rerender) renderLive();
  }
  function showItem(id, slide) {
    goLive(id, slide);
    if (state.previewId) closePreview();
  }
  async function renderPreview() {
    const id = state.previewId;
    if (!id) return;
    $('app').classList.add('previewing');
    $('upnext-label').textContent = 'PREVIEW';
    $('upnext-tip').textContent = 'Not on the projector yet · double-click the item, or press Show on projector';
    $('preview-tools').hidden = false;
    const data = await detail(id);
    if (state.previewId !== id) return;
    if (!data) { setScreen('next', null, 'Could not load this item'); $('next-label').textContent = ''; return; }
    const slides = data.slides || [];
    const index = Math.max(0, Math.min(state.previewSlide || 0, slides.length - 1));
    const slide = slides[index];
    setScreen('next', slide && slide.img, slide ? (data.kind === 'video' ? '▶ ' + cleanTitle(data.title) : slideText(slide)) : '', data.aspect,
      fullSlide(data, index), bibleHtml(data, slide), bibleLook(data));
    $('next-label').textContent = cleanTitle(data.title) + (slides.length > 1 ? ' · slide ' + (index + 1) + ' of ' + slides.length : '');
    const kindName = { song: 'Song', bible: 'Bible', custom: 'Custom slide', images: 'Images', video: 'Video', presentation: 'Presentation' }[data.kind] || '';
    $('preview-meta').replaceChildren(el('strong', { text: cleanTitle(data.title) }),
      document.createTextNode([kindName, slides.length > 1 ? slides.length + ' slides' : ''].filter(Boolean).join(' · ')));
    $('preview-strip-label').textContent = cleanTitle(data.title) + ': click a slide to preview it, double-click to show it on the projector';
    $('preview-wrap').hidden = false;
    // one tile per slide, built once per previewed item; a click only moves the highlight
    const strip = $('preview-strip');
    if (state.previewStripFor !== id || strip.childElementCount !== slides.length) {
      state.previewStripFor = id;
      strip.replaceChildren();
      strip.classList.toggle('lyrics', data.kind === 'song');
      slides.forEach((sl, i) => {
        if (data.kind === 'song') {
          strip.append(lyricCard(sl, i, { title: 'Click to preview this slide · double-click to show it on the projector',
            onclick: () => { state.previewSlide = i; renderPreview(); }, ondblclick: () => showItem(id, i) }));
          return;
        }
        const info = tagInfo(data.kind === 'song' ? sl.tag : '');
        strip.append(el('button', { class: 'tile', type: 'button', role: 'listitem',
          title: 'Click to preview this slide · double-click to show it on the projector',
          onclick: () => { state.previewSlide = i; renderPreview(); },
          ondblclick: () => showItem(id, i) },
        el('div', { class: 'thumb' }, sizedImg(data, i, 480, data.aspect) || slideImg(sl, data.aspect) || bibleStage(data, sl) || slideText(sl).slice(0, 80)),
        el('span', { class: 'cap' }, info.name ? el('i', { style: 'background:' + info.colour }) : null, info.name || String(i + 1))));
      });
    }
    Array.from(strip.children).forEach((tile, i) => {
      tile.classList.toggle('previewed', i === index);
      tile.setAttribute('aria-current', i === index ? 'true' : 'false');
    });
    const current = strip.children[index];
    if (current) current.scrollIntoView({ block: 'nearest', inline: 'nearest' });
  }

  function goLive(id, slide) { act(post('/api/sunday-prep/go', { id, slide })); }

  function next() {
    const slides = (state.live && state.live.slides) || [];
    const following = nextItem();
    if (!state.live) { if (following) goLive(following.id, 0); return; }
    if (state.live.slideshow) { step('next'); return; }
    if (state.slide >= slides.length - 1 && !state.live.loop_seconds) return;  // stays on this item's last slide
    act(post('/api/v2/controller/progress', { action: 'next' }));
  }
  // One click in a live PowerPoint or Keynote: its next animation, or the next slide. It never leaves the item.
  async function step(action) {
    if ($(action === 'next' ? 'next' : 'back').disabled) return;
    try {
      const done = await post('/api/sunday-prep/step', { action });
      if (done && done.moved === false) toast(action === 'next' ? 'That was the last animation in this presentation' : 'This is the start of the presentation');
    } catch (e) { toast('That didn’t reach OpenLP. Try again.'); }
  }
  function back() {
    if (state.live && state.live.slideshow) { step('previous'); return; }
    if (!state.live || (state.slide <= 0 && !state.live.loop_seconds)) return;  // stays on this item's first slide
    act(post('/api/v2/controller/progress', { action: 'previous' }));
  }

  function renderDisplay() {
    const mode = state.display.blank ? 'blank' : state.display.desktop ? 'desktop' : state.display.theme ? 'theme' : 'show';
    document.querySelectorAll('.dbtn').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.display === mode)));
    const overlay = $('live-overlay');
    const label = { blank: 'BLANK · the projector is black', desktop: 'DESKTOP · the projector shows the computer desktop', theme: 'THEME · showing the theme background' }[mode];
    overlay.hidden = !label;
    overlay.textContent = label || '';
    const conn = $('conn');
    if (state.off) return;  // "Sunday Prep off" stays until the page is reloaded
    if (state.connected === undefined) { conn.className = 'conn toolbar-status'; conn.textContent = 'Connecting…'; return; }
    if (!state.connected) {
      conn.className = 'conn toolbar-status bad';
      conn.textContent = 'Reconnecting to OpenLP…';
      conn.title = 'This page can’t reach OpenLP. Check OpenLP is open; it reconnects by itself.';
      return;
    }
    const desktop = state.output && state.output.in_charge ? 'Projector black (desktop)' : 'Projector showing desktop';
    const text = { show: 'Projector connected', blank: 'Projector blank (black)', desktop, theme: 'Projector showing theme' }[mode];
    conn.className = 'conn toolbar-status ok' + (mode === 'show' ? '' : ' warn');
    conn.textContent = text + (state.polling ? ' · slow link' : '');
    conn.title = (state.output && state.output.enabled
      ? (state.output.in_charge ? 'Chrome is drawing the projector' : 'Chrome projector not connected (or a Keynote/PowerPoint item is live): OpenLP is drawing the projector')
      : 'OpenLP is drawing the projector') + (state.polling ? '. Updates come every 1.5 s because the live link is blocked.' : '');
  }

  async function refreshOutput() {
    try { state.output = await api('/api/sunday-prep/projector/status'); } catch (e) { state.output = null; }
    renderDisplay();
  }

  // ----- timers + clock ------------------------------------------------------------------------------------------
  function timerKey() { const d = new Date(); return 'al-timers-' + d.toDateString() + '-' + (state.status.service_file || ''); }
  function timers() { try { return JSON.parse(store.get(timerKey()) || '{}'); } catch (e) { return {}; } }
  function renderTimers() {
    const t = timers();
    const section = (state.autoSections || {})[state.liveId];
    const now = Date.now();
    let changed = false;
    if (state.liveId && section && section !== 'PRE-SERVICE' && !t.service) { t.service = now; changed = true; }
    if (section === 'WORSHIP' && !t.worship) { t.worship = now; changed = true; }
    if (t.worship && !t.worshipEnd && section && section !== 'WORSHIP') { t.worshipEnd = now; changed = true; }
    if (changed) store.set(timerKey(), JSON.stringify(t));
  }
  // Planned lengths (minutes) and start times, per computer
  const PLAN_DEFAULTS = { worship: 20, service: 90 };
  function plan() { try { return Object.assign({}, PLAN_DEFAULTS, JSON.parse(store.get('al-plan') || '{}')); } catch (e) { return Object.assign({}, PLAN_DEFAULTS); } }
  function setPlan(key, minutes) { const p = plan(); p[key] = minutes; store.set('al-plan', JSON.stringify(p)); tick(); }
  function serviceLabel() { return state.status.service || 'Service'; }
  function startTime() {
    const saved = store.get('al-start-' + serviceLabel());
    if (saved && /^\d\d:\d\d$/.test(saved)) return saved;
    return /afternoon/i.test(serviceLabel()) ? '14:00' : '10:00';
  }
  function timeText(hhmm) { const [h, m] = hhmm.split(':').map(Number); const d = new Date(); d.setHours(h, m, 0, 0); return clockText(d, state.twelve); }

  function tick() {
    const now = new Date();
    paintSectionTimes();
    $('conf-clock').textContent = clockText(now, state.twelve);
    $('start-chip').textContent = timeText(startTime());
    const p = plan();
    const t = state.service.length ? timers() : {};
    const worship = t.worship ? (t.worshipEnd || now.getTime()) - t.worship : 0;
    const left = p.worship * 60000 - worship;
    const big = $('timer-big');
    big.classList.toggle('over', !!t.worship && !t.worshipEnd && left < 0);
    if (t.worshipEnd) {
      big.textContent = duration(worship);
      $('timer-name').textContent = 'Worship set took';
    } else {
      big.textContent = left < 0 ? '+' + duration(-left) : duration(left);
      $('timer-name').textContent = t.worship ? (left < 0 ? 'Worship set · over time' : 'Worship set') : 'Worship set · ' + p.worship + ' min';
    }
    $('timer-service').textContent = t.service ? minutes(now.getTime() - t.service).padStart(5, '0') : '00:00';
    $('timer-plan').textContent = minutes(p.service * 60000);
    $('conf-timer').textContent = t.worship && !t.worshipEnd ? (left < 0 ? duration(-left) + ' over' : duration(left) + ' left') : '';
    $('conf-timer').classList.toggle('over', !!t.worship && !t.worshipEnd && left < 0);
  }

  // ----- menus (service switcher, song folders, filters) and small one-line questions --------------------------------
  function closeMenu() {
    const menu = $('menu');
    if (menu.hidden) return;
    menu.hidden = true;
    if (state.menuFrom) { state.menuFrom.setAttribute('aria-expanded', 'false'); state.menuFrom = null; }
  }
  function placeMenu(anchor, at) {
    const menu = $('menu');
    menu.hidden = false;
    const r = at || anchor.getBoundingClientRect();
    menu.style.top = Math.min(window.innerHeight - menu.offsetHeight - 8, (at ? r.y : r.bottom + 6)) + 'px';
    menu.style.left = Math.max(8, Math.min(window.innerWidth - menu.offsetWidth - 8, at ? r.x : r.left)) + 'px';
    if (anchor && anchor.setAttribute) { anchor.setAttribute('aria-expanded', 'true'); state.menuFrom = anchor; }
  }
  // items: { label, checked, disabled, note, action } or 'sep' or { heading }
  function showMenu(anchor, items, at) {
    const menu = $('menu');
    menu.replaceChildren(...items.map((item) => {
      if (item === 'sep') return el('div', { class: 'menu-sep', role: 'separator' });
      if (item.heading) return el('div', { class: 'menu-heading', text: item.heading });
      return el('button', { class: 'menu-item', type: 'button', role: item.checked === undefined ? 'menuitem' : 'menuitemcheckbox',
        'aria-checked': item.checked === undefined ? null : String(!!item.checked), disabled: item.disabled,
        onclick: () => { closeMenu(); if (item.action) item.action(); } },
      el('span', { class: 'tick', text: item.checked ? '✓' : '' }), el('span', { text: item.label || item.text }),
      item.note ? el('span', { class: 'note', text: item.note }) : null);
    }));
    placeMenu(anchor, at);
    const first = menu.querySelector('.menu-item:not([disabled])');
    if (first && anchor && anchor.matches && anchor.matches(':focus-visible')) first.focus();
  }
  // A one-line question in a small pop-up (folder name, start time, minutes)
  function askText(anchor, { label, value, type, placeholder, okText }, done) {
    const input = el('input', { class: 'menu-input', type: type || 'text', value: value || '', placeholder: placeholder || '', 'aria-label': label });
    const form = el('form', { class: 'menu-form', onsubmit: (e) => { e.preventDefault(); const v = input.value.trim(); closeMenu(); if (v) done(v); } },
      el('label', { class: 'menu-heading', text: label }), input,
      el('div', { class: 'menu-actions' }, el('button', { class: 'link-btn', type: 'button', onclick: closeMenu, text: 'Cancel' }),
        el('button', { class: 'chip', type: 'submit', text: okText || 'OK' })));
    $('menu').replaceChildren(form);
    placeMenu(anchor);
    input.focus();
    input.select();
  }

  // How long each slide of a loop (pre-roll, giving, closing) stays up: this loop, or every loop
  function loopEditor(anchor, itemId, seconds) {
    const input = el('input', { class: 'menu-input', type: 'number', min: '2', max: '300', step: '1', value: String(seconds || 8), 'aria-label': 'Seconds per slide' });
    const save = async (all) => {
      const value = Math.round(Number(input.value));
      if (!(value >= 2 && value <= 300)) { input.focus(); return; }
      closeMenu();
      try {
        const done = await post('/api/sunday-prep/loop', { id: itemId, seconds: value, all });
        toast(all ? 'Every loop now shows each slide for ' + value + ' seconds' : 'This loop now shows each slide for ' + value + ' seconds');
        if (all) state.status.loop_delay = value;
        state.details.clear();
        refreshService();
        if (state.liveId) loadLive();
        return done;
      } catch (e) { toast('Couldn’t change the loop timing.'); }
    };
    const form = el('form', { class: 'menu-form', onsubmit: (e) => { e.preventDefault(); save(false); } },
      el('label', { class: 'menu-heading', text: 'Seconds each slide stays up' }), input,
      el('div', { class: 'menu-actions' },
        el('button', { class: 'link-btn', type: 'button', onclick: () => save(true), text: 'All loops', title: 'Every loop in this service, and new ones from now on' }),
        el('button', { class: 'chip', type: 'submit', text: 'This loop' })));
    $('menu').replaceChildren(form);
    placeMenu(anchor);
    input.focus();
    input.select();
  }

  async function serviceMenu() {
    const chip = $('service-chip');
    if (!$('menu').hidden && state.menuFrom === chip) { closeMenu(); return; }
    let data = null;
    try { data = await api('/api/sunday-prep/services'); } catch (e) { return; }
    const items = (data.services || []).map((svc) => ({
      label: svc.label + ' service', checked: svc.label === data.current, note: svc.prepared ? '' : 'not prepared yet',
      action: svc.label === data.current ? null : () => switchService(svc.label),
    }));
    if (!items.length) items.push({ label: 'No Morning/Afternoon templates found next to this service', disabled: true });
    if (data.modified) items.push({ label: 'Save this service first (⌘S) to switch', disabled: true });
    const file = window.AbundantLife.control ? window.AbundantLife.control.fileMenuItems(data.modified) : [];
    showMenu(chip, [{ heading: 'Switch service' }, ...items, ...file]);
  }
  async function switchService(label) {
    try {
      const { result } = await post('/api/sunday-prep/open-service', { label });
      toast({ unsaved: 'Save this service in OpenLP first (' + (MAC ? '⌘S' : 'Ctrl S') + '), then switch.',
        template: 'Opening the ' + label + ' template. Sunday Prep is preparing it on the computer.',
        prepared: 'Opened the ' + label + ' service.', missing: 'Couldn’t find the ' + label + ' service.' }[result] || 'Done');
    } catch (e) { if (e.message !== 'login') toast('OpenLP did not open it'); }
  }

  // ----- library -------------------------------------------------------------------------------------------------
  async function search(plugin, text) {
    try {
      const results = await api('/api/sunday-prep/search/' + plugin + '?text=' + encodeURIComponent(text));
      return Array.isArray(results) ? results : [];
    } catch (e) { return []; }
  }
  function hasPlugin(key) { return !state.plugins.length || state.plugins.includes(key); }
  const folderOf = (file) => { const parts = String(file).split(/[\\/]/); return parts.length > 1 ? parts[parts.length - 2] : ''; };
  function songMeta(song) {
    const authors = song && song.authors ? song.authors.filter((a) => !/^author unknown$/i.test(a)) : [];
    return ['Song', authors.length ? authors.join(' & ') : null, song && song.key ? 'Key ' + song.key : null].filter(Boolean).join(' · ');
  }
  function rowFor(plugin, result) {
    if (plugin === 'songs') {
      const song = state.library.byId && state.library.byId.get(Number(result[0]));
      return { plugin, id: result[0], title: String(result[1]), sub: song ? songMeta(song) : (result[2] ? String(result[2]) : 'Song'), song };
    }
    if (plugin === 'bibles') {
      const version = state.status.bible_version;
      return { plugin, id: result[0], title: String(result[0]), sub: ['Bible', version || null, result[1] ? '“' + String(result[1]).slice(0, 90) + '”' : null].filter(Boolean).join(' · ') };
    }
    const file = String(result[0]);
    const name = String(result[1] || file.split(/[\\/]/).pop());
    const kind = { media: 'Video', presentations: 'Presentation', images: 'Image', custom: 'Custom slide' }[plugin] || plugin;
    return { plugin, id: plugin === 'custom' ? result[0] : file, title: plugin === 'custom' ? String(result[1] || result[0]) : name.split(/[\\/]/).pop(),
      sub: [kind, plugin === 'custom' ? null : folderOf(file) || null].filter(Boolean).join(' · ') };
  }

  // A typed reference: the Bible window's own passage (the version, look and settings used there last)
  async function findBible(text) {
    const passage = window.AbundantBible ? await window.AbundantBible.lookupReference(text).catch(() => null) : null;
    if (passage) return [{ plugin: 'bibles', id: passage.title, title: passage.title, sub: 'Bible · ' + passage.label, passage }];
    return [];
  }

  async function loadCatalog(force) {
    if (state.library.catalog && !force) return state.library.catalog;
    try {
      // OpenLP only sends the list again when something in it is different
      const data = await api('/api/sunday-prep/songs' + (state.library.catalog && state.library.rev ? '?have=' + encodeURIComponent(state.library.rev) : ''));
      if (data.same) return state.library.catalog;
      state.library.rev = data.rev || '';
      state.library.catalog = data.songs || [];
      state.library.folders = data.folders || [];
      state.library.byId = new Map(state.library.catalog.map((song) => [song.id, song]));
    } catch (e) { state.library.catalog = state.library.catalog || []; }
    return state.library.catalog;
  }
  const LANG = { english: 'English', khmer: 'Khmer' };
  function inFolder(song, folder) {
    if (!folder || folder === 'All songs') return true;
    if (folder === 'English' || folder === 'Khmer') return LANG[song.language] === folder;
    return (song.folders || []).includes(folder);
  }
  function crumb(parts) {
    $('lib-crumb').replaceChildren(...parts.map((part, i) => {
      const link = part.action ? el('button', { class: 'crumb-link', type: 'button', onclick: part.action, text: part.text }) : el('b', { text: part.text });
      if (part.drop) dropTarget(link, part.drop.accepts, part.drop.onDrop);  // drag a file or folder onto a level above
      return [i ? el('span', { class: 'sep', text: '›' }) : el('span', { class: 'sep', text: '‹' }), link];
    }).flat());
  }
  function dropTarget(node, accepts, onDrop) {
    node.addEventListener('dragover', (e) => { if (accepts()) { e.preventDefault(); e.stopPropagation(); e.dataTransfer.dropEffect = state.libDrag ? 'copy' : 'move'; node.classList.add('drop'); } });
    node.addEventListener('dragleave', () => node.classList.remove('drop'));
    node.addEventListener('drop', (e) => { if (!accepts()) return; e.preventDefault(); e.stopPropagation(); node.classList.remove('drop'); onDrop(); });
  }

  async function loadLibrary() {
    const tab = state.library.tab;
    const list = $('lib-list');
    const text = $('lib-search').value.trim();
    const seq = ++state.library.seq;
    const filing = ['songs', 'media', 'presentations'].includes(tab);
    $('lib-new').hidden = tab !== 'songs';
    $('lib-new-folder').hidden = !filing;
    $('lib-more').hidden = tab !== 'songs';
    $('lib-upload').hidden = !filing;
    $('lib-upload').textContent = ADD_LABEL[tab] || '+ Add files';
    $('lib-file').accept = ACCEPT[tab] || '';
    $('lib-drop').textContent = 'Drop files to add them ' + (filing ? 'here' : 'to OpenLP');
    list.classList.toggle('grid', false);
    if (tab === 'songs') return loadSongs(text, seq);
    let rows = [];
    if (tab === 'bibles') {
      crumb([{ text: 'Bible' }, { text: text || (state.status.bible_version || 'type a reference, e.g. John 3:16-18') }]);
      rows = text && hasPlugin('bibles') ? await findBible(text) : [];
      $('lib-count').textContent = '';
      if (!text && hasPlugin('bibles') && state.status.bibles !== null && window.AbundantBible) {
        if (seq !== state.library.seq) return;
        state.library.rows = [];
        list.replaceChildren(window.AbundantBible.libraryPanel());
        return;
      }
    } else if ((tab === 'presentations' || tab === 'media') && !text) {
      return loadFolders(tab, seq);
    } else if (tab === 'presentations') {
      crumb([{ text: 'Presentations' }, { text: text ? 'Search' : 'PDFs and PowerPoints' }]);
      rows = hasPlugin('presentations') ? (await search('presentations', text)).map((r) => rowFor('presentations', r)).sort((a, b) => a.title.localeCompare(b.title)) : [];
      $('lib-count').textContent = rows.length + ' file' + (rows.length === 1 ? '' : 's');
    } else if (tab === 'custom') {
      crumb([{ text: 'Custom slides' }, { text: text ? 'Search' : 'All' }]);
      rows = hasPlugin('custom') ? (await search('custom', text)).map((r) => rowFor('custom', r)) : [];
      $('lib-count').textContent = rows.length + ' custom';
    } else {
      crumb([{ text: 'Media' }, { text: text ? 'Search' : 'Videos and images' }]);
      const groups = await Promise.all(['media', 'images'].filter(hasPlugin).map(async (p) => (await search(p, text)).map((r) => rowFor(p, r))));
      rows = groups.flat().sort((a, b) => a.title.localeCompare(b.title));
      $('lib-count').textContent = rows.length + ' files';
    }
    if (seq !== state.library.seq) return;
    state.library.rows = rows;
    list.replaceChildren();
    if (!rows.length) {
      let message = 'Nothing found';
      if (tab === 'bibles') {
        if (state.status.bibles === null || !hasPlugin('bibles')) message = 'The Bibles plugin is switched off. In OpenLP: Settings → Manage Plugins → Bibles → Active.';
        else if (state.status.bibles === 0) message = 'There is no Bible on this computer yet. Open the Bible (⌘B or Ctrl+B) and choose “Add a Bible…”.';
        else if (!text) message = 'Type a Bible reference above, e.g. Psalm 103:1-5';
        else message = 'Couldn’t find “' + text + '”. Check the book name and numbers, e.g. John 3:16-18. To look for words, open the Bible window.';
      } else if (tab === 'custom' && !hasPlugin('custom')) message = 'The Custom Slides plugin is switched off in OpenLP.';
      else if (tab === 'presentations') {
        message = !hasPlugin('presentations') ? 'The Presentations plugin is switched off. In OpenLP: Settings → Manage Plugins → Presentations → Active.'
          : text ? 'No presentation matches “' + text + '”.' : 'No presentations yet. Click + Add PDF or PowerPoint below, or drop the file here.';
      }
      list.append(el('div', { class: 'empty', text: message }));
      return;
    }
    rows.slice(0, 400).forEach((row) => list.append(libRow(row)));
  }

  function libRow(row) {
    return el('div', { class: 'lib-row' + (row.id === state.library.justAdded ? ' sel' : ''), role: 'listitem', tabindex: '0', draggable: 'true',
      title: 'Double-click to show now · + adds after the live item · drag into Service flow' + (FOLDER_PLUGINS.includes(row.plugin) ? ' or onto a folder' : ''),
      ondblclick: () => showNow(row), onkeydown: (e) => { if (e.key === 'Enter') { e.preventDefault(); (e.shiftKey ? showNow : addNext)(row); } },
      ondragstart: (e) => startLibraryDrag(e, row), ondragend: endLibraryDrag,
      oncontextmenu: (e) => { e.preventDefault(); showMenu(null, rowMenu(row), { x: e.clientX, y: e.clientY }); } },
    icon(row.plugin), el('div', { class: 't' }, el('b', { text: row.title }), el('span', { text: row.sub })),
    el('button', { class: 'add', type: 'button', 'aria-label': 'Add ' + row.title + ' after the live item', title: 'Add after the live item', onclick: (e) => { e.stopPropagation(); addNext(row); } }, '+'));
  }

  // ----- folders inside folders: Media (and its Pictures), Presentations: OpenLP's own library folders -----------
  const FOLDER_PLUGINS = ['media', 'presentations', 'images'];
  const TAB_NAME = { media: 'Media', presentations: 'Presentations' };
  const ADD_LABEL = { songs: '+ Import', media: '+ Add videos or pictures', presentations: '+ Add PDFs or PowerPoints' };
  const ACCEPT = { songs: '', media: 'video/*,audio/*,image/*', presentations: '.pdf,.pptx,.ppt,.pps,.ppsx,.key,.odp,application/pdf' };
  const byName = (a, b) => a.name.localeCompare(b.name, undefined, { numeric: true, sensitivity: 'base' });
  const baseOf = (tab) => (tab === 'media' ? 'media' : 'presentations');
  function place(tab) {
    const lib = state.library;
    lib.place = lib.place || {};
    return lib.place[tab] || (lib.place[tab] = { plugin: baseOf(tab), folder: null });
  }
  async function libraryTree(plugin, force) {
    const lib = state.library;
    lib.trees = lib.trees || {};
    if (force || !lib.trees[plugin]) {
      try { lib.trees[plugin] = await api('/api/sunday-prep/library/' + plugin); } catch (e) { lib.trees[plugin] = lib.trees[plugin] || { available: false, folders: [], items: [] }; }
    }
    return lib.trees[plugin];
  }
  function folderChain(tree, id) {
    const chain = [];
    const byId = new Map(tree.folders.map((f) => [f.id, f]));
    for (let f = byId.get(id); f && chain.length < 50; f = byId.get(f.parent)) chain.unshift(f);
    return chain;
  }
  function insideOf(tree, id) {  // every folder id inside folder id (and itself)
    const ids = new Set([id]);
    let grew = true;
    while (grew) { grew = false; for (const f of tree.folders) if (ids.has(f.parent) && !ids.has(f.id)) { ids.add(f.id); grew = true; } }
    return ids;
  }
  function fileKind(plugin, name) {
    if (plugin === 'images') return 'Picture';
    if (plugin === 'presentations') return /\.pdf$/i.test(name) ? 'PDF' : 'Presentation';
    return /\.(mp3|wav|m4a|aac|flac|ogg|wma|aiff?)$/i.test(name) ? 'Audio' : 'Video';
  }
  const canDropOn = (plugin, folderId) => () => (state.libDrag && state.libDrag.plugin === plugin)
    || (state.folderDrag && state.folderDrag.plugin === plugin && state.folderDrag.id !== folderId);
  async function moveInto(plugin, folderId, label) {
    const items = state.libDrag && state.libDrag.plugin === plugin ? [state.libDrag.id] : [];
    const folders = state.folderDrag && state.folderDrag.plugin === plugin ? [state.folderDrag.id] : [];
    const what = items.length ? '“' + state.libDrag.title + '”' : 'the folder';
    endLibraryDrag();
    state.folderDrag = null;
    await fileInFolder(plugin, items, folders, folderId, what, label);
  }
  async function fileInFolder(plugin, items, folders, folderId, what, label) {
    try {
      const done = await post('/api/sunday-prep/library/' + plugin + '/move', { items, folders, to: folderId });
      toast(done && done.moved ? 'Moved ' + what + ' to ' + label : 'Couldn’t move ' + what + ' there (a folder can’t go inside itself)');
      loadLibrary();
    } catch (e) { if (e.message !== 'login') toast('OpenLP could not move it'); }
  }

  async function loadFolders(tab, seq) {
    const list = $('lib-list');
    const at = place(tab);
    const base = baseOf(tab);
    if (!hasPlugin(at.plugin)) { at.plugin = base; at.folder = null; }
    const [tree, pictures] = await Promise.all([libraryTree(at.plugin, true),
      tab === 'media' && at.plugin === 'media' && at.folder === null && hasPlugin('images') ? libraryTree('images', true) : null]);
    if (seq !== state.library.seq) return;
    if (!tree.available) {
      crumb([{ text: TAB_NAME[tab] }]);
      $('lib-count').textContent = '';
      list.replaceChildren(el('div', { class: 'empty', text: !hasPlugin(at.plugin) ? 'The ' + TAB_NAME[tab] + ' plugin is switched off. In OpenLP: Settings → Manage Plugins.' : 'OpenLP’s ' + TAB_NAME[tab] + ' library didn’t answer.' }));
      return;
    }
    if (at.folder !== null && !tree.folders.some((f) => f.id === at.folder)) at.folder = null;
    const go = (plugin, folder) => () => { at.plugin = plugin; at.folder = folder; $('lib-search').value = ''; loadLibrary(); };
    const levelName = at.plugin === 'images' ? 'Pictures' : TAB_NAME[tab];
    const chain = folderChain(tree, at.folder);
    const parts = [{ text: TAB_NAME[tab], action: at.plugin === base && at.folder === null ? null : go(base, null),
      drop: at.plugin === base ? { accepts: canDropOn(base, null), onDrop: () => moveInto(base, null, TAB_NAME[tab]) } : null }];
    if (at.plugin === 'images') parts.push({ text: 'Pictures', action: at.folder === null ? null : go('images', null), drop: { accepts: canDropOn('images', null), onDrop: () => moveInto('images', null, 'Pictures') } });
    chain.forEach((f, i) => parts.push({ text: f.name, action: i === chain.length - 1 ? null : go(at.plugin, f.id),
      drop: i === chain.length - 1 ? null : { accepts: canDropOn(at.plugin, f.id), onDrop: () => moveInto(at.plugin, f.id, f.name) } }));
    crumb(parts);
    const folders = tree.folders.filter((f) => (f.parent ?? null) === at.folder).sort(byName);
    const items = tree.items.filter((i) => (i.folder ?? null) === at.folder).sort(byName);
    const nodes = [];
    if (pictures && pictures.available) {
      nodes.push(el('button', { class: 'folder-row', type: 'button', role: 'listitem', title: 'Pictures (OpenLP’s Images library)', onclick: go('images', null) },
        el('span', { class: 'folder-ic', 'aria-hidden': 'true' }), el('span', { class: 't', text: 'Pictures' }), el('span', { class: 'n', text: String(pictures.items.length) })));
    }
    for (const f of folders) {
      const inside = insideOf(tree, f.id);
      const count = tree.items.filter((i) => inside.has(i.folder)).length;
      const row = el('button', { class: 'folder-row', type: 'button', role: 'listitem', draggable: 'true', 'data-folder': String(f.id),
        title: 'Open · drag files or folders onto it to file them · right-click to rename or add a folder inside',
        onclick: go(at.plugin, f.id),
        ondragstart: (e) => { state.folderDrag = { plugin: at.plugin, id: f.id, name: f.name }; e.dataTransfer.effectAllowed = 'move'; e.dataTransfer.setData('text/plain', f.name); row.classList.add('dragging'); },
        ondragend: () => { state.folderDrag = null; row.classList.remove('dragging'); },
        oncontextmenu: (e) => { e.preventDefault(); showMenu(null, folderMenu(at.plugin, f, go(at.plugin, f.id)), { x: e.clientX, y: e.clientY }); } },
      el('span', { class: 'folder-ic', 'aria-hidden': 'true' }), el('span', { class: 't', text: f.name }), el('span', { class: 'n', text: String(count) }));
      dropTarget(row, canDropOn(at.plugin, f.id), () => moveInto(at.plugin, f.id, f.name));
      nodes.push(row);
    }
    state.library.rows = items.map((i) => ({ plugin: at.plugin, id: i.id, title: i.name, sub: fileKind(at.plugin, i.name), folder: i.folder ?? null }));
    nodes.push(...state.library.rows.slice(0, 600).map(libRow));
    $('lib-count').textContent = (folders.length ? folders.length + ' folder' + (folders.length === 1 ? '' : 's') + ' · ' : '') + items.length + ' file' + (items.length === 1 ? '' : 's');
    if (!nodes.length) {
      nodes.push(el('div', { class: 'empty', text: at.folder === null
        ? 'Nothing in ' + levelName + ' yet. Click ' + ADD_LABEL[tab] + ' below (you can pick several), or drop files here.'
        : 'This folder is empty. Drop files here, use ' + ADD_LABEL[tab] + ', or drag files onto it from another folder.' }));
    }
    list.replaceChildren(...nodes);
  }

  function folderMenu(plugin, folder, open) {
    return [{ heading: folder.name },
      { label: 'Open', action: open },
      { label: 'New folder inside…', action: () => newLibraryFolder(plugin, folder.id) },
      { label: 'Rename…', action: () => askText($('lib-crumb'), { label: 'Rename folder', value: folder.name, okText: 'Rename' }, async (name) => {
        try { await post('/api/sunday-prep/library/' + plugin + '/rename', { id: folder.id, name }); loadLibrary(); } catch (e) { if (e.message !== 'login') toast('OpenLP could not rename it'); }
      }) },
      { label: 'Remove folder (its files stay)', action: async () => {
        try {
          await post('/api/sunday-prep/library/' + plugin + '/delete-folder', { id: folder.id });
          toast('Removed the folder “' + folder.name + '”. What was in it moved up a level.');
          loadLibrary();
        } catch (e) { if (e.message !== 'login') toast('OpenLP could not remove it'); }
      } }];
  }
  function newLibraryFolder(plugin, parent, thenMove) {
    askText($('lib-crumb'), { label: 'New folder', placeholder: 'e.g. Christmas 2026', okText: 'Create' }, async (name) => {
      try {
        const made = await post('/api/sunday-prep/library/' + plugin + '/folder', { name, parent });
        if (thenMove) await post('/api/sunday-prep/library/' + plugin + '/move', { items: [thenMove.id], folders: [], to: made.id });
        toast('Folder “' + made.name + '” made' + (thenMove ? ' with “' + thenMove.title + '” in it' : ''));
        loadLibrary();
      } catch (e) { if (e.message !== 'login') toast('OpenLP could not make the folder'); }
    });
  }

  async function loadSongs(text, seq) {
    const list = $('lib-list');
    const catalog = await loadCatalog();
    if (seq !== state.library.seq) return;
    const lib = state.library;
    $('lib-count').textContent = catalog.length + ' song' + (catalog.length === 1 ? '' : 's');
    const folderRow = (name, label, opts = {}) => {
      const count = catalog.filter((s) => inFolder(s, name) || (opts.real && inSongFolderDeep(s, name))).length;
      const row = el('button', { class: 'folder-row', type: 'button', role: 'listitem', onclick: () => { lib.folder = name; loadLibrary(); },
        oncontextmenu: opts.real ? (e) => { e.preventDefault(); showMenu(null, songFolderMenu(name), { x: e.clientX, y: e.clientY }); } : null },
      el('span', { class: 'folder-ic', 'aria-hidden': 'true' }), el('span', { class: 't', text: label || name }), el('span', { class: 'n', text: String(count) }));
      if (opts.real) dropTarget(row, () => state.libDrag && state.libDrag.plugin === 'songs', () => { const id = state.libDrag.id; endLibraryDrag(); fileSong(id, name, true); });
      return row;
    };
    if (lib.folder === null && !text) {  // the list of folders
      crumb([{ text: 'Songs' }]);
      const special = ['All songs', ...Object.values(LANG).filter((name) => catalog.some((s) => inFolder(s, name)))];
      list.replaceChildren(...special.map((name) => folderRow(name)), ...childSongFolders('').map((path) => folderRow(path, leafOf(path), { real: true })));
      return;
    }
    const folder = lib.folder || 'All songs';
    const real = allSongFolders().includes(folder);
    const up = () => { lib.folder = null; $('lib-search').value = ''; loadLibrary(); };
    const parts = [{ text: 'Songs', action: up }];
    if (real && !text) {
      const pieces = folder.split(SONG_SEP);
      pieces.forEach((piece, i) => {
        const path = pieces.slice(0, i + 1).join(SONG_SEP);
        parts.push({ text: piece, action: i === pieces.length - 1 ? null : () => { lib.folder = path; loadLibrary(); } });
      });
    } else parts.push({ text: text ? 'Search' : folder });
    crumb(parts);
    const subfolders = real && !text ? childSongFolders(folder) : [];
    let songs = catalog.filter((s) => (text ? true : inFolder(s, folder)));
    if (lib.lang !== 'all') songs = songs.filter((s) => s.language === lib.lang);
    if (text) {  // OpenLP's own search also matches words inside the lyrics
      const ids = new Set((await search('songs', text)).map((r) => Number(r[0])));
      if (seq !== state.library.seq) return;
      const needle = text.toLowerCase();
      songs = songs.filter((s) => ids.has(s.id) || s.title.toLowerCase().includes(needle) || (s.authors || []).join(' ').toLowerCase().includes(needle));
    }
    if (lib.sort === 'new') songs = songs.slice().sort((a, b) => String(b.added || '').localeCompare(String(a.added || '')));
    const folderNodes = subfolders.map((path) => folderRow(path, leafOf(path), { real: true }));
    if (!songs.length) {
      list.classList.remove('grid');
      list.replaceChildren(...folderNodes, el('div', { class: 'empty', text: text ? 'No songs match “' + text + '”.' : (catalog.length ? (folderNodes.length ? 'No songs directly in this folder.' : 'No songs in this folder yet.') + ' Right-click a song (or drag it onto a folder) to file it here, or use + Import.' : 'The song library is empty. Use + New, + Import, or Ask Claude → Photo → song.') }));
      return;
    }
    const cards = songs.slice(0, 400).map((song) => songCard(song));
    if (folderNodes.length) {  // folders first, then this folder's own songs
      list.classList.remove('grid');
      list.replaceChildren(...folderNodes, el('div', { class: 'song-grid', role: 'list' }, ...cards));
    } else {
      list.classList.add('grid');
      list.replaceChildren(...cards);
    }
  }

  // Song folders are OpenLP topics; a folder inside a folder is a topic named "Christmas / Khmer"
  const SONG_SEP = ' / ';
  const parentOf = (path) => (path.includes(SONG_SEP) ? path.slice(0, path.lastIndexOf(SONG_SEP)) : '');
  const leafOf = (path) => (path.includes(SONG_SEP) ? path.slice(path.lastIndexOf(SONG_SEP) + SONG_SEP.length) : path);
  function allSongFolders() {  // every folder, including a parent that only exists through its children
    const all = new Set();
    for (const name of state.library.folders || []) {
      const pieces = name.split(SONG_SEP);
      for (let i = 1; i <= pieces.length; i++) all.add(pieces.slice(0, i).join(SONG_SEP));
    }
    return [...all].sort((a, b) => a.localeCompare(b, undefined, { numeric: true, sensitivity: 'base' }));
  }
  const childSongFolders = (parent) => allSongFolders().filter((path) => parentOf(path) === parent);
  const inSongFolderDeep = (song, path) => (song.folders || []).some((f) => f === path || f.startsWith(path + SONG_SEP));
  function songFolderMenu(path) {
    const lib = state.library;
    return [{ heading: leafOf(path) },
      { label: 'Open', action: () => { lib.folder = path; loadLibrary(); } },
      { label: 'New folder inside…', action: () => newFolder(null, path) },
      { label: 'Rename…', action: () => askText($('lib-crumb'), { label: 'Rename folder', value: leafOf(path), okText: 'Rename' }, async (name) => {
        try {
          const done = await post('/api/sunday-prep/library/songs/rename', { id: path, name });
          if (lib.folder === path || (lib.folder || '').startsWith(path + SONG_SEP)) lib.folder = done.id + (lib.folder || '').slice(path.length);
          await loadCatalog(true); loadLibrary();
        } catch (e) { if (e.message !== 'login') toast('OpenLP could not rename it'); }
      }) },
      { label: 'Remove folder (songs stay in the library)', action: async () => {
        try {
          await post('/api/sunday-prep/library/songs/delete-folder', { id: path });
          toast('Removed the folder “' + leafOf(path) + '”. Its songs are still in All songs.');
          if ((lib.folder || '') === path || (lib.folder || '').startsWith(path + SONG_SEP)) lib.folder = parentOf(path) || null;
          await loadCatalog(true); loadLibrary();
        } catch (e) { if (e.message !== 'login') toast('OpenLP could not remove it'); }
      } }];
  }

  function songCard(song) {
    const row = { plugin: 'songs', id: song.id, title: song.title, sub: songMeta(song), song };
    return el('div', { class: 'song-card', role: 'listitem', tabindex: '0', draggable: 'true', 'data-id': song.id,
      title: song.title + ' · ' + songMeta(song).replace(/^Song · ?/, '') + '\nDouble-click to show now · + or Enter adds after the live item · drag into Service flow · right-click for folders',
      ondblclick: () => showNow(row),
      onkeydown: (e) => { if (e.key === 'Enter') { e.preventDefault(); (e.shiftKey ? showNow : addNext)(row); } else if (e.key === 'ContextMenu' || (e.shiftKey && e.key === 'F10')) { e.preventDefault(); const r = e.currentTarget.getBoundingClientRect(); showMenu(null, rowMenu(row), { x: r.left + 20, y: r.top + 20 }); } },
      ondragstart: (e) => startLibraryDrag(e, row), ondragend: endLibraryDrag,
      oncontextmenu: (e) => { e.preventDefault(); showMenu(null, rowMenu(row), { x: e.clientX, y: e.clientY }); } },
    el('div', { class: 'thumb' }, el('span', { text: song.first || song.title }),
      el('button', { class: 'add', type: 'button', tabindex: '-1', 'aria-label': 'Add ' + song.title + ' after the live item', title: 'Add after the live item', onclick: (e) => { e.stopPropagation(); addNext(row); } }, '+')),
    el('span', { class: 'name', text: song.title }));
  }

  async function setVideoLoop(item, on) {
    try {
      await post('/api/sunday-prep/video-loop', { id: item.id, on });
      toast(on ? '“' + cleanTitle(item.title) + '” will play again when it ends' : '“' + cleanTitle(item.title) + '” plays once');
      await refreshService();
    } catch (e) { if (e.message !== 'login') toast('OpenLP could not change the loop'); }
  }
  function flowMenu(item, row) {
    return window.AbundantFlow.menu(item, row);
  }

  function rowMenu(row) {
    const place = placeNext();
    const items = [{ heading: row.title },
      { label: 'Show now', action: () => showNow(row) },
      { label: 'Add ' + place.words, action: () => addNext(row) },
      { label: 'Add at the end', action: () => addTo(row, 'end', 'at the end') }];
    if (row.plugin === 'songs' && row.song) {
      items.push({ label: 'Edit song…', action: () => window.AbundantLife.control.editSong(Number(row.id)) },
        { label: 'Export song…', action: () => window.AbundantLife.control.exportSong(row.song) },
        { label: 'Delete song…', action: () => window.AbundantLife.control.deleteSong(Number(row.id), row.title) });
      items.push('sep', { heading: 'Folders' });
      for (const folder of allSongFolders()) {
        const has = (row.song.folders || []).includes(folder);
        const depth = folder.split(SONG_SEP).length - 1;
        items.push({ label: '\u2003'.repeat(depth) + leafOf(folder), checked: has, action: () => fileSong(row.id, folder, !has) });
      }
      items.push({ label: 'New folder…', action: () => newFolder(row) });
    }
    if (FOLDER_PLUGINS.includes(row.plugin) && state.library.trees && state.library.trees[row.plugin]) {
      const tree = state.library.trees[row.plugin];
      const label = (f) => folderChain(tree, f.id).map((x) => x.name).join(' › ');
      const top = row.plugin === 'images' ? 'Pictures' : TAB_NAME[row.plugin] || 'Top level';
      items.push('sep', { heading: 'Move to folder' }, { label: top + ' (top level)', checked: row.folder === null, action: () => fileInFolder(row.plugin, [row.id], [], null, '“' + row.title + '”', top) });
      tree.folders.map((f) => ({ f, path: label(f) })).sort((a, b) => a.path.localeCompare(b.path, undefined, { numeric: true }))
        .forEach(({ f, path }) => items.push({ label: '\u2003'.repeat(path.split(' › ').length - 1) + f.name, checked: row.folder === f.id, action: () => fileInFolder(row.plugin, [row.id], [], f.id, '“' + row.title + '”', f.name) }));
      items.push({ label: 'New folder…', action: () => newLibraryFolder(row.plugin, place(state.library.tab).plugin === row.plugin ? place(state.library.tab).folder : null, row) });
    }
    return items;
  }

  async function fileSong(id, folder, add) {
    try {
      await post('/api/sunday-prep/file-song', { id, folder, add });
      const song = state.library.byId && state.library.byId.get(Number(id));
      toast((add ? 'Filed “' : 'Took “') + (song ? song.title : 'the song') + (add ? '” in ' : '” out of ') + folder);
      await loadCatalog(true);
      loadLibrary();
    } catch (e) { if (e.message !== 'login') toast('OpenLP could not change the folder'); }
  }
  function newFolder(row, parentPath) {
    const lib = state.library;
    const parent = parentPath !== undefined ? parentPath : (allSongFolders().includes(lib.folder) ? lib.folder : '');
    askText(row || parentPath !== undefined ? $('lib-crumb') : $('lib-new-folder'), { label: parent ? 'New folder inside ' + leafOf(parent) : 'New song folder', placeholder: 'e.g. Christmas, Khmer worship', okText: 'Create' }, async (name) => {
      try {
        const made = await post('/api/sunday-prep/library/songs/folder', { name, parent });
        if (row) await post('/api/sunday-prep/file-song', { id: row.id, folder: made.name, add: true });
        toast('Folder “' + leafOf(made.name) + '” made' + (row ? ' with “' + row.title + '” in it' : '. Right-click songs (or drag them onto it) to file them there.'));
        await loadCatalog(true);
        state.library.folder = row ? state.library.folder : made.name;
        loadLibrary();
      } catch (e) { if (e.message !== 'login') toast('OpenLP could not make the folder'); }
    });
  }
  function filterMenu() {
    const lib = state.library;
    if (!$('menu').hidden && state.menuFrom === $('lib-filter')) { closeMenu(); return; }
    const set = (key, value) => () => { lib[key] = value; loadLibrary(); };
    showMenu($('lib-filter'), [{ heading: 'Sort songs' },
      { label: 'A–Z', checked: lib.sort === 'az', action: set('sort', 'az') },
      { label: 'Newest first', checked: lib.sort === 'new', action: set('sort', 'new') },
      'sep', { heading: 'Show' },
      { label: 'All languages', checked: lib.lang === 'all', action: set('lang', 'all') },
      { label: 'English only', checked: lib.lang === 'english', action: set('lang', 'english') },
      { label: 'Khmer only', checked: lib.lang === 'khmer', action: set('lang', 'khmer') }]);
  }

  // ----- adding files: pick (or drop) several at once; each goes into the library and folder being looked at -----
  function uploadTarget() {
    const tab = state.library.tab;
    if (tab === 'songs') return { plugin: 'songs', folder: allSongFolders().includes(state.library.folder) ? state.library.folder : '' };
    if (TAB_NAME[tab]) { const at = place(tab); return { plugin: at.plugin, folder: at.folder === null ? '' : String(at.folder) }; }
    return { plugin: '', folder: '' };  // Bible or custom tab: OpenLP picks the library from the file type
  }
  function sendFile(file, target, n, of) {
    return new Promise((resolve) => {
      const xhr = new XMLHttpRequest();
      xhr.open('POST', API + '/api/sunday-prep/library/upload');
      if (state.token) xhr.setRequestHeader('Authorization', state.token);
      const counter = of > 1 ? ' (' + n + ' of ' + of + ')' : '';
      xhr.upload.onprogress = (e) => { if (e.lengthComputable) toast('Sending “' + file.name + '”' + counter + '… ' + Math.round(e.loaded * 100 / e.total) + '%'); };
      xhr.onload = () => { let data = {}; try { data = JSON.parse(xhr.responseText || '{}'); } catch (e) { /* not JSON */ } resolve({ status: xhr.status, data }); };
      xhr.onerror = () => resolve({ status: 0, data: {} });
      const form = new FormData();
      form.append('file', file);
      form.append('plugin', target.plugin);
      form.append('folder', target.folder);
      xhr.send(form);
    });
  }
  const PLACE_NAME = { songs: 'Songs', media: 'Media', images: 'Pictures', presentations: 'Presentations' };
  function whyNot(file, data) {
    if (data.result === 'too-big') return 'over 500 MB';
    if (data.result === 'not-a-song') return 'needs the title on the first line, then the lyrics';
    if (data.result === 'off') return 'that OpenLP library is switched off';
    if (/\.pdf$/i.test(file.name)) return 'OpenLP here can’t show PDFs (Settings → Configure OpenLP → Presentations → tick PDF)';
    if (/\.(pptx?|ppsx?|key|odp)$/i.test(file.name)) return 'needs PowerPoint or Keynote on this computer; save it as a PDF instead';
    return 'OpenLP can’t use this kind of file';
  }
  async function uploadFiles(fileList) {
    const files = [...(fileList || [])];
    if (!files.length) return;
    if (state.library.tab === 'songs') { window.AbundantLife.control.importSongs(files); return; }  // looked at first (song-files.js)
    const target = uploadTarget();
    const added = [];
    const already = [];
    const failed = [];
    const places = new Set();
    for (let i = 0; i < files.length; i++) {
      const file = files[i];
      if (file.size > 500 * 1024 * 1024) { failed.push(file.name + ': over 500 MB'); continue; }
      const { status, data } = await sendFile(file, target, i + 1, files.length);
      if (status === 401) { showLogin(); return; }
      if (status === 200) {
        (data.result === 'exists' ? already : added).push(data.name || file.name);
        places.add(data.plugin);
        state.library.justAdded = data.id;
      } else failed.push(file.name + ': ' + (status ? whyNot(file, data) : 'couldn’t reach OpenLP'));
    }
    const where = [...places].map((p) => PLACE_NAME[p] || p).join(' and ');
    const bits = [];
    if (added.length) bits.push(added.length === 1 ? 'Added “' + added[0] + '” to ' + where : 'Added ' + added.length + ' files to ' + where);
    if (already.length) bits.push(already.length === 1 ? '“' + already[0] + '” was already there' : already.length + ' were already there');
    if (failed.length) bits.push((failed.length === 1 ? 'Couldn’t add ' : 'Couldn’t add ' + failed.length + ': ') + failed.join('; '));
    if (added.length && !failed.length) bits.push('Click + to put one in the service');
    toast(bits.join('. ') + '.');
    if (places.has('songs')) await loadCatalog(true);
    loadLibrary();
  }
  function bindFileDrop() {
    const panel = $('library');
    const hasFiles = (e) => e.dataTransfer && [...(e.dataTransfer.types || [])].includes('Files');
    let depth = 0;
    panel.addEventListener('dragenter', (e) => { if (hasFiles(e)) { depth += 1; $('lib-drop').hidden = false; } });
    panel.addEventListener('dragleave', (e) => { if (hasFiles(e) && --depth <= 0) { depth = 0; $('lib-drop').hidden = true; } });
    panel.addEventListener('dragover', (e) => { if (hasFiles(e)) { e.preventDefault(); e.dataTransfer.dropEffect = 'copy'; } });
    panel.addEventListener('drop', (e) => {
      if (!hasFiles(e)) return;
      e.preventDefault();
      depth = 0;
      $('lib-drop').hidden = true;
      uploadFiles(e.dataTransfer.files);
    });
    $('lib-upload').addEventListener('click', () => $('lib-file').click());
    $('lib-file').addEventListener('change', () => { const files = [...$('lib-file').files]; $('lib-file').value = ''; uploadFiles(files); });
  }

  // Drag from Libraries into Service flow
  function startLibraryDrag(e, row) {
    state.libDrag = row;
    e.dataTransfer.effectAllowed = 'copy';
    e.dataTransfer.setData('text/plain', row.title);
    $('flow').classList.add('drop-target');
  }
  function endLibraryDrag() { state.libDrag = null; $('flow').classList.remove('drop-target'); clearDropMarks(); }

  // Where + puts things: after the place marked with "Add things after this", or after the live item
  function placeNext() {
    const marked = state.service.find((i) => i.id === state.addAfter);
    if (marked) return { where: 'after:' + marked.id, words: 'after ' + cleanTitle(marked.title) };
    const live = state.service.find((i) => i.id === state.liveId);
    return { where: 'next', words: live ? 'after ' + cleanTitle(live.title) : 'to the service' };
  }
  function addTo(row, where, words) {
    act((row.passage ? window.AbundantBible.addReference(row.passage, where) : post('/api/sunday-prep/add', { plugin: row.plugin, id: row.id, where })).then(() => {
      if (row.passage) refreshService();
      toast('Added “' + row.title + '” ' + words, window.AbundantFlow && window.AbundantFlow.undoChoice());
    }), 'Could not add that');
  }
  function addNext(row) { const place = placeNext(); addTo(row, place.where, place.words); }
  function showNow(row) {
    act((row.passage ? window.AbundantBible.addReference(row.passage, 'now') : post('/api/v2/plugins/' + row.plugin + '/live', { id: row.id })).then(() => toast('Showing “' + row.title + '”')), 'Could not show that');
  }

  // ----- quick find (⌘F) -----------------------------------------------------------------------------------------
  const ICONS = {
    songs: '<path d="M9 18V5l11-2v13"></path><circle cx="6" cy="18" r="3"></circle><circle cx="17" cy="16" r="3"></circle>',
    bibles: '<path d="M4 5a2 2 0 0 1 2-2h14v16H6a2 2 0 0 0-2 2z"></path><path d="M4 19V5"></path>',
    media: '<rect x="3" y="5" width="18" height="14" rx="2"></rect><path d="M10 9l5 3-5 3z"></path>',
    presentations: '<rect x="3" y="4" width="18" height="13" rx="2"></rect><path d="M12 17v4M8 21h8"></path>',
    images: '<rect x="3" y="4" width="18" height="16" rx="2"></rect><circle cx="9" cy="10" r="2"></circle><path d="M21 17l-5-5-9 8"></path>',
    custom: '<rect x="4" y="4" width="16" height="16" rx="2"></rect><path d="M8 9h8M8 13h8M8 17h5"></path>',
  };
  function icon(plugin) {
    const span = el('span', { class: 'ic' });
    span.innerHTML = '<svg aria-hidden="true" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round">' + (ICONS[plugin] || ICONS.media) + '</svg>';
    return span;
  }
  function openFind() {
    $('find').hidden = false;
    loadCatalog();  // song authors and keys for the results
    const box = document.querySelector('#find .find-box');
    const field = $('find-open').getBoundingClientRect();
    if (window.innerWidth > 700 && field.width) {
      box.style.left = Math.max(8, Math.min(window.innerWidth - box.offsetWidth - 8, field.left - 26)) + 'px';
      box.style.top = (field.bottom + 6) + 'px';
    } else { box.style.left = ''; box.style.top = ''; }
    const input = $('find-input');
    input.select();
    input.focus();
    if (!input.value) renderFind([]);
  }
  function closeFind() { $('find').hidden = true; }
  async function runFind() {
    const text = $('find-input').value.trim();
    const seq = ++state.find.seq;
    if (text.length < 2) { renderFind([]); return; }
    const looksLikeReference = /\d/.test(text) && /[a-z]/i.test(text);
    const jobs = [
      search('songs', text).then((r) => r.slice(0, 8).map((x) => rowFor('songs', x))),
      looksLikeReference && hasPlugin('bibles') ? findBible(text) : Promise.resolve([]),
      ...['media', 'presentations', 'images'].filter(hasPlugin).map((p) => search(p, text).then((r) => r.slice(0, 4).map((x) => rowFor(p, x)))),
    ];
    const groups = await Promise.all(jobs);
    if (seq !== state.find.seq) return;
    const [songs, bibles, ...files] = groups;
    renderFind(looksLikeReference ? [...bibles, ...songs, ...files.flat()] : [...songs, ...bibles, ...files.flat()]);
  }
  function renderFind(results) {
    state.find.results = results;
    state.find.sel = 0;
    const box = $('find-results');
    box.replaceChildren();
    const place = placeNext();
    if (!results.length) {
      box.append(el('div', { class: 'empty', text: $('find-input').value.trim().length < 2 ? 'Start typing: a song title or words from it, a Bible reference, or a file name.' : 'Nothing found. Check the spelling, or add the song with + New in Libraries.' }));
      return;
    }
    results.forEach((row, i) => {
      box.append(el('button', { class: 'result' + (i === 0 ? ' sel' : ''), role: 'option', type: 'button',
        title: '↵ or click adds it after the live item · ⇧↵ or ⇧-click shows it now',
        onmouseenter: () => selectFind(i), onclick: (e) => (e.shiftKey ? showNow(row) : addNext(row), closeFind()) },
      icon(row.plugin), el('div', { class: 't' }, el('b', { text: row.title }), el('span', { text: row.sub })),
      el('span', { class: 'hint', text: '↵ Add ' + place.words })));
    });
  }
  function selectFind(index) {
    const rows = $('find-results').querySelectorAll('.result');
    if (!rows.length) return;
    state.find.sel = (index + rows.length) % rows.length;
    rows.forEach((row, i) => row.classList.toggle('sel', i === state.find.sel));
    rows[state.find.sel].scrollIntoView({ block: 'nearest' });
  }

  // ----- sign in ---------------------------------------------------------------------------------------------------
  function showLogin() { $('login').hidden = false; $('login-user').focus(); }
  async function submitLogin(event) {
    event.preventDefault();
    try {
      const response = await fetch(API + '/api/v2/core/login', { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ username: $('login-user').value, password: $('login-pass').value }) });
      if (!response.ok) throw new Error('bad');
      state.token = (await response.json()).token;
      store.set('al-token', state.token);
      $('login').hidden = true;
      $('login-error').hidden = true;
    } catch (e) { $('login-error').hidden = false; }
  }

  // ----- start-up --------------------------------------------------------------------------------------------------
  async function loadStatus() {
    try {
      state.status = await api('/api/sunday-prep/status');
      $('service-chip').textContent = state.status.service || state.status.service_file || 'Service';
      $('service-chip').title = (state.status.service ? state.status.service + ' service' : 'Service') + ' · click to switch';
      document.title = 'Abundant Life Live' + (state.status.service ? ' · ' + state.status.service : '');
    } catch (e) { /* keep last */ }
  }

  function bind() {
    $('next').addEventListener('click', next);
    $('back').addEventListener('click', back);
    document.querySelectorAll('.dbtn').forEach((b) => b.addEventListener('click', () => act(post('/api/v2/core/display', { display: b.dataset.display }))));
    $('find-open').addEventListener('click', openFind);
    $('find-claude').addEventListener('click', () => { closeFind(); const photo = document.querySelector('[data-claude="photo"]'); if (photo) photo.click(); });
    const spark = document.querySelector('.claude-title svg');
    if (spark) document.querySelector('.find-foot .claude-spark').append(spark.cloneNode(true));
    $('service-chip').addEventListener('click', (e) => { e.stopPropagation(); serviceMenu(); });
    $('sections-chip').addEventListener('click', () => openSections(state.liveId || null));
    $('sx-close').addEventListener('click', () => { $('sections-dialog').hidden = true; });
    $('sections-dialog').addEventListener('keydown', (e) => { if (e.key === 'Escape') { e.stopPropagation(); $('sections-dialog').hidden = true; } });
    $('sx-ideas').replaceChildren(...SECTION_IDEAS.map((v) => el('option', { value: v })));
    $('start-chip').addEventListener('click', (e) => {
      e.stopPropagation();
      askText($('start-chip'), { label: serviceLabel() + ' service starts at', type: 'time', value: startTime(), okText: 'Save' }, (v) => { store.set('al-start-' + serviceLabel(), v); tick(); });
    });
    $('timer-big').addEventListener('click', (e) => {
      e.stopPropagation();
      askText($('timer-big'), { label: 'Worship set length (minutes)', type: 'number', value: String(plan().worship), okText: 'Save' }, (v) => { const n = Math.round(Number(v)); if (n > 0 && n < 600) setPlan('worship', n); });
    });
    $('timer-plan').addEventListener('click', (e) => {
      e.stopPropagation();
      askText($('timer-plan'), { label: 'Service length (minutes)', type: 'number', value: String(plan().service), okText: 'Save' }, (v) => { const n = Math.round(Number(v)); if (n > 0 && n < 600) setPlan('service', n); });
    });
    $('lib-filter').addEventListener('click', (e) => { e.stopPropagation(); filterMenu(); });
    $('lib-new-folder').addEventListener('click', (e) => {
      e.stopPropagation();
      const tab = state.library.tab;
      if (tab === 'songs') newFolder(null);
      else if (TAB_NAME[tab]) newLibraryFolder(place(tab).plugin, place(tab).folder);
    });
    $('lib-new').addEventListener('click', () => window.AbundantLife.control.editSong(null));
    document.addEventListener('click', (e) => { if (!$('menu').hidden && !$('menu').contains(e.target)) closeMenu(); });
    bindFlowDrop();
    bindFileDrop();
    $('find').addEventListener('click', (e) => { if (e.target === $('find')) closeFind(); });
    $('find-input').addEventListener('input', () => { clearTimeout(runFind.timer); runFind.timer = setTimeout(runFind, 200); });
    $('find-input').addEventListener('keydown', (e) => {
      if (e.key === 'ArrowDown') { e.preventDefault(); selectFind(state.find.sel + 1); }
      else if (e.key === 'ArrowUp') { e.preventDefault(); selectFind(state.find.sel - 1); }
      else if (e.key === 'Enter') {
        e.preventDefault();
        const row = state.find.results[state.find.sel];
        if (row) { (e.shiftKey ? showNow : addNext)(row); closeFind(); }
      }
    });
    document.querySelectorAll('.tab').forEach((tab) => tab.addEventListener('click', () => {
      document.querySelectorAll('.tab').forEach((t) => t.setAttribute('aria-selected', String(t === tab)));
      if (state.library.tab === tab.dataset.tab && tab.dataset.tab === 'songs') state.library.folder = null;  // Songs again: the folders
      state.library.tab = tab.dataset.tab;
      $('lib-search').value = '';
      $('lib-search').placeholder = tab.dataset.tab === 'bibles' ? 'e.g. John 3:16' : 'Search';
      loadLibrary();
      // the Bible tab opens the Bible window (books, chapters, verses); the tab keeps recent passages
      if (tab.dataset.tab === 'bibles' && window.AbundantBible && hasPlugin('bibles') && state.status.bibles !== null) window.AbundantBible.open();
    }));
    $('lib-search').addEventListener('input', () => { clearTimeout(loadLibrary.timer); loadLibrary.timer = setTimeout(loadLibrary, 250); });
    $('timer-reset').addEventListener('click', () => { store.remove(timerKey()); tick(); });
    $('login-form').addEventListener('submit', submitLogin);
    document.addEventListener('keydown', (e) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'f') { e.preventDefault(); openFind(); return; }
      if (window.AbundantBible && window.AbundantBible.isOpen()) return;  // the Bible window handles its own keys
      if (e.key === 'Escape') {
        if (!$('menu').hidden) { const from = state.menuFrom; closeMenu(); if (from) from.focus(); return; }
        if (state.previewId && $('find').hidden) { closePreview(); return; }
        closeFind(); return;
      }
      if (!$('menu').hidden) return;  // typing in a small pop-up
      if (document.querySelector('.find:not([hidden])')) return;  // a window is open (song editor, settings...)
      if (!$('claude-dialog').hidden) return;  // the Claude window handles its own keys
      if (!$('layout').hidden) return;  // so is the Layout menu
      if (!$('themes').hidden) return;  // and the theme picker
      const typing = /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement && document.activeElement.tagName);
      if (typing || e.metaKey || e.ctrlKey || e.altKey) return;
      if (['ArrowRight', 'ArrowDown', 'PageDown', ' '].includes(e.key)) { e.preventDefault(); next(); }
      else if (['ArrowLeft', 'ArrowUp', 'PageUp'].includes(e.key)) { e.preventDefault(); back(); }
      else if (e.key === 'b' || e.key === '.') { e.preventDefault(); act(post('/api/v2/core/display', { display: state.display.blank ? 'show' : 'blank' })); }
    });
  }

  async function start() {
    document.querySelectorAll('.find-field kbd').forEach((k) => { k.textContent = FIND_KEY; });
    $('find-open').setAttribute('aria-label', 'Find a song, verse or file (' + (MAC ? 'Command' : 'Control') + ' F)');
    bind();
    setInterval(tick, 1000);
    refreshOutput();
    setInterval(refreshOutput, 3000);
    tick();
    await loadStatus();
    if (!state.status.church) {
      setConnection(false);
      state.off = true;
      $('conn').textContent = 'Sunday Prep off';
      toast('Turn on Sunday Prep in OpenLP (Settings → Manage Plugins), then reload this page.');
    }
    if (state.status.login_required && !state.token) showLogin();
    try { state.plugins = (await api('/api/v2/core/plugins')).map((p) => p.key); } catch (e) { state.plugins = []; }
    connectSocket();
    setTimeout(pollFallback, 4000);
    loadLibrary();
    setInterval(async () => {
      const before = state.library.catalog;
      await loadCatalog(true);
      if (state.library.tab === 'songs' && state.library.catalog !== before && document.activeElement !== $('lib-search')) loadLibrary();
    }, 60000);
  }

  state.token = store.get('al-token') || '';
  // For claude.js (the Ask Claude panel)
  // The Confidence Monitor box shows the real confidence monitor page, scaled down; loaded only while the box shows
  function startConfidence() {
    const box = $('confidence');
    const frame = $('conf-frame');
    if (!box || !frame) return;
    const scale = () => { if (box.clientWidth) frame.style.transform = 'scale(' + (box.clientWidth / 1920) + ')'; };
    const showing = () => box.offsetParent !== null && box.clientWidth > 0;
    const page = () => (store.get('al-conf-screen') === 'mc' ? 'mc.html' : 'confidence.html');
    const pick = (which) => {  // the band's screen, or the MC's
      if (which) { store.set('al-conf-screen', which); if (frame.dataset.on) frame.src = page(); }
      const mc = page() === 'mc.html';
      $('conf-stage').setAttribute('aria-pressed', String(!mc));
      $('conf-mc').setAttribute('aria-pressed', String(mc));
    };
    $('conf-stage').addEventListener('click', () => pick('stage'));
    $('conf-mc').addEventListener('click', () => pick('mc'));
    pick();
    // the MC's next point, or the next page of long words: the operator turns it here, on every copy of that screen
    const words = () => { try { return frame.contentWindow.speakerWords || null; } catch (e) { return null; } };
    const pages = () => {
      const w = words();
      $('conf-pages').hidden = !w || !w.key || (w.pages < 2 && w.points < 2);
      if ($('conf-pages').hidden) return;
      $('conf-page').textContent = w.points > 1 ? 'Point ' + (w.point + 1) + ' of ' + w.points : 'Words ' + (w.page + 1) + ' of ' + w.pages;
      $('conf-back').disabled = w.first;
      $('conf-more').disabled = w.last;
    };
    const turn = (step) => { const w = words(); if (w) w.turn(step); pages(); };
    $('conf-back').addEventListener('click', () => turn(-1));
    $('conf-more').addEventListener('click', () => turn(1));
    setInterval(pages, 500);
    const sync = () => {
      scale();
      if (showing() && !frame.dataset.on) { frame.dataset.on = '1'; frame.src = page(); }
      else if (!showing() && frame.dataset.on) { delete frame.dataset.on; frame.src = 'about:blank'; }
    };
    if (typeof ResizeObserver === 'function') new ResizeObserver(sync).observe(box);
    window.addEventListener('resize', sync);
    sync();
  }
  // The big Live screen shows the projector itself: a silent copy of the projector page (projector.html?watch=1),
  // which replays exactly what OpenLP draws, with the real theme, fonts, wrapping and video. Laid out at the
  // projector's own size and scaled down, so lines break where they break on the wall. Until it is ready (or if it
  // stops answering), the screen falls back to the slide's own words and pictures underneath.
  // Layout H: the live slide as wide as the row's height allows (16:9), Up Next filling the rest at the same height
  function fitLiveRow() {
    const row = document.querySelector('.live-row');
    if (!row) return;
    const w = row.clientWidth, h = row.clientHeight;
    if (!w || !h || getComputedStyle(row).gridTemplateColumns.split(' ').length < 2) { row.style.removeProperty('--livew'); return; }
    const minNext = Math.max(190, Math.min(600, w * 0.36));  // Up Next: at least about a third of the row
    const live = Math.round(Math.max(160, Math.min(w - 12 - minNext, (h - 6) * 16 / 9 + 6)));
    const next = Math.round(Math.max(150, Math.min(w - 12 - live, (h - 64) * 16 / 9)));
    row.style.setProperty('--livew', live + 'px');
    row.style.setProperty('--nextw', next + 'px');
  }
  if (window.ResizeObserver) {
    const row = document.querySelector('.live-row');
    if (row) new ResizeObserver(() => requestAnimationFrame(fitLiveRow)).observe(row);
  }
  window.addEventListener('resize', fitLiveRow);

  function startMirror(boxId, frameId, src) {
    const box = $(boxId);
    const frame = $(frameId);
    if (!box || !frame) return;
    let size = [1920, 1080];
    const showing = () => box.offsetParent !== null && box.clientWidth > 0;
    const fit = () => {
      const w = box.clientWidth, h = box.clientHeight;
      if (!w || !h) return;
      const k = Math.min(w / size[0], h / size[1]);
      frame.style.width = size[0] + 'px';
      frame.style.height = size[1] + 'px';
      frame.style.transform = 'translate(' + ((w - size[0] * k) / 2) + 'px,' + ((h - size[1] * k) / 2) + 'px) scale(' + k + ')';
    };
    const ready = () => {
      try {
        const p = frame.contentWindow && frame.contentWindow.sundayPrepProjector;
        return !!(p && p.ok && p.seq > 0);
      } catch (e) { return false; }
    };
    // only while it can be seen (the Output preview panel can be hidden)
    const sync = () => {
      fit();
      if (showing() && !frame.dataset.on) { frame.dataset.on = '1'; frame.src = src; }
      else if (!showing() && frame.dataset.on) { delete frame.dataset.on; frame.src = 'about:blank'; box.classList.remove('mirrored'); }
    };
    const check = async () => {
      try {
        const st = await api('/api/sunday-prep/projector/status');
        if (st && Array.isArray(st.size) && st.size[0] > 0 && (st.size[0] !== size[0] || st.size[1] !== size[1])) { size = st.size; fit(); }
      } catch (e) { /* older plugin: keep 1920x1080 */ }
    };
    if (typeof ResizeObserver === 'function') new ResizeObserver(sync).observe(box);
    window.addEventListener('resize', sync);
    sync();
    setInterval(() => { sync(); box.classList.toggle('mirrored', !!frame.dataset.on && ready()); }, 1000);
    setInterval(check, 15000);
    check();
  }
  startMirror('live-screen', 'live-mirror', 'projector.html?watch=1');
  // the small Projector box too: OpenLP's screenshot of the projector is unreliable on a Mac (Retina scaling,
  // screen-recording permission, a projector arranged above or beside the main screen)
  startMirror('proj-screen', 'proj-mirror', 'projector.html?watch=1&lite=1');
  startConfidence();
  $('live-edit').addEventListener('click', () => { if (state.live && window.AbundantBible) window.AbundantBible.editItem(state.live.id); });
  $('media-play').addEventListener('click', toggleMedia);
  $('preview-go').addEventListener('click', () => { if (state.previewId) showItem(state.previewId, state.previewSlide || 0); });
  $('preview-close').addEventListener('click', closePreview);
  $('media-stop').addEventListener('click', () => mediaDo('stop'));
  $('media-loop').addEventListener('click', async () => {
    const on = $('media-loop').getAttribute('aria-pressed') !== 'true';
    $('media-loop').setAttribute('aria-pressed', String(on));
    await mediaDo('loop', on);
    toast(on ? 'This video will play again when it ends (saved with the service)' : 'This video plays once');
  });
  $('media-seek').addEventListener('input', (e) => { media.seeking = true; $('media-time').textContent = duration(+e.target.value); });
  $('media-seek').addEventListener('change', async (e) => { await mediaDo('seek', +e.target.value); media.seeking = false; });
  $('media-volume').addEventListener('change', (e) => mediaDo('volume', +e.target.value));
  window.AbundantLife = { api, post, toast, state, el, store, refreshService: () => refreshService(), detail: (id) => detail(id),
    showMenu: (anchor, items, at) => showMenu(anchor, items, at), askText: (anchor, opts, done) => askText(anchor, opts, done),
    goLive: (id, slide) => goLive(id, slide), next: () => next(), back: () => back(), startTime: () => startTime(),
    reloadSongs: () => loadCatalog(true).then(() => state.library.tab === 'songs' && loadLibrary()),
    reloadLive: () => { state.details.clear(); refreshService(); if (state.liveId) loadLive(); },
    hasPlugin: (name) => hasPlugin(name), reloadLibrary: () => loadLibrary(),
    // for flow.js (changing the service flow)
    renderFlow: () => renderFlow(), groupOf: (id) => groupOf(id), groupItems: (key) => groupItems(key), openSections: (id, start) => openSections(id, start),
    songFolders: () => allSongFolders(), libraryFolder: () => (state.library.tab === 'songs' ? state.library.folder : null), cleanTitle: (title) => cleanTitle(title), placeNext: () => placeNext(), setVideoLoop: (item, on) => setVideoLoop(item, on),
    askRemove: (item, row) => askRemove(item, row), clearDropMarks: () => clearDropMarks(), markDrop: (e, node) => markDrop(e, node), closeMenu: () => closeMenu() };
  start();
})();
