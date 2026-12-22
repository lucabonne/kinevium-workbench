# Known limitations (Phase 0)

Draft for design §23.2 item 3, dated 2026-12-22. **No maintainer has accepted any of these.**
Severity is a proposal using §23.3. A limitation cannot waive a mandatory gate. The other open
findings (SEC-003, SEC-004, SEC-012) are in the
[findings register](../security/findings.md).

| ID | Limitation | Affected workflow and user impact | Severity (proposed) | Owner | Tracking issue | Retest condition |
|---|---|---|---|---|---|---|
| KL-01 | The credential store is tested in CI with a real GNOME keyring, but not with KWallet and not on a desktop with its own unlock prompt. After a locked start the app must be restarted, because Chromium checks the keyring once per process. | Saving agent credentials on KDE, or after unlocking the keyring late. | S2 (proposed; was S1) | unassigned (maintainer decision) | [#17](https://github.com/lucabonne/kinevium-workbench/issues/17) | Run the locked, missing and healthy cases on a real GNOME and a real KDE desktop. |
| KL-02 | No Jetson (JetPack 6) or Raspberry Pi hardware validation. The design places the ARM64 field test after Phase 0, so this is a deferral to record, not a Phase 0 gate. | Users on robot hardware. CI runners do not show behaviour on these boards. | S2 (proposed; was S1) | unassigned (maintainer decision) | to be filed | Run the checks on a Jetson and a Pi and add matrix rows. |
| KL-03 | No reference-hardware benchmark. P0-15 is blocked on it. | Performance targets are unproven. It is part of a mandatory gate. | S2 (proposed) | unassigned (maintainer decision) | to be filed | Complete the first reference run and fill the `reference_host` fields. |
| KL-04 | T-047 is Open: no target-side lease or coordinator. | Two operators could act on one target. Remote mutation must stay disabled. | S0 (proposed) | unassigned (maintainer decision) | to be filed | Phase 4 lease conflict, takeover and lease-loss tests pass. |
| KL-05 | `kinevium-agent serve` is a stub (Phase 4). A revoke cannot reach a running service. | No remote target can be used. | S2 (proposed) | unassigned (maintainer decision) | to be filed | `serve` runs and the pairing, revocation and version-refusal tests pass against it. |
| KL-06 | `WorkspaceSecurity` is a prototype. No production code path uses it. | Trust, grant and approval checks do not yet protect any user action. | S0 (proposed) | unassigned (maintainer decision) | [#7](https://github.com/lucabonne/kinevium-workbench/issues/7) | Every privileged path goes through it, with denial tests, before the path is enabled. |
| KL-07 | `DerivedStore` is an in-memory prototype. No real search, summary or export pipeline uses it. | Excluded data could reach derived output in a pipeline that skips it. | S0 (proposed) | unassigned (maintainer decision) | [#7](https://github.com/lucabonne/kinevium-workbench/issues/7) | Canary tests pass on each real pipeline. |
| KL-08 | The privileged dispatcher is a prototype, tested only with a test-double target. | No guarantee yet for a real remote operation. | S0 (proposed) | unassigned (maintainer decision) | to be filed | Disconnect tests pass against a real agent with receipts (E15). |
| KL-09 | The operation journal is a JSON-lines file, not the §8.5 SQLite journal. There is no startup `OPERATION_INCOMPLETE` issue. | Crash recovery is incomplete for the product. | S1 (proposed) | unassigned (maintainer decision) | to be filed | Crash-during-operation tests pass on the SQLite journal. |
| KL-11 | An unavailable sandbox still consumes the single-use approval. | The user must approve again. Nothing runs without the sandbox. | S3 (proposed) | unassigned (maintainer decision) | [#10](https://github.com/lucabonne/kinevium-workbench/issues/10) | Decide the behaviour; if changed, test that the approval survives a failed probe. |
| KL-12 | Ubuntu 24.04 needed a scoped AppArmor `userns` profile in CI. A stock 24.04 restriction was not tested with the sandbox. | Launch evaluation may be refused on 24.04 desktops. | S2 (proposed) | unassigned (maintainer decision) | [#10](https://github.com/lucabonne/kinevium-workbench/issues/10) | Document the setup and run the sandbox tests on a stock 24.04 install. |
| KL-13 | `rosbags` 0.11.11: bounded sequences are not enforced, default values are ignored, `wstring` is not decoded. Fallbacks are recorded in the compatibility matrix: over-length sequences are shown as recorded, recorded values always win over defaults, `wstring` schemas are `definition_only`. | An over-length bounded sequence is shown without a bound warning. | S2 (proposed) | unassigned (maintainer decision) | [#14](https://github.com/lucabonne/kinevium-workbench/issues/14) | `test_rosbags_limitation_fallbacks` passed in CI (run 50906475636); retest on each rosbags upgrade. |
| KL-14 | Zenoh options have no behaviour or lossy-link test. | No Zenoh support. DDS remains the baseline. | S3 (proposed) | unassigned (maintainer decision) | [#15](https://github.com/lucabonne/kinevium-workbench/issues/15) | Phase 4 tests pass per distro and architecture. |
| KL-15 | MCAP is checked with one `String` message. No replay, size or loss test. The missing-plugin case is simulated. | Recording is not ready. | S2 (proposed) | unassigned (maintainer decision) | [#15](https://github.com/lucabonne/kinevium-workbench/issues/15) | E16 and E17 pass in Phase 5. |
| KL-17 | No XSS or Markdown sanitisation tests (T-017). The [Electron and IPC review](electron-ipc-review.md) is written but not signed off. | Untrusted text shown in the app is protected by CSP and Svelte escaping only as far as tested. | S1 (proposed) | unassigned (maintainer decision) | to be filed | Payload tests pass and a maintainer signs the IPC review. |
| KL-18 | Applying one delta takes about 70 ms on the 500-node graph (smoke host). | Large live graphs may lag. | S2 (proposed) | unassigned (maintainer decision) | to be filed | Measure on the reference host against §14.3. |
| KL-19 | Force-push refusal was not tried on this repository. Blocking was seen: GitHub reported PR #36 as `blocked` while two of its jobs had failed (`b9b22a1`). | A misconfigured rule would go unnoticed. | S3 (proposed; was S2) | unassigned (maintainer decision) | to be filed | A force-push to `main` is refused. |

## Resolved

Kept so that the IDs stay traceable. A maintainer still has to confirm them.

| ID | Limitation | Resolved by |
|---|---|---|
| KL-10 | The app did not reconcile an `operation_outcome_unknown` error. | [PR #36](https://github.com/lucabonne/kinevium-workbench/pull/36): the operation is listed as unresolved and never resent. `app/test/core-client.test.mjs::marks only the named operation unknown and sends nothing` |
| KL-16 | Agent output was not scanned in `journald`. | [PR #36](https://github.com/lucabonne/kinevium-workbench/pull/36): `scripts/check_journald_secrets.py` runs in the four core jobs. `serve` does not exist yet; repeat the scan for it in Phase 4 (KL-05). |
| SEC-007, SEC-010 | npm advisories through `electron-builder`. | [PR #36](https://github.com/lucabonne/kinevium-workbench/pull/36): see the [findings register](../security/findings.md). |
