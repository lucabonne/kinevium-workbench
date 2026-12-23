# Contributing to KINEVIUM

Thanks for helping. This page covers setup, the workflow and the rules every change follows.

## Ground rules

- **Sign off every commit** (Developer Certificate of Origin): `git commit -s`. The DCO check blocks PRs with unsigned commits. By signing off you certify you have the right to submit the change under the project's MIT licence ([developercertificate.org](https://developercertificate.org/)). When an AI tool made the commits, the maintainer who merges adds their own `Signed-off-by` line to the squash commit.
- **PR titles follow [Conventional Commits](https://www.conventionalcommits.org/)**, because PRs are squash-merged and the title becomes the commit message on `main`:
  `feat:`, `fix:`, `docs:`, `ci:`, `refactor:`, `test:`, `chore:`, `security:` — optionally with a scope, e.g. `feat(core): add hardened git wrapper`.
- **Never commit credentials, tokens, keys or recordings.** Secret scanning with push protection is enabled.
- **Security-sensitive changes** (anything touching trust, sandboxing, pairing, permissions or the Git wrapper) get the `security` label and a short note in the PR on how they were tested.

## Workflow

1. Pick or open an issue on the project board and assign yourself.
2. Branch from `main`: `git switch -c feat/short-name`.
3. Commit with `-s`. Small, focused PRs are easier to review and revert.
4. Open a PR with a Conventional Commit title. CI must pass (`ci-ok`, `DCO`, `Validate PR title`, `security-ok`).
5. Self-merge with **Squash and merge** once CI is green. Ask the other maintainer for a review whenever you want a second pair of eyes, and always for `security`-labelled changes.

## Development setup

### Requirements

| Tool | Version |
|---|---|
| Ubuntu + ROS 2 | 22.04 + Humble, or 24.04 + Jazzy |
| [uv](https://docs.astral.sh/uv/) | current |
| Node.js | 22 |
| pnpm | version pinned in `app/package.json` (`corepack enable`) |
| `bwrap` (bubblewrap) | from apt, for sandbox work |

### Python tooling

```bash
uv sync --group dev --locked  # creates .venv with ruff, mypy, pytest, pydantic
uv run ruff check .
uv run ruff format --check .
uv run mypy core/kinevium_core/kinevium_core core/kinevium_agent/kinevium_agent
```

Code must run on **Python 3.10** (Humble's floor): ruff enforces `target-version = "py310"`.

### ROS packages

```bash
source /opt/ros/$ROS_DISTRO/setup.bash   # use the ROS system Python for colcon
colcon build --base-paths core --symlink-install
source install/setup.bash
colcon test --base-paths core && colcon test-result --verbose
```

The agent uses Ubuntu's `python3-websockets` and `python3-cryptography` (apt), never pip, and only through `kinevium_agent/compat/`.

### Desktop app

```bash
cd app
pnpm install --frozen-lockfile
pnpm check      # svelte-check + tsc
pnpm build
pnpm dev        # Vite dev server + Electron
pnpm dist       # AppImage for x64 and arm64 in app/release/
```

Commit `app/pnpm-lock.yaml` and `uv.lock` whenever dependencies change; builds are locked (`--locked`, `--frozen-lockfile`). This sequence is the developer workflow (design §15.2); it does not authorise building a workspace opened in the app.

### Docs

```bash
uvx --with mkdocs-material mkdocs serve
```

## Labels

`app`, `core`, `agent`, `security`, `ci`, `docs`, `compat`, `good first issue`.

## Code of conduct

Participation is governed by our [Code of Conduct](CODE_OF_CONDUCT.md).
