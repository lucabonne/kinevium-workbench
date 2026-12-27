// Real OS keyring test (P0-12 / E04, D58, D71). The unit tests in test/credentials.test.mjs use a
// mock safeStorage; here the built app talks to a real gnome-keyring-daemon over a private D-Bus:
// healthy, locked, absent and insecure (basic_text) backends, with and without fallback consent.
//   xvfb-run -a node --test e2e/keyring.e2e.mjs
// Needs dbus-daemon and gnome-keyring-daemon. Skipped when they are not installed, unless
// KINEVIUM_REQUIRE_KEYRING=1 (set in CI), which turns a missing tool into a failure.
// The bus has no service files: nothing can auto-start another secret service or a password
// prompt, so "absent" and "locked" mean exactly that. HOME is temporary and the data synthetic.

import assert from 'node:assert/strict';
import { spawn, spawnSync } from 'node:child_process';
import fs from 'node:fs';
import { createRequire } from 'node:module';
import os from 'node:os';
import path from 'node:path';
import { afterEach, before, beforeEach, describe, it } from 'node:test';
import { fileURLToPath } from 'node:url';
import { _electron } from 'playwright-core';

const require = createRequire(import.meta.url);
const APP_ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const ELECTRON = require('electron');
const SECRET = 'synthetic-keyring-secret-51d2';
const KEY = 'e2e.token';
const PASSWORD = 'synthetic-keyring-password';

const missingTools = ['dbus-daemon', 'gnome-keyring-daemon'].filter(
  (tool) => spawnSync(tool, ['--version'], { stdio: 'ignore' }).error,
);
const required = process.env.KINEVIUM_REQUIRE_KEYRING === '1';

function stop(child) {
  if (!child || child.exitCode !== null || child.signalCode !== null) return Promise.resolve();
  return new Promise((resolve) => {
    child.once('exit', resolve);
    child.kill('SIGTERM');
  });
}

async function waitFor(fn, what, timeoutMs = 10000) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    const value = await fn();
    if (value) return value;
    await new Promise((resolve) => setTimeout(resolve, 100));
  }
  throw new Error(`timed out waiting for ${what}`);
}

describe(
  'credential store with a real gnome-keyring',
  {
    skip: missingTools.length > 0 && !required ? `not installed: ${missingTools.join(', ')}` : false,
    timeout: 120000,
  },
  () => {
    let root;
    let home;
    let env;
    let bus;
    let keyring;
    let app;
    let win;
    let output;

    const stateDir = () => path.join(home, '.local', 'share', 'kinevium');
    const keyringFile = () => path.join(stateDir(), 'credentials.keyring.json');
    const fallbackFile = () => path.join(stateDir(), 'credentials.fallback.json');

    function defaultCollection() {
      const res = spawnSync(
        'dbus-send',
        [
          '--session',
          '--print-reply',
          '--dest=org.freedesktop.secrets',
          '/org/freedesktop/secrets',
          'org.freedesktop.Secret.Service.ReadAlias',
          'string:default',
        ],
        { env, encoding: 'utf8' },
      );
      return res.status === 0 && /collection\//.test(res.stdout);
    }

    async function startKeyring({ unlocked }) {
      const args = ['--foreground', '--components=secrets', ...(unlocked ? ['--unlock'] : [])];
      keyring = spawn('gnome-keyring-daemon', args, { env, stdio: ['pipe', 'ignore', 'ignore'] });
      keyring.stdin.end(unlocked ? PASSWORD : '');
      await waitFor(defaultCollection, 'the default keyring collection');
    }

    async function launch(...extraArgs) {
      app = await _electron.launch({
        executablePath: ELECTRON,
        args: ['--no-sandbox', ...extraArgs, APP_ROOT],
        cwd: APP_ROOT,
        env: { ...env, KINEVIUM_NO_AUTOSTART_CORE: '1', ELECTRON_ENABLE_LOGGING: '1' },
        timeout: 60000,
      });
      app.process().stdout?.on('data', (d) => output.push(String(d)));
      app.process().stderr?.on('data', (d) => output.push(String(d)));
      win = await app.firstWindow();
      await win.waitForLoadState('domcontentloaded');
    }

    async function quit() {
      await app?.close();
      app = undefined;
    }

    const call = (method, ...args) =>
      win.evaluate(([m, a]) => window.kinevium.credentials[m](...a), [method, args]);
    const status = async () => (await call('status')).status;
    const answerDialog = (response) =>
      app.evaluate(({ dialog }, r) => {
        dialog.showMessageBox = async () => ({ response: r, checkboxChecked: false });
      }, response);
    const decryptInMain = (ciphertext) =>
      app.evaluate(
        ({ safeStorage }, c) => safeStorage.decryptString(Buffer.from(c, 'base64')),
        ciphertext,
      );

    /** Store SECRET through the app with a healthy keyring, then quit the app. */
    async function storeWithHealthyKeyring() {
      await startKeyring({ unlocked: true });
      await launch();
      assert.equal((await call('set', KEY, SECRET)).ok, true);
      await quit();
    }

    before(() => {
      assert.deepEqual(missingTools, [], 'KINEVIUM_REQUIRE_KEYRING=1 but tools are missing');
      assert.ok(fs.existsSync(path.join(APP_ROOT, 'dist', 'index.html')), 'run `pnpm build` first');
    });

    beforeEach(async () => {
      output = [];
      root = fs.mkdtempSync(path.join(os.tmpdir(), 'kinevium-keyring-'));
      home = path.join(root, 'home');
      const runtime = path.join(root, 'run');
      fs.mkdirSync(home, { mode: 0o700 });
      fs.mkdirSync(runtime, { mode: 0o700 });
      const conf = path.join(root, 'bus.conf');
      fs.writeFileSync(
        conf,
        `<!DOCTYPE busconfig PUBLIC "-//freedesktop//DTD D-Bus Bus Configuration 1.0//EN" "http://www.freedesktop.org/standards/dbus/1.0/busconfig.dtd">
<busconfig><type>session</type><listen>unix:path=${runtime}/bus</listen><auth>EXTERNAL</auth>
<policy context="default"><allow send_destination="*"/><allow receive_sender="*"/><allow own="*"/></policy></busconfig>`,
      );
      env = {
        ...process.env,
        HOME: home,
        XDG_RUNTIME_DIR: runtime,
        XDG_CURRENT_DESKTOP: 'GNOME',
        DBUS_SESSION_BUS_ADDRESS: `unix:path=${runtime}/bus`,
      };
      for (const name of ['XDG_DATA_HOME', 'XDG_CONFIG_HOME', 'XDG_CACHE_HOME', 'GNOME_KEYRING_CONTROL']) {
        delete env[name];
      }
      bus = spawn('dbus-daemon', [`--config-file=${conf}`, '--nofork', '--nopidfile'], {
        env,
        stdio: 'ignore',
      });
      await waitFor(() => fs.existsSync(path.join(runtime, 'bus')), 'the private D-Bus');
    });

    afterEach(async () => {
      await quit();
      await stop(keyring);
      await stop(bus);
      keyring = undefined;
      assert.equal(output.join('').includes(SECRET), false, 'secret in process output');
      fs.rmSync(root, { recursive: true, force: true });
    });

    it('healthy: encrypts with the keyring and reads the value back after a restart', async () => {
      await startKeyring({ unlocked: true });
      await launch();
      const initial = await status();
      assert.equal(initial.state, 'keyring');
      assert.equal(initial.backend, 'gnome_libsecret');
      assert.equal((await call('set', KEY, SECRET)).ok, true);

      const raw = fs.readFileSync(keyringFile(), 'utf8');
      assert.equal(fs.statSync(keyringFile()).mode & 0o777, 0o600);
      const { ciphertext } = JSON.parse(raw);
      assert.equal(raw.includes(SECRET), false);
      const bytes = Buffer.from(ciphertext, 'base64');
      assert.equal(bytes.includes(SECRET), false);
      // "v11" is Chromium's prefix for a key held by the OS keyring; "v10" is the hardcoded key.
      assert.equal(bytes.subarray(0, 3).toString(), 'v11');
      assert.equal(fs.existsSync(fallbackFile()), false);

      await quit();
      await launch();
      assert.equal((await status()).state, 'keyring');
      assert.deepEqual(JSON.parse(await decryptInMain(ciphertext)), { [KEY]: SECRET });
    });

    it('locked: keeps the existing store, refuses writes and offers no plaintext fallback', async () => {
      await storeWithHealthyKeyring();
      const stored = fs.readFileSync(keyringFile());
      await stop(keyring);
      await startKeyring({ unlocked: false });

      await launch();
      await answerDialog(1); // Even a "yes" must not open the fallback for a locked store.
      const locked = await status();
      assert.equal(locked.state, 'locked');
      assert.equal(locked.availableActions.includes('enable_fallback_file'), false);
      assert.deepEqual(await call('set', KEY, 'replacement'), { ok: false, code: 'keyring_locked' });
      assert.deepEqual(await call('enableFallbackWithConsent'), { ok: false, code: 'fallback_not_available' });
      assert.deepEqual(fs.readFileSync(keyringFile()), stored);
      assert.equal(fs.existsSync(fallbackFile()), false);

      // The user unlocks the keyring while the app is open, then retries. Chromium keeps the
      // failed lookup for the life of the process, so the app must offer a restart.
      await stop(keyring);
      await startKeyring({ unlocked: true });
      await app.evaluate((electron) => {
        globalThis.__e2eCalls = [];
        globalThis.__e2eReal = { relaunch: electron.app.relaunch, quit: electron.app.quit };
        electron.app.relaunch = () => globalThis.__e2eCalls.push('relaunch');
        electron.app.quit = () => globalThis.__e2eCalls.push('quit');
      });
      await answerDialog(0);
      assert.equal((await call('retryKeyring')).status.state, 'locked');
      assert.deepEqual(await app.evaluate(() => globalThis.__e2eCalls), []);
      await answerDialog(1);
      await call('retryKeyring');
      assert.deepEqual(await app.evaluate(() => globalThis.__e2eCalls), ['relaunch', 'quit']);

      await app.evaluate((electron) => {
        Object.assign(electron.app, globalThis.__e2eReal);
      });
      await quit();
      await launch();
      assert.equal((await status()).state, 'keyring');
      assert.deepEqual(fs.readFileSync(keyringFile()), stored);
    });

    it('locked on first use: offers a retry and a restart, and writes nothing', async () => {
      await storeWithHealthyKeyring(); // Creates the default collection; the store is not kept.
      fs.rmSync(keyringFile());
      await stop(keyring);
      await startKeyring({ unlocked: false });

      await launch();
      const first = await status();
      assert.equal(first.state, 'session-only');
      assert.equal(first.availableActions.includes('retry_keyring'), true);
      await app.evaluate(({ dialog }) => {
        globalThis.__e2eDialogs = [];
        dialog.showMessageBox = async (...args) => {
          globalThis.__e2eDialogs.push(args.at(-1).message);
          return { response: 0, checkboxChecked: false };
        };
      });
      assert.equal((await call('retryKeyring')).status.state, 'session-only');
      const dialogs = await app.evaluate(() => globalThis.__e2eDialogs);
      assert.equal(dialogs.length, 1);
      assert.match(dialogs[0], /still locked/);
      assert.equal(fs.existsSync(keyringFile()), false);
      assert.equal(fs.existsSync(fallbackFile()), false);
    });

    it('absent with an existing store: stays locked and never downgrades it', async () => {
      await storeWithHealthyKeyring();
      const stored = fs.readFileSync(keyringFile());
      await stop(keyring);

      await launch();
      assert.equal((await status()).state, 'locked');
      assert.equal((await call('set', KEY, 'replacement')).ok, false);
      assert.deepEqual(fs.readFileSync(keyringFile()), stored);
      assert.equal(fs.existsSync(fallbackFile()), false);
    });

    for (const [name, args] of [
      ['absent', []],
      ['insecure (basic_text)', ['--password-store=basic']],
    ]) {
      it(`${name}: session-only by default, a fallback file only after consent`, async () => {
        await launch(...args);
        const initial = await status();
        assert.equal(initial.state, 'session-only');
        assert.equal(initial.keyringAvailable, false);
        if (args.length > 0) assert.equal(initial.backend, 'basic_text');

        await answerDialog(0);
        assert.deepEqual(await call('enableFallbackWithConsent'), { ok: false, code: 'consent_required' });
        assert.equal((await call('set', KEY, SECRET)).ok, true);
        assert.equal(fs.existsSync(keyringFile()), false);
        assert.equal(fs.existsSync(fallbackFile()), false);

        await answerDialog(1);
        const accepted = await call('enableFallbackWithConsent');
        assert.equal(accepted.ok, true);
        assert.equal(accepted.status.state, 'fallback');
        assert.equal(accepted.status.fallbackWarningActive, true);
        assert.equal((await call('set', KEY, SECRET)).ok, true);
        assert.equal(fs.statSync(fallbackFile()).mode & 0o777, 0o600);
        assert.equal(fs.existsSync(keyringFile()), false);
      });
    }

    it('migrates a consented fallback file into the real keyring and removes the plaintext', async () => {
      await launch();
      await answerDialog(1);
      assert.equal((await call('enableFallbackWithConsent')).ok, true);
      assert.equal((await call('set', KEY, SECRET)).ok, true);
      await quit();

      await startKeyring({ unlocked: true });
      await launch();
      assert.equal((await status()).fallbackMigrationAvailable, true);
      const migrated = await call('migrateToKeyring');
      assert.equal(migrated.ok, true);
      assert.equal(migrated.status.state, 'keyring');
      assert.equal(fs.existsSync(fallbackFile()), false);
      const { ciphertext } = JSON.parse(fs.readFileSync(keyringFile(), 'utf8'));
      assert.deepEqual(JSON.parse(await decryptInMain(ciphertext)), { [KEY]: SECRET });
    });
  },
);
