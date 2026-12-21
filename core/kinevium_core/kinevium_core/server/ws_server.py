"""Loopback-only authenticated RFC 6455 WebSocket server using Python stdlib asyncio.

Why stdlib asyncio instead of ``websockets``?
``kinevium-workbench``'s locked dev environment (``uv.lock``) currently includes
``pydantic`` and dev tooling only, and the local core server speaks a small,
strictly bounded loopback-only protocol (127.0.0.1, ephemeral port, single-frame
and reassembled messages <= 16 MiB, constant-time per-launch token auth via
``hmac.compare_digest``). Implementing the RFC 6455 handshake and framing here
avoids runtime dependency drift between ``uv.lock`` and system packages on
Ubuntu 22.04/24.04.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import hashlib
import hmac
import json
import struct
import uuid
from collections.abc import Awaitable, Callable, Mapping
from contextlib import suppress
from dataclasses import dataclass
from typing import Final, Literal

from pydantic import TypeAdapter, ValidationError

from kinevium_core.model.schema import MODEL_SCHEMA_VERSION, SystemModel
from kinevium_core.operations.journal import OperationJournal, OperationRecord
from kinevium_core.protocol.messages import (
    MUTATING_COMMANDS,
    PROTOCOL_VERSION,
    AckMessage,
    AppToCoreMessage,
    AuthMessage,
    CoreToAppMessage,
    DeltaMessage,
    ErrorMessage,
    HelloMessage,
    PingMessage,
    RequestAiTaskMessage,
    RequestSnapshotMessage,
    SelectScopeMessage,
    SnapshotMessage,
    negotiate_compat_mode,
)
from kinevium_core.server.synthetic import build_synthetic_delta, build_synthetic_model

ALLOWED_LOOPBACK_HOST: Final[str] = "127.0.0.1"
MAX_FRAME_SIZE: Final[int] = 16 * 1024 * 1024
MAX_HTTP_HEADER_BYTES: Final[int] = 16 * 1024
MAX_CONTROL_PAYLOAD: Final[int] = 125
MIN_TOKEN_LENGTH: Final[int] = 16
AUTH_TIMEOUT_SECONDS: Final[float] = 5.0
HANDSHAKE_TIMEOUT_SECONDS: Final[float] = 5.0

CLOSE_NORMAL: Final[int] = 1000
CLOSE_GOING_AWAY: Final[int] = 1001
CLOSE_PROTOCOL_ERROR: Final[int] = 1002
CLOSE_UNSUPPORTED_DATA: Final[int] = 1003
CLOSE_MESSAGE_TOO_BIG: Final[int] = 1009
CLOSE_AUTH_FAILED: Final[int] = 4401
CLOSE_PROTOCOL_INCOMPATIBLE: Final[int] = 4406

_OPCODE_CONTINUATION: Final[int] = 0x0
_OPCODE_TEXT: Final[int] = 0x1
_OPCODE_BINARY: Final[int] = 0x2
_OPCODE_CLOSE: Final[int] = 0x8
_OPCODE_PING: Final[int] = 0x9
_OPCODE_PONG: Final[int] = 0xA

_WS_GUID: Final[str] = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"

DEFAULT_CAPABILITIES: Final[tuple[str, ...]] = (
    "handshake.v1",
    "snapshot.v1",
    "delta.v1",
    "offline_demo",
)
DEFAULT_ALLOWED_ORIGINS: Final[frozenset[str]] = frozenset()

_APP_MSG_ADAPTER: Final[TypeAdapter[AppToCoreMessage]] = TypeAdapter(AppToCoreMessage)


#: Handler for one mutating command. Return the definite outcome; raising means unknown.
CommandHandler = Callable[[AppToCoreMessage], Awaitable[Literal["succeeded", "failed"]]]


class _WsProtocolError(Exception):
    """Internal WebSocket framing error mapped to a close code."""

    def __init__(self, code: int, reason: str) -> None:
        super().__init__(reason)
        self.code = code
        self.reason = reason


@dataclass(eq=False)
class _ClientConnection:
    writer: asyncio.StreamWriter
    stream_id: str | None = None
    authenticated: bool = False
    compat_mode: str = "read_only"
    send_lock: asyncio.Lock | None = None


def validate_loopback_host(host: str) -> str:
    """Refuse any bind address other than IPv4 loopback ``127.0.0.1``."""
    if host != ALLOWED_LOOPBACK_HOST:
        raise ValueError(
            f"kinevium-core WebSocket server refuses non-loopback host {host!r}; "
            f"only {ALLOWED_LOOPBACK_HOST!r} is permitted"
        )
    return host


def validate_token_strength(token: str) -> str:
    """Verify the per-launch token satisfies minimum entropy/format checks."""
    if not isinstance(token, str) or len(token) < MIN_TOKEN_LENGTH:
        raise ValueError(f"auth token must be at least {MIN_TOKEN_LENGTH} characters")
    if any(ch.isspace() or ord(ch) < 0x21 or ord(ch) > 0x7E for ch in token):
        raise ValueError("auth token must contain printable ASCII without whitespace")
    return token


def _verify_token(provided: str, expected: str) -> bool:
    return hmac.compare_digest(provided.encode("utf-8"), expected.encode("utf-8"))


def _encode_ws_frame(opcode: int, payload: bytes) -> bytes:
    """Encode a single unmasked server-to-client RFC 6455 frame."""
    header = bytearray([0x80 | (opcode & 0x0F)])
    length = len(payload)
    if length < 126:
        header.append(length)
    elif length < 65536:
        header.append(126)
        header.extend(struct.pack("!H", length))
    else:
        header.append(127)
        header.extend(struct.pack("!Q", length))
    return bytes(header) + payload


def _encode_close_frame(code: int, reason: str = "") -> bytes:
    reason_bytes = reason.encode("utf-8")[: MAX_CONTROL_PAYLOAD - 2]
    return _encode_ws_frame(_OPCODE_CLOSE, struct.pack("!H", code) + reason_bytes)


def _unmask(payload: bytes, mask_key: bytes) -> bytes:
    # Repeat mask cleanly in Python without mutating shared buffers.
    return bytes(byte ^ mask_key[idx & 3] for idx, byte in enumerate(payload))


def _is_valid_ws_key(key: str) -> bool:
    try:
        decoded = base64.b64decode(key.encode("ascii"), validate=True)
    except (UnicodeEncodeError, binascii.Error, ValueError):
        return False
    return len(decoded) == 16


def _ws_accept_value(key: str) -> str:
    digest = hashlib.sha1((key + _WS_GUID).encode("ascii"), usedforsecurity=False).digest()
    return base64.b64encode(digest).decode("ascii")


async def _send_http_error(writer: asyncio.StreamWriter, status: str) -> None:
    response = (f"HTTP/1.1 {status}\r\nContent-Length: 0\r\nConnection: close\r\n\r\n").encode(
        "ascii"
    )
    writer.write(response)
    with suppress(ConnectionError, OSError):
        await writer.drain()


async def _read_http_request_headers(
    reader: asyncio.StreamReader,
) -> tuple[str, dict[str, list[str]]] | None:
    raw = bytearray()
    while b"\r\n\r\n" not in raw:
        chunk = await reader.readline()
        if not chunk:
            return None
        raw.extend(chunk)
        if len(raw) > MAX_HTTP_HEADER_BYTES:
            raise _WsProtocolError(CLOSE_PROTOCOL_ERROR, "headers_too_large")

    header_block = bytes(raw).split(b"\r\n\r\n", 1)[0].decode("latin-1")
    lines = header_block.split("\r\n")
    if not lines:
        return None
    request_line = lines[0]
    headers: dict[str, list[str]] = {}
    for line in lines[1:]:
        if ":" not in line:
            return None
        name, value = line.split(":", 1)
        headers.setdefault(name.strip().lower(), []).append(value.strip())
    return request_line, headers


class CoreWsServer:
    """Authenticated loopback-only RFC 6455 WebSocket server for ``kinevium-core``."""

    def __init__(
        self,
        *,
        token: str,
        host: str = ALLOWED_LOOPBACK_HOST,
        port: int = 0,
        mode: str = "offline",
        model: SystemModel | None = None,
        allowed_origins: frozenset[str] = DEFAULT_ALLOWED_ORIGINS,
        auth_timeout: float = AUTH_TIMEOUT_SECONDS,
        max_frame_size: int = MAX_FRAME_SIZE,
        command_handlers: Mapping[str, CommandHandler] | None = None,
        operation_journal: OperationJournal | None = None,
    ) -> None:
        """``command_handlers`` is a test-only injection point; production never passes it.

        Phase 0 has no mutating command. A handler may only replace the response of a type in
        ``MUTATING_COMMANDS``, and requires ``operation_journal``: the command's ``cmd_id`` is
        its operation ID, and an ID already journalled is never executed again.
        """
        self._command_handlers = dict(command_handlers or {})
        if not MUTATING_COMMANDS.issuperset(self._command_handlers):
            raise ValueError("command_handlers may only handle MUTATING_COMMANDS")
        if self._command_handlers and operation_journal is None:
            raise ValueError("command_handlers require an operation_journal")
        self._operation_journal = operation_journal
        self._token = validate_token_strength(token)
        self._host = validate_loopback_host(host)
        self._requested_port = port
        self._mode = mode
        self._model = build_synthetic_model() if model is None else model.model_copy(deep=True)
        self._allowed_origins = frozenset(allowed_origins)
        self._auth_timeout = auth_timeout
        self._max_frame_size = max_frame_size
        self._server: asyncio.AbstractServer | None = None
        self._bound_port: int | None = None
        self._clients: set[_ClientConnection] = set()
        self._active_tasks: set[asyncio.Task[None]] = set()
        self._command_dispatch_count = 0

    @property
    def command_dispatch_count(self) -> int:
        """Number of authenticated commands this process actually dispatched (P0-13 audit).

        Commands refused in read-only mode, malformed frames and ``auth`` re-sends do not count.
        A restarted core starts at zero, so a client that replayed a pre-restart command is
        detectable by a non-zero count.
        """
        return self._command_dispatch_count

    @property
    def host(self) -> str:
        return self._host

    @property
    def port(self) -> int:
        if self._bound_port is None:
            raise RuntimeError("server is not started")
        return self._bound_port

    @property
    def mode(self) -> str:
        return self._mode

    @property
    def model(self) -> SystemModel:
        return self._model.model_copy(deep=True)

    @property
    def authenticated_count(self) -> int:
        return sum(1 for client in self._clients if client.authenticated)

    async def start(self) -> tuple[str, int]:
        """Bind to ``127.0.0.1`` and begin accepting loopback WebSocket clients."""
        if self._server is not None:
            return self._host, self.port
        self._server = await asyncio.start_server(
            self._spawn_client_handler,
            host=self._host,
            port=self._requested_port,
        )
        sockets = self._server.sockets
        if not sockets:
            await self.stop()
            raise RuntimeError("failed to bind loopback socket")
        sockname = sockets[0].getsockname()
        self._bound_port = int(sockname[1])
        return self._host, self._bound_port

    async def stop(self) -> None:
        """Close the listening socket and cancel active client tasks cleanly."""
        server = self._server
        self._server = None
        self._bound_port = None
        if server is not None:
            server.close()

        # Notify and close active clients before awaiting wait_closed() because
        # Python 3.12's Server.wait_closed() waits for open client handlers to exit.
        for client in list(self._clients):
            with suppress(ConnectionError, OSError):
                client.writer.write(_encode_close_frame(CLOSE_GOING_AWAY, "server_shutdown"))
            with suppress(OSError):
                client.writer.close()

        tasks = list(self._active_tasks)
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

        if server is not None:
            with suppress(OSError):
                await asyncio.wait_for(server.wait_closed(), timeout=2.0)

        self._active_tasks.clear()
        self._clients.clear()

    async def serve_until(self, stop_event: asyncio.Event) -> None:
        """Run until ``stop_event`` is set, then shut down cleanly."""
        await self.start()
        try:
            await stop_event.wait()
        finally:
            await self.stop()

    async def push_synthetic_delta(self, *, t: float | None = None) -> DeltaMessage:
        """Advance the synthetic model and push a DeltaMessage to authenticated clients."""
        updated, delta_template = build_synthetic_delta(self._model, "template", t=t)
        self._model = updated
        for client in list(self._clients):
            if not client.authenticated or client.stream_id is None:
                continue
            per_client = delta_template.model_copy(update={"stream_id": client.stream_id})
            with suppress(ConnectionError, OSError):
                await self._send_message(client, per_client)
        return delta_template

    def _spawn_client_handler(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
    ) -> None:
        task = asyncio.create_task(self._handle_client(reader, writer))
        self._active_tasks.add(task)
        task.add_done_callback(self._active_tasks.discard)

    async def _send_raw(self, client: _ClientConnection, frame: bytes) -> None:
        lock = client.send_lock
        if lock is None:
            client.writer.write(frame)
            await client.writer.drain()
            return
        async with lock:
            client.writer.write(frame)
            await client.writer.drain()

    async def _send_message(self, client: _ClientConnection, msg: CoreToAppMessage) -> None:
        payload = msg.model_dump_json().encode("utf-8")
        if len(payload) > self._max_frame_size:
            raise _WsProtocolError(CLOSE_MESSAGE_TOO_BIG, "outgoing_frame_too_large")
        await self._send_raw(client, _encode_ws_frame(_OPCODE_TEXT, payload))

    async def _close_ws(self, client: _ClientConnection, code: int, reason: str = "") -> None:
        with suppress(ConnectionError, OSError):
            await self._send_raw(client, _encode_close_frame(code, reason))

    async def _perform_handshake(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
    ) -> bool:
        try:
            parsed = await asyncio.wait_for(
                _read_http_request_headers(reader),
                timeout=HANDSHAKE_TIMEOUT_SECONDS,
            )
        except (asyncio.TimeoutError, _WsProtocolError, UnicodeDecodeError, ValueError):
            await _send_http_error(writer, "400 Bad Request")
            return False
        if parsed is None:
            return False

        request_line, headers = parsed
        parts = request_line.split(" ")
        if len(parts) != 3 or parts[0] != "GET" or parts[2] != "HTTP/1.1":
            await _send_http_error(writer, "400 Bad Request")
            return False

        origins = headers.get("origin")
        if origins is not None and (len(origins) != 1 or origins[0] not in self._allowed_origins):
            await _send_http_error(writer, "403 Forbidden")
            return False

        upgrade = headers.get("upgrade", [])
        connection = headers.get("connection", [])
        ws_version = headers.get("sec-websocket-version", [])
        ws_key = headers.get("sec-websocket-key", [])

        has_upgrade = any(v.lower() == "websocket" for v in upgrade)
        has_conn_upgrade = any(
            "upgrade" in {tok.strip().lower() for tok in v.split(",")} for v in connection
        )
        if (
            not has_upgrade
            or not has_conn_upgrade
            or ws_version != ["13"]
            or len(ws_key) != 1
            or not _is_valid_ws_key(ws_key[0])
        ):
            await _send_http_error(writer, "400 Bad Request")
            return False

        accept = _ws_accept_value(ws_key[0])
        response = (
            "HTTP/1.1 101 Switching Protocols\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Accept: {accept}\r\n"
            "\r\n"
        ).encode("ascii")
        writer.write(response)
        await writer.drain()
        return True

    async def _read_frame(self, reader: asyncio.StreamReader) -> tuple[bool, int, bytes]:
        b1, b2 = await reader.readexactly(2)
        fin = bool(b1 & 0x80)
        rsv = b1 & 0x70
        opcode = b1 & 0x0F
        masked = bool(b2 & 0x80)
        length = b2 & 0x7F

        if rsv != 0:
            raise _WsProtocolError(CLOSE_PROTOCOL_ERROR, "non_zero_rsv")
        if not masked:
            raise _WsProtocolError(CLOSE_PROTOCOL_ERROR, "unmasked_client_frame")

        if length == 126:
            (length,) = struct.unpack("!H", await reader.readexactly(2))
        elif length == 127:
            (length,) = struct.unpack("!Q", await reader.readexactly(8))

        is_control = opcode >= 0x8
        if is_control and (not fin or length > MAX_CONTROL_PAYLOAD):
            raise _WsProtocolError(CLOSE_PROTOCOL_ERROR, "invalid_control_frame")
        if length > self._max_frame_size:
            raise _WsProtocolError(CLOSE_MESSAGE_TOO_BIG, "frame_too_large")

        mask_key = await reader.readexactly(4)
        payload = await reader.readexactly(length) if length else b""
        return fin, opcode, _unmask(payload, mask_key)

    async def _read_text_message(
        self,
        reader: asyncio.StreamReader,
        client: _ClientConnection,
    ) -> str | None:
        fragments: list[bytes] = []
        total_len = 0
        expecting_continuation = False

        while True:
            try:
                fin, opcode, payload = await self._read_frame(reader)
            except asyncio.IncompleteReadError:
                return None

            if opcode == _OPCODE_CLOSE:
                await self._close_ws(client, CLOSE_NORMAL)
                return None
            if opcode == _OPCODE_PING:
                await self._send_raw(client, _encode_ws_frame(_OPCODE_PONG, payload))
                continue
            if opcode == _OPCODE_PONG:
                continue
            if opcode == _OPCODE_BINARY:
                raise _WsProtocolError(CLOSE_UNSUPPORTED_DATA, "binary_unsupported")

            if opcode == _OPCODE_TEXT:
                if expecting_continuation:
                    raise _WsProtocolError(CLOSE_PROTOCOL_ERROR, "unexpected_text_start")
                total_len = len(payload)
                if fin:
                    return payload.decode("utf-8")
                fragments = [payload]
                expecting_continuation = True
                continue

            if opcode == _OPCODE_CONTINUATION:
                if not expecting_continuation:
                    raise _WsProtocolError(CLOSE_PROTOCOL_ERROR, "unexpected_continuation")
                total_len += len(payload)
                if total_len > self._max_frame_size:
                    raise _WsProtocolError(CLOSE_MESSAGE_TOO_BIG, "message_too_large")
                fragments.append(payload)
                if fin:
                    return b"".join(fragments).decode("utf-8")
                continue

            raise _WsProtocolError(CLOSE_PROTOCOL_ERROR, "unknown_opcode")

    async def _authenticate_client(
        self,
        reader: asyncio.StreamReader,
        client: _ClientConnection,
    ) -> bool:
        try:
            raw = await asyncio.wait_for(
                self._read_text_message(reader, client),
                timeout=self._auth_timeout,
            )
        except asyncio.TimeoutError:
            await self._send_message(
                client,
                ErrorMessage(
                    code="auth_timeout",
                    message="Authentication timed out",
                    recoverable=False,
                ),
            )
            await self._close_ws(client, CLOSE_AUTH_FAILED, "auth_timeout")
            return False
        except UnicodeDecodeError:
            await self._send_message(
                client,
                ErrorMessage(
                    code="auth_failed",
                    message="Authentication failed",
                    recoverable=False,
                ),
            )
            await self._close_ws(client, CLOSE_AUTH_FAILED, "auth_failed")
            return False

        if raw is None:
            return False

        try:
            data = json.loads(raw)
            msg = _APP_MSG_ADAPTER.validate_python(data)
        except (json.JSONDecodeError, ValidationError):
            await self._send_message(
                client,
                ErrorMessage(
                    code="auth_failed",
                    message="Authentication failed",
                    recoverable=False,
                ),
            )
            await self._close_ws(client, CLOSE_AUTH_FAILED, "auth_failed")
            return False

        if not isinstance(msg, AuthMessage) or not _verify_token(msg.token, self._token):
            await self._send_message(
                client,
                ErrorMessage(
                    code="auth_failed",
                    message="Authentication failed",
                    recoverable=False,
                ),
            )
            await self._close_ws(client, CLOSE_AUTH_FAILED, "auth_failed")
            return False

        # Version negotiation (design §12, D46/D70): same major + different minor connects in
        # the documented read-only subset; a different major is refused with a clear error.
        compat = negotiate_compat_mode(PROTOCOL_VERSION, msg.client_protocol_version)
        if compat is None:
            await self._send_message(
                client,
                ErrorMessage(
                    code="protocol_incompatible",
                    message=(
                        f"Incompatible protocol version {msg.client_protocol_version!r}; "
                        f"core speaks {PROTOCOL_VERSION} (major version must match)"
                    ),
                    recoverable=False,
                ),
            )
            await self._close_ws(client, CLOSE_PROTOCOL_INCOMPATIBLE, "protocol_incompatible")
            return False

        client.compat_mode = compat
        client.authenticated = True
        return True

    async def _send_hello(self, client: _ClientConnection) -> None:
        model = self._model
        permissions = ["read"] if self._mode == "offline" else ["read"]
        hello = HelloMessage(
            protocol_version=PROTOCOL_VERSION,
            supported_capabilities=list(DEFAULT_CAPABILITIES),
            schema_version=MODEL_SCHEMA_VERSION,
            workspace_ids=sorted(model.workspaces.keys()),
            contexts=sorted(model.contexts.keys()),
            mode=self._mode,
            permissions=permissions,
            compat_mode="read_only" if client.compat_mode == "read_only" else "full",
        )
        await self._send_message(client, hello)

    async def _send_fresh_snapshot(self, client: _ClientConnection) -> SnapshotMessage:
        stream_id = str(uuid.uuid4())
        snapshot_model = self._model.model_copy(deep=True)
        snapshot = SnapshotMessage(
            stream_id=stream_id,
            seq=snapshot_model.sequence,
            model=snapshot_model,
        )
        client.stream_id = stream_id
        await self._send_message(client, snapshot)
        return snapshot

    async def _handle_authenticated_message(
        self,
        client: _ClientConnection,
        raw: str,
    ) -> None:
        try:
            data = json.loads(raw)
            msg = _APP_MSG_ADAPTER.validate_python(data)
        except (json.JSONDecodeError, ValidationError):
            await self._send_message(
                client,
                ErrorMessage(
                    code="invalid_message",
                    message="Invalid protocol message",
                    recoverable=True,
                ),
            )
            return

        if client.compat_mode == "read_only" and msg.msg_type in MUTATING_COMMANDS:
            cmd_id = getattr(msg, "cmd_id", None)
            await self._send_message(
                client,
                ErrorMessage(
                    code="read_only_mode",
                    message=(
                        "Mutating commands are refused: connection is in read-only "
                        "compatible mode (protocol minor version mismatch)"
                    ),
                    cmd_id=cmd_id,
                    recoverable=True,
                ),
            )
            return

        handler = self._command_handlers.get(msg.msg_type)
        if handler is not None and isinstance(msg, RequestAiTaskMessage):
            await self._run_journalled_command(client, msg, handler)
            return

        if not isinstance(msg, AuthMessage):
            self._command_dispatch_count += 1

        if isinstance(msg, (RequestSnapshotMessage, SelectScopeMessage)):
            await self._send_fresh_snapshot(client)
            await self._send_message(
                client,
                AckMessage(cmd_id=msg.cmd_id, operation_id=msg.cmd_id, status="ok"),
            )
        elif isinstance(msg, PingMessage):
            await self._send_message(
                client,
                AckMessage(cmd_id=msg.cmd_id, status="pong"),
            )
        elif isinstance(msg, AuthMessage):
            await self._send_message(
                client,
                ErrorMessage(
                    code="already_authenticated",
                    message="Connection is already authenticated",
                    recoverable=True,
                ),
            )
        elif isinstance(msg, RequestAiTaskMessage):
            await self._send_message(
                client,
                ErrorMessage(
                    code="capability_unavailable",
                    message="AI tasks are disabled in Phase 0 offline mode",
                    cmd_id=msg.cmd_id,
                    recoverable=True,
                ),
            )

    async def _run_journalled_command(
        self,
        client: _ClientConnection,
        msg: RequestAiTaskMessage,
        handler: CommandHandler,
    ) -> None:
        journal = self._operation_journal
        assert journal is not None  # noqa: S101 - enforced by __init__
        operation_id = msg.cmd_id
        digest = hashlib.sha256(msg.model_dump_json().encode("utf-8")).hexdigest()
        record = journal.get(operation_id)
        if record is not None:
            await self._answer_from_journal(client, record, digest)
            return
        try:
            journal.create(operation_id, {"msg_type": msg.msg_type, "request_sha256": digest})
        except ValueError:
            await self._send_message(
                client,
                ErrorMessage(code="invalid_message", message="Invalid operation ID"),
            )
            return
        journal.transition(operation_id, "dispatched")
        self._command_dispatch_count += 1
        try:
            outcome = await handler(msg)
            record = journal.transition(operation_id, outcome)
        except Exception:
            record = journal.transition(operation_id, "unknown", reason="handler_error")
        except BaseException:
            journal.transition(operation_id, "unknown", reason="interrupted")
            raise
        await self._answer_from_journal(client, record, digest)

    async def _answer_from_journal(
        self,
        client: _ClientConnection,
        record: OperationRecord,
        digest: str,
    ) -> None:
        operation_id = record.operation_id
        reply: CoreToAppMessage
        if record.binding.get("request_sha256") != digest:
            reply = ErrorMessage(
                code="operation_id_conflict",
                message="Operation ID was already used for a different command",
                cmd_id=operation_id,
            )
        elif record.state in ("succeeded", "failed"):
            reply = AckMessage(
                cmd_id=operation_id,
                operation_id=operation_id,
                status="ok" if record.state == "succeeded" else "error",
            )
        else:
            reply = ErrorMessage(
                code="operation_outcome_unknown",
                message="Operation outcome is not confirmed; it will not be repeated",
                cmd_id=operation_id,
            )
        await self._send_message(client, reply)

    async def _handle_client(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
    ) -> None:
        client = _ClientConnection(writer=writer, send_lock=asyncio.Lock())
        self._clients.add(client)
        try:
            if not await self._perform_handshake(reader, writer):
                return
            if not await self._authenticate_client(reader, client):
                return

            await self._send_hello(client)
            await self._send_fresh_snapshot(client)

            while True:
                raw = await self._read_text_message(reader, client)
                if raw is None:
                    return
                await self._handle_authenticated_message(client, raw)
        except _WsProtocolError as exc:
            await self._close_ws(client, exc.code, exc.reason)
        except UnicodeDecodeError:
            await self._close_ws(client, CLOSE_PROTOCOL_ERROR, "invalid_utf8")
        except (ConnectionError, OSError):
            return
        finally:
            self._clients.discard(client)
            with suppress(OSError):
                writer.close()
                await writer.wait_closed()
