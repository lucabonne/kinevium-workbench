// Preload script (CommonJS: required for sandboxed preloads).
// Expose only what the renderer needs. Never expose ipcRenderer, tokens, or Node APIs directly.
const { contextBridge, ipcRenderer } = require('electron');

function subscribe(channel, callback) {
  if (typeof callback !== 'function') {
    return () => {};
  }
  const listener = (_event, payload) => {
    callback(payload);
  };
  ipcRenderer.on(channel, listener);
  return () => {
    ipcRenderer.removeListener(channel, listener);
  };
}

contextBridge.exposeInMainWorld('kinevium', {
  versions: {
    electron: process.versions.electron,
    chrome: process.versions.chrome,
    node: process.versions.node,
  },
  getCoreStatus: () => ipcRenderer.invoke('core:get-status'),
  reconnectCore: () => ipcRenderer.invoke('core:reconnect'),
  openOfflineDemo: () => ipcRenderer.invoke('core:open-offline-demo'),
  requestSnapshot: () => ipcRenderer.invoke('core:request-snapshot'),
  onCoreStatus: (callback) => subscribe('core:status', callback),
  onCoreMessage: (callback) => subscribe('core:message', callback),
});
