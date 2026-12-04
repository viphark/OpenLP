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
    ws: null, wsOpen: false, serviceKey: null, service: [], sections: {}, details: new Map(),
    liveId: '', live: null, slide: 0, display: { blank: false, theme: false, desktop: false }, twelve: true,
    library: { tab: 'songs', rows: [], filter: '' }, find: { results: [], sel: 0, seq: 0 },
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
  function toast(message) {
    const box = $('toast');
    box.textContent = message;
    box.hidden = false;
    clearTimeout(toast.timer);
    toast.timer = setTimeout(() => { box.hidden = true; }, 2600);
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
  function slideText(slide) { return slide ? (slide.text ? plain(slide.text) : plain(slide.html || slide.title || '')) : ''; }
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
    const response = await fetch(API + path, {
      method: options.method || 'GET', headers, cache: 'no-store',
      body: options.body ? JSON.stringify(options.body) : undefined,
    });
    if (response.status === 401) { showLogin(); throw new Error('login'); }
    if (!response.ok) throw new Error(path + ' ' + response.status);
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
    const conn = $('conn');
    conn.className = 'conn ' + (ok ? 'ok' : 'bad');
    conn.textContent = ok ? (polling ? 'Connected (slow)' : 'Connected') : 'Reconnecting…';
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

  async function refreshService(preloaded) {
    let items = preloaded;
    try { if (!items) items = await api('/api/sunday-prep/service'); } catch (e) { return; }
    state.service = items || [];
    state.details.clear();
    state.sections = {};
    let previous = null;
    for (const item of state.service) {
      item.section = sectionFor(item, previous);
      previous = item.section;
      state.sections[item.id] = item.section;
    }
    renderFlow();
    loadStatus();
    renderPreroll();
    if (state.liveId) loadLive(); else renderLive();
  }

  function renderFlow() {
    const flow = $('flow');
    const active = document.activeElement && document.activeElement.closest && document.activeElement.closest('#flow .flow-item');
    const keepFocus = active ? active.dataset.id : null;  // keyboard users stay on their row when the list redraws
    flow.replaceChildren();
    if (!state.service.length) {
      flow.append(el('div', { class: 'empty', text: 'No service open in OpenLP yet. Open your Morning or Afternoon template in OpenLP and it will appear here.' }));
      return;
    }
    let section = null;
    state.service.forEach((item) => {
      if (item.section !== section) {
        section = item.section;
        flow.append(el('div', { class: 'flow-head', text: section }));
      }
      const live = item.id === state.liveId;
      const row = el('div', {
        class: 'flow-item' + (live ? ' live' : '') + (item.valid ? '' : ' invalid'), role: 'listitem',
        'aria-current': live ? 'true' : null, draggable: 'true', 'data-id': item.id,
        ondragstart: (e) => { state.dragId = item.id; row.classList.add('dragging'); e.dataTransfer.effectAllowed = 'move'; e.dataTransfer.setData('text/plain', item.id); },
        ondragend: () => { state.dragId = null; row.classList.remove('dragging'); clearDropMarks(); },
        ondragover: (e) => {
          if (!state.dragId || state.dragId === item.id) return;
          e.preventDefault();
          const box = row.getBoundingClientRect();
          const after = e.clientY > box.top + box.height / 2;
          clearDropMarks();
          row.classList.add(after ? 'drop-after' : 'drop-before');
        },
        ondrop: (e) => {
          e.preventDefault();
          const after = row.classList.contains('drop-after');
          clearDropMarks();
          if (state.dragId && state.dragId !== item.id) moveTo(state.dragId, item.id, after);
        },
      },
      el('span', { class: 'grip', 'aria-hidden': 'true', title: 'Drag to move' }),
      el('button', {
        class: 'go', type: 'button', title: 'Show ' + cleanTitle(item.title) + ' · Alt+↑/↓ moves it · Delete removes it',
        onclick: () => goLive(item.id, 0),
        onkeydown: (e) => {
          if (e.altKey && (e.key === 'ArrowUp' || e.key === 'ArrowDown')) {
            e.preventDefault(); e.stopPropagation();
            moveBy(item.id, e.key === 'ArrowUp' ? -1 : 1);
          } else if (e.key === 'Delete' || e.key === 'Backspace') {
            e.preventDefault(); e.stopPropagation();
            askRemove(item, row);
          }
        },
      }, el('span', { class: 't', text: cleanTitle(item.title) + (live ? ' · LIVE' : '') }),
      el('span', { class: 'n', text: item.slides > 1 ? String(item.slides) : '' })),
      el('button', { class: 'del', type: 'button', 'aria-label': 'Remove ' + cleanTitle(item.title) + ' from the service',
        title: 'Remove from the service', onclick: (e) => { e.stopPropagation(); askRemove(item, row); } }, '×'));
      flow.append(row);
    });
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
  async function moveTo(id, targetId, after) {
    const from = state.service.findIndex((i) => i.id === id);
    let to = state.service.findIndex((i) => i.id === targetId);
    if (from < 0 || to < 0) return;
    if (after) to += 1;
    if (from < to) to -= 1;
    if (to === from) return;
    await sendMove(id, from, to);
  }
  async function moveBy(id, step) {
    const from = state.service.findIndex((i) => i.id === id);
    const to = from + step;
    if (from < 0 || to < 0 || to >= state.service.length) return;
    state.focusId = id;
    await sendMove(id, from, to);
  }
  async function sendMove(id, from, to) {
    const items = state.service.slice();
    items.splice(to, 0, items.splice(from, 1)[0]);
    refreshService(items);  // show it straight away
    try { await post('/api/sunday-prep/move', { id, to }); } catch (e) { if (e.message !== 'login') toast('OpenLP did not move it'); }
    refreshService();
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
    post('/api/sunday-prep/remove', { id: item.id })
      .then(() => toast('Removed “' + cleanTitle(item.title) + '”' + (item.id === state.liveId ? ' (still on the projector until you move on)' : '')))
      .catch((e) => { if (e.message !== 'login') toast('OpenLP did not remove it'); })
      .finally(() => refreshService());
  }
  const cleanTitle = (title) => String(title).replace(/^Sunday Prep:\s*/, '');

  async function detail(id) {
    if (!id) return null;
    if (state.details.has(id)) return state.details.get(id);
    const promise = api('/api/sunday-prep/item/' + encodeURIComponent(id)).catch(() => null);
    state.details.set(id, promise);
    const result = await promise;
    if (!result) state.details.delete(id);
    return result;
  }

  // ----- pre-roll ------------------------------------------------------------------------------------------------
  async function renderPreroll() {
    const candidates = state.service.filter((i) => i.section === 'PRE-SERVICE' && (i.kind === 'images' || i.kind === 'video'));
    const item = candidates.find((i) => /announce|pre.?roll|welcome/i.test(i.title)) || candidates[0];
    $('preroll').hidden = !item;
    state.prerollId = item ? item.id : null;
    if (!item) return;
    const data = await detail(item.id);
    if (!data || state.prerollId !== item.id) return;
    const seconds = item.loop_seconds || state.status.loop_delay || 8;
    $('preroll-chip').textContent = item.kind === 'video' ? 'Video' : 'Slide show · ' + seconds + 's · Loop';
    const grid = $('preroll-grid');
    grid.replaceChildren();
    grid.classList.toggle('many', data.slides.length > 6);
    data.slides.forEach((slide, index) => {
      grid.append(el('button', { class: 'tile', 'data-index': index, title: 'Show this slide', onclick: () => goLive(item.id, index) },
        el('div', { class: 'thumb' }, slide.img ? el('img', { src: slide.img, alt: '' }) : slideText(slide).slice(0, 40)),
        el('span', { class: 'cap', text: (index + 1) + ' ' + (slide.text || slide.title || cleanTitle(item.title)) })));
    });
    markPreroll();
  }
  function markPreroll() {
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
    state.details.delete(id);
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
  function previousItem() {
    const index = state.service.findIndex((i) => i.id === state.liveId);
    if (index >= 0) return index > 0 ? state.service[index - 1] : undefined;
    const resume = resumeIndex();
    return resume > 0 ? state.service[resume - 1] : undefined;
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
          step(1, 'Open a service in OpenLP', 'File → Open, or your Morning / Afternoon Service Template. It appears here straight away.'),
          step(2, 'Or let Sunday Prep build it', 'In OpenLP: Tools → Sunday Prep → Prepare this Sunday (announcements, sermon PDF, giving).'),
          step(3, 'Or add songs from here', 'Press ' + FIND_KEY + ' and type a song title, or use + in Libraries. Each one goes into the open service.'))
        : el('p', { class: 'muted', text: 'Nothing is on the projector yet. Click any item in Service flow, a Pre-roll tile to start the walk-in loop, or NEXT to start at the top.' }),
      el('div', { class: 'guide-actions' },
        empty ? el('button', { class: 'nav next guide-go', type: 'button', onclick: openFind, text: 'Find a song (' + FIND_KEY + ')' }) : null));
  }

  async function renderLive() {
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
      setScreen('live', null, '');
      setScreen('next', null, '');
      $('next-label').textContent = '';
      $('conf-now').textContent = '';
      $('conf-next').textContent = '';
      $('back').textContent = 'BACK';
      $('next').textContent = first ? 'NEXT: ' + cleanTitle(first.title).toUpperCase() : 'NEXT';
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
    const kindName = { song: 'Song', bible: 'Bible', custom: 'Custom slide', images: 'Images', video: 'Video', presentation: 'Presentation' }[live.kind] || '';
    $('live-meta').textContent = [kindName, slides.length > 1 ? slides.length + ' slides' : ''].filter(Boolean).join(' · ');
    const tag = current ? tagInfo(live.kind === 'song' ? current.tag : '').name : '';
    $('live-pos').textContent = slides.length ? [tag, 'slide ' + (index + 1) + ' of ' + slides.length].filter(Boolean).join(' · ') : '';

    // strip of every slide in the item
    const strip = $('strip');
    strip.replaceChildren();
    slides.forEach((slide, i) => {
      const info = tagInfo(live.kind === 'song' ? slide.tag : '');
      strip.append(el('button', { class: 'tile' + (i === index ? ' live' : '') + (i === index + 1 ? ' next' : ''), role: 'listitem',
        title: 'Show this slide', onclick: () => goLive(live.id, i) },
      el('div', { class: 'thumb' }, slide.img ? el('img', { src: slide.img, alt: '' }) : slideText(slide).slice(0, 80)),
      el('span', { class: 'cap' }, info.name ? el('i', { style: 'background:' + info.colour }) : null, info.name || String(i + 1))));
    });
    const liveTile = strip.querySelector('.tile.live');
    if (liveTile) liveTile.scrollIntoView({ block: 'nearest', inline: 'nearest' });

    // big live slide: the slide's own words or picture (the small Projector preview shows the real output)
    const text = slideText(current);
    const picture = current && current.img;
    setScreen('live', picture, picture ? '' : (live.kind === 'video' ? '▶ ' + cleanTitle(live.title) : text));

    // up next: next slide, or the first slide of the next item
    let nextSlide = slides[index + 1];
    let nextLabel = nextSlide ? (tagInfo(live.kind === 'song' ? nextSlide.tag : '').name || 'Slide ' + (index + 2)) : '';
    const following = nextItem();
    const atEnd = !nextSlide;
    const serviceOver = atEnd && !following && !live.loop_seconds;
    $('next').textContent = serviceOver ? 'END OF SERVICE' : atEnd && following ? 'NEXT: ' + cleanTitle(following.title).toUpperCase() : 'NEXT';
    $('next').disabled = serviceOver;
    const preceding = previousItem();
    $('back').textContent = index === 0 && preceding ? 'BACK: ' + cleanTitle(preceding.title).toUpperCase() : 'BACK';
    $('back').title = $('back').textContent;
    $('next').title = $('next').textContent;
    if (atEnd && following) {
      nextLabel = 'Next item · ' + cleanTitle(following.title);
      const data = await detail(following.id);
      if (state.live !== live) return;
      nextSlide = data && data.slides && data.slides[0];
    }
    setScreen('next', nextSlide && nextSlide.img, nextSlide ? slideText(nextSlide) : (atEnd ? 'End of service' : ''));
    $('next-label').textContent = nextLabel;
    $('conf-now').textContent = text.split('\n').slice(0, 3).join('\n');
    $('conf-next').textContent = nextSlide ? 'Next · ' + slideText(nextSlide).split('\n')[0] : '';
  }

  function setScreen(which, image, text) {
    const img = $(which + '-image');
    if (image) img.src = image; else img.removeAttribute('src');
    $(which + '-text').textContent = image ? '' : (text || '');
  }

  async function refreshLiveImage() {
    clearTimeout(refreshLiveImage.timer);
    refreshLiveImage.timer = setTimeout(async () => {
      const seq = ++state.imageSeq;
      try {
        const data = await api('/api/v2/core/live-image');
        if (seq !== state.imageSeq || !data || !data.binary_image) return;
        $('proj-image').src = data.binary_image;
      } catch (e) { /* keep the last picture */ }
    }, 300);
  }

  // ----- actions -------------------------------------------------------------------------------------------------
  function goLive(id, slide) { act(post('/api/sunday-prep/go', { id, slide })); }

  function next() {
    const slides = (state.live && state.live.slides) || [];
    const following = nextItem();
    if (!state.live) { if (following) goLive(following.id, 0); return; }
    if (state.live && state.slide >= slides.length - 1 && following && !state.live.loop_seconds) goLive(following.id, 0);
    else act(post('/api/v2/controller/progress', { action: 'next' }));
  }
  function back() {
    const preceding = previousItem();
    if (state.live && state.slide === 0 && preceding && !state.live.loop_seconds) goLive(preceding.id, 0);
    else act(post('/api/v2/controller/progress', { action: 'previous' }));
  }

  function renderDisplay() {
    const mode = state.display.blank ? 'blank' : state.display.desktop ? 'desktop' : state.display.theme ? 'theme' : 'show';
    document.querySelectorAll('.dbtn').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.display === mode)));
    const overlay = $('live-overlay');
    const label = { blank: 'BLANK · the projector is black', desktop: 'DESKTOP · the projector shows the computer desktop', theme: 'THEME · showing the theme background' }[mode];
    overlay.hidden = !label;
    overlay.textContent = label || '';
    const desktop = state.output && state.output.in_charge ? 'Projector black (desktop)' : 'Projector showing desktop';
    const text = { show: 'Projector showing slides', blank: 'Projector blank (black)', desktop, theme: 'Projector showing theme' }[mode];
    const by = state.output && state.output.enabled ? (state.output.in_charge ? ' · Chrome' : ' · OpenLP') : '';
    $('projector-status').textContent = text + by;
    $('projector-status').title = state.output && state.output.enabled
      ? (state.output.in_charge ? 'Chrome is drawing the projector' : 'Chrome projector not connected (or a Keynote/PowerPoint item is live): OpenLP is drawing the projector')
      : 'OpenLP is drawing the projector';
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
    const section = state.sections[state.liveId];
    const now = Date.now();
    let changed = false;
    if (state.liveId && section && section !== 'PRE-SERVICE' && !t.service) { t.service = now; changed = true; }
    if (section === 'WORSHIP' && !t.worship) { t.worship = now; changed = true; }
    if (t.worship && !t.worshipEnd && section && section !== 'WORSHIP') { t.worshipEnd = now; changed = true; }
    if (changed) store.set(timerKey(), JSON.stringify(t));
  }
  function tick() {
    const now = new Date();
    const clock = clockText(now, state.twelve);
    $('clock-chip').textContent = clock;
    $('conf-clock').textContent = clock;
    const t = state.service.length ? timers() : {};
    const worship = t.worship ? (t.worshipEnd || now.getTime()) - t.worship : 0;
    $('timer-big').textContent = duration(worship);
    $('timer-name').textContent = t.worshipEnd ? 'Worship set (finished)' : 'Worship set';
    $('timer-service').textContent = t.service ? duration(now.getTime() - t.service) : '00:00';
    $('conf-timer').textContent = t.worship && !t.worshipEnd ? duration(worship) : '';
  }

  // ----- library -------------------------------------------------------------------------------------------------
  async function search(plugin, text) {
    try {
      const results = await api('/api/sunday-prep/search/' + plugin + '?text=' + encodeURIComponent(text));
      return Array.isArray(results) ? results : [];
    } catch (e) { return []; }
  }
  function hasPlugin(key) { return !state.plugins.length || state.plugins.includes(key); }
  function rowFor(plugin, result) {
    if (plugin === 'songs') return { plugin, id: result[0], title: String(result[1]), sub: result[2] ? String(result[2]) : 'Song' };
    if (plugin === 'bibles') return { plugin, id: result[0], title: String(result[0]), sub: String(result[1] || '').slice(0, 140) };
    const file = String(result[0]);
    const name = String(result[1] || file.split(/[\\/]/).pop());
    return { plugin, id: file, title: name, sub: { media: 'Video', presentations: 'Presentation', images: 'Image', custom: 'Custom slide' }[plugin] || plugin };
  }

  async function loadLibrary() {
    const tab = state.library.tab;
    const list = $('lib-list');
    const text = $('lib-search').value.trim();
    let rows = [];
    if (tab === 'songs') {
      $('lib-crumb').textContent = '‹ Songs › ' + (text ? 'Search' : 'All songs');
      if (!state.library.songs) state.library.songs = (await search('songs', '')).map((r) => rowFor('songs', r)).sort((a, b) => a.title.localeCompare(b.title));
      const needle = text.toLowerCase();
      rows = needle ? (await search('songs', text)).map((r) => rowFor('songs', r)) : state.library.songs;
      $('lib-count').textContent = state.library.songs.length + ' songs';
    } else if (tab === 'bibles') {
      $('lib-crumb').textContent = '‹ Bible › ' + (text || 'type a reference, e.g. John 3:16-18');
      rows = text && hasPlugin('bibles') ? (await search('bibles', text)).map((r) => rowFor('bibles', r)) : [];
      $('lib-count').textContent = '';
    } else {
      $('lib-crumb').textContent = '‹ Media › ' + (text ? 'Search' : 'Videos, presentations and images');
      const groups = await Promise.all(['media', 'presentations', 'images'].filter(hasPlugin).map(async (p) => (await search(p, text)).map((r) => rowFor(p, r))));
      rows = groups.flat().sort((a, b) => a.title.localeCompare(b.title));
      $('lib-count').textContent = rows.length + ' files';
    }
    if (tab !== state.library.tab) return;
    state.library.rows = rows;
    list.replaceChildren();
    if (!rows.length) {
      let message = 'Nothing found';
      if (tab === 'bibles') {
        if (state.status.bibles === null || !hasPlugin('bibles')) message = 'The Bibles plugin is switched off. In OpenLP: Settings → Manage Plugins → Bibles → Active.';
        else if (state.status.bibles === 0) message = 'No Bible is installed in OpenLP yet. In OpenLP: File → Import → Bible… (choose Web Download for a free translation), then come back.';
        else if (!text) message = 'Type a Bible reference above, e.g. Psalm 103:1-5';
        else message = 'Couldn’t find “' + text + '”. Check the book name and numbers, e.g. John 3:16-18. OpenLP searches the Bible selected in its own Bibles panel.';
      }
      list.append(el('div', { class: 'empty', text: message }));
      return;
    }
    rows.slice(0, 400).forEach((row) => {
      list.append(el('div', { class: 'lib-row', role: 'listitem', title: 'Double-click to show now', ondblclick: () => showNow(row) },
        el('div', { class: 't' }, el('b', { text: row.title }), el('span', { text: row.sub })),
        el('button', { class: 'add', type: 'button', 'aria-label': 'Add ' + row.title + ' after the live item', title: 'Add after the live item', onclick: (e) => { e.stopPropagation(); addNext(row); } }, '+')));
    });
  }

  function addNext(row) {
    const live = state.service.find((i) => i.id === state.liveId);
    act(post('/api/sunday-prep/add', { plugin: row.plugin, id: row.id, where: 'next' }).then(() => {
      toast('Added “' + row.title + '”' + (live ? ' after ' + cleanTitle(live.title) : ' to the service'));
    }), 'Could not add that');
  }
  function showNow(row) {
    act(post('/api/v2/plugins/' + row.plugin + '/live', { id: row.id }).then(() => toast('Showing “' + row.title + '”')), 'Could not show that');
  }

  // ----- quick find (⌘F) -----------------------------------------------------------------------------------------
  const ICONS = {
    songs: '<path d="M9 18V5l11-2v13"></path><circle cx="6" cy="18" r="3"></circle><circle cx="17" cy="16" r="3"></circle>',
    bibles: '<path d="M4 5a2 2 0 0 1 2-2h14v16H6a2 2 0 0 0-2 2z"></path><path d="M4 19V5"></path>',
    media: '<rect x="3" y="5" width="18" height="14" rx="2"></rect><path d="M10 9l5 3-5 3z"></path>',
    presentations: '<rect x="3" y="4" width="18" height="13" rx="2"></rect><path d="M12 17v4M8 21h8"></path>',
    images: '<rect x="3" y="4" width="18" height="16" rx="2"></rect><circle cx="9" cy="10" r="2"></circle><path d="M21 17l-5-5-9 8"></path>',
  };
  function icon(plugin) {
    const span = el('span', { class: 'ic' });
    span.innerHTML = '<svg aria-hidden="true" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round">' + (ICONS[plugin] || ICONS.media) + '</svg>';
    return span;
  }
  function openFind() {
    $('find').hidden = false;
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
      looksLikeReference && hasPlugin('bibles') ? search('bibles', text).then((r) => r.slice(0, 2).map((x) => rowFor('bibles', x))) : Promise.resolve([]),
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
    const live = state.service.find((i) => i.id === state.liveId);
    if (!results.length) {
      box.append(el('div', { class: 'empty', text: $('find-input').value.trim().length < 2 ? 'Start typing: a song title or words from it, a Bible reference, or a file name.' : 'Nothing found. Check the spelling, or add the song in OpenLP first.' }));
      return;
    }
    results.forEach((row, i) => {
      box.append(el('button', { class: 'result' + (i === 0 ? ' sel' : ''), role: 'option', type: 'button',
        onmouseenter: () => selectFind(i), onclick: (e) => (e.shiftKey ? showNow(row) : addNext(row), closeFind()) },
      icon(row.plugin), el('div', { class: 't' }, el('b', { text: row.title }), el('span', { text: row.sub })),
      el('span', { class: 'hint', text: live ? '↵ Add after ' + cleanTitle(live.title) : '↵ Add to the service' })));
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
      $('service-chip').textContent = state.status.service ? state.status.service + ' service' : (state.status.service_file || 'Service');
      document.title = 'Abundant Life Live' + (state.status.service ? ' · ' + state.status.service : '');
    } catch (e) { /* keep last */ }
  }

  function bind() {
    $('next').addEventListener('click', next);
    $('back').addEventListener('click', back);
    document.querySelectorAll('.dbtn').forEach((b) => b.addEventListener('click', () => act(post('/api/v2/core/display', { display: b.dataset.display }))));
    $('find-open').addEventListener('click', openFind);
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
      state.library.tab = tab.dataset.tab;
      $('lib-search').value = '';
      $('lib-search').placeholder = tab.dataset.tab === 'bibles' ? 'e.g. John 3:16' : 'Search';
      loadLibrary();
    }));
    $('lib-search').addEventListener('input', () => { clearTimeout(loadLibrary.timer); loadLibrary.timer = setTimeout(loadLibrary, 250); });
    $('timer-reset').addEventListener('click', () => { store.remove(timerKey()); tick(); });
    $('login-form').addEventListener('submit', submitLogin);
    document.addEventListener('keydown', (e) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'f') { e.preventDefault(); openFind(); return; }
      if (e.key === 'Escape') { closeFind(); return; }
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
      $('conn').textContent = 'Sunday Prep off';
      toast('Turn on Sunday Prep in OpenLP (Settings → Manage Plugins), then reload this page.');
    }
    if (state.status.login_required && !state.token) showLogin();
    try { state.plugins = (await api('/api/v2/core/plugins')).map((p) => p.key); } catch (e) { state.plugins = []; }
    connectSocket();
    setTimeout(pollFallback, 4000);
    loadLibrary();
  }

  state.token = store.get('al-token') || '';
  // For claude.js (the Ask Claude panel)
  window.AbundantLife = { api, post, toast, state, refreshService: () => refreshService() };
  start();
})();
