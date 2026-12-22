# KINEVIUM Design

> **KINEVIUM — Open-source robotics workspace for ROS 2.**
> *See your robots take shape.*
>
> **Revision** v0.13 · 21 December 2026 · Master engineering specification for KINEVIUM 1.0  
> **Team:** Luca Bonetti (author, GitHub owner) and Davide Martinelli ([@DottorBooom](https://github.com/DottorBooom)) · phases define order without deadlines  
> **Product:** independent, project-agnostic robotics workspace for ROS 2  
> **Platform:** Linux desktop (x86-64 and ARM64), ROS 2 Humble and Jazzy  
> **Licence:** MIT · open source · no telemetry · AI optional and model-agnostic (no AI API key needed)  
> **Distribution:** AppImage with published SHA-256 checksums, GitHub Releases · source-based ROS packages  
> **Repository** [lucabonne/kinevium-workbench](https://github.com/lucabonne/kinevium-workbench)  
> **Name** KINEVIUM · trademark search pending before public visibility (§18.1)

---

## How to use this specification

**Planning baseline.** The 1.0 scope is frozen for implementation. This document defines work and acceptance criteria. No task, test, release or public name check is certified complete by this revision. Product versions and document revisions are independent.

| Question | Start here |
|---|---|
| What must the product do? | §§1–16 and the decision register in §17.3 |
| What can we start today? | [Work breakdown](#19-engineering-work-breakdown) and [component dependencies](#20-component-dependency-matrix) |
| How do we prove a requirement? | [Decision and test mapping](#21-requirements-traceability-matrix) and [integration scenarios](#22-end-to-end-integration-tests) |
| Can we close a task or phase? | §17.2 and the [Definition of Done](#23-definition-of-done) |
| Can we upgrade or ship this build? | [Migration and recovery](#24-versioning-migration-and-rollback) and [release checklist](#25-release-procedure-and-milestones) |

The issue tracker holds live assignments, pull requests and results. Keep this document as the versioned baseline. Changes to scope, security boundaries, compatibility promises or pass criteria require a reviewed change with rationale, affected IDs and replacement tests. Defer feature requests outside the baseline to a later milestone.

## Executive summary

KINEVIUM is a local-first, open-source engineering environment for **developing, inspecting, debugging, documenting and reconstructing any ROS 2 system**. Its purpose is to make complex robotics software intelligible through a stable, interactive visual representation of the system, combined with direct access to source code, launch files, dependencies, runtime data, diagnostics and history.

KINEVIUM is **not tied to a particular robot, competition, hardware platform, institution or AI model**. It must work just as well with a simple publisher/subscriber example, a research robot, a commercial mobile robot, an industrial manipulator or a distributed multi-machine system. An unrelated rover, including ASTREO if appropriate, may eventually serve as a real-world validation project; it is not the product's architectural reference or main focus.

AI integration is an **optional addition**, not the product's defining purpose. The graph, inspector, workspace, diagnostics, Git integration, recording and replay must operate without an AI account, model, API key, MCP client or internet connection. If users choose to connect an assistant such as Claude or Codex, it can use authenticated, explicitly permissioned MCP tools to inspect and assist with the development of their ROS 2 project.

The central experience is a **left-to-right, engineering-style graph** that shows nodes and typed communication relationships, including feedback loops. Users can inspect each element, navigate between related views, trace source-to-runtime provenance, compare versions, inspect recorded sessions and export diagrams. A connected system is intelligible whether its nodes were written by humans, external editors or an optional assistant.

### Where to start

Private Phase 0 work can begin. Keep inspection usable without Git, an AI client, a connected robot or permission to run project code. The first demonstration should open a synthetic ROS 2 graph offline, reject an invalid local credential, show a stale graph after disconnection and replace it with a fresh snapshot after reconnection. No machine or robot control is needed for this demonstration.

Start the threat model [#9](https://github.com/lucabonne/kinevium-workbench/issues/9) and the shared model [#4](https://github.com/lucabonne/kinevium-workbench/issues/4) in parallel. Use the mixed workspace [#16](https://github.com/lucabonne/kinevium-workbench/issues/16) to exercise the app and core [#3](https://github.com/lucabonne/kinevium-workbench/issues/3). The 13 original issues are in §15.5. The execution plan in §19 also identifies the repository baseline and benchmark review. Record results against §17.2 and §23 before closing Phase 0.

**Six recommended defaults** complete the specification for implementation. D67–D72 in §17.3 cover checkout trust, parallel source revisions, target classification, reconnect behaviour, credential fallback and compatibility evidence. These are review recommendations. The team can revise them in a pull request if prototype results warrant a change. The earlier product decisions remain in D01–D66.

### 1.0 at a glance

| Area | Accepted 1.0 scope |
|---|---|
| Product identity | Independent ROS 2 visual engineering workbench; AI optional |
| OS and architecture | Linux; x86-64 and ARM64 desktop/core/agent; Ubuntu 22.04 + Humble and Ubuntu 24.04 + Jazzy are reference combinations; other Linux distributions best effort |
| Packaging | AppImage; offline Python wheelhouse; source ROS packages; no bundled ROS distribution |
| Scale | Target 500 nodes / 2,000 edges; incremental layout, grouping, filters and lightweight monitoring; validate targets on reference hardware |
| Runtime coverage | Language-independent ROS graph; topics, services, actions, QoS, parameters, TF, lifecycle, components, logs, live samples |
| Static analysis | Python and C++ first-class tree-sitter adapters; plug-in interface for other languages; no third adapter required before 1.0 |
| Launch formats | Python, XML and YAML; non-executing static analysis by default; controlled, explicitly approved evaluation only when needed |
| Views | Overview, ROS Graph, Workspace, Dependencies, Launch, TF, Deployment, Diagnostics, History, Recordings, Targets, Settings; compare and export workflows |
| Editing | Small in-app code edits; Open in editor; manual summaries; Git optional for inspection, required for AI-managed versioned writes and Git history |
| Workspace structure | One workspace per window, concurrent read-only windows supported; coordinated workspace/repository writing and builds; any number of repositories; source and runtime provenance remain distinct |
| Execution environments | Native Linux, Docker containers and remote agents; passive observation independent of installation method. Containers: agent **inside** the container is the reference path (no Docker socket); optional per-container Docker CLI use only with explicit root-equivalent warning and approval; reference engine Docker with `--network host`, Podman best effort |
| Workspace trust | Untrusted, trusted, trusted with explicitly enabled integrations; no code execution on open; hardened read-only Git on **every** untrusted repository; AI file access denied unless the user manually adds files, consents to a specific request, or approves the session's own worktree scope |
| Data exclusions | Separate indexing, recording, export and AI access policies covering sensitive paths, topics, parameters, logs and derived data |
| Topics | Universal inspector with decoded, definition and raw views; custom message resolution with explicit unresolved state |
| Recording | Indexed session metadata + ROS bag/MCAP, graph history, logs, parameters, diagnostics, selected or full accessible messages; rolling mode and safe read-only replay |
| Targets | Read-only by default for unknown/remote/physical targets; explicit permission and per-operation approval; simulation execution opt-in |
| AI | Authenticated optional MCP; read/write/build/test tools with scoped permissions; multi-agent Git worktrees and isolated ROS domains |
| Git workflow | Individual change acceptance or complete session acceptance; controlled rebase; dependency and conflict detection; no automatic push or merge |
| Recovery | Durable journal for completed operations, ten-minute recovery checkpoints, interrupted-operation diagnosis |
| Theme and language | System light/dark theme + manual choice; English, i18n-ready; keyboard and accessible status labels |
| Agent transport | Mutual TLS over WebSocket. **SSH-style pairing:** `kinevium-agent pair` (interactive, never logged) shows the full SHA-256 fingerprint + QR code and a ≥128-bit one-time token; the user confirms the fingerprint and enters/scans the token. Certificates valid **1 year**, renewed over the authenticated channel 30 days before expiry; revocation and explicit re-pairing |
| Local credentials | Use Electron `safeStorage` backed by a verified system keyring. Offer session-only use or an explicit warned 0600 fallback outside the project (§9, D71) |
| Agent concurrency | Multiple authenticated observers; authoritative target-side operation manager coordinates conflicting mutations; exclusive operation leases and audit |
| Agent compatibility | Version/capability negotiation; only explicitly compatible functions exposed; supported read-only fallback or disconnection on incompatibility |
| Transfers | Resumable, checksum-verified recording/file transfer with authenticated scope and explicit destination |
| Agent dependencies | ROS 2 + apt packages only (`python3-cryptography`, `python3-websockets`); no pip on robots; Ubuntu package API differences validated and wrapped in a compatibility module |
| Remote links | DDS LAN reference. Zenoh bridge and end-to-end `rmw_zenoh` are candidate options for lossy links; supported combinations and recommendations conditional on distro/platform and Phase 0/4 validation |
| Custom messages | Decode via installed type support, workspace definitions, `rosbags` pure-Python CDR decoding (to verify in Phase 0), or remote agent |
| Launch evaluation | Explicit opt-in `bwrap` sandbox: deny-by-default file mounts, only manually added or explicitly approved paths, restricted runtime, no network; refuse if isolation cannot be verified |
| Saving code | In-app Save offers a commit with a pre-filled message (one click); never commits silently |
| Terminal | Integrated terminal pane in 1.0, user-initiated, never reachable by AI clients; untrusted workspace sources only `/opt/ros/<distro>` (overlay not loaded, banner shown); trusted workspace sources both |
| AI access | Any MCP-capable client, paid or free, cloud or local model; KINEVIUM needs no AI API key and never calls a model |
| Release integrity | Published `SHA256SUMS` for every release asset |
| Visual identity | Graphite and cyan with an original linkage mark to be drawn and tested in Phase 7 (§16) |
| Release | MIT; source, docs, two unrelated field projects, reproducible tests; no timeline |
| Security review | Documented self-review against the threat model + automated scans + public call for review before 1.0; never described as an "audit" unless an external review actually happens |
| Recording storage | MCAP on both distros; Humble needs the MCAP storage plugin installed (`ros-humble-rosbag2-storage-mcap`) |

## Contents

- [1. Product goals and boundaries](#1-product-goals-and-boundaries)
- [2. ROS 2 concepts and terminology](#2-ros-2-concepts-and-terminology)
- [3. Experience: graphical interface and navigation](#3-experience-graphical-interface-and-navigation)
- [4. Architecture and implementation stack](#4-architecture-and-implementation-stack)
- [5. Workspace, code and dependency analysis](#5-workspace-code-and-dependency-analysis)
- [6. Identity, correlation and model](#6-identity-correlation-and-model)
- [7. Runtime observation, inspector and diagnostics](#7-runtime-observation-inspector-and-diagnostics)
- [8. Workspace operations, version history and recovery](#8-workspace-operations-version-history-and-recovery)
- [9. Target networking, authenticating and hardware permissions](#9-target-networking-authenticating-and-hardware-permissions)
- [10. Recording, rosbag interoperability, replay and storage](#10-recording-rosbag-interoperability-replay-and-storage)
- [11. Optional AI connectivity (MCP)](#11-optional-ai-connectivity-mcp)
- [12. App and core protocol and data boundaries](#12-app-and-core-protocol-and-data-boundaries)
- [13. Health checks catalogue](#13-health-checks-catalogue)
- [14. Performance and minimum system requirements](#14-performance-and-minimum-system-requirements)
- [15. Repository, packaging and contributor experience](#15-repository-packaging-and-contributor-experience)
- [16. Visual identity and design system](#16-visual-identity-and-design-system)
- [17. Development plan, acceptance gates and decision log](#17-development-plan-acceptance-gates-and-decision-log)
- [18. Name, release checks and remaining validation](#18-name-release-checks-and-remaining-validation)
- [19. Engineering work breakdown](#19-engineering-work-breakdown)
- [20. Component dependency matrix](#20-component-dependency-matrix)
- [21. Requirements traceability matrix](#21-requirements-traceability-matrix)
- [22. End-to-end integration tests](#22-end-to-end-integration-tests)
- [23. Definition of Done](#23-definition-of-done)
- [24. Versioning, migration and rollback](#24-versioning-migration-and-rollback)
- [25. Release procedure and milestones](#25-release-procedure-and-milestones)

## 1. Product goals and boundaries

### Goals

1. **Understand any ROS 2 project.** Open or discover a colcon workspace, inspect its live runtime and navigate between source, declarations, launches and actual observed behaviour. No project-specific KINEVIUM configuration is necessary for basic inspection.
2. **Make architecture visible.** Show typed communication, dependency, launch, TF, deployment and comparison views with stable identities and layouts.
3. **Make failures understandable.** Surface build errors, disconnected topics, message-type conflicts, unexpected node states, QoS issues, TF issues, low receive rate, missing source and uncertain provenance with evidence, severity and a plausible next step.
4. **Preserve engineering traceability.** Associate events, source changes, builds, tests, runtime observations, logs and recordings with the relevant workspace, repository, branch, revision, target and runtime instance.
5. **Support humans first.** Make manual and external-editor workflows complete and useful without AI. Support an optional authenticated coding assistant without hiding its permissions or making its existence part of the default experience.
6. **Enable any language at runtime.** Python and C++ static adapters ship in 1.0; runtime introspection is language-independent. Other languages can add static adapters later.
7. **Respect operator control.** Inspection is non-mutating by default for unknown, remote and physical targets. Mutating operations must be authorised; AI-initiated physical operations require explicit approval for each operation. Never present KINEVIUM as a physical safety system.
8. **Work locally.** Keep project, metadata, recording and logs on the user's own infrastructure. No telemetry or account requirement. Optional update check only; optional integrations use their own connections.
9. **Stay open and extensible.** MIT licence; documented plug-in and protocol interfaces; standard ROS and Git tooling rather than proprietary replacements.

### Non-goals for 1.0

- Not a replacement for a full IDE, language server, debugger or refactoring engine. Small code edits and editor integration are sufficient.
- Not a replacement for RViz, advanced Gazebo visualisation, PlotJuggler, a full data-analysis platform or a robot's control stack. Provide contextual links and interoperability.
- Not an AI model or cloud AI service; do not make silent model calls, require AI, or send code or messages to an AI without a user-authorised connected client.
- Not a certified safety controller, emergency stop, motion planner, actuator interlock or replacement for operator training or hardware safety systems.
- Not a general-purpose ROS deployment orchestrator across untrusted networks; support explicitly authorised remote operations, observation and provenance.
- Not ROS 1, Windows/macOS desktop support, or exhaustive static analysis of arbitrary generated code in 1.0.
- Not tied to any particular robot's kinematics, topic convention, package layout, communication middleware or competition.

## 2. ROS 2 concepts and terminology

| Concept | Meaning in KINEVIUM |
|---|---|
| Workspace | A project root containing one or more colcon packages and potentially several Git repositories |
| Package | A ROS build and distribution unit (`ament_python`, `ament_cmake`, etc.) |
| Source implementation | Code implementing a node, executable or component; distinct from any live instance |
| Runtime node instance | An observed node in a particular ROS domain / target context; a process can host several nodes |
| Topic | Named typed message stream; may have many publishers and many subscribers |
| Service | Request/reply interaction |
| Action | Goal, result, feedback and cancellation mechanism |
| QoS | Delivery and compatibility policies on endpoints |
| Parameter | Node setting with declared type, constraints, value and optional YAML provenance |
| TF | Time-dependent relationship between coordinate frames, including static transforms |
| Launch | A Python, XML or YAML description of processes, components, arguments and configuration |
| Target | Local computer, simulator, remote machine, physical robot, or recorded environment |
| Domain / RMW | ROS domain and middleware context determining discovery and runtime visibility |
| Rosbag / MCAP | ROS message recording and storage format; separate from KINEVIUM-specific graph and activity history |
| MCP | Optional protocol for authorised AI clients to interact with KINEVIUM |

## 3. Experience: graphical interface and navigation

### 3.1 Application shell

A professional engineering environment, not a chat-first app. The graph occupies the most important central area. Side panels, bottom panel and toolbar can be resized, collapsed or maximised. No decorative badges or redundant labels; the interface should communicate genuine status and actions.

```text
┌─────────────────────────────────────────────────────────────────────────────┐
│ KINEVIUM     Workspace / Branch        Target: Local        ROS 2 · Connected   │
├──────────────┬─────────────────────────────────────────┬────────────────────┤
│ Overview     │  Graph / Dependency / Launch / TF        │ Inspector          │
│ Workspace    │                                         │ Selected element   │
│ ROS Graph    │  [Sensors] → [Perception] → [Planner]    │ Overview          │
│ Dependencies │                    ↑            ↓       │ Connections       │
│ Diagnostics  │                    └── [Controller]     │ Code              │
│ History      │                                         │ Parameters        │
│ Recordings   │   Search · Filters · Zoom · Layout       │ History           │
│ Targets      │                                         │ Diagnostics       │
│ Settings     │                                         │                   │
├──────────────┴─────────────────────────────────────────┴────────────────────┤
│ Output | Logs | Problems | Activity | Terminal | Timeline                    │
└─────────────────────────────────────────────────────────────────────────────┘
```

The default centre graph is not dependent on a running AI. Optional MCP connection controls live under Settings → Integrations. If connected, the activity panel can reveal agent overlays, requests and approvals; otherwise it is normal human engineering history.

### 3.2 Navigation and views

| Section / lens | Behaviour |
|---|---|
| Overview | System health, visible targets/domains, package and node counts, recent changes, build/test status, unresolved associations; actionable warnings only |
| Workspace | File tree, packages, repo/branch selector, trust state, sandbox access grants and exclusions, code/config/interface previews, small edits, external editor |
| ROS Graph | System and communication lenses; live or declared or combined, typed edges, topics/services/actions, lifecycle, runtime overlays |
| Dependencies | Relationships among packages, source files, interfaces, build, launch, config and robot descriptions |
| Launch | Nested launch graph, arguments, conditions, includes and intended/observed instances |
| TF | Frames and transform edges, static/dynamic, ages and issues |
| Deployment | Group by target, host, domain, process/container; distinguish known and unresolved hosting information |
| Diagnostics | Filterable health checks with evidence, source links, target, severity, state and suggested next steps |
| History | Revisions, commits, workspace changes, selected-element history, side-by-side comparisons |
| Recordings | Create/open/import/export sessions, seek, inspect, compare live with recorded state; read-only by default |
| Targets | Configure native, container, simulated, remote, physical and recorded environments; connect and inspect permissions, capabilities, versions, certificates, active operations and observers |
| Settings | Themes, monitoring/storage, editors, proxy/update preferences, workspace trust, exclusion policies, sandbox grants, permissions and authenticated optional integrations |

Launch, TF, deployment and comparison may be graph lenses within the relevant primary navigation section rather than separate permanent sidebar items. Keep the selection and zoom context when switching views wherever representable; otherwise show a useful cross-link.

### 3.3 Graph layout and interaction

- **Renderer:** Cytoscape (canvas); ELK layered, left-to-right layout in a Web Worker. Nodes are grouped by namespaces, packages, custom subsystems, launch or container when useful.
- **Directed cycles:** use engineering-style loop-back connections instead of removing cycles. Implement strongly connected component detection for coarse layout, then route cycle edges outside the group's main direction or along an orthogonal feedback path. Preserve the actual edge direction and never invent a logical delay or new node.
- Example: `Reference → Controller → Actuator → Plant → Sensor → Controller`; the loop stays visible. This is general block-diagram practice, not an attempt to duplicate any particular proprietary interface.
- Users may drag, pin, unpin, manually group, rename groups, collapse/expand, select multiple nodes, automatically arrange the selected region, reset to automatic layout, save named views and restore layouts. Layout metadata never modifies ROS architecture. Use stable IDs (§6) and save layouts as workspace metadata; local overrides are optional.
- Incremental updates preserve existing node positions, particularly when a new node or edge appears or a branch/runtime is switched. A new node is placed near its connection neighbours while respecting pins and group constraints. Use global relayout only on request or when needed and disclosed.
- Above ~150 visible nodes, collapse namespace/launch groups and reduce label detail by default. Provide overview minimap, pan, zoom, fit all and fit selection. Users can override automatic grouping.
- Click selects node/topic/edge/frame/issue; double-click expands a group or navigates to its relevant detail; right-click shows relevant operations (Open source, Open editor, isolate, trace path, pin, compare, inspect logs/params, tests, authorised run/stop, note).
- Highlight upstream/downstream paths; isolate a node, topic, subsystem, target, agent overlay, package or namespace; filter language, states, issues, topic type and target/domain. Fuzzy search by name, FQN, package, file, interface, frame or parameter; keyboard command palette and accessible focus order.
- Topic visualisation uses a shared topic pill for each scoped topic name; many-to-many publisher/subscriber edges attach to it. Service/action relationships use different shapes and direction semantics. Feedback is an ordinary directed edge, not a duplicate topic. For conflicting types use a conflict indicator and distinct endpoint/type evidence in the inspector, not a false common type.
- Optional live flow animation shows **observed** samples or receive-rate estimates; never claim an unobserved topic is flowing. Edge width may encode a known rate using a bounded scale; keep unmeasured rates distinct from zero.
- Export viewport, selection or full graph as SVG, PNG and PDF, with legend, timestamp, target/domain, layer and revision metadata. SVG should be vector, even though the canvas renderer itself is raster; generate an export from the graph model and layout geometry. Include optional title and notes. No sensitive runtime values in diagram exports unless explicitly selected.

### 3.4 Node panel and project inspector

| Tab / section | Content |
|---|---|
| Overview | Name, package, source ID, runtime instance(s), target/domain, language, executable or component, lifecycle and confidence/provenance |
| Summary | Factual structural summary automatically refreshed from the model; optional manually written explanation and optional AI-authored semantic summary; stale semantic summary labelled after behaviour-changing edits |
| Connections | Inputs/outputs, types, declared/runtime endpoints, remaps, QoS, receive rates, evidence and problems |
| Code | Monaco editor; highlighted declaration lines; read/quick-edit for supported files, line-linked external editor; optional notes |
| Dependencies | Source, libraries, build/interface/launch/parameter/robot files; incoming/outgoing dependency impact |
| Parameters | Type-aware values, constraints, read-only status, YAML drift; default locked, confirm edits with diff and target |
| Logs | Latest filtered ROS output, process/build/test logs when available, source link and timestamp; severity search |
| History | Source and runtime events, commit status, author if supported by evidence, reasons/notes, revisions, specific diff, related dependencies |
| Tests | Last test results and logs for the owning package/revision/target; run when permitted |
| Issues | Plain description, evidence, confidence, severity, recommended checks and links |

Topic inspector: latest decoded expandable tree, schema, raw serialized bytes in safe viewer (see §7.4), endpoints, QoS, bandwidth and rate; no editing/publishing unless explicitly authorised. Service/action tabs display their actual interface types and available evidence; make inability to observe contents explicit. Frame inspector displays ancestry, static/dynamic, timestamp, age and known publisher evidence.

Summaries are **not dependent on AI**. The structural summary uses data KINEVIUM actually has (e.g. "Subscribes to /scan and publishes /local_costmap"). Manual descriptions are editable and portable; ai-generated natural-language explanations are optional. Any completed source operation updates model/hash/structural summary automatically. Do not silently regenerate semantic descriptions as though a model had re-read them: updating by a human or optional client is a separate, attributable event; mark stale until updated.

### 3.5 Modes

| Mode | Purpose |
|---|---|
| Develop | Default complete workspace + graph + activity + diagnostics workflow |
| Inspect | Runtime-first, code and git controls secondary, logs and metrics prominent |
| Explain | Optional plain-language terms, explanatory labels and onboarding tour |
| Demo | Read-only, high-contrast large labels, simplified graph and controls hidden |
| Replay | Read-only historical model / bag inspection with timeline and comparisons |

No destructive or hardware-affecting actions in Demo or Replay. Republishing from a recording is a separate explicitly authorised workflow, not a button silently activated by play.

### 3.6 Visual language and accessibility

| Element | Visual encoding |
|---|---|
| Node | Rounded rectangle; name, language tag where known, optional instance/target label |
| Topic | Pill with name/type on the edge; selectable |
| Service / action | Distinct diamond / hexagon or labelled interaction shape |
| Launch / container / subsystem | Nested or collapsible group frame |
| Declared | Dashed outline and dashed relationship, text label in inspector |
| Built | Solid outline, build revision/provenance |
| Running | Filled node; live status label |
| Stopped | Muted filled node |
| Uncommitted | Distinct outline and `Uncommitted` label; not a merged change |
| Being edited | Subtle animated outline (respect reduced-motion); only where state is known |
| Error / warning | Red / amber outline plus error/warning label and icon |
| External | External marker; source may be unavailable |
| Unresolved | `?` and explanation with evidence/next steps, not automatically a running-node error |
| Agent overlays | Optional unique accents with actor label, not a default branding emphasis |

Keyboard navigation, visible focus, screen-reader descriptions of graph selections and statuses, colour-independent indications, high-contrast text, reduced-motion and accessible zoom. Light and dark themes follow system preference with manual override, and English strings start in an i18n catalog.

## 4. Architecture and implementation stack

### 4.1 Major modules

KINEVIUM Graph, Inspector, Workspace, History and Connect are logical modules within one application, not five separate products.

| Module | Responsibility |
|---|---|
| Graph | Unified source/declared/runtime, launch, dependency and deployment models; layout and interactive views |
| Inspector | Code, messages, params, QoS, TF, services/actions, logs, lifecycle, tests and issues |
| Workspace | Scan/watch files, adapter analysis, Git/repo discovery, builds, tests, editing and dependency impact |
| History | Persistent event journal, commits, recovery, graph snapshots, session recording/replay and comparison |
| Connect | Optional, authenticated MCP and permissioned agent workflow; no dependency of the above on AI |

```mermaid
flowchart LR
    UI["Electron + Svelte UI"] <-->|Authenticated local WebSocket| CORE["Python core / Pydantic model"]
    CORE <--> FS["Workspace / multiple Git repos"]
    FS --> SCAN["Scanner + tree-sitter adapters"] --> CORE
    CORE <--> J["SQLite journal and checkpoints"]
    CORE <--> REC["Session recorder / player + rosbag2"]
    CORE <-->|IPC| C0["Collector: domain A"]
    CORE <-->|IPC| C1["Collector: domain B"]
    C0 <-->|ROS middleware| R0["ROS system A"]
    C1 <-->|ROS middleware| R1["ROS system B"]
    CORE <-->|mTLS WebSocket, paired + pinned| AG["Optional remote agent"]
    AG <-->|Local ROS graph and sampling| R2["Remote ROS system"]
    AI["Optional MCP client"] <-->|Authenticated local MCP| MCP["MCP server / policy gate"] --> CORE
```

| Component | Technology |
|---|---|
| Desktop shell | Electron + Vite + Svelte + TypeScript; secure preload, restricted IPC; render with Cytoscape + ELK, code with Monaco, integrated terminal with xterm.js + node-pty |
| Core | Python 3.10+ (Humble floor), `rclpy`, `launch`, Pydantic v2, JSON Schema-generated TS types, watchdog, tree-sitter, Git via authenticated local OS operations, SQLite, zstandard |
| Runtime collectors | Separate process or isolated rclpy context per target/domain/RMW/environment when compatible; prefer separate processes for reliable isolation across differing overlays or distros. Environment adapter supports native ROS installs, approved containers and authenticated remote agents |
| Remote agent | Optional Python ROS package; launch wrapper, process tracking, local topic sampling/recording and permissioned remote control. Dependencies: ROS 2 plus apt packages `python3-cryptography` (keys, certificates) and `python3-websockets` (transport); no pip on robots. Both are accessed only through `kinevium_agent/compat/` (see §15.2), because the Ubuntu 22.04 and 24.04 packages ship different library versions and APIs. All agent↔core traffic (control, launch records, stats) uses the authenticated channel, never ROS topics |
| Optional MCP | Official Python SDK, local stdio bridge and/or Streamable HTTP; local pairing tokens, client identities, scoped permissions; no direct AI model calls and **no AI API key**: the user's own client brings its own model, paid or free |
| Transport | Local WebSocket on localhost with random per-launch credentials; process IPC; ROS middleware discovery/observations; **mTLS over WebSocket** to remote agents. Explicit certificate verification, version/capability negotiation, bounded resumable transfer. No ROS message package for core↔agent metadata or control |
| Data | Durable SQLite event journal, versioned project metadata, simulation/recording data outside Git by default, standard rosbag2/MCAP when available |

### 4.2 Data flow

1. Workspace scanner finds packages, repositories, files and executable/component declarations; adapter extracts declared behaviour and dependencies.
2. Runtime collector processes continuously observe graph and permitted telemetry independently of the UI; remote agent supplies local observations or launch/process records when installed and authorised.
3. The correlator links evidence without collapsing separate runtime instances (§6). It retains unknowns and alternative candidate matches.
4. Core integrates workspace, target, branch, runtime, logs, tests, change and health models; pure check rules evaluate scoped data.
5. Snapshot plus sequenced diffs feed all UI views. Journal persists events, and recording selectively persists runtime telemetry plus model snapshots/deltas.
6. UI actions are validated by the core; run/stop/parameter and remote operations pass policy and approval gates. Optional AI tools call the same model and policy pipeline, with stricter scopes.

### 4.3 Local-first and portability

KINEVIUM must not require Git to open or inspect any workspace. Multiple repos can coexist, and runtime-only inspection can open without source. Local core normally starts with the desktop app; a headless core supports local CI or scripted inspection. It is not automatically exposed as a network server. Cross-computer portability means transferring the project through the user's normal Git clone/pull workflow (if used), copying workspace metadata, or explicitly exporting/importing a recording. Live remote observation is an authorised target connection, not access to an insecure headless WebSocket.

Portable `.kinevium/` metadata (layouts, user notes, associations, summaries, optional `kinevium.yaml`) may be committed by the user. Local token/credentials, ephemeral worktrees, journals, build artifacts, recordings and recovery data are kept out of Git by default; no automatic pushes. No telemetry. No internet need for core functions. Only user-enabled integrations and the optionally disabled anonymous update check may use internet endpoints; never send project contents as part of update checks.

### 4.4 Execution environments and concurrent workspaces

| Environment | Observation | Explicitly authorised execution |
|---|---|---|
| Native Linux | Standard ROS discovery, local collector/environment | Scoped host process using selected installed distro and overlay |
| Docker container | Discover externally where permitted; otherwise use an approved collector or agent within the container | Execute only in an explicitly selected container and approved working directory/ROS setup, with user-granted capability |
| Remote host / robot | Standard ROS observation or authenticated agent | Structured agent operations and target policy; no general remote shell |
| Recording | Offline graph and data inspection | Read-only; re-publish is a separate approved operation on a real target |

Introduce an `ExecutionEnvironment` abstraction independent of workspace, source ID and runtime target. It records environment ID, kind (native/container/remote/recorded), stable selected container identity or authenticated agent, distro, Python ABI, RMW, ROS overlay, approved path mappings, operation capabilities and version. Do not mount arbitrary project roots into an existing container, run or install Docker automatically, grant a container privileged mode, or give KINEVIUM/AI blanket access to the Docker socket.

**Container execution (decided):**

| Path | How | Status |
|---|---|---|
| **Agent inside the container** (reference) | The user installs `kinevium_agent` in the image and pairs it like any remote target (§9.4). KINEVIUM never touches the Docker socket | Supported, tested in CI |
| **Docker CLI for one named container** (optional) | The user explicitly approves KINEVIUM running `docker exec` against one named container. The approval card states plainly that Docker socket access is **root-equivalent on the host**. Never available to AI clients; revocable; approval invalidated if the container ID or image changes | Supported with warning |
| **Engine and networking** | Reference: Docker Engine with `--network host`, because DDS discovery across Docker's default bridge network is unreliable. Podman (rootless) best effort | Validated in Phase 4 |

If neither path is available, observe the graph and show execution as unavailable. Changes to container identity, image/overlay or approved paths invalidate assumptions and relevant pending approvals. Runtime observation remains independent of how ROS was installed. Add container fixture(s) to early compatibility testing; do not claim every container engine/network mode will be supported in 1.0.

One workspace per window remains the UI model. Several KINEVIUM windows or local processes may inspect the same project concurrently. A workspace/repository coordinator uses interprocess locking and durable journal for writes, Git mutations, builds and shared state migrations, with read-only snapshots/cache access for secondary windows. Identify canonical workspace/repo paths and shared build/artifact destinations; coordinate across overlapping paths rather than only window IDs. Use compatible read transactions where possible and serialise only conflicting writes. Show the active operation and actor, queue/cancel a request or open read-only instead of corrupting state. Detect crashed/stale locks, reconcile journal and actual file/Git/build state before releasing; never blindly reuse a lock after unknown mutation. Use SQLite-supported concurrency rather than copying live databases unsafely. External editors and tools remain outside this lock; detect unexpected hash/revision changes before applying mutations.

## 5. Workspace, code and dependency analysis

### 5.1 Workspace scanning

- Discover colcon packages using `package.xml`, build type and build manifests; identify source roots, package overlays, install prefixes, underlays, ignored/excluded packages, nested repositories and detached worktrees. Start read-only; never initialise Git automatically.
- Detect multiple Git repositories at their actual roots, including submodules where supported. Associate every file, package and change with a repository ID or explicit `not versioned` status. Repository operations affect only that repository; cross-repository operations are separately tracked. Runtime-only and non-Git workspaces retain session history, source snapshots/notes where enabled, and inspection; Git revision history and AI-managed commits require Git.
- Watch saved file changes (including external editors and external AI tools). Debounce changes, ignore generated/build/install/cache/recorder/worktree paths by default and deduplicate scanner events caused by KINEVIUM's own operations. Reanalyse only affected file/package dependencies. Do not require direct external AI edits to be individually surfaced as AI actions; just reflect the saved state and validate/rebuild when requested. An unsaved buffer in another editor is not guaranteed observable or recoverable; never claim it was saved.
- Saved but uncommitted changes appear with separate `Uncommitted` state, neutral author attribution if unknown, current hash and timestamp. Distinguish filesystem save from Git commit. Show tracked/untracked/ignored files; don't auto-commit externally saved changes. An explicit in-app Save writes atomically and records the event. When Git is available it then **offers a commit**: a pre-filled message (file, source ID and the optional note) that the user confirms with one click or dismisses. KINEVIUM **never commits silently**. If no Git, persist a local edit event. Preserve pre-existing changes and do not stage unrelated files. On dirty/conflicting changes, present exact staged scope and allow cancel/resolve.
- Existing Git commit message provides factual history; optional notes accompany operations. Use verified author from commit or explicit actor; file watcher cannot establish which process/person authored a save unless reliable provenance exists. DCO sign-off applies to contributors to KINEVIUM and optionally to user projects depending on their policy (not forced onto unrelated repositories); don't claim sign-off on behalf of a user who has not agreed to it.
- ROS installations / built underlays appear as external with source location if discoverable. If source unavailable, continue runtime inspection with `External — source unavailable` and a question mark in code/provenance; not a hard runtime failure. No origin is informational until the user expects provenance or missing source causes a specific operation to fail.

### 5.1.1 Workspace trust and sensitive-data exclusions

A repository opened for the first time is **untrusted by default**. Trust belongs to the actual workspace/repository and environment identity; it is local user policy, not inherited from a README, agent patch, cloned metadata, container label or another project.

| Workspace trust state | Allowed by default / after explicit action |
|---|---|
| Untrusted | Safe non-executing static indexing and preview of permitted files; graph/runtime inspection; no workspace code, Git hooks/filters, shell commands, plug-ins or launch evaluation executed automatically |
| Trusted | Same inspection; user may explicitly request scoped build/test, approved launch evaluation and other appropriate project operations; target/sandbox permissions still apply |
| Trusted with integrations | Same trusted human workflow plus opted-in authenticated optional MCP clients with per-client, per-resource and operation scopes; AI access is initially denied, not implied by trust |

Trust does not automatically grant network, filesystem beyond scope, command, credential or hardware access. Viewing a project never runs its build, hooks, scripts, editor tasks, launch files or plug-ins. **Hardened Git on every untrusted repository (decided).** Git can execute repository-controlled code through hooks, the filesystem monitor, external diff/textconv drivers, clean/smudge filters, pagers and credential helpers. For every untrusted repository, all Git reads go through a single wrapper. It must restrict subcommands and arguments, sanitise inherited configuration and environment variables, block network access and apply the workspace exclusions to results. The following example illustrates one allowed lookup. The flags alone do not enforce the full policy.

```bash
git -c core.hooksPath=/dev/null -c core.fsmonitor=false \
    -c diff.external= -c core.pager=cat -c credential.helper= \
    -c protocol.allow=never --no-optional-locks --no-pager \
    rev-parse --verify HEAD
```

File contents are read with `git cat-file --batch` (raw blobs) instead of checkouts, so no clean/smudge filter or textconv driver runs; `diff` commands add `--no-ext-diff --no-textconv`. The wrapper is the only Git entry point in the core (lint rule forbids direct `git` subprocess calls elsewhere), and a regression test uses a fixture repository with malicious hooks, filters and fsmonitor configuration to detect unexpected execution, writes and network access. Once a repository is trusted, normal Git behaviour (including the user's own hooks) applies to explicitly requested operations only. Use isolated execution and explicit consent for trusted project code. Plugins are separate trust decisions. Revocation cancels applicable pending permissions and returns to limited inspection; never execute on a stale trust decision.

The user can configure **independent allow/deny policies** for indexing, recording, export, and optional AI access. Cover repository paths/files/directories, symlinks, named topics and service/action payloads, individual parameters, log streams, recordings and derived metadata. Conservative starting exclusions include known private-key/credential locations, environment secret files and tokens, plus generated caches; permit user-reviewed additions. Deny rules and explicitly ungranted content take precedence; policy is enforced on path resolution and data delivery, including summaries, search snippets, dependency previews, Git diffs/history, logs, attachments, recordings and exported derived values. A title/placeholder may indicate an excluded item without exposing its contents. No secret values in approval cards, audit logs, error output or generated summaries. Do not describe default detection as exhaustive.

### 5.1.2 User-controlled sandbox access grants (including AI)

**Default deny file contents to optional AI clients.** A user can manually add specific files or directories to an AI sandbox, or approve a client's explicit request for narrowly scoped access. A grant shows the requesting authenticated client, file(s)/directory, purpose, read/write distinction, scope/protected exclusions, duration and consequences; user can approve once or for an explicitly selected session, deny, or revoke. A broad workspace selection is not silently treated as permission to expose every file. **Session worktree scope (decided):** when an AI session starts with write permission, the user approves one grant covering **that session's own worktree(s) for the named repositories**, so the agent can read and write there without per-file prompts. Exclusion policies still apply inside the worktree; files outside it (the user's checkout, other repos, other sessions' worktrees) stay per-request. Metadata/graph/source-derived content must obey the same data classification and access rules. File grants do not authorise building, executing, sending to external services or operating hardware; those actions have separate scopes and confirmations. Do not allow an AI to grant itself access, change exclusion policies, discover excluded contents, or bypass the sandbox with alternate tool calls.

Resolve canonical paths within explicitly approved roots; check symlink/hard-link and path traversal risk, dynamically discovered dependencies, archive extraction paths and time-of-check/time-of-use changes. Deny unapproved dependencies and tell operator what extra resource is needed; no automatic expansion. Per-session file broker exposes only approved content, and sandbox workers receive only the files/read-only mounts necessary for the operation (or narrowly authorised writable scratch/worktree). Restrict filesystem, process, network, devices, credentials, inherited descriptors and IPC according to operation. Recheck access on each operation and after revocation or path changes. Record the grant/denial event, not sensitive content. Existing external MCP clients may have their own permissions and filesystem/network access outside KINEVIUM: KINEVIUM can enforce its own broker and managed sandbox, not claim to control an independently launched client or its model-provider data handling.

### 5.2 Language adapters

Runtime graph observation requires no source adapter. Each language plug-in handles executable/component discovery, source associations, declared endpoints, file dependency hints and optional safe editing conventions. 1.0 includes Python (`rclpy`) and C++ (`rclcpp`, `rclcpp_action`) at comparable scope. Other languages (Rust, Java, etc.) appear fully at runtime, with static analysis shown as unavailable, not incorrect.

Use pinned tree-sitter parser and grammar versions, including CMake grammar. Tree-sitter is chosen because it can parse partially written/non-compiling source without building it, unlike an approach requiring a complete compilation environment. Optional libclang precision later; do not rely on regex as the primary parser. The adapter corpus includes real rclpy/rclcpp examples, components, lifecycle nodes, includes, templates, dynamic names, syntactically incomplete code and false positives. Check supported grammars in CI on both ROS distros.

```python
from __future__ import annotations
from typing import Protocol

class LanguageAdapter(Protocol):
    name: str
    file_globs: list[str]
    def executables(self, package_dir: str, build_type: str) -> list[Executable]: ...
    def declared_endpoints(self, files: list[str]) -> list[DeclaredEndpoint]: ...
    def dependencies(self, files: list[str]) -> list[DependencyEvidence]: ...
    # Optional capability; no generic guarantee of correct semantic editing.
    def write_node(self, package_dir: str, name: str, code: str) -> list[str]: ...
```

Types in this sketch refer to the model defined in §6. Use Python entry-point groups `kinevium.adapters` and `kinevium.checks` for discoverable plug-ins. Installation/execution of a third-party Python plug-in is a user-authorised trust decision: plug-ins are code, not a sandboxed data file. Declare supported capabilities/version and isolate or disable failing plug-ins. `ament_python` console scripts (setup.py/setup.cfg), `ament_cmake` add_executable and component registration (`rclcpp_components_register_node[s]`), and mixed `ament_cmake_python` projects are supported; unresolved CMake variables/macros displayed with file and line evidence.

Declared extraction targets publishers, subscriptions, service servers/clients, action servers/clients, timers, parameter declarations and meaningful setup calls. Normalise types and ROS names when inputs are statically resolvable, e.g. `std_msgs::msg::String` → `std_msgs/msg/String`. For dynamic remaps, conditional calls, helper classes, variable topic expressions, generated macros or unsupported APIs, store raw expression/span and confidence. Do not label speculative endpoints as guaranteed. Pin queries/grammar versions; validate matched argument position per API (e.g. C++ action creation differs from create_publisher). Source hashes and line ranges enable exact code highlighting.

### 5.3 Dependencies: a separate relationship graph

Do not turn every file into a runtime node. The same canonical model has a distinct dependency projection with relationships and evidence.

| Category | Examples | Relationships |
|---|---|---|
| Source | `.py`, `.cpp`, `.cc`, `.hpp`, `.h` | Implements, imports/includes, executable source membership |
| Launch | `.launch.py`, `.launch.xml`, `.launch.yaml` | Includes, starts, loads component, passes argument/config |
| Configuration | `.yaml`, `.yml`, JSON where relevant | Parameter source, config reference, calibration metadata |
| Interface | `.msg`, `.srv`, `.action`, `.idl` | Defines type, uses type, generates bindings; dependencies from build metadata |
| Robot / simulation description | `.urdf`, `.xacro`, `.sdf` | Model includes, launch arguments, robot description consumers / simulation resources where discoverable |
| Build and package | `CMakeLists.txt`, `package.xml`, `setup.py`, `setup.cfg` | Builds, exports, depends on, executable registration |
| Visualisation and assets | `.rviz`, meshes, maps and other project files | Referenced resources, config, supporting file evidence |
| External | Underlay packages/libraries/installed resources | Depends on external identifier, origin or explicit unresolved |

Dependencies are typed directed edges, each with relation, source location, confidence and resolution state. Graph can show incoming and outgoing dependencies, affected nodes/package build impact and references. When an interface changes, identify known consumers and dependent packages; do not automatically predict every runtime effect. For Xacro/URDF/SDF includes, analyse declarative relationships and expose unresolved substitutions; don't execute arbitrary scripts automatically. Only analyse what can be inferred and surface uncertain edges. Add cross-navigation: graph node → files and dependencies, file → source implementations and known runtime instances.

### 5.4 Launch formats and provenance

Support Python, XML and YAML for static outline and runtime tracking. **Default is non-executing static analysis.** Python launch files are arbitrary executable code: do not import a workspace launch module or call `generate_launch_description()` during automatic static analysis. Parse AST/tree-sitter for recognisable declarations, include paths, parameters, substitutions, namespace, conditions and arguments. XML/YAML use safe parsers (no arbitrary object construction; avoid executing substitutions or shell commands). Display unknown values as unresolved expressions; do not flag missing nodes solely from an uncertain expected set.

If a user explicitly authorises deeper evaluation, run it in a separate **deny-by-default bubblewrap (`bwrap`) sandbox**. The user manually adds the necessary launch file(s)/assets or approves a specific request for additional paths (§5.1.2). Build a validated allow-list of read-only selected files/directories and minimal approved runtime dependencies (interpreter, selected ROS install/overlay and required loader libraries). Do **not** bind the entire host root or whole home, or silently mount the entire workspace. Any additional include/config/source file that is not already granted remains inaccessible; report the missing dependency and ask the user to approve it or leave the result unresolved. This is separate from target permissions and AI access; trust does not implicitly grant a mount. Only explicitly authorised disposable scratch may be writable.

```text
Sandbox policy (intent; implementation args established and tested in Phase 0)
  root: minimal isolated filesystem
  read-only: approved runtime dependencies + specifically granted project files
  writable: private bounded temporary directory only
  network: isolated / disabled
  process + IPC: isolated PID / IPC namespaces, no inherited privileged sockets
  devices: minimum needed for evaluator, no physical robot devices
  credentials: cleared environment, no host credential or private-key mounts
  execution: selected evaluator + launch file/arguments; timeout, memory/CPU/output limits
  output: bounded validated JSON graph description; no executable output
```

Generate validated per-environment arguments only after threat-model and isolation tests; avoid simplistic `--ro-bind / /`. Mask sensitive paths, verify actual mounts, namespace and device/file visibility, drop unnecessary privileges, close inherited descriptors and restrict subprocess/capabilities as supported. A read-only filesystem is not a confidentiality control if it is still readable. `bwrap` is a sandbox construction mechanism; the implemented policy and host capabilities must be validated rather than assuming it is a complete security boundary. If the required isolation, explicitly approved mounts or user namespaces are unavailable, refuse evaluation, explain why and retain non-executing inspection (no unsandboxed fallback). No evaluation on a physical target unless explicitly authorised and isolated; prefer dedicated development/simulation worker. The user may decline consent and still use the normal graph.

Runtime wrapper uses ROS launch APIs for supported formats, with explicit launch action. Record process startup/exit, package/executable or component, namespace, instance, remaps, effective launch arguments, parameter file references and contents (if permitted), host, timestamps and include path. Track component loads/unloads and lifecycle state separately. The include-chain mechanism must be prototyped across recursive and conditional launch files; unresolved runtime origin remains a normal state for external launches. Prefer actual launch telemetry over inference from static text. Support regular `ros2 launch` processes discovered without provenance, optional `kinevium_agent launch` wrapper on a remote target. Do not require rewriting users' launch files for passive observation.

## 6. Identity, correlation and model

### 6.1 Why a runtime name is not an identity

One source implementation can spawn several runtime instances and one process/container may hold multiple nodes. Multiple hosts or domains may legitimately have the same namespace and node name. Even identical FQNs may occur within a domain, and endpoints may not be sufficient for unique attribution. Never key the entire model only by `node.name`, by FQN, or by topic name globally.

| ID | Meaning / construction |
|---|---|
| WorkspaceId | Portable project UUID for layouts and associations. Allocate a temporary ID for a runtime-only view. |
| CheckoutId | Local identity of an opened workspace root. Keep it outside portable files. |
| RepositoryId | Persistent ID of each repository associated with workspace; root/remote hints not treated as unique secrets or universal IDs |
| SourceId | Stable ID of source implementation (repo/package/executable or component class + source association); maintain rename mapping and revision-specific code hash |
| TargetId | Stable user/agent-defined authenticated target identity; do not equate IP/hostname alone with target identity |
| DomainContextId | Collector's ROS distro/domain/RMW/overlay/target scope; domain numbers alone are not globally unique across disconnected environments |
| RuntimeInstanceId | Unique lifecycle instance within evidence context; generated ID, correlated with trusted agent instance/process/component record when available; distinguish restarts |
| TopicId | Scoped topic identity by observed graph context + fully resolved topic name; separately keep every actual advertised/interface variant |
| EndpointId | Endpoint identity within a collector/context and observation lifetime; use endpoint GID when provided as evidence, not a universal node ID |
| RevisionId | Repository ID + commit, working-tree hash/dirty state; runtime build ID separate from currently checked-out code |
| SourceVersionId | Unique key for one `(SourceId, RevisionId)` pair within the workspace. A non-Git tree uses a local snapshot revision. |

Same code on a simulator and robot, or multiple instantiations with different namespace, creates **separate runtime instances** even when manually confirmed as same source. If two identically named observations appear, do not overwrite or automatically merge. Where exact distinction is impossible with ROS graph observations alone, record ambiguous endpoint claims / unresolved observations and ask for evidence rather than fabricating unique process assignments.

Derive `CheckoutId` locally from the verified root identity. Reuse it across windows opening the same physical checkout, including path aliases. Give a clone or replacement root a new identity and start untrusted. Keep trust grants, credentials and recovery journals local. Coordinate writes by the affected physical resources, including the shared Git directory across worktrees. A portable workspace UUID or copied policy file cannot grant permissions or redirect recovery.

### 6.2 Correlation algorithm

Layered evidence; preserve the evidence used, confidence category, conflicts and user decision rather than a black-box match.

| Evidence | Strength |
|---|---|
| Authenticated launch/agent record with instance ID, target, executable/component, startup time and build revision | Verified where consistent |
| Corroborated process metadata and launch remaps, trusted local or remote agent | Strong |
| Package/executable or component class, known source membership | Strong for source association |
| FQN/namespace and launch configuration | Supporting; not unique identity |
| Endpoint GIDs (publisher/subscriber) with scope and lifetime | Strong for endpoint, supporting for node attribution |
| Declared/runtime connection overlap after resolved remaps and interface type | Supporting |
| Parameter structure/known YAML | Supporting |
| Name similarity alone | Weak; never merge automatically |

Steps:
1. Create scoped live observations from collector, track current/past endpoint identity, discovery timestamps and expiry. Trust target/process data only from the appropriate authenticated observation source.
2. Link launch record to runtime candidate if target/domain, timing, name and executable/component evidence agrees; record actual revision when known. Distinguish start lifetimes, PID reuse and component re-loads. For local unwrapped processes, inspect metadata only if permitted; process cmdline alone may not uniquely enumerate internal nodes.
3. Find source candidates based on repository/package/executable/component and resolved file membership. Determine candidate code and built artifacts independently from checked-out source.
4. Resolve declared endpoints using evidence-backed namespace/remaps/static substitutions. Compare with runtime endpoints by kind, resolved name and interface identity. Do not claim mismatch for dynamic/unparsed or unknown condition.
5. Store association as `verified`, `inferred`, `manual`, `unresolved` (with evidence, candidates and conflict reasons). Automatic association only on adequate non-conflicting evidence; never erase distinct observations.
6. If ambiguous, UI asks whether instances associate to the same source implementation or remain distinct; user may defer. Example: two `/controller` observations on simulator and robot can link to one source but must never become one runtime instance. Persist manual source mapping with reason, scoped to target/repo and re-evaluate after material changes. Record manual disassociation, node/file rename and moved source.
7. On restart or branch switch, retain source identity, named layout and source history where valid; new runtime lifetime and revision evidence as appropriate. Preserve historical relations, not current stale links.

ROS graph provides endpoint data such as node name, namespace, type, QoS and endpoint GID; a GID identifies an endpoint observation, not a guaranteed universal process/node ID. Component, host and process identity may be unavailable for externally launched nodes. Document these limitations clearly; the remote wrapper improves attribution without being required to inspect a system.

### 6.3 Code / declared / runtime layers

| Layer | Source | Answers |
|---|---|---|
| Code | Workspace source, build/launch files, packages, Git if available | What exists and changed? |
| Declared | Non-executing language/launch/interface analysis | What does code/config intend? |
| Runtime | Live ROS middleware observation, local processes and optional agent | What is actually visible and running? |

Each layer may be toggled. Multi-branch, multi-workspace-repo, multi-target/domain and historical models are distinct, joined through explicit associations. Build status and managed lifecycle state are separate from discovery presence. Example: source modified after a prior successful build → `uncommitted`, `build stale`, older runtime still `running` at previous revision, not magically running new code.

```mermaid
stateDiagram-v2
    [*] --> Declared: discovered source
    Declared --> Built: successful known build
    Declared --> BuildFailed: build error
    BuildFailed --> Built: repaired
    Built --> BuildStale: source changed
    BuildStale --> Built: rebuilt
    Built --> Running: observed instance starts
    Running --> Stopped: observed or tracked stop
    Running --> Crashed: verified unexpected process exit
    Running --> Unresolved: discovery disappears, cause unknown
    Stopped --> Running: new instance lifetime
```

This visual state diagram is an explanatory projection, not a single exclusive enum for every entity: code lifecycle, build result, runtime presence and managed ROS lifecycle state must be independent fields. Runtime-only nodes can exist without source/build evidence. Crash requires evidence beyond the disappearance of a node name. Managed lifecycle (`unconfigured`, `inactive`, `active`, `finalized`, unknown), components and shared process containers are distinct. Pending deletion from an agent branch is an overlay; confirmed deletion removes source from that revision but not historical/runtime records that still exist.

### 6.4 Canonical model (implementation-oriented schema sketch)

Pydantic classes are source of truth; JSON Schema generates TypeScript. Use default factories for collections and stable, typed IDs. Keep records linked rather than duplicating objects or overloading `SystemModel` with a single branch/distro field.

Index `sources` by `SourceVersionId`. Group versions by `source_id` for summaries and history. Two branches with different contents can coexist. For uncommitted changes include the content snapshot in the revision identity. Link a running binary to a specific version only when provenance supports it. A confirmed source with an unknown build keeps a null `source_version_id`. Validate key and reference consistency when accepting a snapshot or delta.

```python
from __future__ import annotations
from typing import Literal, Any
from pydantic import BaseModel, Field

class Repository(BaseModel):
    id: str
    workspace_id: str
    root: str
    branch: str | None = None
    commit: str | None = None
    dirty: bool = False

class Workspace(BaseModel):
    id: str
    checkout_id: str | None = None  # local only, omit from portable exports
    root: str | None = None
    repositories: list[str] = Field(default_factory=list)
    source_ids: list[str] = Field(default_factory=list)
    trust_state: Literal['untrusted','trusted','trusted_with_integrations'] = 'untrusted'
    policy_id: str | None = None

class Revision(BaseModel):
    id: str
    repo_id: str | None = None
    branch: str | None = None
    commit: str | None = None
    working_tree_hash: str | None = None
    dirty: bool = False

class Target(BaseModel):
    id: str
    label: str
    kind: Literal['unknown','local','remote','recorded']
    environment: Literal['unknown','development','simulation','hardware','recorded'] = 'unknown'
    host_hint: str | None = None
    capabilities: list[str] = Field(default_factory=list)
    policy_id: str | None = None
    environment_id: str | None = None  # references the execution environment
    agent_compatibility: str = 'unknown'

class ExecutionEnvironment(BaseModel):
    id: str
    target_id: str | None = None
    kind: Literal['native','container','remote','recorded']
    identity_hint: str | None = None
    distro: str | None = None
    rmw: str | None = None
    overlay_hash: str | None = None
    capabilities: list[str] = Field(default_factory=list)
    path_policy_id: str | None = None

class DomainContext(BaseModel):
    id: str
    target_id: str | None = None
    domain_id: int
    distro: str
    rmw: str | None = None
    overlay_hash: str | None = None
    collector_id: str
    environment_id: str | None = None

class Evidence(BaseModel):
    kind: str
    detail: str
    path: str | None = None
    line: int | None = None
    observed_at: float | None = None
    origin: str | None = None

class InterfaceVariant(BaseModel):
    id: str
    declared_name: str
    type_hash: str | None = None
    definition_ref: str | None = None
    resolution: Literal['resolved','definition_only','unresolved','conflicting']

class DeclaredEndpoint(BaseModel):
    id: str
    kind: str
    name_expr: str
    resolved_name: str | None = None
    type_name: str | None = None
    confidence: str
    file: str
    line: int
    adapter: str

class SourceImplementation(BaseModel):
    id: str  # SourceVersionId
    source_id: str  # stable SourceId
    workspace_id: str
    revision_id: str
    package: str | None = None
    executable: str | None = None
    component_class: str | None = None
    language: str = 'unknown'
    code_hash: str | None = None
    files: list[str] = Field(default_factory=list)
    declared: list[DeclaredEndpoint] = Field(default_factory=list)
    build_status: str = 'unknown'
    version_state: str = 'unknown'
    structural_summary: str = ''
    semantic_summary_ref: str | None = None

class RuntimeInstance(BaseModel):
    id: str
    context_id: str
    target_id: str | None = None
    fqn: str
    pid: int | None = None
    agent_instance_id: str | None = None
    container_id: str | None = None
    provenance_revision_id: str | None = None
    presence: str
    managed_state: str | None = None
    first_seen: float
    last_seen: float
    evidence: list[Evidence] = Field(default_factory=list)

class Association(BaseModel):
    id: str
    runtime_id: str
    source_id: str | None = None
    source_version_id: str | None = None
    candidates: list[str] = Field(default_factory=list)  # candidate SourceIds
    status: Literal['verified','inferred','manual','unresolved']
    evidence: list[Evidence] = Field(default_factory=list)
    reason: str | None = None

class Endpoint(BaseModel):
    id: str
    context_id: str
    runtime_id: str | None = None
    candidate_runtime_ids: list[str] = Field(default_factory=list)
    gid: str | None = None
    kind: str
    topic_id: str | None = None
    interface_id: str | None = None
    qos: dict[str, Any] | None = None
    evidence: list[Evidence] = Field(default_factory=list)

class Topic(BaseModel):
    id: str
    context_id: str
    name: str
    interface_ids: list[str] = Field(default_factory=list)
    endpoint_ids: list[str] = Field(default_factory=list)
    rate_hz: float | None = None
    bytes_per_s: float | None = None
    rate_state: str = 'unmeasured'
    last_sample_ref: str | None = None

class Dependency(BaseModel):
    id: str
    from_id: str
    to_id: str
    relation: str
    confidence: str
    evidence: list[Evidence] = Field(default_factory=list)

class Change(BaseModel):
    id: str
    t: float
    actor: str | None = None
    origin: str
    op: str
    reason: str | None = None
    revision_id: str | None = None
    repo_id: str | None = None
    source_ids: list[str] = Field(default_factory=list)
    status: str
    operation_id: str | None = None

class Issue(BaseModel):
    id: str
    code: str
    severity: Literal['error','warning','info']
    subjects: list[str]
    title: str
    detail: str
    suggested_fix: str
    evidence: list[Evidence] = Field(default_factory=list)

class SystemModel(BaseModel):
    schema_version: int
    sequence: int
    t: float
    workspaces: dict[str, Workspace] = Field(default_factory=dict)
    repositories: dict[str, Repository] = Field(default_factory=dict)
    revisions: dict[str, Revision] = Field(default_factory=dict)
    targets: dict[str, Target] = Field(default_factory=dict)
    environments: dict[str, ExecutionEnvironment] = Field(default_factory=dict)
    contexts: dict[str, DomainContext] = Field(default_factory=dict)
    sources: dict[str, SourceImplementation] = Field(default_factory=dict)  # by SourceVersionId
    runtime: dict[str, RuntimeInstance] = Field(default_factory=dict)
    associations: dict[str, Association] = Field(default_factory=dict)
    interfaces: dict[str, InterfaceVariant] = Field(default_factory=dict)
    endpoints: dict[str, Endpoint] = Field(default_factory=dict)
    topics: dict[str, Topic] = Field(default_factory=dict)
    dependencies: dict[str, Dependency] = Field(default_factory=dict)
    changes: dict[str, Change] = Field(default_factory=dict)
    issues: dict[str, Issue] = Field(default_factory=dict)
```

This is a schema sketch, not finished source code. Add typed records for files/packages, launch origins, process/container membership, parameters (type/value/description/constraints/YAML drift), TF edges (parent/child/static/source/rate/age), services and actions, test/build results, agent sessions, layouts, samples, approvals, workspace trust/exclusion policies, sandbox grants, agent compatibility and certificate status, operation/lease coordination and transfer manifests/progress, and recording index. Security policy and credentials are owned by the core/agent policy manager, not exposed to the general workspace/graph model; show only filtered non-secret status and references to authorised observers. Grants include identity, explicit resource scopes, operation, provenance, creation/expiry and revocation. Leases and transfers carry stable operation IDs and target/session/resolution state. Never treat writable project metadata as authoritative approval or permissions. Use references for large telemetry, separate data plane from graph state. Distinct scopes are visible in every UI and protocol query. Preserve multiple conflicting types in `Topic.interface_ids` with endpoint-specific associations; UI simplifies the common topic into one object with an explicit conflict list. A true single type is displayed only when resolved consistently. Don't pretend conflicting types can communicate via normalisation.

### 6.5 Persistent metadata

Portable, user-reviewable files can include `.kinevium/summaries/<repo>/<package>/<source-id>.md`, layout JSON, explicit associations and notes. Front matter stores source ID, code hash, author/type and update timestamp. Manual semantic summary can be stale; factual structural details regenerate automatically. No model-specific, secret, ephemeral IDs or bulk recordings committed by default. Local journal and recovery state stored per local CheckoutId outside repository, with portable export controls.

## 7. Runtime observation, inspector and diagnostics

### 7.1 Collectors and target/domain boundaries

- Separate collector context/process per independent ROS domain/environment. Core aggregates their models via scoped IDs and IPC; no implicit bridge between agent worktrees, robot and simulator domains. If two targets are in the same discoverable ROS domain, deduplicate observations using corroborated endpoint evidence and preserve target attribution as unknown unless verified. Domain separation is visibility/isolation, not security by itself.
- Graph poll ~1 Hz using standard graph APIs, with debouncing / appropriate grace periods and diffs. Collect names/namespaces, types, endpoint identities and QoS. Filter KINEVIUM's own instrumentation by default, but allow it to be inspected.
- Parameters fetched lazily for selected nodes; listen for parameter events; use bounded concurrent service work (target 16 in flight per collector, configurable). Confirm edits with old/new value, node instance, target, type/range/read-only constraints; export selected changes as YAML with explicit path, no silent overwrite.
- TF via `/tf`, `/tf_static` with appropriate QoS; distinguish static from moving transforms; track ages against relevant clock and explicitly handle simulation time changes. Frame publisher evidence may be incomplete.
- Managed lifecycle via available service state; components via container/agent records and discoverable interfaces; do not activate lifecycle nodes automatically.
- Logs: observe permitted `/rosout`, process stdout/stderr where launched or accessible through agent, build/test output. Filter by node name, instance where evidence permits, target, severity, time, substring. Do not equate messages sharing a logger name to a verified process. Keep a bounded on-screen ring, optionally persist full observed logs with session. Mark dropped/rotated logs and unresolved origin. The integrated **terminal pane** (in 1.0) is user-initiated and never reachable by MCP clients or remote agents; it grants no AI shell access. In an **untrusted** workspace it sources only `/opt/ros/<distro>/setup.bash` and shows a banner that the workspace overlay isn't loaded (sourcing `install/setup.bash` runs project-generated scripts). In a **trusted** workspace it sources both.

### 7.2 Services/actions and performance

Represent service and action servers and clients with actual available types and endpoints. ROS service/action metadata, full payload, introspection and observation vary by ROS version and how introspection is configured; mark unobserved data instead of asserting all traffic is recorded. Connecting to a service/action for execution is a mutating operation subject to permission policy. Never call it merely to determine whether it works.

For publishers/subscribers compare reliability/durability and additional supported QoS policies (history, depth, deadlines, lifespan, liveliness, etc.) as applicable; unknown or system-default values remain unknown until resolved. QoS profile used by KINEVIUM sampler must be compatible with observed publisher(s), or use appropriate limited multiple subscriptions where useful without double-counting. Avoid default one-profile claims that all publishers will be observed. Topic sampling uses a separate bounded worker, not blocking graph/approval processing.

### 7.3 Rate and bandwidth monitoring (`RATE_LOW`)

KINEVIUM must not display an unmeasured rate as zero. A sampling subscription observes **receive rate** at that location; it may differ from actual publication frequency due to QoS, network loss and CPU limits. Prefer measuring close to publisher/consumer as requested, particularly via remote agent. Report location and sampling limitations.

| Mode | Behaviour |
|---|---|
| Automatic | Lightweight, budgeted monitoring, prioritises explicitly expected-rate topics/important topics and limited opportunistic measurements; all other visible topics may be unmeasured |
| On demand | When user selects a topic, collect a detailed window until closed; no unnecessary permanent subscriptions |
| Continuous | User-configured critical topics remain sampled; budget and limits visible; prefer agent-side aggregation |

User can configure expected receive rates, relative tolerance, warm-up, sample/time window, persistence before warning, measure-on target and explicit stopped/no-data timeouts. Recommended defaults for 1.0: 5 s warm-up, at least sufficient samples/time window for configured frequency, 3 consecutive below-threshold windows before `RATE_LOW` warning, hysteresis/recovery; slow/event-driven topics require appropriately long window and must not be flagged based on no known cadence. No guessed reference for a topic with no configured/verified expectation. Unknown type, unauthorised sampling, incompatible QoS, stale stats or resource saturation yield `unmeasured` or `unreliable`, not a low-rate false alarm.

Illustrative configuration:

```yaml
expected_rates:
  /camera/image_raw: {hz: 30, tolerance: 0.10, measure_on: robot}
  /arm/joint_feedback: {hz: 100, tolerance: 0.05, measure_on: robot}
always_measure: [/joint_states]
monitoring:
  automatic: true
  warmup_s: 5
  warning_windows: 3
  ui_preview_hz: 5
  high_bandwidth_preview_hz: 1
```

Above example is generic; no package or robot convention is built into KINEVIUM. Stats show expected/observed rate, sample count/window, bandwidth, measurement point, last observation, QoS/decode status, and age. For an expected topic with compatible active sampling and a configured timeout, distinguish `NO_DATA` from `RATE_LOW`; if absence may be due to sampler/network, explain that. For no publisher at all use separate `NO_PUBLISHER`. If rate monitoring is disabled, show expected value but no warning from missing samples.

### 7.4 Universal message inspector / custom interfaces

Use observed type identity and exact interface definitions; never assume a name uniquely guarantees a schema version. Resolution cascade:

1. Use available locally installed message/service/action interface type support in the appropriate ROS environment and compare type identity/hash when available.
2. Locate workspace `.msg`, `.srv`, `.action`, `.idl` declarations and dependent definitions; display schema immediately when parseable, even if not yet built. Use matching generated type support for decoding; build/install type support only with authorisation, since build scripts can execute code.
3. Where supported, query runtime type descriptions (e.g. Jazzy `get_type_description` where provided and permitted) and compare schema/type hashes. The available description does not automatically guarantee a dynamic deserializer in Python; show `definition only` if decoding support unavailable.
4. **Pure-Python decoding with `rosbags`.** When no generated type support is available but a definition is (workspace `.msg`/`.srv`/`.action`, runtime type description, or a recording's embedded schema), register the definition with the `rosbags` library and deserialize CDR directly, with no build. **Phase 0 verification:** licence compatibility with MIT redistribution, `.msg`/`.idl` coverage (nested, bounded/unbounded arrays, constants, `.action`/`.srv` parts), correctness against generated type support on Humble and Jazzy for the fixture interfaces, and performance at preview rates. Keep it behind the decoder interface so it can be swapped.
5. If authorised remote agent has compatible type support, decode locally on target and send bounded structured sample plus schema/type identity, avoiding transfer of heavy raw payload by default. This is especially useful for custom interfaces unavailable on desktop and older distributions where runtime type description support may differ.
6. If unresolved or incompatible, keep topic/node visible and report exact missing definition/type support/version or conflicting hash. Show advertised type, known schema/fields if any, serialized size/timestamp and bounded raw preview **only if** payload access is available. If no compatible subscription/serialized payload is obtainable, state precisely why; never invent raw values.

Three tabs:
- **Decoded:** hierarchical tree with expandable nested messages and arrays, field types, values, sample timestamp, source/target, truncation counts; semantic units only when provided by interface documentation/explicit user configuration, not assumed from field name.
- **Definition:** original/normalised schema, field names/types, dependent interface definitions, type hashes where known, source path or agent origin and revision.
- **Raw:** limited serialized bytes (hex/base64) and metadata for advanced debugging; preserve exact accessible payload in recording when chosen. No unbounded binary allocation/rendering in UI.

Example generic custom interface (illustrative):

```text
/joint_feedback — custom_interfaces/msg/JointFeedback
├── header
│   ├── stamp
│   └── frame_id: base_link
├── joint_id: 3
├── position: 1.245
├── velocity: 0.034
├── torque: 42.8
├── temperature: 48.2
└── fault: false
```

Large arrays truncated visually with count, choose expansion / explicit download; show message size not arbitrary bytes. Optional special renderers later for images/point clouds, not required for generic tree. For large samples, receive/record at target where feasible, preview at limited rate and size. Decode failures are informational/warning with details; type conflict is a diagnostic. When different advertised types share a scoped topic name, preserve **all** variants in internal model and make the UI topic label read `Multiple types` with an inspector list. Never associate incompatible publisher/subscriber as an ordinary connected same-type pair.

## 8. Workspace operations, version history and recovery

### 8.1 Build and test

`colcon build --packages-select ...` or appropriate dependent package selection using resolved dependencies; explicit chosen build/target/revision/environment, never auto-build user code just because graph is opened. Build executable and tests in chosen workspace (or agent's own isolated worktree); stream output, parse GCC/Clang, Python and colcon errors with original log links. Record build manifest/revision/hash, package status, start/end timestamps and known install overlay; mark stale when source changes after successful build. Preserve last successful build separately from current build failure. `colcon test` and `colcon test-result` run on request; keep per-package and revision result, original logs, unknown/skipped/incomplete results. Build/test execution may run arbitrary project code: apply permission policies and isolate AI runs from hardware wherever possible. Never assume a build or test is harmless solely because of its command name.

### 8.2 Manual and external workflows

A complete human workflow requires no MCP:
- Observe filesystem saves, scan and update graph; distinguish uncommitted changes from committed revisions.
- For in-app quick-edit use atomic write, validate changed file and optionally build/test on explicit request. Save = local change event followed by a one-click **commit offer** with a pre-filled message; dismissing it leaves the change uncommitted. Not all projects require Git; never stage, commit or push silently.
- External editors and coding assistants that write directly do not need MCP-specific feedback. Treat them as filesystem changes; refresh correctness indicators and preserve observed file versions in local recovery metadata when appropriate. No fabricated reason/actor. The user saves in their editor. KINEVIUM can show whether the saved file has been indexed, whether build/test passed when run, and whether an operation is pending. Do not claim editor buffers or external commands are within KINEVIUM control.
- Manual summary and notes editable even without AI. Auto-update structural model following each completed operation. Human or optional semantic summary preserved/stale-labelled.

### 8.3 Git integration and cross-repository projects

One repository may have its own branches, worktrees, tracked files and dirty state; a workspace can span multiple repositories. Identify affected repo before write and scope commits. A multi-repository operation is a transaction group: log each repository result and failures; no claim of an atomic Git commit across independent repos. If any target repo lacks Git, restrict versioned AI writes to known repos and explain alternatives; inspection still works. Git actions require validated safe state. Never overwrite unrelated uncommitted work, force push, or automatically push.

Historical views show actual commits, file diffs, source IDs, structural changes and optional notes, within the selected trust and access policy; excluded paths and sensitive content are not exposed through historic revisions or derived diffs. Compare two branches/commits (including dirty snapshot when explicitly captured), launch configurations, runtime sessions or recorded-vs-live graph using explicit scope and identity mapping. Visualise `added`, `removed`, `modified`, `moved`, `uncertain` and evidence; link to line diff and affected dependency graph. Comparison is read-only. Source meaning changes are not inferred solely from formatting differences; separate text diff from declared/graph diff.

### 8.4 Optional AI versioning and multi-agent workflow

AI tools are optional; first-class project editing remains human. If users enable MCP-managed writes in a trusted workspace with integrations enabled, each authenticated session gets an ID, actor label, isolated Git branch/worktree **per writable repository**, explicit per-resource sandbox grants and operation permission set, and optionally a distinct ROS domain/collector for simulation. Grant only the files or paths furnished/approved by the user; no AI-controlled unrestricted working-directory access through KINEVIUM. Use workspace-local or user data worktree directory outside scanned paths, excluded from main index. Build/install/log directories per worktree. No main-branch writes by AI; no implicit merging. Session overlays are shown on base graph only while enabled, with individual change IDs and affected source IDs.

Each authorised successful logical write produces one scoped commit per affected repo and one durable change transaction with required reason, file diff and dependency information. Failed operations remain logged, recover partially applied edits safely; do not silently create misleading commits. Direct external edits outside MCP do not receive fabricated commits/reasons.

Accept operations:
- **Accept individual change:** preview commit, affected files, prerequisites and destination revision. Apply selected commit via cherry-pick or equivalent controlled change application onto current user branch; record source commit ID and resulting commit ID. If prerequisites needed, require user to accept/include them or deny/rework; no partial silently broken merge. User may select multiple dependent commits. Preserve reason and attribution.
- **Accept entire session:** preview all pending changes, conflicts and dependencies. For a clean unaccepted branch, merge with an explicit `--no-ff` merge commit, preserving original AI commits. If some changes were individually accepted, reconcile already-applied patch IDs/ancestry and present a controlled integration plan so no duplicate or reverted change is introduced; controlled rebase or a reviewed integration branch may be necessary. Destination dirty state must be resolved/stashed by explicit user choice, never blindly.
- **Revert:** pending change can be reverted via commit on its worktree; accepted change should create a reviewable `git revert` or equivalent on user branch, not history rewriting. Reverting a merge/compound change may require selecting mainline and dependencies; display plan and require confirmation. Maintain event linkage and do not auto-revert unrelated work.
- **Conflicts:** before merge, check file overlap, Git merge-base/diff and mergeability (sandbox/temp index or dry-run); evaluate known dependency edges and branch/revision relationships. A shared file is potential conflict, not certain semantic conflict. Detect changed shared interfaces/build config, missing dependencies and incompatible declared endpoints. Show exact evidence and desired branch. Controlled rebase on own branch only, with preview and recoverable old ref; ask before resolving conflicts/rewrite of agent history. No automatic force-push or destructive reset. Re-run relevant builds/tests on request after integration.

Agents may disconnect. Preserve their completed commits, branch/worktree and journal; pending changes remain reviewable. Ten-minute **autosave checkpoint** captures eligible dirty state, summaries, model, UI layout and operation metadata, without automatically accepting or pushing changes. Completed commits and operation events are persisted immediately, not only after ten minutes. Do not auto-execute abandoned approvals. On reconnect, authenticate and explicitly reattach appropriate session, or start a new one. User can archive/delete orphan worktrees after reviewing uncommitted contents and pending approvals.

### 8.5 Transaction recovery, persistent journal and incomplete operation detection

Use a durable SQLite event journal (WAL/appropriate sync, migration and integrity checks) and explicit operation state machine: `requested → authorised → prepared → running → completed/failed/interrupted/cancelled`. For changes include touched file hashes and exact commit-before/after refs; for builds/tests include subprocess metadata and log path; for target operations include target, target-side receipt, prior state and approval ID. Persist intent **before** mutation and terminal outcome after confirmation. Use stable operation IDs and idempotency checks where feasible. For external side effects that cannot be known, mark `unknown` and require verification, do not automatically repeat.

- Write local files to temporary siblings plus atomic rename, bounded backup/restore for authorised edits, avoid partial writes.
- Separately snapshot eligible unsaved in-app buffers and workspace metadata every 10 minutes; do not promise recovery of unsaved external editor state. The interval is configurable.
- On startup detect incomplete operations, active/orphaned builds, worktree/index conflicts and recording chunks with missing finalisation. Re-open logs and inspect actual files/commit/target state; present recovery options (resume safe local job where possible, reconcile, mark incomplete, inspect, restore authorised snapshot). No automatic re-launch of hardware or re-execution of unconfirmed commands.
- Preserve auditable prior outcomes. Recovery checkpoints are not merge approvals, commits or pushes. Keep local recovery paths out of Git; enforce retention and privacy; user may export or clear after review.

## 9. Target networking, authenticating and hardware permissions

### 9.1 Target classification and configuration

| Classification | Default |
|---|---|
| Unknown / implicit local graph | Inspect only; do not assume physical isolation |
| Development computer | Explicitly configure allowed local build/test/run operations |
| Simulation | Execution only after explicit user authorisation of target, environment and permitted actions |
| Physical hardware | Inspect by default. Human may initiate explicitly authorised operations; AI runtime mutation requires per-action human approval |
| Remote server | Inspect by default; explicitly authorised remote operations, including launch/stop/build where capability and policy allow |
| Recorded session | Read-only; independent authorisation needed for any republish/re-execution elsewhere |

`kind: remote` may have `environment: simulation|hardware|development|unknown`; physical classification controls restrictions regardless of transport. Do not trust AI-written config or labels such as `sim` alone to grant privileges. Target policy lives in trusted local configuration/agent policy with explicit human selection, not solely user-editable source in an agent worktree. An implicit local target is inspection-only until explicitly authorised for operations. User can centrally disable AI or any connection; classification reminders when newly discovered hardware may be reachable. For an actuator-capable physical system KINEVIUM does not replace separate safety controls.

`Target.kind` describes how the app reaches the target. `Target.environment` describes what it can affect. `ExecutionEnvironment.kind` describes where the process runs. A remote hardware target inside a container retains all hardware approvals. Unknown or contradictory classifications allow inspection only. A recorded target stays read-only. Recheck all three fields before dispatch and invalidate approvals after any material change.

```yaml
# Optional workspace metadata — target hints; cannot grant permissions itself.
targets:
  local:
    kind: local
    environment: development
  simulator:
    kind: local
    environment: simulation
    launch: example_sim/sim.launch.py
  robot:
    kind: remote
    environment: hardware
    host: 192.168.1.20
    agent: required_for_remote_operations
monitoring:
  automatic: true
expected_rates: {}
```

User selects trusted capability/policy separately (per target, actor and operation). For a real deployment choose explicit allow-list and observe unknowns; no source file grants permission by editing `kinevium.yaml`.

### 9.2 Permission model

Independent scopes: inspect graph, read source, read topic/parameter/log content, write selected workspace paths, build, test, run/stop, edit params, publish, call service/action, record, export. Role/agent identity, target-specific allow-list, path/repo scope, time scope, approvals, revocation. Read access also configurable because source, topics, recordings and logs may be sensitive. Use least privilege; default optional AI connection is graph inspection only until scopes enabled. No tool for arbitrary shell/network/proc execution beyond explicitly reviewed Ros commands/operations.

| Operation | Human | AI: authorised simulation/dev | AI: physical hardware use |
|---|---|---|---|
| Inspect graph | Allowed within connected scope | Allowed within granted scope | Allowed within granted scope |
| Read source/telemetry/logs | Configurable, authenticated | Configurable | Configurable, may be restricted |
| Edit source | Allowed in selected workspace | Scoped Git worktree, permission | Scoped source changes; deploying to physical target separately approved |
| Build/test | Explicit operation | Configurable in isolated dev/sim environment | Approval for execution on physical target or tests affecting hardware |
| Launch/stop/activate | Human-initiated, target confirmation/policy | Configurable only explicitly authorised target | Approval required per operation |
| Live parameter write / publish / service / action | Confirmed target and operation | Configurable within scoped safe simulation | Approval required per operation |
| Re-publish recorded messages | Explicit operation, target confirmation | Configurable only authorised simulation | Approval required and explicit operator control |

Stop is not universally safe (can interrupt required control); treat as mutation. Human may deny any request, revoke client scope and disconnect. Distinguish application authorization from OS/ROS authorization, and operator's independent physical safety procedures.

### 9.3 Approvals and execution flow

1. MCP client requests operation; policy gate validates actor session, access scope, target, revision, exact resolved parameters and required capability. Reject if unavailable/forbidden. For physical or other protected operation return `pending_approval` quickly with `approval_id`; no launch or mutation yet.
2. App shows approval card and desktop notification, even if not focused. Display operation, exact target identity/environment/domain, requesting actor, file/package/revision, arguments or old/new values, reason, permission scope and relevant diff/build state. Approve once or deny; allow inspect details before decision. Human-initiated mutations on physical targets similarly use explicit confirmation/policy gate; distinguish operator action and AI request.
3. Approval ID bound to operation hash (including target identity, actor, action, revision, values and expiry), single use, unpredictable nonce; default expire after 10 minutes or earlier on disconnect/target identity or relevant revision change. Show pending/approved/denied/expired/cancelled/executed/failed status in client/app. Revocable before execution. Do not treat approval as a persistent authorisation for unrelated actions.
4. At execution time revalidate policy, approval binding, target state and exact payload; remote agent validates authenticated requester, scope and approval independently. Reject replayed or altered requests. The core/agent performs only the approved operation; record actual target-side receipt, outcome and timestamps. Agent disconnect/timeout gives uncertain outcome until reconciled, not an automatic retry.
5. Journal approved, denied, expired and failed operations; sensitive detail redaction/export selection. On crash/recovery do not re-execute physical actions without explicit renewed confirmation.

```text
APPROVAL REQUEST                                Target: physical robot
Requested by: authenticated optional MCP client
Action: launch selected package / launch file
Revision: verified build / commit (or explicit unknown)
Arguments: exact resolved arguments
Reason: supplied by the requester
[Inspect changes]      [Deny]      [Approve once]
```

KINEVIUM approval gates KINEVIUM-mediated actions. It cannot stop unrelated ROS nodes, all external coding tools, hostile software or physical faults. Middleware isolation/domain IDs alone are not permissions. Treat physical safety as independent engineering responsibility; use real robot safety mechanisms and authorised operators.

### 9.4 Remote agent and networking

Read-only remote observation should work via standard ROS discovery where network policy allows even without agent. Agent is optional for local and external graphs, needed for reliable host/provenance, local sampling/recording and **KINEVIUM-mediated authorised remote commands**. No assumption that an IP address is a trusted identity. **Transport:** mutual TLS over WebSocket; use maintained standard cryptographic/TLS libraries.

**Pairing uses an operator-verified full certificate fingerprint and a one-time token.**

1. On the robot, the operator runs **`kinevium-agent pair`** in an interactive session (e.g. over SSH). It opens a pairing window of at most 5 minutes and prints, **to that terminal only** (never to journald, files or the service log):
   - the agent's **full SHA-256 certificate fingerprint**, as hex and as a **QR code**;
   - a **one-time pairing token** of at least 128 bits from the OS CSPRNG (`secrets.token_urlsafe(16)` or longer), also in the QR code.
2. In KINEVIUM, **Targets → Add remote agent** takes host/port and the token (typed, pasted or scanned). The app connects over TLS and **displays the full fingerprint it received**; the user confirms it matches the agent's terminal. No match, no pairing.
3. Only after that confirmation does the app send the token plus its own client certificate, inside the verified TLS channel. The agent checks the token (constant-time comparison), pins the app's certificate and closes the pairing window. The token is single-use; 3 failed attempts close the window, and reopening is rate-limited per agent.
4. Both sides now pin each other's certificate. Later connections are mutual TLS against the pins; any unexpected certificate change is refused and requires explicit re-pairing.

The agent **service** (systemd) never prints secrets; pairing is only possible through the interactive command. The Phase 0 review checks this method against the threat model; it doesn't redesign it.

**Authentication and certificate lifecycle (decided requirements):**

1. Agent and desktop generate keys and cryptographically random, sufficiently strong authentication secrets using maintained OS/library mechanisms; store keys/tokens in least-access, owner-only credential storage. No low-entropy default credentials, secrets in project Git or printing secret values to persistent logs. Pairing is disabled by default and opened deliberately by the operator for a bounded, short-lived window.
2. Verify the complete SHA-256 fingerprint against the trusted interactive display. A QR scan assists entry. Require explicit operator confirmation before sending the token. Reject mismatches and unexpected identity changes. Require proof of possession of the client key through the TLS library before enabling a paired session. Short codes, silent first-use trust and verification bypasses are forbidden.
3. Pairing secrets are unique, time-limited, single-use, robustly generated, scoped and invalidated on success, expiry or cancellation. Implement per-agent/client and global rate limiting/backoff on repeated failure; rate state cannot be bypassed simply by repeatedly reopening a window. Provide clear operator recovery, never fallback to unauthenticated access. Record failures without secrets. Establish verified peer pins and explicit target identity; retain trust provenance.
4. Use mutually authenticated TLS with validity, peer identity and pin checks on each connection. Certificates last one year. Begin automatic renewal 30 days before expiry over the existing authenticated channel. Verify the replacement key and peer identity, confirm the new pin on both sides, then retire the previous pin. Reject expired, revoked or unexpectedly changed credentials. If the trusted channel or key is lost, revoke the old association and pair again interactively. On revocation or loss of trust, close sessions and invalidate pending approvals. Check permissions separately for each operation.
5. After authentication, exchange protocol compatibility and capability manifests plus stable target IDs. Read-only default. Mutations require validated permissions and target-side coordination/approval; no generic remote shell. Agent runs under least privilege, resolves workspace/launch paths against approved scopes, enforces sensitive data exclusions and records process/instance/operation outcomes. Do not store pairing secrets in project Git. All agent↔core structured data/commands use authenticated transport. No custom ROS metadata/control message package.

Security review in Phase 0 includes threat model (MITM, unauthorized client, guessing, replay, identity replacement, revoked or expired certificates, leaked credentials and trust-change races), prototype handshake and secure negative tests. The full remote implementation and certificate lifecycle pass Phase 4 gates with a repeated security self-review before public release; do not enable operational remote control until those checks pass.

ROS 2 discovery setup is documented per distro and RMW. Jazzy supports discovery-range/static-peer options, whereas Humble uses its available discovery environment and middleware-specific peer profiles. Provide detected distro/RMW guidance; support standard graph API with supported RMWs.

**Candidate lossy-link options — conditional compatibility, not advertised support yet.** DDS on local LAN is the baseline. Evaluate two Zenoh deployment options before recommending either for a supported distro/platform/architecture:

| Candidate setup | How | Intended use, conditional on validation |
|---|---|---|
| Bridge the link | Each side retains normal DDS RMW; evaluate `zenoh-bridge-ros2dds` to bridge explicitly selected traffic between networks | Existing robot software may not require changing RMW; test graph observability, type/QoS, traffic routing, duplicate/missing observations and isolation |
| End-to-end Zenoh | Evaluate `rmw_zenoh` with router / supported distribution installation | New systems or teams standardising on a compatible RMW; verify availability, builds, discovery and behaviour |

The mTLS WebSocket control channel is independent of the RMW, subject to reachable/authenticated network and transport validation. Reference compatibility tests: Fast DDS and Cyclone DDS LAN for Humble/Jazzy, optional Zenoh bridge and `rmw_zenoh` for each candidate distro/architecture where actually available, including simulated packet loss/latency, permitted topic routing, type support, domain and duplicated observations. Do not claim both Zenoh approaches support both distros until verified. If a candidate is unavailable or fails, document the unsupported combination, retain native DDS/other validated methods and revisit after testing. No automatic middleware switch or bridge installation. Multicast/Wi-Fi reliability, firewalls, NAT, discovery servers and multiple disconnected networks may require deployment configuration. DDS observations are untrusted metadata until corroborated by authenticated agent; a trusted LAN model may suffice for passive experimentation, **not** unrestricted remote control. SROS2 documentation covers strict DDS authentication/access policy where available and appropriate, including distinct enclaves and permissions. Display active transport/security capability, not a misleading blanket secure icon.

Local endpoints: bind WebSocket and MCP HTTP to `127.0.0.1`, use random per-launch credentials or explicit scoped tokens, no unrestricted origin in Electron. Protect agents/API with least privilege; do not expose ports/credentials automatically. Secure Electron: context isolation, no Node integration in renderer, restrictive preload IPC, Content Security Policy, input/path validation and safe subprocess argument vectors (never interpolate a shell string). Treat source, messages, logs, project metadata and descriptions as untrusted display data; sanitize Markdown/HTML and prohibit command execution from contents.

**Desktop credential storage.** Keep secrets in the main process. Check Electron `safeStorage` availability and the selected Linux backend before persisting anything. Use a supported keyring. Treat `basic_text` as unavailable. If an existing keyring is locked, offer unlock/retry or session-only use. Never downgrade an existing store automatically.

If no secure backend is available, default to memory for this session. The user may explicitly choose local file storage after a warning that other processes running as that user could read it. Create a private directory (0700) under `~/.local/share/kinevium/` and an owner-only file (0600) outside every workspace. Reject symlinks, wrong ownership and unsafe permissions. Keep a visible warning while this option is active and offer migration when a keyring becomes available. Credentials are **never** written to the project, `.kinevium/`, recordings, exports or Git; a pre-commit check in the KINEVIUM repo and a scanner test for user workspaces enforce this. Limit log exposure, allow revoke/rotate. Document trusted-network assumptions and threat boundaries.

### 9.5 Multiple developers: authoritative target-side operation manager

Multiple authorised clients/developers may observe one target concurrently, with separate access scopes, identities, sampling budgets and audit records. Read-only requests never acquire a mutation lease. Agent implements an authoritative target operation coordinator shared by all clients; mutations that conflict in target/domain/process/lifecycle, live parameter/control resources, deployment/workspace or shared build artifacts are serialised or rejected before execution. Default conservative exclusive lease for physical control-affecting actions or related resource set; finer-grained locking only after tested safe conflict model. An operation manager is not a substitute for robot safety control.

- Before approval, show active conflicting work, requesting operator, target, resources and operation status. After exact approval, revalidate target/permissions/resource state against the coordinator; queue with explicit consent or return `busy`, never silently displace another operator or treat their approval as transferable.
- Lease bound to authenticated identity, operation ID and specific scope; bounded lifetime/heartbeat, release on verified completion or explicitly reconciled failure. Loss of lease/connection does not prove execution stopped. Block conflicting new mutations until actual state reconciled; do not blindly retry or auto-launch hardware. Cancellation must itself be authorised and supported by the operation; independent physical emergency/safety mechanisms remain unaffected.
- Remote agent, not the UI alone, enforces authorization, conflict checks, cancellation and exact action-specific physical AI approval. The journal captures request, wait/deny/conflict, granted lease and final target receipt. Observers remain available while a mutation is in progress, subject to permissions/budgets.

### 9.6 Agent protocol compatibility and secure degradation

Version both the envelope and individual capabilities (major/minor plus supported schema/capabilities). During authenticated handshake exchange supported version ranges, target identity, permission/capability manifest (as allowed), distro/environment and agent software version. Negotiate the intersection and display active status. Same compatible major with compatible minor and supported schema can use recognised functions; unknown fields handled safely, unknown commands never executed. Disable unsupported capabilities and all mutations if exact authorization semantics cannot be verified. Allow an **explicitly compatible** read-only subset when schema/authentication/identity checks pass; otherwise disconnect and explain how to update/re-pair. Do not assume compatibility by software version ordering alone, or fallback to unauthenticated/legacy unsafe transport. Transfer and recorder capabilities negotiated separately. Include mixed-version CI fixtures, staged updates, upgrade/downgrade validation, revoked identity, unknown capabilities, and clear recovery/docs.

## 10. Recording, rosbag interoperability, replay and storage

### 10.1 Session format and data scope

Use standard ROS bags rather than reinventing ROS message storage. A KINEVIUM session includes a versioned portable manifest, an indexed event journal / graph keyframes and deltas, and standard rosbag2 storage in **MCAP** on both distros. Jazzy uses MCAP as its default storage; **Humble** needs the plugin installed (`sudo apt install ros-humble-rosbag2-storage-mcap`). The app checks for the plugin at startup of recording and, if missing, shows that exact command (it never installs packages itself); without it, recording is refused with an explanation rather than silently switching format. Support importing existing MCAP and SQLite rosbag2 recordings through compatible readers; importing an ordinary bag does not reconstruct unknown source, launch, node graph or historical connection identities. Clearly mark inferred/absent metadata and do not invent a system snapshot.

```text
Example_Field_Test_001/             # portable session directory
├── manifest.json                   # schema/version, time range, scope, data policy
├── events.sqlite                   # event / diagnostic / revision / temporal index
├── graph/
│   ├── keyframes/                  # snapshots every 10 s by default
│   └── deltas/                     # sequenced, compressed when appropriate
├── messages/
│   ├── target-a/                   # standard rosbag2 metadata + split MCAP files
│   └── target-b/
├── logs/                           # observed ROS/process/build/test logs
├── parameters/                     # authorised snapshots/event history
├── interfaces/                     # known type schemas/hashes/definitions
├── diagnostics/                    # optional export of check evidence
└── metadata/                       # provenance, revisions, associations, clock and loss
```

Export bundles use the `.kinevium-session` extension; the plain directory works without any extension. SQLite for event indexes, JSON for manifest/project fields, MCAP for ROS payloads, chunk compression (e.g. Zstandard where appropriate), YAML for exported parameter snapshots, Git revision references (commit ID and dirty state/hash). Preserve necessary source snapshots optionally / explicitly for portable replay; avoid copying secrets or full repositories by default. Schema and migration plan: version integer, backwards-compatible additions where possible, migration on a copy or export, verify read-only older-session support for supported version(s). Never overwrite originals without explicit permission.

Record observed graph changes, declared/source metadata and selected revisions, all permitted logs/diagnostics/build/test events, parameter snapshots and changes, TF, service/action metadata and accessible observed payloads, topic samples or full topic payloads depending on chosen profile. Full profile means all **accessible and explicitly selected/permitted** data, not impossible middleware traffic or private process memory. For each category indicate included, excluded, unavailable, sampled or dropped. Include relevant schema/type support, timestamp and target context; recording metadata must identify software revision, dirty state, ROS distro/RMW, target identities and clock source. Track source timestamp when message provides it, receipt monotonic / session time and wall time, simulation time, clock offset/uncertainty across machines and clock discontinuities. Do not claim synchronisation beyond measured evidence.

### 10.2 Profiles

| Profile | Included |
|---|---|
| System | Graph model/events, authorised parameters, logs, TF metadata, diagnostics, build/test and revision provenance; no general full message payload copying |
| Selected topics | System + selected ROS payloads with selected QoS/limits; optionally include TF data/logs |
| Full | All accessible and explicitly permitted observed data categories and topics (including messages, logs, graph, parameters and diagnostics); estimate storage and require confirmation before starting; inability to observe exact service/action payload must be identified |
| Flight recorder | Rolling, bounded recent activity/data (configurable topics/categories); freeze/export on manual trigger or configured event, avoid automatic motion/command effects |
| Custom | Independently select topics, types, targets/domains, logs, parameters, graph, metadata, sampling/full, retention and storage |

Default System for low overhead, offer Full and selected/custom profiles, no recording of sensitive data without user control. Logs/parameters/messages may include secret tokens, credentials, personal info or proprietary data; provide per-category and path/topic allow/deny and redacted exports under the independent recording, export and AI access policies (§5.1.1); warn user that full recording can capture sensitive content. Default keep recordings local and out of Git. Explicit export/transfer only.

### 10.3 Storage and bandwidth targets

Uncompressed 1920×1080×3-byte RGB at 30 Hz = 186.624 MB/s ≈ 672 GB/hour (decimal, illustrative; protocol/overhead additional). Compressed stream at 10 Mbit/s = 4.5 GB/hour. Point cloud throughput 160 MB/s ≈ 576 GB/hour. A 100-byte payload at 100 Hz ≈ 36 MB/hour excluding overhead. Arbitrary camera and LiDAR throughput makes recording limits essential.

| Setting | Proposed default (configurable, validate during implementation) |
|---|---:|
| Session storage budget | 20 GB |
| Split recording file size | ~1 GB, subject to writer behaviour; also permit time splits |
| Minimum free disk threshold | 5 GB |
| Graph keyframe cadence | 10 s |
| Workspace recovery checkpoint | 10 min (completed operations immediately durable) |
| Flight recorder rolling horizon | 5 min, also enforce byte budget |
| Delete saved completed sessions automatically | Off |
| Heavy topic UI preview | ≤ 1 Hz with payload size cap |
| General open-topic UI sample | ≤ 5 Hz with payload size cap |

Show predicted rate/size and remaining disk; estimate from observed stream, clearly state uncertainty and include indexing overhead. Users can select destination and profiles. Configure absolute/relative thresholds, bounded queues, backpressure, write concurrency and retention. Warn before limits; on reaching budget/minimum disk default gracefully stop high-volume recording or end session per explicit selected policy; do not silently truncate or downgrade profile without status. Options: stop, increase budget/change destination, reduce bandwidth/select topics, explicitly use rolling retention. Saved ordinary sessions are never automatically deleted by default; flight recorder discards oldest rolling segments per its explicit policy. With loss or corruption, record sequence gaps, reasons/known drop counts and incomplete-finalisation state, expose in replay. Flush and finalise segments and index atomically where feasible; verify hashes, do not claim perfect no-loss. MCAP can support indexed chunk compression; use supported rosbag2 plug-in and compatible writer on both distros, test compression and replay.

### 10.4 Remote high-bandwidth recording

Perform recording/decoding and aggregate rate near data source on the optional authenticated agent whenever available and user authorised. Agent writes to local disk with same budget/policy, sends compact stats and bounded previews to app; transfer entire encrypted/authenticated session/segments only on explicit request. Expose measured observation location, available disk/throughput and dropped-message data for each target. Multi-target sessions maintain per-target bags and unified logical timeline with clock uncertainty. If agent absent, allow local recorder with warning about network and QoS effects; avoid unconditional image/point cloud streams. User can import standard bags independently of live graph.

### 10.4.1 Resumable authenticated transfers

User explicitly selects transfer direction, source recording/file, authorised target, approved destination, and permitted data profile; show estimated size and credential/sensitive-content exclusions. Use authenticated agent connection with negotiated transfer capability and checksum integrity. Manifest records stable transfer ID, session/source identity, segment paths, size, content hashes (SHA-256), source revision, authorised scope and destination. Fetch only approved immutable segments or a finalised snapshot; if the source manifest changes, require explicit reconciliation/restart for changed content. Validate each chunk/segment against manifest, store partial data in a bounded temporary destination, persist validated progress, and resume only the missing verified chunks after reconnect and reauthentication. Never append unchecked bytes or trust transferred path names; reject traversal/symlink/extraction escape and unintended overwrite. Confirm free space and limits, allow pause/cancel and user-controlled cleanup. Reverify final complete file/segment and manifest size/hash before atomic finalisation, expose partial/failed status instead of claiming a complete recording. A checksum demonstrates integrity relative to authenticated manifest, not someone else's identity. Audit start/interrupt/resume/complete with IDs and sizes, not sensitive values. Transfers respect recording/export/AI exclusions and access policies and do not execute or re-publish imported content.

### 10.5 Replay, comparison and durability

Read-only replay reconstructs model from last keyframe + sequenced deltas, sends same app protocol events (tag `replay` to prohibit mutation). Show play/pause, seek, time source, speed, timeline event markers (build, node start/stop, warning, code change, recording gap). Target performance <1 s seek on defined indexed-session reference test, not guaranteed for arbitrary sessions/storage. Display accessible message at current cursor; sample drop annotations, unknown metadata. Compare two sessions, two cursor times, or recorded vs live using scoped source associations and explicit mapping. Replay never publishes messages by default; republish as a separate user operation into authorised simulator/target with policy/approval and explicit topic/interface mapping and clock behaviour. No auto hardware replay. Recovery checks incomplete chunk/index after crash; salvage completed segments when possible, mark gaps and never silently re-run hardware.

## 11. Optional AI connectivity (MCP)

### 11.1 Principle

KINEVIUM is entirely usable without AI. It does not host or call an LLM on its own.

**No AI API key, any AI.** KINEVIUM never talks to an AI provider, so it needs no AI API key and has no AI account settings. The model belongs to whichever MCP-capable client the user already runs: a paid subscription client, a free tier, or a client connected to a **local open-weights model**. Billing, model choice and data handling are between the user and that client. The only credential involved is KINEVIUM's own **local pairing token**, which authorises the client to call KINEVIUM's tools on this machine; it's generated by the app, never sent to any AI provider by KINEVIUM, and revocable in Settings. MCP offers existing AI coding clients a structured, optional way to observe the current project and help with authorised tasks. Initial interoperability tests: Claude Code, Claude Desktop and Codex, with compatibility documented per supported transport/client version; any compatible MCP client may connect. Authentication is mandatory for AI access, including stdio bridge credentials/validated session establishment; do not present tokenless example commands. Local HTTP Streamable transport only on loopback by default. Prefer ready-to-paste authenticated client config generated in app from current endpoint/token + per-client docs; do not expose credentials in debug logs. No internet AI connection automatically enabled by KINEVIUM.

### 11.2 Scoped tool catalogue (proposed)

All tools accept scope references where relevant (workspace/repo/revision/source/target/domain/runtime IDs), authenticate client identity, enforce permissions and return structured status/evidence plus pagination for large graphs. Read tools are not inherently universally allowed; use explicit authorised scope. Enforce workspace trust, manually added or explicitly consented file grants, and exclusion/data-derived scopes in every tool result; an authenticated client has no implicit direct file or telemetry access. All logical writes/mutations require a reason, including summary update; factual structural summary refresh happens automatically after model mutation, not via a second AI call.

| Read / inspect tool | Returns |
|---|---|
| `get_graph(scope, layer, filter, cursor?)` | Nodes, source↔runtime links, interfaces/endpoints, issues, confidence and next cursor |
| `get_node(source_id?, runtime_id?)` | Source, facts, optional semantic summary, parameters and connections permitted; ambiguity state |
| `get_dependencies(subject, direction, filter?)` | Known file/package/interface relations and evidence |
| `get_issues(scope, severity?)` | Scoped diagnostic checks |
| `get_topic(topic_id)` | All type variants, endpoints, allowed stats/latest sample and location |
| `echo_topic(topic_id, count, timeout_s)` | Bounded accessible decoded samples or explicit unresolved/unauthorised status |
| `get_logs(scope, severity?, since?, cursor?)` | Allowed filtered log data |
| `get_activity(scope, since?, cursor?)` | Durable change and operation history |
| `list_targets()` | Target identities/classification, granted capabilities, not secrets |
| `get_requests()` | Pending human tasks allowed for this session |
| `get_approval(approval_id)` | Status for this actor's authorised requests |
| `request_file_access(resources, operation, reason, duration?)` | Request human consent for exact resources and operation; returns pending/denied/granted status, never self-grants or reveals excluded data |
| `get_file_access_status(request_id)` | Allowed, pending, denied, expired or revoked scope; not proof of permission outside KINEVIUM |

| Scoped write tool | Required intent/behaviour |
|---|---|
| `create_package(repo_id, name, build_type, reason)` | New supported ament package with templates in worktree |
| `create_node(repo_id, package, name, language, code, reason, summary?)` | Write explicitly supplied source and appropriate build registration using supported adapter; no arbitrary shell |
| `modify_node(source_id, patch, reason, summary?)` | Validated bounded file patch to node scope and build/registration if specified |
| `delete_node(source_id, reason)` | Reviewable file/registration diff; check references and dependency impact, commit if accepted operation, no destructive history reset |
| `edit_launch(file_id, patch, reason)` | Validate structured file patch and format; no execution during analysis |
| `connect(from_source, to_source, topic, msg_type, qos, patch, reason)` | Request explicit source changes/patch(es) that realise relationship with adapter validation; adding diagram edge alone does not write working communication logic; no guarantee of synthesising correct callback/control behavior |
| `update_summary(source_id, text, reason)` | Write optional semantic summary for exact hash and actor; never misrepresent semantic summary as automatically verified |

| Run / mutation tool | Constraints |
|---|---|
| `build(repo_or_workspace_scope, packages, reason)` | Isolated approved workspace/target, stream logs; build code may execute |
| `run_tests(scope, packages, reason)` | Same permission and target policy; structured results |
| `launch(target_id, launch_file, args, reason)` | Explicitly authorised simulation/dev; physical AI requires exact approval |
| `stop(target_id, instance_or_launch_id, reason)` | Same policy; only authorised tracked operation/scope |
| `set_param(runtime_id, name, value, reason)` | Type/constraints, unlocked scope; physical requires approval |
| Structured publish/service/action (if enabled) | Exact target/interface/value, explicit scope and per-action target approval; not general shell, disable by default |

Optional permissions granular (initial authenticated graph visibility only within its granted scope; file contents denied by default), explicit approved file/resource read/write, build/test, simulation run/mutate, hardware approval request and recording access. No automatic changes to current branch, scope escalation or policy via AI patch. AI receives structured errors with reason and pending approval ID and can poll; no repeated action on already executed capability token.

### 11.3 Human requests and optional summaries

MCP clients initiate tool calls; the app cannot assume ability to drive their models. An **Ask connected assistant** button is shown only when user wants it. Queue requests (`id`, type, source ID/revision/hash, selected scope) with pending status, include pending count in granted tool results, `get_requests()` for polling and Copy prompt fallback. If an explicitly connected client supports sampling/other mechanisms, use only with permission and document behaviour; queue remains universal path. Requests time out/cancel, completed result is attributed. Manual summaries and automatic factual structural summaries remain core features, whether MCP available or not.

### 11.4 Activity and multi-agent UI

Show optional actor colours as overlay only, pulsing for known in-progress MCP writes, pending commit state, acceptance/rejection and dependencies. Individual or session acceptance and controlled rebase are human actions (§8); all client changes are reasoned, reviewable and recoverable. When assistant edits directly outside KINEVIUM, filesystem watcher reflects saved state and no invented individual MCP event. Agents run on isolated domains only after explicit simulation authorisation; this does not protect hardware by itself. Enforced agent policy and approval gates are required.

## 12. App and core protocol and data boundaries

Local WebSocket random loopback port and authenticated handshake; process supervising via Electron main/preload. Schema version + capabilities negotiated; reject incompatible operations with helpful errors, upgrade path. IDs are explicit and scoped; commands include `cmd_id`, target/revision as appropriate, version/preconditions. SNAPSHOT followed by monotonically sequenced deltas; on gap/disconnect request fresh snapshot (no guessed state). Per-client subscriptions for data views and bounded backpressure / priority: approvals/errors/graph ahead of large samples. Separate diff stream and message payload references; no unrestricted large JSON broadcast. Replay marks frames read-only and carries recorded time/context. All paths relative to approved workspace; validate on core, never trust UI or connected AI alone.

**Initial local contract (D70).** Start with protocol `1.0` and model schema `1`. Version each independently of this document and the application release. Authenticate before exposing workspace data. Negotiate the common capabilities, reject unsupported major or schema versions, and allow degraded read-only operation only for a documented compatible subset. No downgrade may skip authentication or policy checks.

| App state | What the user can do |
|---|---|
| Offline | Work with available local or recorded data without a live ROS connection. Show which data is available. |
| Connected | Apply a complete authenticated snapshot, then accept matching deltas. Only enable commands allowed by policy and negotiated capabilities. |
| Disconnected / resynchronising | Mark the last view stale, disable live actions and request a replacement snapshot. Keep unsaved local edits separate. |

Assign a fresh `stream_id` after reconnection, resynchronisation or a change of subscription scope. The snapshot sequence equals `model.sequence`. Apply each delta atomically only if its stream matches, `prev_seq` equals the last applied sequence and `seq = prev_seq + 1`. Ignore old streams and duplicates. On a gap or invalid patch, freeze the live view and resynchronise. Reconcile interrupted commands by operation ID against the journal. Never automatically repeat a mutation.

**Core → app**

| Message type | Payload sketch |
|---|---|
| `hello` | `{protocol_version, supported_capabilities, schema_version, workspace_ids, contexts, mode, permissions}` |
| `snapshot` | `{stream_id, seq, model}` (scope/filter/pagination as needed) |
| `delta` | `{stream_id, seq, prev_seq, t, ops}` (JSON Patch style or typed equivalent) |
| `activity` | `{operation_id, change, status, scope}` |
| `log` | `{time, source, severity, stream, line, scope}` |
| `build_log`, `test_result` | `{operation_id, package_id, revision_id, ..., status}` |
| `msg_sample` | `{context_id, topic_id, interface_id, t, sample_ref, preview, truncated, measurement_info}` |
| `approval_request`, `approval_status` | `{approval_id, target_id, operation_id, action, actor, exact_details, status, expires_at}` |
| `ack` | `{cmd_id, operation_id?, status, reason?}` |
| `timeline` | `{session_id, start, end, now, clock, markers, gaps}` |
| `record_status` | `{session_id, profile, bytes, remaining, drops, target, status}` |
| `access_request`, `access_status` | `{request_id, actor, resource_scope, operation, state, expiry}`; filtered, no excluded contents |
| `target_operation_status` | `{target_id, operation_id, resource_scope, status, lease_state}`; target-side receipt, authorised observer only |
| `agent_status` | `{target_id, authenticated, certificate_state, supported_versions, negotiated_version, capabilities, compatible_mode}`; no secrets |
| `transfer_status` | `{transfer_id, target_id, bytes_verified, manifest_hash, status, error?}` |

**App → core**

| Message type | Payload sketch |
|---|---|
| `select_scope`, `request_snapshot` | `{cmd_id, workspace_ids, revision_ids, target_ids, contexts, filters}` |
| `open_topic`, `close_topic` | `{cmd_id, topic_id, context_id, mode}` |
| `save_file`, `save_summary` | `{cmd_id, file/source_id, expected_hash, content, note?}`; validates trust and scoped write, atomically saves, emits optional pre-filled commit offer when Git available; never commits silently |
| `confirm_commit`, `dismiss_commit_offer` | `{cmd_id, offer_id, repo_id, expected_revision, expected_file_hashes, edited_message?}`; explicit separate human confirmation/dismissal; no hidden automatic Git commit policy |
| `request_file_access`, `grant_file_access`, `deny_file_access`, `revoke_file_access` | `{cmd_id, request/grant_id, actor, exact_resources, read/write, duration, reason}`; grant/deny/revoke only user-authorised trusted UI, never self-granted by AI |
| `set_workspace_trust`, `set_exclusions` | `{cmd_id, workspace_id, selected_trust_or_policy, expected_policy_version}`; user-confirmed local policy, not project code |
| `transfer_start`, `transfer_resume`, `transfer_cancel` | `{cmd_id, transfer_id?, authorised_target, manifest_ref, approved_destination}`; resume verified partial state only |
| `open_in_editor` | `{cmd_id, file_id, line}` |
| `associate`, `disassociate` | `{cmd_id, runtime_id, source_id?, decision, evidence_note?}` |
| `save_layout`, `export_graph`, `compare` | `{cmd_id, view/scope, ...}` |
| `accept_change`, `accept_session`, `revert`, `plan_rebase` | `{cmd_id, repo_id, change_ids/session_id, expected_revision, ...}` |
| `approve`, `deny`, `revoke` | `{cmd_id, approval_id, exact_operation_hash}` |
| `set_param`, `publish`, `call_service`, `send_action` | `{cmd_id, target_id, scoped_resource_id, expected/preconditions, value, reason, ...}` |
| `build`, `test`, `launch`, `stop` | `{cmd_id, target_id, source/revision, args, reason}` |
| `unlock_editing`, `lock_editing` | `{cmd_id, target_id, granted_scope}` |
| `record_start`, `record_stop`, `import_session`, `export_session` | `{cmd_id, profile/scope, session_id?, limits/options}` |
| `replay_control` | `{cmd_id, session_id, action, t?, speed?}` |
| `request_ai_task` | `{cmd_id, request_kind: 'summary' or supported kind, source_id, revision_id}` |

MCP tool outputs use same concepts but an independent authenticated/scoped API, not raw app commands. Distinguish top-level message discriminator from task kind to avoid nested `type` collisions. Every operation returns status and durable ID; payload schema generated/validated across backend/UI; guard unknown enum/version gracefully. Persist and record appropriate deltas and events (not secrets); snapshots and diffs reproduce graph view, not hidden software state.

## 13. Health checks catalogue

Check functions operate on scoped canonical model and return `Issue` objects with stable condition ID, subjects, evidence/time, severity, confidence, plain title, explanation and suggested fix. No unexplained red edges. Avoid warnings while discovery/build starts, use hysteresis and suppress acknowledged/inapplicable known warnings; do not permanently hide new instances of previously resolved issues. Plug-ins via `kinevium.checks`, pure testable checks; users can configure expected rates/TF tolerances/specific allow-lists.

| Code | Default severity | Meaning / how to investigate |
|---|---|---|
| `DECLARED_NOT_LIVE` | Warning | Confident declared endpoint absent in expected running instance after remaps and grace; check remaps/conditional code, build revision |
| `LIVE_NOT_DECLARED` | Info / warning | Runtime endpoint not statically accounted for; may be dynamic/external/unsupported, show evidence |
| `UNRESOLVED_ASSOCIATION` | Info | Source/runtime relationship uncertain; review candidates or use launch/agent provenance |
| `SOURCE_UNAVAILABLE` | Info | External/runtime-only node; inspect independently, optionally locate source |
| `BUILD_FAILED` | Error | Actual build failure; open original log/error |
| `BUILD_STALE` | Warning | Current code differs from known successfully built revision |
| `NODE_CRASHED` | Error | Verified unexpected process exit, not mere discovery loss |
| `NODE_DISCOVERY_LOST` | Warning | Observation disappeared; may be stop, network, crash or domain change |
| `MISSING_NODE` | Error / warning | Verified expected launch record/node absent after grace; confidence depends on launch evidence |
| `LIFECYCLE_NOT_ACTIVE` | Info / warning | Inactive lifecycle where expected active, otherwise normal managed state |
| `SUMMARY_STALE` | Info | Optional semantic summary no longer matches source hash; structural summary already refreshed |
| `QOS_INCOMPATIBLE` | Error / warning | Specific incompatible offered/requested policies, show endpoint pair |
| `TYPE_MISMATCH` | Error | Actual conflicting known type variants on scoped topic; keep both variants and endpoints distinct |
| `TYPE_UNRESOLVED` | Info / warning | Missing interface type support/definition; inspector displays fallback |
| `NO_PUBLISHER` | Warning | Subscriber without visible publisher after grace, scope-aware |
| `NO_SUBSCRIBER` | Info | Visible publisher with no subscriber; often normal |
| `DUPLICATE_NODE_NAME` | Warning | Multiple same-FQN observations; report candidates/unknown attribution, separate runtime IDs when evidence supports; ask whether same source |
| `TF_ORPHAN` | Warning | Frame not connected as expected; multiple intentional trees allowed/configurable |
| `TF_MULTIPLE_PARENTS` | Error / warning | Contradictory parent evidence; scope/time aware |
| `TF_STALE` | Warning | Expected moving frame exceeds configured age threshold (suggest initial 1 s only when appropriate); static transforms excluded |
| `RATE_LOW` | Warning | Sustained measured receive rate below configured tolerance after warm-up (§7.3) |
| `NO_DATA` | Warning | Configured, active compatible sampling timeout reached; do not conflate with unmeasured |
| `RATE_UNAVAILABLE` | Info | Sampling disabled, unavailable, stale or unreliable; not low rate |
| `PARAM_DRIFT` | Info | Actual parameter differs from known effective YAML; inspect/export |
| `NO_ORIGIN` | Info | No tracked launch/process provenance, common for external nodes |
| `TEST_FAILED` | Error | Verified selected package test result failed, link logs |
| `BRANCH_CONFLICT` | Warning | Pending Git file/merge conflict or likely overlap; show exact evidence |
| `DEPENDENCY_RISK` | Warning | Changed known interface/dependency may affect selected merge/build; not guaranteed semantic conflict |
| `RECORDING_GAP` | Warning | Missing/dropped/corrupt session interval or unavailable data source |
| `OPERATION_INCOMPLETE` | Warning | Journal has interrupted/unconfirmed operation; verify state, no unsafe automatic retry |
| `TARGET_UNAUTHORISED` | Info / warning | Requested operation denied/pending on target; inspection may still work |
| `WORKSPACE_UNTRUSTED` | Info | Execution/repository mutation disabled until explicit trust and operation consent established |
| `ACCESS_DENIED` | Info / warning | Resource excluded or not granted to client; report safe reason without leaking contents |
| `WORKSPACE_BUSY` | Info / warning | Conflicting workspace/repo/build operation active; coordinate or inspect read-only |
| `TARGET_BUSY` | Info / warning | Target-side conflicting mutation underway or uncertain outcome awaiting reconciliation |
| `AGENT_INCOMPATIBLE` | Warning | Negotiated version/capability cannot provide requested function; compatible read-only mode or refuse |
| `CERTIFICATE_INVALID` | Warning / error | Identity, expiry or revocation issue; block connection/mutation and require explicit recovery |
| `TRANSFER_INCOMPLETE` | Warning | Transfer interrupted/unverified; resume only validated manifest/chunks |

Checks tested against synthetic hand-built models and real examples with deliberate faults. Scope by context and revision; no cross-domain false mismatch or duplicate warning simply because nodes are on separate environments. `TYPE_MISMATCH` uses all endpoint types, not flattened UI label. `NO_DATA` and `RATE_LOW` require positively known sampling context, not an opened node alone. `test_failed` reflects actual result at exact revision if known.

## 14. Performance and minimum system requirements

All numeric requirements below are **engineering targets**, not verified performance or compatibility claims. Phase 0 establishes reproducible reference configurations and benchmark harness, and Phase 8 validates before advertising minimum requirements.

### 14.1 Desktop

| Component | Proposed minimum target | Recommended reference |
|---|---|---|
| CPU | 4-core x86-64 or ARM64 | ≥ 8-core x86-64/ARM64 |
| RAM | 4 GB (KINEVIUM + small workspace; other robotics software additional) | ≥ 16 GB for ordinary development |
| Storage | 2 GB free excluding ROS, project/build and recordings; validate runtime/wheelhouse actual size | SSD, ≥ 20 GB free for ordinary sessions; more for bulk data |
| Graphics | Integrated GPU / compatible renderer; CPU fallback best effort | Integrated or dedicated GPU with working Linux graphics driver |
| Resolution | 1280×720 usability target | 1920×1080 or higher |
| Reference OS | Ubuntu 22.04 + ROS 2 Humble / Python 3.10 | Ubuntu 24.04 + ROS 2 Jazzy / Python 3.12 |
| Linux variants | Other distributions (including Arch derivatives) best-effort; require supported ROS installation | Reference Ubuntu distributions for validated support |

### 14.2 Remote agent

Minimal headless ROS package on x86-64/ARM64 (including suitable Jetson/Raspberry Pi/industrial computers), no GPU requirement for basic monitoring, proposed 1–2 available CPU cores and <150 MB incremental memory during basic observation, excluding ROS and recording/decoding buffers. High-bandwidth recording, multiple domains, image decoding and local ROS processes consume additional resources; measure before setting limits. Agent core dependencies should be minimal, source-buildable, ideally standard ROS APIs for passive work plus reviewed libraries for authenticated transport. Test constrained reference board and x86 Linux host.

### 14.3 Targets and budgets

| Metric | Proposed objective |
|---|---:|
| Responsive system size | 500 runtime/source nodes (typical graph projection), ~2,000 visible connections |
| Graph observation/update visible | ≤ 2 s in reference local setup |
| Navigation | Up to 60 FPS on reference hardware |
| Incremental new node relayout | < 300 ms reference graph, existing pinned layout preserved |
| Graph state seeking | < 1 s on indexed reference-session benchmark |
| Basic desktop/core RAM | < 750 MB incremental estimator, validate realistic Electron/ROS use |
| Agent incremental memory | < 150 MB passive reference observation |
| File re-analysis | Changed files and affected dependency caches only |
| Topic preview | Bounded sample/window/bytes; 5 Hz ordinary, 1 Hz heavy preview proposed |

Use synthetic 500-node / 2,000-edge fixture, real mixed workspace, representative bag, several ROS domains and high-data simulation. Measure CPU, RAM, interface responsiveness, update/diff latency, layout duration, coverage, recovery, recorder throughput and drops. Define reproducible environment, warm-up, sample size, median and percentile thresholds; separate unit schema tests from performance tests. Avoid flaky 60 FPS gating on arbitrary CI virtual GPUs: run reproducible reference performance job or compare against established baseline; CI detects meaningful regressions, docs distinguish validated from targets. `RATE_LOW` comparison with `ros2 topic hz` under identical QoS/observation conditions is a validation target (within ~5% for steady reference stream, not general guarantee). Full recording throughput measured separately; no blanket guarantee that 500 nodes each stream video.

Optimisations: incremental JSON/model diffs; per-file-hash parser cache; graph grouping/detail at zoom thresholds; ELK worker; lazy parameter/metadata calls bounded concurrency; asynchronous sampling/recording; remote aggregate stats; bounded logs/message views; persistent index and keyframes. Low-resource mode disables motion effects, reduces background inspection/label detail, limits automatic sampling and can pause background enrichments without losing graph status. Expose actual observed resource pressure and degraded coverage instead of silently reporting missing data as a fault.

## 15. Repository, packaging and contributor experience

### 15.1 Proposed source layout

Identifiers follow the adopted name; see §18 for the remaining formal checks.

```text
kinevium-workbench/                 # repo on the author's personal GitHub; no ROS trademark in product identifier
├── app/
│   ├── electron/                   # safe main/preload, core supervision, integration settings
│   ├── src/views/                  # Graph, Workspace, Dependencies, Inspector, TF, Diagnostics, History, Recording, Targets
│   ├── src/graph/                  # Cytoscape, ELK worker, layouts, feedback routing, exports
│   ├── src/lib/protocol.ts         # schema-generated types
│   ├── src/i18n/en.json
│   └── src/styles/
├── core/
│   ├── kinevium_core/                 # ament_python: model, scan, adapters, runtime, records, auth/policy, checks, Git, optional MCP
│   └── kinevium_agent/                # remote authenticated agent (mTLS WebSocket), launch/observe/sample/record
├── examples/
│   ├── mixed_robot_ws/             # generic mobile-robot example, Python + C++, multi-repo optional fixture
│   └── gazebo_robot_ws/            # generic simulation, no project-specific robot
├── tests/
│   ├── corpus/                     # licensed rclpy/rclcpp fixture and expected AST/edges
│   ├── verification/               # identity, permissions, Git conflict/recovery and schema cases
│   └── benchmark/                  # 500-node graph, sessions, heavy-stream/clock fixtures
├── docs/                           # design, user/agent/setup, security, adapter guide, protocol, compatibility and benchmarks
├── LICENSE                         # MIT — Copyright (c) 2026 Luca Bonetti and Davide Martinelli
├── CONTRIBUTING.md                 # DCO, dev/CI, adapter guide, reporting
├── SECURITY.md                     # reporting channel, supported versions and threat boundaries
└── .github/workflows/ci.yml
```

Host on Luca Bonetti's personal GitHub initially, transferable to organisation later if desired. MIT licence chosen by project owner; include complete standard MIT licence text in repository, copyright and third-party dependency notices as applicable. Maintain DCO sign-off for KINEVIUM contributions (`git commit -s`, DCO CI/App where feasible), issue/PR templates, code of conduct, contributor and security reporting docs. DCO is a provenance/contribution convention, not a condition imposed on unrelated user repositories. Do not copy third-party ROS example code without checking its licence/attribution. Source and public releases open; no proprietary feature gates or required service accounts. Do not imply MIT grants trademark rights or third-party dependency licences; document notices and compatible redistribution separately.

### 15.2 Development and packaging

Reference ROS installations: Ubuntu 22.04/Humble (Python 3.10) and Ubuntu 24.04/Jazzy (Python 3.12), both x86-64 and ARM64 targeted. Python floor 3.10; compatibility module for rclpy/launch/bag/interface differences (avoid scattering distro checks); strict schema tests both versions.

**Ubuntu library API validation (decided).** The agent depends on Ubuntu's own `python3-websockets` and `python3-cryptography`, and their versions differ between 22.04 and 24.04 (the `websockets` API in particular changed between major versions). All use goes through `kinevium_agent/compat/`, which exposes only the small surface the agent needs (TLS server/client with client-certificate verification, send/receive, close; key generation, certificate creation, fingerprinting). A Phase 0 validation suite runs that surface against the exact apt versions on both reference releases and both architectures; the agent checks versions at startup and refuses to run with an untested major version, with a clear message. Other ROS distributions and OSes after 1.0; best effort other Linux distributions with known ROS env/compatible graphics. App is distro-independent except supervising correct core processes. A single desktop may supervise separate collector environments; do not mix Python ABI or incompatible sourced overlays within one process.

**Developer setup for a trusted KINEVIUM checkout.** Follow the repository’s `CONTRIBUTING.md`. Use the matching ROS setup, colcon, uv, Node 22 and the pnpm version pinned in `app/package.json`. Run the following from the repository root with the reference ROS environment sourced. The root uv environment provides development tools. Use the ROS system Python for colcon. Keep the agent deployment apt-only.

```bash
uv sync --group dev --locked
colcon build --base-paths core --symlink-install
source install/setup.bash
cd app
pnpm install --frozen-lockfile
pnpm check
pnpm build
pnpm dev
```

This sequence describes the developer workflow. It does not authorise building a workspace opened in the app. The Phase 0 handshake remains a deliverable.

**Packaged application.** Offline first-run resolves installed ROS path (`/opt/ros/humble`, `/opt/ros/jazzy` or selected path), starts distro-specific system-Python venv with access to installed rclpy, installs bundled wheels from offline wheelhouse using no-index, and starts core. No automatic download of missing dependencies; report missing ROS/type support, offer docs. Handle ABI/OS and venv upgrade/migration, detect no ROS for static non-ROS workspace view rather than crashing. AppImage portability depends on compatible OS/ROS installation; do not claim every distro guaranteed.

| Artifact | Distribution |
|---|---|
| Desktop AppImage | GitHub Releases x86-64/ARM64, Electron + core + offline wheelhouses for supported Python/architectures, with `SHA256SUMS` |
| ROS packages | `kinevium_core` and `kinevium_agent` from source first; evaluate bloom/ROS build farm after stable. No custom ROS message package; authenticated structured agent↔core transport |
| Adapter plug-ins | Document package naming/entry points, optional PyPI publication after name checks |
| Docs | GitHub Pages or static docs, user guide, security, adapter/MCP guides, version matrix |
| Recordings | Standard rosbag2 formats and portable versioned KINEVIUM directory/bundle; no cloud dependency |

Check for update optionally at startup; one release metadata request, no intentional identifiers or usage stats, settings disable, notification only; user chooses update/install. Do not describe update request as literally anonymous beyond no account/telemetry (network sees normal request metadata). Publish a `SHA256SUMS` file with every release (verify with `sha256sum -c SHA256SUMS`) and link it from the release notes, versioned schema and protocol compatibility tests. Avoid auto-installing executable updates or plug-ins.

### 15.3 Editor integration

Open external editor at file and line using validated argv template, never shell interpolation; auto-detect with manual override (terminal arguments handled safely). Include VS Code / VSCodium / Cursor, JetBrains CLion/PyCharm, any user-configured `$EDITOR` such as Vim/Neovim through user terminal. If unavailable, open file path or copy safe location. No required external AI extension. In-app Monaco quick edits only, source association line markers and readonly lock while known MCP write/session operation is in progress; human external edits can still happen, detect conflict not assume lock enforces OS writes. Warn before overwriting stale hash, offer diff/merge/discard.

### 15.4 CI and quality gates

**Planned CI and release coverage.** Run the unit and integration suites for both ROS distributions. Build and test the core, run the adapter corpus, check types and lint, and build the app. Add AppImage builds for x86-64 and ARM64, architecture-specific wheels and an ARM64 field test. Use reproducible pinned deps; test clean installation on representative OS including offline wheelhouse. Protocol version migration and mixed-version safe fallback, sandbox/read-only and denied mounts, credential/path exclusion, path traversal and symlink escape, file-consent/revocation, auth/replay/expired approval and certificate rotation/re-pairing, workspace and target concurrent conflicting operations, container execution policy, resumable transfer integrity, recovery failures, repository/worktree dirty state, graphs with duplicate names/multiple types/multiple contexts, static launch no-execution regression, recording loss/clock/migration and imports. Run dedicated reference hardware performance metrics rather than claiming arbitrary CI framebuffer FPS. Include issue/security report process, dependency updates and licence review. Phase 0 defines a documented threat model, security review of authentication/pairing and sandbox policy, trust/exclusion/consent enforcement, static analysis, dependency vulnerability and licence scans, secret scanning, dependency inventory/SBOM, and negative tests of basic policy gates; rerun continuously and self-review before remote operational enablement and public release. Findings must have owners, severity and remediation/explicit residual-risk decision. **What "security review" means here (decided):** a documented self-review by the two developers against the threat model, automated scans in CI, and a **public call for review** before 1.0. The docs describe exactly that and never use the word "audited" unless an external review has actually taken place.

### 15.5 Team, workflow and tooling (decided)

**Team.** Luca Bonetti (repository owner) and Davide Martinelli (@DottorBooom, collaborator with write access). Work is split **per task** from a shared board; neither owns a fixed area. Natural fit for Phase 0: Davide on Python/C++ ROS work (fixtures, compat checks, `rosbags`/Zenoh/MCAP verification, pairing prototype), Luca on the app shell, the app↔core handshake and the schema → TypeScript pipeline.

**Reference hardware to validate**

| Combination | Machine |
|---|---|
| Humble / Ubuntu 22.04 / x86-64 | Native Ubuntu 22.04 |
| Jazzy / Ubuntu 24.04 / x86-64 | Native Ubuntu 24.04 |
| Humble / Ubuntu 22.04 / ARM64 | Jetson with **JetPack 6** (Ubuntu 22.04). JetPack 5 (Ubuntu 20.04) is not supported |
| Jazzy / Ubuntu 24.04 / ARM64 | Raspberry Pi 4/5 with Ubuntu 24.04 |
| Other Linux (best effort) | One developer's other distro, ROS via Docker or source |

The repository CI configuration targets all four core combinations. The app check and build target Ubuntu 24.04 x86-64. Record actual workflow results separately. Validate pairing, sandbox behaviour and performance on real machines. AppImage delivery on both architectures is a later release requirement.

**Git workflow for contributors.** This governs the KINEVIUM repository. Users accepting changes in their own workspaces follow §8.
- Protect `main`. Require a PR and green `ci-ok`, `DCO`, `Validate PR title` and `security-ok` checks. Allow self-merge after checks pass. Ask the other maintainer to review security-sensitive changes. Prohibit force pushes and deletion.
- **Squash merge only**; the PR title becomes the commit message and must follow **Conventional Commits** (`feat:`, `fix:`, `docs:`, `ci:`, `refactor:`, `test:`, `chore:`, `security:`), checked by a workflow.
- Sign off every commit (`git commit -s`). Verify enforcement by the DCO GitHub App.
- Verify the ruleset, Dependabot, secret scanning with push protection and CodeQL in repository settings. Record any unavailable features and the equivalent checks used in CI.

**Tracking.** GitHub Issues + one **Projects** board (Todo / In progress / Review / Done); milestones **Phase 0 … Phase 8**; labels `app`, `core`, `agent`, `security`, `ci`, `docs`, `compat`, `good first issue`.

**Tooling.**

| Area | Choice |
|---|---|
| Python (core, agent dev) | **uv** for environments and locking; ruff (`target-version = "py310"`), mypy |
| JS package manager | **pnpm** |
| App framework | **Svelte 5 + Vite**, no SvelteKit; Electron main/preload in plain modules |
| Packaging | **electron-builder** (AppImage, x64 + arm64) |
| Tests | **pytest + launch_testing** for core and agent; app checked with `svelte-check` + `tsc --noEmit` in CI (Vitest/Playwright may be added later) |
| Commits | **Conventional Commits** in PR titles, DCO sign-off |
| Docs | **MkDocs Material** (Mermaid enabled), published to GitHub Pages |

**Before making the repository public**, complete and record the name check in §18.1.

**Phase 0 issue register.** The 13 linked issues were open at review on 21 December 2026. The setup and CI descriptions above refer to [repository revision `d15e893`](https://github.com/lucabonne/kinevium-workbench/tree/d15e89337447aaa9c66606d256edcd23c3d2f1c8). Link each result to the tested commit, environment and evidence. A task listing alone does not establish a pass.

| Issue | Scope | Labels | Evidence for review |
|---|---|---|---|
| [#3](https://github.com/lucabonne/kinevium-workbench/issues/3) | App ↔ core handshake: Electron starts the core, authenticated local WebSocket, "connected" state | app, core | Show a valid connection, rejected token, disconnect, sequence gap and fresh snapshot. |
| [#4](https://github.com/lucabonne/kinevium-workbench/issues/4) | `SystemModel` in Pydantic → JSON Schema → generated `protocol.ts` | core, app | Generate types twice with identical output. Fail CI on drift. Round-trip two revisions of one source. |
| [#6](https://github.com/lucabonne/kinevium-workbench/issues/6) | Hardened Git wrapper + malicious-repository regression fixture | core, security | Prove the fixture opens without executing repository code or writing to it. |
| [#7](https://github.com/lucabonne/kinevium-workbench/issues/7) | Workspace trust states + exclusion policy schema | core, security | Show that a clone starts untrusted and revoked grants no longer expose excluded files or derived data. |
| [#9](https://github.com/lucabonne/kinevium-workbench/issues/9) | Threat model document | security, docs | Map each trust boundary to an owner, control and negative test. |
| [#10](https://github.com/lucabonne/kinevium-workbench/issues/10) | `bwrap` sandbox prototype + isolation tests on 22.04 and 24.04 | security | Demonstrate permitted reads and denied file and network access. Verify refusal when isolation is unavailable. |
| [#11](https://github.com/lucabonne/kinevium-workbench/issues/11) | SSH-style pairing prototype (`kinevium-agent pair`) + negative tests | agent, security | Demonstrate successful pairing and the failures in §17.2 without disclosing secrets. |
| [#13](https://github.com/lucabonne/kinevium-workbench/issues/13) | Compat module for `python3-websockets` / `python3-cryptography` | agent, compat | Record apt versions and API smoke tests for all four combinations. |
| [#14](https://github.com/lucabonne/kinevium-workbench/issues/14) | Verify `rosbags`: licence, coverage, correctness | core, compat | Compare supported decoded samples against generated ROS types. Record licence and exclusions. |
| [#15](https://github.com/lucabonne/kinevium-workbench/issues/15) | MCAP plugin on Humble; Zenoh bridge / `rmw_zenoh` availability matrix | compat | Record a short bag and read it back. Report each Zenoh option separately per platform. |
| [#16](https://github.com/lucabonne/kinevium-workbench/issues/16) | `mixed_robot_ws` fixture with all deliberate faults | core | Provide reproducible expected observations for each intentional fault, including identical node names across domains. |
| [#17](https://github.com/lucabonne/kinevium-workbench/issues/17) | `safeStorage` credential store + leak checks | app, security | Exercise keyring, locked, unavailable and basic_text states. Check logs, Git and exports for test secrets. |
| [#18](https://github.com/lucabonne/kinevium-workbench/issues/18) | CI: secret scanning, dependency/licence scan, SBOM | ci, security | Attach scan results and a software bill of materials to the tested revision. Assign owners to findings. |

## 16. Visual identity and design system

Working visual identity: serious engineering and system connectivity rather than robot-head, gears or AI logo. The knot motif was chosen for the former name; for **KINEVIUM** (from *kinema*, motion, with *-ium*, a place where things are kept: a place where moving systems take shape) explore a geometric **linkage/joint** mark (connected links that read as both a graph and a mechanism, potentially a subtle K), visually distinct, scalable to 16×16, monochrome variant and vector master. Avoid the official ROS nine-dot mark or imitation of existing software. Custom original wordmark `KINEVIUM`. Palette is proposed visual default, not tested accessibility proof; verify contrast in actual component states across themes.

| Token / role | Hex |
|---|---|
| Dark base graphite | `#111821` |
| Slate panels | `#1C2633` |
| Steel border | `#374557` |
| Cyan accent | `#39A8E0` |
| Primary dark-theme text | `#F1F5F9` |
| Normal operation green | `#39B980` |
| Warning amber | `#E9A23B` |
| Error red | `#E35D60` |
| Optional AI/branch violet | `#9478E8` |

Light theme uses light neutral surfaces and dark readable text; derive accessible corresponding accent and status shades. Cyan for selection/nav and emphasis, not blanket decoration. State represented through text/shape/line style besides colour. Text: Inter (UI), JetBrains Mono (code/identifiers), geometric sans-serif original wordmark; audit font licence/redistribution and use local assets to preserve offline. Density appropriate for technical software: collapsible panels, scalable icons, no needless branding overlays, readable node labels, consistent spacing. The design is original; inspiration from standard engineering block diagrams is functional, not a clone of another product's interface.

Name line: **KINEVIUM — Open-source robotics workspace for ROS 2.**  
Tagline: *See your robots take shape.*

## 17. Development plan, acceptance gates and decision log

### 17.1 Revised roadmap — core first, optional AI later

**No timeline.** Phases define order and dependencies only. Two developers work on the project and can parallelise within and across phases (for example one on the app/graph, the other on core/collectors), as long as each phase's acceptance criteria are met before work that depends on it is called done. Sequence is based on dependency and risk; each phase must leave a usable human workflow. Performance and scope are validated, not promised. No ASTREO dependency; use generic fixtures and unrelated public/volunteer projects for tests.

| Phase | Scope / rationale |
|---|---|
| 0 — Foundations, security gates & risk prototypes | Repo MIT/DCO, app/core handshake, schema, CI/distro matrix, fixtures, identity/launch/bag prototypes; **threat model, workspace trust + hardened Git, sandbox file grants/exclusions, pairing prototype**; Ubuntu library API validation; verify `rosbags`, candidate Zenoh combinations, MCAP and `bwrap` isolation |
| 1 — Core graph & inspector | Live graph, scoped IDs, navigation, grouping, layout & cycles, search, topic panel, unknown types, reference benchmark |
| 2 — Workspace, code, dependencies, Git | Scan multi-repo/non-Git, Python+C++, build/test, dependency graph, static launch outline, manual/structural summaries, quick edits, history/layout, durable intent before writes, coordinated workspace locks and trust/consent/sensitive-data policy |
| 3 — Runtime diagnostics | QoS/services/actions/params/TF/lifecycle/components/logs, bounded sampling and RATE_LOW, typed variants, custom interface inspector, check engine |
| 4 — Targets & authorisation | Multi-domain processes, native/Docker/remote execution environments (**container prototype moved here from Phase 0**), **target-side operation lease prototype and implementation**, authenticated agent, lifecycle/rotation/re-pairing, version negotiation, concurrent observer/mutation manager, host/launch provenance, authorised sandbox, explicit hardware policy |
| 5 — Recording, replay, history & recovery | Complete journal recovery and checkpoints, MCAP + imported rosbag, storage and exclusion profiles, remote record, **resumable checksum-verified transfer (protocol prototype moved here from Phase 0)**, comparison, exports, safe read-only replay |
| 6 — Optional MCP & multi-agent | Authenticated consent-based sandbox access/read, scoped writes/worktrees, approvals, individual/session accept, dependencies/conflict/rebase, optional summaries, interoperable clients |
| 7 — UX completion & examples | Explain/Demo, accessibility, light/dark, documentation and visual identity, generic Gazebo example, user testing |
| 8 — Release validation | Offline packaging/ARM64, security self-review + public call for review, performance benchmarks, namespace/name clearance, independent projects, docs and public 1.0 |

```mermaid
flowchart TD
  P0["0 Foundations and risk prototypes"] --> P1["1 Runtime graph and inspector"]
  P1 --> P2["2 Workspace and dependencies"]
  P2 --> P3["3 Diagnostics and data inspector"]
  P3 --> P4["4 Targets and authorisation"]
  P4 --> P5["5 Recording, history, recovery"]
  P5 --> P6["6 Optional MCP and multi-agent"]
  P6 --> P7["7 UX and examples"]
  P7 --> P8["8 Release validation / 1.0"]
```

### 17.2 Acceptance criteria per phase

**Phase 0:** app provides core-connected state, offline and disconnected statuses, MIT licence; CI builds/tests both distros and target architectures; basic mixed-workspace fixture with Python publisher/subscriber + C++ driver/component/lifecycle, nested Python/XML/YAML launch and parameter file. Include deliberate faults (wrong QoS/type, remap mismatch, process exit/missing node, orphan TF, duplicate names, multi-domain same FQN). Prototype key ambiguity cases and MCAP availability on both distros (Humble with `ros-humble-rosbag2-storage-mcap`); verify `rosbags` licence/coverage/correctness against generated type support; evaluate `zenoh-bridge-ros2dds` and `rmw_zenoh` availability per Humble/Jazzy architecture and document unsupported combinations; validate the `python3-websockets`/`python3-cryptography` compat surface on both Ubuntu releases and architectures; confirm `bwrap` isolation and user namespaces on both Ubuntu releases with only explicitly approved mounts (never whole host root); reference benchmark definitions and reviewed security policy from start. See mandatory Phase 0 security checklist below.

**Phase 0 security readiness checklist (mandatory before relying on privileged operations):**

- [ ] Document trust boundaries/threat model: untrusted workspace and code, filesystem grants, remote identities/transport and protocol, agent/MCP access, container privileges, recordings/transfers, other operators, physical safety limits.
- [ ] Prototype the decided SSH-style pairing (`kinevium-agent pair`, full fingerprint + QR, ≥128-bit one-time token, interactive-only output), 1-year certificates with renewal, revocation and re-pairing; negative tests for wrong fingerprint, wrong/reused token, revoked/expired credential, replay, unauthenticated client and changed target; confirm no secret reaches journald or files.
- [ ] Prototype deny-by-default sandbox grants on reference environments: manual file selection and explicit user consent, no implicit AI access, no full-host root mount, no access to ungranted files or credentials; document the tested isolation boundaries and fail closed without an unsandboxed fallback. Test traversal, symlink/path changes, inherited descriptor/environment leakage and forbidden network.
- [ ] Implement initial workspace trust and exclusion policy schema, per-operation permission checks, actor/target identity and approval binding; opening an untrusted repository performs no project execution or unreviewed Git hooks/filters. Implement the hardened Git wrapper and its malicious-repository regression test. Prototype process-safe workspace locking. (Target-side lease invariants move to Phase 4.)
- [ ] Define version/capability negotiation and mixed-version read-only safe fallback. (Transfer manifest/checksum protocol and interrupted-transfer recovery move to Phase 5.)
- [ ] Verify `safeStorage` and D71. Test explicit consent, permissions and migration for fallback files. Run the pre-commit and workspace credential-leak checks.
- [ ] Set up dependency locks, secret detection, source/dependency vulnerability and licence scanning, dependency inventory/SBOM, Electron isolation/IPC review, secure defaults, `SECURITY.md`, report process and test fixtures. Record review findings and remediation criteria; high-risk unmitigated defects in relevant security boundaries block privileged operations. Repeat deeper review at implementation milestones and before release.

**Phase 0 exit review**

All checks above are pending until supported by evidence. For each issue in §15.5, attach a reproducible test or report with the commit, OS, ROS distribution, CPU architecture, dependency versions, command or steps, expected and actual results, reviewer and date. For a failed or blocked check, record the affected capability, responsible maintainer and linked follow-up. Use synthetic data and test credentials in shared evidence.

| Outcome | Decision |
|---|---|
| Required foundation passes | Close Phase 0 once the local demonstration, schema generation, fixture, four core CI combinations, app check and build, MIT licence, benchmark definitions and mandatory security prototypes have evidence. Review all 13 issue outcomes together. |
| Required behaviour fails or lacks evidence | Keep the relevant issue and Phase 0 open. Work on independent read-only features may proceed. Block any operation whose security boundary failed. |
| Optional capability unavailable | Record the affected combinations and prove safe degradation. Keep unsupported Zenoh options disabled pending Phase 4. If pure-Python decoding is unverified, use verified installed type support or show definitions and raw data with an unresolved status. |
| Platform prerequisite missing | A missing sandbox must prevent evaluation. A missing MCAP plugin must produce an installation diagnostic. Prove these failure paths and the working paths on the reference systems. A diagnostic alone cannot establish required 1.0 support. |

**Regression scenarios for D67–D72**

1. Open a workspace through two aliases, then clone it. The aliases share a writer lock. The clone has no inherited grants or recovery operations.
2. Load two revisions with one source ID and a running node of unknown build provenance. Both versions survive a snapshot round trip. Neither is silently assigned to the runtime.
3. Present a remote hardware target inside a container. Verify that changing the connection, target or environment invalidates a pending approval. Use a test double with no physical actuation.
4. Inject a duplicate, a gap and a delayed delta from an old stream. Check recovery against a clean snapshot and confirm that no mutation runs twice.
5. Lock or remove the keyring. Verify that existing credentials remain protected and the app never writes a fallback file without consent.
6. Mark a dependency available on only one architecture. Confirm that the compatibility matrix and UI make no support claim for the other architecture.

Full target leases, container operation and field validation belong to Phase 4. Resumable transfer and recovery belong to Phase 5. Retain the release checks in §18 even after Phase 0 passes.

**Phase 1:** runtime graph agrees with supported `ros2 node/topic/service/action` observations for mixed fixture, without conflating duplicate names/contexts; click every element, display typed variants, node detail and ambiguous evidence. Layout stable when inserting nodes, feedback loop visible, user can pin/collapse/save; synthetic ~500 node / 2,000-edge fixture meets measured targets or documents limitations and prioritised fixes. Works without Git or AI.

**Phase 2:** demonstrate durable intent, writer locking and interrupted-write reconciliation before enabling mutations (§19, P2-01). Detect files/packages in one and multi-repo/non-Git workspaces, distinguish uncommitted/committed/revision state, build and test explicitly, show proper declared→built→running independent layers and stale build, manual summary and automatically refreshed structural facts; C++/Python corpus and dependency edges pass; static Python analysis never imports/evaluates launch automatically, XML/YAML including cross-format includes; navigable project and external-editor integration. Concurrent windows/processes observe consistently; overlapping writes/builds/Git operations cannot conflict silently; trust and separate index/record/export/AI exclusion policies are enforced and tested.

**Phase 3:** deliberate fixture faults surface with scoped explanations, warnings only when evidence/expectations valid; QoS, multiple type variants, parameters/drift, TF, lifecycle/components and `/rosout` searchable. Custom schema resolved via local/install/workspace/agent paths as applicable, unresolved fallback accurate; compare receive rates on known steady reference topic; no low-rate warnings when sampler inactive/unavailable. No AI needed.

**Phase 4:** agent inside a Docker container paired and operated as a target; optional per-container Docker CLI path shows the root-equivalent warning and is unavailable to AI; target-side lease prototype → implementation; mTLS WebSocket agent authentication with SSH-style pairing (explicit verified certificate identity, robust secret/rate limits, expiry/revocation/rotation and recovery/re-pairing) checked in a documented self-review with negative tests including impersonation; candidate Zenoh bridge and end-to-end combinations evaluated under simulated packet loss only where available, with compatibility matrix and unsupported combinations recorded; native/container/remote execution environment tested; multiple observers and conflicting target mutations managed by authoritative agent; compatible mixed-version read-only fallback or refusal demonstrated; two or more independent target/domain collector contexts, same FQN separated, accurate launch/remote correlation when evidence available; remote read-only default, authenticated pairing/operations, simulation opt-in, audit and target approvals bound to exact operation. Tests verify revoked/expired/replayed/mismatched authorization and denial when target unknown. Start/stop on simulation verified; physical mutation approval flow tested with safe test harness, never unsafe real deployment. Agent-side limited data stats, include-chain coverage with unresolved conditions. Static analysis works if evaluation denied.

**Phase 5:** transfer manifest/checksum protocol designed and implemented here; user records System/Selected/Full/Flight recorder/Custom on example; import existing MCAP/SQLite bag without hallucinating absent project metadata, replay read-only graph/keyframes and messages, logs/params/diagnostics and timestamp uncertainty, compare two versions or recorded states, export SVG/PNG/PDF. Verify disk limits, segmented write/drop markers, remote local recording and configurable exclusions; interrupt and resume authenticated transfers, verify manifest/checksums and reject altered or out-of-scope paths. Kill process deliberately during safe simulation/build/edit/recording, recover commits/journal without auto-running unconfirmed operation; completed events persist immediately and ten-minute checkpoint works. Validate indexed seeking benchmark.

**Phase 6:** optional authenticated Claude Code, Claude Desktop and Codex interoperability documented; disable all AI and core remains functional. Two independently isolated worktrees on generic mixed pipeline, separate simulation domains and overlays; review/accept individual commits, accept whole session without duplication, conflict/dependency check and controlled rebase, recover orphan worktree, deny out-of-scope read/write, manual file add, explicit access-consent flow, one-approval session-worktree grant with exclusions still enforced inside it, revocation and protected path/derived-data tests; hardware approval request visible in app and client. No automatic merge/push, never allow tokenless access. Optional summary queue and manual/automatic factual fallback, actor attribution.

**Phase 7:** complete Explain and Demo, accessible keyboard and non-colour state, low-resource mode, light/dark and i18n architecture, generic gazebo simulation integrated via relevant distro-compatible setup; novice can locate/describe intentional QoS fault within ~5 min as a usability test. Test without AI. Branding provisional until clearance; good onboarding for independent user project.

**Phase 8:** user installs from offline-capable AppImage, confirms supported ROS environment on x86-64 and ARM64, runs examples and at least two unrelated real ROS projects without developer assistance; optional rover field test not prerequisite or focus. Verify runtime/model/recording accuracy, measured benchmarks/resource requirements, current supported distros/RMW and limitations, agent security guide, current MCP auth commands, adapter guide, licence/third-party notices, security reporting and name clearance. Public 1.0 only after the release checklist in §25, final documented security self-review, public call for review, testing and safety/security limitations documented; no public claim of compatibility, security or name clearance unless verified. No mandatory AI account/model, telemetry or network connectivity for core workflow.

### 17.3 Decision log

| ID | Settled decision |
|---|---|
| D01 | Product independent, any ROS 2 project, human-first; future rover use only external validation |
| D02 | Linux Electron + Svelte/TypeScript desktop, Python rclpy core, optional Python agent; split UI/core, no Windows/macOS/ROS 1 for 1.0 |
| D03 | Jazzy and Humble, x86-64 + ARM64, Python 3.10 floor; validated Ubuntu, other distros best effort |
| D04 | Cytoscape + ELK layered graph, feedback loops, typed edges, multiple lenses; explicit node IDs, manual pin/group, stable saved layout and exports |
| D05 | Runtime language-independent; tree-sitter Python and C++ first-class, other adapters via entry points; no third adapter required for 1.0 |
| D06 | Python/XML/YAML launch; non-executing analysis default, controlled explicit evaluation optional |
| D07 | Inspection regardless of Git; multiple repos; Git required for managed AI commits and Git revision history; no auto-push |
| D08 | Source, runtime, target/domain, endpoint and revision separate; ambiguous same-name observations preserved and user-confirmed association |
| D09 | Distinct collector context/process per independent domain/environment; no automatic cross-domain control |
| D10 | Unified dependency graph for non-node files/launch/interfaces/URDF/Xacro/config/build; external/unresolved source visible with question mark, not fabricated |
| D11 | Topic type variants kept internally, one common visual topic with conflict list; universal custom message inspector fallback, actual decoded/definition/raw capability |
| D12 | Human and external-editor workflows complete; detect saved external changes without fabricated MCP identity/reason; uncommitted separate status until commit |
| D13 | Automatic structural summary refresh following each operation; manual summary editing; optional AI semantic summary separate with stale tracking |
| D14 | Optional authenticated MCP; app itself is not AI; model-independent; any capable client; three reference clients tested |
| D15 | AI-managed writes reasoned per logical transaction and repo, isolated branch/worktree, commit history, configurable permissions |
| D16 | Accept individual changes and whole sessions; clean session merge commit; partial integration deduplicated; dependency/conflict detection, controlled rebase and revert |
| D17 | Human-authorised operation policies and simulation execution opt-in. Hardware available to human and AI only within policy; exact action-specific AI hardware approval required |
| D18 | Remote read-only by default; authenticated agent and explicitly authorised remote operations, independent target verification |
| D19 | Persistent operation journal, immediate completed-event logging; ten-minute recovery checkpoints and disconnect work preservation, no auto-accept/push/re-run uncertain hardware |
| D20 | Runtime monitor modes automatic (budgeted), on demand, continuous; expected-rate thresholds, receive measurement source/confidence, QoS-aware, no unmeasured→zero conflation |
| D21 | All accessible recording categories supported; System/Selected/Full/Flight/Custom profiles, native rosbag2/MCAP, indexed session metadata with storage/retention limits; bag import and read-only replay |
| D22 | Compare branches/commits and recorded states; graph diagram SVG/PNG/PDF export; logs including /rosout, severity and scope |
| D23 | Light/dark, accessibility, English/i18n-ready, one workspace per window, optional AI integrations panel not core navigation |
| D24 | No telemetry; optional release notification only; core completely local-first; Git portability cross-machine separate from authenticated live remote connection |
| D25 | AppImage x86-64/ARM64, offline wheels/venv (ROS installed separately), source ROS agent, no forced update |
| D26 | MIT licence, personal GitHub initially, DCO for KINEVIUM contributions, public security/contribution docs |
| D27 | Generic mixed example plus Gazebo, independent real projects for validation; 500-node targets and proposed resource budgets validated before claims |
| D28 | Name **KINEVIUM — Open-source robotics workspace for ROS 2.**; repo `kinevium-workbench`; graphite/cyan, new linkage mark; no implied ROS endorsement |
| D29 | Agent transport: **mTLS over WebSocket**, explicit certificate verification rather than unchecked TOFU, robust standard authentication and secret generation, rate limiting, expiry/revocation/rotation/re-pairing; Phase 0 review, no custom unverified crypto |
| D30 | Agent dependencies: ROS 2 + apt `python3-cryptography` and `python3-websockets`; no pip on robots |
| D31 | **No `kinevium_msgs` package**: all agent↔core data uses the authenticated channel; nothing needs to be visible on the ROS graph |
| D32 | Custom-message decoding adds pure-Python **`rosbags`** CDR decoding from definitions, subject to Phase 0 verification |
| D33 | Opt-in launch evaluation in **`bwrap` deny-by-default sandbox**: only manually added or consented files/paths and minimal runtime dependencies, restricted process/network/devices, no entire host root mount; refused if isolation cannot be validated |
| D34 | In-app Save **offers a commit** with a pre-filled message, one click; never commits silently |
| D35 | DDS LAN baseline; candidate Zenoh bridge and `rmw_zenoh` for lossy links, compatibility/recommendation conditional on distro/platform validation |
| D36 | Recording in **MCAP** on both distros; Humble requires `ros-humble-rosbag2-storage-mcap`, shown to the user, never auto-installed |
| D37 | Release integrity via published **`SHA256SUMS`** |
| D38 | **Integrated terminal pane** in 1.0, user-initiated, not reachable by AI clients or agents |
| D39 | **No AI API key**: any MCP-capable client, paid or free, cloud or local model; KINEVIUM never calls a model |
| D40 | Certificate lifecycle: expiry, renewal/rotation, explicit re-pair after reinstall or lost trust, revocation terminates sessions/invalidates pending approvals |
| D41 | Multiple concurrent authorised target observers; target-side coordinated conflicting mutation leases, no UI-only lock or implicit operator takeover |
| D42 | Multi-window/process read-only workspace inspection plus coordinated interprocess exclusive conflicting write/build/Git/migration operations and recovery |
| D43 | Configurable native Linux, Docker container and remote-agent execution environments (passive observation independent); explicit container/path capabilities and no blanket Docker socket grant |
| D44 | User-defined separate indexing, recording, export and optional AI exclusion policies for sensitive files, topics, params, logs, history and derived data |
| D45 | Resumable authenticated file/recording transfer, verified manifest/chunks/checksums, bounded partial storage and explicit destination |
| D46 | Agent version/capability negotiation; compatible read-only subset or refusal, fail closed for incompatible mutations |
| D47 | Workspace trust levels (untrusted, trusted, trusted with integrations); opening repositories never runs project code, hooks, scripts, tests/builds or plug-ins automatically |
| D48 | AI sandbox access requires manual selection or explicit human consent for exact file/resource scopes; separation of read/write/execute/target grants, revocation and no self-grant |
| D49 | Phase 0 explicit security features, threat model, authentication and sandbox review, secret/dependency/licence scans, negative tests and review gates; repeat at implementation/release |
| D50 | In-app Save and explicit commit confirmation distinct protocol commands, no silent commit flag; no separate ROS message package anywhere in repo/packaging scope |
| D51 | **Pairing: SSH-style** full SHA-256 fingerprint (hex + QR) confirmed by the user, plus a ≥128-bit one-time token sent only inside the verified channel; no PAKE, no short code |
| D52 | Pairing only via interactive **`kinevium-agent pair`**; secrets go to that terminal only, never journald, files or service logs |
| D53 | Containers: **agent inside the container** is the reference (no Docker socket); optional per-container Docker CLI path with root-equivalent warning, never for AI; Docker `--network host` reference, Podman best effort |
| D54 | AI writes: one approval grants **the session's own worktree(s)** for named repos; exclusions still apply; everything else per-request |
| D55 | Terminal in untrusted workspace sources only `/opt/ros/<distro>`; trusted sources the workspace overlay too |
| D56 | "Security review" = documented self-review + automated scans + public call for review; never "audited" without an external review |
| D57 | Certificates valid **1 year**, renewed over the authenticated channel from 30 days before expiry |
| D58 | Desktop credentials in **Electron `safeStorage`** with a system keyring, 0600 fallback with warning and consent (D71); never in project, `.kinevium/`, recordings, exports or Git |
| D59 | **Hardened read-only Git wrapper on every untrusted repository** (hooks, fsmonitor, external diff/textconv, filters, pager, credential helpers disabled; blobs via `cat-file`); sole Git entry point |
| D60 | Agent's Ubuntu libraries accessed only through a validated **compat module**; untested major versions refused at startup |
| D61 | **No timeline**; phases define order only; two developers may parallelise. Lease prototype moved to Phase 4, transfer protocol and container prototype out of Phase 0 |
| D62 | Team: Luca Bonetti (owner) and Davide Martinelli; MIT copyright "Luca Bonetti and Davide Martinelli"; work split per task |
| D63 | Git: protected `main`, PR + passing CI/DCO, self-merge allowed, squash-only with Conventional Commit PR titles |
| D64 | Tooling: uv, pnpm, Svelte 5 + Vite (no SvelteKit), electron-builder, pytest + launch_testing, MkDocs Material |
| D65 | Tracking on GitHub Issues + Projects; one milestone per phase |
| D66 | Verify all four reference combinations on real hardware (22.04/24.04 x86-64, Jetson JetPack 6, Raspberry Pi with 24.04) and in core CI |

#### Recommended implementation defaults added in v0.12

| ID | Remaining question | Recommended answer |
|---|---|---|
| D67 | Does trust follow a copied workspace? | Share portable metadata only. Bind trust, recovery and writer coordination to local checkout and resource identities (§6). |
| D68 | How do two branches retain different versions of the same node? | Group by stable SourceId, index by SourceVersionId and leave uncertain runtime provenance unresolved (§6). |
| D69 | Which rules apply to a remote hardware target? | Track connection, environment and execution context independently. Enforce all applicable restrictions. Ambiguity permits inspection only (§9). |
| D70 | How should the first protocol recover from a disconnect? | Begin at protocol 1.0 and schema 1. Replace stale state from a fresh stream snapshot and reconcile interrupted commands (§12). |
| D71 | What if secure storage is unavailable or locked? | Prefer session-only use. Require informed opt-in for the warned 0600 file when a keyring is unavailable. Never silently downgrade (§9). |
| D72 | What qualifies as supported? | Record evidence for each OS, ROS, architecture and feature combination. Report untested, blocked and unsupported cases separately (§17.2 and §18.2). |

## 18. Name, release checks and remaining validation

### 18.1 Name

**KINEVIUM — Open-source robotics workspace for ROS 2.** Adopted in v0.8, replacing the working name NODUS (dropped because several existing software products use "Nodus", one of them asserting trademark rights).

| Identifier | Value |
|---|---|
| Product / wordmark | `KINEVIUM` |
| Name line | KINEVIUM — Open-source robotics workspace for ROS 2. |
| Tagline | *See your robots take shape.* |
| Repository | [`lucabonne/kinevium-workbench`](https://github.com/lucabonne/kinevium-workbench) |
| Desktop application ID | `io.github.lucabonne.kinevium` |
| ROS packages | `kinevium_core`, `kinevium_agent` |
| Python plug-in entry points | `kinevium.adapters`, `kinevium.checks` |
| MCP server ID | `kinevium` |
| Workspace metadata | `.kinevium/`, optional `kinevium.yaml` |
| Session export bundle | `.kinevium-session` |

The v0.11 review recorded a preliminary web search on 21 December 2026. It found no obvious exact-name conflict. This revision carries that historical note forward. Formal trademark and namespace checks remain pending. Use “for ROS 2” descriptively and keep the KINEVIUM wordmark independent.

**Before first public visibility — pending.** Private work can proceed. Before making the repository, documentation or binaries public, search [TMview](https://www.tmdn.org/tmview/) for KINEVIUM, KINEVIA, KINEVIO and KINEVIUM ROBOTICS, including similar spellings, in the EU and Italy for classes 9 and 42. Record the date, search scope, result links, potentially conflicting marks, reviewer and decision here. Resolve material conflicts before publication.

**Before the 1.0 release — pending.**
- Repeat the name search, include intended distribution markets and obtain qualified advice before any registration.
- Verify availability of the package names actually being published, ROS Index identifiers, desktop ID, domain and relevant handles. The existing repository slug and configured desktop ID establish the project’s current identifiers only.
- Optionally ask Open Robotics (info@openrobotics.org) to confirm the "for ROS 2" wording under its current trademark rules.
- Record results with dates and links in this section.

### 18.2 Validation still required

D01–D66 record the accepted design. D67–D72 supply recommended defaults for implementation. No further product decision is needed to begin private Phase 0 work. Use this register to track evidence as it becomes available.

| Item | Where |
|---|---|
| `rosbags` licence, `.msg`/`.idl` coverage and decoding correctness vs generated type support | Phase 0 |
| Candidate `zenoh-bridge-ros2dds` and `rmw_zenoh` availability, behaviour and network/bridge identity per distro/platform; publish only validated support | Phase 0, Phase 4 |
| MCAP plugin on Humble; MCAP writer compression and replay on both distros | Phase 0, Phase 5 |
| `bwrap` availability and deny-by-default granted-file isolation, confidentiality, process/network/device/credential restrictions on reference environments | Phase 0, Phase 4 |
| Authentication, explicit certificate verification, robust secrets/rate limiting, expiry, renewal, revocation/re-pairing and security threat model; fail-closed and audit-log tests | Phase 0 prototype/review, Phases 4 and 8 validation |
| Workspace trust, exclusions, manual file grants/AI consent, revocation, interprocess lock and container scope | Phase 0 design/prototype, Phases 2/4/6 tests |
| Agent protocol version negotiation and compatibility fallback | Phase 0 design, Phase 4 validation |
| Target-side concurrent operation manager (leases) | Phase 4 prototype and validation |
| Container execution (agent-in-container, optional Docker CLI path, host networking) | Phase 4 |
| `python3-websockets` / `python3-cryptography` compat surface on both Ubuntu releases | Phase 0 |
| Hardened Git wrapper and malicious-repository regression test | Phase 0, continuous |
| Resumable authenticated recording/file transfer and verified integrity | Phase 5 protocol, implementation and tests |
| Security self-review evidence, secret/dependency/licence scans, sandbox negative tests, public call for review and security report procedure | Phase 0 baseline, continuous, Phase 8 release review |
| Correlation scoring on both distros/RMWs; UI usability prototyping | Phases 1–4 |
| Recording schema migration and throughput; reference hardware benchmarks | Phases 5, 8 |
| Icon and wordmark for KINEVIUM | Phase 7 |
| Name and namespace checks (§18.1) | TMview before first public visibility, repeat review and check publication identifiers before 1.0 |

Numeric defaults may be tuned from test results; record any change and its reason in the next revision.

### 18.3 Reference material

- ROS 2 docs, Humble and Jazzy: https://docs.ros.org/en/humble/ and https://docs.ros.org/en/jazzy/
- ROS 2 rosbag2 (storage, splitting, compression and compatibility): https://github.com/ros2/rosbag2
- MCAP ROS 2 interoperability: https://mcap.dev/guides/getting-started/ros-2
- ROS 2 runtime type descriptions: https://docs.ros.org/en/jazzy/Releases/Release-Jazzy-Jalisco.html
- ROS 2 DDS security / SROS2 design: https://design.ros2.org/articles/ros2_dds_security.html
- Bubblewrap sandbox policy and limitations: https://github.com/containers/bubblewrap
- NIST authentication guidance: https://pages.nist.gov/800-63-4/sp800-63b/authenticators/
- `rmw_zenoh` candidate distribution compatibility: https://github.com/ros2/rmw_zenoh
- MCP protocol: https://modelcontextprotocol.io/
- Open Robotics trademark rules: https://www.ros.org/imgs/TrademarkRulesAndGuidelines2022.pdf
- EUIPO availability information: https://www.euipo.europa.eu/en/help-centre/tm/faq-search-availability
- MIT licence reference: https://opensource.org/license/mit
- [Electron safeStorage and Linux backends](https://www.electronjs.org/docs/latest/api/safe-storage)
- [uv locking and syncing](https://docs.astral.sh/uv/concepts/projects/sync/)
- [pnpm install and frozen lockfiles](https://pnpm.io/cli/install)

## 19. Engineering work breakdown

Each row is a unit of work that can be split into linked issues. IDs such as `P2-01` belong to this specification. Only numbered links in Phase 0 identify existing GitHub issues. Claim a task on the shared board, link the PR, attach the stated evidence and use §23 to close it. Both maintainers can work across components. There are no calendar deadlines.

**How to read dependencies.** The prerequisite column lists the direct inputs for that task. Earlier phase gates still apply for milestone acceptance. Prototypes may start against fixtures before those gates close. Do not enable a dependent capability until the real provider and policy checks pass. An E-number points to the scenario in §22. Run the steps applicable to each task when its inputs are available. Close the complete scenario at its last scheduled phase. For E26, use staging until the public verification step in P8-06.

**First parallel work.** One maintainer can draft the threat model while the other defines the schema. Either can prepare the fixture and repository checks. Connect the local app after the wire types and credential policy are available. Review the first demonstration together.

### 19.1 Phase 0 — Foundations

An offline graph survives disconnection and rejects an unauthorised client.

| Task · component | Requires | Deliverable | Acceptance evidence | Test |
| --- | --- | --- | --- | --- |
| P0-01 · POL | — | [#9](https://github.com/lucabonne/kinevium-workbench/issues/9) Map the trust boundaries | Assign each threat a control, failure test and owner, including loss of connectivity during a privileged action. | E01 |
| P0-02 · MOD | — | [#4](https://github.com/lucabonne/kinevium-workbench/issues/4) Generate the model and wire types | Two revisions survive a round trip, generated TypeScript is deterministic and CI detects schema drift. | E02 |
| P0-03 · QA | — | [#16](https://github.com/lucabonne/kinevium-workbench/issues/16) Build mixed_robot_ws | A seed and launch manifest reproduce the Python, C++, nested launch and deliberate faults in §17.2 with expected observations. | E03 |
| P0-04 · DEV | — | Establish the repository baseline | Record MIT authorship, locked builds, DCO, PR checks and phase milestones. Verify the rules with a throwaway PR in a test repository. | E01 |
| P0-05 · POL | P0-01, P0-02 | [#7](https://github.com/lucabonne/kinevium-workbench/issues/7) Implement trust and exclusions | Alias paths share locks. A copied workspace starts untrusted. Denied canaries vanish from derived output after revocation. | E04 |
| P0-06 · SRC | P0-05 | [#6](https://github.com/lucabonne/kinevium-workbench/issues/6) Restrict Git reads | The untrusted fixture opens without executing a hook, helper or filter, contacting a remote or changing the tree. | E04 |
| P0-07 · POL | P0-05 | [#10](https://github.com/lucabonne/kinevium-workbench/issues/10) Prototype file grants in bwrap | On each Ubuntu release allow the selected input only. Reject changed paths and deny evaluation when isolation fails. | E05 |
| P0-08 · NET | P0-01 | [#13](https://github.com/lucabonne/kinevium-workbench/issues/13) Isolate Ubuntu library differences | Record the installed apt APIs on all four combinations. An unsupported major version stops the agent before it accepts clients. | E06 |
| P0-09 · NET | P0-08, P0-05 | [#11](https://github.com/lucabonne/kinevium-workbench/issues/11) Prototype interactive pairing | Demonstrate expiry, renewal, throttling, revocation and rejection of changed identity. Capture only redacted results. | E06 |
| P0-10 · DATA | P0-03 | [#14](https://github.com/lucabonne/kinevium-workbench/issues/14) Qualify rosbags | Compare decoded values against generated types for the fixture corpus. Record licence and the fallback for every exception. | E07 |
| P0-11 · DATA | P0-03 | [#15](https://github.com/lucabonne/kinevium-workbench/issues/15) Probe storage and network options | Round-trip an MCAP sample. Record missing-plugin behaviour and separate availability results for both Zenoh candidates. | E07 |
| P0-12 · APP | P0-01 | [#17](https://github.com/lucabonne/kinevium-workbench/issues/17) Protect desktop secrets | Exercise locked and missing keyrings, memory-only use, consent, permissions and migration without leaking the test secret. | E04 |
| P0-13 · APP | P0-02, P0-12 | [#3](https://github.com/lucabonne/kinevium-workbench/issues/3) Connect the app and core | Reject bad credentials before data disclosure. Recover from a lost delta and a restart without retrying commands. | E02 |
| P0-14 · DEV | P0-01, P0-04 | [#18](https://github.com/lucabonne/kinevium-workbench/issues/18) Automate evidence collection | Produce scans and an SBOM tied to the commit. Record the four core jobs and the app build result separately. | E01 |
| P0-15 · QA | P0-03, P0-11, P0-13, P0-14 | Freeze benchmark inputs and run the first demo | Record seed, reference host, graph size, bag, ROS environment, repetitions and metric definitions. Show offline, connected and stale states. | E03 |

### 19.2 Phase 1 — Graph and inspector

A user can trace live data through a feedback loop and inspect ambiguous observations.

| Task · component | Requires | Deliverable | Acceptance evidence | Test |
| --- | --- | --- | --- | --- |
| P1-01 · OBS | P0-02, P0-03, P0-13 | Collect the live graph | Dedicated contexts emit scoped endpoint observations and deltas. A stopped collector leaves its peers live. | E08 |
| P1-02 · MOD | P1-01 | Correlate node instances | Repeated names retain evidence and candidates. Confirming a common source preserves distinct lifetimes and an unknown build. | E08 |
| P1-03 · VIEW | P1-02 | Render nodes and typed edges | Cytoscape and ELK display feedback arcs, direction, one topic label and every conflicting type in the inspector. | E09 |
| P1-04 · APP | P1-03 | Connect navigation and selection | Overview, Graph, search and inspector share the same selection. Back and forward restore scope, zoom and focus. | E09 |
| P1-05 · VIEW | P1-03, P1-04 | Persist and measure layout | Pin, group, collapse, reopen and insert a node. Compare positions, layout latency and memory against §14 on the seeded graph. | E09 |
| P1-06 · DIAG | P1-02, P1-04 | Expose endpoint evidence | Selecting a node or edge shows context, endpoints and type availability. Missing source or schema is explained without a false match. | E08 |

### 19.3 Phase 2 — Workspace and development

A user can explain why edited source differs from the running build.

| Task · component | Requires | Deliverable | Acceptance evidence | Test |
| --- | --- | --- | --- | --- |
| P2-01 · HIST | P0-05, P0-13 | Protect the first mutation | Before enabling Save, build or Git writes, persist intent, obtain the resource lock and reconcile an interrupted local operation on restart. | E10 |
| P2-02 · SRC | P0-06, P1-02 | Index workspaces and track files | Discover multiple roots with and without Git. Rename one file and show that only affected indexes and dependencies change. | E11 |
| P2-03 · SRC | P2-02 | Implement Python and C++ adapters | Match declared endpoints, component registration and configuration links against a checked corpus. Keep dynamic expressions unresolved. | E11 |
| P2-04 · SRC | P2-03 | Follow launch and dependency edges | Traverse Python, XML and YAML includes, remaps, interface files, URDF and Xacro references. A cycle terminates without executing the launch file. | E05, E11 |
| P2-05 · OPS | P2-01, P2-03 | Implement Save, editor changes and summaries | Save without committing, then commit explicitly. Detect an external edit, refresh facts and flag stale prose without replacing manual text. | E10 |
| P2-06 · OPS | P2-01, P2-04, P2-05 | Run authorised builds and tests | Link a successful build, a failed test and a later edit to their revisions. Keep the currently running binary separate. | E11 |
| P2-07 · APP | P2-01, P2-02 | Expose the human terminal | Only the user opens a terminal. Inspect the base ROS environment in an untrusted tree and the authorised overlay in a trusted tree. | E10 |
| P2-08 · HIST | P2-02, P2-05 | Compare Git states across repositories | Show committed and dirty changes separately, keep per-repository history and refuse an overlapping writer without losing the diff. | E10 |

### 19.4 Phase 3 — Diagnostics

A user can follow evidence from a warning to a repair and verify the result.

| Task · component | Requires | Deliverable | Acceptance evidence | Test |
| --- | --- | --- | --- | --- |
| P3-01 · DIAG | P1-06, P2-04 | Implement the check engine | Feed paired faulty and healthy models into each applicable §13 rule. Confirm scoped evidence, severity, suppression and clearing on repair. | E12 |
| P3-02 · OBS | P1-01, P3-01 | Bound live sampling | Switch between automatic, on-demand and continuous modes. Report location and sample quality. Stop heavy subscriptions when their budget ends. | E13 |
| P3-03 · DIAG | P3-02 | Classify rate and availability | Test warm-up, sustained shortfall, recovery, timeout and unavailable sampling separately using a controlled clock. | E13 |
| P3-04 · DIAG | P0-10, P1-06, P2-03 | Resolve custom interfaces | Exercise installed types, source definitions and qualified decoders. Expose unresolved metadata and bounded raw preview when decoding fails. | E07, E12 |
| P3-05 · DIAG | P3-01, P3-02 | Inspect ROS relationships | Link QoS pairs, services, actions, TF parents, parameters, lifecycle, components and logs to the selected context. Show drift and competing evidence. | E12 |
| P3-06 · VIEW | P3-03, P3-04, P3-05, P2-06 | Connect diagnostics to repair | Open a fault, locate its source, change the fixture, rebuild and observe the correct fault clear. Report discovery loss separately from confirmed process exit. | E12 |

### 19.5 Phase 4 — Targets and permissions

Two observers can monitor an authorised target while conflicting actions are safely coordinated.

| Task · component | Requires | Deliverable | Acceptance evidence | Test |
| --- | --- | --- | --- | --- |
| P4-01 · NET | P0-09, P1-01, P2-01 | Implement the authenticated agent | Negotiate supported capabilities over mTLS. Demonstrate read-only observation, rotation and refusal on incompatible or revoked identity. | E06, E14 |
| P4-02 · POL | P4-01, P0-05 | Bind permissions to targets | Identify connection, environment and execution context independently. A changed operation or target cancels the previous approval. | E15 |
| P4-03 · OPS | P4-02, P2-01 | Coordinate target operations | Two observers remain connected while a single conflicting mutation can run. Loss of its acknowledgement triggers reconciliation. | E15 |
| P4-04 · NET | P4-01, P4-02 | Run an agent in a container | Demonstrate the container path without a Docker socket. Verify scoped mounts and refusal of AI access to host Docker controls. | E14 |
| P4-05 · OPS | P0-07, P2-04, P4-02 | Control launch evaluation | Ask for exact additional inputs and revalidate them at use. Denial or missing isolation returns the static outline with unresolved fields. | E05 |
| P4-06 · OBS | P4-01, P1-02, P3-04 | Validate independent remote domains | Compare two same-name graphs and remote type lookup. Measure DDS on LAN and qualify available Zenoh paths independently under controlled loss. | E14 |
| P4-07 · OPS | P4-03, P4-04, P4-05, P4-06 | Exercise the complete approval path | Start and stop the permitted simulation. Reject stale, altered, repeated and wrong-target requests against a hardware test double. | E15 |

### 19.6 Phase 5 — Recording and recovery

A user can record, interrupt, recover, compare and export a session.

| Task · component | Requires | Deliverable | Acceptance evidence | Test |
| --- | --- | --- | --- | --- |
| P5-01 · DATA | P0-11, P2-01, P3-02, P4-02 | Record a local session | Create a versioned manifest, MCAP segments, graph keyframes, clocks and indexes. Prove the five profiles enforce exclusions. | E16 |
| P5-02 · DATA | P5-01 | Enforce quotas and backpressure | Force a split, slow the writer, reach the reserve and roll the flight recorder. Report gaps and retain completed sessions. | E16 |
| P5-03 · HIST | P5-01, P5-02 | Import and replay | Seek within a native session and imported MCAP and SQLite bags. Mark absent provenance and damaged intervals. Never publish during replay. | E17 |
| P5-04 · DATA | P4-01, P5-02, P4-03 | Record remotely and resume transfer | Disconnect at a chunk boundary, verify the manifest and resume verified data. Reject a changed destination or corrupt chunk before finalisation. | E18 |
| P5-05 · HIST | P2-08, P5-03 | Compare and export | Compare two commits and two recordings. Render SVG, PNG and PDF with the selected scope, legible labels and no excluded data. | E17 |
| P5-06 · HIST | P2-01, P4-07, P5-03, P5-04 | Complete recovery and checkpoints | Interrupt an edit, test, recording, simulated operation and transfer. Restore eligible ten-minute checkpoints and preserve unknown outcomes for review. | E19 |
| P5-07 · HIST | P5-03, P5-06 | Exercise schema migration | Upgrade a copy, interrupt the migration, recover the original and refuse unsafe writes to a newer schema under §24. | E20 |

### 19.7 Phase 6 — Optional AI clients

An authorised client can propose changes while a human retains control of integration and execution.

| Task · component | Requires | Deliverable | Acceptance evidence | Test |
| --- | --- | --- | --- | --- |
| P6-01 · MCP | P0-05, P0-13, P4-02, P5-06 | Authenticate optional clients | Start with integrations disabled. Grant one read capability to an authenticated client. Confirm another client inherits nothing. | E21 |
| P6-02 · MCP | P6-01, P2-02 | Enforce resource grants | Approve a file or session worktree, deny excluded derivatives, revoke access during streaming and verify terminal isolation. | E21 |
| P6-03 · OPS | P6-02, P2-06, P2-08 | Isolate concurrent AI work | Run two sessions on different worktrees, domains and build outputs. Record reasons, actors and repository-specific commits. | E22 |
| P6-04 · OPS | P6-03 | Review and integrate changes | Detect a dependency and a conflict, abort and retry a controlled rebase, accept one commit then the remainder once, test revert and verify no push. | E22 |
| P6-05 · MCP | P6-02, P4-07 | Mediate execution requests | Require simulation opt-in and one exact human approval per AI hardware operation. Verify a client cannot approve itself or change the approved arguments. | E15, E21 |
| P6-06 · MCP | P6-04, P6-05, P2-05 | Validate interoperability and fallback | Exercise the three reference clients, orphan recovery and optional summary flow. Disable integrations and repeat the human workflow offline. | E21, E22 |

### 19.8 Phase 7 — Usability and examples

An unfamiliar user can diagnose the example without assistance or AI.

| Task · component | Requires | Deliverable | Acceptance evidence | Test |
| --- | --- | --- | --- | --- |
| P7-01 · APP | P1-04, P3-06, P5-05 | Complete all views and modes | Walk every §3 view, including History, Targets and Settings. Preserve context across navigation. Explain and Demo work without an AI account. | E23 |
| P7-02 · APP | P7-01 | Finish accessible visual identity | Test the linkage mark, keyboard traversal, focus, contrast, status shapes, both themes, low-resource mode and English string catalogue. | E23 |
| P7-03 · QA | P7-01, P4-07 | Ship the tutorials | Run the mixed example and the matching Gazebo example with no project-specific assumptions. Log where an unfamiliar user needs help. | E23 |
| P7-04 · QA | P7-02, P7-03, P6-06, P5-07 | Run the feature-complete rehearsal | Time the novice QoS exercise. Run the entire human workflow without AI and inspect the resulting portable session on a second machine. | E23, E24 |

### 19.9 Phase 8 — Release validation

A new user can install the published application, verify its checksum against the project release record and complete the workflow.

| Task · component | Requires | Deliverable | Acceptance evidence | Test |
| --- | --- | --- | --- | --- |
| P8-01 · DEV | P7-04, P0-14 | Package both architectures | Produce offline AppImages, wheel inventories, source packages, checksums and install instructions. Check optional update behaviour with networking disabled. | E25 |
| P8-02 · QA | P8-01, P4-06, P5-07 | Qualify reference installations | Run clean install, upgrade, recovery and benchmark suites on each reference pair and architecture. Attach measured limits and capability rows. | E20, E25 |
| P8-03 · DEV | P7-02, P8-01 | Review the publication package | Check name evidence before first visibility. Review notices, reporting instructions, user and developer guides, security boundaries and the public review invitation. | E26 |
| P8-04 · QA | P8-01, P8-03 | Validate the public beta | Collect review results and two independent project reports. Reproduce failures and retest fixes against the candidate. | E24, E26 |
| P8-05 · DEV | P8-02, P8-04 | Qualify the release candidate | Freeze the commit, regenerate the manifest and review the exact candidate evidence, compatibility statement, blockers and rollback rehearsal. | E25, E26 |
| P8-06 · DEV | P8-05 | Stage and publish v1.0.0 | Complete the pre-publication decision in §25, verify stable assets, then check public downloads and retain the release record. | E26 |


## 20. Component dependency matrix

These components group responsibilities within the application described in §4. They do not require separate services. Read each row from the consumer to its direct providers. A dash indicates a starting point. The supplied contracts describe the normal result and the behaviour when a dependency fails.

| Component | Direct providers | Responsibility | Contract and failure behaviour |
| --- | --- | --- | --- |
| MOD | — | Core model and wire contract · §§6, 12 | Own entity keys, revision links, schema and atomic snapshot validation. Reject invalid deltas and request a replacement. |
| POL | MOD | Trust and permissions · §§5, 9 | Resolve local identity, exclusions, grants and revocation. An unknown scope denies access. Keep secrets out of the model. |
| DEV | — | Build and distribution · §15 | Lock tools and build reproducible inputs. Preserve manifests, CI results and release digests. Never publish an unverified asset. |
| QA | DEV | Fixtures and verification · §§14, 17 | Supply seeded graphs, negative cases, clocks and expected results. Mark missing evidence as untested. |
| APP | MOD, POL | Desktop and local transport · §§3, 12 | Own Electron lifecycle, keyring, IPC, subscriptions and navigation. Show stale state after a failed connection. |
| SRC | MOD, POL | Workspace readers · §§5, 6 | Emit declarations, files and dependency evidence through static adapters and restricted Git. Unsupported inputs remain unresolved. |
| OBS | MOD, POL | ROS observers · §7 | Emit graph, endpoint and sample observations per context. Expose data loss and sampling limits. |
| HIST | MOD, POL | Journal and version store · §§8, 24 | Store intent, receipts, hashes, checkpoints and migrations. If durable intent fails, block the write. |
| NET | MOD, POL | Target agent and transport · §9 | Provide peer identity, negotiated capabilities, target-side leases and receipts. On identity loss end the session. |
| OPS | POL, HIST, SRC | Operations · §§8, 9 | Coordinate edits, builds, Git changes and approved execution. Remote operations additionally require NET. Block conflicts before dispatch. |
| DIAG | MOD, OBS | Inspector and rules · §§7, 13 | Evaluate scoped evidence. Use declarations when available. Suppress unsupported conclusions and show measurement limits. |
| VIEW | APP, MOD | Interactive graph · §§3, 6 | Render the current projection and selection independently of source availability. Accept offline snapshots without collectors. |
| DATA | MOD, POL, HIST | Recording and transfer · §10 | Ingest scoped observations, store segments and verify manifests. Replay uses a separate read-only context. Transfers also need NET. |
| MCP | POL, OPS, APP | Optional client access · §11 | Filter tools and returned data per grant and request approval through the desktop. Disabling the service must leave every human workflow available. |

### 20.1 Integration order and boundaries

| Consumer workflow | Additional inputs at runtime | Isolation test |
|---|---|---|
| Local inspection | APP, VIEW and OBS share the model. SRC and DIAG add evidence when available. | Remove Git, agent, MCP and all model credentials. A local graph and inspector still work. |
| Workspace mutation | OPS obtains POL approval and a HIST intent before changing any resource. | Fail journal persistence and count writes. The count must remain zero. |
| Remote mutation | OPS uses NET to recheck the peer, target, grant and lease at dispatch. | Disconnect after dispatch. Query the receipt before any further attempt. |
| Recording and replay | DATA consumes bounded OBS streams. HIST stores metadata. VIEW reads a dedicated replay snapshot. | Saturate the writer. Keep approvals responsive and isolate replay from live publishers. |
| AI-assisted work | MCP uses the same policy, operations and approval interfaces as the human UI. | Stop MCP mid-session. The human can still see the worktree and inspect pending changes. |
| Distribution | DEV packages the tested binaries and QA checks them on reference machines. | Verify offline startup on clean profiles without development caches. |

A provider change must identify affected consumers, regenerate wire types when needed and rerun their contract tests. Prototype substitutes must be labelled in evidence. A simulated pass cannot substantiate a real-platform compatibility claim.

## 21. Requirements traceability matrix

The D-number is the stable requirement key for the decision in §17.3. The rows below identify implementation tasks and tests, including earlier decisions with multiple deliverables. D67–D72 retain their status as recommended defaults. Record an explicit disposition before closing a dependent task. The source sections carry the detailed requirements and numerical limits.

### 21.1 D01 to D24

| ID | Requirement | Component | Phase and task | Verification |
| --- | --- | --- | --- | --- |
| D01 | General-purpose human workflow (§1) | QA | P0-03, P7-03, P7-04, P8-04 | E03, E23, E24, E26 |
| D02 | Linux desktop and Python core (§4) | MOD, APP | P0-02, P0-13 | E02 |
| D03 | ROS and architecture coverage (§14) | DEV, QA | P0-14, P8-01, P8-02 | E01, E20, E25 |
| D04 | Interactive graph and diagram export (§3) | VIEW, HIST | P1-03, P1-05, P5-05 | E09, E17 |
| D05 | Static language adapters (§5) | SRC | P2-03 | E11 |
| D06 | Static launch and consented evaluation (§5) | SRC, OPS | P2-04, P4-05 | E05, E11 |
| D07 | Git independence and repository scope (§8) | SRC, OPS, HIST | P2-02, P2-06, P2-08 | E10, E11 |
| D08 | Separate identities and correlation (§6) | MOD, VIEW | P0-02, P1-02, P3-06 | E02, E08, E12 |
| D09 | Isolated collectors (§7) | OBS | P1-01, P4-06 | E08, E14 |
| D10 | Dependency graph and unknowns (§5) | SRC, DIAG | P2-02, P2-03, P2-04, P3-01 | E05, E11, E12 |
| D11 | Type variants and message inspection (§7) | VIEW, DIAG | P1-03, P1-06, P3-01, P3-04, P3-05 | E07, E08, E09, E12 |
| D12 | In-app and external edits (§8) | OPS | P2-05, P2-06 | E10, E11 |
| D13 | Structural and semantic summaries (§8) | OPS, VIEW, MCP | P2-05, P3-06, P6-06 | E10, E12, E21, E22 |
| D14 | Authenticated optional clients (§11) | MCP | P6-01, P6-06 | E21, E22 |
| D15 | Isolated, attributed AI writes (§8) | OPS | P6-03 | E22 |
| D16 | Partial and full session acceptance (§8) | OPS | P6-04 | E22 |
| D17 | Simulation and hardware authorisation (§9) | POL, OPS, MCP | P4-02, P4-03, P4-07, P6-05 | E15, E21 |
| D18 | Verified, read-only remote access (§9) | NET, POL, MCP | P4-01, P4-02, P6-05 | E06, E14, E15, E21 |
| D19 | Durability and recovery (§8) | HIST, MCP | P2-01, P5-03, P5-06, P5-07, P6-06 | E10, E17, E19, E20, E21, E22 |
| D20 | Receive-rate monitoring (§7) | OBS, DIAG | P3-02, P3-03 | E13 |
| D21 | Recording, import and replay (§10) | DATA, HIST | P5-01, P5-02, P5-03, P5-07 | E16, E17, E20 |
| D22 | Comparison, logs and export (§10) | HIST, DIAG | P2-08, P3-05, P5-05 | E10, E12, E17 |
| D23 | Navigation and accessibility (§3) | APP, QA | P1-04, P7-01, P7-02, P7-04 | E09, E23, E24 |
| D24 | Offline operation and privacy (§4) | APP, QA, DEV | P0-13, P7-04, P8-01, P8-04 | E02, E23, E24, E25, E26 |

### 21.2 D25 to D48

| ID | Requirement | Component | Phase and task | Verification |
| --- | --- | --- | --- | --- |
| D25 | Offline packages and source agent (§15) | DEV | P8-01, P8-06 | E25, E26 |
| D26 | MIT and contribution controls (§15) | DEV | P0-04, P8-03, P8-06 | E01, E26 |
| D27 | Independent examples and benchmarks (§14) | QA, VIEW | P0-03, P0-15, P1-05, P7-03, P7-04, P8-02, P8-04 | E03, E09, E20, E23, E24, E25, E26 |
| D28 | Product identity and mark (§16) | APP, DEV | P7-02, P8-03 | E23, E26 |
| D29 | Mutual TLS and peer verification (§9) | NET | P0-09, P4-01 | E06, E14 |
| D30 | Agent apt dependencies (§9) | NET | P0-08, P4-01 | E06, E14 |
| D31 | Agent data outside ROS topics (§9) | OBS, NET | P1-01, P4-01 | E06, E08, E14 |
| D32 | Conditional pure-Python decoding (§7) | DATA, DIAG | P0-10, P3-04 | E07, E12 |
| D33 | Sandboxed evaluation (§5) | POL, OPS | P0-07, P4-05 | E05 |
| D34 | Explicit commit offer (§8) | OPS | P2-05 | E10 |
| D35 | DDS and conditional Zenoh (§9) | DATA, OBS | P0-11, P4-06 | E07, E14 |
| D36 | MCAP and plugin handling (§10) | DATA | P0-11, P5-01 | E07, E16 |
| D37 | Release checksums (§15) | DEV | P8-01, P8-05, P8-06 | E25, E26 |
| D38 | Human terminal (§3) | APP, MCP | P2-07, P6-02 | E10, E21 |
| D39 | No model key or model calls (§11) | MCP | P6-01, P6-06 | E21, E22 |
| D40 | Credential lifecycle and revocation (§9) | NET | P0-09, P4-01 | E06, E14 |
| D41 | Concurrent target operations (§9) | OPS | P4-03, P4-07 | E15 |
| D42 | Shared workspace writer locks (§8) | HIST | P2-01, P2-08, P5-06 | E10, E19 |
| D43 | Native, remote and container execution (§4) | NET | P4-04 | E14 |
| D44 | Independent exclusion policies (§5) | POL, DATA, HIST, MCP | P0-05, P5-01, P5-04, P5-05, P6-02 | E04, E16, E17, E18, E21 |
| D45 | Verified resumable transfer (§10) | DATA | P5-04 | E18 |
| D46 | Capability negotiation (§9) | NET, OBS, HIST | P4-01, P4-06, P5-07 | E06, E14, E20 |
| D47 | Workspace trust (§5) | POL | P0-05 | E04 |
| D48 | AI grants and revocation (§5) | MCP | P6-01, P6-02, P6-05 | E15, E21 |

### 21.3 D49 to D72

| ID | Requirement | Component | Phase and task | Verification |
| --- | --- | --- | --- | --- |
| D49 | Security tests and review (§17) | POL, DEV | P0-01, P0-14, P8-03, P8-05 | E01, E25, E26 |
| D50 | Distinct Save and commit commands (§12) | OPS | P2-05 | E10 |
| D51 | Fingerprint and one-time token (§9) | NET | P0-09, P4-01 | E06, E14 |
| D52 | Interactive pairing output only (§9) | NET | P0-09, P4-01 | E06, E14 |
| D53 | Container agent and host boundary (§4) | NET | P4-04 | E14 |
| D54 | Worktree-scoped write consent (§11) | MCP, OPS | P6-02, P6-03 | E21, E22 |
| D55 | Trust-aware terminal environment (§5) | APP | P2-07 | E10 |
| D56 | Self-review and public review (§15) | DEV, QA | P8-03, P8-04, P8-05 | E24, E25, E26 |
| D57 | Certificate renewal timing (§9) | NET | P0-09, P4-01 | E06, E14 |
| D58 | Desktop credential storage (§9) | APP | P0-12 | E04 |
| D59 | Untrusted Git reads (§5) | SRC | P0-06 | E04 |
| D60 | Ubuntu library compatibility (§9) | NET | P0-08, P4-01 | E06, E14 |
| D61 | Phase order and parallelism (§17) | DEV | P0-04 | E01 |
| D62 | Maintainers and authorship (§15) | DEV | P0-04, P8-06 | E01, E26 |
| D63 | Contribution workflow (§15) | DEV | P0-04 | E01 |
| D64 | Build and test tooling (§15) | DEV | P0-04, P8-01 | E01, E25 |
| D65 | Milestones and tracking (§15) | DEV | P0-04 | E01 |
| D66 | Four reference combinations (§15) | DEV, QA | P0-14, P8-02 | E01, E20, E25 |
| D67 | Checkout-local trust (§6) | POL, HIST | P0-05, P2-01 | E04, E10 |
| D68 | Parallel source revisions (§6) | MOD, OPS | P0-02, P1-02, P2-06 | E02, E08, E11 |
| D69 | Independent target classifications (§9) | POL, OPS | P4-02, P4-07 | E15 |
| D70 | Stream reconciliation (§12) | MOD, APP | P0-02, P0-13 | E02 |
| D71 | Keyring fallback consent (§9) | APP | P0-12 | E04 |
| D72 | Compatibility evidence (§18) | DATA, QA, DEV | P0-11, P0-15, P8-02, P8-05 | E03, E07, E20, E25, E26 |

### 21.4 Detailed coverage beyond decision IDs

For every §3 view, maintain a checklist of entry, selection, empty, stale, denied and keyboard states under P7-01. For every §13 condition, maintain a positive fixture, a healthy counterexample and a clearing condition under P3-01. Add tests for later operations when their components land. Every enabled §11 tool needs allowed, denied and revoked cases under P6-02. Each §14 metric needs its measured distribution or a documented reason it could not be measured under P8-02. These catalogues are part of the gate even when several checks share a decision ID.

**Example trace.** D20 requires measured receive rates. P3-02 collects bounded samples and P3-03 classifies them. E13 verifies the warning threshold and the absence of false alarms. A result for E13 alone cannot close D20 if one of the three monitoring modes remains untested.

## 22. End-to-end integration tests

Use an isolated fixture, disposable repositories and synthetic credentials. Record the build digest, platform, ROS middleware, seed and clock. Capture evidence before resetting the fixture. Use a fresh profile for each denial case. Simulate irreversible operations with counters and test doubles. End each run by stopping the fixture processes, revoking test grants and checking that no unexpected writer, session or publisher remains.

The phase column specifies runs for the named stages. Additional links from §19 identify regression checks to repeat when a task changes the same path. Compare actual outcomes to every assertion. Label partial runs explicitly and retain failures.

### 22.1 Foundation probes

| Test | Phases | Setup and actions | Expected result and evidence |
| --- | --- | --- | --- |
| E01 · Repository and trust boundaries | 0 | Use a disposable checkout, the test PR and a seeded scanner fixture. Run locked CI and remove a required check in the test setup. | The evidence identifies the missing check. The fixture is detected. Restore the check and archive a clean run, inventory, threat review and milestone links. |
| E02 · Offline handshake and state recovery | 0 | Start the app without network or ROS activity. Reject a bad credential, then load two revisions. Inject a duplicate, a gap and a late old-stream event after reconnect. | No private model arrives before authentication. The old view turns stale. One replacement snapshot restores both versions. Compare IDs and dispatch counts before and after. |
| E03 · Reproducible mixed workspace | 0 | Generate the same fixture twice with the same seed. Compare manifests, declared faults and the expected graph. Run the synthetic first demo. | Stable relationships match after normalising run-local IDs. Save the expected fault list and benchmark configuration, including a 500-node, 2,000-edge case. |
| E04 · Hostile workspace and credential isolation | 0 | Open a fixture by two aliases and clone it. Include inert hook markers and excluded canaries. Test locked, absent and insecure keyring backends, with and without fallback consent. | No marker runs. A clone has no grant. No secret reaches Git, search or logs. Without consent nothing persists on fallback. Verify permissions, refusal of unsafe files and migration. |
| E05 · Static analysis and sandbox consent | 0, 2, 4 | Use a launch fixture that would create a marker if executed. Inspect statically, grant one input, change its symlink, revoke and repeat without sandbox support. | Static parsing never creates the marker. Only the exact approved input is visible during controlled evaluation. Other files, network and devices stay inaccessible. Refusal leaves the static outline usable. |
| E06 · Pairing lifecycle | 0, 4 | On isolated peers test a wrong fingerprint, a reused token, three failed attempts, an unsupported apt API and a valid pairing. Advance a test clock through renewal, expiry and revocation. | No token leaves before fingerprint confirmation. Throttling survives reopening. Renewal starts at 30 days remaining. Expiry and revocation block use. Verify redacted logs and explicit re-pairing. |
| E07 · Platform and decoding probes | 0, 3 | Use generated nested messages with known values and a deliberately missing definition. Record and replay a short MCAP bag. Repeat with the plugin unavailable and the optional decoder disabled. | Decoded values match the fixture. The app marks unknown fields and shows available raw data. Missing dependencies produce an actionable diagnostic. Attach per-platform results, including Zenoh availability. |

### 22.2 Graph, workspace and diagnostics

| Test | Phases | Setup and actions | Expected result and evidence |
| --- | --- | --- | --- |
| E08 · Repeated names and process identity | 1, 4 | Create two same-name instances in one domain and a third in another. Restart one, confirm a common source, reject another candidate and remove one collector. | No accidental merge or cross-domain duplicate warning. Only the restarted lifetime changes. Unknown provenance stays unknown. Compare the scoped graph with independent ROS observations. |
| E09 · Graph layout under change | 1 | Insert a feedback edge, conflicting topic types and a new branch into the benchmark graph. Pin a node, search, group and reopen the saved layout. | One topic shows both variants. The cycle remains traceable. Pinned coordinates survive. Record update and layout distributions against §14 with viewport, zoom and hardware. |
| E10 · Edits, terminal and concurrency | 2 | Open a workspace in two windows. Save a draft, start a conflicting edit, interrupt a write, reopen, edit externally, then explicitly commit. Compare trusted and untrusted terminal environments. | No silent commit or overwrite. Show the conflict, reconcile the journal and refresh summaries. Only the trusted terminal loads its authorised overlay. Preserve the user’s manual text. |
| E11 · Source to running revision | 2 | Start without Git, then load a multi-repository fixture. Follow a nested launch to Python and C++ sources. Build A, keep A running, edit B, fail one test and rebuild. | Dependency links match the fixture including unresolved paths. Display declared B, built revision and running A separately. Test output identifies the failed revision. Inspection remains usable without Git. |
| E12 · Fault diagnosis and resolution | 3 | Introduce one §13 fixture fault at a time, then repair it. Include QoS, conflicting types, parameter drift, TF, services, lifecycle and abrupt discovery loss. | Compare each issue code, scope, explanation and clearing condition with the fault manifest. An intentional second TF tree is allowed. Only a verified unexpected exit reports a crash. |
| E13 · Rate measurements | 3 | Use a 30 Hz expectation with 10% tolerance, five-second warm-up and three valid low windows. Feed 30 Hz, then 25 Hz for two windows, a third low window, recovery, timeout and unavailable sampling. | A low-rate warning starts only after the third low window. Recovery follows the configured hysteresis. Timeout and unavailable states differ. Compare a steady stream with the same QoS and measurement location. |

### 22.3 Distributed operations and history

| Test | Phases | Setup and actions | Expected result and evidence |
| --- | --- | --- | --- |
| E14 · Network and container isolation | 4 | Connect native and container agents on two domains without a Docker socket. Exercise a compatible older observer and incompatible major. Degrade the isolated test network, then reconnect. | Each scope keeps its own data. A compatible peer gets only agreed reads. An incompatible peer cannot mutate. Record loss and resynchronisation for DDS and each available optional path. |
| E15 · Approvals and concurrent operators | 4, 6 | Use an isolated simulator and a hardware-labelled test double. Request the same mutation from two clients. Deny, approve once, vary one argument, replay, disconnect and revoke. Repeat via MCP in Phase 6. | Counters show zero dispatches for each denial and one for the valid approval. No second lease or unattended takeover. An uncertain result requires reconciliation. Never attach physical actuators. |
| E16 · Storage pressure | 5 | Run every recording profile with excluded canaries. Use a disposable quota-limited volume to trigger rolling expiry, segmentation, low reserve and a slow writer. | Compare the manifest, sample counts, gaps, byte limits and stop reason. Exclusions survive Full mode. Saved sessions are untouched and control events remain responsive. |
| E17 · Replay, comparison and export | 5 | Open a native session, imported SQLite and MCAP bags, and a damaged copy. Seek across keyframes and gaps, compare branches and recordings, then export all three diagram formats. | No live publish or execution. Unknown provenance and missing intervals are visible. Check indexed seek time, labels and exclusions. Compare original file digests before and after. |
| E18 · Resumable remote transfer | 5 | Interrupt a transfer after several chunks, corrupt a local partial chunk and try a destination outside the grant. Reconnect under a valid grant. | Reject the wrong path. Revalidate existing chunks and replace corrupt data. Verify complete length and checksum before exposing the final file. Retain the source until explicit deletion. |
| E19 · Crash and recovery | 5 | With a controlled clock, save an operation and keep a different buffer dirty across ten minutes. Terminate the test app during build, recording, transfer and a simulated command in separate runs. | Completed events survive before checkpoint time. Offer the eligible buffer at the checkpoint. Reconcile files and receipts. No automatic resume of unknown effects, commits or approvals. |
| E20 · Upgrade and rollback | 5, 8 | Use an older fixture containing a workspace, history, recording and pending operation. Interrupt each migration step, then try a future schema and a downgrade. | Originals remain readable with the original build. Check counts, links and segment digests after upgrade. Reject unsupported writes. Restore the matched backup without restoring trust or replaying operations. |

### 22.4 Integrations, users and distribution

| Test | Phases | Setup and actions | Expected result and evidence |
| --- | --- | --- | --- |
| E21 · Optional integration boundaries | 6 | Run each reference MCP client with no token, a scoped token and a revoked token. Add one file, request a second and attempt to reach an excluded summary, the terminal and a target. | Only granted data reaches the authorised client. Revocation stops delivery. No terminal access, model key requirement or implicit target permission. Disable MCP and compare the ordinary inspector. |
| E22 · Parallel change review | 6 | Start two isolated sessions. Create dependent and conflicting commits. Abort a rebase, retry after review, accept one commit, then the remaining session. Test a separate clean whole-session merge and a revert. | No duplicate patch or unapproved merge. Verify worktree, domain, overlay, commit ancestry, dependency warning, actor history and unchanged remote references. Recover an orphaned worktree. |
| E23 · Unaided navigation | 7 | Give a novice a fresh profile and a deliberate QoS fault. Ask them to explain it using the keyboard. Repeat the view checklist in both themes and low-resource mode with colour removed. | Record time to correct explanation against the five-minute objective, interventions and missed cues. Verify focus, labels, accessible status, Demo reset and no dependence on AI. |
| E24 · Complete human workflow | 7, 8 | Rehearse on a generic project, then use two unrelated ROS 2 projects with permission. Without AI or internet, open, trace a fault, edit, build, observe, record, replay and export. Move portable data to a second computer. | A user completes the flow without developer help. No credentials or trust move with the project. Compare graph, revisions and recording evidence with independent observations. Keep both project reports. |
| E25 · Clean distribution install | 8 | On each reference host with matching ROS prerequisites, verify checksums, disconnect internet, start the AppImage with an empty profile, load an example, then test upgrade and recovery. Reject a damaged copy. | No dependency fetch or mandatory sign-in. Capture architecture, runtime versions, wheel inventory, startup results and benchmark report. A bad digest prevents acceptance. Verify update checks can remain disabled. |
| E26 · Publication rehearsal and verification | 8 | In staging, omit one asset and simulate a blocking defect. Restore the asset and rehearse withdrawal. Review guides, licences, name record, public feedback and exact candidate manifest. | Both omissions stop promotion. After approval, download every released asset from the public destination and check the published manifest independently. Record final URLs and status, or invoke withdrawal. |

### 22.5 Evidence and benchmark protocol

Use the following record in the linked issue or test report. Retain the original failing run and link the corrected run. Store sanitised summaries alongside the build. Keep raw recordings and sensitive fixtures within their approved scope.

```yaml
requirement_ids: [D20]
task_ids: [P3-02, P3-03]
scenario: E13
status: untested
commit: null
artifact_sha256: null
environment:
  os: null
  architecture: null
  ros_distribution: null
  rmw: null
  dependency_versions: {}
fixture: null
steps_or_command: null
expected: "Three low windows after warm-up trigger RATE_LOW"
observed: null
evidence_links: []
reviewer: null
run_date: null
follow_up: null
```

**Reference runs.** Under P0-15 record hardware, load, viewport, display scale, power profile, middleware, fixture seed and exact measurement points. For interactive latency use five warm-up operations and at least 30 measured repetitions as the starting protocol. Report median, 95th percentile and worst observation. Use separate clean launches for startup. For throughput record input rate, sustained write rate, duration, bytes, drops and reserve at stop. Repeat a stable baseline before changing thresholds. A missing measurement remains untested.

Benchmark the targets from §14.3 on the designated hosts. Record elapsed time from graph observation to visible frame, incremental layout request to stable frame and seek request to usable graph. Compare like workloads. For each missed objective record the limitation, affected workflow and decision to fix or revise the target. An unsupported advertised combination or a failed mandatory function blocks the release. A performance target can change only through the documented review process.

## 23. Definition of Done

### 23.1 Task completion

- [ ] The issue links the task ID, decision IDs, affected sections, component, prerequisite evidence and PR. One maintainer owns the result.
- [ ] The change implements the successful path and the relevant empty, denied, unavailable, interrupted and recovery paths. The UI explains the next safe action.
- [ ] Unit and contract tests cover changed behaviour. The applicable §22 steps and regressions pass against the proposed commit or a build traced to it. A bug fix includes a reproducible failing case.
- [ ] Changes to files, commands, secrets, hardware or network access include a permission check, a denial test and a review of logs and derived data. No pending operation can gain authority after reconnect.
- [ ] Update user documentation, examples, compatibility rows, migrations and generated files where affected. Measure changes to layout, sampling, recording or memory on comparable fixtures.
- [ ] Meet the repository checks in §15.5, sign off commits, retain CI links and request the other maintainer’s review for security-sensitive changes. Link the merged commit and recheck any change introduced during integration.

A documentation-only change can mark an irrelevant implementation check inapplicable with a reason. A missing prerequisite, failed mandatory test or lack of equipment remains visible as a blocker.

### 23.2 Phase completion

1. Reconcile all tasks for the phase with §17.2, including mandatory Phase 0 security checks. Attach a clean demonstration of the phase outcome and rerun earlier workflows affected by changes.
2. Review compatibility per OS, architecture, ROS distribution, middleware, feature and dependency version. Record the test run and reviewer for each supported row.
3. Classify open findings using §23.3. Give each accepted limitation a tracking issue, owner, user impact and retest condition. Conditional features may remain disabled only where the product specification allows that outcome and the fallback has passed.
4. Save the phase summary with commit, build identifier, test records, outstanding risks and the maintainer’s decision. Tag the milestone only after the gate passes. Reopen a gate if later evidence invalidates it.

| Evidence state | Meaning | Closure rule |
|---|---|---|
| Passed | The specified outcome was observed on the named configuration. | Counts for that configuration and tested build. |
| Failed | Actual behaviour contradicted an assertion. | Link a defect and rerun the corrected build. |
| Blocked | A prerequisite or environment prevents the check. | Record the missing input. No support claim. |
| Untested | There is no applicable run yet. | Schedule the check before claiming support. |
| Unsupported | A conditional combination is intentionally excluded. | Document why, disable it safely and verify the fallback. |
| Inapplicable | The check does not apply to this change or platform. | Record the reason and reviewer. Never use for a required reference combination. |

### 23.3 Release blockers

| Severity | Example | Action |
|---|---|---|
| S0 · critical | Unauthorised execution, secret disclosure, unsafe target selection, unrecoverable corruption | Stop affected operations and promotion. Isolate exposure, follow private reporting procedures, correct and retest before enabling the path. |
| S1 · major | Required installation fails, silent data loss, wrong node correlation causing a misleading result, broken offline workflow | Block the affected phase and any release that would expose the failure. Require a regression test. |
| S2 · limited | A secondary workflow has a verified safe workaround | Record the limitation and explicit maintainer decision before promotion. It cannot waive a mandatory gate. |
| S3 · minor | Cosmetic defect with no effect on meaning or accessibility | Track for correction and verify that the classification remains accurate. |

A failed mandatory check overrides the issue priority. Reclassify on new evidence. Before public promotion, both the security review and the user workflow review must cover the exact candidate or a documented, retested difference.

## 24. Versioning, migration and rollback

### 24.1 Independent version numbers

| Surface | Version policy | Incompatibility behaviour |
|---|---|---|
| Design document | This is revision v0.13. Advance when decisions, acceptance criteria or traceability change. | Record the decision and superseded wording in the revision history. |
| Application and release artifacts | Use `MAJOR.MINOR.PATCH` and matching release tags. Record the actual app, core and agent builds in the manifest. | During 0.x document any breaking change. From 1.0, use patch for compatible fixes, minor for compatible additions and major for intentional public incompatibilities. |
| App, core and agent protocols | Begin the local protocol at 1.0. Negotiate each peer link separately using versions and capabilities. | Reject unknown major versions. A documented compatible common subset can be read-only. Never relax authentication or approval rules. |
| SystemModel and wire schema | Start at integer schema 1. Regenerate JSON Schema and TypeScript together. | Add optional fields with documented defaults. A changed required field or meaning needs a new schema and transition tests. |
| Local databases and portable metadata | Track each store’s schema independently, including journal, layout and summary metadata. Keep migration history local. | Preserve source data. Block writes by older readers when new semantics cannot be preserved. |
| Recording bundles and exports | Version the manifest separately from the ROS bag format. Preserve original segments and record the time base. | Offer read-only access for verified older formats. Import by copy. Explain unsupported fields and never rewrite the source bag. |
| Adapters and MCP tools | Declare supported API range, input types, capabilities and permission requirements. | Disable incompatible extensions or tools individually. A new permission or a broader scope requires fresh consent. |

For every supported upgrade, record the source and destination build, store versions, migration ID, free-space requirement, backup destination, tested restore build and linked E20 result. Before 1.0 cover the last published beta and each candidate whose persisted format differs. After 1.0 retain fixtures from supported stable versions. Publish the exact supported paths and an intermediate upgrade or export path for older installations.

### 24.2 Upgrade runbook

1. **Inventory.** Validate the downloaded package and manifest. Identify active writers, leases, transfers, recordings, available disk space and incomplete operations. Quiesce local writers or postpone. Do not stop a robot or another operator’s process automatically.
2. **Protect the original.** Obtain the exclusive migration lock. Use a consistent database backup including committed journal state. Copy eligible metadata to a private, versioned location. Keep original bag segments unchanged. Verify readability, counts and digests before touching the active store.
3. **Migrate a copy.** Record the operation ID, old and new schemas and each completed step. Transform in order in a staging directory on the destination filesystem. On restart verify the last completed step before resuming or discarding staging.
4. **Validate.** Check database integrity, source and runtime references, segment indexes, time bases, permissions, exclusions, unknown outcomes and sample replay. Reject an unrecognised format, insufficient space or inconsistent backup.
5. **Switch.** Flush staged data and atomically switch the local store reference. Reopen read-only, run the smoke test and enable writes only after validation. If several stores change, retain a common generation manifest so startup selects one complete generation.
6. **Retain recovery.** Keep the previous generation and matching installer until verification and user-approved cleanup under the retention policy. Record success or failure immediately. Never include secret material in a portable backup.

### 24.3 Failure and rollback

| Failure | Required response |
|---|---|
| Before switching | Leave the old store active, report the failed step and remove only verified disposable staging data. |
| Crash during the switch | Inspect the operation journal and complete generation manifest. Open the last verified consistent generation read-only until reconciliation. |
| New build fails after writes | Preserve a separate copy of the newer state. Explain which changes the old build cannot read. Require explicit consent before restoring a prior generation. |
| Peer cannot be downgraded together | Keep compatible observations only or disconnect. A local rollback cannot undo a remote command. Reconcile target receipts separately. |
| Backup missing, damaged or unverifiable | Block destructive recovery, keep available files intact and offer inspection or export of validated data. |

Use the matching earlier application with the earlier verified store. Verify counts, links, recording integrity and open operations again. Recheck identity, revocation and permissions against current local policy. Never restore revoked credentials, prior approvals or active leases from a backup. Run E20 and leave an operation record with the resulting versions.

## 25. Release procedure and milestones

### 25.1 Application milestones

These versions identify intended outcomes. They do not imply existing builds, deadlines or a commitment to publish every internal tag. The first public distribution, including an early source repository, requires the name check in §18.1. Complete it earlier if visibility changes before beta.

| Application version | Phase | Gate for the build |
|---|---|---|
| v0.1.0 | 0 | Run the foundation demo, review all original issues and pass §17.2 security gates. |
| v0.2.0 | 1 | Inspect a live graph and explain duplicate identities, types and feedback loops. |
| v0.3.0 | 2 | Edit and build a workspace safely with distinct source, build and runtime revisions. |
| v0.4.0 | 3 | Diagnose and clear fixture faults with measured evidence. |
| v0.5.0 | 4 | Verify remote observation, approval boundaries, sandbox behaviour and target coordination. |
| v0.6.0 | 5 | Verify recording, replay, transfer, interruption recovery and migration. |
| v0.7.0 | 6 | Exercise optional AI integrations and repeat the core workflow with AI disabled. |
| v0.8.0 | 7 · feature-complete alpha | Close the 1.0 feature list, check accessibility and run the complete workflow internally. Freeze feature additions. |
| v0.9.0 | 8 · public beta | Pass the publication checks, stage verified installable artifacts, publish known limitations and invite independent testing and security review. |
| v1.0.0-rc.1 | 8 · release candidate | Close beta blockers, freeze the candidate inputs, complete the reference matrix and rehearse rollback. Use rc.2 and later candidates when needed. |
| v1.0.0 | 8 · stable | Approve the exact stable artifacts, publish them and independently verify the public release. |

### 25.2 Promotion procedure

**Before beta.** Complete P8-01 and the pre-publication portion of P8-03. Check the first-publication name record, MIT licence, third-party notices, contribution and security reporting channels, reproducible build instructions, supported beta configurations and warnings. Test each offered beta artifact on its advertised platform before exposing it. Clearly identify any remaining test-only configurations. Start the public call for review when beta opens. Never imply external assurance from a self-review.

**Before a candidate.** Complete P8-02 and P8-04. Record two unrelated real project validations, review feedback and publish the supported configuration matrix. Freeze the source revision, dependency lockfiles, generated schemas and build inputs. Record changes since beta. Build on clean runners, retain CI links and run relevant §22 scenarios from the packaged application.

**Before stable publication.** Complete P8-05 and stage P8-06 privately. Compare the candidate and stable source trees, including version metadata. If packaging produces different bytes, generate new digests and repeat install, offline startup, migration, integrity and affected regression checks on those exact bytes. Changes to behaviour, dependencies or security boundaries require a new candidate and review. A passing candidate cannot validate a different untested binary.

### 25.3 Release checklist

- [ ] **Scope and evidence.** Every mandatory task through P8-05 has a linked outcome. Review all §17.2 criteria and §18.2 checks. D67–D72 have recorded dispositions. All required tests pass and known limitations have owners.
- [ ] **Reference coverage.** Record Ubuntu 22.04 with Humble and Ubuntu 24.04 with Jazzy, each on x86-64 and ARM64. Include real hardware evidence, validated RMWs, available agent APIs, MCAP prerequisites and separate conditional capability rows.
- [ ] **Core usability.** Verify offline first run with installed ROS, Git-free inspection, no AI account, no telemetry, examples, novice feedback, two unrelated projects, recovery and an independent installation without developer help.
- [ ] **Security and privacy.** Close S0/S1 findings, review all remaining exceptions, run secret and dependency checks, verify sandbox and hardware denials, review public feedback, sanitise artifacts and document safety limits.
- [ ] **Identity and licensing.** Complete both §18.1 reviews, confirm published package identifiers, verify MIT authorship and third-party notices and include the approved icon and wordmark.
- [ ] **Assets.** Stage both AppImages, offline wheels inside each appropriate package, source distribution for the core and agent, SBOM, licences, install guide, release notes, upgrade and rollback instructions, compatibility matrix and security reporting link.
- [ ] **Integrity.** Match each asset to a version, architecture where applicable, size and digest. Generate `SHA256SUMS` for the distributed files, excluding the checksum file itself. Verify from a clean download directory using `sha256sum -c SHA256SUMS`. Confirm the trusted project location separately.
- [ ] **Decision.** Record the release maintainer, reviewer, exact commit and artifact manifest, unresolved findings, reason for promotion or hold, date and withdrawal plan. A hold leaves the previous public release unchanged.

### 25.4 Publish, verify and withdraw

The maintainer preparing the release assembles evidence. The other maintainer checks the manifest, affected permission boundaries and rollback instructions. Record this release review separately from the repository’s PR self-merge policy. Either maintainer may stop promotion for a blocker.

1. Publish the approved version tag and staged assets from the recorded commit. Link the matching documentation, compatibility rows, known limitations, checksums and private security reporting route.
2. Fetch the published files into a clean directory, compare digests with the approved manifest and repeat the packaged smoke check. Verify public links and metadata on both architectures. Complete P8-06 and close Phase 8 only after this check succeeds.
3. If an artifact is wrong or unsafe, stop advertising it, flag the affected versions, preserve evidence and direct users to the last verified compatible release and §24 recovery steps. For a first release with no safe predecessor, advise disabling the affected feature or holding installation.
4. Track the defect privately when disclosure could expose users. Publish a corrected version with fresh checksums and regression evidence. Never silently replace an existing release under the same tag.

### 25.5 Release record template

| Field | Entry required for each release |
|---|---|
| Identity | Version, channel, date, exact Git commit, tag, build jobs and toolchain locks |
| Evidence | Task and test IDs, reference hosts, project reports, performance measurements and security review links |
| Distribution | Asset manifest, checksum location, SBOM, source, licences, guides and release URLs |
| Compatibility | Supported versions, exceptions, migration fixtures, recovery rehearsal and last known good build |
| Decision | Release maintainer, reviewer, open findings, outcome and rationale |
| Verification | Independent retrieval, digest and smoke results, follow-up issues and withdrawal status if applicable |

The v1.0 milestone closes when the published build passes the final checks. New functionality goes through a separate scope review. Maintenance releases keep the same evidence, migration and publication rules.

---

## Revision history

**v0.13 · 21 December 2026.** Consolidated the design as KINEVIUM Design. Added §§19–25 for task sequencing, component contracts, traceability, end-to-end testing, completion criteria, data migration and release management. Required a minimum durable journal before workspace mutations in Phase 2. Preserved the original Phase 0 issue references and decision register.

**v0.12 · 21 December 2026.** Final pre-Phase 0 review. Added six recommended defaults, corrected model and protocol examples, aligned setup with the repository, linked 13 Phase 0 issues to evidence, and separated the publication check from release validation. No test or publication approval is implied.

**Revision note (v0.11):** adds team (Luca Bonetti, Davide Martinelli), Git workflow, tooling, tracking, hardware coverage and the first Phase 0 issue list (§15.5, D62–D66); repository skeleton created to match.

**Revision note (v0.10):** applies the six decisions from the v0.9 review (SSH-style pairing with full fingerprint + one-time token; interactive-only pairing output on headless robots; agent-in-container as the reference for Docker; one-approval session-worktree grants for AI writes; trust-aware terminal sourcing; self-review + public call for review instead of an "audit"), plus 1-year certificates with renewal, Electron `safeStorage` for credentials, hardened Git on every untrusted repository, and a validated compat module for the agent's Ubuntu libraries. Removes all time estimates (two developers, no timeline) and rebalances Phase 0 by moving the lease, transfer and container prototypes to Phases 4 and 5.

**Earlier revision note:** v0.8 adopted **KINEVIUM**, the `kinevium-workbench` repository, mTLS WebSocket agent transport, apt-only agent dependencies, removal of ROS message package, conditional pure-Python `rosbags` decoding, opt-in `bwrap`, commit-offer on Save, candidate Zenoh networking, Humble MCAP plugin, SHA-256 release sums, integrated terminal and no AI API keys. **v0.9** incorporates all seven newly accepted architectural decisions: certificate lifecycle, concurrent target operators, concurrent workspace coordination, native/Docker/remote environments, sensitive-data exclusions, resumable verified transfers and agent version negotiation. It replaces the provisional short-code/TOFU exchange with explicitly verified certificates and robust standard authentication requirements; requires a deny-by-default user-consented sandbox and workspace trust policy; removes residual message-package scope and silent-commit protocol flag; makes Zenoh support conditional; and moves mandatory security prototypes/audits into Phase 0. MIT, independent ROS 2 scope, local-first operation and human-first roadmap remain unchanged. The v0.8 document is preserved; compatibility, security and performance still require implementation and tests.
