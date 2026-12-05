'use strict';
(async () => {
  const app = window.abundantLifeApp;
  const $ = (id) => document.getElementById(id);
  if (!app) return;
  const now = await app.getSettings();
  $('host').value = now.host;
  $('port').value = now.port;
  $('startOpenLP').checked = !!now.startOpenLP;
  $('openlpPath').value = now.openlpPath || '';
  $('default').textContent = now.defaultOpenLP;
  $('choose').addEventListener('click', async () => {
    const picked = await app.pickOpenLP();
    if (picked) $('openlpPath').value = picked;
  });
  $('cancel').addEventListener('click', () => window.close());
  $('form').addEventListener('submit', async (event) => {
    event.preventDefault();
    await app.saveSettings({ host: $('host').value, port: $('port').value, startOpenLP: $('startOpenLP').checked, openlpPath: $('openlpPath').value });
    window.close();
  });
})();
