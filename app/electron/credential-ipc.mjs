// IPC surface for the main-process credential store (design §9.4, D58, D71).
// Pure Node: electron objects (ipcMain, dialog, webContents) are injected so this is unit-testable.
//
// Invariants:
// - Secret VALUES never cross IPC towards the renderer; only a sanitised status does.
// - Fallback-file consent is obtained by the MAIN process (native dialog); the renderer cannot
//   forge it. Without confirmed consent no fallback file is ever written (D71).
// - Every handler validates the sender: only the app's own main window / main frame.
import { CredentialStoreError } from './credentials.mjs';

export const CREDENTIAL_CHANNELS = Object.freeze({
  status: 'credentials:status',
  set: 'credentials:set',
  enableFallbackWithConsent: 'credentials:enable-fallback-with-consent',
  migrateToKeyring: 'credentials:migrate-to-keyring',
  retryKeyring: 'credentials:retry-keyring',
  useSessionOnly: 'credentials:use-session-only',
});

const KEY_PATTERN = /^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$/;
const MAX_VALUE_LENGTH = 16 * 1024;

/**
 * Reduce the store status to non-secret fields the renderer may see.
 * `state` is the user-facing summary: keyring | locked | session-only | fallback | unavailable.
 */
export function sanitizeStatus(status) {
  let state;
  switch (status.mode) {
    case 'keyring':
      state = 'keyring';
      break;
    case 'keyring_locked':
      state = 'locked';
      break;
    case 'fallback_file':
      state = 'fallback';
      break;
    default:
      state = status.backend === 'unavailable' ? 'unavailable' : 'session-only';
  }
  return {
    state,
    backend: String(status.backend),
    keyringAvailable: status.keyringAvailable === true,
    fallbackFilePresent: status.fallbackFilePresent === true,
    fallbackWarningActive: status.fallbackWarningActive === true,
    fallbackMigrationAvailable: status.fallbackMigrationAvailable === true,
    warning: typeof status.warning === 'string' ? status.warning : null,
    errorCode: typeof status.errorCode === 'string' ? status.errorCode : null,
    availableActions: [...(status.availableActions ?? [])],
  };
}

function failure(err) {
  const code = err instanceof CredentialStoreError ? err.code : 'internal_error';
  return { ok: false, code };
}

/**
 * Only the app's own main window and its top-level frame, loaded from the app's own content,
 * may call credential channels.
 *
 * @param {object} event ipcMain invoke event
 * @param {{ getMainWebContents: () => object | null, devServerUrl?: string | undefined }} opts
 */
export function isTrustedSender(event, { getMainWebContents, devServerUrl }) {
  const expected = getMainWebContents();
  if (!expected || !event || event.sender !== expected) return false;
  const frame = event.senderFrame;
  if (!frame || frame !== expected.mainFrame) return false;
  const url = typeof frame.url === 'string' ? frame.url : '';
  return devServerUrl ? url.startsWith(devServerUrl) : url.startsWith('file://');
}

/**
 * @param {object} deps
 * @param {{ handle: (channel: string, fn: Function) => void }} deps.ipcMain
 * @param {object | null} deps.store credential store (null when it could not be created)
 * @param {(event: object) => boolean} deps.isTrusted
 * @param {() => Promise<boolean>} deps.confirmFallback main-process consent prompt
 */
export function registerCredentialIpc({ ipcMain, store, isTrusted, confirmFallback }) {
  const guard = (handler) => async (event, ...args) => {
    if (!isTrusted(event)) {
      throw new Error('untrusted_sender');
    }
    if (!store) {
      return { ok: false, code: 'store_unavailable' };
    }
    try {
      return await handler(...args);
    } catch (err) {
      return failure(err);
    }
  };

  ipcMain.handle(
    CREDENTIAL_CHANNELS.status,
    guard(() => ({ ok: true, status: sanitizeStatus(store.getStatus()) })),
  );

  ipcMain.handle(
    CREDENTIAL_CHANNELS.set,
    guard((key, value) => {
      if (typeof key !== 'string' || !KEY_PATTERN.test(key)) {
        return { ok: false, code: 'invalid_key' };
      }
      if (typeof value !== 'string' || value.length === 0 || value.length > MAX_VALUE_LENGTH) {
        return { ok: false, code: 'invalid_value' };
      }
      store.set(key, value);
      return { ok: true, status: sanitizeStatus(store.getStatus()) };
    }),
  );

  ipcMain.handle(
    CREDENTIAL_CHANNELS.enableFallbackWithConsent,
    guard(async () => {
      const status = store.getStatus();
      if (!status.availableActions.includes('enable_fallback_file')) {
        return { ok: false, code: 'fallback_not_available' };
      }
      // Consent is gathered here, in the main process; renderer arguments are ignored.
      const consented = await confirmFallback();
      if (consented !== true) {
        return { ok: false, code: 'consent_required' };
      }
      const result = store.enableFallbackFile({ consentGiven: true });
      return { ok: true, status: sanitizeStatus(result.status) };
    }),
  );

  ipcMain.handle(
    CREDENTIAL_CHANNELS.migrateToKeyring,
    guard(() => {
      const result = store.migrateFallbackToKeyring();
      return { ok: true, status: sanitizeStatus(result.status) };
    }),
  );

  ipcMain.handle(
    CREDENTIAL_CHANNELS.retryKeyring,
    guard(() => ({ ok: true, status: sanitizeStatus(store.retryKeyring()) })),
  );

  ipcMain.handle(
    CREDENTIAL_CHANNELS.useSessionOnly,
    guard(() => ({ ok: true, status: sanitizeStatus(store.useSessionOnly()) })),
  );
}
