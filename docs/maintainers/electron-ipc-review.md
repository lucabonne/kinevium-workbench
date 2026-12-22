# Electron and IPC review (draft for sign-off)

Design §17.2 checklist item 7, §9.4 and §12. Dated 2026-12-22. Written by Claude Code, which also
wrote part of the reviewed code, so this is **not an independent review**. It counts only once a
maintainer has checked it and signed below.

Scope: `app/electron/`, the preload bridge and the page's Content Security Policy (CSP), read in the
source and tested with an unpackaged app. Electron 45.8.2. Of the packaged app, only the AppImage
restart was tried, by hand, on x64. Out of scope: the Python core and the agent.

## Result

Ten problems were found and fixed: five in the first review, and five more by the Phase 0 audit of
2026-12-22 ([PR #39](https://github.com/lucabonne/kinevium-workbench/pull/39)). An earlier version of this page missed the second five and still said that
nothing blocked Phase 0. Seven observations remain. In this review, none was found to expose a
stored secret.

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

Two channels go to the page: `core:status` and `core:message`. The main process parses the data but
also forwards messages it has rejected. The page checks snapshots and changes again before using them.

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
| The CSP is also sent as a header, and the page cannot open a local socket | `app/e2e/launch.e2e.mjs::sends the CSP as a header too` | Holds (test added after the audit) |
| Nothing on the internet is contacted at start | `app/e2e/network.e2e.mjs::contacts nothing on the internet when it starts` | Holds (fixed after the audit) |
| Only one copy of the app runs | `app/e2e/launch.e2e.mjs::lets only one copy run, so two cannot overwrite the same credential file` | Holds (fixed after the audit) |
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
| 6 | In an AppImage, that restart closed the app and did not reopen it. | The app restarts from the AppImage file. Confirmed by hand with an x64 build. |
| 7 | At every start the app asked a Google server for a spell-check dictionary. | Spell checking is off and its language list is empty. |
| 8 | Two copies of the app could overwrite each other's credential file. | A second copy closes and brings the first one to the front. |
| 9 | Every call from the page was refused if the install path contained characters such as `[` or `~`. | File paths are compared instead of URLs. |
| 10 | After a reconnect, an unanswered command could stay "pending" or be shown as settled too early. | It is marked as unconfirmed until a final status arrives. This is library code: the app cannot send such a command yet. |

## Remaining observations

| # | Observation | Impact today | Suggested action |
|---|---|---|---|
| O1 | The packaged app keeps Electron's default fuses: `RunAsNode`, `NODE_OPTIONS` and `--inspect` are enabled, ASAR integrity is off. | A process of the same user can run code as the app. That user can already read the session anyway. No package is released. | Set the fuses before the first AppImage release. |
| O2 | `KINEVIUM_CORE_BIN` chooses the core program, also in a packaged app. | Same-user influence only. | Decide before release whether to keep it. |
| O3 | The CSP in `index.html` allows `ws://127.0.0.1:*`, but the page never opens a socket; the main process does. | None in a packaged app: the header is stricter and both policies apply, which leaves `'self'`. | Allow it only in development builds. |
| O4 | The CSP allows inline styles. | No script execution. | Keep while Svelte needs it. |
| O5 | The token is removed from the core's error output one chunk at a time, so a token split across two chunks would not be recognised. The core does not print its token. | None known. | Redact the joined text. |
| O6 | There are no payload tests for hostile names, Markdown or XSS (T-017, KL-17). | The app shows only synthetic data in Phase 0. | Add the tests before showing real workspace text. |
| O7 | The page can open any `http` or `https` link in the system browser without a click. | Only if the page itself is compromised: it could then send data out in a link, which the CSP does not stop. | Ask the user, or allow only known sites, before showing real workspace text. |

**`safeStorage`:** the credential store uses Electron's synchronous functions. Electron 45 marks them
as deprecated, and Electron 46 removes them. Do not switch to the asynchronous ones without a new
review: with a locked or missing keyring they report encryption as available and use Chromium's
built-in key (prefix `v10`), which protects nothing. This was observed with a real
`gnome-keyring-daemon` on Electron 42.11.16 and again on 45.8.2. See KL-25 in
[Known limitations](known-limitations.md).

**Electron 42 to 45:** the first review used 42.11.16. After the upgrade, all tests named on this page
were run again, an x64 AppImage was started and restarted by hand, and the breaking changes of 43, 44
and 45 were compared with the code. The preload script loads only `electron`, so the smaller set of
modules in sandboxed preloads does not affect it. All permission types are denied, so the new
`display-capture` type is too. The app does not use the changed `clipboard`, dialog path or
`window.open` functions.

## Sign-off

| Reviewer | Decision | Date |
|---|---|---|
| | Pending | |
