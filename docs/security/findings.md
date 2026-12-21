# Security findings register

This register tracks findings from automated scanning and reviews. It implements the rule in the design document (section 15.4) that every finding has an owner, a severity and either a remediation or an explicit residual-risk decision.

**Status of this register:** updated against `main` at `bf6a169` (Phase 0, issue #18, checklist item 7). Owners are **proposed** by the section 15.5 team split (app, Electron and npm: Luca Bonetti; Python, ROS and agent: Davide Martinelli). **Proposed - maintainers confirm.** The section 23.3 classes below are proposals too. Entries marked "pending maintainer decision" have not been decided by anyone yet.

## Sources

| Ref | Source |
| --- | --- |
| S1 | GitHub Actions `Security` workflow, run `50899183128` on `main`, commit `bf6a169` (2026-12-21). Jobs: Secret scanning `157114941310`, Python vuln + licence scan `157114941808`, App npm vuln + licence scan `157114941752`, SBOM generation `157114941949`, security-ok `157115329066`. All concluded `success` (the npm audit step is report-only). |
| L1 | Local audit of `bf6a169`, 2026-12-21. App: `cd app && pnpm install --frozen-lockfile && pnpm audit --json` (pnpm 9.15.0, Node 22.23.5): pnpm totals critical=1, high=24, moderate=8, low=0; counting distinct advisories gives 1 critical, 24 high and 6 moderate (31 in total; the moderate difference is one entry per affected package version or path). Python: `uv sync --locked`, `uv export --all-groups --frozen`, `uvx pip-audit -r <export> --no-deps --disable-pip --strict`: no known vulnerabilities. |
| L2 | Local run of the workflow's npm licence inventory step on `bf6a169`. |
| L3 | Local `pnpm audit --json` of the `app/package.json` and `app/pnpm-lock.yaml` of open Dependabot PR #31 at head `f75d0e6`, in a scratch directory. |

## Register

Severity is the scanner's severity. "Proposed owner" is a proposal only.

| ID | Source (tool, run, commit) | Finding | Severity | Proposed owner (proposed - maintainers confirm) | Remediation or residual-risk decision | Status | Date |
| --- | --- | --- | --- | --- | --- | --- | --- |
| SEC-001 | gitleaks 8.30.1, S1 job 157114941310, `bf6a169` | No leaks found (17 commits scanned, redacted output). | None | Luca Bonetti | No action. Continue per-PR scanning. | Closed (no finding) | 2026-12-21 |
| SEC-002 | pip-audit, S1 job 157114941808 and L1, `bf6a169` | No known vulnerabilities in the locked Python dependencies (all groups, `--no-deps --disable-pip --strict`). | None | Davide Martinelli | No action. Re-run weekly via the scheduled workflow. | Closed (no finding) | 2026-12-21 |
| SEC-003 | Python licence scan, S1 job 157047641430 (passed), L2 (details), `87e02d4` | Strong-copyleft violations: 0. Review entries: `apsw` (zlib or any OSI licence, verified), `pathspec` (MPL-2.0, dev-only transitive of mypy, unmodified). | Low (notice) | Davide Martinelli | Residual risk proposed as acceptable: both are dev or optional-compat dependencies, not redistributed. Maintainers confirm. | Proposed - pending maintainer confirmation | 2026-12-21 |
| SEC-004 | Python licence scan, L2 (Python 3.10 environment), `87e02d4`; fix in commit `4435abc` | `numpy 2.2.6` (via `rosbags`, compat group, Python 3.10 only) bundles GPL-3.0-with-GCC-exception and LGPL-2.1-or-later runtime notices in its 48 KB `License` prose. Reported as a redistribution notice, not a licence violation. | Low (notice) | Davide Martinelli | Residual risk proposed as acceptable while numpy is a dev/compat-only dependency. Revisit before shipping any wheel or image that bundles numpy: include the notices. | Proposed - pending maintainer confirmation | 2026-12-21 |
| SEC-005 | npm licence inventory, S1 job 157114941752 (passed), L2, `bf6a169` | 380 packages scanned locally: runtime strong-copyleft 0, dev/transitive strong-copyleft 0, unknown licences 0. Largest groups: MIT (281), ISC (57), Apache-2.0 (14), BSD-3-Clause (10). | None | Luca Bonetti | No action. | Closed (no finding) | 2026-12-21 |
| SEC-006 | CycloneDX SBOM, S1 job 157114941949, `bf6a169` | SBOMs generated and validated: Python 29 components (`uv.lock` export), app 444 components (`pnpm-lock.yaml`, syft 1.58.0). Uploaded as artifact `sbom-cyclonedx`. | None | Davide Martinelli (Python), Luca Bonetti (app) | No action. SBOM publication format for releases is a later-phase item. | Closed (no finding) | 2026-12-21 |
| SEC-007 | pnpm audit, L1, `bf6a169` | `tar` (npm `node-tar`) 6.2.1, reached only via `electron-builder` 25.1.8 (`app-builder-lib`, `@electron/rebuild`, `node-gyp`): critical GHSA-23hp-3jrh-7fpw (CVE-2026-59873, decompression/parse DoS), plus 21 high advisories (hardlink and symlink path traversal, file overwrite, DoS; e.g. GHSA-34x7-hfp2-rc4v, GHSA-8qq5-rm4j-mr97, GHSA-83g3-92jg-28cx) and 3 moderate. Patched versions are up to `>=8.0.2`. | Critical | Luca Bonetti | Pending maintainer decision. Suggested: upgrade `electron-builder` and/or add a `pnpm.overrides` entry forcing `tar >= 8.0.2`, then check `@electron/rebuild`/`node-gyp` still work. Not applied or tested here; Dependabot PR #31 does not clear it (SEC-012). Exposure: build toolchain only, on machines that run it; not in the shipped app. Maintainers should confirm that no untrusted archive is extracted by it. The audit step stays report-only. | Open - pending maintainer decision | 2026-12-21 |
| SEC-008 | pnpm audit on `87e02d4`; fix verified by L1 on `bf6a169` | `electron` 33.4.11 (runtime): 12 high, 25 moderate and 9 low advisories. | High | Luca Bonetti | Fixed by PR #22 (commit `b59fb40`, `electron` 33.4.11 to `^42.11.16`). L1 reports no `electron` advisory; the `app` CI job (157114959447, includes the Electron launch test) passed on `bf6a169`. | Resolved (PR #22, `b59fb40`) | 2026-12-21 |
| SEC-009 | pnpm audit on `87e02d4`; fix verified by L1 on `bf6a169` | `extract-zip` 2.0.1 (via `electron`): 2 high advisories (GHSA-jmr9-qjv8-65gv, GHSA-7pqw-9j4j-h8q3), symlink path traversal and arbitrary file write. | High | Luca Bonetti | Fixed by PR #22 (commit `b59fb40`): the lockfile no longer contains `extract-zip`, and L1 reports no advisory for it. | Resolved (PR #22, `b59fb40`) | 2026-12-21 |
| SEC-010 | pnpm audit, L1, `bf6a169` | `app-builder-lib` 25.1.8 (GHSA-7g7r-gx96-252g, CVE-2026-54672) and `builder-util-runtime` 9.2.10 (GHSA-p2f4-r6v6-j797, CVE-2026-54673): 1 high each. **Correction:** an earlier version of this row called both build-time only. Per the advisory text, GHSA-7g7r-gx96-252g concerns the `AppImage` that `app-builder-lib` produces: its launch script can add the current directory to the library search path, so a planted shared library could be loaded by the shipped app. GHSA-p2f4-r6v6-j797 is a credential leak on redirects in the publish/updater HTTP code; the app does not depend on `electron-updater`. | High | Luca Bonetti | Pending maintainer decision. Suggested: upgrade `electron-builder` so that `app-builder-lib >= 26.15.0` and `builder-util-runtime >= 9.7.0` are the only copies, and inspect the generated `AppRun`. Do not distribute an AppImage built with the current lockfile. PR #31 still resolves the old copies (SEC-012). | Open - pending maintainer decision | 2026-12-21 |
| SEC-011 | pnpm audit, L1, `bf6a169` | Moderate build-tooling advisories via `electron-builder`: `glob` GHSA-3g3m-2fjr-6pw4, `minimatch` GHSA-g3hv-75wg-m249 and GHSA-c859-jr93-m5j4. | Moderate | Luca Bonetti | Residual risk proposed as acceptable until `electron-builder` is upgraded (build-time only). Maintainers confirm. | Proposed - pending maintainer confirmation | 2026-12-21 |
| SEC-012 | pnpm audit, L3, PR #31 head `f75d0e6` | With the lockfile of open Dependabot PR #31 the audit reports critical=1, high=46, moderate=10 (pnpm totals). It still contains `tar` 6.2.1, `app-builder-lib` 25.1.8, `builder-util-runtime` 9.2.10 and `plist` 3.1.1, adds `tar` 7.5.24 advisories and one `semver` moderate. Counts depend on the advisory database date. | Info | Luca Bonetti | Input to SEC-007, SEC-010 and SEC-013: PR #31 as it stands clears none of them. | Open - information | 2026-12-21 |
| SEC-013 | pnpm audit, L1, `bf6a169` | `plist` 3.1.1 (GHSA-rwwr-mcmf-whxp, CVE-2026-124078): uncontrolled recursion in the binary property-list parser (denial of service). Reached only via `electron-builder` packaging dependencies (`@electron/osx-sign`, `@electron/universal`, `dmg-license`). Patched in `>=5.0.1`. | High | Luca Bonetti | Pending maintainer decision. Suggested: upgrade with `electron-builder`, or a `pnpm.overrides` entry after checking compatibility with a major version jump. Not applied or tested here. | Open - pending maintainer decision | 2026-12-21 |

## Open findings: proposed classification (design §23.3)

Every class in this table is a proposal. No maintainer has accepted a class or a limitation.

| Finding | Proposed class | Rationale | Retest condition | Tracking issue |
| --- | --- | --- | --- | --- |
| **SEC-003** | S3 | Licence notice on dev or optional-compat dependencies; no runtime or security effect. | Re-run the Python licence scan when either package changes, or before it is redistributed. | To be created by maintainers |
| **SEC-004** | S3 | Notice obligation only while `numpy` is not redistributed. | Before any wheel or image bundles `numpy`: check the notices are included. | To be created by maintainers |
| **SEC-007** | S2 | `tar` is used at build time only, through `electron-builder`; it does not touch a runtime security boundary. It blocks AppImage packaging (`pnpm dist`) until fixed or explicitly accepted, not Phase 0 operations. Reclassify if the toolchain is found to extract untrusted archives. | `pnpm audit` reports no `tar` advisory and `pnpm dist` completes. | To be created by maintainers |
| **SEC-010** | S0 for an AppImage (`app-builder-lib`); S2 for `builder-util-runtime` | A distributed AppImage could run a planted library (unauthorised execution), so the AppImage release path must stay disabled. No AppImage has been released, so there is no current exposure. `builder-util-runtime` is publish-time tooling that this project does not configure with credentials. | `pnpm audit` reports neither advisory, and the `AppRun` of a newly built AppImage has no empty `LD_LIBRARY_PATH` component when launched with the variable unset. | To be created by maintainers |
| **SEC-011** | S3 | Build-time denial of service or pattern-matching defects over the project's own build configuration; no runtime effect. S3 is the closest §23.3 class. | `pnpm audit` reports no `glob` or `minimatch` advisory. | To be created by maintainers |
| **SEC-012** | S3 | Information about a proposed upgrade; not a defect on `main`. | Re-audit PR #31's current head before merging it. | To be created by maintainers |
| **SEC-013** | S3 | Parser denial of service in macOS signing and DMG packaging dependencies; the only packaging target is a Linux AppImage and the app does not ship `plist`. S3 is the closest §23.3 class. | `pnpm audit` reports no `plist` advisory. | To be created by maintainers |

## Counts at 2026-12-21 (`bf6a169`)

Distinct advisories in open findings on `main` (SEC-012 describes another branch and is not counted).

| Severity | Open or pending | Notes |
| --- | --- | --- |
| Critical | 1 | SEC-007 (`tar`) |
| High | 24 | SEC-007 (21 `tar`), SEC-010 (2 builder packages), SEC-013 (1 `plist`) |
| Moderate | 6 | SEC-007 (3 `tar`), SEC-011 (3 build tooling) |
| Low | 0 | |
| Notices (licence) | 2 | SEC-003, SEC-004 |

Summary: the `electron` and `extract-zip` findings (SEC-008, SEC-009) are resolved. All open advisories enter through `electron-builder` 25.1.8 in the app's development dependencies. One of them (SEC-010) affects the AppImage that the tool would produce, not only the build machine. The CI audit step is report-only until the maintainers decide.

## Maintenance

- Update this file whenever a scan produces a new critical or high finding, and when a decision is made. Record the decision, the decider and the date in the "Remediation or residual-risk decision" column.
- The `Security` workflow fails if this file is missing or has no table rows (`findings-register` job).
