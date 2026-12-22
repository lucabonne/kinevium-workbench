"""CLI tests for kinevium-agent pair and serve subcommands."""

from __future__ import annotations

import asyncio
import faulthandler
import logging
import os
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from kinevium_agent import cli
from kinevium_agent.certs import CertStore
from kinevium_agent.cli import main
from kinevium_agent.compat import CompatVersionError
from kinevium_agent.pairing import MtlsServer, open_mtls_session
from kinevium_agent.protocol import NegotiationResult, ProtocolEnvelope


@pytest.fixture(autouse=True)
def _test_watchdog() -> Iterator[None]:
    """Fail fast with a Python traceback if a CLI pairing test stalls."""
    faulthandler.dump_traceback_later(15.0, repeat=False, exit=True)
    try:
        yield
    finally:
        faulthandler.cancel_dump_traceback_later()


def test_pair_refuses_non_interactive_output(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    state_dir = tmp_path / "non_tty_state"
    monkeypatch.setattr("sys.stdout.isatty", lambda: False)
    assert main(["pair", "--state-dir", str(state_dir)]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "interactive terminal" in captured.err
    assert "token" not in captured.err.lower()
    assert not state_dir.exists()


def test_serve_not_implemented() -> None:
    assert main(["serve"]) == 2


def test_command_required() -> None:
    with pytest.raises(SystemExit):
        main([])


def test_cli_fails_closed_on_incompatible_runtime(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def _boom() -> None:
        raise CompatVersionError("Unsupported websockets version '99.0'")

    monkeypatch.setattr(cli, "verify_runtime_versions", _boom)
    monkeypatch.setattr("sys.stdout.isatty", lambda: True)
    assert main(["pair"]) == 1
    err_pair = capsys.readouterr().err
    assert "99.0" in err_pair

    assert main(["serve"]) == 1
    err_serve = capsys.readouterr().err
    assert "99.0" in err_serve


def test_pair_interactive_prints_secrets_only_to_stdout(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
    tmp_path: Path,
) -> None:
    state_dir = tmp_path / "tty_state"
    monkeypatch.setattr("sys.stdout.isatty", lambda: True)
    caplog.set_level(logging.DEBUG)

    rc = main(
        [
            "pair",
            "--state-dir",
            str(state_dir),
            "--host",
            "127.0.0.1",
            "--port",
            "0",
            "--window-s",
            "1",
        ]
    )
    # Exits 1 when the 1s window expires without a client pairing.
    assert rc == 1
    captured = capsys.readouterr()
    assert "SHA-256 fingerprint (hex):" in captured.out
    assert "SHA-256 fingerprint (colon):" in captured.out
    assert "One-time token:" in captured.out
    assert "\u2588" in captured.out

    tok_match = re.search(r"One-time token:\s+(\S+)", captured.out)
    assert tok_match is not None
    token = tok_match.group(1)
    assert len(token) >= 22

    # Token and private key never appear in stderr, logging, or any file in state_dir.
    assert token not in captured.err
    assert token not in caplog.text
    key_text = (state_dir / "identity.key").read_text(encoding="utf-8")
    key_body = key_text.splitlines()[1]
    assert key_body not in captured.out
    assert key_body not in captured.err
    assert key_body not in caplog.text
    for path in state_dir.iterdir():
        content = path.read_text(encoding="utf-8")
        assert token not in content
        if path.name != "identity.key":
            assert key_body not in content


def test_pair_window_validation_and_insecure_state_dir(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    monkeypatch.setattr("sys.stdout.isatty", lambda: True)
    assert main(["pair", "--window-s", "0"]) == 1
    assert "positive" in capsys.readouterr().err

    # Insecure directory permissions rejected without printing any secret.
    bad_dir = tmp_path / "bad_state"
    bad_dir.mkdir(mode=0o755)
    os.chmod(bad_dir, 0o755)  # noqa: S103
    assert main(["pair", "--state-dir", str(bad_dir), "--port", "0", "--window-s", "999"]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "capping --window-s to 300s" in captured.err
    assert "insecure permissions" in captured.err


# --- list / revoke / repair -------------------------------------------------------------


def _paired_state(tmp_path: Path) -> tuple[CertStore, CertStore, str, str]:
    """Agent store with one pinned desktop; returns (agent, client, agent_fp, client_fp)."""
    agent = CertStore(tmp_path / "agent")
    client = CertStore(tmp_path / "client")
    a_id = agent.load_or_create_identity("agent")
    c_id = client.load_or_create_identity("desktop")
    agent.pin_peer(c_id.cert_pem, label="laptop")
    client.pin_peer(a_id.cert_pem, label="agent")
    return agent, client, a_id.fingerprint_hex, c_id.fingerprint_hex


def test_list_shows_full_fingerprint_expiry_and_revocation(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    agent, _client, _a_fp, c_fp = _paired_state(tmp_path)
    assert main(["list", "--state-dir", str(agent.state_dir)]) == 0
    out = capsys.readouterr().out
    assert c_fp in out
    assert "active" in out
    assert "expires=" in out
    assert "BEGIN" not in out

    assert main(["revoke", c_fp, "--state-dir", str(agent.state_dir)]) == 0
    capsys.readouterr()
    assert main(["list", "--state-dir", str(agent.state_dir)]) == 0
    out = capsys.readouterr().out
    assert f"{c_fp}  revoked" in out
    assert "reason=operator_revoked" in out


def test_list_missing_state_dir_does_not_create_it(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    missing = tmp_path / "nope"
    assert main(["list", "--state-dir", str(missing)]) == 1
    assert "no agent state" in capsys.readouterr().err
    assert not missing.exists()


def test_revoke_by_prefix_label_and_errors(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    agent, _client, _a_fp, c_fp = _paired_state(tmp_path)
    sd = str(agent.state_dir)
    assert main(["revoke", "deadbeefdeadbeef", "--state-dir", sd]) == 1
    assert "no paired peer" in capsys.readouterr().err
    assert main(["revoke", c_fp[:4], "--state-dir", sd]) == 1  # prefix too short
    capsys.readouterr()
    assert agent.is_revoked(c_fp) is False

    assert main(["revoke", "laptop", "--state-dir", sd]) == 0
    out = capsys.readouterr().out
    assert c_fp in out
    assert "reload" in out  # honest note about running agents
    assert agent.is_revoked(c_fp) is True
    assert agent.get_peer(c_fp) is None
    # Idempotent.
    assert main(["revoke", c_fp, "--state-dir", sd]) == 0
    assert "already revoked" in capsys.readouterr().out


def test_revoke_with_a_renewed_peers_old_fingerprint_revokes_the_peer(tmp_path: Path) -> None:
    agent, client, _a_fp, old_fp = _paired_state(tmp_path)
    renewed = client.prepare_renewal_candidate("desktop")
    agent.rotate_peer_pin(old_fp, renewed.cert_pem)
    assert main(["revoke", old_fp, "--state-dir", str(agent.state_dir)]) == 0
    assert agent.is_revoked(renewed.fingerprint_hex) is True
    assert agent.list_peers() == []


def test_revoke_refuses_subsequent_authenticated_connection(tmp_path: Path) -> None:
    agent, client, a_fp, c_fp = _paired_state(tmp_path)
    # A second, still-trusted desktop keeps the agent able to start its mTLS listener.
    other = CertStore(tmp_path / "other")
    agent.pin_peer(other.load_or_create_identity("other").cert_pem, label="other")
    assert main(["revoke", c_fp, "--state-dir", str(agent.state_dir)]) == 0

    async def _noop(env: ProtocolEnvelope, _n: NegotiationResult, _p: str) -> dict[str, Any]:
        return {"ok": env.command}

    async def _run() -> None:
        # A freshly started agent (reloading trust state from disk) rejects the revoked cert.
        reloaded = CertStore(agent.state_dir)
        server = MtlsServer(reloaded, command_handlers={"graph.get_snapshot": _noop})
        async with server.serve() as handle:
            with pytest.raises(Exception):  # noqa: B017
                async with open_mtls_session(("127.0.0.1", handle.port), client, a_fp) as session:
                    await session.conn.send_text("blocked")
                    await session.conn.recv_text(timeout=2.0)

    asyncio.run(_run())


def test_repair_refuses_without_tty_and_without_yes(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    agent, _client, _a_fp, c_fp = _paired_state(tmp_path)
    monkeypatch.setattr("sys.stdin.isatty", lambda: False)
    monkeypatch.setattr("sys.stdout.isatty", lambda: False)
    assert main(["repair", "--state-dir", str(agent.state_dir)]) == 1
    assert "interactive terminal or --yes" in capsys.readouterr().err
    assert agent.get_peer(c_fp) is not None
    assert (agent.state_dir / "identity.key").exists()


def test_repair_interactive_confirmation(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    agent, _client, _a_fp, c_fp = _paired_state(tmp_path)
    monkeypatch.setattr("sys.stdin.isatty", lambda: True)
    monkeypatch.setattr("sys.stdout.isatty", lambda: True)
    monkeypatch.setattr("builtins.input", lambda _prompt="": "no")
    assert main(["repair", "--state-dir", str(agent.state_dir)]) == 1
    assert agent.get_peer(c_fp) is not None
    monkeypatch.setattr("builtins.input", lambda _prompt="": "repair")
    assert main(["repair", "--state-dir", str(agent.state_dir)]) == 0
    assert agent.get_peer(c_fp) is None
    capsys.readouterr()


def test_repair_yes_clears_trust_state_and_leaks_no_secrets(
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
    tmp_path: Path,
) -> None:
    caplog.set_level(logging.DEBUG)
    agent, _client, a_fp, c_fp = _paired_state(tmp_path)
    key_body = agent.load_identity().key_pem.decode("ascii").splitlines()[1]
    sd = str(agent.state_dir)

    assert main(["repair", "--yes", "--state-dir", sd]) == 0
    captured = capsys.readouterr()
    assert "kinevium-agent pair" in captured.out
    assert "1 peer(s) revoked" in captured.out

    assert agent.list_peers() == []
    assert agent.is_revoked(c_fp) is True
    assert agent.is_revoked(a_fp) is True  # retired agent identity stays revoked
    assert not (agent.state_dir / "identity.key").exists()
    assert not (agent.state_dir / "identity.crt").exists()

    assert main(["list", "--state-dir", sd]) == 0
    list_out = capsys.readouterr().out
    for text in (captured.out, captured.err, list_out, caplog.text):
        assert key_body not in text
        assert "PRIVATE KEY" not in text
    for path in agent.state_dir.iterdir():
        assert key_body not in path.read_text(encoding="utf-8")


def _listening_forbidden(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Make any attempt to bind a socket or start a pairing server fail the test."""
    import socket

    from kinevium_agent.pairing import PairingServer

    attempts: list[str] = []

    def _no_bind(self: Any, *args: Any, **kwargs: Any) -> None:
        attempts.append("bind")
        raise AssertionError("socket bound before version check")

    def _no_serve(self: Any, *args: Any, **kwargs: Any) -> None:
        attempts.append("serve")
        raise AssertionError("server started before version check")

    monkeypatch.setattr(socket.socket, "bind", _no_bind)
    monkeypatch.setattr(PairingServer, "serve", _no_serve)
    return attempts


@pytest.mark.parametrize("command", ["pair", "serve"])
def test_unsupported_apt_major_stops_before_any_listening_socket(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
    command: str,
) -> None:
    """P0-08: an unsupported major exits non-zero, clearly, before accepting clients."""
    import kinevium_agent.compat as compat

    monkeypatch.setattr(compat, "installed_websockets_version", lambda: "11.0.3")
    monkeypatch.setattr(cli, "verify_runtime_versions", compat.verify_runtime_versions)
    monkeypatch.setattr("sys.stdout.isatty", lambda: True)
    attempts = _listening_forbidden(monkeypatch)
    state_dir = tmp_path / "state"

    argv = [command] + (["--state-dir", str(state_dir), "--port", "0"] if command == "pair" else [])
    assert main(argv) == 1
    captured = capsys.readouterr()
    assert attempts == []
    assert captured.out == ""
    assert f"{command} refused" in captured.err
    assert "Unsupported websockets version '11.0.3'" in captured.err
    assert "Refusing to start" in captured.err
    assert not state_dir.exists()


def test_compat_report_json_is_machine_readable_and_secret_free(
    capsys: pytest.CaptureFixture[str],
) -> None:
    import json

    assert main(["compat-report", "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["supported"] is True
    assert report["errors"] == []
    for key in ("websockets_version", "cryptography_version", "machine", "os_release"):
        assert isinstance(report[key], str) and report[key]
    assert report["websockets_major"] in report["tested_websockets_majors"]
    assert report["cryptography_major"] in report["tested_cryptography_majors"]
    # Emit once so CI logs record the installed apt APIs per OS/architecture combination.
    print("compat-report:", json.dumps(report, sort_keys=True))


def test_compat_report_flags_unsupported_version_non_zero(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    import json

    import kinevium_agent.compat as compat

    monkeypatch.setattr(compat, "installed_cryptography_version", lambda: "99.1")
    assert main(["compat-report", "--json"]) == 1
    report = json.loads(capsys.readouterr().out)
    assert report["supported"] is False
    assert report["cryptography_version"] == "99.1"
    assert any("Unsupported cryptography" in e for e in report["errors"])
    assert main(["compat-report"]) == 1
    assert "supported: False" in capsys.readouterr().out
