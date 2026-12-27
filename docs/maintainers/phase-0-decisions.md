# Phase 0 decisions

Luca Bonetti and Davide Martinelli each accepted decisions 1 to 11 on 2026-12-23. They were drafted with
an AI assistant. Decisions 2, 3, 6 and 7 are security decisions and still need their own review.

"Accept" means that the gap stays documented and the affected feature stays off until its retest
passes. None of this closes Phase 0: see the [exit review](phase-0-exit-review.md).

**Changed after Davide Martinelli's review of PR #52 on 2026-12-23:** the reason and the condition in decision 3, the plan for KL-12 in decision 2, the date for KL-25, the owner of KL-04 (both), and tracking issues in later phases for the limitations that pointed to Phase 0 issues. Luca Bonetti accepted the decisions before these changes and has since agreed to the KL-12 plan.

## Partial tasks

| # | Task | Decision |
|---|---|---|
| 1 | P0-04, repository rules | Passed. The live ruleset blocks deletion and force-push of `main` and has no bypass actors. An actual attempt was not made. KL-19 is resolved. |
| 2 | P0-07, sandbox | Enough for Phase 0. Static inspection moves to Phase 2. The test on a stock Ubuntu 24.04 desktop (KL-12) is planned together with the reference benchmark ([#44](https://github.com/lucabonne/kinevium-workbench/issues/44)). It must pass before launch evaluation (P4-05). |
| 3 | P0-09, pairing | Enough for Phase 0. The checklist asks for a prototype, and P0-09 shows renewal of the desktop's certificate with a test clock. Automatic renewal, renewal of the agent's certificate (KL-20) and a test across two machines move to Phase 4, before `serve` is used with a real robot. |
| 4 | P0-11, storage and network | Enough for Phase 0. Its acceptance passed. Bag replay (KL-15) moves to Phase 5. |
| 5 | P0-14, evidence collection | Stays partial until the threat model is signed, then passes. Signed: see the [sign-off](../security/threat-model.md#sign-off). |

## Known limitations

The full list, with owners, issues and the latest point for each fix, is in
[Known limitations](known-limitations.md).

| # | Limitations | Decision |
|---|---|---|
| 6 | S0: KL-04, KL-06, KL-07, KL-08 | Accept with a hard block. KL-06 and KL-07 are fixed before Phase 2 opens real workspaces or adds search, summary or export. KL-04 and KL-08 are fixed before any remote mutation. |
| 7 | S1: KL-01, KL-09, KL-17, KL-21, KL-25 | Accept, each with the deadline in the list. KL-21 is fixed with a private copy of the inputs. The Electron review still has to be signed in Phase 0. |
| 8 | S2 and S3: KL-02, KL-05, KL-11 to KL-15, KL-18, KL-20, KL-22 to KL-24 | Accept. For KL-11 the behaviour stays: an unavailable sandbox uses up the approval, and the user approves again. |

KL-03, the reference benchmark, was not part of these decisions. It stayed open until the run on physical hardware.

**Update, 2026-12-24:** the [reference run](evidence/p0-15-e03.md) and the KL-12 [desktop test](evidence/p0-07-e05.md)
are done. Davide Martinelli [reviewed both records](https://github.com/lucabonne/kinevium-workbench/pull/64#issuecomment-8044528028).

**Update, 2026-12-25:** both maintainers accept what remains of KL-03 as S2, with P8-02 as the latest point
([Davide Martinelli](https://github.com/lucabonne/kinevium-workbench/pull/65#issuecomment-8050699690), and Luca Bonetti on 2026-12-25). Until then, no §14.3 target is claimed as met.

## Findings and sign-off

| # | Item | Decision |
|---|---|---|
| 9 | SEC-003, SEC-004 | Accept as S3. The packages are not redistributed. Check the notices before any wheel or image bundles `numpy`. |
| 10 | SEC-012 | Closed. PR #37 is closed and PR #41 replaced it. |
| 11 | Commits signed off only by Claude | Not enough on their own: the DCO is a statement by a person. Luca Bonetti stated on 2026-12-23 for the commits already on `main`: "I have the right to submit these commits under the MIT licence." From now on, the maintainer who merges adds their own `Signed-off-by` line. |

## Added on 2026-12-25

These came from the check of the threat model before sign-off. Both maintainers accepted them
([Luca Bonetti in PR #67](https://github.com/lucabonne/kinevium-workbench/pull/67#issuecomment-8072964480)). This is not the sign-off of the threat model.

| # | Item | Decision | Davide Martinelli | Luca Bonetti |
|---|---|---|---|---|
| 12 | KL-26, sandbox on Ubuntu 22.04 | Accept with a hard block: fix it before launch evaluation (P4-05). | Accepted, 2026-12-25 | Accepted, 2026-12-25 |
| 13 | D67 to D72, recommended defaults | Confirm all six as written in design §17.3. | Accepted, 2026-12-25 | Accepted, 2026-12-25 |
| 14 | KL-27, KL-28, KL-29 | Accept, each with the deadline in the list. | Accepted, 2026-12-25 | Accepted, 2026-12-25 |
| 15 | T-056, unblocking a target without a receipt | Allow it in the prototype only. Before any remote mutation, query the receipt first (§20.1) and authenticate the person ([#47](https://github.com/lucabonne/kinevium-workbench/issues/47)). | Accepted, 2026-12-25 | Accepted, 2026-12-25 |

## Maintainers

| Maintainer | Decision | Date |
|---|---|---|
| Luca Bonetti | Accepted decisions 1 to 11 | 2026-12-23 |
| Luca Bonetti | Accepted decisions 12 to 15 | 2026-12-25 |
| Davide Martinelli | Accepted decisions 1 to 11, as changed after the review of PR #52 | 2026-12-23 |
| Davide Martinelli | Accepted decisions 12 to 15 | 2026-12-25 |
