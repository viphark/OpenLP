'use strict';
(() => {
  const app = window.abundantLifeApp;
  const $ = (id) => document.getElementById(id);
  if (!app) return;
  app.info().then((info) => { $('address').textContent = info.address; });
  app.onWaiting((state) => {
    $('address').textContent = state.address;
    $('start').hidden = !state.canStart;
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
