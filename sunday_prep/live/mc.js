// The MC screen (mc.html): follows what is live. A part with words shows them. While a song or a video is on, the
// words of the MC's next part are already there to read through.
(() => {
  'use strict';
  const $ = (id) => document.getElementById(id);
  const el = (tag, cls, text) => { const n = document.createElement(tag); if (cls) n.className = cls; if (text) n.textContent = text; return n; };
  const clean = (title) => String(title || '').replace(/^Sunday Prep:\s*/, '');
  const pad = (n) => String(n).padStart(2, '0');
  const upright = () => window.innerHeight > window.innerWidth;
  const portrait = upright();
  const words = window.SpeakerWords($('words'), {
    screen: 'mc', min: portrait ? 3 : 5, max: portrait ? 4 : 7.4, paged: portrait ? 3.2 : 5.6,
    onPage: (w) => { $('pages').textContent = w.pages > 1 ? 'Page ' + (w.page + 1) + ' of ' + w.pages + (w.page + 1 < w.pages ? ' · more to say' : '') : ''; },
  });
  let data = null;
  let got = 0;       // when data came, for the time left between answers
  let drawn = '';

  function whoIs(items, index) {  // the person named on the heading this item is under
    for (let i = index; i >= 0; i -= 1) if (items[i].section) return items[i].section.who || '';
    return '';
  }

  function draw() {
    const items = data.items;
    const live = data.live;
    const at = items.findIndex((i) => i.id === data.place);
    const here = live && at >= 0 && items[at].id === live.id;
    const now = live ? (live.slide_notes || live.words) : '';
    let next = -1;
    for (let i = at + 1; i < items.length && next < 0; i += 1) if (items[i].words) next = i;
    const soon = !now && next >= 0;
    document.body.classList.toggle('soon', soon);
    $('state').classList.toggle('soon', soon);
    if (now) {
      const who = here ? whoIs(items, at) : '';
      $('state').textContent = 'Now' + (who ? ' · ' + who : '');
      $('part').textContent = clean(live.title);
      const key = live.slide_notes ? live.id + ':' + live.slide : live.id;
      words.show(key, now, data.pages.mc);
    } else if (soon) {
      const who = whoIs(items, next);
      const before = next > 0 ? clean(items[next - 1].title) : '';
      $('state').textContent = 'Your next part' + (before ? ', after ' + before : '') + (who ? ' · ' + who : '');
      $('part').textContent = clean(items[next].title);
      words.show(items[next].id, items[next].words, data.pages.mc);
    } else {
      $('state').textContent = live ? 'Now' : '';
      $('part').textContent = live ? clean(live.title) : items.length ? 'Waiting for the service to start' : 'No service is open yet';
      words.show('', '', null);
    }
    // the strip at the bottom: what follows (or, while waiting for a turn, what is on now)
    const strip = $('next');
    const label = soon ? (live ? 'On now' : '') : items.length ? 'Next' : '';
    const title = soon ? (live ? clean(live.title) : '') : items[at + 1] ? clean(items[at + 1].title) : at >= 0 ? 'End of the service' : '';
    strip.replaceChildren(...(label && title ? [el('b', '', label), document.createTextNode(title)] : []));

    const rows = [];
    items.forEach((item, i) => {
      if (item.section) {
        const head = el('div', 'head');
        const name = el('span', 'name', item.section.title);
        if (item.section.who) name.append(el('span', 'who', item.section.who));
        head.append(name);
        if (item.section.time) head.append(el('span', 'time', item.section.time));
        rows.push(head);
      }
      const row = el('div', 'item' + (i < at || (i === at && !here) ? ' done' : '') + (i === at && here ? ' now' : ''));
      row.append(el('span', 'say' + (item.words ? '' : ' none')), el('span', 't', clean(item.title)));
      if (item.minutes) row.append(el('span', 'm', item.minutes + ' min'));
      rows.push(row);
    });
    $('list').replaceChildren(...rows);
    follow(at);
    words.layout();  // the lines around the words may have changed height
  }
  // keep the part that is on about a third of the way down
  function follow(at) {
    const list = $('list');
    const space = list.parentElement.clientHeight;
    const row = list.querySelectorAll('.item')[Math.max(0, at)];
    const most = Math.max(0, list.scrollHeight - space);
    const to = row && at > 0 ? Math.max(0, Math.min(most, row.offsetTop - space / 3)) : 0;
    list.style.transform = 'translateY(' + -to + 'px)';
  }

  function tick() {
    const d = new Date();
    $('clock').textContent = ((d.getHours() % 12) || 12) + ':' + pad(d.getMinutes()) + ':' + pad(d.getSeconds()) + (d.getHours() < 12 ? ' AM' : ' PM');
    const live = data && data.live;
    const item = live && data.items.find((i) => i.id === live.id);
    const box = $('left');
    if (!item || !item.minutes) { box.textContent = ''; return; }
    const left = item.minutes * 60 - live.seconds - Math.round((Date.now() - got) / 1000);
    const t = Math.abs(left);
    box.textContent = Math.floor(t / 60) + ':' + pad(t % 60) + (left < 0 ? ' over' : ' left');
    box.classList.toggle('over', left < 0);
  }

  async function refresh() {
    try {
      const r = await fetch('/api/sunday-prep/speaker', { cache: 'no-store' });
      if (!r.ok) throw new Error(r.status);
      data = await r.json();
      got = Date.now();
      $('dot').className = 'dot';
      const seen = JSON.stringify([data.items, data.pages.mc, data.place, data.live && Object.assign({}, data.live, { seconds: 0 })]);
      if (seen !== drawn) { drawn = seen; draw(); }
      tick();
    } catch (e) { $('dot').className = 'dot off'; }  // the words stay up; it tries again
    setTimeout(refresh, 700);
  }
  window.addEventListener('resize', () => {
    if (upright() !== portrait) { location.reload(); return; }  // the tablet was turned: other sizes
    if (data) draw();
  });
  setInterval(tick, 500);
  tick();
  refresh();
})();
