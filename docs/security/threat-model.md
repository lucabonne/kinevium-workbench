# Threat model

> **Status:** skeleton. Filling this in is a Phase 0 issue. Every security-relevant design decision in the [design document](../design.md) should map to a row in §4.

## 1. Scope

KINEVIUM desktop app, `kinevium_core`, `kinevium_agent`, the local MCP endpoint, recordings and transfers. Out of scope: the ROS 2 middleware itself, third-party MCP clients and their model providers, the robot's own safety systems.

## 2. Assets

| Asset | Why it matters |
|---|---|
| Source code and workspace files | May be proprietary; may contain secrets |
| Credentials (pairing keys, certificates, local tokens) | Grant control over targets and the MCP endpoint |
| Runtime data (topics, parameters, logs) | May be sensitive; may reveal operations |
| Recordings and transfers | Bulk copies of the above |
| Target control (launch, stop, parameters, publish) | Can move physical hardware |
| Git history and branches | Integrity of the user's project |

## 3. Trust boundaries

1. **Untrusted workspace → core.** Project files, Git config, launch files, plug-ins.
2. **Renderer → Electron main → core.** UI is treated as untrusted input to the core.
3. **MCP client → core.** Authenticated, scoped, default-deny for file contents.
4. **Core ↔ remote agent.** mTLS WebSocket, SSH-style pairing, pinned certificates.
5. **ROS graph → collectors.** DDS metadata is untrusted until corroborated.
6. **Sandbox (`bwrap`) → host.** Opt-in launch evaluation.
7. **Recordings/transfers → disk.** Paths, manifests and contents from another machine.
8. **Other operators → same target.** Concurrent observers and conflicting mutations.

## 4. Threats

Use STRIDE per boundary. One row per threat; link the mitigation to a design section and a test.

| ID | Boundary | Threat (STRIDE) | Mitigation | Design § | Test | Status |
|---|---|---|---|---|---|---|
| T-001 | 1 | Elevation: Git hook/filter/fsmonitor runs on open | Hardened Git wrapper; `cat-file` reads | 5.1.1 | `tests/verification/git_malicious_repo` | Open |
| T-002 | 4 | Spoofing: MITM during pairing | Full fingerprint confirmation before token is sent | 9.4 | Pairing negative tests | Open |
| T-003 | 4 | Information disclosure: pairing token in logs | Token only printed by interactive `kinevium-agent pair` | 9.4 | journald/log scan test | Open |
| T-004 | 3 | Elevation: AI reads excluded or ungranted files | File broker, default deny, exclusions enforced on derived data | 5.1.2 | Access-policy tests | Open |
| T-005 | 6 | Elevation: sandbox escape / host file read | Deny-by-default mounts, no host root, refuse if unverifiable | 5.4 | Sandbox negative tests | Open |
| T-006 | 7 | Tampering: path traversal in transfer manifest | Canonical path checks, verified chunks, atomic finalise | 10.4.1 | Transfer tests | Open |
| … | | | | | | |

## 5. Residual risks

Record accepted risks here with an owner and the reason they're accepted.

## 6. Review log

| Date | Reviewer(s) | Scope | Findings |
|---|---|---|---|
| | | | |
