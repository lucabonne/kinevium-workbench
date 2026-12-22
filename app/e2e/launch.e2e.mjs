// Electron launch test (P0-13 / E02, D70, D71): starts the built app headless and checks what
// unit tests cannot: that the main process starts, the preload bridge and security settings
// hold, the offline demo reaches a live (not stale) view, and the credential consent prompt is
// shown by the main process. Run after `pnpm build`, with the repo's .venv (uv sync) present:
//   xvfb-run -a node --test e2e/*.e2e.mjs
// --no-sandbox only disables Chromium's OS-level sandbox, which CI runners and containers
// cannot provide; the renderer's webPreferences (sandbox, context isolation) are still checked.

import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { once } from 'node:events';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { after, before, describe, it } from 'node:test';
import { fileURLToPath } from 'node:url';
import { createRequire } from 'node:module';
import { _electron } from 'playwright-core';

const require = createRequire(import.meta.url);
const APP_ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const ELECTRON = require('electron');
const SECRET = 'e2e-secret-value-7f3a9c';

let app;
let win;
let home;
const rendererErrors = [];
const mainOutput = [];

async function waitFor(fn, timeoutMs = 15000) {
  const deadline = Date.now() + timeoutMs;
  let last;
  while (Date.now() < deadline) {
    last = await fn();
    if (last) return last;
    await new Promise((resolve) => setTimeout(resolve, 100));
  }
  return last;
}

describe('KINEVIUM Electron app launch', () => {
  before(async () => {
    assert.ok(fs.existsSync(path.join(APP_ROOT, 'dist', 'index.html')), 'run `pnpm build` first');
    home = fs.mkdtempSync(path.join(os.tmpdir(), 'kinevium-e2e-'));
    app = await _electron.launch({
      executablePath: ELECTRON,
      args: ['--no-sandbox', APP_ROOT],
      cwd: APP_ROOT,
      env: { ...process.env, HOME: home, XDG_CONFIG_HOME: path.join(home, '.config'), XDG_DATA_HOME: path.join(home, '.local', 'share'), ELECTRON_ENABLE_LOGGING: '1' },
      timeout: 60000,
    });
    app.process().stdout?.on('data', (d) => mainOutput.push(String(d)));
    app.process().stderr?.on('data', (d) => mainOutput.push(String(d)));
    win = await app.firstWindow();
    win.on('pageerror', (err) => rendererErrors.push(`pageerror: ${err.message}`));
    win.on('console', (msg) => {
      if (msg.type() === 'error' && !/Content Security Policy|Refused to execute inline script/i.test(msg.text())) {
        rendererErrors.push(msg.text());
      }
    });
    await win.waitForLoadState('domcontentloaded');
  });

  after(async () => {
    await app?.close();
    if (home) fs.rmSync(home, { recursive: true, force: true });
  });

  it('opens one hardened window with the preload bridge and no Node in the renderer', async () => {
    assert.equal(await win.title(), 'KINEVIUM');
    const renderer = await win.evaluate(() => ({
      bridge: typeof window.kinevium,
      electron: window.kinevium?.versions?.electron,
      require: typeof window.require,
      process: typeof window.process,
    }));
    assert.deepEqual(
      { ...renderer, electron: typeof renderer.electron },
      { bridge: 'object', electron: 'string', require: 'undefined', process: 'undefined' },
    );
    const prefs = await app.evaluate(({ BrowserWindow }) => {
      const wins = BrowserWindow.getAllWindows();
      const p = wins[0].webContents.getLastWebPreferences();
      return { count: wins.length, contextIsolation: p.contextIsolation, nodeIntegration: p.nodeIntegration, sandbox: p.sandbox };
    });
    assert.deepEqual(prefs, { count: 1, contextIsolation: true, nodeIntegration: false, sandbox: true });
  });

  it('reaches a live, non-stale offline demo view (D70)', async () => {
    const status = await waitFor(async () => {
      const s = await win.evaluate(() => window.kinevium.getCoreStatus());
      return s.state === 'connected' && s.stale === false ? s : null;
    });
    assert.ok(status, 'core status never became connected');
    assert.equal('token' in status, false);
    const text = await waitFor(async () => {
      const t = await win.evaluate(() => document.body.innerText);
      return /Core:\s*connected/i.test(t) ? t : null;
    });
    assert.ok(text, `UI did not show a connected core: ${(await win.evaluate(() => document.body.innerText)).slice(0, 300)}`);
    assert.doesNotMatch(text, /Stale view|resynchronising/i);
  });

  it('stays live after a requested replacement snapshot (fresh stream_id)', async () => {
    const before = await win.evaluate(() => window.kinevium.getCoreStatus());
    await win.evaluate(() => window.kinevium.requestSnapshot());
    const after = await waitFor(async () => {
      const s = await win.evaluate(() => window.kinevium.getCoreStatus());
      return s.streamId && s.streamId !== before.streamId && s.state === 'connected' ? s : null;
    });
    assert.ok(after, 'no fresh snapshot arrived');
    const text = await waitFor(async () => {
      const t = await win.evaluate(() => document.body.innerText);
      return /Core:\s*connected/i.test(t) && !/Stale view|resynchronising/i.test(t) ? t : null;
    });
    assert.ok(text, 'UI stayed stale after a fresh snapshot');
  });

  it('never returns a stored secret and asks consent in the main process (D71)', async () => {
    const res = await win.evaluate((s) => window.kinevium.credentials.set('e2e.token', s), SECRET);
    const status = await win.evaluate(() => window.kinevium.credentials.status());
    assert.equal(JSON.stringify(res).includes(SECRET), false);
    assert.equal(JSON.stringify(status).includes(SECRET), false);

    await app.evaluate(({ dialog }) => {
      globalThis.__e2eDialogs = [];
      globalThis.__e2eAnswer = 0;
      dialog.showMessageBox = async (...args) => {
        const opts = args.find((a) => a && typeof a === 'object' && 'message' in a);
        globalThis.__e2eDialogs.push(opts?.message ?? '');
        return { response: globalThis.__e2eAnswer, checkboxChecked: false };
      };
    });
    const cancelled = await win.evaluate(() => window.kinevium.credentials.enableFallbackWithConsent());
    assert.equal(cancelled.ok, false);
    const dialogs = await app.evaluate(() => globalThis.__e2eDialogs);
    assert.equal(dialogs.length, 1);
    assert.match(dialogs[0], /fallback file/i);
  });

  it('denies new windows and navigation away from the app', async () => {
    await app.evaluate(({ shell }) => {
      globalThis.__e2eExternal = [];
      shell.openExternal = async (url) => {
        globalThis.__e2eExternal.push(url);
      };
    });
    await win.evaluate(() => window.open('https://example.org/'));
    const external = await waitFor(() => app.evaluate(() => globalThis.__e2eExternal.length > 0 && globalThis.__e2eExternal));
    assert.deepEqual(external, ['https://example.org/']);
    assert.equal(await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows().length), 1);
    const url = win.url();
    await win.evaluate(() => {
      window.location.href = 'https://example.org/';
    });
    await new Promise((resolve) => setTimeout(resolve, 500));
    assert.equal(win.url(), url);
  });

  it('denies web permissions and navigation to other local files', async () => {
    const answers = await win.evaluate(async () => ({
      notification: await Notification.requestPermission(),
      geolocation: (await navigator.permissions.query({ name: 'geolocation' })).state,
    }));
    assert.deepEqual(answers, { notification: 'denied', geolocation: 'denied' });

    const other = path.join(home, 'other.html');
    fs.writeFileSync(other, '<title>other</title>');
    const url = win.url();
    await win.evaluate((u) => {
      window.location.href = u;
    }, `file://${other}`);
    await new Promise((resolve) => setTimeout(resolve, 500));
    assert.equal(win.url(), url);
  });

  it('enforces the CSP and logs no renderer or main-process errors', async () => {
    const csp = await win.evaluate(
      () =>
        new Promise((resolve) => {
          let violated = false;
          document.addEventListener('securitypolicyviolation', () => {
            violated = true;
          });
          const s = document.createElement('script');
          s.textContent = 'window.__e2eInline = true';
          document.head.appendChild(s);
          setTimeout(() => resolve({ ran: Boolean(window.__e2eInline), violated }), 300);
        }),
    );
    assert.deepEqual(csp, { ran: false, violated: true });
    assert.deepEqual(rendererErrors, []);
    const bad = mainOutput.join('').split('\n').filter((l) => /Uncaught|UnhandledPromiseRejection|TypeError|DeprecationWarning/.test(l));
    assert.deepEqual(bad, []);
  });

  it('sends the CSP as a header too', async () => {
    // A page without the <meta> policy: only the header can stop its inline script.
    const page = path.join(home, 'no-meta-csp.html');
    fs.writeFileSync(page, '<title>before</title><script>document.title = "inline script ran"</script>');
    const title = await app.evaluate(
      async ({ BrowserWindow }, file) => {
        const other = new BrowserWindow({ show: false, webPreferences: { sandbox: true } });
        await other.loadFile(file);
        const title = await other.webContents.executeJavaScript('document.title');
        other.destroy();
        return title;
      },
      page,
    );
    assert.equal(title, 'before');
  });

  it('lets only one copy run, so two cannot overwrite the same credential file', async () => {
    const second = spawn(ELECTRON, ['--no-sandbox', APP_ROOT], {
      cwd: APP_ROOT,
      env: { ...process.env, HOME: home, XDG_CONFIG_HOME: path.join(home, '.config'), XDG_DATA_HOME: path.join(home, '.local', 'share') },
      stdio: 'ignore',
    });
    const timer = setTimeout(() => second.kill('SIGKILL'), 10000);
    const [code, signal] = await once(second, 'exit');
    clearTimeout(timer);
    assert.deepEqual({ code, signal }, { code: 0, signal: null });
    // The first copy keeps its window and page.
    assert.equal(await win.evaluate(() => typeof window.kinevium), 'object');
  });

  // Last: the refused window logs its own errors, which the check above must not see.
  it('refuses core and credential calls from any window but the main one', async () => {
    // A second window with the same page and preload script stands in for any other sender.
    const results = await app.evaluate(
      async ({ BrowserWindow }, { preload, url }) => {
        const other = new BrowserWindow({
          show: false,
          webPreferences: { preload, contextIsolation: true, nodeIntegration: false, sandbox: true },
        });
        await other.loadURL(url);
        const out = await other.webContents.executeJavaScript(`Promise.all([
          window.kinevium.getCoreStatus(),
          window.kinevium.reconnectCore(),
          window.kinevium.openOfflineDemo(),
          window.kinevium.requestSnapshot(),
          window.kinevium.credentials.status(),
        ].map((p) => p.then(() => 'allowed', (e) => String(e))))`);
        other.destroy();
        return out;
      },
      { preload: path.join(APP_ROOT, 'electron', 'preload.cjs'), url: win.url() },
    );
    assert.equal(results.length, 5);
    for (const result of results) assert.match(result, /untrusted_sender/);
  });
});
