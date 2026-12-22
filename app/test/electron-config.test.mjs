// Static evidence for the Electron isolation / IPC review (Phase 0 security checklist, design §9.4/§12).
// Any change to webPreferences, navigation guards, CSP or the preload bridge MUST update this test.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';
import vm from 'node:vm';
import { fileURLToPath } from 'node:url';

const APP_ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const read = (rel) => fs.readFileSync(path.join(APP_ROOT, rel), 'utf8');

const mainSrc = read('electron/main.mjs');
const preloadSrc = read('electron/preload.cjs');
const indexHtml = read('index.html');

function parseCsp(csp) {
  const directives = new Map();
  for (const part of csp.split(';')) {
    const [name, ...values] = part.trim().split(/\s+/);
    if (name) directives.set(name, values);
  }
  return directives;
}

function assertStrictCsp(directives, { allowDevWs, full = false }) {
  for (const [name, values] of directives) {
    assert.equal(values.includes("'unsafe-eval'"), false, `${name} must not allow unsafe-eval`);
    assert.equal(values.includes("'wasm-unsafe-eval'"), false, `${name} must not allow wasm eval`);
    assert.equal(values.includes('*'), false, `${name} must not be a bare wildcard`);
  }
  assert.deepEqual(directives.get('script-src'), ["'self'"]);
  assert.deepEqual(directives.get('default-src'), ["'self'"]);
  if (full) {
    assert.deepEqual(directives.get('object-src'), ["'none'"]);
    assert.deepEqual(directives.get('base-uri'), ["'none'"]);
  }
  const connect = directives.get('connect-src') ?? [];
  const allowed = new Set(["'self'", ...(allowDevWs ? ['ws://127.0.0.1:*'] : [])]);
  for (const source of connect) {
    assert.ok(allowed.has(source), `connect-src may only reach self/loopback, found ${source}`);
  }
  assert.ok(connect.includes("'self'"));
}

test('BrowserWindow webPreferences enforce isolation and sandboxing', () => {
  const match = mainSrc.match(/webPreferences:\s*\{([^}]*)\}/);
  assert.ok(match, 'webPreferences block present');
  const block = match[1];
  assert.match(block, /contextIsolation:\s*true/);
  assert.match(block, /nodeIntegration:\s*false/);
  assert.match(block, /sandbox:\s*true/);
  assert.match(block, /webSecurity:\s*true/);
  assert.match(block, /preload:\s*path\.join\(here,\s*'preload\.cjs'\)/);
  for (const forbidden of [
    'nodeIntegrationInWorker',
    'nodeIntegrationInSubFrames',
    'allowRunningInsecureContent',
    'enableRemoteModule',
    'webviewTag',
    'experimentalFeatures',
  ]) {
    assert.equal(block.includes(forbidden), false, `${forbidden} must not be set`);
  }
  assert.equal(/nodeIntegration:\s*true|contextIsolation:\s*false|sandbox:\s*false/.test(mainSrc), false);
});

test('window-open and navigation guards deny everything but system-browser http(s)', () => {
  assert.match(mainSrc, /setWindowOpenHandler\(/);
  const handler = mainSrc.slice(mainSrc.indexOf('setWindowOpenHandler('));
  const handlerBody = handler.slice(0, handler.indexOf('});') + 3);
  assert.match(handlerBody, /return\s*\{\s*action:\s*'deny'\s*\}/);
  assert.equal(/action:\s*'allow'/.test(mainSrc), false);
  const opens = handlerBody.match(/shell\.openExternal/g) ?? [];
  assert.equal(opens.length, 1);
  assert.match(handlerBody, /startsWith\('https:\/\/'\)\s*\|\|\s*url\.startsWith\('http:\/\/'\)/);

  assert.match(mainSrc, /on\('will-navigate',\s*\(event,\s*url\)/);
  assert.match(mainSrc, /event\.preventDefault\(\)/);
  assert.match(mainSrc, /if \(!isAppUrl\(url, \{ appUrl, devServerUrl \}\)\) event\.preventDefault\(\)/);
});

test('a packaged app ignores VITE_DEV_SERVER_URL', () => {
  assert.equal((mainSrc.match(/VITE_DEV_SERVER_URL/g) ?? []).length, 1);
  assert.match(mainSrc, /app\.isPackaged \? undefined : process\.env\.VITE_DEV_SERVER_URL/);
});

test('CSP in index.html is strict and limited to loopback', () => {
  const meta = indexHtml.match(/http-equiv="Content-Security-Policy"\s+content="([^"]+)"/);
  assert.ok(meta, 'CSP meta tag present');
  assertStrictCsp(parseCsp(meta[1]), { allowDevWs: true });
});

test('CSP response header built by the main process is strict and limited to loopback', () => {
  const fn = mainSrc.slice(mainSrc.indexOf('function buildCspHeader'));
  const body = fn.slice(0, fn.indexOf('\n}\n'));
  assert.equal(body.includes('unsafe-eval'), false);
  const literals = [...body.matchAll(/"((?:default|script|style|img|connect|base|form|object|frame)[^"]*)"/g)];
  const prodCsp = literals.map((m) => m[1]).filter((v) => !v.includes('ws://')).join('; ');
  const directives = parseCsp(prodCsp);
  assertStrictCsp(directives, { allowDevWs: true, full: true });
  assert.ok(directives.has('frame-ancestors'));
  assert.match(body, /connect-src 'self' ws:\/\/127\.0\.0\.1:\*/);
  assert.match(mainSrc, /onHeadersReceived/);
});

/** Execute the sandboxed preload against a fake electron and return what it exposes. */
function runPreload() {
  const exposed = {};
  const ipcCalls = [];
  const fakeElectron = {
    contextBridge: { exposeInMainWorld: (name, api) => (exposed[name] = api) },
    ipcRenderer: {
      invoke: (...args) => {
        ipcCalls.push(args);
        return Promise.resolve(undefined);
      },
      on: () => {},
      removeListener: () => {},
    },
  };
  const sandbox = {
    require: (id) => {
      assert.equal(id, 'electron', 'preload may only require electron');
      return fakeElectron;
    },
    process: { versions: { electron: '0', chrome: '0', node: '0' } },
  };
  vm.runInNewContext(preloadSrc, sandbox);
  return { exposed, ipcCalls };
}

test('preload exposes exactly the reviewed bridge API and nothing raw', () => {
  const { exposed, ipcCalls } = runPreload();
  assert.deepEqual(Object.keys(exposed), ['kinevium'], 'single namespace on window');
  const api = exposed.kinevium;
  assert.deepEqual(Object.keys(api).sort(), [
    'credentials',
    'getCoreStatus',
    'onCoreMessage',
    'onCoreStatus',
    'openOfflineDemo',
    'reconnectCore',
    'requestSnapshot',
    'versions',
  ]);
  assert.deepEqual(Object.keys(api.credentials).sort(), [
    'enableFallbackWithConsent',
    'migrateToKeyring',
    'retryKeyring',
    'set',
    'status',
    'useSessionOnly',
  ]);
  assert.deepEqual(Object.keys(api.versions).sort(), ['chrome', 'electron', 'node']);
  for (const forbidden of ['ipcRenderer', 'require', 'process', 'send', 'invoke', 'token']) {
    assert.equal(forbidden in api, false, `${forbidden} must not be exposed`);
  }

  // Every bridge function maps to a fixed, known channel (no caller-chosen channel names).
  api.getCoreStatus();
  api.reconnectCore();
  api.openOfflineDemo();
  api.requestSnapshot();
  for (const fn of Object.values(api.credentials)) fn('k', 'v');
  assert.deepEqual(
    ipcCalls.map((c) => c[0]).sort(),
    [
      'core:get-status',
      'core:open-offline-demo',
      'core:reconnect',
      'core:request-snapshot',
      'credentials:enable-fallback-with-consent',
      'credentials:migrate-to-keyring',
      'credentials:retry-keyring',
      'credentials:set',
      'credentials:status',
      'credentials:use-session-only',
    ].sort(),
  );
});

test('every ipcMain channel registered in main/credential modules is reviewed', () => {
  const credIpc = read('electron/credential-ipc.mjs');
  const coreChannels = [...mainSrc.matchAll(/ipcMain\.handle\('([^']+)'/g)].map((m) => m[1]);
  assert.deepEqual(coreChannels.sort(), [
    'core:get-status',
    'core:open-offline-demo',
    'core:reconnect',
    'core:request-snapshot',
  ]);
  const guarded = [...mainSrc.matchAll(/ipcMain\.handle\('[^']+', trustedOnly\(/g)];
  assert.equal(guarded.length, coreChannels.length, 'every core channel checks its sender');
  const credChannels = [...credIpc.matchAll(/:\s*'(credentials:[^']+)'/g)].map((m) => m[1]);
  assert.equal(credChannels.length, 6);
  assert.match(credIpc, /isTrusted\(event\)/);
});

test('core auto-start is skipped only when KINEVIUM_NO_AUTOSTART_CORE=1 (first-demo offline state)', () => {
  assert.match(mainSrc, /process\.env\.KINEVIUM_NO_AUTOSTART_CORE !== '1'/);
  assert.match(mainSrc, /if \(process\.env\.KINEVIUM_NO_AUTOSTART_CORE !== '1'\) \{\s*void coreManager\.openOfflineDemo\(\);\s*\}/);
});
