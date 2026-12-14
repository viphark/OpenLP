/*
 * Abundant Life Live: per-computer layout (theme, column widths, which panels show).
 * Loaded in <head> so the theme is set before the page draws (no white/black flash), then wires up the
 * Layout menu and the drag edges once the page is there. Everything is kept in this browser's localStorage.
 */
(() => {
  'use strict';
  // Roles: every request from this page carries the PIN typed on this device (if any); see a11y.js
  if (window.fetch && !window.fetch.alPin) {
    const original = window.fetch.bind(window);
    const withPin = (input, init) => {
      let pin = '';
      try { pin = localStorage.getItem('al-pin') || ''; } catch (e) { pin = ''; }
      const url = typeof input === 'string' ? input : (input && input.url) || '';
      if (pin && (url.startsWith('/') || url.startsWith(location.origin))) {
        init = Object.assign({}, init);
        const headers = new Headers(init.headers || (typeof input !== 'string' && input.headers) || {});
        headers.set('X-AL-Pin', pin);
        init.headers = headers;
      }
      return original(input, init);
    };
    withPin.alPin = true;
    window.fetch = withPin;
  }
  const KEY = 'al-layout';
  const DEFAULTS = { theme: 'dark', lw: 290, rw: 320, flow: 59, hide: [], simple: false };
  const RIGHT = ['outputs', 'ready', 'timers', 'claude'];
  // Simple mode: the service flow, the live screen and big buttons; everything else out of the way
  const SIMPLE_HIDES = ['library', 'preroll', 'strip', 'outputs', 'ready', 'timers', 'claude'];
  const LIMITS = { lw: [200, 520], rw: [220, 560], flow: [25, 85] };

  function load() {
    try { return Object.assign({}, DEFAULTS, JSON.parse(localStorage.getItem(KEY) || '{}')); } catch (e) { return Object.assign({}, DEFAULTS); }
  }
  function save() { try { localStorage.setItem(KEY, JSON.stringify(prefs)); } catch (e) { /* private window */ } }
  const clamp = (value, [low, high]) => Math.min(high, Math.max(low, Math.round(value)));
  const prefs = load();
  const dark = window.matchMedia ? window.matchMedia('(prefers-color-scheme: dark)') : null;

  function applyTheme() {
    const theme = prefs.theme === 'auto' ? (dark && !dark.matches ? 'light' : 'dark') : prefs.theme;
    document.documentElement.dataset.theme = theme === 'light' ? 'light' : 'dark';
  }
  applyTheme();
  if (dark && dark.addEventListener) dark.addEventListener('change', applyTheme);

  function apply() {
    applyTheme();
    const root = document.documentElement.style;
    root.setProperty('--lw', clamp(prefs.lw, LIMITS.lw) + 'px');
    root.setProperty('--rw', clamp(prefs.rw, LIMITS.rw) + 'px');
    root.setProperty('--flow-h', clamp(prefs.flow, LIMITS.flow) + '%');
    const app = document.getElementById('app');
    if (!app) return;
    const hide = prefs.simple ? [...new Set(prefs.hide.concat(SIMPLE_HIDES))] : prefs.hide;
    for (const cls of [...app.classList]) if (cls.startsWith('hide-')) app.classList.remove(cls);
    for (const name of hide) app.classList.add('hide-' + name);
    app.classList.toggle('no-right', RIGHT.every((name) => hide.includes(name)));
    app.classList.toggle('simple', !!prefs.simple);
    const simpleBox = document.getElementById('simple-mode');
    if (simpleBox) simpleBox.checked = !!prefs.simple;
    document.querySelectorAll('[data-theme-choice]').forEach((b) => b.setAttribute('aria-checked', String(b.dataset.themeChoice === prefs.theme)));
    document.querySelectorAll('[data-panel]').forEach((box) => { box.checked = !prefs.hide.includes(box.dataset.panel); });
  }

  function drag(gutter) {
    const kind = gutter.dataset.drag;
    gutter.addEventListener('pointerdown', (e) => {
      if (e.button !== 0) return;
      e.preventDefault();
      gutter.setPointerCapture(e.pointerId);
      gutter.classList.add('dragging');
      document.body.classList.add('resizing', kind === 'flow' ? 'row' : 'col');
      const app = document.getElementById('app').getBoundingClientRect();
      const left = document.querySelector('.left').getBoundingClientRect();
      const move = (ev) => {
        if (kind === 'left') prefs.lw = clamp(ev.clientX - app.left - 12 - 6, LIMITS.lw);
        else if (kind === 'right') prefs.rw = clamp(app.right - 12 - ev.clientX - 6, LIMITS.rw);
        else prefs.flow = clamp((ev.clientY - left.top - 6) / left.height * 100, LIMITS.flow);
        apply();
      };
      const up = () => {
        gutter.removeEventListener('pointermove', move);
        gutter.removeEventListener('pointerup', up);
        gutter.removeEventListener('pointercancel', up);
        gutter.classList.remove('dragging');
        document.body.classList.remove('resizing', 'row', 'col');
        save();
      };
      gutter.addEventListener('pointermove', move);
      gutter.addEventListener('pointerup', up);
      gutter.addEventListener('pointercancel', up);
    });
    gutter.addEventListener('dblclick', () => {
      const field = kind === 'left' ? 'lw' : kind === 'right' ? 'rw' : 'flow';
      prefs[field] = DEFAULTS[field];
      apply(); save();
    });
  }

  function menu() {
    const pop = document.getElementById('layout');
    const button = document.getElementById('layout-open');
    const close = () => { pop.hidden = true; button.setAttribute('aria-expanded', 'false'); };
    button.addEventListener('click', (e) => {
      e.stopPropagation();
      if (!pop.hidden) { close(); return; }
      const r = button.getBoundingClientRect();
      pop.hidden = false;
      pop.style.top = (r.bottom + 8) + 'px';
      pop.style.left = Math.max(8, Math.min(window.innerWidth - pop.offsetWidth - 8, r.left)) + "px";
      button.setAttribute('aria-expanded', 'true');
    });
    document.addEventListener('click', (e) => { if (!pop.hidden && !pop.contains(e.target)) close(); });
    document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && !pop.hidden) { close(); button.focus(); } });
    pop.querySelectorAll('[data-theme-choice]').forEach((b) => b.addEventListener('click', () => {
      prefs.theme = b.dataset.themeChoice; apply(); save();
    }));
    pop.querySelectorAll('[data-panel]').forEach((box) => box.addEventListener('change', () => {
      const name = box.dataset.panel;
      prefs.hide = prefs.hide.filter((n) => n !== name);
      if (!box.checked) prefs.hide.push(name);
      apply(); save();
    }));
    document.getElementById('simple-mode').addEventListener('change', (e) => { prefs.simple = e.target.checked; apply(); save(); });
    document.getElementById('simple-exit').addEventListener('click', () => { prefs.simple = false; apply(); save(); });
    document.getElementById('layout-reset').addEventListener('click', () => {
      Object.assign(prefs, DEFAULTS, { hide: [] }); apply(); save();
    });
  }

  document.addEventListener('DOMContentLoaded', () => {
    apply();
    document.querySelectorAll('.gutter[data-drag]').forEach(drag);
    menu();
  });
  window.AbundantLifeLayout = { prefs, apply };
})();
