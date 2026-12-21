"""CLI tests for kinevium-agent pair and serve subcommands."""

from __future__ import annotations

import faulthandler
import logging
import os
import re
from collections.abc import Iterator
from pathlib import Path

import pytest

from kinevium_agent import cli
from kinevium_agent.cli import main
from kinevium_agent.compat import CompatVersionError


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
