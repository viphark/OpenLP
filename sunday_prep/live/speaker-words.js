/*
 * The words someone reads out, on the MC screen (mc.html) and beside the slide on the stage screen (confidence.html):
 * as big as fits. Words too long for one screen become pages. The operator turns them under the small preview in
 * ALLive; on the screen itself a tap, a clicker or the arrow keys do it too. The MC screen gives the words as points
 * (speaker-points.js) and shows one at a time: the same buttons then go from page to page and from point to point.
 */
window.SpeakerWords = function (box, options) {
  'use strict';
  const inner = document.createElement('div');
  inner.className = 'sw-inner';
  box.classList.add('sw-box');
  box.replaceChildren(inner);
  const GAP = 80;
  const KHMER = /[\u1780-\u17FF\u19E0-\u19FF]/;
  const LAST = 500;    // "the last page", for going back into a point: each screen has its own number of pages
  const me = { key: '', page: 0, pages: 1, point: 0, points: 1, screen: options.screen };
  let texts = [''];    // the words of each point; words that aren't shown as points are one
  let sizes = options;
  let drawn = null;    // the text that is on the screen
  let mine = null;     // { key, page, point, at }: a page turned here, until the server has it
  let server = null;

  const vh = (n) => n * window.innerHeight / 100;
  const setSize = (px) => { inner.style.fontSize = px + 'px'; };
  function layout() {
    const w = box.clientWidth;
    const h = box.clientHeight;
    if (!w || !h) return;
    inner.style.transform = '';
    inner.style.marginTop = '';
    inner.style.width = w + 'px';
    inner.style.columns = 'auto';
    inner.style.height = 'auto';
    // one page if the words fit at a size that can be read from the platform
    let lo = vh(sizes.min);
    let hi = vh(sizes.max);
    setSize(lo);
    if (inner.scrollHeight <= h) {
      while (hi - lo > 1) {
        const mid = (lo + hi) / 2;
        setSize(mid);
        if (inner.scrollHeight <= h && inner.scrollWidth <= w) lo = mid; else hi = mid;
      }
      setSize(lo);
      if (sizes.middle) inner.style.marginTop = Math.max(0, (h - inner.offsetHeight) / 2) + 'px';
      me.pages = 1;
    } else {  // otherwise pages, each a column as wide as the screen
      setSize(vh(sizes.paged));
      inner.style.height = h + 'px';
      inner.style.columnWidth = w + 'px';
      inner.style.columnGap = GAP + 'px';
      inner.style.columnFill = 'auto';
      me.pages = Math.max(1, Math.round((inner.scrollWidth + GAP) / (w + GAP)));
    }
    place();
  }
  function place() {
    if (mine && server && server.key === mine.key && server.page === mine.page && (server.point || 0) === mine.point) mine = null;
    if (mine && (mine.key !== me.key || Date.now() - mine.at > 4000)) mine = null;
    const wanted = mine || (server && server.key === me.key ? server : { page: 0, point: 0 });
    me.points = texts.length;
    me.point = Math.max(0, Math.min(me.points - 1, wanted.point || 0));
    if (texts[me.point] !== drawn) { fill(texts[me.point]); layout(); return; }  // another point: measured first
    me.page = Math.max(0, Math.min(me.pages - 1, wanted.page));
    me.first = me.page < 1 && me.point < 1;
    me.last = me.page >= me.pages - 1 && me.point >= me.points - 1;
    inner.style.transform = me.page ? 'translateX(' + (-me.page * (box.clientWidth + GAP)) + 'px)' : '';
    if (options.onPage) options.onPage(me);
  }
  function fill(text) {
    drawn = text;
    inner.replaceChildren(...text.split('\n').map((line) => {
      const p = document.createElement('p');
      const topic = /^#(?:\s+(.*))?$/.exec(line.trim());  // a point's topic, where all the words are shown together
      if (topic) {
        if (!topic[1]) return '';
        line = topic[1];
      }
      if (KHMER.test(line)) p.className = 'km';
      p.textContent = line || '\u00a0';
      if (!line) p.className = 'gap';
      if (topic) p.classList.add('topic');
      return p;
    }).filter(Boolean));
  }
  // text: all the words, or a list with the words of each point. how: other sizes than the usual ones.
  me.show = function (key, text, page, how) {
    server = page || null;
    const next = Array.isArray(text) && text.length ? text : [String(text)];
    const same = key === me.key && (how || options) === sizes && JSON.stringify(next) === JSON.stringify(texts);
    me.key = key;
    texts = next;
    sizes = how || options;
    if (!same) drawn = null;
    place();
  };
  me.turn = function (step) {
    const page = me.page + step;
    if (page >= 0 && page < me.pages) go(me.point, page);
    else if (step > 0 && !me.last) go(me.point + 1, 0);
    else if (step < 0 && !me.first) go(me.point - 1, LAST);
  };
  me.goPoint = function (point) { go(point, 0); };
  function go(point, page) {
    mine = { key: me.key, page, point, at: Date.now() };
    const headers = { 'Content-Type': 'application/json' };
    try {
      if (localStorage.getItem('al-token')) headers.Authorization = localStorage.getItem('al-token');
      if (localStorage.getItem('al-pin')) headers['X-AL-Pin'] = localStorage.getItem('al-pin');
    } catch (e) { /* private window */ }
    fetch('/api/sunday-prep/speaker/page', { method: 'POST', headers, body: JSON.stringify({ screen: me.screen, key: me.key, page, point }) })
      .then((r) => { if (!r.ok && mine) mine.at = Infinity; })  // this device may only watch: the page turns here alone
      .catch(() => { if (mine) mine.at = Infinity; });
    place();
  }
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
