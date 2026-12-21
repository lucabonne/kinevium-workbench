# Verification cases

Security and correctness cases that must keep failing closed:

- `git_malicious_repo/`: repository with hooks, clean/smudge filters, textconv, external diff and `core.fsmonitor` set to commands that would create a marker file. The hardened Git wrapper must read it without creating the marker (design §5.1.1).
- Identity and duplicate-name scenarios, permission/approval binding, Git conflict and recovery cases, schema migrations.
