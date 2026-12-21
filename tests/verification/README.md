# Verification cases

Security and correctness cases that must keep failing closed:

- `git_malicious_repo/`: repository with hooks, clean/smudge filters, textconv, external diff and `core.fsmonitor` set to commands that would create a marker file. The hardened Git wrapper must read it without creating the marker (design §5.1.1).
- `launch_marker/`: launch file that creates a marker if executed. Static handling must never run it, and evaluation happens only inside `bwrap` after trust, grant and approval (design §22 E05; `core/kinevium_core/test/test_launch_marker.py`).
- Identity and duplicate-name scenarios, permission/approval binding, Git conflict and recovery cases, schema migrations.
