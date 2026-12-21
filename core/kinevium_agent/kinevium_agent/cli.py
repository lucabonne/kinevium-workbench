"""Command-line interface for the agent.

Subcommands:
  pair   Interactive pairing (design §9.4, D51, D52). Prints the full certificate
         fingerprint, a QR code, and a one-time token to THIS terminal only. Never logs
         secrets to logging, stderr, files, or journald.
  serve  Run the agent service (for systemd). Never prints secrets.
"""

from __future__ import annotations

import argparse
import asyncio
import socket
import sys
from pathlib import Path

from kinevium_agent import __version__
from kinevium_agent.certs import CertStore, CertStoreError
from kinevium_agent.compat import (
    CompatVersionError,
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


def _handle_serve() -> int:
    try:
        verify_runtime_versions()
    except CompatVersionError as exc:
        print(f"kinevium-agent serve refused: {exc}", file=sys.stderr)
        return 1
    return _not_implemented("serve")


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
        help="bind host address (default: 127.0.0.1)",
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

    sub.add_parser("serve", help="run the agent service")
    args = parser.parse_args(argv)

    if args.command == "pair":
        return _handle_pair(args)
    return _handle_serve()


if __name__ == "__main__":
    sys.exit(main())
