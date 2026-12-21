"""Entry point for the core process.

The Electron app will start this process and connect over an authenticated loopback
WebSocket (Phase 0 issue: app <-> core handshake). For now it only reports its version.
"""

from __future__ import annotations

import argparse
import sys

from kinevium_core import __version__


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="kinevium-core", description="KINEVIUM core process")
    parser.add_argument("--version", action="store_true", help="print the version and exit")
    args = parser.parse_args(argv)

    if args.version:
        print(__version__)
        return 0

    print("kinevium-core: not implemented yet (Phase 0)", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
