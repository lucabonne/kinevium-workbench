"""Command-line interface for the agent.

Subcommands:
  pair   Interactive pairing (design §9.4, D51, D52). Prints the full certificate
         fingerprint, a QR code, and a one-time token to THIS terminal only. Never logs
         secrets to logging, stderr, files, or journald.
         By default the pairing window binds 127.0.0.1 (loopback only). To pair a desktop
         on another machine, pass ``--host <address>`` (e.g. ``--host 0.0.0.0`` or a LAN
         address); the window is short-lived, token-gated and rate-limited, and the desktop
         must still verify the full SHA-256 fingerprint out of band.
  list   List paired desktops (full SHA-256 fingerprint, expiry, revocation). No secrets.
  revoke Revoke a paired desktop certificate by fingerprint, fingerprint prefix or label.
         The revocation is persisted to ``trust_state.json`` immediately and the peer can no
         longer authenticate to any agent process that starts or reconnects afterwards.
         NOT YET WIRED: this offline command cannot reach a running ``serve`` process
         (``serve`` is still a Phase 0 stub), so existing sessions and pending approvals held
         by a live agent are only terminated once that process reloads trust state or is
         restarted. In-process revocation hooks (``CertStore.register_revocation_hook``) are
         implemented and fire for revocations made in the same process.
  repair Explicit re-pair reset: revokes all peers, retires the agent identity and deletes
         its key and certificate. Requires an interactive confirmation or ``--yes``. Run
         ``kinevium-agent pair`` afterwards to generate a new identity and pair again.
  compat-report  Print detected apt library versions and platform (add --json for machine
         output); exits 1 when the installed major versions are unsupported. No secrets.
  serve  Run the agent service (for systemd). Never prints secrets.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import socket
import sys
from datetime import datetime, timezone
from pathlib import Path

from kinevium_agent import __version__
from kinevium_agent.certs import CertStore, CertStoreError, normalize_fingerprint
from kinevium_agent.compat import (
    CompatVersionError,
    describe_runtime,
    format_fingerprint_colon,
    verify_runtime_versions,
)
from kinevium_agent.pairing import (
    MAX_PAIRING_WINDOW_S,
    PairingServer,
    PairingWindow,
    RateLimitedError,
    RateLimiter,
    build_pairing_uri,
)
from kinevium_agent.qr import render_qr_terminal

DEFAULT_STATE_DIR = Path.home() / ".local" / "share" / "kinevium-agent"
DEFAULT_PAIR_HOST = "127.0.0.1"
DEFAULT_PAIR_PORT = 9443


def _not_implemented(name: str) -> int:
    print(f"kinevium-agent {name}: not implemented yet (Phase 0)", file=sys.stderr)
    return 2


def _default_common_name() -> str:
    hostname = socket.gethostname().strip()
    return hostname or "kinevium-agent"


async def _run_pairing(
    state_dir: Path,
    host: str,
    port: int,
    window_s: int,
    common_name: str,
) -> int:
    store = CertStore(state_dir)
    identity = store.load_or_create_identity(common_name)
    limiter = RateLimiter(state_dir)
    window = PairingWindow(limiter, window_s=float(window_s))
    token = window.token
    uri = build_pairing_uri(identity.fingerprint_hex, token)
    fp_colon = format_fingerprint_colon(identity.fingerprint_hex)
    qr_text = render_qr_terminal(uri)

    server = PairingServer(store, window, host=host, port=port)
    async with server.serve() as handle:
        # Print pairing material exclusively to interactive stdout (never logging/stderr/files).
        sys.stdout.write(
            f"KINEVIUM agent pairing window open for {window_s}s on {host}:{handle.port}\n"
            f"SHA-256 fingerprint (hex):   {identity.fingerprint_hex}\n"
            f"SHA-256 fingerprint (colon): {fp_colon}\n"
            f"One-time token:              {token}\n\n"
            f"{qr_text}\n\n"
            "Verify the full SHA-256 fingerprint matches in KINEVIUM before confirming.\n"
        )
        sys.stdout.flush()

        while window.is_open and not server.closed_event.is_set():
            try:
                await asyncio.wait_for(server.closed_event.wait(), timeout=0.25)
            except asyncio.TimeoutError:
                continue

    if server.paired_client_fingerprint is not None:
        sys.stdout.write(f"Pairing complete. Pinned client: {server.paired_client_fingerprint}\n")
        sys.stdout.flush()
        return 0

    reason = window.close_reason or "closed"
    print(f"kinevium-agent pair ended without pairing ({reason})", file=sys.stderr)
    return 1


def _handle_pair(args: argparse.Namespace) -> int:
    if not sys.stdout.isatty():
        # Pairing output contains a secret: refuse when stdout is not an interactive terminal,
        # so it can't end up in journald or a log file.
        print("kinevium-agent pair must be run in an interactive terminal", file=sys.stderr)
        return 1

    try:
        verify_runtime_versions()
    except CompatVersionError as exc:
        print(f"kinevium-agent pair refused: {exc}", file=sys.stderr)
        return 1

    window_s = int(args.window_s)
    if window_s <= 0:
        print("kinevium-agent pair: --window-s must be positive", file=sys.stderr)
        return 1
    if window_s > MAX_PAIRING_WINDOW_S:
        print(
            f"kinevium-agent pair: capping --window-s to {MAX_PAIRING_WINDOW_S}s",
            file=sys.stderr,
        )
        window_s = MAX_PAIRING_WINDOW_S

    state_dir = Path(args.state_dir)
    try:
        return asyncio.run(
            _run_pairing(
                state_dir=state_dir,
                host=str(args.host),
                port=int(args.port),
                window_s=window_s,
                common_name=str(args.common_name),
            )
        )
    except KeyboardInterrupt:
        print("kinevium-agent pair cancelled", file=sys.stderr)
        return 1
    except (RateLimitedError, CertStoreError, ValueError, OSError) as exc:
        print(f"kinevium-agent pair failed: {exc}", file=sys.stderr)
        return 1


def _existing_store(state_dir: Path, command: str) -> CertStore | None:
    """Open an existing state dir without creating it; print an error and return None if absent."""
    if not os.path.lexists(state_dir):
        print(f"kinevium-agent {command}: no agent state at {state_dir}", file=sys.stderr)
        return None
    return CertStore(state_dir)


def _resolve_peer(store: CertStore, ident: str) -> str:
    """Resolve a full fingerprint, unique hex prefix (>= 8 chars) or unique label."""
    needle = ident.strip().lower().replace(":", "")
    if len(needle) == 64:
        return normalize_fingerprint(needle)
    peers = store.list_peers()
    matches = [
        p.fingerprint_hex
        for p in peers
        if (len(needle) >= 8 and p.fingerprint_hex.startswith(needle))
        or (p.label and p.label == ident.strip())
    ]
    if len(matches) == 1:
        return matches[0]
    if not matches:
        raise ValueError(f"no paired peer matches '{ident}'")
    raise ValueError(f"'{ident}' is ambiguous ({len(matches)} peers); use the full fingerprint")


def _handle_list(args: argparse.Namespace) -> int:
    try:
        store = _existing_store(Path(args.state_dir), "list")
        if store is None:
            return 1
        peers = store.list_peers()
        revoked = store.list_revoked()
    except (CertStoreError, ValueError, OSError) as exc:
        print(f"kinevium-agent list failed: {exc}", file=sys.stderr)
        return 1
    now = datetime.now(timezone.utc)
    if not peers and not revoked:
        print("No paired peers.")
        return 0
    for peer in peers:
        status = "expired" if peer.not_after <= now else "active"
        label = peer.label or "-"
        print(
            f"{peer.fingerprint_hex}  {status}  expires={peer.not_after.isoformat()}  label={label}"
        )
    for fp, revoked_at, reason in revoked:
        print(f"{fp}  revoked  revoked_at={revoked_at}  reason={reason}")
    return 0


def _handle_revoke(args: argparse.Namespace) -> int:
    try:
        store = _existing_store(Path(args.state_dir), "revoke")
        if store is None:
            return 1
        fp = _resolve_peer(store, str(args.peer))
        # A renewed certificate is still the same peer: only stop when its latest one is revoked.
        if store.is_revoked(store.current_peer_fingerprint(fp)):
            print(f"Peer {fp} is already revoked.")
            return 0
        store.revoke_peer(fp, reason="operator_revoked")
    except (CertStoreError, ValueError, OSError) as exc:
        print(f"kinevium-agent revoke failed: {exc}", file=sys.stderr)
        return 1
    print(f"Revoked peer {fp}.")
    print(
        "Trust state saved. A running agent must reload it (or be restarted) to terminate "
        "live sessions and invalidate pending approvals for this peer."
    )
    return 0


def _handle_repair(args: argparse.Namespace) -> int:
    state_dir = Path(args.state_dir)
    if not args.yes:
        if not (sys.stdin.isatty() and sys.stdout.isatty()):
            print(
                "kinevium-agent repair refused: needs an interactive terminal or --yes",
                file=sys.stderr,
            )
            return 1
        answer = input(
            "This revokes ALL paired desktops and deletes this agent's identity. "
            "Type 'repair' to continue: "
        )
        if answer.strip() != "repair":
            print("kinevium-agent repair cancelled", file=sys.stderr)
            return 1
    try:
        store = _existing_store(state_dir, "repair")
        if store is None:
            return 1
        revoked = store.repair_reset()
    except (CertStoreError, ValueError, OSError) as exc:
        print(f"kinevium-agent repair failed: {exc}", file=sys.stderr)
        return 1
    print(f"Repair reset complete: {len(revoked)} peer(s) revoked, agent identity removed.")
    print("Next: restart any running agent, then run 'kinevium-agent pair' to pair again.")
    return 0


def _handle_serve() -> int:
    try:
        verify_runtime_versions()
    except CompatVersionError as exc:
        print(f"kinevium-agent serve refused: {exc}", file=sys.stderr)
        return 1
    return _not_implemented("serve")


def _handle_compat_report(args: argparse.Namespace) -> int:
    report = describe_runtime()
    if args.json:
        print(json.dumps(report, sort_keys=True))
    else:
        for key, value in report.items():
            print(f"{key}: {value}")
    return 0 if report["supported"] else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="kinevium-agent", description="KINEVIUM remote agent")
    parser.add_argument("--version", action="version", version=__version__)
    sub = parser.add_subparsers(dest="command", required=True)

    pair_parser = sub.add_parser(
        "pair",
        help="open a short pairing window (interactive terminal only)",
    )
    pair_parser.add_argument(
        "--state-dir",
        default=str(DEFAULT_STATE_DIR),
        help="owner-only agent state directory (default: ~/.local/share/kinevium-agent)",
    )
    pair_parser.add_argument(
        "--host",
        default=DEFAULT_PAIR_HOST,
        help=(
            "bind host address (default: 127.0.0.1, loopback only). Use e.g. a LAN address or "
            "0.0.0.0 to pair a desktop on another machine"
        ),
    )
    pair_parser.add_argument(
        "--port",
        type=int,
        default=DEFAULT_PAIR_PORT,
        help="bind TCP port (default: 9443; 0 for ephemeral)",
    )
    pair_parser.add_argument(
        "--window-s",
        type=int,
        default=MAX_PAIRING_WINDOW_S,
        help=f"pairing window lifetime in seconds, capped at {MAX_PAIRING_WINDOW_S}s",
    )
    pair_parser.add_argument(
        "--common-name",
        default=_default_common_name(),
        help="certificate common name when generating a new identity",
    )

    state_help = "owner-only agent state directory (default: ~/.local/share/kinevium-agent)"
    list_parser = sub.add_parser("list", help="list paired desktops and revocation status")
    list_parser.add_argument("--state-dir", default=str(DEFAULT_STATE_DIR), help=state_help)
    revoke_parser = sub.add_parser(
        "revoke",
        help="revoke a paired desktop (saved to trust state; running serve must reload)",
    )
    revoke_parser.add_argument("peer", help="peer SHA-256 fingerprint, unique prefix, or label")
    revoke_parser.add_argument("--state-dir", default=str(DEFAULT_STATE_DIR), help=state_help)
    repair_parser = sub.add_parser(
        "repair",
        help="revoke all peers and delete the agent identity so it can be paired again",
    )
    repair_parser.add_argument("--state-dir", default=str(DEFAULT_STATE_DIR), help=state_help)
    repair_parser.add_argument(
        "--yes", action="store_true", help="skip the interactive confirmation (for scripts)"
    )

    compat_parser = sub.add_parser(
        "compat-report", help="print detected apt library versions (secret-free)"
    )
    compat_parser.add_argument("--json", action="store_true", help="machine-readable output")
    sub.add_parser("serve", help="run the agent service")
    args = parser.parse_args(argv)

    if args.command == "pair":
        return _handle_pair(args)
    if args.command == "list":
        return _handle_list(args)
    if args.command == "revoke":
        return _handle_revoke(args)
    if args.command == "repair":
        return _handle_repair(args)
    if args.command == "compat-report":
        return _handle_compat_report(args)
    return _handle_serve()


if __name__ == "__main__":
    sys.exit(main())
