// The app works offline (design §12): starting it must not contact anything on the internet.
// Chromium has features that do so on their own (spell-check dictionaries, for example), and their
// settings can report "off" while a request is already queued, so this reads Chromium's own
// network log.  Run after `pnpm build`:  xvfb-run -a node --test e2e/network.e2e.mjs
import assert from 'node:assert/strict';
import fs from 'node:fs';
import { createRequire } from 'node:module';
import os from 'node:os';
import path from 'node:path';
import { it } from 'node:test';
import { fileURLToPath } from 'node:url';
import { _electron } from 'playwright-core';

const APP_ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const ELECTRON = createRequire(import.meta.url)('electron');

it('contacts nothing on the internet when it starts', async () => {
  const home = fs.mkdtempSync(path.join(os.tmpdir(), 'kinevium-net-'));
  const log = path.join(home, 'net-log.json');
  try {
    const app = await _electron.launch({
      executablePath: ELECTRON,
      args: ['--no-sandbox', `--log-net-log=${log}`, APP_ROOT],
      cwd: APP_ROOT,
      env: { ...process.env, HOME: home, XDG_CONFIG_HOME: path.join(home, '.config'), XDG_DATA_HOME: path.join(home, '.local', 'share'), KINEVIUM_NO_AUTOSTART_CORE: '1' },
      timeout: 60000,
    });
    const win = await app.firstWindow();
    await win.waitForLoadState('load');
    await new Promise((resolve) => setTimeout(resolve, 3000));
    await app.close();
    const text = fs.readFileSync(log, 'utf8');
    assert.match(text, /"constants"/, 'the network log was not written');
    assert.deepEqual([...new Set(text.match(/\b(?:https?|wss?):\/\/[^"\\ ]+/g) ?? [])], []);
  } finally {
    fs.rmSync(home, { recursive: true, force: true });
  }
});
