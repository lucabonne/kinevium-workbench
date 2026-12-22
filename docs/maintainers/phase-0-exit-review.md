# Phase 0 exit review (draft)

Design §23.2 item 4 and §17.2. Draft dated 2026-12-21. No maintainer has reviewed it.

!!! danger "Recommendation: do not exit Phase 0 yet"
    Mandatory evidence is missing or blocked, and no reviewer has signed off. See
    [Blockers](#blockers).

## Build

| Field | Value |
|---|---|
| Commit | `e2c06a3` (merge of PR #34). Its tree is identical to the PR head `2a67c75`. |
| Last passing `main` commit | `bf6a169` |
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
| P0-01 | Trust boundaries | [#9](https://github.com/lucabonne/kinevium-workbench/issues/9) | Untested | [P0-01](evidence/p0-01-e01.md) | Threat model not signed; T-056 connectivity tests passed (run 50904473750); T-047 Open |
| P0-02 | Model and wire types | [#4](https://github.com/lucabonne/kinevium-workbench/issues/4) | Passed | [P0-02](evidence/p0-02-e02.md) | Review pending |
| P0-03 | mixed_robot_ws | [#16](https://github.com/lucabonne/kinevium-workbench/issues/16) | Passed | [P0-03](evidence/p0-03-e03.md) | Seven of seven faults observed live on all four core jobs (run 50904473750) |
| P0-04 | Repository baseline | none | Passed | [P0-04](evidence/p0-04-e01.md) | Check detection passed; ruleset now applied; blocking not exercised |
| P0-05 | Trust and exclusions | [#7](https://github.com/lucabonne/kinevium-workbench/issues/7) | Passed | [P0-05](evidence/p0-05-e04.md) | Prototype level: canaries passed (run 50904473750); DerivedStore not wired into production |
| P0-06 | Restricted Git reads | [#6](https://github.com/lucabonne/kinevium-workbench/issues/6) | Passed | [P0-06](evidence/p0-06-e04.md) | Library level |
| P0-07 | bwrap file grants | [#10](https://github.com/lucabonne/kinevium-workbench/issues/10) | Passed | [P0-07](evidence/p0-07-e05.md) | Single-file grant and marker launch passed (run 50904473750); hosted runners only |
| P0-08 | Ubuntu library differences | [#13](https://github.com/lucabonne/kinevium-workbench/issues/13) | Passed | [P0-08](evidence/p0-08-e06.md) | `serve` is a stub |
| P0-09 | Interactive pairing | [#11](https://github.com/lucabonne/kinevium-workbench/issues/11) | Passed | [P0-09](evidence/p0-09-e06.md) | journald not checked |
| P0-10 | rosbags | [#14](https://github.com/lucabonne/kinevium-workbench/issues/14) | Passed | [P0-10](evidence/p0-10-e07.md) | Fallbacks recorded and tested (run 50906475636); reviewer to accept them |
| P0-11 | Storage and network options | [#15](https://github.com/lucabonne/kinevium-workbench/issues/15) | Passed | [P0-11](evidence/p0-11-e07.md) | Zenoh availability recorded per combination (run 50904473750): bridge not in apt, rmw_zenoh_cpp available |
| P0-12 | Desktop secrets | [#17](https://github.com/lucabonne/kinevium-workbench/issues/17) | Blocked | [P0-12](evidence/p0-12-e04.md) | Real keyring needs owner hardware |
| P0-13 | App and core connection | [#3](https://github.com/lucabonne/kinevium-workbench/issues/3) | Passed | [P0-13](evidence/p0-13-e02.md) | Real-mutation no-repeat passed (run 50904473750); app gap KL-10 |
| P0-14 | Evidence collection | [#18](https://github.com/lucabonne/kinevium-workbench/issues/18) | Passed | [P0-14](evidence/p0-14-e01.md) | npm advisories open |
| P0-15 | Benchmark inputs and demo | none | Blocked | [P0-15](evidence/p0-15-e03.md) | No reference host |

## Security readiness checklist (§17.2)

| # | Item | Evidence | Status |
|---|---|---|---|
| 1 | Threat model and trust boundaries | [Threat model](../security/threat-model.md), [P0-01](evidence/p0-01-e01.md) | Blocked: written, maintainer review missing |
| 2 | Pairing prototype and negative tests; no secret in journald or files | [P0-09](evidence/p0-09-e06.md) | Passed for pairing and files; journald untested |
| 3 | Deny-by-default sandbox grants | [P0-07](evidence/p0-07-e05.md) | Passed at sandbox level: directory and single-file grants, traversal, symlink repointing, environment, descriptor, network and marker tests (`bf6a169`, run 50904473750). No consent UI. Hosted runners only |
| 4 | Trust and exclusion schema, permission checks, approval binding, hardened Git, locking | [P0-05](evidence/p0-05-e04.md), [P0-06](evidence/p0-06-e04.md), `core/kinevium_core/test/test_trust_policy.py::test_approval_hash_replay_tamper_expiry_and_no_secret_storage` | Passed at library level (`bf6a169`; derived-data canaries run 50904473750); not wired into production |
| 5 | Version and capability negotiation, read-only fallback | `core/kinevium_core/test/test_handshake.py::test_minor_mismatch_connects_read_only_and_refuses_mutating_commands`, `core/kinevium_core/test/test_handshake.py::test_major_mismatch_refused_with_clear_error_and_no_snapshot`, `core/kinevium_agent/test/test_pairing.py::test_protocol_negotiation_mixed_versions_and_unknown_commands` | Passed (`bf6a169`) |
| 6 | `safeStorage`, D71, leak checks | [P0-12](evidence/p0-12-e04.md), `core/kinevium_core/test/test_credential_leaks.py::test_staged_mode_scans_index_only_and_catches_leaks` | Blocked: passed with a mock keyring only |
| 7 | Locks, scans, SBOM, Electron review, secure defaults, `SECURITY.md`, findings | [P0-14](evidence/p0-14-e01.md), `app/test/electron-config.test.mjs::preload exposes exactly the reviewed bridge API and nothing raw`, [findings](../security/findings.md) | Blocked: automation passed; IPC review sign-off and SEC decisions missing |

## Regression scenarios (§17.2)

| # | Scenario | Evidence | Status |
|---|---|---|---|
| 1 | Aliases share a lock; a clone inherits nothing | `core/kinevium_core/test/test_trust_policy.py::test_d67_aliases_share_checkout_and_lock_clone_starts_untrusted` | Passed (`bf6a169`) |
| 2 | Two revisions, unknown provenance | `core/kinevium_core/test/test_model.py::test_d68_regression_scenario_2_parallel_revisions_unknown_provenance` | Passed (`bf6a169`) |
| 3 | Changed context invalidates approval (test double) | `core/kinevium_core/test/test_trust_policy.py::test_d69_remote_hardware_in_container_and_approval_invalidation` | Passed (`bf6a169`) |
| 4 | Duplicate, gap, old stream; no mutation twice | `core/kinevium_core/test/test_protocol_gen.py::test_stream_tracker_ignores_duplicates_and_old_stream_and_freezes_on_gap`, `app/test/core-client.test.mjs::handles snapshot, valid delta, duplicates, old stream, gap freeze/resync, unsaved edits, and op reconciliation` | Recovery passed (`bf6a169`). Mutation not run twice: passed, `core/kinevium_core/test/test_handshake.py::test_d70_regression_4_duplicate_gap_old_stream_never_runs_mutation_twice` (run 50904473750) |
| 5 | Locked or removed keyring | `app/test/credentials.test.mjs::D71 regression #5: locking or removing keyring protects existing store and never downgrades` | Passed with a mock; real keyring blocked |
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
- Zenoh support rows are `untested`: apt availability is recorded (run 50904473750), function is not. Jetson and Raspberry Pi are not covered.

## Open findings

From the [findings register](../security/findings.md), counted as distinct advisories at `bf6a169`.

| Severity (scanner) | Count | Findings |
|---|---|---|
| Critical | 1 | SEC-007 |
| High | 24 | SEC-007, SEC-010, SEC-013 |
| Moderate | 6 | SEC-007, SEC-011 |
| Licence notices | 2 | SEC-003, SEC-004 |

Proposed §23.3 classes: S0 SEC-010 (AppImage); S2 SEC-007 and `builder-util-runtime` in SEC-010;
S3 SEC-003, SEC-004, SEC-011, SEC-012, SEC-013. No owner decision exists.
Other limitations are in [Known limitations](known-limitations.md).

## Outstanding risks

- The security controls are prototypes. No production path enforces them (KL-06 to KL-09).
- Remote mutation has no lease (T-047). It must stay disabled.
- Nothing is proven on robot hardware or a real desktop keyring.
- 28 of 56 threat rows are `Open`.

## Blockers

1. P0-10: a reviewer accepts the decoder fallbacks.
2. P0-12: real keyring test on owner hardware.
3. P0-15: reference-hardware benchmark.
4. No reviewer sign-off on any record or review.

## Repository rules

Resolved: on 2026-12-21 the required checks of the live ruleset (30155399, active) were verified
against `.github/rulesets/main.json`: `ci-ok`, `DCO`, `Validate PR title`, `security-ok`.
Blocking behaviour and force-push refusal were not exercised.

## Owner actions still required

- [ ] Sign off the threat model.
- [ ] Sign off the Electron IPC review.
- [ ] Review the compatibility matrix rows.
- [ ] Review the evidence records and fill `reviewer`.
- [ ] Decide SEC-007, SEC-010, SEC-013 and the other proposed findings.
- [ ] Accept or reject each known limitation, assign owners and file issues.
- [ ] Run the reference-hardware benchmark.
- [ ] Validate on Jetson and Raspberry Pi, or record the decision to defer.
- [ ] Test a real Linux keyring.
- [ ] Create or confirm the `KINEVIUM` Projects board.
- [ ] Confirm collaborator access.
- [ ] Finish the [name check](name-check.md).
- [ ] Make the exit decision.
- [ ] Close the Phase 0 issues that pass.
- [ ] Tag `v0.1.0` only after the gate passes.

## Maintainer decision

Pending — to be completed by the maintainers
