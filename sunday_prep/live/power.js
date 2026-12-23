/*
 * Turning networked projectors on and off (PJLink): a line under the projector preview once one is set up, and the
 * list in Settings. OpenLP's computer talks to the projector; this page only asks it to.
 */
(() => {
  'use strict';
  const $ = (id) => document.getElementById(id);
  const AL = window.AbundantLife;
  if (!AL || !$('pj-row')) return;
  const { el } = AL;
  const { send, errorText } = AL.control;
  const WORDS = { on: 'On', off: 'Off', warming: 'Warming up…', cooling: 'Cooling down…', asking: 'Asking…', unknown: 'Not answering' };
  let projectors = [];
  let busy = null;     // the projector a button was just pressed for
  let confirm = null;  // "Turn off" pressed once: { id, until }
  let timer = null;

  function stateText(p, settings) {
    const parts = [(settings && p.error) || (p.error ? WORDS.unknown : WORDS[p.power]) || p.power];
    if (p.faults.length) parts.push('check: ' + p.faults.join(', '));
    return parts.join(' · ');
  }
  function button(p) {
    const on = p.power === 'on' || p.power === 'warming';
    const sure = confirm && confirm.id === p.id && confirm.until > Date.now();
    const b = el('button', { type: 'button', class: 'chip small', text: on ? (sure ? 'Turn off?' : 'Turn off') : 'Turn on', 'aria-label': (on ? 'Turn off ' : 'Turn on ') + p.name });
    b.disabled = busy === p.id || p.power === 'warming' || p.power === 'cooling' || p.power === 'asking';
    b.addEventListener('click', () => {
      if (on && !sure) {  // a projector takes minutes to come back: never on one stray click
        confirm = { id: p.id, until: Date.now() + 4000 };
        draw();
        setTimeout(draw, 4100);
        return;
      }
      confirm = null;
      flip(p, !on);
    });
    return b;
  }
  function line(p, settings) {
    const text = el('span', { class: 'pj-text' }, el('strong', { text: p.name }), document.createTextNode(' ' + stateText(p, settings)
      + (settings && p.lamp_hours != null ? ' · lamp ' + p.lamp_hours + ' hours' : '') + (settings ? ' · ' + p.host : '')));
    const row = el('div', { class: 'pj-item' + (p.error || p.faults.length ? ' bad' : '') }, el('span', { class: 'pj-dot ' + p.power, 'aria-hidden': 'true' }), text, button(p));
    if (settings) {
      if (p.from_openlp) row.append(el('span', { class: 'muted', text: 'set up in OpenLP' }));
      else row.append(el('button', { type: 'button', class: 'link-btn small', text: 'Remove', 'aria-label': 'Remove ' + p.name, onclick: () => change('projector-power/remove', { id: p.id }, p.name + ' is out of the list.') }));
    }
    return row;
  }
  let drawn = '';
  function draw() {
    const now = JSON.stringify([projectors, busy, confirm && confirm.until > Date.now() && confirm.id]);
    if (now === drawn) return;  // keeps the keyboard's place on the buttons
    drawn = now;
    $('pj-row').hidden = !projectors.length;
    $('pj-row').replaceChildren(...projectors.map((p) => line(p, false)));
    $('pj-list').replaceChildren(...projectors.map((p) => line(p, true)));
  }
  function take(data) { projectors = data.projectors || []; draw(); }

  async function flip(p, on) {
    busy = p.id;
    draw();
    try {
      take(await send('projector-power', { id: p.id, on }));
      AL.toast(on ? p.name + ' is turning on. It takes about a minute.' : p.name + ' is turning off. Leave its mains power on while it cools.');
    } catch (e) { AL.toast(errorText(e, 'The projector didn’t answer.')); }
    busy = null;
    draw();
    again(3500);
  }
  async function change(path, body, done) {
    $('pj-say').textContent = 'Asking the projector…';
    $('pj-add').disabled = true;
    try {
      take(await send(path, body));
      $('pj-say').textContent = done;
      return true;
    } catch (e) { $('pj-say').textContent = errorText(e, 'The projector didn’t answer.'); return false; } finally { $('pj-add').disabled = false; again(1000); }
  }
  $('pj-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    const name = $('pj-name').value.trim() || 'Projector';
    if (await change('projector-power/add', { name, host: $('pj-host').value.trim(), password: $('pj-password').value }, name + ' answered. Its button is under the projector preview.')) $('pj-form').reset();
  });

  function again(ms) { clearTimeout(timer); timer = setTimeout(load, ms); }
  async function load() {
    try { take(await AL.api('/api/sunday-prep/projector-power')); } catch (e) { /* OpenLP is away: the top right says so */ }
    const soon = projectors.some((p) => ['warming', 'cooling', 'asking'].includes(p.power));
    again(soon ? 3000 : projectors.length || !$('settings').hidden ? 15000 : 60000);
  }
  $('settings-open').addEventListener('click', () => { $('pj-say').textContent = ''; load(); });
  load();
})();
