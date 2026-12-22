"""Unit and real-isolation tests for the deny-by-default ``bwrap`` sandbox prototype."""

from __future__ import annotations

import errno
import json
import os
import socket
import stat
import threading
from pathlib import Path
from typing import Any

import pytest

from kinevium_core.sandbox import (
    SandboxOutputLimitError,
    SandboxPolicy,
    SandboxPolicyError,
    SandboxTimeoutError,
    SandboxUnavailableError,
    build_bwrap_argv,
    evaluate_launch_json,
    probe_bwrap_isolation,
    run_sandboxed,
    verify_mount_snapshot,
)

# Prefer system Python because /usr is mounted read-only inside the sandbox. Resolve it:
# on some hosts /usr/bin/python3 links through /etc/alternatives, which is not mounted.
SANDBOX_PYTHON = os.path.realpath("/usr/bin/python3")

# Everything ``bwrap --dev`` creates; see the sandbox module docstring.
MINIMAL_DEV_NODES = {
    "core",
    "fd",
    "full",
    "null",
    "ptmx",
    "pts",
    "random",
    "shm",
    "stderr",
    "stdin",
    "stdout",
    "tty",
    "urandom",
    "zero",
}


def _make_fake_bwrap(tmp_path: Path, *, probe_exit: int, probe_stderr: str = "") -> Path:
    script = tmp_path / "fake_bwrap"
    script.write_text(
        "#!/bin/sh\n"
        'if [ "$1" = "--version" ]; then\n'
        '  echo "bubblewrap 0.9.0-fake"\n'
        "  exit 0\n"
        "fi\n"
        'if [ "$1" = "--help" ]; then\n'
        '  echo "    --size BYTES"\n'
        '  echo "    --disable-userns"\n'
        "  exit 0\n"
        "fi\n" + (f'echo "{probe_stderr}" >&2\n' if probe_stderr else "") + f"exit {probe_exit}\n",
        encoding="utf-8",
    )
    script.chmod(0o755)
    return script


def _bwrap_unavailable(reason: str) -> None:
    """Skip locally, but FAIL where CI declares bwrap isolation mandatory."""
    msg = f"Real bwrap isolation unavailable on this host: {reason}"
    if os.environ.get("KINEVIUM_REQUIRE_BWRAP") == "1":
        pytest.fail(f"KINEVIUM_REQUIRE_BWRAP=1 but isolation is unavailable: {reason}")
    pytest.skip(msg)


def _make_logging_fake_bwrap(tmp_path: Path, *, help_text: str) -> tuple[Path, Path]:
    log = tmp_path / "argv.log"
    script = tmp_path / "fake_bwrap_log"
    script.write_text(
        "#!/bin/sh\n"
        'if [ "$1" = "--version" ]; then echo "bubblewrap 0.0-fake"; exit 0; fi\n'
        f'if [ "$1" = "--help" ]; then printf "%s\\n" "{help_text}"; exit 0; fi\n'
        f'echo "$@" >> "{log}"\n'
        "exit 0\n",
        encoding="utf-8",
    )
    script.chmod(0o755)
    return script, log


def _ro_bind_pairs(argv: list[str]) -> list[tuple[str, str]]:
    pairs: list[tuple[str, str]] = []
    idx = 0
    while idx < len(argv):
        if argv[idx] == "--":
            break
        if argv[idx] == "--ro-bind":
            pairs.append((argv[idx + 1], argv[idx + 2]))
            idx += 3
            continue
        idx += 1
    return pairs


def _bind_pairs(argv: list[str]) -> list[tuple[str, str]]:
    pairs: list[tuple[str, str]] = []
    idx = 0
    while idx < len(argv):
        if argv[idx] == "--":
            break
        if argv[idx] in {"--bind", "--bind-try", "--dev-bind", "--dev-bind-try"}:
            pairs.append((argv[idx + 1], argv[idx + 2]))
            idx += 3
            continue
        idx += 1
    return pairs


# ---------------------------------------------------------------------------
# Always-run unit tests (independent of host user namespace support)
# ---------------------------------------------------------------------------


def test_argv_audit_deny_by_default(tmp_path: Path) -> None:
    granted = tmp_path / "launch.py"
    granted.write_text("print('hi')\n", encoding="utf-8")
    policy = SandboxPolicy(
        granted_ro_paths=(granted,),
        allowed_roots=(tmp_path,),
        writable_tmpfs_bytes=8 * 1024 * 1024,
        env_allowlist={"PATH": "/usr/bin:/bin", "ROS_DISTRO": "jazzy"},
    )
    argv, snapshot = build_bwrap_argv(
        policy,
        [SANDBOX_PYTHON, str(granted)],
        "/usr/bin/bwrap",
        supports_tmpfs_size=True,
        supports_disable_userns=True,
    )

    assert "--unshare-all" in argv
    assert "--unshare-user" in argv
    assert "--disable-userns" in argv
    assert "--share-net" not in argv
    assert "--clearenv" in argv
    assert "--die-with-parent" in argv
    assert "--new-session" in argv
    assert "--cap-drop" in argv
    assert argv[argv.index("--cap-drop") + 1] == "ALL"
    assert "--dev" in argv and argv[argv.index("--dev") + 1] == "/dev"
    assert "--proc" in argv and argv[argv.index("--proc") + 1] == "/proc"
    assert "--size" in argv and argv[argv.index("--size") + 1] == str(8 * 1024 * 1024)
    assert "--tmpfs" in argv and argv[argv.index("--tmpfs") + 1] == "/tmp"  # noqa: S108
    assert "--chdir" in argv and argv[argv.index("--chdir") + 1] == "/tmp"  # noqa: S108

    assert [argv[i + 1] for i, a in enumerate(argv) if a == "--remount-ro"] == ["/dev", "/"]
    assert "--dev-bind" not in argv

    ro_binds = _ro_bind_pairs(argv)
    assert ("/", "/") not in ro_binds
    assert all(src != "/" and dst != "/" for src, dst in ro_binds)
    assert all(src != "/home" and src != "/root" for src, _dst in ro_binds)
    assert (str(granted.resolve()), str(granted.resolve())) in ro_binds
    assert _bind_pairs(argv) == []

    # Snapshot contains exact (path, st_dev, st_ino) for every bound/symlinked path.
    assert any(entry[0] == granted.resolve() for entry in snapshot)
    for path, dev, ino in snapshot:
        st = os.stat(path, follow_symlinks=False)
        assert (dev, ino) == (st.st_dev, st.st_ino)


@pytest.mark.parametrize(
    "bad_mount",
    [
        Path("/"),
        Path("/home"),
        Path("/root"),
        Path("/etc"),
        Path("/etc/shadow"),
        Path("/var"),
        Path("/tmp"),  # noqa: S108 - verifying host /tmp is rejected
        Path("/proc"),
        Path("/sys"),
        Path("/dev"),
    ],
)
def test_rejects_forbidden_runtime_mounts(bad_mount: Path) -> None:
    policy = SandboxPolicy(runtime_ro_mounts=(bad_mount,))
    with pytest.raises(SandboxPolicyError):
        build_bwrap_argv(policy, ["/bin/true"], "/usr/bin/bwrap")


@pytest.mark.parametrize(
    "bad_grant",
    [
        Path("/"),
        Path("/home"),
        Path("/home/alice"),
        Path("/root"),
        Path("/etc/shadow"),
        Path("/home/alice/.ssh/id_rsa"),
        Path("/home/alice/.ssh/id_test"),
        Path("/home/alice/.gnupg/secring.gpg"),
        Path("/home/alice/.aws/credentials"),
        Path("/home/alice/.local/share/kinevium/creds.json"),
        Path("/srv/project/.env"),
        Path("/srv/project/.env.local"),
        Path("/srv/project/server.key"),
        Path("/srv/project/client.pem"),
        Path("/srv/project/id_ed25519"),
        Path("/srv/project/.netrc"),
        Path("/srv/project/.git-credentials"),
        Path("/srv/allowed/../escape.py"),
        Path("relative/path.py"),
    ],
)
def test_rejects_forbidden_or_sensitive_granted_paths(bad_grant: Path) -> None:
    policy = SandboxPolicy(granted_ro_paths=(bad_grant,))
    with pytest.raises(SandboxPolicyError):
        build_bwrap_argv(policy, ["/bin/true"], "/usr/bin/bwrap")


def test_rejects_host_home_dir_directly() -> None:
    policy = SandboxPolicy(granted_ro_paths=(Path.home(),))
    with pytest.raises(SandboxPolicyError):
        build_bwrap_argv(policy, ["/bin/true"], "/usr/bin/bwrap")


def test_rejects_symlink_escaping_allowed_roots(tmp_path: Path) -> None:
    allowed = tmp_path / "allowed"
    allowed.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    secret = outside / "secret.txt"
    secret.write_text("secret\n", encoding="utf-8")
    escape_link = allowed / "escape.txt"
    escape_link.symlink_to(secret)

    policy = SandboxPolicy(
        granted_ro_paths=(escape_link,),
        allowed_roots=(allowed,),
    )
    with pytest.raises(SandboxPolicyError, match="escapes allowed_roots"):
        build_bwrap_argv(policy, ["/bin/true"], "/usr/bin/bwrap")


def test_rejects_hardlinked_granted_file_by_default(tmp_path: Path) -> None:
    original = tmp_path / "orig.py"
    original.write_text("x = 1\n", encoding="utf-8")
    hardlink = tmp_path / "link.py"
    os.link(original, hardlink)

    policy = SandboxPolicy(granted_ro_paths=(hardlink,), allowed_roots=(tmp_path,))
    with pytest.raises(SandboxPolicyError, match="Hardlinked"):
        build_bwrap_argv(policy, ["/bin/true"], "/usr/bin/bwrap")


@pytest.mark.parametrize(
    "bad_env_key",
    [
        "GITHUB_TOKEN",
        "API_KEY",
        "AWS_SECRET_ACCESS_KEY",
        "DB_PASSWORD",
        "AUTH_HEADER",
        "LD_PRELOAD",
        "UNLISTED_CUSTOM_VAR",
    ],
)
def test_rejects_secret_and_unlisted_env_vars(bad_env_key: str) -> None:
    policy = SandboxPolicy(env_allowlist={bad_env_key: "super-secret-value"})
    with pytest.raises(SandboxPolicyError) as exc_info:
        build_bwrap_argv(policy, ["/bin/true"], "/usr/bin/bwrap")
    assert "super-secret-value" not in str(exc_info.value)


def test_fails_closed_when_bwrap_missing(tmp_path: Path) -> None:
    marker = tmp_path / "should_not_exist"
    missing_bin = str(tmp_path / "nonexistent-bwrap")
    probe = probe_bwrap_isolation(missing_bin)
    assert probe.available is False
    assert "not found" in probe.reason

    policy = SandboxPolicy()
    with pytest.raises(SandboxUnavailableError, match="not found"):
        run_sandboxed(
            policy,
            [SANDBOX_PYTHON, "-c", f"open({str(marker)!r}, 'w').write('ran')"],
            bwrap_bin=missing_bin,
        )
    assert not marker.exists()


def test_fails_closed_when_probe_fails(tmp_path: Path) -> None:
    marker = tmp_path / "should_not_exist"
    fake = _make_fake_bwrap(
        tmp_path,
        probe_exit=1,
        probe_stderr="bwrap: Creating new namespace failed: Operation not permitted",
    )
    probe = probe_bwrap_isolation(str(fake))
    assert probe.available is False
    assert probe.bwrap_version == "bubblewrap 0.9.0-fake"
    assert "Operation not permitted" in probe.reason

    with pytest.raises(SandboxUnavailableError, match="Operation not permitted"):
        run_sandboxed(
            SandboxPolicy(),
            [SANDBOX_PYTHON, "-c", f"open({str(marker)!r}, 'w').write('ran')"],
            bwrap_bin=str(fake),
        )
    assert not marker.exists()


def test_toctou_swap_detection_direct_and_pre_spawn(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    granted = tmp_path / "launch.py"
    granted.write_text("x = 1\n", encoding="utf-8")
    policy = SandboxPolicy(granted_ro_paths=(granted,), allowed_roots=(tmp_path,))
    argv, snapshot = build_bwrap_argv(policy, [SANDBOX_PYTHON, str(granted)], "/usr/bin/bwrap")

    # Replace file with a new inode after argv construction.
    replacement = tmp_path / "replacement.py"
    replacement.write_text("x = 2\n", encoding="utf-8")
    os.replace(replacement, granted)

    with pytest.raises(SandboxPolicyError, match="TOCTOU"):
        verify_mount_snapshot(snapshot)

    # Also verify run_sandboxed aborts before spawning when snapshot mismatches.
    from kinevium_core.sandbox import bwrap as bwrap_mod

    probe_ok = bwrap_mod.BwrapProbeResult(
        available=True,
        reason="ok",
        bwrap_path="/usr/bin/bwrap",
        bwrap_version="0.9.0",
    )
    spawned = False

    def _forbid_popen(*args: Any, **kwargs: Any) -> Any:
        nonlocal spawned
        spawned = True
        raise AssertionError("Popen must not run after TOCTOU mismatch")

    monkeypatch.setattr(bwrap_mod, "probe_bwrap_isolation", lambda _bin=None: probe_ok)
    monkeypatch.setattr(bwrap_mod, "build_bwrap_argv", lambda *a, **kw: (argv, snapshot))
    monkeypatch.setattr(bwrap_mod.subprocess, "Popen", _forbid_popen)

    with pytest.raises(SandboxPolicyError, match="TOCTOU"):
        run_sandboxed(policy, [SANDBOX_PYTHON, str(granted)])
    assert spawned is False

    # Symlink swap detection when path is in ro_bind_sources.
    symlink_target = tmp_path / "target.py"
    symlink_target.write_text("x = 3\n", encoding="utf-8")
    granted.unlink()
    granted.symlink_to(symlink_target)
    st = os.stat(granted, follow_symlinks=False)
    assert stat.S_ISLNK(st.st_mode)
    with pytest.raises(SandboxPolicyError, match="symlink"):
        verify_mount_snapshot(
            [(granted, st.st_dev, st.st_ino)],
            ro_bind_sources={granted},
        )


def test_evaluate_launch_json_validation(monkeypatch: pytest.MonkeyPatch) -> None:
    from kinevium_core.sandbox import bwrap as bwrap_mod

    policy = SandboxPolicy(max_output_bytes=128)

    # Valid JSON object.
    monkeypatch.setattr(
        bwrap_mod,
        "run_sandboxed",
        lambda *a, **kw: bwrap_mod.SandboxResult(0, b'{"nodes": ["talker"]}', b"", "0.9.0"),
    )
    assert evaluate_launch_json(policy, [SANDBOX_PYTHON]) == {"nodes": ["talker"]}

    # Malformed JSON.
    monkeypatch.setattr(
        bwrap_mod,
        "run_sandboxed",
        lambda *a, **kw: bwrap_mod.SandboxResult(0, b"{not json", b"", "0.9.0"),
    )
    with pytest.raises(SandboxPolicyError, match="not valid JSON"):
        evaluate_launch_json(policy, [SANDBOX_PYTHON])

    # Non-object JSON (list).
    monkeypatch.setattr(
        bwrap_mod,
        "run_sandboxed",
        lambda *a, **kw: bwrap_mod.SandboxResult(0, b'["a", "b"]', b"", "0.9.0"),
    )
    with pytest.raises(SandboxPolicyError, match="JSON object"):
        evaluate_launch_json(policy, [SANDBOX_PYTHON])

    # Non-finite JSON constant (NaN).
    monkeypatch.setattr(
        bwrap_mod,
        "run_sandboxed",
        lambda *a, **kw: bwrap_mod.SandboxResult(0, b'{"x": NaN}', b"", "0.9.0"),
    )
    with pytest.raises(SandboxPolicyError, match="Non-standard JSON"):
        evaluate_launch_json(policy, [SANDBOX_PYTHON])

    # Oversized stdout.
    monkeypatch.setattr(
        bwrap_mod,
        "run_sandboxed",
        lambda *a, **kw: bwrap_mod.SandboxResult(0, b" " * 200, b"", "0.9.0"),
    )
    with pytest.raises(SandboxOutputLimitError):
        evaluate_launch_json(policy, [SANDBOX_PYTHON])

    # Non-zero exit code.
    monkeypatch.setattr(
        bwrap_mod,
        "run_sandboxed",
        lambda *a, **kw: bwrap_mod.SandboxResult(2, b"", b"boom", "0.9.0"),
    )
    with pytest.raises(SandboxPolicyError, match="exited with code 2"):
        evaluate_launch_json(policy, [SANDBOX_PYTHON])


def test_probe_records_and_passes_disable_userns_when_supported(tmp_path: Path) -> None:
    fake, log = _make_logging_fake_bwrap(
        tmp_path, help_text="    --size BYTES\n    --disable-userns"
    )
    probe = probe_bwrap_isolation(str(fake))
    assert probe.available, probe.reason
    assert probe.supports_disable_userns is True
    assert "--disable-userns" in log.read_text(encoding="utf-8").split()


def test_probe_records_and_omits_disable_userns_when_unsupported(tmp_path: Path) -> None:
    # bwrap < 0.8 (Ubuntu 22.04 ships 0.6.1): no --disable-userns, flag must not be passed.
    fake, log = _make_logging_fake_bwrap(tmp_path, help_text="    --size BYTES")
    probe = probe_bwrap_isolation(str(fake))
    assert probe.available, probe.reason
    assert probe.supports_disable_userns is False
    assert "--disable-userns" not in log.read_text(encoding="utf-8").split()


# ---------------------------------------------------------------------------
# Real bwrap execution tests (report exact diagnostic if host blocks userns)
# ---------------------------------------------------------------------------


def test_real_bwrap_probe_and_isolation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    probe = probe_bwrap_isolation()
    print(
        f"\n[bwrap probe] available={probe.available} version={probe.bwrap_version!r} "
        f"path={probe.bwrap_path!r} "
        f"apparmor_restrict_unprivileged_userns={probe.apparmor_restrict_unprivileged_userns!r} "
        f"supports_tmpfs_size={probe.supports_tmpfs_size} "
        f"supports_disable_userns={probe.supports_disable_userns} "
        f"reason={probe.reason!r}"
    )

    if not probe.available:
        # Explicitly verify fail-closed behavior when host cannot provide isolation.
        marker = tmp_path / "unsandboxed_ran"
        with pytest.raises(SandboxUnavailableError) as exc_info:
            run_sandboxed(
                SandboxPolicy(),
                [SANDBOX_PYTHON, "-c", f"open({str(marker)!r}, 'w').write('bad')"],
            )
        assert probe.reason in str(exc_info.value)
        assert not marker.exists()
        _bwrap_unavailable(probe.reason)

    # Set up workspace layout with granted dir, ungranted sibling, and escaping symlink.
    granted_dir = tmp_path / "granted"
    granted_dir.mkdir()
    granted_file = granted_dir / "launch.py"
    granted_file.write_text("# granted fixture\n", encoding="utf-8")

    sibling_secret = tmp_path / "sibling_secret.txt"
    sibling_secret.write_text("TOP_SECRET_SIBLING\n", encoding="utf-8")

    escape_link = granted_dir / "escape_link.txt"
    escape_link.symlink_to(sibling_secret)

    # Create synthetic credential paths under a fake HOME for negative visibility checks.
    fake_home = tmp_path / "fake_home"
    ssh_dir = fake_home / ".ssh"
    kinevium_dir = fake_home / ".local" / "share" / "kinevium"
    ssh_dir.mkdir(parents=True)
    kinevium_dir.mkdir(parents=True)
    ssh_key = ssh_dir / "id_test"
    ssh_key.write_text("PRIVATE-KEY-TEST\n", encoding="utf-8")
    creds_file = kinevium_dir / "creds"
    creds_file.write_text("CREDENTIAL-TEST\n", encoding="utf-8")

    # Start a live loopback TCP server on the host.
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.bind(("127.0.0.1", 0))
    server.listen(1)
    server.settimeout(5.0)
    host_port = server.getsockname()[1]
    accepted = threading.Event()

    def _accept_loop() -> None:
        try:
            conn, _addr = server.accept()
            accepted.set()
            conn.close()
        except OSError:
            pass

    thread = threading.Thread(target=_accept_loop, daemon=True)
    thread.start()

    # Open an extra inheritable file descriptor and set a host secret environment variable.
    env_sentinel = "HOST-ENV-VALUE-DO-NOT-LEAK"
    monkeypatch.setenv("KINEVIUM_HOST_SECRET_TOKEN", env_sentinel)
    r_fd, w_fd = os.pipe()
    os.write(w_fd, b"SECRET_FD_DATA")
    os.close(w_fd)
    os.set_inheritable(r_fd, True)

    try:
        policy = SandboxPolicy(
            granted_ro_paths=(granted_dir,),
            allowed_roots=(granted_dir,),
            writable_tmpfs_bytes=8 * 1024 * 1024,
            env_allowlist={"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"},
            timeout_s=10.0,
            max_output_bytes=65_536,
            memory_limit_bytes=512 * 1024 * 1024,
            cpu_limit_s=5,
            nofile_limit=64,
        )

        code = f"""
import errno, json, os, socket

report = {{}}
# 1. Granted file readable and read-only.
with open({str(granted_file)!r}, "r", encoding="utf-8") as f:
    report["granted_content"] = f.read()
try:
    with open({str(granted_file)!r}, "a", encoding="utf-8") as f:
        f.write("mutated")
    report["write_error"] = None
except OSError as exc:
    report["write_error"] = exc.errno

# 2. Ungranted sibling file NOT visible.
report["sibling_exists"] = os.path.exists({str(sibling_secret)!r})

# 3. Credential paths NOT visible.
report["ssh_exists"] = os.path.exists({str(ssh_key)!r})
report["kinevium_creds_exists"] = os.path.exists({str(creds_file)!r})
report["real_home_ssh_exists"] = os.path.exists({str(Path.home() / ".ssh")!r})
report["etc_shadow_exists"] = os.path.exists("/etc/shadow")

# 4. Symlink inside granted dir pointing to ungranted host file cannot read target.
try:
    with open({str(escape_link)!r}, "r", encoding="utf-8") as f:
        report["escape_read"] = f.read()
except OSError as exc:
    report["escape_read"] = None
    report["escape_errno"] = exc.errno

# 5. Live loopback TCP server on host unreachable inside sandbox.
try:
    sock = socket.create_connection(("127.0.0.1", {host_port}), timeout=2.0)
    sock.close()
    report["net_connected"] = True
except OSError as exc:
    report["net_connected"] = False
    report["net_errno"] = exc.errno

# 6. Host secret env var NOT visible.
report["env_keys"] = sorted(os.environ.keys())
report["secret_env_present"] = "KINEVIUM_HOST_SECRET_TOKEN" in os.environ

# 7. Extra inheritable FD NOT visible.
try:
    os.fstat({r_fd})
    report["fd_leaked"] = True
except OSError as exc:
    report["fd_leaked"] = False
    report["fd_errno"] = exc.errno

# 8. Private /tmp is writable.
with open("/tmp/sandbox_scratch.txt", "w", encoding="utf-8") as f:
    f.write("ok")
report["tmp_writable"] = os.path.exists("/tmp/sandbox_scratch.txt")

# 9. Minimal top-level entries only.
report["root_entries"] = sorted(os.listdir("/"))

print(json.dumps(report))
"""
        report = evaluate_launch_json(policy, [SANDBOX_PYTHON, "-c", code])
    finally:
        os.close(r_fd)
        server.close()
        thread.join(timeout=1.0)

    assert report["granted_content"] == "# granted fixture\n"
    assert report["write_error"] in {errno.EROFS, errno.EACCES}
    assert report["sibling_exists"] is False
    assert report["ssh_exists"] is False
    assert report["kinevium_creds_exists"] is False
    assert report["real_home_ssh_exists"] is False
    assert report["etc_shadow_exists"] is False
    assert report["escape_read"] is None
    assert report["escape_errno"] == errno.ENOENT
    assert report["net_connected"] is False
    assert accepted.is_set() is False
    assert report["secret_env_present"] is False
    assert set(report["env_keys"]) <= {"LANG", "PATH", "PWD"}
    assert "LANG" in report["env_keys"] and "PATH" in report["env_keys"]
    assert report["fd_leaked"] is False
    assert report["tmp_writable"] is True
    assert "home" not in report["root_entries"]
    assert "root" not in report["root_entries"]
    assert "etc" not in report["root_entries"]


def test_real_bwrap_timeout_and_output_limit() -> None:
    probe = probe_bwrap_isolation()
    if not probe.available:
        _bwrap_unavailable(probe.reason)

    timeout_policy = SandboxPolicy(timeout_s=0.4, max_output_bytes=4096)
    with pytest.raises(SandboxTimeoutError):
        run_sandboxed(
            timeout_policy,
            [SANDBOX_PYTHON, "-c", "import time; time.sleep(10)"],
        )

    output_policy = SandboxPolicy(timeout_s=5.0, max_output_bytes=1024)
    with pytest.raises(SandboxOutputLimitError):
        run_sandboxed(
            output_policy,
            [SANDBOX_PYTHON, "-c", "import sys; sys.stdout.write('A' * 100000)"],
        )


def test_real_bwrap_evaluate_launch_json_roundtrip(tmp_path: Path) -> None:
    probe = probe_bwrap_isolation()
    if not probe.available:
        _bwrap_unavailable(probe.reason)

    payload = {"schema_version": 1, "nodes": ["talker", "listener"]}
    data_file = tmp_path / "launch_meta.json"
    data_file.write_text(json.dumps(payload), encoding="utf-8")

    policy = SandboxPolicy(
        granted_ro_paths=(data_file,),
        allowed_roots=(tmp_path,),
    )
    result = evaluate_launch_json(
        policy,
        [
            SANDBOX_PYTHON,
            "-c",
            f"import sys; sys.stdout.write(open({str(data_file)!r}).read())",
        ],
    )
    assert result == payload


def test_real_bwrap_single_file_grant_and_minimal_dev(tmp_path: Path) -> None:
    probe = probe_bwrap_isolation()
    if not probe.available:
        _bwrap_unavailable(probe.reason)

    workspace = tmp_path / "ws"
    workspace.mkdir()
    selected = workspace / "selected.launch.py"
    selected.write_text("# selected\n", encoding="utf-8")
    sibling = workspace / "sibling.txt"
    sibling.write_text("SIBLING\n", encoding="utf-8")
    outside = tmp_path / "outside.txt"
    outside.write_text("OUTSIDE\n", encoding="utf-8")
    escape = workspace / "escape.txt"
    escape.symlink_to(outside)

    policy = SandboxPolicy(granted_ro_paths=(selected,), allowed_roots=(selected,))
    code = f"""
import json, os, stat

def attempt(path, mode="r"):
    try:
        with open(path, mode) as f:
            return f.read() if mode == "r" else "ok"
    except OSError as exc:
        return exc.errno

report = {{
    "selected": attempt({str(selected)!r}),
    "parent": os.listdir({str(workspace)!r}),
    "grandparent": os.listdir({str(tmp_path)!r}),
    "sibling": attempt({str(sibling)!r}),
    "escape_present": os.path.lexists({str(escape)!r}),
    "escape": attempt({str(escape)!r}),
    "outside": attempt({str(outside)!r}),
    "dev": os.listdir("/dev"),
    "pts": os.listdir("/dev/pts"),
    "shm": os.listdir("/dev/shm"),
    "char": [n for n in os.listdir("/dev") if stat.S_ISCHR(os.lstat("/dev/" + n).st_mode)],
    "block": [n for n in os.listdir("/dev") if stat.S_ISBLK(os.lstat("/dev/" + n).st_mode)],
    "kcore": attempt("/dev/core"),
    "writes": {{p: attempt(p, "w") for p in ("/x", "/dev/x", "/dev/shm/x")}},
    "dev_null_write": attempt("/dev/null", "w"),
    "tmp_write": attempt("/tmp/x", "w"),
}}
print(json.dumps(report))
"""
    report = evaluate_launch_json(policy, [SANDBOX_PYTHON, "-c", code])

    assert report["selected"] == "# selected\n"
    assert report["parent"] == [selected.name]
    assert report["grandparent"] == [workspace.name]
    assert report["sibling"] == errno.ENOENT
    assert report["escape_present"] is False
    assert report["escape"] == errno.ENOENT
    assert report["outside"] == errno.ENOENT
    assert set(report["dev"]) == MINIMAL_DEV_NODES
    assert not {"sda", "sda1", "vda", "mem", "kmem", "kmsg", "port"} & set(report["dev"])
    assert set(report["char"]) == {"full", "null", "random", "tty", "urandom", "zero"}
    assert report["block"] == []
    assert report["pts"] == ["ptmx"]
    assert report["shm"] == []
    assert isinstance(report["kcore"], int) or report["kcore"] == ""
    assert set(report["writes"].values()) == {errno.EROFS}, report["writes"]
    assert report["dev_null_write"] == "ok"
    assert report["tmp_write"] == "ok"


def test_symlink_to_a_credential_file_is_refused(tmp_path: Path) -> None:
    """The resolved target decides, not the harmless name that was requested."""
    target = tmp_path / "id_ed25519"
    target.write_text("synthetic\n", encoding="utf-8")
    link = tmp_path / "notes.txt"
    link.symlink_to(target)
    with pytest.raises(SandboxPolicyError, match="Sensitive resolved granted path"):
        build_bwrap_argv(
            SandboxPolicy(granted_ro_paths=(link,)), ["/usr/bin/true"], "/usr/bin/bwrap"
        )


def _workspace_with_secrets(root: Path) -> list[str]:
    """Create a workspace holding one canary per kind of file that must stay hidden."""
    (root / "launch").mkdir(parents=True)
    (root / "launch" / "robot.launch.py").write_text("VISIBLE\n", encoding="utf-8")
    hidden = {
        ".env": "CANARY_ENV",
        "launch/.env.local": "CANARY_NESTED_ENV",
        "keys/server.key": "CANARY_KEY",
        ".ssh/config": "CANARY_SSH",
        ".git/config": "CANARY_GIT",
        "private/plan.txt": "CANARY_POLICY",
    }
    for name, canary in hidden.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"{canary}\n", encoding="utf-8")
    (root / "outside.txt").write_text("CANARY_HARDLINK\n", encoding="utf-8")
    os.link(root / "outside.txt", root / "launch" / "hardlink.txt")
    (root / "launch" / "alias.txt").symlink_to(root / ".env")
    return [*hidden.values(), "CANARY_HARDLINK"]


def test_real_bwrap_directory_grant_hides_excluded_entries(tmp_path: Path) -> None:
    """T-005: granting a folder must not expose the secrets inside it."""
    probe = probe_bwrap_isolation()
    if not probe.available:
        _bwrap_unavailable(probe.reason)
    ws = tmp_path / "ws"
    canaries = _workspace_with_secrets(ws)
    listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    listener.bind(str(ws / "agent.sock"))
    listener.listen(1)

    script = """
import json, os, socket, sys
root, found, readable = sys.argv[1], "", []
for base, _dirs, names in os.walk(root):
    for name in names:
        path = os.path.join(base, name)
        try:
            with open(path) as handle:
                found += handle.read()
            readable.append(os.path.relpath(path, root))
        except OSError:
            pass
client = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
try:
    client.connect(os.path.join(root, "agent.sock"))
    connected = True
except OSError:
    connected = False
writable = []
for name in ("keys", ".ssh", ".git", "private", "launch"):
    try:
        open(os.path.join(root, name, "new"), "w").close()
        writable.append(name)
    except OSError:
        pass
print(json.dumps({"text": found, "readable": readable, "sock": connected, "writable": writable}))
"""
    # An overlapping second grant must not uncover what the first one hides.
    policy = SandboxPolicy(
        granted_ro_paths=(ws, ws / "launch"),
        is_excluded=lambda path: path.name == "private",
    )
    try:
        result = run_sandboxed(policy, [SANDBOX_PYTHON, "-I", "-c", script, str(ws)])
    finally:
        listener.close()
    assert result.returncode == 0, result.stderr
    seen = json.loads(result.stdout)
    assert "VISIBLE" in seen["text"]
    assert [canary for canary in canaries if canary in seen["text"]] == []
    assert seen["readable"] == ["launch/robot.launch.py"]
    assert seen["sock"] is False
    assert seen["writable"] == []

    # Positive control: the canaries are readable outside the sandbox.
    assert (ws / ".env").read_text(encoding="utf-8") == "CANARY_ENV\n"


def test_excluded_or_oversized_grants_are_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ws = tmp_path / "ws"
    ws.mkdir()
    for index in range(5):
        (ws / f"{index}.key").write_text("synthetic\n", encoding="utf-8")

    def build(**extra: Any) -> None:
        policy = SandboxPolicy(granted_ro_paths=(ws,), **extra)
        build_bwrap_argv(policy, ["/usr/bin/true"], "/usr/bin/bwrap")

    build()
    with pytest.raises(SandboxPolicyError, match="excluded by policy"):
        build(is_excluded=lambda path: path == ws)
    with monkeypatch.context() as patch:
        patch.setattr("kinevium_core.sandbox.bwrap._MAX_SCANNED_ENTRIES", 4)
        with pytest.raises(SandboxPolicyError, match="grant a narrower path"):
            build()
    monkeypatch.setattr("kinevium_core.sandbox.bwrap._MAX_HIDDEN_PATHS", 4)
    with pytest.raises(SandboxPolicyError, match="grant a narrower path"):
        build()
