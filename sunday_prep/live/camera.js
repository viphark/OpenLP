/*
 * A live camera on the projector (lib/camera.py). The Abundant Life Live app's projector window opens the camera; this
 * is the button that chooses it.
 */
(() => {
  'use strict';
  const $ = (id) => document.getElementById(id);
  const AL = window.AbundantLife;
  if (!AL || !$('camera-pop')) return;
  const { el } = AL;
  const { send, errorText } = AL.control;
  let state = { app: false, cameras: [], live: null, error: null };
  let looking = false;
  let failed = '';
  let timer = null;
  const pop = $('camera-pop');
  const button = $('camera-open');

  function say() {
    if (failed) return failed;
    if (state.error) return state.error;
    if (state.live) return state.live.showing ? 'On the projector now.' : 'Opening the camera…';
    if (!state.app) return 'This needs the Abundant Life Live app to draw the projector: in the app, choose Screens → Projector.';
    if (looking) return 'Looking for cameras…';
    return state.cameras.length ? 'Choose a camera. A camera on HDMI needs a small USB capture box.' : 'No camera found. Plug it into the church computer, then look again.';
  }
  let drawn = '';
  function draw() {
    const now = JSON.stringify([state, looking, failed]);
    if (now === drawn) return;
    drawn = now;
    button.classList.toggle('on', !!state.live);
    button.textContent = state.live ? 'Stop camera' : 'Camera';
    $('cam-say').textContent = say();
    $('cam-look').disabled = !state.app || looking;
    $('cam-list').replaceChildren(...(state.app ? state.cameras : []).map((c) => {
      const live = state.live && state.live.id === c.id;
      return el('button', { type: 'button', class: 'chip', 'aria-pressed': String(!!live), text: (live ? 'Stop: ' : 'Show: ') + c.name, onclick: () => change(live ? { off: true } : { id: c.id }) });
    }));
  }
  async function change(body) {
    failed = '';
    try { state = await send('camera', body); } catch (e) {
      failed = errorText(e, 'Couldn’t change the camera.');
      if (pop.hidden) AL.toast(failed);
    }
    draw();
    again(400);
  }
  async function look() {
    looking = true;
    await change({ look: true });
    setTimeout(() => { looking = false; load(); }, 1500);
  }
  function open(show) {
    pop.hidden = !show;
    button.setAttribute('aria-expanded', String(show));
    if (!show) return;
    failed = '';
    load();
    look();
    const r = (button.offsetParent ? button : $('toolbar-more')).getBoundingClientRect();
    pop.style.top = Math.round(r.bottom + 6) + 'px';
    pop.style.left = Math.round(Math.max(8, Math.min(r.left, window.innerWidth - pop.offsetWidth - 8))) + 'px';
  }
  button.addEventListener('click', (e) => {
    e.stopPropagation();
    if (state.live) change({ off: true }); else open(pop.hidden);
  });
  $('cam-look').addEventListener('click', look);
  pop.addEventListener('click', (e) => e.stopPropagation());
  document.addEventListener('click', () => { if (!pop.hidden) open(false); });
  document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && !pop.hidden) open(false); });

  function again(ms) { clearTimeout(timer); timer = setTimeout(load, ms); }
  async function load() {
    const was = state.live;
    try { state = await AL.api('/api/sunday-prep/camera'); } catch (e) { /* OpenLP is away: the top right says so */ }
    if (was && !state.live && state.error && pop.hidden) AL.toast(state.error);
    draw();
    again(state.live || !pop.hidden ? 1000 : 5000);
  }
  load();
})();
