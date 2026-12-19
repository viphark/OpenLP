// The few things the app's own pages (waiting screen, settings) may ask the app to do. Pages that come from OpenLP's
// web server get nothing: only the app's own files can change its settings or start OpenLP.
'use strict';

const { contextBridge, ipcRenderer } = require('electron');

if (location.protocol === 'file:') contextBridge.exposeInMainWorld('abundantLifeApp', {
  desktop: true,
  info: () => ipcRenderer.invoke('app:info'),
  retry: () => ipcRenderer.invoke('waiting:retry'),
  startOpenLP: () => ipcRenderer.invoke('waiting:start-openlp'),
  openSettings: () => ipcRenderer.invoke('waiting:settings'),
  onWaiting: (callback) => ipcRenderer.on('waiting', (event, state) => callback(state)),
  getSettings: () => ipcRenderer.invoke('settings:get'),
  saveSettings: (values) => ipcRenderer.invoke('settings:save', values),
  pickOpenLP: () => ipcRenderer.invoke('settings:pick-openlp'),
});
