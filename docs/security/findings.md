# Security findings register

This register tracks findings from automated scanning and reviews. It implements the rule in the design document (section 15.4) that every finding has an owner, a severity and either a remediation or an explicit residual-risk decision.

**Status of this register:** npm findings updated on 2026-12-22 for PR #36; the rest was checked against `main` at `bf6a169` (Phase 0, issue #18, checklist item 7). Owners are **proposed** by the section 15.5 team split (app, Electron and npm: Luca Bonetti; Python, ROS and agent: Davide Martinelli). **Proposed - maintainers confirm.** The section 23.3 classes below are proposals too. Entries marked "pending maintainer decision" have not been decided by anyone yet.

## Sources

| Ref | Source |
| --- | --- |
| S1 | GitHub Actions `Security` workflow, run `50899183128` on `main`, commit `bf6a169` (2026-12-21). Jobs: Secret scanning `157114941310`, Python vuln + licence scan `157114941808`, App npm vuln + licence scan `157114941752`, SBOM generation `157114941949`, security-ok `157115329066`. All concluded `success` (the npm audit step is report-only). |
| L1 | Local audit of `bf6a169`, 2026-12-21. App: `cd app && pnpm install --frozen-lockfile && pnpm audit --json` (pnpm 9.15.0, Node 22.23.5): pnpm totals critical=1, high=24, moderate=8, low=0; counting distinct advisories gives 1 critical, 24 high and 6 moderate (31 in total; the moderate difference is one entry per affected package version or path). Python: `uv sync --locked`, `uv export --all-groups --frozen`, `uvx pip-audit -r <export> --no-deps --disable-pip --strict`: no known vulnerabilities. |
| L2 | Local run of the workflow's npm licence inventory step on `bf6a169`. |
| L4 | Local audit of commit `b1f9f97` (PR #36), 2026-12-22: `pnpm install --frozen-lockfile && pnpm audit --json` reports 0 advisories. `pnpm dist` builds the x64 and arm64 AppImages. |
| S2 | `Security` workflow, run `51038647433` on `main`, commit `826a62b` (2026-12-22), Python vuln + licence scan job `157580862687`: success. |
| L5 | Local run of the workflow's Python licence step on the `uv.lock` of `826a62b` (Python 3.10, all groups), 2026-12-22: 25 packages, 0 strong-copyleft violations, review entries `apsw` and `pathspec`, bundled notices in `numpy` 2.2.6. |
| L3 | Local `pnpm audit --json` of the `app/package.json` and `app/pnpm-lock.yaml` of open Dependabot PR #31 at head `f75d0e6`, in a scratch directory. |

## Register

Severity is the scanner's severity. "Proposed owner" is a proposal only.

| ID | Source (tool, run, commit) | Finding | Severity | Proposed owner (proposed - maintainers confirm) | Remediation or residual-risk decision | Status | Date |
| --- | --- | --- | --- | --- | --- | --- | --- |
| SEC-001 | gitleaks 8.30.1, S1 job 157114941310, `bf6a169` | No leaks found (17 commits scanned, redacted output). | None | Luca Bonetti | No action. Continue per-PR scanning. | Closed (no finding) | 2026-12-21 |
| SEC-002 | pip-audit, S1 job 157114941808 and L1, `bf6a169` | No known vulnerabilities in the locked Python dependencies (all groups, `--no-deps --disable-pip --strict`). | None | Davide Martinelli | No action. Re-run weekly via the scheduled workflow. | Closed (no finding) | 2026-12-21 |
| SEC-003 | Python licence scan, S2 (passed), L5 (details), `826a62b` | Strong-copyleft violations: 0. Review entries: `apsw` (zlib or any OSI licence, verified), `pathspec` (MPL-2.0, dev-only transitive of mypy, unmodified). | Low (notice) | Davide Martinelli | Residual risk accepted: both are dev or optional-compat dependencies, not redistributed. | Accepted by both maintainers on 2026-12-23 | 2026-12-21 |
| SEC-004 | Python licence scan, L5 (Python 3.10 environment), `826a62b`; fix in commit `4435abc` | `numpy 2.2.6` (via `rosbags`, compat group, Python 3.10 only) bundles GPL-3.0-with-GCC-exception and LGPL-2.1-or-later runtime notices in its 48 KB `License` prose. Reported as a redistribution notice, not a licence violation. | Low (notice) | Davide Martinelli | Residual risk accepted while numpy is a dev/compat-only dependency. Revisit before shipping any wheel or image that bundles numpy: include the notices. | Accepted by both maintainers on 2026-12-23 | 2026-12-21 |
| SEC-005 | npm licence inventory, S1 job 157114941752 (passed), L2, `bf6a169` | 380 packages scanned locally: runtime strong-copyleft 0, dev/transitive strong-copyleft 0, unknown licences 0. Largest groups: MIT (281), ISC (57), Apache-2.0 (14), BSD-3-Clause (10). | None | Luca Bonetti | No action. | Closed (no finding) | 2026-12-21 |
| SEC-006 | CycloneDX SBOM, S1 job 157114941949, `bf6a169` | SBOMs generated and validated: Python 29 components (`uv.lock` export), app 444 components (`pnpm-lock.yaml`, syft 1.58.0). Uploaded as artifact `sbom-cyclonedx`. | None | Davide Martinelli (Python), Luca Bonetti (app) | No action. SBOM publication format for releases is a later-phase item. | Closed (no finding) | 2026-12-21 |
| SEC-007 | pnpm audit, L1, `bf6a169` | `tar` (npm `node-tar`) 6.2.1, reached only via `electron-builder` 25.1.8 (`app-builder-lib`, `@electron/rebuild`, `node-gyp`): critical GHSA-23hp-3jrh-7fpw (CVE-2026-59873, decompression/parse DoS), plus 21 high advisories (hardlink and symlink path traversal, file overwrite, DoS; e.g. GHSA-34x7-hfp2-rc4v, GHSA-8qq5-rm4j-mr97, GHSA-83g3-92jg-28cx) and 3 moderate. Patched versions are up to `>=8.0.2`. | Critical | Luca Bonetti | Fixed by [PR #36](https://github.com/lucabonne/kinevium-workbench/pull/36) (commit `b1f9f97`, `electron-builder` 25.1.8 to 26.18.0). `tar` 8.1.12 is forced with `pnpm.overrides`. L4 reports no advisory and `pnpm dist` completes. | Resolved (PR #36, `b1f9f97`) | 2026-12-22 |
| SEC-008 | pnpm audit on `87e02d4`; fix verified by L1 on `bf6a169` | `electron` 33.4.11 (runtime): 12 high, 25 moderate and 9 low advisories. | High | Luca Bonetti | Fixed by PR #22 (commit `b59fb40`, `electron` 33.4.11 to `^42.11.16`). L1 reports no `electron` advisory; the `app` CI job (157114959447, includes the Electron launch test) passed on `bf6a169`. | Resolved (PR #22, `b59fb40`) | 2026-12-21 |
| SEC-009 | pnpm audit on `87e02d4`; fix verified by L1 on `bf6a169` | `extract-zip` 2.0.1 (via `electron`): 2 high advisories (GHSA-jmr9-qjv8-65gv, GHSA-7pqw-9j4j-h8q3), symlink path traversal and arbitrary file write. | High | Luca Bonetti | Fixed by PR #22 (commit `b59fb40`): the lockfile no longer contains `extract-zip`, and L1 reports no advisory for it. | Resolved (PR #22, `b59fb40`) | 2026-12-21 |
| SEC-010 | pnpm audit, L1, `bf6a169` | `app-builder-lib` 25.1.8 (GHSA-7g7r-gx96-252g, CVE-2026-54672) and `builder-util-runtime` 9.2.10 (GHSA-p2f4-r6v6-j797, CVE-2026-54673): 1 high each. **Correction:** an earlier version of this row called both build-time only. Per the advisory text, GHSA-7g7r-gx96-252g concerns the `AppImage` that `app-builder-lib` produces: its launch script can add the current directory to the library search path, so a planted shared library could be loaded by the shipped app. GHSA-p2f4-r6v6-j797 is a credential leak on redirects in the publish/updater HTTP code; the app does not depend on `electron-updater`. | High | Luca Bonetti | Fixed by [PR #36](https://github.com/lucabonne/kinevium-workbench/pull/36) (commit `b1f9f97`, `electron-builder` 25.1.8 to 26.18.0). Only `app-builder-lib` 26.18.0 and `builder-util-runtime` 9.7.0 remain. The `AppRun` of the new x64 AppImage uses `${LD_LIBRARY_PATH:+:${LD_LIBRARY_PATH}}`, so it adds no empty entry. L4 reports no advisory and `pnpm dist` completes. | Resolved (PR #36, `b1f9f97`) | 2026-12-22 |
| SEC-011 | pnpm audit, L1, `bf6a169` | Moderate build-tooling advisories via `electron-builder`: `glob` GHSA-3g3m-2fjr-6pw4, `minimatch` GHSA-g3hv-75wg-m249 and GHSA-c859-jr93-m5j4. | Moderate | Luca Bonetti | Fixed by [PR #36](https://github.com/lucabonne/kinevium-workbench/pull/36) (commit `b1f9f97`, `electron-builder` 25.1.8 to 26.18.0). `glob` 10 is gone and `minimatch` 11 is forced with `pnpm.overrides`. L4 reports no advisory and `pnpm dist` completes. | Resolved (PR #36, `b1f9f97`) | 2026-12-22 |
| SEC-012 | pnpm audit, L3, PR #31 head `f75d0e6` | The lockfile of Dependabot PR #31 brought back old `electron-builder` packages with known advisories. | Info | Luca Bonetti | PR #31 was closed without merging. Dependabot opened [PR #37](https://github.com/lucabonne/kinevium-workbench/pull/37) instead. It is closed too: [PR #41](https://github.com/lucabonne/kinevium-workbench/pull/41) replaced it and is merged. | Closed | 2026-12-22 |
| SEC-013 | pnpm audit, L1, `bf6a169` | `plist` 3.1.1 (GHSA-rwwr-mcmf-whxp, CVE-2026-124078): uncontrolled recursion in the binary property-list parser (denial of service). Reached only via `electron-builder` packaging dependencies (`@electron/osx-sign`, `@electron/universal`, `dmg-license`). Patched in `>=5.0.1`. | High | Luca Bonetti | Fixed by [PR #36](https://github.com/lucabonne/kinevium-workbench/pull/36) (commit `b1f9f97`, `electron-builder` 25.1.8 to 26.18.0). `plist` 5 is forced with `pnpm.overrides`. macOS packaging, the only user of it, is not a target and was not tried. L4 reports no advisory and `pnpm dist` completes. | Resolved (PR #36, `b1f9f97`) | 2026-12-22 |
| SEC-014 | CodeQL (GitHub default setup), PR #38 head `a1b7828` | The `Analyze` jobs for Python, JavaScript/TypeScript and Actions passed. Luca Bonetti read the alert list on 2026-12-22 and reported that it is empty. | None | Luca Bonetti | No action. CodeQL runs on every pull request. | Closed (no finding) | 2026-12-22 |
| SEC-015 | Phase 0 audit, `b042a21` | A prepared Git repository could run commands through the hardened reader. | Critical | Davide Martinelli | Fixed by [PR #38](https://github.com/lucabonne/kinevium-workbench/pull/38): repository config is never loaded. Not reachable in the product, which does not open workspaces yet. | Resolved (PR #38, `875943f`) | 2026-12-22 |
| SEC-016 | Phase 0 audit, `b042a21` | A sandbox grant for a folder exposed the excluded files inside it. | High | Davide Martinelli | Fixed by [PR #38](https://github.com/lucabonne/kinevium-workbench/pull/38): excluded entries are hidden. No production caller. | Resolved (PR #38, `875943f`) | 2026-12-22 |
| SEC-017 | Phase 0 audit, `b042a21` | A folder that replaced a trusted one could inherit its trust. | High | Davide Martinelli | Fixed by [PR #38](https://github.com/lucabonne/kinevium-workbench/pull/38): the identity includes the creation time. No production caller. | Resolved (PR #38, `875943f`) | 2026-12-22 |
| SEC-018 | Phase 0 audit, `b042a21` | The app requested a spell-check dictionary from Google at every start. | Moderate | Luca Bonetti | Fixed by [PR #39](https://github.com/lucabonne/kinevium-workbench/pull/39). `app/e2e/network.e2e.mjs` reads Chromium's network log. | Resolved (PR #39, `68ea1e3`) | 2026-12-22 |
| SEC-019 | Second Phase 0 audit, `826a62b` | A prepared Git repository could make the hardened reader return files of another repository on the same disk, through `objects/info/alternates` or links in its object store. | High | Davide Martinelli | Fixed in the change that added this row. Such repositories are refused (KL-23). No production caller. | Resolved | 2026-12-22 |
| SEC-020 | Second Phase 0 audit, `826a62b` | A diff showed an excluded file when a folder name ended in " b" and the rule named the exact path. Raw `rev-parse` also revealed the object ID of excluded files. | Moderate | Davide Martinelli | Fixed in the change that added this row. Diff headers are parsed without guessing, and raw revisions may not name paths. No production caller. | Resolved | 2026-12-22 |
| SEC-021 | Second Phase 0 audit, `826a62b` | A new writer silently took over the lock of a crashed one, without the reconciliation D42 requires. | Moderate | Davide Martinelli | Fixed in the change that added this row. `acquire()` raises `StaleLockError` until the operation is reconciled. No production caller. | Resolved | 2026-12-22 |
| SEC-022 | Second Phase 0 audit, `826a62b` | The agent accepted `NaN` as a timestamp, which passes every freshness check. Only a paired peer could send it, and replay detection still applied. | Low | Davide Martinelli | Fixed in the change that added this row. Timestamps must be finite numbers. `serve` does not exist yet. | Resolved | 2026-12-22 |
| SEC-023 | Second Phase 0 audit, `826a62b` | Overlapping starts left an extra core process running until the app closed, and a core that exited early could raise an uncaught error in the main process. | Low | Luca Bonetti | Fixed in the change that added this row. Only the latest start may launch a core, and pipe errors are handled. | Resolved | 2026-12-22 |
| SEC-024 | Threat model check before sign-off, `9d91ef1` | The Git reader checked exclusions against today's working tree. If an excluded folder such as `.ssh` had since been replaced with a link to an allowed folder, `read_blob` and `diff` returned its files from older commits, and `list_tree` and `rev_parse` revealed their names or object IDs. | Moderate | Davide Martinelli | Fixed in the change that added this row. The path recorded in the commit must be allowed as written, and the check of the working tree still applies. No production caller. | Resolved | 2026-12-24 |
| SEC-025 | Review of PR #66, `8c6dfc9` | The exclusion filter stopped matching at a line break, which Linux allows in names. A path such as `a<line break>b/.ssh/config` passed the default rules, so the file broker allowed it on every channel. Topic, parameter and log rules had the same gap. The Git reader refuses such names, and the sandbox hides `.ssh` and `.aws` with its own check. | Moderate | Davide Martinelli | Fixed in the change that added this row. Wildcards now match line breaks. No production caller. | Resolved | 2026-12-25 |

## Accepted findings: classification (design §23.3)

Luca Bonetti and Davide Martinelli accepted these classes on 2026-12-23.

| Finding | Class | Rationale | Retest condition | Tracking issue |
| --- | --- | --- | --- | --- |
| **SEC-003** | S3 | Licence notice on dev or optional-compat dependencies; no runtime or security effect. | Re-run the Python licence scan when either package changes, or before it is redistributed. | This register |
| **SEC-004** | S3 | Notice obligation only while `numpy` is not redistributed. | Before any wheel or image bundles `numpy`: check the notices are included. | This register |

## Counts at 2026-12-22 (PR #36)

Distinct advisories in open findings (SEC-012 described another branch and is closed). No CodeQL alert is open (SEC-014).

| Severity | Open or pending | Notes |
| --- | --- | --- |
| Critical | 0 | |
| High | 0 | |
| Moderate | 0 | |
| Low | 0 | |
| Notices (licence) | 2 | SEC-003, SEC-004 |

Summary: no known npm or Python advisory is open. Before PR #36, `main` had 1 critical, 24 high and 6 moderate advisories, all through `electron-builder` 25.1.8. The CI npm audit step now fails on critical and high advisories.

## Maintenance

- Update this file whenever a scan produces a new critical or high finding, and when a decision is made. Record the decision, the decider and the date in the "Remediation or residual-risk decision" column.
- The `Security` workflow fails if this file is missing or has no table rows (`findings-register` job).
