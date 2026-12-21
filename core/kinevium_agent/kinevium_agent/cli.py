"""Command-line interface for the agent.

Subcommands:
  pair   Interactive pairing (design §9.4). Prints the full certificate fingerprint, a QR code
         and a one-time token to THIS terminal only. Never logs secrets.
  serve  Run the agent service (for systemd). Never prints secrets.
"""

from __future__ import annotations

import argparse
import sys

from kinevium_agent import __version__


def _not_implemented(name: str) -> int:
    print(f"kinevium-agent {name}: not implemented yet (Phase 0)", file=sys.stderr)
    return 2


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="kinevium-agent", description="KINEVIUM remote agent")
    parser.add_argument("--version", action="version", version=__version__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("pair", help="open a short pairing window (interactive terminal only)")
    sub.add_parser("serve", help="run the agent service")
    args = parser.parse_args(argv)

    if args.command == "pair" and not sys.stdout.isatty():
        # Pairing output contains a secret: refuse when stdout is not an interactive terminal,
        # so it can't end up in journald or a log file.
        print("kinevium-agent pair must be run in an interactive terminal", file=sys.stderr)
        return 1

    return _not_implemented(args.command)


if __name__ == "__main__":
    sys.exit(main())
