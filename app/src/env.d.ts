/// <reference types="svelte" />

// API exposed by electron/preload.cjs through contextBridge. Keep it minimal.
interface KineviumBridge {
  versions: {
    electron: string;
    chrome: string;
    node: string;
  };
}

interface Window {
  kinevium?: KineviumBridge;
}
