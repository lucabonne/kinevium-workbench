// Electron main process.
// Security baseline (design §9.4, §12, D70): context isolation, no Node in the renderer,
// sandboxed renderer, strict CSP headers, no new windows, no navigation away from the app,
// and per-launch core auth token kept strictly inside main process memory.
import { app, BrowserWindow, dialog, ipcMain, safeStorage, session, shell } from 'electron';
import path from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { isAppUrl, isTrustedSender, registerCredentialIpc } from './credential-ipc.mjs';
import { FALLBACK_WARNING_TEXT, createCredentialStore } from './credentials.mjs';
import { CoreManager } from './core-manager.mjs';
import { relaunchOptions } from './relaunch.mjs';

const here = path.dirname(fileURLToPath(import.meta.url));
// Development only: a packaged app must never load its page from an environment variable.
const devServerUrl = app.isPackaged ? undefined : process.env.VITE_DEV_SERVER_URL;
const indexHtml = path.join(here, '..', 'dist', 'index.html');
const appUrl = pathToFileURL(indexHtml).href;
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

function denyAllPermissions() {
  // Electron grants web permissions (camera, notifications, USB, ...) unless told otherwise.
  // The app needs none of them.
  session.defaultSession.setPermissionRequestHandler((_wc, _permission, callback) => callback(false));
  session.defaultSession.setPermissionCheckHandler(() => false);
  session.defaultSession.setDevicePermissionHandler(() => false);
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

async function offerRestartForKeyring() {
  // Chromium caches a failed keyring lookup until the process ends (see credential-ipc.mjs).
  const options = {
    type: 'question',
    title: 'KINEVIUM',
    message: 'The keyring is still locked or unavailable for this session',
    detail:
      'KINEVIUM can only read the keyring when it starts. Unlock the keyring in your desktop ' +
      'first, then restart KINEVIUM. Credentials kept for this session only are lost on restart.',
    buttons: ['Not now', 'Restart KINEVIUM'],
    defaultId: 0,
    cancelId: 0,
    noLink: true,
  };
  const result =
    mainWindow && !mainWindow.isDestroyed()
      ? await dialog.showMessageBox(mainWindow, options)
      : await dialog.showMessageBox(options);
  if (result.response === 1) {
    app.relaunch(relaunchOptions(process));
    app.quit();
  }
}

function createStoreOrNull() {
  try {
    return createCredentialStore({ safeStorage, logger: console });
  } catch (err) {
    console.warn('credential_store_unavailable', { code: err?.code ?? 'unknown' });
    return null;
  }
}

function isTrusted(event) {
  return isTrustedSender(event, {
    getMainWebContents: () =>
      mainWindow && !mainWindow.isDestroyed() ? mainWindow.webContents : null,
    appUrl,
    devServerUrl,
  });
}

/** Wrap a core handler so that only the app's own main frame can call it. */
function trustedOnly(handler) {
  return (event) => {
    if (!isTrusted(event)) {
      throw new Error('untrusted_sender');
    }
    return handler();
  };
}

function registerIpcHandlers() {
  registerCredentialIpc({
    ipcMain,
    store: createStoreOrNull(),
    isTrusted,
    confirmFallback: confirmFallbackConsent,
    offerRestart: offerRestartForKeyring,
  });

  ipcMain.handle('core:get-status', trustedOnly(() => coreManager.getStatus()));
  ipcMain.handle('core:reconnect', trustedOnly(() => coreManager.reconnect()));
  ipcMain.handle('core:open-offline-demo', trustedOnly(() => coreManager.openOfflineDemo()));
  ipcMain.handle('core:request-snapshot', trustedOnly(() => coreManager.requestSnapshot()));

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
    if (!isAppUrl(url, { appUrl, devServerUrl })) event.preventDefault();
  });

  if (devServerUrl) {
    win.loadURL(devServerUrl);
  } else {
    win.loadFile(indexHtml);
  }
}

// Two copies would overwrite each other's credential files, so a second one only shows the first.
const isFirstInstance = app.requestSingleInstanceLock();
if (!isFirstInstance) {
  app.quit();
}
app.on('second-instance', () => {
  if (mainWindow && !mainWindow.isDestroyed()) {
    if (mainWindow.isMinimized()) mainWindow.restore();
    mainWindow.focus();
  }
});

void app.whenReady().then(() => {
  if (!isFirstInstance) return;
  // Chromium's spell checker downloads dictionaries from Google. Turning it off does not stop the
  // download already queued for the default language; an empty language list does.
  session.defaultSession.setSpellCheckerLanguages([]);
  session.defaultSession.setSpellCheckerEnabled(false);
  installCspHeaders();
  denyAllPermissions();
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
