# Repository setup (maintainers)

One-time steps to publish this skeleton as `kinevium-workbench`. Replace `<owner>` with Luca's GitHub username.

## 0. Before the first public commit: name check

Search **TMview** (https://www.tmdn.org/tmview/) for `KINEVIUM` and close spellings (KINEVIA, KINEVIO, KINEVIUM ROBOTICS) in **Nice classes 9 and 42**, territories **EU and Italy**. Record the date and result in `docs/design.md` §18.1.

## 1. Create the repository and push the skeleton

```bash
cd kinevium-workbench
git init -b main
git add .
git commit -s -m "chore: initial repository skeleton"
gh repo create kinevium-workbench --public --source . --push \
  --description "KINEVIUM — Open-source robotics workspace for ROS 2."
```

Then fill in the placeholders:

```bash
grep -rl "<owner>" . --exclude-dir=.git | xargs sed -i "s/<owner>/YOUR_USERNAME/g"
```

## 2. Collaborator

```bash
gh api -X PUT repos/<owner>/kinevium-workbench/collaborators/DottorBooom -f permission=push
```

## 3. Merge settings: squash only, PR title as commit message

```bash
gh repo edit <owner>/kinevium-workbench \
  --enable-squash-merge --enable-merge-commit=false --enable-rebase-merge=false \
  --delete-branch-on-merge
gh api -X PATCH repos/<owner>/kinevium-workbench \
  -f squash_merge_commit_title=PR_TITLE -f squash_merge_commit_message=PR_BODY
```

## 4. Protect `main` with a ruleset

Install the **DCO** GitHub App first (https://github.com/apps/dco) so its check exists. Then:

```bash
gh api -X POST repos/<owner>/kinevium-workbench/rulesets --input .github/rulesets/main.json
```

The ruleset requires a PR, the `ci-ok`, `DCO` and `Validate PR title` checks, squash merge only, and blocks force-push and deletion. No review is required (self-merge is allowed).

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
./scripts/create_issues.sh <owner>/kinevium-workbench
```

The script creates the labels, milestones `Phase 0` … `Phase 8`, the Phase 0 issues and a Projects board named **KINEVIUM**.

## 7. GitHub Pages (docs)

**Settings → Pages → Source: GitHub Actions.** The `docs` workflow publishes on every push to `main`.

## 8. Lockfiles

The skeleton already includes `app/pnpm-lock.yaml` and `uv.lock`, so CI installs from them from the first run. Several dependencies have newer major versions available (e.g. Vite); let Dependabot propose those upgrades as separate PRs rather than mixing them into feature work.
