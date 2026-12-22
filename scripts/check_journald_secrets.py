#!/usr/bin/env python3
"""Prove that pairing secrets never reach journald (design §17.2, P0-06, KL-16).

Runs the agent's pairing code inside real systemd units and scans the system journal:

1. ``kinevium-agent pair`` as a plain service, whose stdout is the journal: it must refuse.
2. ``kinevium-agent pair`` with stdout on a terminal and stderr in the journal: a rejected
   fingerprint, a wrong token, then a successful pairing.
3. The same sequence against an in-process server with DEBUG logging sent to the journal.

The journal since the start of the run is then searched for the one-time tokens and the private
keys. Each unit also writes a random marker before and after pairing; a run fails if either is not
found, because then the search did not cover the whole pairing.

Uses only synthetic identities in a temporary directory. Needs systemd and sudo, so it is meant
for CI:  /usr/bin/python3 scripts/check_journald_secrets.py
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import pty
import re
import secrets
import subprocess
import sys
import tempfile
import time
from collections.abc import Iterable, Mapping
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
AGENT_ROOT = REPO_ROOT / "core" / "kinevium_agent"
AGENT_CLI = "import sys; from kinevium_agent.cli import main; sys.exit(main(sys.argv[1:]))"
REFUSAL = b"must be run in an interactive terminal"
UNIT_TIMEOUT_S = 60


def key_lines(pem: str) -> list[str]:
    """Return the base64 body lines of a PEM private key (each one is secret)."""
    return [line for line in pem.splitlines() if line and not line.startswith("-----")]


def find_leaks(journal: bytes, labelled: Mapping[str, Iterable[str]]) -> list[str]:
    """Return the labels of secrets present in ``journal``. Never returns a secret value."""
    leaked = []
    for label, values in labelled.items():
        needles = [value.encode("utf-8") for value in values]
        if not needles or not all(needles):
            raise ValueError(f"nothing to search for: {label}")
        if any(needle in journal for needle in needles):
            leaked.append(label)
    return leaked


async def _client_sequence(port: int, token: str, client_dir: Path) -> None:
    """Rejected fingerprint, wrong token, then a successful pairing."""
    from kinevium_agent.certs import CertStore
    from kinevium_agent.pairing import (
        FingerprintMismatchError,
        PairingRejectedError,
        pair_with_agent,
    )

    store = CertStore(client_dir)
    store.load_or_create_identity("journald-check-client")
    target = ("127.0.0.1", port)
    try:
        await pair_with_agent(target, token, store, lambda _hex, _colon: False)
        raise RuntimeError("a rejected fingerprint was accepted")
    except FingerprintMismatchError:
        pass
    try:
        await pair_with_agent(target, "wrong-" + token[::-1], store, lambda _hex, _colon: True)
        raise RuntimeError("a wrong token was accepted")
    except PairingRejectedError:
        pass
    await pair_with_agent(target, token, store, lambda _hex, _colon: True)


def _pair_with_cli(work: Path) -> str:
    """Pair with the real CLI: stdout on a terminal, stderr inherited (the journal)."""
    master, slave = pty.openpty()
    args = ["pair", "--state-dir", str(work / "cli-server"), "--port", "0", "--window-s", "30"]
    proc = subprocess.Popen(  # noqa: S603 - fixed argv, no shell
        [sys.executable, "-c", AGENT_CLI, *args], stdin=subprocess.DEVNULL, stdout=slave
    )
    os.close(slave)
    shown = b""
    deadline = time.monotonic() + 20
    try:
        while b"before confirming" not in shown:
            if time.monotonic() > deadline:
                raise RuntimeError("pair did not open its window in time")
            shown += os.read(master, 65536)
        text = shown.decode("utf-8", "replace")
        port = re.search(r"window open for \d+s on [\d.]+:(\d+)", text)
        token = re.search(r"One-time token:\s+(\S+)", text)
        if port is None or token is None:
            raise RuntimeError("could not read the pairing output")
        asyncio.run(_client_sequence(int(port.group(1)), token.group(1), work / "cli-client"))
        if proc.wait(timeout=10) != 0:
            raise RuntimeError(f"pair exited with {proc.returncode}")
        return token.group(1)
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        os.close(master)


def _pair_in_process(work: Path) -> str:
    """Pair with an in-process server while every logger writes DEBUG to the journal."""
    from kinevium_agent.certs import CertStore
    from kinevium_agent.pairing import PairingServer, PairingWindow, RateLimiter

    logging.basicConfig(level=logging.DEBUG, stream=sys.stderr)

    async def run() -> str:
        store = CertStore(work / "debug-server")
        store.load_or_create_identity("journald-check-agent")
        window = PairingWindow(RateLimiter(store.state_dir), window_s=30.0)
        token = window.token
        async with PairingServer(store, window, host="127.0.0.1", port=0).serve() as handle:
            await _client_sequence(handle.port, token, work / "debug-client")
        return token

    return asyncio.run(run())


def run_worker(mode: str, work: Path, marker: str) -> int:
    """Body of the systemd units. The token goes to an owner-only file, never to the journal."""
    print(f"journald-check start {marker}", file=sys.stderr, flush=True)
    token = _pair_with_cli(work) if mode == "cli" else _pair_in_process(work)
    fd = os.open(work / f"{mode}.token", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(token)
    print(f"journald-check end {marker}", file=sys.stderr, flush=True)
    return 0


def _run_unit(name: str, argv: list[str]) -> int:
    cmd = ["sudo", "systemd-run", "--wait", "--quiet", f"--unit={name}"]
    cmd += [f"--uid={os.getuid()}", f"--setenv=PYTHONPATH={AGENT_ROOT}"]
    cmd += [f"--property=RuntimeMaxSec={UNIT_TIMEOUT_S}", "--property=UMask=0077"]
    done = subprocess.run(  # noqa: S603 - fixed argv, no shell
        [*cmd, *argv], check=False, timeout=UNIT_TIMEOUT_S + 30
    )
    return done.returncode


def _journal(*args: str) -> bytes:
    subprocess.run(["sudo", "journalctl", "--sync"], check=True)  # noqa: S607 - CI-only tool
    cmd = ["sudo", "journalctl", "--no-pager", "--all", "--output=export", *args]
    return subprocess.run(cmd, check=True, stdout=subprocess.PIPE).stdout  # noqa: S603


def run_check(work: Path) -> dict[str, object]:
    """Run the three units, scan the journal and return a report without secret values."""
    since = f"@{int(time.time()) - 1}"
    run_id = secrets.token_hex(4)
    errors: list[str] = []

    service = f"kinevium-journald-{run_id}-service"
    pair = ["pair", "--state-dir", str(work / "refused"), "--port", "0", "--window-s", "2"]
    if _run_unit(service, [sys.executable, "-c", AGENT_CLI, *pair]) == 0:
        errors.append("pair did not refuse a non-interactive service")
    if REFUSAL not in _journal(f"--unit={service}"):
        errors.append("the refusal message is not in the service's journal")

    labelled: dict[str, list[str]] = {}
    markers: dict[str, list[str]] = {}
    for mode in ("cli", "debug"):
        marker = secrets.token_hex(16)
        script = [sys.executable, str(Path(__file__).resolve())]
        worker = [*script, "--worker", mode, "--work", str(work), "--marker", marker]
        unit = f"kinevium-journald-{run_id}-{mode}"
        if _run_unit(unit, worker) != 0:
            errors.append(f"the {mode} pairing unit failed; see its journal")
            continue
        for edge in ("start", "end"):
            markers[f"{mode} {edge} marker"] = [f"journald-check {edge} {marker}"]
        labelled[f"{mode} one-time token"] = [(work / f"{mode}.token").read_text("utf-8")]
        for side in ("server", "client"):
            pem = (work / f"{mode}-{side}" / "identity.key").read_text("utf-8")
            labelled[f"{mode} {side} private key"] = key_lines(pem)

    journal = _journal(f"--since={since}")
    missing = sorted(set(markers) - set(find_leaks(journal, markers)))
    leaked = find_leaks(journal, labelled)
    errors += [f"not found in the journal: {label}" for label in missing]
    errors += [f"LEAKED to the journal: {label}" for label in leaked]
    return {
        "ok": not errors and len(markers) == 4,
        "errors": errors,
        "journal_bytes_scanned": len(journal),
        "secrets_searched": sorted(labelled),
        "secrets_found": leaked,
        "markers_found": sorted(set(markers) - set(missing)),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--worker", choices=("cli", "debug"), help=argparse.SUPPRESS)
    parser.add_argument("--work", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--marker", default="", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.worker is not None:
        return run_worker(args.worker, args.work, args.marker)
    with tempfile.TemporaryDirectory(prefix="kinevium-journald-") as tmp:
        report = run_check(Path(tmp))
    print(json.dumps(report, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
