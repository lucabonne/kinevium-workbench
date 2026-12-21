"""Entry point for the core process.

Supports ``--version`` and ``--serve``. In ``--serve`` mode, the per-launch
authentication token MUST arrive via a single JSON line on stdin (never on
CLI argv, which is visible in ``/proc/<pid>/cmdline``).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import signal
import sys
import threading
from contextlib import suppress
from typing import Any, Final

from kinevium_core import __version__
from kinevium_core.model.schema import MODEL_SCHEMA_VERSION
from kinevium_core.protocol.messages import PROTOCOL_VERSION
from kinevium_core.server.ws_server import (
    ALLOWED_LOOPBACK_HOST,
    CoreWsServer,
    validate_loopback_host,
    validate_token_strength,
)

MAX_INIT_LINE_BYTES: Final[int] = 8192
_ALLOWED_MODES: Final[frozenset[str]] = frozenset({"offline", "local"})


def _read_stdin_init() -> dict[str, Any]:
    raw_line = sys.stdin.buffer.readline(MAX_INIT_LINE_BYTES + 1)
    if not raw_line:
        raise ValueError("missing JSON init line on stdin")
    if len(raw_line) > MAX_INIT_LINE_BYTES:
        raise ValueError("stdin init line exceeds maximum allowed length")
    try:
        parsed = json.loads(raw_line.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("invalid JSON init line on stdin") from exc
    if not isinstance(parsed, dict):
        raise ValueError("stdin init payload must be a JSON object")
    return parsed


def _parse_init_config(payload: dict[str, Any]) -> tuple[str, str, str, int, frozenset[str]]:
    token_obj = payload.get("token")
    if not isinstance(token_obj, str):
        raise ValueError("stdin init payload requires string 'token'")
    token = validate_token_strength(token_obj)

    host_obj = payload.get("host", ALLOWED_LOOPBACK_HOST)
    if not isinstance(host_obj, str):
        raise ValueError("stdin init 'host' must be a string")
    host = validate_loopback_host(host_obj)

    port_obj = payload.get("port", 0)
    if not isinstance(port_obj, int) or isinstance(port_obj, bool) or not (0 <= port_obj <= 65535):
        raise ValueError("stdin init 'port' must be an integer between 0 and 65535")

    mode_obj = payload.get("mode", "offline")
    if not isinstance(mode_obj, str) or mode_obj not in _ALLOWED_MODES:
        raise ValueError("stdin init 'mode' must be 'offline' or 'local'")

    origins_obj = payload.get("allowed_origins", [])
    if not isinstance(origins_obj, list) or not all(isinstance(item, str) for item in origins_obj):
        raise ValueError("stdin init 'allowed_origins' must be a list of strings")

    return token, host, mode_obj, port_obj, frozenset(origins_obj)


async def _run_serve(
    *,
    token: str,
    host: str,
    mode: str,
    port: int,
    allowed_origins: frozenset[str],
) -> int:
    server = CoreWsServer(
        token=token,
        host=host,
        port=port,
        mode=mode,
        allowed_origins=allowed_origins,
    )
    bound_host, bound_port = await server.start()
    readiness = {
        "ready": True,
        "host": bound_host,
        "port": bound_port,
        "protocol_version": PROTOCOL_VERSION,
        "schema_version": MODEL_SCHEMA_VERSION,
        "mode": mode,
    }
    sys.stdout.write(json.dumps(readiness) + "\n")
    sys.stdout.flush()

    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()

    for sig in (signal.SIGINT, signal.SIGTERM):
        with suppress(NotImplementedError):
            loop.add_signal_handler(sig, stop_event.set)

    def _watch_stdin_eof() -> None:
        try:
            while sys.stdin.buffer.read(256):
                pass
        except OSError:
            pass
        with suppress(RuntimeError):
            loop.call_soon_threadsafe(stop_event.set)

    watcher = threading.Thread(target=_watch_stdin_eof, name="stdin-eof-watcher", daemon=True)
    watcher.start()

    try:
        await stop_event.wait()
    finally:
        await server.stop()
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="kinevium-core", description="KINEVIUM core process")
    parser.add_argument("--version", action="store_true", help="print the version and exit")
    parser.add_argument(
        "--serve",
        action="store_true",
        help="start authenticated loopback WebSocket server using JSON init config from stdin",
    )
    args = parser.parse_args(argv)

    if args.version:
        print(__version__)
        return 0

    if args.serve:
        try:
            payload = _read_stdin_init()
            token, host, mode, port, allowed_origins = _parse_init_config(payload)
        except ValueError as exc:
            print(f"kinevium-core: {exc}", file=sys.stderr)
            return 1
        try:
            return asyncio.run(
                _run_serve(
                    token=token,
                    host=host,
                    mode=mode,
                    port=port,
                    allowed_origins=allowed_origins,
                )
            )
        except OSError as exc:
            print(f"kinevium-core: failed to start server: {exc}", file=sys.stderr)
            return 1

    print("kinevium-core: not implemented yet (Phase 0)", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
