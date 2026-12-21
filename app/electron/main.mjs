// Electron main process.
// Security baseline (design §9.4, §12, D70): context isolation, no Node in the renderer,
// sandboxed renderer, strict CSP headers, no new windows, no navigation away from the app,
// and per-launch core auth token kept strictly inside main process memory.
import { app, BrowserWindow, dialog, ipcMain, safeStorage, session, shell } from 'electron';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { isTrustedSender, registerCredentialIpc } from './credential-ipc.mjs';
import { FALLBACK_WARNING_TEXT, createCredentialStore } from './credentials.mjs';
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

async function confirmFallbackConsent() {
  // D71: explicit, informed consent gathered by the main process; never by the renderer.
  const options = {
    type: 'warning',
    title: 'KINEVIUM',
    message: 'Store credentials in a local fallback file?',
    detail: FALLBACK_WARNING_TEXT,
    buttons: ['Cancel', 'I understand, enable fallback file'],
    defaultId: 0,
    cancelId: 0,
    noLink: true,
  };
  const result =
    mainWindow && !mainWindow.isDestroyed()
      ? await dialog.showMessageBox(mainWindow, options)
      : await dialog.showMessageBox(options);
  return result.response === 1;
}

function createStoreOrNull() {
  try {
    return createCredentialStore({ safeStorage, logger: console });
  } catch (err) {
    console.warn('credential_store_unavailable', { code: err?.code ?? 'unknown' });
    return null;
  }
}

function registerIpcHandlers() {
  registerCredentialIpc({
    ipcMain,
    store: createStoreOrNull(),
    isTrusted: (event) =>
      isTrustedSender(event, {
        getMainWebContents: () =>
          mainWindow && !mainWindow.isDestroyed() ? mainWindow.webContents : null,
        devServerUrl,
      }),
    confirmFallback: confirmFallbackConsent,
  });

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
  // KINEVIUM_NO_AUTOSTART_CORE=1 leaves the app in its genuine `offline` state (no core
  // session) until the user clicks "Open offline demo". Used by the first-demo walkthrough
  // (docs/demo/first-demo.md) and its e2e test; unset in normal use.
  if (process.env.KINEVIUM_NO_AUTOSTART_CORE !== '1') {
    void coreManager.openOfflineDemo();
  }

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
