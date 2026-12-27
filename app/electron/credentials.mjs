// Main-process desktop credential store (design §9.4, D58, D71).
// Pure Node built-ins only; safeStorage and filesystem parameters are injectable for tests.
import crypto from 'node:crypto';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';

export const SUPPORTED_LINUX_BACKENDS = Object.freeze(
  new Set(['gnome_libsecret', 'kwallet', 'kwallet5', 'kwallet6']),
);

export const FALLBACK_WARNING_TEXT =
  'No verified OS keyring is available. Credentials stored in the local 0600 fallback file ' +
  'can be read by other processes running as your user. Prefer session-only memory when possible.';

/** Shown when a fallback file is on disk but not in use. */
export const LEFTOVER_FALLBACK_WARNING_TEXT =
  'An unencrypted credential file (credentials.fallback.json) is still on disk. ' +
  'Other processes running as your user can read it.';

const KEYRING_FILENAME = 'credentials.keyring.json';
const FALLBACK_FILENAME = 'credentials.fallback.json';
const KEYRING_FORMAT = 'safeStorage-v1';
const FALLBACK_FORMAT = 'plaintext-fallback-0600-v1';
const O_NOFOLLOW = fs.constants.O_NOFOLLOW ?? 0;

export class CredentialStoreError extends Error {
  /**
   * @param {string} code
   * @param {string} message
   */
  constructor(code, message) {
    super(message);
    this.name = 'CredentialStoreError';
    this.code = code;
  }
}

export function defaultStateDir() {
  return path.join(os.homedir(), '.local', 'share', 'kinevium');
}

function logEvent(logger, level, event, details = {}) {
  if (!logger || typeof logger[level] !== 'function') return;
  try {
    logger[level](event, details);
  } catch {
    // Logging failures must never break credential handling.
  }
}

function hasKineviumSegment(targetPath) {
  return targetPath.split(path.sep).includes('.kinevium');
}

function isWithinPath(candidate, root) {
  const rel = path.relative(root, candidate);
  return rel === '' || (!rel.startsWith('..') && !path.isAbsolute(rel));
}

function realpathDeepestExisting(targetPath) {
  const resolved = path.resolve(targetPath);
  const missing = [];
  let current = resolved;

  while (true) {
    try {
      const real = fs.realpathSync(current);
      return missing.length === 0 ? real : path.join(real, ...missing.reverse());
    } catch (err) {
      if (err?.code !== 'ENOENT' && err?.code !== 'ENOTDIR') {
        throw new CredentialStoreError(
          'state_dir_unresolvable',
          'Could not safely resolve credential storage directory.',
        );
      }
      const parent = path.dirname(current);
      if (parent === current) {
        return resolved;
      }
      missing.push(path.basename(current));
      current = parent;
    }
  }
}

function lstatOrNull(targetPath) {
  try {
    return fs.lstatSync(targetPath);
  } catch (err) {
    if (err?.code === 'ENOENT') return null;
    throw new CredentialStoreError(
      'filesystem_error',
      'Unable to inspect credential storage path.',
    );
  }
}

function validateStateDirLocation(stateDir, workspaceRoots) {
  if (typeof stateDir !== 'string' || stateDir.length === 0 || stateDir.includes('\0')) {
    throw new CredentialStoreError('invalid_state_dir', 'Credential storage path is invalid.');
  }

  const normalizedDir = path.resolve(stateDir);
  if (hasKineviumSegment(normalizedDir)) {
    throw new CredentialStoreError(
      'forbidden_state_dir',
      'Credential storage must never be placed inside a .kinevium/ directory.',
    );
  }

  const existingStat = lstatOrNull(normalizedDir);
  if (existingStat && existingStat.isSymbolicLink()) {
    throw new CredentialStoreError(
      'symlink_rejected',
      'Refusing to use a symbolic link as the credential storage directory.',
    );
  }

  const realDir = realpathDeepestExisting(normalizedDir);
  if (hasKineviumSegment(realDir)) {
    throw new CredentialStoreError(
      'forbidden_state_dir',
      'Credential storage must never resolve inside a .kinevium/ directory.',
    );
  }

  for (const rawRoot of workspaceRoots) {
    if (typeof rawRoot !== 'string' || rawRoot.length === 0 || rawRoot.includes('\0')) continue;
    const normalizedRoot = path.resolve(rawRoot);
    const realRoot = realpathDeepestExisting(normalizedRoot);
    if (isWithinPath(normalizedDir, normalizedRoot) || isWithinPath(realDir, realRoot)) {
      throw new CredentialStoreError(
        'forbidden_state_dir',
        'Credential storage must be strictly outside every workspace directory.',
      );
    }
  }

  return normalizedDir;
}

function assertDirMetadata(stat, expectedUid) {
  if (stat.isSymbolicLink()) {
    throw new CredentialStoreError(
      'symlink_rejected',
      'Refusing to use a symbolic link as the credential storage directory.',
    );
  }
  if (!stat.isDirectory()) {
    throw new CredentialStoreError(
      'not_a_directory',
      'Credential storage path exists and is not a directory.',
    );
  }
  if (typeof expectedUid === 'number' && stat.uid !== expectedUid) {
    throw new CredentialStoreError(
      'wrong_owner',
      'Credential storage directory is not owned by the current user.',
    );
  }
  if ((stat.mode & 0o077) !== 0) {
    throw new CredentialStoreError(
      'unsafe_permissions',
      'Credential storage directory has overly permissive mode; expected 0700.',
    );
  }
}

function assertFileMetadata(stat, expectedUid) {
  if (stat.isSymbolicLink()) {
    throw new CredentialStoreError(
      'symlink_rejected',
      'Refusing to access a symbolic link credential file.',
    );
  }
  if (!stat.isFile()) {
    throw new CredentialStoreError(
      'not_a_file',
      'Credential storage target exists and is not a regular file.',
    );
  }
  if (typeof expectedUid === 'number' && stat.uid !== expectedUid) {
    throw new CredentialStoreError(
      'wrong_owner',
      'Credential file is not owned by the current user.',
    );
  }
  if ((stat.mode & 0o077) !== 0) {
    throw new CredentialStoreError(
      'unsafe_permissions',
      'Credential file has overly permissive mode; expected 0600.',
    );
  }
}

function ensurePrivateDir(stateDir, workspaceRoots, expectedUid, { create }) {
  const normalizedDir = validateStateDirLocation(stateDir, workspaceRoots);
  const stat = lstatOrNull(normalizedDir);

  if (stat === null) {
    if (!create) return null;
    try {
      fs.mkdirSync(normalizedDir, { recursive: true, mode: 0o700 });
      fs.chmodSync(normalizedDir, 0o700);
    } catch {
      throw new CredentialStoreError(
        'dir_create_failed',
        'Failed to create private credential storage directory.',
      );
    }
    const createdStat = lstatOrNull(normalizedDir);
    if (!createdStat) {
      throw new CredentialStoreError(
        'dir_create_failed',
        'Credential storage directory disappeared after creation.',
      );
    }
    assertDirMetadata(createdStat, expectedUid);
    return normalizedDir;
  }

  assertDirMetadata(stat, expectedUid);
  return normalizedDir;
}

function readPrivateFileUtf8(filePath, expectedUid) {
  const preStat = lstatOrNull(filePath);
  if (!preStat) return null;
  assertFileMetadata(preStat, expectedUid);

  let fd;
  try {
    fd = fs.openSync(filePath, fs.constants.O_RDONLY | O_NOFOLLOW);
  } catch (err) {
    if (err?.code === 'ELOOP') {
      throw new CredentialStoreError(
        'symlink_rejected',
        'Refusing to open a symbolic link credential file.',
      );
    }
    throw new CredentialStoreError('read_failed', 'Failed to open credential file.');
  }

  try {
    const fdStat = fs.fstatSync(fd);
    assertFileMetadata(fdStat, expectedUid);
    return fs.readFileSync(fd, 'utf8');
  } finally {
    fs.closeSync(fd);
  }
}

function fsyncDirectoryBestEffort(dirPath) {
  let dirFd;
  try {
    dirFd = fs.openSync(dirPath, fs.constants.O_RDONLY | O_NOFOLLOW);
    fs.fsyncSync(dirFd);
  } catch {
    // Some filesystems do not support fsync on directory descriptors.
  } finally {
    if (dirFd !== undefined) {
      try {
        fs.closeSync(dirFd);
      } catch {
        // Ignore close error on best-effort directory fsync.
      }
    }
  }
}

function writePrivateFileAtomic(stateDir, workspaceRoots, filePath, content, expectedUid) {
  ensurePrivateDir(stateDir, workspaceRoots, expectedUid, { create: true });

  const existingStat = lstatOrNull(filePath);
  if (existingStat !== null) {
    assertFileMetadata(existingStat, expectedUid);
  }

  const tmpName = `.tmp-${path.basename(filePath)}-${crypto.randomBytes(12).toString('hex')}`;
  const tmpPath = path.join(stateDir, tmpName);
  const buffer = Buffer.from(content, 'utf8');
  let fd;
  let renamed = false;

  try {
    fd = fs.openSync(
      tmpPath,
      fs.constants.O_WRONLY | fs.constants.O_CREAT | fs.constants.O_EXCL | O_NOFOLLOW,
      0o600,
    );
    let offset = 0;
    while (offset < buffer.length) {
      offset += fs.writeSync(fd, buffer, offset, buffer.length - offset);
    }
    fs.fchmodSync(fd, 0o600);
    fs.fsyncSync(fd);
    fs.closeSync(fd);
    fd = undefined;

    // Re-check target immediately before atomic replace to narrow any race window.
    const latestStat = lstatOrNull(filePath);
    if (latestStat !== null) {
      assertFileMetadata(latestStat, expectedUid);
    }
    fs.renameSync(tmpPath, filePath);
    renamed = true;
    fsyncDirectoryBestEffort(stateDir);
  } catch (err) {
    if (err instanceof CredentialStoreError) throw err;
    throw new CredentialStoreError('write_failed', 'Failed to persist credential file atomically.');
  } finally {
    if (fd !== undefined) {
      try {
        fs.closeSync(fd);
      } catch {
        // Ignore close failure during error cleanup.
      }
    }
    if (!renamed) {
      try {
        fs.unlinkSync(tmpPath);
      } catch {
        // Temp file may not have been created yet.
      }
    }
  }
}

function wipeAndUnlinkPrivateFile(filePath, expectedUid) {
  const preStat = lstatOrNull(filePath);
  if (!preStat) return;
  assertFileMetadata(preStat, expectedUid);

  let fd;
  try {
    fd = fs.openSync(filePath, fs.constants.O_WRONLY | O_NOFOLLOW);
    const fdStat = fs.fstatSync(fd);
    assertFileMetadata(fdStat, expectedUid);
    if (fdStat.size > 0) {
      const zeros = Buffer.alloc(Math.min(fdStat.size, 65536), 0);
      let remaining = fdStat.size;
      let position = 0;
      while (remaining > 0) {
        const chunk = Math.min(remaining, zeros.length);
        const written = fs.writeSync(fd, zeros, 0, chunk, position);
        position += written;
        remaining -= written;
      }
      fs.fsyncSync(fd);
    }
  } catch (err) {
    if (err instanceof CredentialStoreError) throw err;
    // If overwrite fails, still proceed to unlink so plaintext does not linger.
  } finally {
    if (fd !== undefined) {
      try {
        fs.closeSync(fd);
      } catch {
        // Ignore close failure before unlink.
      }
    }
  }

  fs.unlinkSync(filePath);
  fsyncDirectoryBestEffort(path.dirname(filePath));
}

function parseEntriesObject(raw) {
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) {
    throw new CredentialStoreError('corrupt_store', 'Credential store payload is invalid.');
  }
  const entries = new Map();
  for (const [k, v] of Object.entries(raw)) {
    if (typeof k !== 'string' || k.length === 0 || typeof v !== 'string') {
      throw new CredentialStoreError('corrupt_store', 'Credential store entry is invalid.');
    }
    entries.set(k, v);
  }
  return entries;
}

function serializeEntriesMap(entries) {
  const obj = {};
  for (const [k, v] of entries.entries()) {
    obj[k] = v;
  }
  return JSON.stringify(obj);
}

function assertValidKeyAndValue(key, value, requireValue = true) {
  if (typeof key !== 'string' || key.length === 0 || key.includes('\0')) {
    throw new CredentialStoreError('invalid_key', 'Credential key must be a non-empty string.');
  }
  if (requireValue && typeof value !== 'string') {
    throw new CredentialStoreError('invalid_value', 'Credential value must be a string.');
  }
}

function mapsEqualExact(a, b) {
  if (a.size !== b.size) return false;
  for (const [key, expected] of a.entries()) {
    if (!b.has(key)) return false;
    const expectedBuf = Buffer.from(expected, 'utf8');
    const actualBuf = Buffer.from(b.get(key), 'utf8');
    if (expectedBuf.length !== actualBuf.length) return false;
    if (!crypto.timingSafeEqual(expectedBuf, actualBuf)) return false;
  }
  return true;
}

/**
 * Create a main-process credential store obeying design §9.4, D58, and D71.
 *
 * @param {object} options
 * @param {object | null | undefined} options.safeStorage Electron safeStorage (or test double).
 * @param {string} [options.stateDir] Private directory outside all workspaces.
 * @param {string[]} [options.workspaceRoots] Active/known workspace roots to forbid.
 * @param {number | undefined} [options.uid] Expected owner UID (defaults to process.getuid()).
 * @param {object | null} [options.logger] Optional logger receiving event names/codes only.
 * @param {string} [options.platform] Platform override for tests (defaults to process.platform).
 */
export function createCredentialStore({
  safeStorage = null,
  stateDir = defaultStateDir(),
  workspaceRoots = [],
  uid = typeof process.getuid === 'function' ? process.getuid() : undefined,
  logger = null,
  platform = process.platform,
} = {}) {
  const normalizedStateDir =
    typeof stateDir === 'string' && stateDir.length > 0 && !stateDir.includes('\0')
      ? path.resolve(stateDir)
      : stateDir;
  const keyringFile =
    typeof normalizedStateDir === 'string'
      ? path.join(normalizedStateDir, KEYRING_FILENAME)
      : KEYRING_FILENAME;
  const fallbackFile =
    typeof normalizedStateDir === 'string'
      ? path.join(normalizedStateDir, FALLBACK_FILENAME)
      : FALLBACK_FILENAME;

  /** @type {'keyring' | 'keyring_locked' | 'session_only' | 'fallback_file'} */
  let mode = 'session_only';
  let backend = 'unavailable';
  let keyringAvailable = false;
  let existingKeyringStore = false;
  let fallbackFilePresent = false;
  let errorCode = null;

  /** @type {Map<string, string>} */
  let keyringEntries = new Map();
  /** @type {Map<string, string>} */
  let fallbackEntries = new Map();
  /** @type {Map<string, string>} */
  const sessionEntries = new Map();

  function inspectBackend() {
    if (!safeStorage) {
      return { available: false, backend: 'unavailable', reason: 'safe_storage_missing' };
    }
    let selected = 'unknown';
    if (typeof safeStorage.getSelectedStorageBackend === 'function') {
      try {
        const raw = safeStorage.getSelectedStorageBackend();
        selected = typeof raw === 'string' && raw.length > 0 ? raw : 'unknown';
      } catch {
        return { available: false, backend: 'unknown', reason: 'backend_probe_failed' };
      }
    }
    // Treat basic_text as unavailable unconditionally (design §9.4, D71).
    if (selected === 'basic_text') {
      return { available: false, backend: selected, reason: 'basic_text_rejected' };
    }
    if (platform === 'linux' && !SUPPORTED_LINUX_BACKENDS.has(selected)) {
      return { available: false, backend: selected, reason: 'unsupported_backend' };
    }
    let available = false;
    try {
      available =
        typeof safeStorage.isEncryptionAvailable === 'function' &&
        Boolean(safeStorage.isEncryptionAvailable());
    } catch {
      return { available: false, backend: selected, reason: 'availability_probe_failed' };
    }
    if (!available) {
      return { available: false, backend: selected, reason: 'encryption_unavailable' };
    }
    return { available: true, backend: selected, reason: null };
  }

  function encryptEntries(entries) {
    if (
      !safeStorage ||
      typeof safeStorage.encryptString !== 'function'
    ) {
      throw new CredentialStoreError('keyring_unavailable', 'Verified keyring is unavailable.');
    }
    const serialized = serializeEntriesMap(entries);
    let encrypted;
    try {
      encrypted = safeStorage.encryptString(serialized);
    } catch {
      throw new CredentialStoreError(
        'keyring_locked',
        'System keyring refused encryption; it may be locked or unavailable.',
      );
    }
    if (!Buffer.isBuffer(encrypted) && !(encrypted instanceof Uint8Array)) {
      throw new CredentialStoreError(
        'encryption_failed',
        'System keyring returned an unexpected ciphertext payload.',
      );
    }
    const buf = Buffer.from(encrypted);
    if (buf.length === 0) {
      throw new CredentialStoreError(
        'encryption_failed',
        'System keyring returned an empty ciphertext payload.',
      );
    }
    return JSON.stringify({
      version: 1,
      format: KEYRING_FORMAT,
      backend,
      ciphertext: buf.toString('base64'),
    });
  }

  function decryptPayload(rawJson) {
    let parsed;
    try {
      parsed = JSON.parse(rawJson);
    } catch {
      throw new CredentialStoreError('corrupt_store', 'Encrypted credential store is corrupt.');
    }
    if (
      !parsed ||
      typeof parsed !== 'object' ||
      parsed.format !== KEYRING_FORMAT ||
      typeof parsed.ciphertext !== 'string' ||
      parsed.ciphertext.length === 0
    ) {
      throw new CredentialStoreError('corrupt_store', 'Encrypted credential store format mismatch.');
    }
    if (!safeStorage || typeof safeStorage.decryptString !== 'function') {
      throw new CredentialStoreError('keyring_locked', 'System keyring is unavailable.');
    }
    let plaintext;
    try {
      plaintext = safeStorage.decryptString(Buffer.from(parsed.ciphertext, 'base64'));
    } catch {
      throw new CredentialStoreError(
        'keyring_locked',
        'Unable to unlock or decrypt the existing keyring-protected credential store.',
      );
    }
    if (typeof plaintext !== 'string') {
      throw new CredentialStoreError(
        'corrupt_store',
        'System keyring returned an invalid plaintext payload.',
      );
    }
    let entriesObj;
    try {
      entriesObj = JSON.parse(plaintext);
    } catch {
      throw new CredentialStoreError(
        'corrupt_store',
        'Decrypted credential store payload is corrupt.',
      );
    }
    return parseEntriesObject(entriesObj);
  }

  function loadFallbackPayload(rawJson) {
    let parsed;
    try {
      parsed = JSON.parse(rawJson);
    } catch {
      throw new CredentialStoreError('corrupt_store', 'Fallback credential store is corrupt.');
    }
    if (!parsed || typeof parsed !== 'object' || parsed.format !== FALLBACK_FORMAT) {
      throw new CredentialStoreError('corrupt_store', 'Fallback credential store format mismatch.');
    }
    return parseEntriesObject(parsed.entries);
  }

  function serializeFallbackPayload(entries) {
    const obj = {};
    for (const [k, v] of entries.entries()) {
      obj[k] = v;
    }
    return JSON.stringify({
      version: 1,
      format: FALLBACK_FORMAT,
      entries: obj,
    });
  }

  function initialize() {
    const probe = inspectBackend();
    backend = probe.backend;
    keyringAvailable = probe.available;
    errorCode = null;
    existingKeyringStore = false;
    fallbackFilePresent = false;
    keyringEntries = new Map();
    fallbackEntries = new Map();

    // Read-only probe: never create directories or files during initialization.
    let dirReady = false;
    try {
      const existingDir = ensurePrivateDir(normalizedStateDir, workspaceRoots, uid, {
        create: false,
      });
      dirReady = existingDir !== null;
    } catch (err) {
      errorCode = err instanceof CredentialStoreError ? err.code : 'filesystem_error';
      logEvent(logger, 'warn', 'credential_state_dir_rejected', { code: errorCode });
      // The directory is refused, but a fallback file inside it must still be reported.
      try {
        fallbackFilePresent = lstatOrNull(fallbackFile) !== null;
      } catch {
        // Not readable for this user either.
      }
    }

    if (dirReady) {
      const kStat = lstatOrNull(keyringFile);
      const fStat = lstatOrNull(fallbackFile);
      existingKeyringStore = kStat !== null;
      fallbackFilePresent = fStat !== null;

      if (existingKeyringStore) {
        if (!keyringAvailable) {
          // D71: never downgrade an existing keyring-protected store.
          mode = 'keyring_locked';
          errorCode = probe.reason ?? 'keyring_locked';
          logEvent(logger, 'warn', 'credential_keyring_locked', { backend, code: errorCode });
          return;
        }
        try {
          const rawKeyring = readPrivateFileUtf8(keyringFile, uid);
          keyringEntries = decryptPayload(rawKeyring ?? '');
          mode = 'keyring';
          return;
        } catch (err) {
          const code = err instanceof CredentialStoreError ? err.code : 'keyring_locked';
          errorCode = code;
          mode = 'keyring_locked';
          logEvent(logger, 'warn', 'credential_keyring_unlock_failed', { backend, code });
          return;
        }
      }

      if (fallbackFilePresent) {
        try {
          const rawFallback = readPrivateFileUtf8(fallbackFile, uid);
          fallbackEntries = loadFallbackPayload(rawFallback ?? '');
          mode = 'fallback_file';
          logEvent(logger, 'warn', 'credential_fallback_active', {
            keyringAvailable,
            backend,
          });
          return;
        } catch (err) {
          errorCode = err instanceof CredentialStoreError ? err.code : 'fallback_rejected';
          mode = 'session_only';
          logEvent(logger, 'warn', 'credential_fallback_rejected', { code: errorCode });
          return;
        }
      }
    }

    if (keyringAvailable) {
      mode = 'keyring';
      return;
    }

    // Default when keyring is unavailable or basic_text: session-only memory, zero disk writes.
    mode = 'session_only';
    errorCode = probe.reason;
    logEvent(logger, 'info', 'credential_session_only_default', { backend, code: errorCode });
  }

  initialize();

  function getStatus() {
    const fallbackMigrationAvailable =
      fallbackFilePresent && keyringAvailable && mode !== 'keyring_locked';
    const availableActions = [];
    if (mode === 'keyring_locked') {
      availableActions.push('retry_keyring', 'session_only');
    } else if (mode === 'session_only' && !keyringAvailable && !existingKeyringStore) {
      availableActions.push('session_only', 'enable_fallback_file');
      if (SUPPORTED_LINUX_BACKENDS.has(backend)) {
        // A real keyring is selected but locked or not running: retry before using plaintext.
        availableActions.push('retry_keyring');
      }
    }
    if (fallbackMigrationAvailable) {
      availableActions.push('migrate_fallback_to_keyring');
    }
    let warning = null;
    if (fallbackFilePresent) {
      warning = mode === 'fallback_file' ? FALLBACK_WARNING_TEXT : LEFTOVER_FALLBACK_WARNING_TEXT;
    }
    return Object.freeze({
      mode,
      backend,
      keyringAvailable,
      existingKeyringStore,
      fallbackFilePresent,
      // The warning follows the file, not the mode: plaintext on disk is always reported.
      fallbackWarningActive: fallbackFilePresent,
      fallbackMigrationAvailable,
      warning,
      stateDir: normalizedStateDir,
      errorCode,
      availableActions: Object.freeze(availableActions),
    });
  }

  function activeMapForRead() {
    if (mode === 'keyring_locked') {
      throw new CredentialStoreError(
        'keyring_locked',
        'Credential store is locked. Unlock and retry, or switch to session-only mode.',
      );
    }
    if (mode === 'keyring') return keyringEntries;
    if (mode === 'fallback_file') return fallbackEntries;
    return sessionEntries;
  }

  function get(key) {
    assertValidKeyAndValue(key, undefined, false);
    return activeMapForRead().get(key);
  }

  function has(key) {
    assertValidKeyAndValue(key, undefined, false);
    return activeMapForRead().has(key);
  }

  function keys() {
    return Array.from(activeMapForRead().keys()).sort();
  }

  function set(key, value) {
    assertValidKeyAndValue(key, value, true);

    if (mode === 'keyring_locked') {
      throw new CredentialStoreError(
        'keyring_locked',
        'Credential store is locked. Unlock and retry, or switch to session-only mode.',
      );
    }

    if (mode === 'session_only') {
      sessionEntries.set(key, value);
      return;
    }

    if (mode === 'fallback_file') {
      ensurePrivateDir(normalizedStateDir, workspaceRoots, uid, { create: true });
      const next = new Map(fallbackEntries);
      next.set(key, value);
      writePrivateFileAtomic(
        normalizedStateDir,
        workspaceRoots,
        fallbackFile,
        serializeFallbackPayload(next),
        uid,
      );
      fallbackEntries = next;
      fallbackFilePresent = true;
      return;
    }

    // Verified keyring mode.
    const probe = inspectBackend();
    backend = probe.backend;
    keyringAvailable = probe.available;
    if (!probe.available) {
      errorCode = probe.reason ?? 'keyring_locked';
      if (existingKeyringStore || lstatOrNull(keyringFile) !== null) {
        existingKeyringStore = true;
        mode = 'keyring_locked';
      } else {
        mode = 'session_only';
      }
      logEvent(logger, 'warn', 'credential_keyring_unavailable_on_write', {
        backend,
        code: errorCode,
      });
      throw new CredentialStoreError(
        'keyring_locked',
        'System keyring became unavailable; refusing to downgrade to plaintext storage.',
      );
    }

    ensurePrivateDir(normalizedStateDir, workspaceRoots, uid, { create: true });
    const next = new Map(keyringEntries);
    next.set(key, value);
    let payload;
    try {
      payload = encryptEntries(next);
    } catch (err) {
      errorCode = err instanceof CredentialStoreError ? err.code : 'keyring_locked';
      if (existingKeyringStore || lstatOrNull(keyringFile) !== null) {
        existingKeyringStore = true;
      }
      mode = 'keyring_locked';
      logEvent(logger, 'warn', 'credential_keyring_encrypt_failed', {
        backend,
        code: errorCode,
      });
      throw err instanceof CredentialStoreError
        ? err
        : new CredentialStoreError('keyring_locked', 'System keyring encryption failed.');
    }

    writePrivateFileAtomic(normalizedStateDir, workspaceRoots, keyringFile, payload, uid);
    keyringEntries = next;
    existingKeyringStore = true;
    errorCode = null;
  }

  function remove(key) {
    assertValidKeyAndValue(key, undefined, false);

    if (mode === 'keyring_locked') {
      throw new CredentialStoreError(
        'keyring_locked',
        'Credential store is locked. Unlock and retry, or switch to session-only mode.',
      );
    }

    if (mode === 'session_only') {
      return sessionEntries.delete(key);
    }

    if (mode === 'fallback_file') {
      if (!fallbackEntries.has(key)) return false;
      const next = new Map(fallbackEntries);
      next.delete(key);
      writePrivateFileAtomic(
        normalizedStateDir,
        workspaceRoots,
        fallbackFile,
        serializeFallbackPayload(next),
        uid,
      );
      fallbackEntries = next;
      return true;
    }

    if (!keyringEntries.has(key)) return false;
    const next = new Map(keyringEntries);
    next.delete(key);
    const payload = encryptEntries(next);
    writePrivateFileAtomic(normalizedStateDir, workspaceRoots, keyringFile, payload, uid);
    keyringEntries = next;
    return true;
  }

  function useSessionOnly() {
    mode = 'session_only';
    logEvent(logger, 'info', 'credential_switched_session_only', {
      existingKeyringStore,
      fallbackFilePresent,
    });
    return getStatus();
  }

  function retryKeyring() {
    const probe = inspectBackend();
    backend = probe.backend;
    keyringAvailable = probe.available;

    if (!probe.available) {
      errorCode = probe.reason ?? 'keyring_unavailable';
      if (existingKeyringStore) {
        mode = 'keyring_locked';
      }
      logEvent(logger, 'warn', 'credential_keyring_retry_failed', {
        backend,
        code: errorCode,
      });
      return getStatus();
    }

    const dir = ensurePrivateDir(normalizedStateDir, workspaceRoots, uid, { create: false });
    if (dir !== null && lstatOrNull(keyringFile) !== null) {
      existingKeyringStore = true;
      try {
        const rawKeyring = readPrivateFileUtf8(keyringFile, uid);
        keyringEntries = decryptPayload(rawKeyring ?? '');
        mode = 'keyring';
        errorCode = null;
        logEvent(logger, 'info', 'credential_keyring_unlocked', { backend });
      } catch (err) {
        errorCode = err instanceof CredentialStoreError ? err.code : 'keyring_locked';
        mode = 'keyring_locked';
        logEvent(logger, 'warn', 'credential_keyring_unlock_failed', {
          backend,
          code: errorCode,
        });
      }
      return getStatus();
    }

    if (fallbackFilePresent) {
      // Keep fallback warning active until the user explicitly migrates it.
      errorCode = null;
      return getStatus();
    }

    mode = 'keyring';
    errorCode = null;
    logEvent(logger, 'info', 'credential_keyring_ready', { backend });
    return getStatus();
  }

  function enableFallbackFile({ consentGiven = false } = {}) {
    if (consentGiven !== true) {
      throw new CredentialStoreError(
        'consent_required',
        'Explicit informed consent is required before enabling local 0600 fallback file storage.',
      );
    }

    // Validate path containment and directory metadata before checking/creating any file.
    ensurePrivateDir(normalizedStateDir, workspaceRoots, uid, { create: false });

    if (existingKeyringStore || mode === 'keyring_locked' || lstatOrNull(keyringFile) !== null) {
      existingKeyringStore = true;
      throw new CredentialStoreError(
        'keyring_downgrade_refused',
        'Refusing to downgrade an existing keyring-protected credential store to a fallback file.',
      );
    }

    if (mode === 'keyring' && keyringAvailable) {
      throw new CredentialStoreError(
        'keyring_available',
        'A verified system keyring is available; fallback file storage is not permitted.',
      );
    }

    const next = new Map(fallbackEntries);
    const existingRaw = readPrivateFileUtf8(fallbackFile, uid);
    if (existingRaw !== null) {
      const diskEntries = loadFallbackPayload(existingRaw);
      for (const [k, v] of diskEntries.entries()) {
        next.set(k, v);
      }
    }
    for (const [k, v] of sessionEntries.entries()) {
      next.set(k, v);
    }

    writePrivateFileAtomic(
      normalizedStateDir,
      workspaceRoots,
      fallbackFile,
      serializeFallbackPayload(next),
      uid,
    );

    fallbackEntries = next;
    mode = 'fallback_file';
    fallbackFilePresent = true;
    errorCode = null;
    logEvent(logger, 'warn', 'credential_fallback_enabled', { backend });

    return {
      warning: FALLBACK_WARNING_TEXT,
      path: fallbackFile,
      status: getStatus(),
    };
  }

  function migrateFallbackToKeyring() {
    const probe = inspectBackend();
    backend = probe.backend;
    keyringAvailable = probe.available;
    if (!probe.available) {
      throw new CredentialStoreError(
        'keyring_unavailable',
        'Cannot migrate fallback credentials until a verified system keyring is available.',
      );
    }

    ensurePrivateDir(normalizedStateDir, workspaceRoots, uid, { create: false });
    const rawFallback = readPrivateFileUtf8(fallbackFile, uid);
    if (rawFallback === null) {
      fallbackFilePresent = false;
      throw new CredentialStoreError(
        'fallback_missing',
        'No fallback credential file exists to migrate.',
      );
    }

    const entriesFromFallback = loadFallbackPayload(rawFallback);
    const merged = new Map();
    const rawExistingKeyring = readPrivateFileUtf8(keyringFile, uid);
    if (rawExistingKeyring !== null) {
      const existing = decryptPayload(rawExistingKeyring);
      for (const [k, v] of existing.entries()) {
        merged.set(k, v);
      }
    }
    for (const [k, v] of entriesFromFallback.entries()) {
      merged.set(k, v);
    }

    const encryptedPayload = encryptEntries(merged);

    // Pre-verify round-trip decryption before touching the keyring store on disk.
    let preVerified;
    try {
      preVerified = decryptPayload(encryptedPayload);
    } catch {
      throw new CredentialStoreError(
        'migration_verification_failed',
        'Round-trip verification of migrated keyring store failed; fallback file retained.',
      );
    }
    if (!mapsEqualExact(merged, preVerified)) {
      throw new CredentialStoreError(
        'migration_verification_failed',
        'Migrated keyring entries did not match fallback entries; fallback file retained.',
      );
    }

    const hadExistingKeyring = rawExistingKeyring !== null;
    writePrivateFileAtomic(normalizedStateDir, workspaceRoots, keyringFile, encryptedPayload, uid);

    // Post-write readback verification before deleting fallback file.
    let verifiedEntries;
    try {
      const readback = readPrivateFileUtf8(keyringFile, uid);
      verifiedEntries = decryptPayload(readback ?? '');
    } catch {
      if (!hadExistingKeyring) {
        try {
          fs.unlinkSync(keyringFile);
        } catch {
          // Best-effort cleanup of newly created unverified keyring file.
        }
      }
      throw new CredentialStoreError(
        'migration_verification_failed',
        'Round-trip verification of migrated keyring store failed; fallback file retained.',
      );
    }
    if (!mapsEqualExact(merged, verifiedEntries)) {
      if (!hadExistingKeyring) {
        try {
          fs.unlinkSync(keyringFile);
        } catch {
          // Best-effort cleanup of newly created unverified keyring file.
        }
      }
      throw new CredentialStoreError(
        'migration_verification_failed',
        'Migrated keyring entries did not match fallback entries; fallback file retained.',
      );
    }

    wipeAndUnlinkPrivateFile(fallbackFile, uid);

    keyringEntries = merged;
    fallbackEntries = new Map();
    existingKeyringStore = true;
    fallbackFilePresent = false;
    mode = 'keyring';
    errorCode = null;
    logEvent(logger, 'info', 'credential_fallback_migrated', {
      backend,
      migratedCount: entriesFromFallback.size,
    });

    return {
      migrated: true,
      migratedCount: entriesFromFallback.size,
      status: getStatus(),
    };
  }

  return Object.freeze({
    getStatus,
    get,
    has,
    keys,
    set,
    delete: remove,
    useSessionOnly,
    retryKeyring,
    enableFallbackFile,
    migrateFallbackToKeyring,
  });
}
