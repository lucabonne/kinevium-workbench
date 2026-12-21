/// <reference types="svelte" />

import type { SafeCoreStatus } from './lib/core-client';
import type { CoreToAppMessage } from './lib/protocol';

declare global {
  type CredentialState = 'keyring' | 'locked' | 'session-only' | 'fallback' | 'unavailable';

  interface CredentialStatus {
    state: CredentialState;
    backend: string;
    keyringAvailable: boolean;
    fallbackFilePresent: boolean;
    fallbackWarningActive: boolean;
    fallbackMigrationAvailable: boolean;
    warning: string | null;
    errorCode: string | null;
    availableActions: string[];
  }

  /** Secret values are never returned: results carry only a sanitised status or an error code. */
  type CredentialResult =
    | { ok: true; status: CredentialStatus }
    | { ok: false; code: string };

  interface CredentialsBridge {
    status: () => Promise<CredentialResult>;
    set: (key: string, value: string) => Promise<CredentialResult>;
    enableFallbackWithConsent: () => Promise<CredentialResult>;
    migrateToKeyring: () => Promise<CredentialResult>;
    retryKeyring: () => Promise<CredentialResult>;
    useSessionOnly: () => Promise<CredentialResult>;
  }

  interface KineviumBridge {
    versions: {
      electron: string;
      chrome: string;
      node: string;
    };
    credentials: CredentialsBridge;
    getCoreStatus: () => Promise<SafeCoreStatus>;
    reconnectCore: () => Promise<SafeCoreStatus>;
    openOfflineDemo: () => Promise<SafeCoreStatus>;
    requestSnapshot: () => Promise<boolean>;
    onCoreStatus: (callback: (status: SafeCoreStatus) => void) => () => void;
    onCoreMessage: (callback: (msg: CoreToAppMessage) => void) => () => void;
  }

  interface Window {
    kinevium?: KineviumBridge;
  }
}

export {};
