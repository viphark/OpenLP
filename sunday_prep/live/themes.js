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
    if (!data || !data.themes.length) { button.hidden = true; return; }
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

  // ----- editing a theme (or a new one copied from it) --------------------------------------------------------
  const F = { font: 'te-font', size: 'te-size', color: 'te-color', line_spacing: 'te-line', bold: 'te-bold', italics: 'te-italics',
    align: 'te-align', valign: 'te-valign', outline: 'te-outline', outline_color: 'te-outline-color', outline_size: 'te-outline-size',
    shadow: 'te-shadow', shadow_color: 'te-shadow-color', shadow_size: 'te-shadow-size', background: 'te-bg', background_color: 'te-bg-color',
    gradient_start: 'te-g1', gradient_end: 'te-g2', footer_size: 'te-footer-size', footer_color: 'te-footer-color' };
  const editing = { name: null, copy: false };
  const read = () => {
    const out = {};
    Object.entries(F).forEach(([k, id]) => { const n = $(id); out[k] = n.type === 'checkbox' ? n.checked : n.value; });
    return out;
  };
  function preview() {
    const v = read();
    const box = $('te-preview');
    const sample = $('te-sample');
    box.style.background = v.background === 'gradient' ? 'linear-gradient(' + v.gradient_start + ', ' + v.gradient_end + ')'
      : v.background === 'transparent' ? 'repeating-conic-gradient(#444 0 25%, #333 0 50%) 0 0 / 16px 16px' : v.background === 'image' ? '#222' : v.background_color;
    box.style.alignItems = ['flex-start', 'center', 'flex-end'][Number(v.valign)] || 'center';
    sample.style.textAlign = ['left', 'right', 'center', 'justify'][Number(v.align)] || 'center';
    sample.style.fontFamily = '"' + v.font + '", sans-serif';
    sample.style.fontSize = Math.max(6, Number(v.size) * 0.42) + 'px';  // the preview is about 42% of a 1080p screen
    sample.style.color = v.color;
    sample.style.fontWeight = v.bold ? '700' : '400';
    sample.style.fontStyle = v.italics ? 'italic' : 'normal';
    sample.style.lineHeight = (1.2 + Number(v.line_spacing) / 100) + '';
    const o = Number(v.outline_size) * 0.42;
    sample.style.webkitTextStroke = v.outline ? o + 'px ' + v.outline_color : '0';
    const s = Number(v.shadow_size) * 0.42;
    sample.style.textShadow = v.shadow ? s + 'px ' + s + 'px 0 ' + v.shadow_color : 'none';
  }
  async function openEditor(copy) {
    if (!data || !data.current) return;
    close();
    editing.name = data.current;
    editing.copy = copy;
    $('te-title').textContent = copy ? 'New theme from “' + data.current + '”' : 'Edit theme “' + data.current + '”';
    $('te-newname-row').hidden = !copy;
    $('te-newname').value = copy ? data.current + ' (copy)' : '';
    $('te-status').textContent = 'Loading…';
    $('theme-editor').hidden = false;
    let theme;
    try { theme = await app.api('/api/sunday-prep/theme-edit/' + encodeURIComponent(data.current)); } catch (e) { $('te-status').textContent = 'Couldn’t load the theme.'; return; }
    Object.entries(F).forEach(([k, id]) => {
      const n = $(id);
      if (n.type === 'checkbox') n.checked = !!theme[k];
      else if (n.type === 'color') n.value = /^#[0-9a-f]{6}$/i.test(theme[k] || '') ? theme[k] : '#000000';
      else n.value = theme[k] == null ? '' : String(theme[k]);
    });
    $('te-status').textContent = editing.copy ? '' : 'Changes show on the projector as soon as you save, if this theme is in use.';
    preview();
  }
  async function saveTheme() {
    $('te-status').textContent = 'Saving… (OpenLP draws the new preview)';
    try {
      const body = { name: editing.name, fields: read() };
      if (editing.copy) body.new_name = $('te-newname').value;
      const r = await fetch('/api/sunday-prep/theme-edit', { method: 'POST', headers: Object.assign({ 'Content-Type': 'application/json' }, app.state.token ? { Authorization: app.state.token } : {}), body: JSON.stringify(body) });
      const done = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(done.error || 'Couldn’t save the theme.');
      app.toast('Saved theme “' + done.saved + '”');
      $('theme-editor').hidden = true;
      load();
    } catch (e) { $('te-status').textContent = e.message; }
  }
  Object.values(F).forEach((id) => { $(id).addEventListener('input', preview); $(id).addEventListener('change', preview); });
  $('theme-edit').addEventListener('click', (e) => { e.stopPropagation(); openEditor(false); });
  $('theme-copy').addEventListener('click', (e) => { e.stopPropagation(); openEditor(true); });
  $('te-save').addEventListener('click', saveTheme);
  $('te-close').addEventListener('click', () => { $('theme-editor').hidden = true; });
  $('theme-editor').addEventListener('keydown', (e) => { if (e.key === 'Escape') { e.stopPropagation(); $('theme-editor').hidden = true; } });

  load();
  setInterval(() => { if (pop.hidden) load(); }, 30000);
  window.AbundantLifeThemes = { load, openEditor };
})();
