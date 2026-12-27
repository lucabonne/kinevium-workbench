import assert from 'node:assert/strict';
import crypto from 'node:crypto';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import test from 'node:test';

import {
  CredentialStoreError,
  FALLBACK_WARNING_TEXT,
  LEFTOVER_FALLBACK_WARNING_TEXT,
  createCredentialStore,
} from '../electron/credentials.mjs';

function makeSecret(label = 'tok') {
  return `${label}_${crypto.randomBytes(18).toString('base64url')}`;
}

function makeTempDir(t, prefix = 'kinevium-cred-test-') {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), prefix));
  t.after(() => {
    try {
      fs.chmodSync(dir, 0o700);
    } catch {
      // Directory may have been removed by test.
    }
    fs.rmSync(dir, { recursive: true, force: true });
  });
  return dir;
}

function makeMockSafeStorage({
  backend = 'gnome_libsecret',
  available = true,
  key = crypto.randomBytes(32),
  throwOnEncrypt = false,
  throwOnDecrypt = false,
  corruptDecrypt = false,
} = {}) {
  const state = {
    backend,
    available,
    throwOnEncrypt,
    throwOnDecrypt,
    corruptDecrypt,
  };

  return {
    state,
    safeStorage: {
      getSelectedStorageBackend() {
        return state.backend;
      },
      isEncryptionAvailable() {
        return state.available;
      },
      encryptString(plaintext) {
        if (!state.available || state.throwOnEncrypt) {
          throw new Error('keyring locked');
        }
        const iv = crypto.randomBytes(12);
        const cipher = crypto.createCipheriv('aes-256-gcm', key, iv);
        const ct = Buffer.concat([cipher.update(plaintext, 'utf8'), cipher.final()]);
        const tag = cipher.getAuthTag();
        return Buffer.concat([iv, tag, ct]);
      },
      decryptString(encrypted) {
        if (!state.available || state.throwOnDecrypt) {
          throw new Error('keyring locked');
        }
        if (state.corruptDecrypt) {
          return JSON.stringify({ agent_token: 'corrupted' });
        }
        const iv = encrypted.subarray(0, 12);
        const tag = encrypted.subarray(12, 28);
        const ct = encrypted.subarray(28);
        const decipher = crypto.createDecipheriv('aes-256-gcm', key, iv);
        decipher.setAuthTag(tag);
        return Buffer.concat([decipher.update(ct), decipher.final()]).toString('utf8');
      },
    },
  };
}

function makeCapturingLogger() {
  const events = [];
  const push = (level) => (event, details) => {
    events.push({ level, event, details });
  };
  return {
    events,
    logger: {
      info: push('info'),
      warn: push('warn'),
      error: push('error'),
    },
  };
}

function assertNoSecretLeak(secrets, ...values) {
  const serialized = values
    .map((v) => (v instanceof Error ? `${v.name}:${v.code ?? ''}:${v.message}` : JSON.stringify(v)))
    .join('\n');
  for (const secret of secrets) {
    assert.equal(serialized.includes(secret), false, 'Secret value must never be echoed');
  }
}

function modeBits(targetPath) {
  return fs.lstatSync(targetPath).mode & 0o777;
}

test('verified gnome_libsecret round-trip encrypts at rest with 0700/0600 permissions', (t) => {
  const root = makeTempDir(t);
  const stateDir = path.join(root, 'state');
  const workspace = path.join(root, 'workspace');
  const secret = makeSecret('pair');
  const keyName = 'robot_alpha_token';
  const mock = makeMockSafeStorage({ backend: 'gnome_libsecret', available: true });
  const { events, logger } = makeCapturingLogger();

  const store = createCredentialStore({
    safeStorage: mock.safeStorage,
    stateDir,
    workspaceRoots: [workspace],
    logger,
    platform: 'linux',
  });

  const initialStatus = store.getStatus();
  assert.equal(initialStatus.mode, 'keyring');
  assert.equal(initialStatus.backend, 'gnome_libsecret');
  assert.equal(initialStatus.keyringAvailable, true);
  assert.equal(initialStatus.fallbackWarningActive, false);
  assert.equal(initialStatus.warning, null);

  store.set(keyName, secret);
  assert.equal(store.has(keyName), true);
  assert.equal(store.get(keyName), secret);
  assert.deepEqual(store.keys(), [keyName]);

  const keyringPath = path.join(stateDir, 'credentials.keyring.json');
  assert.equal(modeBits(stateDir), 0o700);
  assert.equal(modeBits(keyringPath), 0o600);
  assert.equal(fs.existsSync(path.join(stateDir, 'credentials.fallback.json')), false);

  const rawDisk = fs.readFileSync(keyringPath, 'utf8');
  assert.equal(rawDisk.includes(secret), false);
  assert.equal(rawDisk.includes(keyName), false);

  const reloaded = createCredentialStore({
    safeStorage: mock.safeStorage,
    stateDir,
    workspaceRoots: [workspace],
    logger,
    platform: 'linux',
  });
  assert.equal(reloaded.get(keyName), secret);
  assert.equal(reloaded.delete(keyName), true);
  assert.equal(reloaded.get(keyName), undefined);
  assert.equal(reloaded.delete(keyName), false);

  assertNoSecretLeak([secret], initialStatus, reloaded.getStatus(), events);
});

test('supports kwallet, kwallet5, and kwallet6 Linux keyring backends', (t) => {
  for (const backend of ['kwallet', 'kwallet5', 'kwallet6']) {
    const root = makeTempDir(t);
    const stateDir = path.join(root, 'state');
    const mock = makeMockSafeStorage({ backend, available: true });
    const store = createCredentialStore({
      safeStorage: mock.safeStorage,
      stateDir,
      platform: 'linux',
    });
    assert.equal(store.getStatus().mode, 'keyring', `expected ${backend} to be supported`);
    assert.equal(store.getStatus().backend, backend);
  }
});

test('basic_text backend is treated as unavailable and writes zero files without consent', (t) => {
  const root = makeTempDir(t);
  const stateDir = path.join(root, 'state');
  const secret = makeSecret('basic');
  const mock = makeMockSafeStorage({ backend: 'basic_text', available: true });
  const { events, logger } = makeCapturingLogger();

  const store = createCredentialStore({
    safeStorage: mock.safeStorage,
    stateDir,
    logger,
    platform: 'linux',
  });

  const status = store.getStatus();
  assert.equal(status.mode, 'session_only');
  assert.equal(status.backend, 'basic_text');
  assert.equal(status.keyringAvailable, false);
  assert.equal(status.fallbackWarningActive, false);
  assert.equal(status.errorCode, 'basic_text_rejected');

  store.set('ephemeral', secret);
  assert.equal(store.get('ephemeral'), secret);
  assert.equal(fs.existsSync(stateDir), false);

  assert.throws(
    () => store.enableFallbackFile({ consentGiven: false }),
    (err) => err instanceof CredentialStoreError && err.code === 'consent_required',
  );
  assert.equal(fs.existsSync(stateDir), false);
  assertNoSecretLeak([secret], status, events);
});

test('unavailable backend defaults to session-only memory and refuses missing consent', (t) => {
  const root = makeTempDir(t);
  const stateDir = path.join(root, 'state');
  const secret = makeSecret('unavail');
  const mock = makeMockSafeStorage({ backend: 'gnome_libsecret', available: false });

  const store = createCredentialStore({
    safeStorage: mock.safeStorage,
    stateDir,
    platform: 'linux',
  });

  assert.equal(store.getStatus().mode, 'session_only');
  assert.equal(store.getStatus().fallbackWarningActive, false);
  store.set('temp', secret);
  assert.equal(store.get('temp'), secret);
  assert.equal(fs.existsSync(stateDir), false);

  assert.throws(
    () => store.enableFallbackFile(),
    (err) => err instanceof CredentialStoreError && err.code === 'consent_required',
  );
  assert.throws(
    () => store.enableFallbackFile({ consentGiven: false }),
    (err) => err instanceof CredentialStoreError && err.code === 'consent_required',
  );
  assert.equal(fs.existsSync(stateDir), false);
});

test('explicit consented 0600 fallback creates private files outside workspace with persistent warning', (t) => {
  const root = makeTempDir(t);
  const workspace = path.join(root, 'ws');
  const siblingStateDir = path.join(root, 'ws-kinevium-state');
  fs.mkdirSync(workspace, { recursive: true });
  const secret = makeSecret('fallback');
  const mock = makeMockSafeStorage({ backend: 'basic_text', available: true });

  const store = createCredentialStore({
    safeStorage: mock.safeStorage,
    stateDir: siblingStateDir,
    workspaceRoots: [workspace],
    platform: 'linux',
  });

  store.set('saved_before_opt_in', secret);
  const enabled = store.enableFallbackFile({ consentGiven: true });
  assert.equal(enabled.warning, FALLBACK_WARNING_TEXT);
  assert.match(enabled.warning, /other processes running as your user/i);
  assert.equal(enabled.status.mode, 'fallback_file');
  assert.equal(enabled.status.fallbackWarningActive, true);
  assert.equal(enabled.status.warning, FALLBACK_WARNING_TEXT);

  const fallbackPath = path.join(siblingStateDir, 'credentials.fallback.json');
  assert.equal(modeBits(siblingStateDir), 0o700);
  assert.equal(modeBits(fallbackPath), 0o600);

  const reloaded = createCredentialStore({
    safeStorage: mock.safeStorage,
    stateDir: siblingStateDir,
    workspaceRoots: [workspace],
    platform: 'linux',
  });
  assert.equal(reloaded.getStatus().mode, 'fallback_file');
  assert.equal(reloaded.getStatus().fallbackWarningActive, true);
  assert.equal(reloaded.get('saved_before_opt_in'), secret);
  assert.equal(reloaded.delete('saved_before_opt_in'), true);
  assert.equal(reloaded.get('saved_before_opt_in'), undefined);
});

test('the warning stays while an unencrypted fallback file is on disk, in every mode', (t) => {
  const root = makeTempDir(t);
  const healthy = makeMockSafeStorage();
  const locked = makeMockSafeStorage({ available: false });
  const open = (name, mock) =>
    createCredentialStore({
      safeStorage: mock.safeStorage,
      stateDir: path.join(root, name),
      platform: 'linux',
    });
  const withFallback = (name) => {
    const store = open(name, locked);
    store.enableFallbackFile({ consentGiven: true });
    store.set('agent', makeSecret());
    return { store, file: path.join(root, name, 'credentials.fallback.json') };
  };
  const assertLeftover = (store, mode) => {
    const status = store.getStatus();
    assert.equal(status.mode, mode);
    assert.equal(status.fallbackFilePresent, true);
    assert.equal(status.fallbackWarningActive, true);
    assert.equal(status.warning, LEFTOVER_FALLBACK_WARNING_TEXT);
  };

  // Switched to session-only memory.
  const { store } = withFallback('session');
  store.useSessionOnly();
  assertLeftover(store, 'session_only');

  // A keyring store exists too, for example after an interrupted migration.
  const { file } = withFallback('both');
  const plaintext = fs.readFileSync(file);
  open('both', healthy).migrateFallbackToKeyring();
  assert.equal(open('both', healthy).getStatus().warning, null);
  fs.writeFileSync(file, plaintext, { mode: 0o600 });
  assertLeftover(open('both', healthy), 'keyring');
  const lockedBoth = open('both', locked);
  assertLeftover(lockedBoth, 'keyring_locked');
  lockedBoth.retryKeyring();
  assertLeftover(lockedBoth, 'keyring_locked');

  // The file or its directory is refused at start.
  fs.chmodSync(withFallback('loose').file, 0o644);
  assertLeftover(open('loose', locked), 'session_only');
  fs.writeFileSync(withFallback('damaged').file, '{');
  assertLeftover(open('damaged', locked), 'session_only');
  withFallback('loose-dir');
  fs.chmodSync(path.join(root, 'loose-dir'), 0o755);
  assertLeftover(open('loose-dir', locked), 'session_only');
});

test('a locked keyring offers a retry on first use, basic_text does not', (t) => {
  const stateDir = path.join(makeTempDir(t), 'state');
  const open = (mock) =>
    createCredentialStore({ safeStorage: mock.safeStorage, stateDir, platform: 'linux' });

  const mock = makeMockSafeStorage({ available: false });
  const store = open(mock);
  assert.equal(store.getStatus().mode, 'session_only');
  assert.equal(store.getStatus().availableActions.includes('retry_keyring'), true);
  assert.equal(store.retryKeyring().mode, 'session_only');
  mock.state.available = true;
  const ready = store.retryKeyring();
  assert.equal(ready.mode, 'keyring');
  assert.equal(ready.availableActions.includes('retry_keyring'), false);
  assert.equal(fs.existsSync(stateDir), false);

  const basic = open(makeMockSafeStorage({ backend: 'basic_text' }));
  assert.equal(basic.getStatus().availableActions.includes('retry_keyring'), false);
});

test('refuses enabling fallback file when a verified keyring is healthy', (t) => {
  const root = makeTempDir(t);
  const stateDir = path.join(root, 'state');
  const mock = makeMockSafeStorage({ backend: 'gnome_libsecret', available: true });

  const store = createCredentialStore({
    safeStorage: mock.safeStorage,
    stateDir,
    platform: 'linux',
  });

  assert.throws(
    () => store.enableFallbackFile({ consentGiven: true }),
    (err) => err instanceof CredentialStoreError && err.code === 'keyring_available',
  );
  assert.equal(fs.existsSync(path.join(stateDir, 'credentials.fallback.json')), false);
});

test('D71 regression #5: locking or removing keyring protects existing store and never downgrades', (t) => {
  const root = makeTempDir(t);
  const stateDir = path.join(root, 'state');
  const originalSecret = makeSecret('protected');
  const sessionSecret = makeSecret('session');
  const mock = makeMockSafeStorage({ backend: 'gnome_libsecret', available: true });
  const { events, logger } = makeCapturingLogger();

  const initial = createCredentialStore({
    safeStorage: mock.safeStorage,
    stateDir,
    logger,
    platform: 'linux',
  });
  initial.set('robot_cert_key', originalSecret);

  const keyringPath = path.join(stateDir, 'credentials.keyring.json');
  const fallbackPath = path.join(stateDir, 'credentials.fallback.json');
  const beforeBytes = fs.readFileSync(keyringPath);

  // Case A: keyring locked (isEncryptionAvailable() === false).
  mock.state.available = false;
  const locked = createCredentialStore({
    safeStorage: mock.safeStorage,
    stateDir,
    logger,
    platform: 'linux',
  });
  assert.equal(locked.getStatus().mode, 'keyring_locked');
  assert.equal(locked.getStatus().existingKeyringStore, true);
  assert.equal(locked.getStatus().fallbackWarningActive, false);
  assert.equal(fs.existsSync(fallbackPath), false);

  assert.throws(
    () => locked.get('robot_cert_key'),
    (err) => err instanceof CredentialStoreError && err.code === 'keyring_locked',
  );
  assert.throws(
    () => locked.set('robot_cert_key', sessionSecret),
    (err) => err instanceof CredentialStoreError && err.code === 'keyring_locked',
  );
  assert.throws(
    () => locked.enableFallbackFile({ consentGiven: true }),
    (err) => err instanceof CredentialStoreError && err.code === 'keyring_downgrade_refused',
  );
  assert.equal(fs.existsSync(fallbackPath), false);

  // Switch to session-only without touching the encrypted store on disk.
  const sessionStatus = locked.useSessionOnly();
  assert.equal(sessionStatus.mode, 'session_only');
  assert.equal(sessionStatus.existingKeyringStore, true);
  locked.set('ephemeral_only', sessionSecret);
  assert.equal(locked.get('ephemeral_only'), sessionSecret);
  assert.throws(
    () => locked.enableFallbackFile({ consentGiven: true }),
    (err) => err instanceof CredentialStoreError && err.code === 'keyring_downgrade_refused',
  );
  assert.deepEqual(fs.readFileSync(keyringPath), beforeBytes);
  assert.equal(fs.existsSync(fallbackPath), false);

  // Unlock and retry recovers the exact original secret.
  mock.state.available = true;
  const unlockedStatus = locked.retryKeyring();
  assert.equal(unlockedStatus.mode, 'keyring');
  assert.equal(unlockedStatus.fallbackWarningActive, false);
  assert.equal(locked.get('robot_cert_key'), originalSecret);

  // Case B: keyring removed completely (safeStorage: null).
  const removed = createCredentialStore({
    safeStorage: null,
    stateDir,
    logger,
    platform: 'linux',
  });
  assert.equal(removed.getStatus().mode, 'keyring_locked');
  assert.equal(fs.existsSync(fallbackPath), false);
  assert.deepEqual(fs.readFileSync(keyringPath), beforeBytes);

  // Case C: backend switches to basic_text while keyring store exists.
  const downgraded = createCredentialStore({
    safeStorage: makeMockSafeStorage({ backend: 'basic_text', available: true }).safeStorage,
    stateDir,
    logger,
    platform: 'linux',
  });
  assert.equal(downgraded.getStatus().mode, 'keyring_locked');
  assert.throws(
    () => downgraded.enableFallbackFile({ consentGiven: true }),
    (err) => err instanceof CredentialStoreError && err.code === 'keyring_downgrade_refused',
  );

  // Case D: keyring locks at runtime during set().
  const runtimeMock = makeMockSafeStorage({ backend: 'gnome_libsecret', available: true });
  const runtimeStore = createCredentialStore({
    safeStorage: runtimeMock.safeStorage,
    stateDir: path.join(root, 'runtime-state'),
    logger,
    platform: 'linux',
  });
  runtimeStore.set('k', originalSecret);
  runtimeMock.state.throwOnEncrypt = true;
  assert.throws(
    () => runtimeStore.set('k2', sessionSecret),
    (err) => err instanceof CredentialStoreError && err.code === 'keyring_locked',
  );
  assert.equal(runtimeStore.getStatus().mode, 'keyring_locked');
  assertNoSecretLeak([originalSecret, sessionSecret], events, unlockedStatus, sessionStatus);
});

test('rejects stateDir inside workspace root, via symlink alias, or inside .kinevium/', (t) => {
  const root = makeTempDir(t);
  const workspace = path.join(root, 'project');
  fs.mkdirSync(workspace, { recursive: true });
  const aliasLink = path.join(root, 'alias-to-project');
  fs.symlinkSync(workspace, aliasLink);
  const mock = makeMockSafeStorage({ backend: 'gnome_libsecret', available: false });

  const forbiddenDirs = [
    workspace,
    path.join(workspace, 'creds'),
    path.join(aliasLink, 'creds'),
    path.join(root, 'outside', '.kinevium', 'creds'),
  ];

  for (const stateDir of forbiddenDirs) {
    const store = createCredentialStore({
      safeStorage: mock.safeStorage,
      stateDir,
      workspaceRoots: [workspace],
      platform: 'linux',
    });
    assert.throws(
      () => store.enableFallbackFile({ consentGiven: true }),
      (err) => err instanceof CredentialStoreError && err.code === 'forbidden_state_dir',
      `expected rejection for ${stateDir}`,
    );
    assert.equal(fs.existsSync(path.join(stateDir, 'credentials.fallback.json')), false);
  }
});

test('rejects symlink stateDir, symlink credential file, wrong UID, and unsafe permissions', (t) => {
  const root = makeTempDir(t);
  const realTargetDir = path.join(root, 'real-dir');
  fs.mkdirSync(realTargetDir, { mode: 0o700 });
  const symlinkStateDir = path.join(root, 'symlink-state');
  fs.symlinkSync(realTargetDir, symlinkStateDir);
  const mock = makeMockSafeStorage({ backend: 'gnome_libsecret', available: false });

  // Symlink stateDir.
  const symDirStore = createCredentialStore({
    safeStorage: mock.safeStorage,
    stateDir: symlinkStateDir,
    platform: 'linux',
  });
  assert.throws(
    () => symDirStore.enableFallbackFile({ consentGiven: true }),
    (err) => err instanceof CredentialStoreError && err.code === 'symlink_rejected',
  );

  // Symlink fallback file.
  const symFileDir = path.join(root, 'sym-file-dir');
  fs.mkdirSync(symFileDir, { mode: 0o700 });
  const decoyTarget = path.join(root, 'decoy.json');
  fs.writeFileSync(decoyTarget, '{}', { mode: 0o600 });
  fs.symlinkSync(decoyTarget, path.join(symFileDir, 'credentials.fallback.json'));
  const symFileStore = createCredentialStore({
    safeStorage: mock.safeStorage,
    stateDir: symFileDir,
    platform: 'linux',
  });
  assert.equal(symFileStore.getStatus().mode, 'session_only');
  assert.throws(
    () => symFileStore.enableFallbackFile({ consentGiven: true }),
    (err) => err instanceof CredentialStoreError && err.code === 'symlink_rejected',
  );

  // Wrong UID on stateDir.
  const wrongUidDir = path.join(root, 'wrong-uid-dir');
  fs.mkdirSync(wrongUidDir, { mode: 0o700 });
  const wrongUidStore = createCredentialStore({
    safeStorage: mock.safeStorage,
    stateDir: wrongUidDir,
    uid: process.getuid() + 1,
    platform: 'linux',
  });
  assert.throws(
    () => wrongUidStore.enableFallbackFile({ consentGiven: true }),
    (err) => err instanceof CredentialStoreError && err.code === 'wrong_owner',
  );

  // Unsafe 0644 fallback file mode.
  const looseFileDir = path.join(root, 'loose-file-dir');
  fs.mkdirSync(looseFileDir, { mode: 0o700 });
  fs.writeFileSync(
    path.join(looseFileDir, 'credentials.fallback.json'),
    JSON.stringify({ version: 1, format: 'plaintext-fallback-0600-v1', entries: {} }),
    { mode: 0o644 },
  );
  fs.chmodSync(path.join(looseFileDir, 'credentials.fallback.json'), 0o644);
  const looseFileStore = createCredentialStore({
    safeStorage: mock.safeStorage,
    stateDir: looseFileDir,
    platform: 'linux',
  });
  assert.equal(looseFileStore.getStatus().mode, 'session_only');
  assert.throws(
    () => looseFileStore.enableFallbackFile({ consentGiven: true }),
    (err) => err instanceof CredentialStoreError && err.code === 'unsafe_permissions',
  );

  // Unsafe 0755 stateDir mode.
  const looseDir = path.join(root, 'loose-dir');
  fs.mkdirSync(looseDir, { mode: 0o755 });
  fs.chmodSync(looseDir, 0o755);
  const looseDirStore = createCredentialStore({
    safeStorage: mock.safeStorage,
    stateDir: looseDir,
    platform: 'linux',
  });
  assert.throws(
    () => looseDirStore.enableFallbackFile({ consentGiven: true }),
    (err) => err instanceof CredentialStoreError && err.code === 'unsafe_permissions',
  );

  // Symlink keyring file stays protected/locked.
  const symKeyringDir = path.join(root, 'sym-keyring-dir');
  fs.mkdirSync(symKeyringDir, { mode: 0o700 });
  fs.symlinkSync(decoyTarget, path.join(symKeyringDir, 'credentials.keyring.json'));
  const healthyMock = makeMockSafeStorage({ backend: 'gnome_libsecret', available: true });
  const symKeyringStore = createCredentialStore({
    safeStorage: healthyMock.safeStorage,
    stateDir: symKeyringDir,
    platform: 'linux',
  });
  assert.equal(symKeyringStore.getStatus().mode, 'keyring_locked');
  assert.equal(symKeyringStore.getStatus().errorCode, 'symlink_rejected');
});

test('migrateFallbackToKeyring verifies round-trip, removes fallback file, and clears warning', (t) => {
  const root = makeTempDir(t);
  const stateDir = path.join(root, 'state');
  const secretA = makeSecret('alpha');
  const secretB = makeSecret('beta');
  const { events, logger } = makeCapturingLogger();

  const unavailableMock = makeMockSafeStorage({ backend: 'gnome_libsecret', available: false });
  const fallbackStore = createCredentialStore({
    safeStorage: unavailableMock.safeStorage,
    stateDir,
    logger,
    platform: 'linux',
  });
  fallbackStore.enableFallbackFile({ consentGiven: true });
  fallbackStore.set('agent_a', secretA);
  fallbackStore.set('agent_b', secretB);

  const fallbackPath = path.join(stateDir, 'credentials.fallback.json');
  const keyringPath = path.join(stateDir, 'credentials.keyring.json');
  assert.equal(fs.existsSync(fallbackPath), true);

  // Simulate verification mismatch first: fallback file MUST remain intact!
  const corruptMock = makeMockSafeStorage({
    backend: 'gnome_libsecret',
    available: true,
    corruptDecrypt: true,
  });
  const failingMigration = createCredentialStore({
    safeStorage: corruptMock.safeStorage,
    stateDir,
    logger,
    platform: 'linux',
  });
  assert.equal(failingMigration.getStatus().fallbackWarningActive, true);
  assert.equal(failingMigration.getStatus().fallbackMigrationAvailable, true);
  assert.throws(
    () => failingMigration.migrateFallbackToKeyring(),
    (err) => err instanceof CredentialStoreError && err.code === 'migration_verification_failed',
  );
  assert.equal(fs.existsSync(fallbackPath), true);
  assert.equal(fs.existsSync(keyringPath), false);

  const healthyMock = makeMockSafeStorage({ backend: 'gnome_libsecret', available: true });
  const readyStore = createCredentialStore({
    safeStorage: healthyMock.safeStorage,
    stateDir,
    logger,
    platform: 'linux',
  });
  assert.equal(readyStore.getStatus().mode, 'fallback_file');
  assert.equal(readyStore.getStatus().fallbackWarningActive, true);
  assert.equal(readyStore.getStatus().fallbackMigrationAvailable, true);

  const result = readyStore.migrateFallbackToKeyring();
  assert.equal(result.migrated, true);
  assert.equal(result.migratedCount, 2);
  assert.equal(result.status.mode, 'keyring');
  assert.equal(result.status.fallbackWarningActive, false);
  assert.equal(result.status.fallbackMigrationAvailable, false);
  assert.equal(result.status.warning, null);

  assert.equal(fs.existsSync(fallbackPath), false);
  assert.equal(fs.existsSync(keyringPath), true);
  assert.equal(modeBits(keyringPath), 0o600);

  const rawKeyring = fs.readFileSync(keyringPath, 'utf8');
  assert.equal(rawKeyring.includes(secretA), false);
  assert.equal(rawKeyring.includes(secretB), false);

  const reloaded = createCredentialStore({
    safeStorage: healthyMock.safeStorage,
    stateDir,
    logger,
    platform: 'linux',
  });
  assert.equal(reloaded.getStatus().mode, 'keyring');
  assert.equal(reloaded.get('agent_a'), secretA);
  assert.equal(reloaded.get('agent_b'), secretB);
  assertNoSecretLeak([secretA, secretB], result, reloaded.getStatus(), events);
});

function listFilesRecursive(dir) {
  if (!fs.existsSync(dir)) return [];
  return fs.readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
    const full = path.join(dir, entry.name);
    return entry.isDirectory() ? listFilesRecursive(full) : [full];
  });
}

test('E04: test secret never reaches stdout, stderr, console, logs or any file outside the consented fallback', (t) => {
  const root = makeTempDir(t);
  const captured = [];
  const origOut = process.stdout.write.bind(process.stdout);
  const origErr = process.stderr.write.bind(process.stderr);
  // Do not swallow the test runner's own protocol output; only record what the store emits.
  const spy = (orig) => (chunk, ...rest) => {
    captured.push(String(chunk));
    return orig(chunk, ...rest);
  };
  const { events, logger } = makeCapturingLogger();
  const secrets = [];
  const run = (dirName, backend, available, fn) => {
    const secret = makeSecret(dirName);
    secrets.push(secret);
    const stateDir = path.join(root, dirName);
    const mock = makeMockSafeStorage({ backend, available });
    const store = createCredentialStore({
      safeStorage: mock.safeStorage,
      stateDir,
      logger,
      platform: 'linux',
    });
    fn(store, secret, stateDir, mock);
    return { stateDir, secret };
  };

  process.stdout.write = spy(origOut);
  process.stderr.write = spy(origErr);
  let session;
  let insecureNoConsent;
  let locked;
  let keyring;
  let consented;
  try {
    // Memory-only: absent keyring, no consent -> nothing on disk at all.
    session = run('session', 'gnome_libsecret', false, (store, secret) => {
      store.set('k', secret);
      assert.equal(store.get('k'), secret);
    });
    // Insecure basic_text backend without consent -> nothing on disk, session only.
    insecureNoConsent = run('insecure', 'basic_text', true, (store, secret) => {
      store.set('k', secret);
      assert.equal(store.getStatus().mode, 'session_only');
    });
    // Locked keyring after a successful save: set fails closed, never spills to a file.
    locked = run('locked', 'gnome_libsecret', true, (store, secret, _dir, mock) => {
      store.set('k', secret);
      mock.state.throwOnEncrypt = true;
      assert.throws(() => store.set('k2', secret));
    });
    keyring = run('keyring', 'gnome_libsecret', true, (store, secret) => store.set('k', secret));
    consented = run('consented', 'basic_text', true, (store, secret) => {
      store.enableFallbackFile({ consentGiven: true });
      store.set('k', secret);
    });
  } finally {
    process.stdout.write = origOut;
    process.stderr.write = origErr;
  }

  assert.deepEqual(listFilesRecursive(session.stateDir), [], 'memory-only use writes no files');
  assert.deepEqual(listFilesRecursive(insecureNoConsent.stateDir), [], 'no consent, no files');
  assert.equal(
    fs.existsSync(path.join(consented.stateDir, 'credentials.fallback.json')),
    true,
  );

  // Every file under the sandbox: only the consented fallback may contain a plaintext secret.
  for (const file of listFilesRecursive(root)) {
    const body = fs.readFileSync(file, 'utf8');
    for (const secret of secrets) {
      if (body.includes(secret)) {
        assert.equal(file, path.join(consented.stateDir, 'credentials.fallback.json'));
        assert.equal(secret, consented.secret);
        assert.equal(fs.lstatSync(file).mode & 0o777, 0o600);
      }
    }
  }
  assert.equal(
    fs.readdirSync(locked.stateDir).every((name) => !name.includes('fallback')),
    true,
    'a locked keyring never spills to a fallback file',
  );
  assertNoSecretLeak(secrets, events, captured);
  assert.ok(keyring.secret);
});
