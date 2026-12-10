/*
 * After OpenLP closed unexpectedly mid-service: offer to put the service back, and the slide back on screen.
 * (Sunday Prep keeps a light copy of the open service while OpenLP runs: lib/recovery.py.)
 */
(() => {
  'use strict';
  const $ = (id) => document.getElementById(id);
  const AL = window.AbundantLife;
  if (!AL || !$('recover')) return;

  const clock = (seconds) => new Date(seconds * 1000).toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' });

  function show(offer) {
    const box = $('recover');
    if (!offer) { box.hidden = true; return; }
    const where = offer.live_title ? `“${offer.live_title.replace(/\.[A-Za-z0-9]{2,4}$/, '')}”, slide ${offer.live_slide + 1}` : '';
    $('recover-detail').textContent = `The service (${offer.items} item${offer.items === 1 ? '' : 's'}) was saved at ${clock(offer.saved_at)}`
      + (where ? ` with ${where} on screen.` : '.') + ' Put it back?';
    $('recover-show').hidden = !where;
    box.hidden = false;
  }

  async function check() {
    try { show((await AL.api('/api/sunday-prep/recovery')).offer); } catch (e) { /* older OpenLP or no access */ }
  }

  async function restore(goLive) {
    $('recover').hidden = true;
    try {
      const done = await AL.post('/api/sunday-prep/recovery/restore', { go_live: goLive });
      if (done && done.restored) {
        AL.toast(done.shown ? `Service restored: “${done.shown}” is back on screen` : `Service restored (${done.items} items)`);
        AL.refreshService();
      } else {
        AL.toast('Couldn’t restore the service. Open it from OpenLP’s File → Open.');
      }
    } catch (e) { AL.toast('Couldn’t restore the service. Open it from OpenLP’s File → Open.'); }
  }

  $('recover-show').addEventListener('click', () => restore(true));
  $('recover-only').addEventListener('click', () => restore(false));
  $('recover-no').addEventListener('click', async () => {
    $('recover').hidden = true;
    try { await AL.post('/api/sunday-prep/recovery/dismiss', {}); } catch (e) { /* it's only a reminder */ }
  });
  AL.recovery = { check, show };
  check();
})();
