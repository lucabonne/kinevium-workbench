#!/usr/bin/env bash
# Create labels, milestones, the Phase 0 issues and the project board.
# Usage: ./scripts/create_issues.sh <owner>/kinevium-workbench
# Requires: gh (authenticated; run `gh auth refresh -s project` once for the board).
set -euo pipefail

REPO="${1:?usage: $0 <owner>/kinevium-workbench}"
OWNER="${REPO%%/*}"

echo "== Labels"
label() { gh label create "$1" --repo "$REPO" --color "$2" --description "$3" --force; }
label app              "1f86bf" "Electron / Svelte desktop app"
label core             "39b980" "kinevium_core"
label agent            "9478e8" "kinevium_agent"
label security         "e35d60" "Trust, sandbox, pairing, permissions, Git wrapper"
label ci               "374557" "CI and release pipeline"
label docs             "f1f5f9" "Documentation"
label compat           "e9a23b" "Distro / library / platform compatibility"
label "good first issue" "7057ff" "Good for newcomers"

echo "== Milestones"
for n in 0 1 2 3 4 5 6 7 8; do
  if ! gh api "repos/$REPO/milestones?state=all" --jq '.[].title' | grep -qx "Phase $n"; then
    gh api -X POST "repos/$REPO/milestones" -f title="Phase $n" >/dev/null
  fi
done

echo "== Phase 0 issues"
# REST only (works where GraphQL is unavailable); skips issues whose title already exists.
PHASE0=$(gh api "repos/$REPO/milestones?state=all" --jq '.[] | select(.title=="Phase 0") | .number')
EXISTING=$(gh api "repos/$REPO/issues?state=all&per_page=100" --jq '.[].title')
issue() {
  local title="$1" labels="$2" body="$3"
  if grep -qxF "$title" <<<"$EXISTING"; then echo "exists: $title"; return; fi
  local args=(-X POST "repos/$REPO/issues" -f title="$title" -f body="$body" -F milestone="$PHASE0")
  IFS=',' read -ra L <<<"$labels"
  for l in "${L[@]}"; do args+=(-f "labels[]=$l"); done
  gh api "${args[@]}" --jq '"#\(.number) \(.title)"'
}

issue "App ↔ core handshake: start core, authenticated loopback WebSocket, connected state" "app,core" \
"Electron main starts \`kinevium-core\`, passes a random per-launch token and port, connects over a loopback WebSocket and shows connected / disconnected / offline states. Design §4.1, §12.

**Done when:** the app shows 'connected', a wrong token is rejected, killing the core shows 'disconnected'."

issue "SystemModel in Pydantic → JSON Schema → generated protocol.ts" "core,app" \
"Implement the §6.4 schema sketch as Pydantic v2 models, export JSON Schema, generate \`app/src/lib/protocol.ts\` in a build step, and fail CI if the generated file is stale."

issue "Hardened Git wrapper + malicious-repository regression fixture" "core,security" \
"Single Git entry point with hooks, fsmonitor, external diff/textconv, filters, pager and credential helpers disabled; blobs via \`git cat-file --batch\`. Lint rule forbids other git subprocess calls. Fixture in \`tests/verification/git_malicious_repo\`. Design §5.1.1, D59.

**Done when:** reading the fixture repo never creates the marker file."

issue "Workspace trust states + exclusion policy schema" "core,security" \
"Untrusted / trusted / trusted-with-integrations; independent index/record/export/AI exclusion policies; nothing executes on open. Design §5.1.1, D44, D47."

issue "Threat model document" "security,docs" \
"Fill in \`docs/security/threat-model.md\`: assets, trust boundaries, STRIDE threats per boundary with mitigation, design section and test."

issue "bwrap sandbox prototype + isolation tests on 22.04 and 24.04" "security" \
"Deny-by-default mounts (no host root), no network, own PID/IPC namespaces, cleared environment; refuse if isolation can't be verified. Negative tests: ungranted file, credential path, symlink escape, network. Design §5.4, D33."

issue "SSH-style pairing prototype (kinevium-agent pair) + negative tests" "agent,security" \
"Full SHA-256 fingerprint (hex + QR), ≥128-bit one-time token, interactive terminal only, mTLS with pinned certificates, 1-year certificates with renewal. Negative tests: wrong fingerprint, wrong/reused token, rate limit, revoked/expired cert, no secret in journald. Design §9.4, D51, D52, D57."

issue "Compat module for python3-websockets / python3-cryptography" "agent,compat" \
"Minimal surface in \`kinevium_agent/compat/\`; validate against the exact apt versions on Ubuntu 22.04 and 24.04, x86-64 and ARM64; refuse untested major versions at startup. Design §15.2, D60."

issue "Verify rosbags: licence, coverage, correctness" "core,compat" \
"Check licence compatibility with MIT redistribution, .msg/.idl/.srv/.action coverage, decoding correctness against generated type support on Humble and Jazzy, preview-rate performance. Design §7.4, D32."

issue "MCAP plugin on Humble; Zenoh bridge / rmw_zenoh availability matrix" "compat" \
"Confirm ros-humble-rosbag2-storage-mcap; record which Zenoh options exist per distro and architecture. Design §9.4, §10.1, D35, D36."

issue "mixed_robot_ws fixture with all deliberate faults" "core" \
"Build the fixture described in \`examples/mixed_robot_ws/README.md\` (Python + C++, component, lifecycle node, custom interfaces, Python/XML/YAML launch, all listed faults)."

issue "safeStorage credential store + leak checks" "app,security" \
"Electron safeStorage (libsecret) with 0600 fallback and warning; never write credentials to the project, .kinevium/, recordings, exports or Git; pre-commit and workspace-scanner checks. Design §9.4, D58."

issue "CI: secret scanning, dependency/licence scan, SBOM" "ci,security" \
"Add dependency vulnerability and licence scanning for Python and npm, SBOM generation, and confirm secret scanning push protection is on. Design §15.4."

echo "== Project board"
if gh project create --owner "$OWNER" --title "KINEVIUM" >/dev/null 2>&1; then
  echo "Created project 'KINEVIUM'. Add the issues from the project's 'Add items' menu or with 'gh project item-add'."
else
  echo "Skipped project creation (run 'gh auth refresh -s project' and create it manually if needed)."
fi

echo "Done."
