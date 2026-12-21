// Electron main process.
// Security baseline (design §9.4, §12, D70): context isolation, no Node in the renderer,
// sandboxed renderer, strict CSP headers, no new windows, no navigation away from the app,
// and per-launch core auth token kept strictly inside main process memory.
import { app, BrowserWindow, ipcMain, session, shell } from 'electron';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { CoreManager } from './core-manager.mjs';

const here = path.dirname(fileURLToPath(import.meta.url));
const devServerUrl = process.env.VITE_DEV_SERVER_URL;
const coreManager = new CoreManager({ mode: 'offline' });

/** @type {BrowserWindow | null} */
let mainWindow = null;

function buildCspHeader() {
  const connectSrc = devServerUrl ? "connect-src 'self' ws://127.0.0.1:*" : "connect-src 'self'";
  return [
    "default-src 'self'",
    "script-src 'self'",
    "style-src 'self' 'unsafe-inline'",
    "img-src 'self' data:",
    connectSrc,
    "base-uri 'none'",
    "form-action 'none'",
    "object-src 'none'",
    "frame-ancestors 'none'",
  ].join('; ');
}

function installCspHeaders() {
  const csp = buildCspHeader();
  session.defaultSession.webRequest.onHeadersReceived((details, callback) => {
    const responseHeaders = { ...(details.responseHeaders ?? {}) };
    responseHeaders['Content-Security-Policy'] = [csp];
    callback({ responseHeaders });
  });
}

function registerIpcHandlers() {
  ipcMain.handle('core:get-status', () => coreManager.getStatus());
  ipcMain.handle('core:reconnect', () => coreManager.reconnect());
  ipcMain.handle('core:open-offline-demo', () => coreManager.openOfflineDemo());
  ipcMain.handle('core:request-snapshot', () => coreManager.requestSnapshot());

  coreManager.on('status', (status) => {
    if (mainWindow && !mainWindow.isDestroyed()) {
      mainWindow.webContents.send('core:status', status);
    }
  });
  coreManager.on('protocol-message', (msg) => {
    if (mainWindow && !mainWindow.isDestroyed()) {
      mainWindow.webContents.send('core:message', msg);
    }
  });
}

function createWindow() {
  const win = new BrowserWindow({
    width: 1400,
    height: 900,
    minWidth: 1024,
    minHeight: 640,
    title: 'KINEVIUM',
    backgroundColor: '#111821',
    webPreferences: {
      preload: path.join(here, 'preload.cjs'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      webSecurity: true,
    },
  });
  mainWindow = win;
  win.on('closed', () => {
    if (mainWindow === win) {
      mainWindow = null;
    }
  });

  // Never open new Electron windows; send http(s) links to the system browser.
  win.webContents.setWindowOpenHandler(({ url }) => {
    if (url.startsWith('https://') || url.startsWith('http://')) {
      shell.openExternal(url);
    }
    return { action: 'deny' };
  });

  // Block navigation away from the app's own content.
  win.webContents.on('will-navigate', (event, url) => {
    const allowed = devServerUrl ? url.startsWith(devServerUrl) : url.startsWith('file://');
    if (!allowed) event.preventDefault();
  });

  if (devServerUrl) {
    win.loadURL(devServerUrl);
  } else {
    win.loadFile(path.join(here, '..', 'dist', 'index.html'));
  }
}

app.whenReady().then(() => {
  installCspHeaders();
  registerIpcHandlers();
  createWindow();
  void coreManager.openOfflineDemo();

  app.on('activate', () => {
    if (BrowserWindow.getAllWindows().length === 0) createWindow();
  });
});

app.on('before-quit', () => {
  void coreManager.stop();
});

app.on('window-all-closed', () => {
  app.quit();
});
