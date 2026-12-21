# KINEVIUM

**KINEVIUM — Open-source robotics workspace for ROS 2.**
*See your robots take shape.*

> **Status: pre-alpha (Phase 0).** Nothing here is usable yet. The design is complete; implementation is starting.

KINEVIUM is a local-first Linux desktop app for developing, inspecting, debugging and understanding any ROS 2 system. It shows your system as a clear left-to-right graph of nodes, topics, services, actions, launch files and dependencies, and links every running node back to its source code, launch file and parameters. AI coding assistants can optionally connect through MCP (any client, paid or free, no AI API key), but everything works without them.

- **Platforms:** Linux, x86-64 and ARM64
- **ROS 2:** Humble (Ubuntu 22.04) and Jazzy (Ubuntu 24.04)
- **Languages analysed:** Python and C++ (any language visible at runtime)
- **Licence:** MIT · no telemetry

## Documentation

- [Design document](docs/design.md): the full 1.0 specification (v0.13)
- [Threat model](docs/security/threat-model.md)
- [Repository setup for maintainers](docs/maintainers/repo-setup.md)

## Repository layout

```
app/        Electron + Svelte 5 desktop app (pnpm, electron-builder)
core/       ROS 2 Python packages: kinevium_core, kinevium_agent (uv for dev tooling)
examples/   Example workspaces used as test fixtures
tests/      Adapter corpus, verification cases, benchmarks
docs/       Design, security and maintainer docs (MkDocs Material)
scripts/    Maintainer scripts
```

## Development quick start

See [CONTRIBUTING.md](CONTRIBUTING.md) for the full setup. In short:

```bash
# Python tooling (ruff, mypy, pytest)
uv sync --group dev --locked

# ROS packages (Humble or Jazzy; use the ROS system Python for colcon)
source /opt/ros/$ROS_DISTRO/setup.bash
colcon build --base-paths core --symlink-install
source install/setup.bash

# Desktop app (Node 22; pnpm version pinned in app/package.json)
cd app
pnpm install --frozen-lockfile
pnpm check
pnpm build
pnpm dev
```

## Authors

- Luca Bonetti
- Davide Martinelli ([@DottorBooom](https://github.com/DottorBooom))

## Licence

[MIT](LICENSE). "ROS" is a trademark of Open Robotics; KINEVIUM is an independent project and is not affiliated with or endorsed by Open Robotics.
