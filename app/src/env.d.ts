/// <reference types="svelte" />

import type { SafeCoreStatus } from './lib/core-client';
import type { CoreToAppMessage } from './lib/protocol';

declare global {
  interface KineviumBridge {
    versions: {
      electron: string;
      chrome: string;
      node: string;
    };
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
