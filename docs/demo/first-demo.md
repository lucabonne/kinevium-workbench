# First demo (P0-15 / E03)

This is the Phase 0 first demo: the app runs the synthetic ROS 2 fixture through `kinevium-core`
and shows the three connection states of the [local contract (D70)](../design.md): offline,
connected and stale. No ROS installation is needed. Everything shown is synthetic and read-only.

Phase 0 limits: the app only starts the core in `offline` mode, so there is no live ROS state
to show yet. Live actions stay disabled in every state below.

## Prerequisites

- Linux desktop (Ubuntu 22.04 or 24.04 reference), Node 22, pnpm 9, [uv](https://docs.astral.sh/uv/).
- This repository checked out.

```bash
uv sync --locked                      # creates .venv with kinevium-core
cd app
pnpm install --frozen-lockfile
pnpm build
```

## Run it

Start the app without auto-connecting, so you can see the offline state first:

```bash
cd app
KINEVIUM_NO_AUTOSTART_CORE=1 pnpm exec electron .
```

(`pnpm dev` also works and connects automatically, but then you start in the connected state.
On a CI machine or in a container add `--no-sandbox` and run under `xvfb-run -a`.)

## Script

### 1. Offline

Right after launch the status panel reads **Core: offline**. There is no core process, no
graph (`No snapshot loaded yet`) and no stale badge.

![Offline](img/01-offline.png)

### 2. Connected (offline synthetic demo)

Click **Open offline demo**. The panel reads **Core: connected (offline synthetic demo)** with
the badge **Offline demo — read-only inspection**. The synthetic graph shows 3 runtime nodes,
4 source revisions, 2 topics and 2 issues (a type conflict on `/obstacles` and an unresolved
source revision for `/lidar_driver`). The view is not stale.

![Connected](img/02-connected.png)

### 3. Stale

Simulate a core crash by killing the core process:

```bash
pkill -KILL -f 'kinevium[_-]core.*--serve'
```

The panel reads **Core: disconnected (stale)** with the badge **Stale view — live actions
disabled** and the disconnect reason. The last graph stays on screen, marked stale; nothing is
guessed or updated.

![Stale](img/03-stale.png)

### 4. Recovery

Click **Reconnect**. The app starts a new core, applies a complete fresh snapshot (new
`stream_id`, shown in *Stream sequence*) and returns to **connected (offline synthetic demo)**
without the stale badge.

![Recovered](img/04-recovered.png)

## Automated version

`app/e2e/first-demo.e2e.mjs` drives exactly this script against the real app and asserts both
the core status (`window.kinevium.getCoreStatus()`) and the visible text at each step. It runs
in CI with the other end-to-end tests:

```bash
cd app && pnpm build && xvfb-run -a pnpm test:e2e
```

To regenerate the screenshots in this page:

```bash
cd app && KINEVIUM_DEMO_SCREENSHOTS=../docs/demo/img xvfb-run -a node --test e2e/first-demo.e2e.mjs
```
