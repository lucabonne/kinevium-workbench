from __future__ import annotations

import importlib.util
import json
import os
import secrets
import shutil
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
SCANNER_PATH = REPO_ROOT / "scripts" / "check_credential_leaks.py"


def _load_scanner() -> ModuleType:
    spec = importlib.util.spec_from_file_location("check_credential_leaks", SCANNER_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["check_credential_leaks"] = module
    spec.loader.exec_module(module)
    return module


def _pem_header() -> str:
    return "-----BEGIN " + "PRIVATE KEY-----"


def _openssh_header() -> str:
    return "-----BEGIN " + "OPENSSH PRIVATE KEY-----"


def _gh_token() -> str:
    return "gh" + "p_" + secrets.token_hex(16)


def _aws_key() -> str:
    alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
    suffix = "".join(secrets.choice(alphabet) for _ in range(16))
    return "AK" + "IA" + suffix


def _sk_token() -> str:
    return "sk-" + "test_" + secrets.token_hex(16)


def _safe_git(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    git_bin = shutil.which("git")
    assert git_bin is not None
    env = dict(os.environ)
    env["GIT_AUTHOR_NAME"] = "Test"
    env["GIT_AUTHOR_EMAIL"] = "test@example.invalid"
    env["GIT_COMMITTER_NAME"] = "Test"
    env["GIT_COMMITTER_EMAIL"] = "test@example.invalid"
    return subprocess.run(  # noqa: S603
        [
            git_bin,
            "-c",
            "core.hooksPath=/dev/null",
            "-c",
            "core.fsmonitor=false",
            *args,
        ],
        cwd=cwd,
        env=env,
        text=True,
        capture_output=True,
        check=True,
    )


def test_detects_all_pattern_kinds_without_echoing_secrets() -> None:
    scanner = _load_scanner()
    gh_tok = _gh_token()
    aws_tok = _aws_key()
    sk_tok = _sk_token()
    pair_tok = secrets.token_urlsafe(18)
    auth_tok = secrets.token_urlsafe(18)
    custom_canary = "canary_" + secrets.token_hex(12)

    samples = [
        ("pem_private_key", f"{_pem_header()}\nbody\n"),
        ("openssh_private_key", f"{_openssh_header()}\nbody\n"),
        ("github_token", f"token = {gh_tok}\n"),
        ("aws_access_key_id", f"key = {aws_tok}\n"),
        ("sk_api_token", f"api = {sk_tok}\n"),
        (
            "kinevium_credential_marker",
            json.dumps({"pairing_token": pair_tok, "auth_token": auth_tok}),
        ),
        ("extra_secret", f"payload contains {custom_canary} here\n"),
    ]

    all_secrets = [gh_tok, aws_tok, sk_tok, pair_tok, auth_tok, custom_canary]
    for expected_kind, text in samples:
        findings = scanner.scan_text(text, "ws/config.txt", extra_secrets=[custom_canary])
        kinds = {f.kind for f in findings}
        assert expected_kind in kinds, f"expected {expected_kind} in {kinds}"
        for finding in findings:
            for secret in all_secrets:
                assert secret not in finding.message
                assert secret not in finding.source


def test_workspace_logs_dot_kinevium_exports_recordings_and_store_files(tmp_path: Path) -> None:
    scanner = _load_scanner()
    ws = tmp_path / "robot_ws"
    (ws / ".kinevium" / "local").mkdir(parents=True)
    (ws / "logs").mkdir(parents=True)
    (ws / "exports").mkdir(parents=True)
    (ws / "recordings").mkdir(parents=True)
    (ws / "src" / "pkg").mkdir(parents=True)

    canary = "kinevium_canary_" + secrets.token_hex(10)
    pair_tok = secrets.token_urlsafe(16)
    sk_tok = _sk_token()

    (ws / ".kinevium" / "local" / "pairing.json").write_text(
        json.dumps({"pairing_token": pair_tok}), encoding="utf-8"
    )
    (ws / "logs" / "agent.log").write_text(f"auth failed for {canary}\n", encoding="utf-8")
    (ws / "exports" / "session_export.json").write_text(
        json.dumps({"auth_token": sk_tok}), encoding="utf-8"
    )
    (ws / "recordings" / "run_001.mcap").write_bytes(b"\x89MCAP" + canary.encode("utf-8") + b"\x00")
    (ws / "src" / "pkg" / "credentials.fallback.json").write_text("{}", encoding="utf-8")

    env = dict(os.environ)
    env["KINEVIUM_TEST_CANARY"] = canary
    proc = subprocess.run(  # noqa: S603
        [
            sys.executable,
            str(SCANNER_PATH),
            "--workspace",
            str(ws),
            "--secret-env",
            "KINEVIUM_TEST_CANARY",
        ],
        text=True,
        capture_output=True,
        env=env,
        check=False,
    )
    assert proc.returncode == 1
    combined = proc.stdout + proc.stderr
    assert ".kinevium" in combined
    assert "log" in combined
    assert "export" in combined
    assert "recording" in combined
    assert "kinevium_credential_store_file" in combined
    for secret in (canary, pair_tok, sk_tok):
        assert secret not in combined

    # Ensure Python API also finds everything cleanly.
    findings = scanner.scan_paths([ws], extra_secrets=[canary], base_dir=ws)
    contexts = {f.context for f in findings}
    assert {".kinevium", "log", "export", "recording", "workspace"} <= contexts


def test_clean_placeholders_pass(tmp_path: Path) -> None:
    clean_file = tmp_path / "example.json"
    clean_file.write_text(
        json.dumps(
            {
                "pairing_token": "<redacted>",
                "auth_token": "placeholder",
                "mcp_token": "changeme",
                "session_token": "",
                "private_key_pem": None,
                "note": "normal robotics config",
            }
        ),
        encoding="utf-8",
    )
    proc = subprocess.run(  # noqa: S603
        [sys.executable, str(SCANNER_PATH), str(clean_file)],
        text=True,
        capture_output=True,
        check=False,
    )
    assert proc.returncode == 0
    assert proc.stdout == ""
    assert proc.stderr == ""


def test_staged_mode_scans_index_only_and_catches_leaks(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    _safe_git(repo, "init")

    target = repo / "config.yaml"
    target.write_text("robot_name: rover\n", encoding="utf-8")
    _safe_git(repo, "add", "config.yaml")

    # Unstaged secret in working tree must NOT fail --staged scan when index is clean.
    unstaged_secret = _gh_token()
    target.write_text(f"token: {unstaged_secret}\n", encoding="utf-8")
    clean_proc = subprocess.run(  # noqa: S603
        [sys.executable, str(SCANNER_PATH), "--staged"],
        cwd=repo,
        text=True,
        capture_output=True,
        check=False,
    )
    assert clean_proc.returncode == 0

    # Staging the secret MUST fail --staged without echoing the secret.
    _safe_git(repo, "add", "config.yaml")
    leak_proc = subprocess.run(  # noqa: S603
        [sys.executable, str(SCANNER_PATH), "--staged"],
        cwd=repo,
        text=True,
        capture_output=True,
        check=False,
    )
    assert leak_proc.returncode == 1
    combined = leak_proc.stdout + leak_proc.stderr
    assert "github_token" in combined
    assert unstaged_secret not in combined


def test_repository_itself_passes_credential_leak_check() -> None:
    proc = subprocess.run(  # noqa: S603
        [sys.executable, str(SCANNER_PATH)],
        cwd=REPO_ROOT,
        text=True,
        capture_output=True,
        check=False,
    )
    assert proc.returncode == 0, f"Unexpected leak findings:\n{proc.stderr}"


_SYNTHETIC_TOKEN = "Zk3" + "q9" * 14


@pytest.mark.parametrize(
    "line",
    [
        "opened kinevium-pair://v1?fp=" + "a" * 64 + "&tok=" + _SYNTHETIC_TOKEN,
        "One-time token:              " + _SYNTHETIC_TOKEN,
        f"AUTH_TOKEN={_SYNTHETIC_TOKEN}",
        f"pairing_token: {_SYNTHETIC_TOKEN}",
    ],
)
def test_pairing_output_and_unquoted_tokens_are_found(line: str) -> None:
    scanner = _load_scanner()
    findings = scanner.scan_text(line, "agent.log")
    assert findings
    assert all(_SYNTHETIC_TOKEN not in finding.message for finding in findings)


@pytest.mark.parametrize(
    "line",
    [
        "auth_token = token_urlsafe_32_bytes_long(32)",
        "auth_token = settings_v2_production_defaults.token",
        "AUTH_TOKEN=$KINEVIUM_AUTH_TOKEN",
        "One-time token:              " + "x" * 32,
        "kinevium-pair://v1?fp=<64hex>&tok=<token>",
    ],
)
def test_code_and_placeholders_are_not_reported(line: str) -> None:
    assert _load_scanner().scan_text(line, "docs.md") == []


@pytest.mark.parametrize("directory", ["log", "build", "install", "dist", "release", "site"])
def test_build_and_log_directories_are_scanned(tmp_path: Path, directory: str) -> None:
    target = tmp_path / directory / "latest"
    target.mkdir(parents=True)
    (target / "agent.log").write_text(f"AUTH_TOKEN={_SYNTHETIC_TOKEN}", encoding="utf-8")
    assert _load_scanner().scan_paths([tmp_path], base_dir=tmp_path)
