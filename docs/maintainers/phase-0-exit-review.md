# Phase 0 exit review (draft)

Design §23.2 item 4 and §17.2. Draft updated on 2026-12-24. No maintainer has reviewed it.

!!! danger "Recommendation: do not exit Phase 0 yet"
    Mandatory evidence is missing or blocked, and no reviewer has signed off. An audit on
    2026-12-22 found serious defects that this page had called `Passed`. They are fixed in PR #38
    and PR #39, but no independent reviewer has checked the fixes. See
    [Blockers](#blockers).

## Build

| Field | Value |
|---|---|
| Commit | `95d4a15` ([PR #39](https://github.com/lucabonne/kinevium-workbench/pull/39), merged as `68ea1e3` with the same content) |
| CI run on `95d4a15` | [51026926435](https://github.com/lucabonne/kinevium-workbench/actions/runs/51026926435): all checks passed |
| CI run on `a1b7828` (PR #38, merged as `875943f`) | [51016891693](https://github.com/lucabonne/kinevium-workbench/actions/runs/51016891693): all checks passed. One core job hung while installing ROS and passed when it was run again |
| Last passing `main` commit | `875943f` (merge of PR #38): all checks passed in run [51026353264](https://github.com/lucabonne/kinevium-workbench/actions/runs/51026353264) |
| CI run on `b042a21` (merge of PR #36) | [51012284295](https://github.com/lucabonne/kinevium-workbench/actions/runs/51012284295): all checks passed |
| CI run on `d8731c1` | [51008764975](https://github.com/lucabonne/kinevium-workbench/actions/runs/51008764975): all checks passed, including the four core jobs, the real keyring test and the journald scan |
| CI run on `b9b22a1` | [51007702882](https://github.com/lucabonne/kinevium-workbench/actions/runs/51007702882): cancelled after two jobs had failed. The `app` job passed. The leak scanner flagged a synthetic key header in a new test, which failed lint and one core job; fixed in the next commit |
| CI run on `bf6a169` | [CI 50899187222](https://github.com/lucabonne/kinevium-workbench/actions/runs/50899187222): lint, four core jobs (humble and jazzy, x86_64 and aarch64), app with Electron e2e, `ci-ok`: success |
| Security run on `bf6a169` | [Security 50899183128](https://github.com/lucabonne/kinevium-workbench/actions/runs/50899183128): all jobs success (npm audit is report-only) |
| CI run on `2a67c75` (tree identical to `e2c06a3`) | [50906475636](https://github.com/lucabonne/kinevium-workbench/actions/runs/50906475636): all checks passed |
| CI run on `e2c06a3` (main) | [50909285266](https://github.com/lucabonne/kinevium-workbench/actions/runs/50909285266): failed on core (jazzy, ubuntu-24.04), observer race; fixed in `7e286f5`, corrected run [50990787636](https://github.com/lucabonne/kinevium-workbench/actions/runs/50990787636) |
| CI run on `205800d` | [50904473750](https://github.com/lucabonne/kinevium-workbench/actions/runs/50904473750): all checks passed, including all four core jobs (268 passed, 1 skipped each, bwrap required) and the live fixture observation (7 of 7 faults on each job) |
| Release artifact | none |

## Tasks

A status is `Passed` only where a completed CI run can be cited. All 13 original issues (#3, #4,
#6, #7, #9, #10, #11, #13, #14, #15, #16, #17, #18) were open on 2026-12-21.

| Task | Subject | Issue | Status | Record | Notes |
|---|---|---|---|---|---|
| P0-01 | Trust boundaries | [#9](https://github.com/lucabonne/kinevium-workbench/issues/9) | Untested | [P0-01](evidence/p0-01-e01.md) | Threat model not signed; T-056 connectivity tests passed (run 50904473750); T-047 Open. The document itself is the evidence, so only a maintainer can close this |
| P0-02 | Model and wire types | [#4](https://github.com/lucabonne/kinevium-workbench/issues/4) | Passed | [P0-02](evidence/p0-02-e02.md) | Review pending |
| P0-03 | mixed_robot_ws | [#16](https://github.com/lucabonne/kinevium-workbench/issues/16) | Passed | [P0-03](evidence/p0-03-e03.md) | Seven of seven faults observed live on all four core jobs (run 50904473750) |
| P0-04 | Repository baseline | none | Passed | [P0-04](evidence/p0-04-e01.md) | Check detection passed. The live rules block force-push and deletion of `main` with no bypass; read on 2026-12-23, not tried |
| P0-05 | Trust and exclusions | [#7](https://github.com/lucabonne/kinevium-workbench/issues/7) | Passed | [P0-05](evidence/p0-05-e04.md) | Prototype level. A replaced folder inherited trust until PR #38 (run 51016891693); DerivedStore not wired into production |
| P0-06 | Restricted Git reads | [#6](https://github.com/lucabonne/kinevium-workbench/issues/6) | Passed | [P0-06](evidence/p0-06-e04.md) | Library level. Prepared repositories could run commands until PR #38 (run 51016891693) |
| P0-07 | bwrap file grants | [#10](https://github.com/lucabonne/kinevium-workbench/issues/10) | Partial | [P0-07](evidence/p0-07-e05.md) | Sandbox grants passed after the fix in PR #38 (run 51016891693); static inspection untested: no analyser exists. Stock 24.04 desktop: refused without an AppArmor profile, passed with it (KL-12) |
| P0-08 | Ubuntu library differences | [#13](https://github.com/lucabonne/kinevium-workbench/issues/13) | Passed | [P0-08](evidence/p0-08-e06.md) | `serve` is a stub |
| P0-09 | Interactive pairing | [#11](https://github.com/lucabonne/kinevium-workbench/issues/11) | Partial | [P0-09](evidence/p0-09-e06.md) | Pairing, revocation and journald passed (run 51026926435). Renewal is manual and covers only the desktop's certificate (KL-20); loopback only |
| P0-10 | rosbags | [#14](https://github.com/lucabonne/kinevium-workbench/issues/14) | Passed | [P0-10](evidence/p0-10-e07.md) | Fallbacks recorded and tested (run 50906475636); reviewer to accept them. The app has no raw-data view for unknown fields (KL-24) |
| P0-11 | Storage and network options | [#15](https://github.com/lucabonne/kinevium-workbench/issues/15) | Partial | [P0-11](evidence/p0-11-e07.md) | Storage and Zenoh availability recorded (run 50904473750). Bag replay untested (KL-15) |
| P0-12 | Desktop secrets | [#17](https://github.com/lucabonne/kinevium-workbench/issues/17) | Passed | [P0-12](evidence/p0-12-e04.md) | Real `gnome-keyring` in CI (run 51008764975); KWallet untested |
| P0-13 | App and core connection | [#3](https://github.com/lucabonne/kinevium-workbench/issues/3) | Passed | [P0-13](evidence/p0-13-e02.md) | Real-mutation no-repeat passed (run 50904473750); the app reconciles unknown outcomes (run 51008764975) |
| P0-14 | Evidence collection | [#18](https://github.com/lucabonne/kinevium-workbench/issues/18) | Partial | [P0-14](evidence/p0-14-e01.md) | No npm advisory open. E01 also needs the threat review; no CodeQL alert is open (SEC-014) |
| P0-15 | Benchmark inputs and demo | none | Passed | [P0-15](evidence/p0-15-e03.md) | First reference run on 2026-12-24, core operations only; review pending. No §14.3 target is proven |

## Security readiness checklist (§17.2)

| # | Item | Evidence | Status |
|---|---|---|---|
| 1 | Threat model and trust boundaries | [Threat model](../security/threat-model.md), [P0-01](evidence/p0-01-e01.md) | Blocked: written, maintainer review missing |
| 2 | Pairing prototype and negative tests; no secret in journald or files | [P0-09](evidence/p0-09-e06.md) | Partial: pairing, revocation, one-year limit, files and journald passed on all four core jobs (run 51026926435). Renewal is incomplete (KL-20); `serve` does not exist yet |
| 3 | Deny-by-default sandbox grants | [P0-07](evidence/p0-07-e05.md) | Passed at sandbox level (run 51016891693): folder grants with hidden exclusions, single-file grants, traversal, symlink repointing, environment, descriptor, network and marker tests. Folder grants exposed excluded files before PR #38. Open points: KL-21. No consent UI. Hosted runners and one 24.04 desktop |
| 4 | Trust and exclusion schema, permission checks, approval binding, hardened Git, locking | [P0-05](evidence/p0-05-e04.md), [P0-06](evidence/p0-06-e04.md), `core/kinevium_core/test/test_trust_policy.py::test_approval_hash_replay_tamper_expiry_and_no_secret_storage` | Passed at library level (run 51016891693). Git reads and folder identity failed the audit and were fixed in PR #38. Not wired into production |
| 5 | Version and capability negotiation, read-only fallback | `core/kinevium_core/test/test_handshake.py::test_minor_mismatch_connects_read_only_and_refuses_mutating_commands`, `core/kinevium_core/test/test_handshake.py::test_major_mismatch_refused_with_clear_error_and_no_snapshot`, `core/kinevium_agent/test/test_pairing.py::test_protocol_negotiation_mixed_versions_and_unknown_commands` | Passed (`bf6a169`) |
| 6 | `safeStorage`, D71, leak checks | [P0-12](evidence/p0-12-e04.md), `core/kinevium_core/test/test_credential_leaks.py::test_staged_mode_scans_index_only_and_catches_leaks` | Passed with a mock and with a real `gnome-keyring` (run 51008764975) |
| 7 | Locks, scans, SBOM, Electron review, secure defaults, `SECURITY.md`, findings | [P0-14](evidence/p0-14-e01.md), `app/test/electron-config.test.mjs::preload exposes exactly the reviewed bridge API and nothing raw`, [Electron and IPC review](electron-ipc-review.md), [findings](../security/findings.md) | Blocked: the Electron review is not signed. No CodeQL alert is open (SEC-014). `SECURITY.md` exists; no review of it is recorded |

## Regression scenarios (§17.2)

| # | Scenario | Evidence | Status |
|---|---|---|---|
| 1 | Aliases share a lock; a clone inherits nothing | `core/kinevium_core/test/test_trust_policy.py::test_d67_aliases_share_checkout_and_lock_clone_starts_untrusted` | Passed (`bf6a169`) |
| 2 | Two revisions, unknown provenance | `core/kinevium_core/test/test_model.py::test_d68_regression_scenario_2_parallel_revisions_unknown_provenance` | Passed (`bf6a169`) |
| 3 | Changed context invalidates approval (test double) | `core/kinevium_core/test/test_trust_policy.py::test_d69_remote_hardware_in_container_and_approval_invalidation` | Passed (`bf6a169`) |
| 4 | Duplicate, gap, old stream; no mutation twice | `core/kinevium_core/test/test_protocol_gen.py::test_stream_tracker_ignores_duplicates_and_old_stream_and_freezes_on_gap`, `app/test/core-client.test.mjs::handles snapshot, valid delta, duplicates, old stream, gap freeze/resync, unsaved edits, and op reconciliation` | Recovery passed (`bf6a169`). Mutation not run twice: passed, `core/kinevium_core/test/test_handshake.py::test_d70_regression_4_duplicate_gap_old_stream_never_runs_mutation_twice` (run 50904473750) |
| 5 | Locked or removed keyring | `app/test/credentials.test.mjs::D71 regression #5: locking or removing keyring protects existing store and never downgrades`, `app/e2e/keyring.e2e.mjs` | Passed with a mock and with a real `gnome-keyring` (run 51008764975) |
| 6 | No support claim across architectures | `core/kinevium_core/test/test_compat_matrix.py::test_d72_scenario_6_no_cross_arch_or_cross_distro_extrapolation` | Matrix passed (`bf6a169`). UI part untested: there is no compatibility UI |

## Phase outcome demonstration

§19.1: "An offline graph survives disconnection and rejects an unauthorised client."
`app/e2e/first-demo.e2e.mjs` shows offline, connected, stale and recovered
([First demo](../demo/first-demo.md)). `core/kinevium_core/test/test_handshake.py::test_wrong_token_rejected_4401_without_snapshot`
shows the rejection. Both passed on `bf6a169`.

## Compatibility review

- The [matrix](../compatibility/matrix.md) has `verified` rows for the four hosted-runner
  combinations, all from run 50899187222 on `bf6a169`.
- No row has a reviewer.
- Zenoh support rows are `untested`: apt availability is recorded (run 50904473750), function is not. Jetson and Raspberry Pi are not covered; the design plans the ARM64 field test after Phase 0.

## Open findings

From the [findings register](../security/findings.md), counted as distinct advisories with PR #36 applied.

| Severity (scanner) | Count | Findings |
|---|---|---|
| Critical, high, moderate, low | 0 | none (`main` had 31 before PR #36) |
| Licence notices | 2 | SEC-003, SEC-004 |

No CodeQL alert is open, as reported by the owner on 2026-12-22 (SEC-014). The four defects from the audit
(SEC-015 to SEC-018) are fixed.

SEC-003 and SEC-004 are S3 and accepted by Luca Bonetti; SEC-012 is closed. Davide Martinelli has not
decided yet. See [Phase 0 decisions](phase-0-decisions.md).
Other limitations are in [Known limitations](known-limitations.md).

## Outstanding risks

- The security controls are prototypes. No production path enforces them (KL-06 to KL-09).
- Remote mutation has no lease (T-047). It must stay disabled.
- Nothing is proven on robot hardware, on KWallet or with a desktop unlock prompt.
- 25 of 56 threat rows are `Open`.

## Blockers

1. P0-10: a reviewer accepts the decoder fallbacks.
2. P0-15: a reviewer accepts the record of the reference run.
3. No reviewer sign-off on any record or review.
4. Davide Martinelli has not decided on the [Phase 0 decisions](phase-0-decisions.md): whether P0-07,
   P0-09 and P0-11 are enough for the exit, and the known limitations. P0-14 waits for the threat model.

Each blocked check needs a responsible maintainer (§17.2). The names below are proposals.

| Blocked check | Affected capability | Responsible (proposed) | Follow-up |
|---|---|---|---|
| P0-01, checklist item 1 | Every privileged operation | Both | [#9](https://github.com/lucabonne/kinevium-workbench/issues/9) |
| Checklist item 7: Electron review | Desktop app | Davide Martinelli | Sign the review; payload tests are [#49](https://github.com/lucabonne/kinevium-workbench/issues/49) |

## Repository rules

Resolved: on 2026-12-21 the required checks of the live ruleset (30155399, active) were verified
against `.github/rulesets/main.json`: `ci-ok`, `DCO`, `Validate PR title`, `security-ok`.
GitHub reported PR #36 as `blocked` while two of its jobs had failed. Force-push and deletion
of `main` are blocked by rules with no bypass actors (read on 2026-12-23, not tried).

## Owner actions still required

- [ ] Sign off the threat model.
- [ ] Check and sign the [Electron and IPC review](electron-ipc-review.md).
- [x] Read the alerts under **Security → Code scanning** and record them (SEC-014).
- [x] Decide whether commits signed off only as `Claude <noreply@anthropic.com>` satisfy the DCO ([decision 11](phase-0-decisions.md)).
- [ ] Decide on the partial tasks (Luca Bonetti: done on 2026-12-23; Davide Martinelli: open).
- [ ] Review `SECURITY.md` and the compatibility matrix rows.
- [ ] Review the evidence records and fill `reviewer`.
- [ ] Confirm the fixed findings (SEC-015 to SEC-018 first) and decide SEC-003 and SEC-004 (Luca Bonetti: accepted; Davide Martinelli: open).
- [ ] Accept or reject each known limitation (Luca Bonetti: accepted; Davide Martinelli: open). Owners and issues are recorded.
- [x] Run the reference-hardware benchmark (2026-12-24; review pending).
- [ ] Record the decision to defer Jetson and Raspberry Pi validation, KL-02 (Luca Bonetti: accepted; Davide Martinelli: open).
- [ ] Create or confirm the `KINEVIUM` Projects board.
- [ ] Confirm collaborator access.
- [ ] Finish the [name check](name-check.md).
- [ ] Make the exit decision.
- [ ] Close the Phase 0 issues that pass.
- [ ] Tag `v0.1.0` only after the gate passes.

## Maintainer decision

Pending — to be completed by the maintainers
