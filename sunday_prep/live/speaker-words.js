/*
 * The words someone reads out, on the MC screen (mc.html) and beside the slide on the stage screen (confidence.html):
 * as big as fits. Words too long for one screen become pages. The operator turns them under the small preview in
 * ALLive; on the screen itself a tap, a clicker or the arrow keys do it too.
 */
window.SpeakerWords = function (box, options) {
  'use strict';
  const inner = document.createElement('div');
  inner.className = 'sw-inner';
  box.classList.add('sw-box');
  box.replaceChildren(inner);
  const GAP = 80;
  const KHMER = /[\u1780-\u17FF\u19E0-\u19FF]/;
  const me = { key: '', page: 0, pages: 1, screen: options.screen };
  let words = '';
  let mine = null;     // { key, page, at }: a page turned here, until the server has it
  let server = null;

  const vh = (n) => n * window.innerHeight / 100;
  const setSize = (px) => { inner.style.fontSize = px + 'px'; };
  function layout() {
    const w = box.clientWidth;
    const h = box.clientHeight;
    if (!w || !h) return;
    inner.style.transform = '';
    inner.style.width = w + 'px';
    inner.style.columns = 'auto';
    inner.style.height = 'auto';
    // one page if the words fit at a size that can be read from the platform
    let lo = vh(options.min);
    let hi = vh(options.max);
    setSize(lo);
    if (inner.scrollHeight <= h) {
      while (hi - lo > 1) {
        const mid = (lo + hi) / 2;
        setSize(mid);
        if (inner.scrollHeight <= h && inner.scrollWidth <= w) lo = mid; else hi = mid;
      }
      setSize(lo);
      me.pages = 1;
    } else {  // otherwise pages, each a column as wide as the screen
      setSize(vh(options.paged));
      inner.style.height = h + 'px';
      inner.style.columnWidth = w + 'px';
      inner.style.columnGap = GAP + 'px';
      inner.style.columnFill = 'auto';
      me.pages = Math.max(1, Math.round((inner.scrollWidth + GAP) / (w + GAP)));
    }
    place();
  }
  function place() {
    if (mine && server && server.key === mine.key && server.page === mine.page) mine = null;
    if (mine && (mine.key !== me.key || Date.now() - mine.at > 4000)) mine = null;
    const wanted = mine ? mine.page : server && server.key === me.key ? server.page : 0;
    me.page = Math.max(0, Math.min(me.pages - 1, wanted));
    inner.style.transform = me.page ? 'translateX(' + (-me.page * (box.clientWidth + GAP)) + 'px)' : '';
    if (options.onPage) options.onPage(me);
  }
  me.show = function (key, text, page) {
    server = page || null;
    if (key === me.key && text === words) { place(); return; }
    me.key = key;
    words = text;
    inner.replaceChildren(...text.split('\n').map((line) => {
      const p = document.createElement('p');
      if (KHMER.test(line)) p.className = 'km';
      p.textContent = line || '\u00a0';
      if (!line) p.className = 'gap';
      return p;
    }));
    layout();
  };
  me.turn = function (step) {
    const page = Math.max(0, Math.min(me.pages - 1, me.page + step));
    if (page === me.page) return;
    mine = { key: me.key, page, at: Date.now() };
    const headers = { 'Content-Type': 'application/json' };
    try {
      if (localStorage.getItem('al-token')) headers.Authorization = localStorage.getItem('al-token');
      if (localStorage.getItem('al-pin')) headers['X-AL-Pin'] = localStorage.getItem('al-pin');
    } catch (e) { /* private window */ }
    fetch('/api/sunday-prep/speaker/page', { method: 'POST', headers, body: JSON.stringify({ screen: me.screen, key: me.key, page }) })
      .then((r) => { if (!r.ok && mine) mine.at = Infinity; })  // this device may only watch: the page turns here alone
      .catch(() => { if (mine) mine.at = Infinity; });
    place();
  };
  window.addEventListener('resize', layout);
  if (document.fonts && document.fonts.ready) document.fonts.ready.then(layout);
  if (document.fonts && document.fonts.addEventListener) document.fonts.addEventListener('loadingdone', layout);
  document.addEventListener('keydown', (e) => {
    if (e.metaKey || e.ctrlKey || e.altKey) return;
    if (['PageDown', 'ArrowRight', 'ArrowDown', ' '].includes(e.key)) { e.preventDefault(); me.turn(1); }
    else if (['PageUp', 'ArrowLeft', 'ArrowUp'].includes(e.key)) { e.preventDefault(); me.turn(-1); }
  });
  box.addEventListener('click', (e) => {
    const r = box.getBoundingClientRect();
    me.turn(e.clientX < r.left + r.width / 3 ? -1 : 1);
  });
  me.layout = layout;
  window.speakerWords = me;  // the Live screen reads and turns the page of its small preview
  return me;
};
