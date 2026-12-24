/*
 * Settings: the Sunday Prep switches (saved in OpenLP, the same as Tools > Sunday Prep), which screen is the
 * projector, the Claude key (write-only), and options for this computer only (kept in this browser).
 */
(() => {
  'use strict';
  const $ = (id) => document.getElementById(id);
  const AL = window.AbundantLife;
  if (!AL || !$('settings')) return;
  const { el, store } = AL;

  const SWITCHES = [
    ['background_loops', 'Loops keep running in the background', 'Pre-roll and giving loops keep going while you show other slides'],
    ['auto_prepare', 'Prepare services from templates', 'Opening a Morning or Afternoon template fills it from this week’s Sunday folder'],
    ['presenter_keys', 'Presentation clicker and foot pedal', 'Page Up / Page Down from a clicker or pedal move the slides'],
    ['keep_video', 'Keep videos on the projector', 'Videos don’t flash the desktop when they start or end'],
    ['black_between', 'Black between videos', 'The projector shows black, not the theme, between videos'],
    ['chrome_projector', 'Chrome draws the projector', 'Sharper fonts and transitions on the projector (Mac with Google Chrome)'],
    ['stage_notes', 'Speaker notes on the stage screen', 'Notes typed for an item, or kept in a PowerPoint slide, show beside the slide (not during songs)'],
    ['live_at_start', 'Open the Live screen when OpenLP starts', ''],
  ];
  // this computer only (layout.js and app.css read these)
  const LOCAL = [
    ['al-large-text', 'Larger text', 'Bigger words on buttons, lists and labels'],
    ['al-high-contrast', 'High contrast', 'Stronger borders and brighter text'],
    ['al-colour-safe', 'Colour-blind safe colours', 'Live in orange and next in blue, with patterns as well as colour'],
  ];

  async function send(name, value) {
    const headers = { 'Content-Type': 'application/json' };
    if (AL.state.token) headers.Authorization = AL.state.token;
    const r = await fetch('/api/sunday-prep/settings', { method: 'POST', headers, body: JSON.stringify({ name, value }) });
    const data = await r.json().catch(() => ({}));
    if (r.status === 401) throw new Error('Sign in to OpenLP first (reload the page).');
    if (!r.ok) throw new Error(data.error || 'That setting didn’t change.');
    return data.note;
  }
  const say = (text) => { $('st-status').textContent = text || 'Saved.'; };

  function switchRow(id, label, help, checked, onChange) {
    const box = el('input', { type: 'checkbox', id: 'st-' + id });
    box.checked = !!checked;
    box.addEventListener('change', () => onChange(box.checked, box));
    return el('label', { class: 'st-switch', for: 'st-' + id }, box,
      el('span', {}, el('strong', { text: label }), help ? el('span', { class: 'muted', text: help }) : null));
  }

  async function load() {
    $('st-status').textContent = '';
    let data;
    try { data = await AL.api('/api/sunday-prep/settings'); } catch (e) { say('Couldn’t load the settings.'); return; }
    $('st-switches').replaceChildren(...SWITCHES.map(([id, label, help]) => switchRow(id, label, help, data[id], async (on, box) => {
      try { say(await send(id, on)); } catch (e) { box.checked = !on; say(e.message); }
    })));
    $('st-delay').value = data.loop_delay;
    $('st-pin-state').textContent = data.operator_pin
      ? 'PINs are on: other devices need the operator PIN to control' + (data.presenter_pin ? ', or the presenter PIN to move slides.' : '.')
      : 'No PINs: every device on the church Wi-Fi can control ALLive.';
    $('st-claude-state').textContent = data.claude ? 'Claude is switched on.' : 'Claude is switched off (no key yet).';
    $('st-screens').replaceChildren(...(data.screens || []).map((s) => {
      const radio = el('input', { type: 'radio', name: 'st-screen', value: String(s.number) });
      radio.checked = s.projector;
      radio.addEventListener('change', async () => { try { say(await send('screen', s.number)); } catch (e) { say(e.message); } });
      return el('label', { class: 'st-switch' }, radio, el('span', {}, el('strong', { text: s.name }), el('span', { class: 'muted', text: s.size + (s.projector ? ' · projector' : '') })));
    }));
    if (!(data.screens || []).length) $('st-screens').append(el('p', { class: 'muted', text: 'No screens found.' }));
    $('st-local').replaceChildren(...LOCAL.map(([key, label, help]) => switchRow(key, label, help, store.get(key) === '1', (on) => {
      store.set(key, on ? '1' : '0');
      applyLocal();
      say('Saved on this computer.');
    })));
  }

  function applyLocal() {
    const root = document.documentElement;
    LOCAL.forEach(([key]) => root.classList.toggle(key, store.get(key) === '1'));
  }

  $('st-delay').addEventListener('change', async () => { try { say(await send('loop_delay', Number($('st-delay').value))); } catch (e) { say(e.message); } });
  $('st-claude-save').addEventListener('click', async () => {
    const key = $('st-claude').value.trim();
    if (!key) { say('Paste the key first.'); return; }
    try { say(await send('claude_key', key)); $('st-claude').value = ''; load(); } catch (e) { say(e.message); }
  });
  const setPin = async (name, input) => {
    try { say(await send(name, $(input).value.trim())); $(input).value = ''; load(); } catch (e) { say(e.message); }
  };
  $('st-op-save').addEventListener('click', () => setPin('operator_pin', 'st-op-pin'));
  $('st-pr-save').addEventListener('click', () => setPin('presenter_pin', 'st-pr-pin'));
  $('st-pins-off').addEventListener('click', async () => { try { say(await send('operator_pin', '')); load(); } catch (e) { say(e.message); } });
  $('st-claude-off').addEventListener('click', async () => { try { say(await send('claude_key', '')); load(); } catch (e) { say(e.message); } });
  $('settings-open').addEventListener('click', () => { $('settings').hidden = false; load(); });
  $('st-close').addEventListener('click', () => { $('settings').hidden = true; });
  $('settings').addEventListener('keydown', (e) => { if (e.key === 'Escape') { e.stopPropagation(); $('settings').hidden = true; } });
  applyLocal();
  AL.settings = { load, applyLocal };
})();
