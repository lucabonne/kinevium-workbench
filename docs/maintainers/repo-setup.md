# Repository setup (maintainers)

The repository `lucabonne/kinevium-workbench` already exists and is public. This page records the baseline configuration and the open **P0-04** checklist (design v0.13 §19.1: "Record MIT authorship, locked builds, DCO, PR checks and phase milestones. Verify the rules with a throwaway PR in a test repository."; scenario E01; workflow in §15.5).

Items marked **Owner action** need the repository owner (Luca Bonetti, `lucabonne`) because they require repository-admin or account-level rights.

## P0-04 checklist

| Item | Status | Who |
|---|---|---|
| MIT licence and authorship recorded (`LICENSE`, README, `mkdocs.yml`) | Done | Maintainers |
| Locked builds (`uv.lock`, `app/pnpm-lock.yaml`; `uv sync --locked`, `pnpm install --frozen-lockfile`) | Done | Maintainers |
| Collaborator `DottorBooom` with write access | Check in Settings → Collaborators | **Owner action** |
| Squash-only merges, PR title as commit message (section 3) | Done (verified through the API on 22 Dec 2026) | **Owner action** |
| Install the DCO GitHub App (https://github.com/apps/dco/installations/new) | Done (21 Dec 2026, reported by the owner); the `DCO` check reports on new pushes | **Owner action** |
| Apply `.github/rulesets/main.json` (section 4), after the DCO App is installed and the required checks exist on `main` | Done: ruleset 30155399 `Protect main` is active; required checks verified against the file on 21 Dec 2026 | **Owner action** |
| PR checks: `ci-ok`, `DCO`, `Validate PR title`, `security-ok` | Required by the live ruleset (verified 21 Dec 2026) | Maintainers |
| Actions pinned to commits (`tests/maintainers/test_workflow_pins.py`) | Done in the workflows; also turn on **Settings → Actions → General → Require actions to be pinned to a full-length commit SHA** | **Owner action** |
| Create the `KINEVIUM` Projects v2 board | Pending | **Owner action** |
| Phase milestones `Phase 0` to `Phase 8`, labels and Phase 0 issues (`scripts/create_issues.sh`) | Done (verified through the API on 22 Dec 2026) | Maintainers (milestones need write access) |
| Verify the rules with a **throwaway PR in a test repository** (unsigned commit is blocked, bad title is blocked, failing check blocks merge, force-push and deletion are refused) | Check detection done; see the [E01 evidence record](evidence/p0-04-e01.md). Merge blocking was seen on PR #36 while jobs had failed; force-push and deletion refusal are still to confirm on this repository | Maintainers; ruleset is an **owner action** |
| Name check (§18.1) | Pending; see the [name check record](name-check.md). The repository is already public, so this is the immediate priority | Maintainers |

## 1. Name check

Complete the [name check record](name-check.md): TMview, `KINEVIUM` and close spellings (KINEVIA, KINEVIO, KINEVIUM ROBOTICS), **Nice classes 9 and 42**, territories **EU and Italy**.

## 2. Collaborator

```bash
gh api -X PUT repos/lucabonne/kinevium-workbench/collaborators/DottorBooom -f permission=push
```

## 3. Merge settings: squash only, PR title as commit message

```bash
gh repo edit lucabonne/kinevium-workbench \
  --enable-squash-merge --enable-merge-commit=false --enable-rebase-merge=false \
  --delete-branch-on-merge
gh api -X PATCH repos/lucabonne/kinevium-workbench \
  -f squash_merge_commit_title=PR_TITLE -f squash_merge_commit_message=PR_BODY
```

## 4. Protect `main` with a ruleset

Install the **DCO** GitHub App first (https://github.com/apps/dco/installations/new) so its check exists. Then:

```bash
gh api -X POST repos/lucabonne/kinevium-workbench/rulesets --input .github/rulesets/main.json
```

The ruleset requires a PR, the `ci-ok`, `DCO`, `Validate PR title` and `security-ok` checks, squash merge only, and blocks force-push and deletion. No review is required (self-merge is allowed).

If the API rejects a field, create it in **Settings → Rules → Rulesets** with the same rules.

## 5. Security features

**Settings → Code security**, enable:

- Private vulnerability reporting
- Dependabot alerts and security updates (version updates come from `.github/dependabot.yml`)
- Secret scanning + **push protection**
- Code scanning → **CodeQL** default setup (Python, JavaScript/TypeScript, Actions)

## 6. Board, milestones, labels and Phase 0 issues

```bash
gh auth refresh -s project      # needed once for Projects
./scripts/create_issues.sh lucabonne/kinevium-workbench
```

The script creates the labels, milestones `Phase 0` … `Phase 8`, the Phase 0 issues and a Projects board named **KINEVIUM**. Creating the board is an owner action; if the script cannot create it, create it in the GitHub UI.

## 7. GitHub Pages (docs)

**Settings → Pages → Source: GitHub Actions.** The `docs` workflow publishes on every push to `main`.

## 8. Lockfiles

`app/pnpm-lock.yaml` and `uv.lock` are committed, and CI installs from them (`uv sync --locked`, `pnpm install --frozen-lockfile`). Several dependencies have newer major versions available (e.g. Vite); let Dependabot propose those upgrades as separate PRs rather than mixing them into feature work.

## 5. Check required checks on open PRs

`scripts/check_required_checks.py` compares the required checks in `.github/rulesets/main.json`
with what each open PR reported, and names any check that is missing or not green. It works
before the ruleset is applied and is how a removed or renamed required check shows up (E01):

```bash
python3 scripts/check_required_checks.py lucabonne/kinevium-workbench
```
