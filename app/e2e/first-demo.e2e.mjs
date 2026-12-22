// P0-15 first demo (E03, D70): drives the real app through offline -> connected (offline
// synthetic demo) -> stale (core SIGKILLed) -> recovered (fresh stream_id), asserting both the
// core status from the preload bridge and the text the user sees. Run after `pnpm build`, with
// the repo's .venv (uv sync) present:  xvfb-run -a node --test e2e/first-demo.e2e.mjs
// Set KINEVIUM_DEMO_SCREENSHOTS=<dir> to also write one PNG per state (used for docs/demo/img).
// The app starts with KINEVIUM_NO_AUTOSTART_CORE=1 so the genuine `offline` state (no core
// session) is observable; everything after that goes through the real buttons.
// Phase 0 note: the core accepts a `local` mode, but the app only ever starts `offline`, and
// `local` grants no mutate permission yet, so there is no live state to demonstrate.

import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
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
const SHOT_DIR = process.env.KINEVIUM_DEMO_SCREENSHOTS || null;

let app;
let win;
let home;
let connectedStreamId;
const rendererErrors = [];

async function waitFor(fn, timeoutMs = 20000) {
  const deadline = Date.now() + timeoutMs;
  let last;
  while (Date.now() < deadline) {
    last = await fn();
    if (last) return last;
    await new Promise((resolve) => setTimeout(resolve, 100));
  }
  return last;
}

const status = () => win.evaluate(() => window.kinevium.getCoreStatus());
const bodyText = () => win.evaluate(() => document.body.innerText);

async function waitStatus(pred, what) {
  const s = await waitFor(async () => {
    const cur = await status();
    return pred(cur) ? cur : null;
  });
  assert.ok(s, `core status never reached: ${what}: ${JSON.stringify(await status()).slice(0, 300)}`);
  return s;
}

async function waitText(re, what) {
  const t = await waitFor(async () => {
    const cur = await bodyText();
    return re.test(cur) ? cur : null;
  });
  assert.ok(t, `UI never showed ${what}: ${(await bodyText()).slice(0, 400)}`);
  return t;
}

async function shot(name) {
  if (!SHOT_DIR) return;
  fs.mkdirSync(SHOT_DIR, { recursive: true });
  await new Promise((resolve) => setTimeout(resolve, 300)); // let CSS transitions settle
  await win.screenshot({ path: path.join(SHOT_DIR, name) });
}

/** PIDs of kinevium-core `--serve` processes that are children of the Electron main process. */
function coreChildPids() {
  const mainPid = app.process().pid;
  const out = execFileSync('ps', ['-e', '-o', 'pid=,ppid=,args='], { encoding: 'utf8' });
  return out
    .split('\n')
    .map((l) => l.trim().match(/^(\d+)\s+(\d+)\s+(.*)$/))
    .filter((m) => m && Number(m[2]) === mainPid && /kinevium_core|kinevium-core/.test(m[3]) && /--serve/.test(m[3]))
    .map((m) => Number(m[1]));
}

describe('KINEVIUM first demo: offline, connected, stale, recovered', () => {
  before(async () => {
    assert.ok(fs.existsSync(path.join(APP_ROOT, 'dist', 'index.html')), 'run `pnpm build` first');
    home = fs.mkdtempSync(path.join(os.tmpdir(), 'kinevium-demo-'));
    app = await _electron.launch({
      executablePath: ELECTRON,
      args: ['--no-sandbox', APP_ROOT],
      cwd: APP_ROOT,
      env: { ...process.env, HOME: home, XDG_CONFIG_HOME: path.join(home, '.config'), XDG_DATA_HOME: path.join(home, '.local', 'share'), KINEVIUM_NO_AUTOSTART_CORE: '1' },
      timeout: 60000,
    });
    win = await app.firstWindow();
    win.on('pageerror', (err) => rendererErrors.push(`pageerror: ${err.message}`));
    win.on('console', (msg) => {
      if (msg.type() === 'error' && !/Content Security Policy|Refused to execute inline script/i.test(msg.text())) {
        rendererErrors.push(msg.text());
      }
    });
    await win.waitForLoadState('domcontentloaded');
    // Fixed 1280x800 content area so the committed screenshots are reproducible.
    await app.evaluate(({ BrowserWindow }) => {
      const w = BrowserWindow.getAllWindows()[0];
      w.setContentSize(1280, 800);
    });
    await win.waitForFunction(() => window.innerWidth === 1280 && window.innerHeight === 800);
  });

  after(async () => {
    await app?.close();
    if (home) fs.rmSync(home, { recursive: true, force: true });
  });

  it('1. offline: no core session, no model, no stale badge', async () => {
    const s = await waitStatus((c) => c.state === 'offline', 'offline');
    assert.equal(s.stale, false);
    assert.equal(s.liveActionsEnabled, false);
    assert.equal(s.model, null);
    assert.equal(s.streamId, null);
    assert.deepEqual(coreChildPids(), []);
    const t = await waitText(/Core:\s*offline/i, '"Core: offline"');
    assert.doesNotMatch(t, /Stale view|resynchronising|connected \(offline synthetic demo\)/i);
    assert.match(t, /No snapshot loaded yet/);
    await shot('01-offline.png');
  });

  it('2. connected: "Open offline demo" gives a read-only synthetic model', async () => {
    await win.getByRole('button', { name: 'Open offline demo' }).click();
    const s = await waitStatus((c) => c.state === 'connected' && c.stale === false && c.streamId, 'connected');
    connectedStreamId = s.streamId;
    assert.equal(s.mode, 'offline');
    assert.equal(s.liveActionsEnabled, false);
    assert.equal('token' in s, false);
    assert.equal(s.lastError, null);
    assert.equal(s.modelSummary.nodeCount, 3);
    assert.equal(s.modelSummary.topicCount, 2);
    assert.equal(s.modelSummary.issueCount, 2);
    const t = await waitText(/Core:\s*connected \(offline synthetic demo\)/i, 'connected (offline synthetic demo)');
    assert.match(t, /Offline demo — read-only inspection/);
    assert.doesNotMatch(t, /Stale view|resynchronising/i);
    assert.equal(coreChildPids().length, 1);
    await shot('02-connected.png');
  });

  it('3. stale: SIGKILL of the core keeps the last model, marked stale, live actions off', async () => {
    const before = await status();
    const pids = coreChildPids();
    assert.equal(pids.length, 1, 'expected exactly one kinevium-core child');
    process.kill(pids[0], 'SIGKILL');
    const s = await waitStatus((c) => c.state === 'disconnected', 'disconnected');
    assert.equal(s.stale, true);
    assert.equal(s.liveActionsEnabled, false);
    assert.ok(s.lastError, 'a disconnect reason is recorded');
    assert.deepEqual(s.modelSummary, before.modelSummary, 'last model is kept, not dropped');
    assert.equal(s.streamId, before.streamId);
    const t = await waitText(/Core:\s*disconnected \(stale\)/i, 'disconnected (stale)');
    assert.match(t, /Stale view — live actions disabled/);
    assert.doesNotMatch(t, /Offline demo — read-only inspection/);
    assert.doesNotMatch(t, /No snapshot loaded yet/);
    // Last model still displayed: topics and issues lists are still rendered.
    assert.match(t, /Topics/);
    assert.match(t, /Health checks/);
    await shot('03-stale.png');
  });

  it('4. recovery: "Reconnect" restores a live view on a fresh stream_id', async () => {
    await win.getByRole('button', { name: 'Reconnect' }).click();
    const s = await waitStatus(
      (c) => c.state === 'connected' && c.stale === false && c.streamId && c.streamId !== connectedStreamId,
      'connected on a fresh stream_id',
    );
    assert.equal(s.liveActionsEnabled, false);
    assert.equal(s.lastError, null);
    assert.equal(s.modelSummary.nodeCount, 3);
    const t = await waitText(/Core:\s*connected \(offline synthetic demo\)/i, 'connected again');
    assert.match(t, /Offline demo — read-only inspection/);
    assert.doesNotMatch(t, /Stale view|resynchronising/i);
    assert.equal(coreChildPids().length, 1);
    await shot('04-recovered.png');
    assert.deepEqual(rendererErrors, []);
  });
});
