# Electron and IPC review (draft for sign-off)

Design §17.2 checklist item 7, §9.4 and §12. Dated 2026-12-22. Written by Claude Code, which also
wrote part of the reviewed code, so this is **not an independent review**. It counts only once a
maintainer has checked it and signed below.

Scope: `app/electron/`, the preload bridge, the page's Content Security Policy (CSP) and the
packaged Linux app. Electron 42.11.16. Out of scope: the Python core and the agent.

## Result

No open finding blocks Phase 0. Five problems were found and fixed. Six observations remain; none
exposes a secret or a privileged action today.

## What the page can call

The page runs sandboxed, with context isolation and without Node. `window.kinevium` is its only way
to the main process. There is no generic `send` or `invoke`.

| Channel | Input from the page | Effect | Can it return a secret? |
|---|---|---|---|
| `core:get-status` | none | Reads the connection status and model | No. The launch token is never part of the status |
| `core:reconnect` | none | Restarts the core session | No |
| `core:open-offline-demo` | none | Starts the core in offline mode | No |
| `core:request-snapshot` | none | Asks the core for a new snapshot | No |
| `credentials:status` | none | Reads a sanitised status | No. The storage path is left out too |
| `credentials:set` | key (pattern checked), value (1 to 16384 characters) | Stores a credential | No |
| `credentials:enable-fallback-with-consent` | ignored | Asks the user in a native dialog, then may create the fallback file | No |
| `credentials:migrate-to-keyring` | none | Moves the fallback file into the keyring | No |
| `credentials:retry-keyring` | none | Checks the keyring again; may offer a restart in a native dialog | No |
| `credentials:use-session-only` | none | Switches to memory-only storage | No |

Two channels go to the page: `core:status` and `core:message`. Both carry data already parsed and
checked by the main process.

There is no channel that reads a credential, runs a command, opens a file or sends a mutating
command to the core.

## Checks

| Control | Verified by | Result |
|---|---|---|
| Isolation, sandbox, no Node in the page | `app/e2e/launch.e2e.mjs::opens one hardened window with the preload bridge and no Node in the renderer` | Holds in the running app |
| The bridge exposes only the reviewed functions | `app/test/electron-config.test.mjs::preload exposes exactly the reviewed bridge API and nothing raw` | Holds |
| Every channel checks its caller | `app/e2e/launch.e2e.mjs::refuses core and credential calls from any window but the main one` | Holds (fixed in this review) |
| New windows and navigation | `app/e2e/launch.e2e.mjs::denies new windows and navigation away from the app` | Denied; `http` and `https` links open in the system browser |
| Other local files, web permissions | `app/e2e/launch.e2e.mjs::denies web permissions and navigation to other local files` | Denied (fixed in this review) |
| CSP blocks inline scripts | `app/e2e/launch.e2e.mjs::enforces the CSP and logs no renderer or main-process errors` | Holds |
| Fallback consent cannot come from the page | `app/test/credential-ipc.test.mjs::no fallback file is written without explicit main-process consent` | Holds |
| Real keyring: healthy, locked, absent, `basic_text` | `app/e2e/keyring.e2e.mjs` | Holds with a real `gnome-keyring-daemon` |
| Core launch token | Read in `app/electron/core-manager.mjs` | 192 random bits per launch, sent over stdin, never in the arguments. The core must listen on `127.0.0.1` |
| HTML injection sinks | Search of `app/src` for `{@html`, `innerHTML` and `eval(` | None. Svelte escapes all model text |

## Fixed during the review

| # | Problem | Fix |
|---|---|---|
| 1 | The four `core:*` channels did not check their caller. | Same main-window, main-frame check as the credential channels. |
| 2 | Any `file://` page was accepted as the app, for navigation and as an IPC caller. The development check compared URL prefixes, so port 51730 matched 5173. | Exact match with the app's `index.html`; origin match in development. |
| 3 | No permission handler was set. Electron grants web permissions by default. | All permission, permission-check and device requests are denied. |
| 4 | A packaged app obeyed `VITE_DEV_SERVER_URL` and would have loaded its page from there. | The variable is ignored in a packaged app. |
| 5 | **Retry keyring** could never succeed: Chromium keeps a failed keyring lookup until the process ends. | The main process offers a restart. |

## Remaining observations

| # | Observation | Impact today | Suggested action |
|---|---|---|---|
| O1 | The packaged app keeps Electron's default fuses: `RunAsNode`, `NODE_OPTIONS` and `--inspect` are enabled, ASAR integrity is off. | A process of the same user can run code as the app. That user can already read the session anyway. No package is released. | Set the fuses before the first AppImage release. |
| O2 | `KINEVIUM_CORE_BIN` chooses the core program, also in a packaged app. | Same-user influence only. | Decide before release whether to keep it. |
| O3 | The CSP in `index.html` allows `ws://127.0.0.1:*`, but the page never opens a socket; the main process does. | None known. Wider than needed. | Allow it only in development builds. |
| O4 | The CSP allows inline styles. | No script execution. | Keep while Svelte needs it. |
| O5 | The token is removed from the core's error output one chunk at a time, so a token split across two chunks would not be recognised. The core does not print its token. | None known. | Redact the joined text. |
| O6 | There are no payload tests for hostile names, Markdown or XSS (T-017, KL-17). | The app shows only synthetic data in Phase 0. | Add the tests before showing real workspace text. |

Do not switch the credential store to Electron's asynchronous `safeStorage` functions without a new
review. With a locked keyring they report encryption as available and use Chromium's built-in key
(prefix `v10`), which protects nothing. This was observed on Electron 42.11.16.

## Sign-off

| Reviewer | Decision | Date |
|---|---|---|
| | Pending | |
