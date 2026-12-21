// Preload script (CommonJS: required for sandboxed preloads).
// Expose only what the renderer needs. Never expose ipcRenderer or Node APIs directly.
const { contextBridge } = require('electron');

contextBridge.exposeInMainWorld('kinevium', {
  versions: {
    electron: process.versions.electron,
    chrome: process.versions.chrome,
    node: process.versions.node,
  },
});
