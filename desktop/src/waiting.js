'use strict';
(() => {
  const app = window.abundantLifeApp;
  const $ = (id) => document.getElementById(id);
  if (!app) return;
  app.info().then((info) => { $('address').textContent = info.address; });
  app.onWaiting((state) => {
    $('address').textContent = state.address;
    $('start').hidden = !state.canStart;
    $('get-openlp').hidden = !!state.canStart;
    if (!state.canStart) $('message').textContent = 'OpenLP isn’t on this computer yet. Install OpenLP (free), open it once, then this app sets everything else up.';
    if (state.startedOpenLP) {
      $('start').textContent = 'Starting OpenLP…';
      $('start').disabled = true;
      $('message').textContent = 'OpenLP is starting. This screen carries on by itself as soon as it is ready.';
    }
  });
  $('start').addEventListener('click', () => app.startOpenLP());
  $('retry').addEventListener('click', () => app.retry());
  $('settings').addEventListener('click', () => app.openSettings());
  app.retry();
})();
