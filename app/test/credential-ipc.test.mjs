import assert from 'node:assert/strict';
import crypto from 'node:crypto';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import test from 'node:test';
import { pathToFileURL } from 'node:url';

import {
  CREDENTIAL_CHANNELS,
  isAppUrl,
  isTrustedSender,
  registerCredentialIpc,
  sanitizeStatus,
} from '../electron/credential-ipc.mjs';
import { createCredentialStore } from '../electron/credentials.mjs';

const APP_URL = 'file:///app/dist/index.html';
const APP_FRAME = { url: APP_URL };
const APP_WEB_CONTENTS = { mainFrame: APP_FRAME };

function makeTempDir(t) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'kinevium-cred-ipc-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  return dir;
}

function noKeyringSafeStorage() {
  return {
    getSelectedStorageBackend: () => 'basic_text',
    isEncryptionAvailable: () => true,
    encryptString: () => {
      throw new Error('must not be used');
    },
    decryptString: () => {
      throw new Error('must not be used');
    },
  };
}

function keyringSafeStorage() {
  const key = crypto.randomBytes(32);
  return {
    getSelectedStorageBackend: () => 'gnome_libsecret',
    isEncryptionAvailable: () => true,
    encryptString(plaintext) {
      const iv = crypto.randomBytes(12);
      const cipher = crypto.createCipheriv('aes-256-gcm', key, iv);
      const ct = Buffer.concat([cipher.update(plaintext, 'utf8'), cipher.final()]);
      return Buffer.concat([iv, cipher.getAuthTag(), ct]);
    },
    decryptString(buf) {
      const d = crypto.createDecipheriv('aes-256-gcm', key, buf.subarray(0, 12));
      d.setAuthTag(buf.subarray(12, 28));
      return Buffer.concat([d.update(buf.subarray(28)), d.final()]).toString('utf8');
    },
  };
}

function setup(t, { safeStorage, consent = false } = {}) {
  const stateDir = path.join(makeTempDir(t), 'state');
  const store = createCredentialStore({
    safeStorage: safeStorage ?? noKeyringSafeStorage(),
    stateDir,
    platform: 'linux',
  });
  const handlers = new Map();
  const ipcMain = { handle: (channel, fn) => handlers.set(channel, fn) };
  let consentPrompts = 0;
  registerCredentialIpc({
    ipcMain,
    store,
    isTrusted: (event) =>
      isTrustedSender(event, { getMainWebContents: () => APP_WEB_CONTENTS, appUrl: APP_URL, devServerUrl: undefined }),
    confirmFallback: async () => {
      consentPrompts += 1;
      return consent;
    },
  });
  const trusted = { sender: APP_WEB_CONTENTS, senderFrame: APP_FRAME };
  const call = (channel, event, ...args) => handlers.get(channel)(event, ...args);
  return { store, stateDir, handlers, trusted, call, prompts: () => consentPrompts };
}

test('registers exactly the documented credential channels', (t) => {
  const { handlers } = setup(t);
  assert.deepEqual([...handlers.keys()].sort(), Object.values(CREDENTIAL_CHANNELS).sort());
});

test('no secret value ever crosses IPC (set, status and every other result)', async (t) => {
  const secret = `sek_${crypto.randomBytes(18).toString('base64url')}`;
  const { call, trusted, store, handlers } = setup(t);

  const results = [];
  results.push(await call(CREDENTIAL_CHANNELS.set, trusted, 'robot_token', secret));
  results.push(await call(CREDENTIAL_CHANNELS.status, trusted));
  results.push(await call(CREDENTIAL_CHANNELS.retryKeyring, trusted));
  results.push(await call(CREDENTIAL_CHANNELS.useSessionOnly, trusted));
  results.push(await call(CREDENTIAL_CHANNELS.migrateToKeyring, trusted));
  results.push(await call(CREDENTIAL_CHANNELS.enableFallbackWithConsent, trusted));
  // Bad inputs echo nothing either.
  results.push(await call(CREDENTIAL_CHANNELS.set, trusted, '../bad key', secret));

  for (const result of results) {
    assert.equal(JSON.stringify(result).includes(secret), false);
  }
  assert.equal(store.get('robot_token'), secret, 'value stays in the main-process store');
  // There is deliberately no get/has/keys/delete channel.
  for (const channel of handlers.keys()) {
    assert.doesNotMatch(channel, /get|read|keys|delete/);
  }
});

test('status reports only sanitised backend state without paths or entries', async (t) => {
  const { call, trusted } = setup(t);
  const res = await call(CREDENTIAL_CHANNELS.status, trusted);
  assert.equal(res.ok, true);
  assert.equal(res.status.state, 'session-only');
  assert.equal(res.status.backend, 'basic_text');
  assert.equal('stateDir' in res.status, false);
  assert.deepEqual(
    Object.keys(res.status).sort(),
    [
      'availableActions',
      'backend',
      'errorCode',
      'fallbackFilePresent',
      'fallbackMigrationAvailable',
      'fallbackWarningActive',
      'keyringAvailable',
      'state',
      'warning',
    ].sort(),
  );
});

test('sanitizeStatus maps store modes to user-facing states', () => {
  const base = { backend: 'gnome_libsecret', availableActions: [] };
  assert.equal(sanitizeStatus({ ...base, mode: 'keyring' }).state, 'keyring');
  assert.equal(sanitizeStatus({ ...base, mode: 'keyring_locked' }).state, 'locked');
  assert.equal(sanitizeStatus({ ...base, mode: 'fallback_file' }).state, 'fallback');
  assert.equal(sanitizeStatus({ ...base, mode: 'session_only' }).state, 'session-only');
  assert.equal(
    sanitizeStatus({ ...base, backend: 'unavailable', mode: 'session_only' }).state,
    'unavailable',
  );
});

test('untrusted senders are rejected on every channel and nothing is stored', async (t) => {
  const { call, handlers, store, stateDir } = setup(t, { consent: true });
  const stranger = { sender: {}, senderFrame: { url: 'https://evil.example/' } };
  const subFrame = { sender: APP_WEB_CONTENTS, senderFrame: { url: APP_FRAME.url } };
  const noFrame = { sender: APP_WEB_CONTENTS };

  for (const channel of handlers.keys()) {
    for (const event of [stranger, subFrame, noFrame, undefined]) {
      await assert.rejects(
        () => call(channel, event, 'k', 'v'),
        /untrusted_sender/,
        `${channel} must reject untrusted sender`,
      );
    }
  }
  assert.equal(store.has('k'), false);
  assert.equal(fs.existsSync(stateDir), false, 'no files created for untrusted callers');
});

test('main frame navigated away from app content is untrusted', () => {
  const frame = { url: 'https://evil.example/' };
  const wc = { mainFrame: frame };
  assert.equal(
    isTrustedSender({ sender: wc, senderFrame: frame }, { getMainWebContents: () => wc, appUrl: APP_URL }),
    false,
  );
  const dev = { url: 'http://127.0.0.1:5173/' };
  const devWc = { mainFrame: dev };
  assert.equal(
    isTrustedSender(
      { sender: devWc, senderFrame: dev },
      { getMainWebContents: () => devWc, appUrl: APP_URL, devServerUrl: 'http://127.0.0.1:5173' },
    ),
    true,
  );
  assert.equal(
    isTrustedSender({ sender: wc, senderFrame: frame }, { getMainWebContents: () => null, appUrl: APP_URL }),
    false,
  );
});

test('no fallback file is written without explicit main-process consent', async (t) => {
  const { call, trusted, stateDir, prompts, store } = setup(t, { consent: false });
  await call(CREDENTIAL_CHANNELS.set, trusted, 'robot_token', 'session-secret-value');

  const res = await call(CREDENTIAL_CHANNELS.enableFallbackWithConsent, trusted, {
    consentGiven: true, // renderer-supplied "consent" must be ignored
  });
  assert.deepEqual(res, { ok: false, code: 'consent_required' });
  assert.equal(prompts(), 1, 'consent is requested by the main process');
  assert.equal(fs.existsSync(path.join(stateDir, 'credentials.fallback.json')), false);
  assert.equal(store.getStatus().mode, 'session_only');

  // Setting credentials afterwards still never writes to disk (session-only default).
  await call(CREDENTIAL_CHANNELS.set, trusted, 'other', 'v2');
  assert.equal(fs.existsSync(stateDir), false);
});

test('fallback file is written only after the user confirms, with 0600 permissions', async (t) => {
  const { call, trusted, stateDir, store } = setup(t, { consent: true });
  await call(CREDENTIAL_CHANNELS.set, trusted, 'robot_token', 'abc123');
  const res = await call(CREDENTIAL_CHANNELS.enableFallbackWithConsent, trusted);
  assert.equal(res.ok, true);
  assert.equal(res.status.state, 'fallback');
  assert.ok(res.status.warning);
  const file = path.join(stateDir, 'credentials.fallback.json');
  assert.equal(fs.statSync(file).mode & 0o777, 0o600);
  assert.equal(store.get('robot_token'), 'abc123');
});

test('fallback is refused when a verified keyring exists (no silent downgrade)', async (t) => {
  const { call, trusted, stateDir, prompts } = setup(t, {
    safeStorage: keyringSafeStorage(),
    consent: true,
  });
  const res = await call(CREDENTIAL_CHANNELS.enableFallbackWithConsent, trusted);
  assert.deepEqual(res, { ok: false, code: 'fallback_not_available' });
  assert.equal(prompts(), 0);
  assert.equal(fs.existsSync(path.join(stateDir, 'credentials.fallback.json')), false);
});

test('input validation rejects bad keys and values without touching the store', async (t) => {
  const { call, trusted, store } = setup(t);
  assert.deepEqual(await call(CREDENTIAL_CHANNELS.set, trusted, '', 'v'), {
    ok: false,
    code: 'invalid_key',
  });
  assert.deepEqual(await call(CREDENTIAL_CHANNELS.set, trusted, { a: 1 }, 'v'), {
    ok: false,
    code: 'invalid_key',
  });
  assert.deepEqual(await call(CREDENTIAL_CHANNELS.set, trusted, 'ok_key', 42), {
    ok: false,
    code: 'invalid_value',
  });
  assert.deepEqual(await call(CREDENTIAL_CHANNELS.set, trusted, 'ok_key', 'x'.repeat(20000)), {
    ok: false,
    code: 'invalid_value',
  });
  assert.equal(store.has('ok_key'), false);
});

test('missing store reports store_unavailable to trusted callers', async () => {
  const handlers = new Map();
  registerCredentialIpc({
    ipcMain: { handle: (c, fn) => handlers.set(c, fn) },
    store: null,
    isTrusted: () => true,
    confirmFallback: async () => true,
  });
  const res = await handlers.get(CREDENTIAL_CHANNELS.status)({});
  assert.deepEqual(res, { ok: false, code: 'store_unavailable' });
});

for (const existing of [true, false]) {
  test(`retry offers a restart only while the keyring stays locked (${existing ? 'existing store' : 'first use'})`, async (t) => {
    const stateDir = path.join(makeTempDir(t), 'state');
    const real = keyringSafeStorage();
    if (existing) createCredentialStore({ safeStorage: real, stateDir, platform: 'linux' }).set('k', 'v');
    let available = false;
    const store = createCredentialStore({
      safeStorage: { ...real, isEncryptionAvailable: () => available },
      stateDir,
      platform: 'linux',
    });
    const handlers = new Map();
    let offers = 0;
    registerCredentialIpc({
      ipcMain: { handle: (channel, fn) => handlers.set(channel, fn) },
      store,
      isTrusted: () => true,
      confirmFallback: async () => false,
      offerRestart: async () => {
        offers += 1;
      },
    });
    const retry = () => handlers.get(CREDENTIAL_CHANNELS.retryKeyring)({});
    assert.equal((await retry()).status.state, existing ? 'locked' : 'session-only');
    assert.equal(offers, 1);
    available = true;
    assert.equal((await retry()).status.state, 'keyring');
    assert.equal(offers, 1);
  });
}

test('only the app page itself counts as the app, not other local files or look-alike origins', () => {
  const opts = { appUrl: APP_URL };
  assert.equal(isAppUrl(`${APP_URL}#graph`, opts), true);
  for (const url of [
    'file:///app/dist/other.html',
    'file:///home/user/Downloads/index.html',
    'file:///app/dist/index.html.evil',
    'https://example.org/',
    '',
    undefined,
  ]) {
    assert.equal(isAppUrl(url, opts), false, String(url));
  }
  // Chromium and Node escape these characters differently in file URLs.
  const odd = { appUrl: pathToFileURL('/opt/app [1]~x/dist/index.html').href };
  assert.equal(isAppUrl('file:///opt/app%20[1]~x/dist/index.html', odd), true);
  assert.equal(isAppUrl('file:///opt/app%20%5B1%5D%7Ex/dist/index.html#a', odd), true);
  assert.equal(isAppUrl('file://host/opt/app%20[1]~x/dist/index.html', odd), false);
  const dev = { appUrl: APP_URL, devServerUrl: 'http://127.0.0.1:5173' };
  assert.equal(isAppUrl('http://127.0.0.1:5173/src/main.ts', dev), true);
  assert.equal(isAppUrl('http://127.0.0.1:51730/', dev), false);
  assert.equal(isAppUrl('http://127.0.0.1:5173@example.org/', dev), false);
  assert.equal(isAppUrl(APP_URL, dev), false);
});
