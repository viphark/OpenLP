// Abundant Life confidence monitor: what's on screen now, what's next, and the time. For a stage screen or an iPad.
(() => {
  'use strict';
  const $ = (id) => document.getElementById(id);
  const TAGS = { V: 'Verse', C: 'Chorus', B: 'Bridge', P: 'Pre-chorus', I: 'Intro', E: 'Ending', O: 'Other' };
  let service = [];
  let last = '';

  const clean = (text) => String(text || '').replace(/<[^>]*>/g, '').replace(/\s+\n/g, '\n').trim();
  const tagName = (tag) => {
    const m = /^([A-Za-z])(\d*)/.exec(tag || '');
    return m ? (TAGS[m[1].toUpperCase()] || m[1]) + (m[2] ? ' ' + m[2] : '') : '';
  };
  const slideText = (slide) => clean(slide && (slide.text || slide.title || slide.html));
  const title = (text) => clean(text).replace(/^Sunday Prep:\s*/, '');
  // songs, Bible and custom slides have words; pictures, presentations and videos don't (their "text" is a file name)
  const WORDS = ['songs', 'bibles', 'custom'];

  function clock() {
    $('clock').textContent = new Date().toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' });
  }

  async function get(path) {
    const response = await fetch(path, { cache: 'no-store' });
    if (!response.ok) throw new Error(path + ' ' + response.status);
    return response.json();
  }

  async function refreshService() {
    try { service = await get('/api/sunday-prep/service'); } catch (e) { /* keep the last one */ }
  }

  function fit(el, text) {
    el.classList.toggle('small', text.length > 90);
    el.classList.toggle('tiny', text.length > 180);
  }

  async function refresh() {
    let live;
    let system = {};
    try {
      live = await get('/api/v2/controller/live-items');
      try { system = await get('/api/sunday-prep/projector/status'); } catch (e) { /* keep going */ }
    } catch (e) {
      $('current').innerHTML = '<span class="waiting">Waiting for OpenLP…</span>';
      $('badge').classList.add('off');
      return;
    }
    const slides = live.slides || [];
    const index = Math.max(0, slides.findIndex((s) => s.selected));
    const current = slides[index];
    const screen = system.display || {};
    const blanked = !!(screen.blank || screen.theme || screen.desktop);
    const key = JSON.stringify([live.id, index, slides.length, blanked]);
    if (key === last) return;
    last = key;
    $('title').textContent = title(live.title) || 'Abundant Life';
    const words = WORDS.includes(live.name);
    const label = (i) => (live.name === 'media' ? '▶ Video' : live.name === 'presentations' ? 'Slide ' + (i + 1) : 'Picture ' + (i + 1)) + (slides.length > 1 ? ' of ' + slides.length : '');
    $('pos').textContent = slides.length > 1 ? `${index + 1} / ${slides.length}` : '';
    $('badge').textContent = blanked ? 'BLANK' : 'LIVE';
    $('badge').classList.toggle('off', !!blanked);
    const text = words ? (slideText(current) || title(live.title)) : '';
    if (!words && current && current.img) {
      const img = document.createElement('img');
      img.className = 'shot';
      img.src = current.img;
      img.alt = label(index);
      // PowerPoint slide pictures are saved at 4:3 whatever the deck's shape: draw them at the real shape
      const row = service.find((item) => item.id === live.id);
      const aspect = row && row.aspect;
      if (aspect) {
        const box = document.createElement('div');
        box.className = 'shotbox';
        img.classList.add('fixed');
        img.style.setProperty('--a', aspect);
        box.append(img);
        $('current').replaceChildren(box);
      } else {
        $('current').replaceChildren(img);
      }
    } else {
      $('current').textContent = words ? text : label(index) + ' · ' + title(live.title);
    }
    fit($('current'), $('current').textContent);
    $('tag').textContent = tagName(current && current.tag);
    const next = slides[index + 1];
    const pos = service.findIndex((item) => item.id === live.id);
    const nextItem = pos >= 0 ? service[pos + 1] : null;
    if (next) {
      $('next-label').textContent = 'Next' + (tagName(next.tag) ? ' · ' + tagName(next.tag) : '');
      $('next-text').textContent = words ? slideText(next) : label(index + 1);
    } else {
      $('next-label').textContent = nextItem ? 'Next item' : 'Next';
      $('next-text').textContent = nextItem ? title(nextItem.title) : (pos >= 0 ? 'End of service' : '—');
    }
    $('after').textContent = nextItem && next ? 'Then: ' + title(nextItem.title) : '';
  }

  clock();
  setInterval(clock, 1000);
  refreshService().then(refresh);
  setInterval(refresh, 400);
  setInterval(refreshService, 5000);
})();
