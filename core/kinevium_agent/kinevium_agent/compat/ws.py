"""WebSocket TLS transport wrapper backed by Ubuntu's python3-websockets.

This is the sole module in ``kinevium_agent`` permitted to import ``websockets``
(design §15.2, D30, D60). All other modules must use this wrapper through
``kinevium_agent.compat``.

Compatibility notes:
- Ubuntu 22.04 ships ``python3-websockets`` 9.1; Ubuntu 24.04 ships 10.4.
- Uses the ``websockets.serve`` / ``websockets.connect`` asyncio API (NOT
  ``websockets.asyncio``, introduced in 13/14).
- Server handler adapters accept ``(ws, path)`` so both 9.x and 10.x work identically.
"""

from __future__ import annotations

import asyncio
import ssl
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from typing import Any


def _import_websockets() -> Any:
    """Import websockets lazily so compat version checks can run without it."""
    import websockets

    return websockets


def installed_websockets_version() -> str:
    """Return the installed ``websockets`` package version string."""
    try:
        websockets = _import_websockets()
    except ImportError as exc:
        raise RuntimeError(
            "python3-websockets is not installed; install it with "
            "'sudo apt-get install -y python3-websockets' (design D30)."
        ) from exc
    version: str = websockets.__version__
    return version


class WsConnection:
    """Minimal wrapper around a ``websockets`` client or server protocol instance."""

    def __init__(self, protocol: Any) -> None:
        self._ws = protocol

    async def send_text(self, message: str) -> None:
        """Send a UTF-8 text frame over the WebSocket connection."""
        await self._ws.send(message)

    async def recv_text(self, timeout: float | None = None) -> str:
        """Receive a text frame, optionally bounded by ``timeout`` seconds."""
        raw = (
            await self._ws.recv()
            if timeout is None
            else await asyncio.wait_for(self._ws.recv(), timeout=timeout)
        )
        if not isinstance(raw, str):
            raise TypeError(f"Expected text WebSocket frame, received {type(raw).__name__}")
        return raw

    async def close(self, code: int = 1000, reason: str = "") -> None:
        """Close the WebSocket connection cleanly."""
        await self._ws.close(code=code, reason=reason)

    def peer_cert_der(self) -> bytes | None:
        """Return the peer's DER-encoded X.509 certificate, or ``None`` if unavailable."""
        transport = getattr(self._ws, "transport", None)
        if transport is None:
            return None
        ssl_object = transport.get_extra_info("ssl_object")
        if ssl_object is None:
            return None
        der = ssl_object.getpeercert(binary_form=True)
        return der if isinstance(der, bytes) else None

    @property
    def remote_address(self) -> tuple[str, int] | None:
        """Return the peer ``(host, port)`` tuple when available."""
        addr = getattr(self._ws, "remote_address", None)
        if isinstance(addr, tuple) and len(addr) >= 2:
            return (str(addr[0]), int(addr[1]))
        return None


class WsServerHandle:
    """Handle for a running TLS WebSocket server."""

    def __init__(self, server: Any) -> None:
        self._server = server

    @property
    def port(self) -> int:
        """Return the bound TCP port (supports ephemeral port ``0``)."""
        sockets = getattr(self._server, "sockets", None)
        if not sockets:
            raise RuntimeError("WebSocket server has no bound sockets")
        sockname = sockets[0].getsockname()
        return int(sockname[1])

    def close(self) -> None:
        """Stop accepting new connections and initiate server shutdown."""
        self._server.close()

    async def wait_closed(self) -> None:
        """Wait until the server and its listening sockets are closed."""
        await self._server.wait_closed()


class WsHandshakeError(ConnectionError):
    """Raised when the peer rejects or aborts the TLS/WebSocket handshake."""


WsHandler = Callable[[WsConnection], Awaitable[None]]


@asynccontextmanager
async def serve_tls(
    handler: WsHandler,
    host: str,
    port: int,
    ssl_context: ssl.SSLContext,
) -> AsyncIterator[WsServerHandle]:
    """Start a TLS WebSocket server using the ``websockets`` 9.x/10.x asyncio API."""
    websockets = _import_websockets()

    async def _adapter(ws: Any, _path: str) -> None:
        await handler(WsConnection(ws))

    async with websockets.serve(_adapter, host, port, ssl=ssl_context) as server:
        yield WsServerHandle(server)


@asynccontextmanager
async def connect_tls(
    uri: str,
    ssl_context: ssl.SSLContext,
    server_hostname: str | None = None,
    open_timeout: float = 10.0,
) -> AsyncIterator[WsConnection]:
    """Connect to a TLS WebSocket server using the ``websockets`` 9.x/10.x asyncio API."""
    websockets = _import_websockets()
    from websockets import exceptions as ws_exc

    kwargs: dict[str, Any] = {
        "ssl": ssl_context,
        "open_timeout": open_timeout,
    }
    if server_hostname is not None:
        kwargs["server_hostname"] = server_hostname
    handshake_errors = (ws_exc.InvalidHandshake, ws_exc.ConnectionClosed)
    try:
        conn_cm = websockets.connect(uri, **kwargs)
        ws = await conn_cm.__aenter__()
    except handshake_errors as exc:
        raise WsHandshakeError(str(exc)) from exc
    try:
        yield WsConnection(ws)
    except BaseException as exc:
        if not await conn_cm.__aexit__(type(exc), exc, exc.__traceback__):
            raise
    else:
        await conn_cm.__aexit__(None, None, None)
