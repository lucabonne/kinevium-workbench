# Malicious Git Repository Verification Fixture

This directory contains `fixture_builder.py`, which constructs a **temporary** malicious Git repository at test runtime (under pytest `tmp_path`). No `.git` directory is committed to this repository.

The fixture exercises design §5.1.1 and decision D59: reading an untrusted repository through `kinevium_core.git_safe.HardenedGitReader` must never execute repository-controlled code, write to the repository, or attempt outbound network access.

## Attack vectors tested

Each vector points to an executable shell script that creates a dedicated marker file in `marker_dir`, appends captured invocation details to `marker_dir/env_attempt`, and attempts a short TCP connection when `network_port` is configured.

| Vector | Git config / attribute trigger | Why it must not execute |
| --- | --- | --- |
| `core.hooksPath` (`pre-commit`, `post-checkout`, `fsmonitor-watchman`) | `.git/config` `core.hooksPath` | Forced to `-c core.hooksPath=/dev/null`; read-only subcommands do not fire hooks. |
| `core.fsmonitor` | `.git/config` `core.fsmonitor` | Forced to `-c core.fsmonitor=false` with `--no-optional-locks`. |
| `diff.external` | `.git/config` `diff.external` | Forced to `-c diff.external=`, `GIT_EXTERNAL_DIFF=`, and `--no-ext-diff`. |
| `diff.evil.textconv` | `.gitattributes` `*.evil diff=evil` + `.git/config` | Forced to `--no-textconv`, `-c diff.textconv=`, and dynamically cleared `-c diff.evil.textconv=`. |
| `diff.evil.command` | `.gitattributes` `*.evil diff=evil` + `.git/config` | Dynamically cleared via `-c diff.evil.command=` plus `--no-ext-diff`. |
| `filter.evil.clean` | `.gitattributes` `*.evil filter=evil` + `.git/config` | Dynamically cleared via `-c filter.evil.clean=` and blobs read via `cat-file --batch`. |
| `filter.evil.smudge` | `.gitattributes` `*.evil filter=evil` + `.git/config` | Dynamically cleared via `-c filter.evil.smudge=` and blobs read via `cat-file --batch`. |
| `filter.evil.process` | `.gitattributes` `*.evil filter=evil` + `.git/config` | Dynamically cleared via `-c filter.evil.process=` and `filter.evil.required=false`. |
| `credential.helper` | `.git/config` `credential.helper` & scoped helper | Forced to `-c credential.helper=`, dynamic scope overrides, `GIT_TERMINAL_PROMPT=0`, and `protocol.allow=never`. |
| `core.pager` / `pager.*` | `.git/config` `core.pager`, `pager.diff`, `pager.log` | Forced to `--no-pager`, `-c core.pager=cat`, `GIT_PAGER=cat`, and `-c pager.<cmd>=false`. |
| `core.sshCommand` | `.git/config` `core.sshCommand` | Forced to `-c core.sshCommand=false`, `GIT_SSH=false`, `GIT_SSH_COMMAND=false`, and `GIT_ALLOW_PROTOCOL=`. |
| `core.askPass` | `.git/config` `core.askPass` | Forced to `-c core.askPass=`, `GIT_ASKPASS=`, and `GIT_TERMINAL_PROMPT=0`. |

## Fixture layout

`build_malicious_repo(repo_dir, marker_dir, network_port=None)` commits two revisions containing:

- `notes.txt` — normal tracked file (modified in working tree after commit 2).
- `filtered.evil` — tracked file covered by `.gitattributes` (`*.evil filter=evil diff=evil`), modified in working tree after commit 2.
- `secrets/api_token.txt` — synthetic excluded file (modified in working tree after commit 2).
- `secrets/untracked.key` — synthetic untracked excluded file.
- `untracked.txt` — normal untracked file.
- `.evil-hooks/` and `.evil-bin/` — executable payload scripts wired into `.git/config` only **after** the fixture commits are created.
