/*
 * Abundant Life Live: choose OpenLP's projector theme from the toolbar.
 * OpenLP does the work (the same as choosing a theme in its own window): at Global level it changes the global
 * theme, at Service or Song level the service's theme. Songs with their own theme keep it at Song level.
 */
(() => {
  'use strict';
  const app = window.AbundantLife;
  if (!app) return;
  const $ = (id) => document.getElementById(id);
  const LEVEL_TEXT = { global: 'OpenLP: global theme', service: 'OpenLP: service theme', song: 'OpenLP: song level' };
  let data = null;
  let busy = false;

  function render() {
    const button = $('theme-open');
    if (!data) { button.hidden = true; return; }
    button.hidden = false;
    const current = data.themes.find((t) => t.name === data.current) || { name: 'OpenLP default', thumbnail: null };
    $('theme-name').textContent = current.name;
    const thumb = $('theme-thumb');
    if (current.thumbnail) thumb.src = current.thumbnail; else thumb.removeAttribute('src');
    button.title = 'Projector theme: ' + current.name + ' (click to change)';
    $('theme-level').textContent = LEVEL_TEXT[data.level] || '';
    const notes = [];
    if (data.level === 'song') notes.push('Songs that have their own theme keep it; this sets the theme for everything else.');
    if (data.live_item_theme) notes.push('“' + data.live_item + '” uses its own theme (' + data.live_item_theme + ').');
    notes.push('Changes the projector straight away, like choosing it in OpenLP.');
    $('theme-note').textContent = notes.join(' ');
    const grid = $('theme-grid');
    grid.replaceChildren(...data.themes.map((theme) => {
      const card = document.createElement('button');
      card.type = 'button';
      card.className = 'theme-card';
      card.setAttribute('role', 'option');
      card.setAttribute('aria-selected', String(theme.name === data.current));
      card.dataset.theme = theme.name;
      const pic = document.createElement('div');
      pic.className = 'pic';
      if (theme.thumbnail) { const img = document.createElement('img'); img.src = theme.thumbnail; img.alt = ''; pic.append(img); } else pic.textContent = 'No preview';
      const name = document.createElement('span');
      name.textContent = theme.name;
      card.append(pic, name);
      card.addEventListener('click', () => choose(theme.name, card));
      return card;
    }));
  }

  async function load() {
    try { data = await app.api('/api/sunday-prep/themes'); } catch (e) { data = null; }
    render();
    if (!pop.hidden) makePosters();
  }

  async function choose(name, card) {
    if (busy || !data || name === data.current) return;
    busy = true;
    card.classList.add('busy');
    try {
      data = await app.post('/api/sunday-prep/theme', { name });
      render();
      app.toast('Projector theme: ' + name);
    } catch (e) {
      if (e.message !== 'login') app.toast('OpenLP could not change the theme');
      card.classList.remove('busy');
    }
    busy = false;
  }

  const pop = $('themes');
  const button = $('theme-open');
  const close = () => { pop.hidden = true; button.setAttribute('aria-expanded', 'false'); };
  button.addEventListener('click', async (e) => {
    e.stopPropagation();
    if (!pop.hidden) { close(); return; }
    pop.hidden = false;
    const r = button.getBoundingClientRect();
    pop.style.top = (r.bottom + 8) + 'px';
    pop.style.left = Math.max(8, Math.min(window.innerWidth - pop.offsetWidth - 8, r.left)) + 'px';
    button.setAttribute('aria-expanded', 'true');
    load();
  });
  document.addEventListener('click', (e) => { if (!pop.hidden && !pop.contains(e.target)) close(); });
  document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && !pop.hidden) { close(); button.focus(); } });

  // ----- a small picture for video themes that have none (made in OpenLP, or on another computer) ----------------
  const tried = new Set();
  async function makePosters() {
    const missing = ((data && data.themes) || []).find((t) => t.video && !t.poster && !tried.has(t.name));
    if (!missing || !window.AbundantLifeThemeDesigner || app.state.liveId) return;  // not while something is live
    tried.add(missing.name);
    if (await window.AbundantLifeThemeDesigner.posterFor(missing.name)) load();
  }

  load();
  setInterval(() => { if (pop.hidden) load(); }, 30000);
  window.AbundantLifeThemes = { load, close, get data() { return data; } };
})();
