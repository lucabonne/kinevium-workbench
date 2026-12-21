"""Tests for Phase 0 loopback WebSocket handshake, synthetic graph, and --serve subprocess."""

from __future__ import annotations

import asyncio
import base64
import json
import os
import secrets
import struct
import subprocess
import sys
from pathlib import Path
from typing import Any, Literal

import pytest

from kinevium_core.operations import OperationJournal
from kinevium_core.protocol.messages import (
    PROTOCOL_VERSION,
    AppToCoreMessage,
    DeltaMessage,
    HelloMessage,
    SnapshotMessage,
    StreamTracker,
    negotiate_compat_mode,
)
from kinevium_core.server import (
    CLOSE_AUTH_FAILED,
    CoreWsServer,
    build_synthetic_delta,
    build_synthetic_model,
    validate_loopback_host,
)
from kinevium_core.server.ws_server import (
    CLOSE_MESSAGE_TOO_BIG,
    CLOSE_PROTOCOL_ERROR,
    CLOSE_PROTOCOL_INCOMPATIBLE,
    _encode_ws_frame,
)

CORE_ROOT = Path(__file__).resolve().parents[1]


def _make_masked_frame(opcode: int, payload: bytes) -> bytes:
    mask_key = os.urandom(4)
    header = bytearray([0x80 | (opcode & 0x0F)])
    length = len(payload)
    if length < 126:
        header.append(0x80 | length)
    elif length < 65536:
        header.append(0x80 | 126)
        header.extend(struct.pack("!H", length))
    else:
        header.append(0x80 | 127)
        header.extend(struct.pack("!Q", length))
    masked = bytes(b ^ mask_key[i & 3] for i, b in enumerate(payload))
    return bytes(header) + mask_key + masked


class _WsTestClient:
    """Minimal RFC 6455 test client using stdlib asyncio."""

    def __init__(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self.reader = reader
        self.writer = writer

    @classmethod
    async def open_raw(
        cls,
        host: str,
        port: int,
        *,
        origin: str | None = None,
    ) -> tuple[str, _WsTestClient]:
        reader, writer = await asyncio.open_connection(host, port)
        key = base64.b64encode(os.urandom(16)).decode("ascii")
        lines = [
            "GET / HTTP/1.1",
            f"Host: {host}:{port}",
            "Upgrade: websocket",
            "Connection: Upgrade",
            f"Sec-WebSocket-Key: {key}",
            "Sec-WebSocket-Version: 13",
        ]
        if origin is not None:
            lines.append(f"Origin: {origin}")
        req = ("\r\n".join(lines) + "\r\n\r\n").encode("ascii")
        writer.write(req)
        await writer.drain()

        status_block = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), timeout=3.0)
        status_line = status_block.decode("latin-1").split("\r\n", 1)[0]
        return status_line, cls(reader, writer)

    @classmethod
    async def connect(cls, host: str, port: int, *, origin: str | None = None) -> _WsTestClient:
        status_line, client = await cls.open_raw(host, port, origin=origin)
        assert "101 Switching Protocols" in status_line, f"unexpected status: {status_line}"
        return client

    async def send_json(self, payload: dict[str, Any]) -> None:
        raw = json.dumps(payload).encode("utf-8")
        self.writer.write(_make_masked_frame(0x1, raw))
        await self.writer.drain()

    async def send_raw_frame(self, frame: bytes) -> None:
        self.writer.write(frame)
        await self.writer.drain()

    async def recv_frame(self, timeout: float = 3.0) -> tuple[int, bytes]:
        b1, b2 = await asyncio.wait_for(self.reader.readexactly(2), timeout=timeout)
        opcode = b1 & 0x0F
        length = b2 & 0x7F
        if length == 126:
            (length,) = struct.unpack("!H", await self.reader.readexactly(2))
        elif length == 127:
            (length,) = struct.unpack("!Q", await self.reader.readexactly(8))
        payload = await self.reader.readexactly(length) if length else b""
        return opcode, payload

    async def recv_json(self, timeout: float = 3.0) -> dict[str, Any]:
        opcode, payload = await self.recv_frame(timeout=timeout)
        assert opcode == 0x1, f"expected text frame, got opcode {opcode}"
        parsed: dict[str, Any] = json.loads(payload.decode("utf-8"))
        return parsed

    async def recv_close(self, timeout: float = 3.0) -> tuple[int, str]:
        opcode, payload = await self.recv_frame(timeout=timeout)
        assert opcode == 0x8, f"expected close frame, got opcode {opcode}"
        (code,) = struct.unpack("!H", payload[:2])
        reason = payload[2:].decode("utf-8", errors="replace")
        return code, reason

    async def close(self) -> None:
        self.writer.close()
        await self.writer.wait_closed()


def test_synthetic_model_offline_invariants() -> None:
    model = build_synthetic_model()
    assert model.validate_references() == []
    assert model.repositories == {}

    ws = model.workspaces["ws-demo"]
    assert ws.trust_state == "untrusted"
    target = model.targets["target-recorded-demo"]
    assert target.kind == "recorded"
    assert target.environment == "recorded"

    lidar_versions = [s for s in model.sources.values() if s.source_id == "src-lidar-driver"]
    assert len(lidar_versions) == 2
    assert model.runtime["rt-lidar"].provenance_revision_id is None
    assert model.associations["assoc-lidar"].status == "unresolved"
    assert model.associations["assoc-lidar"].source_version_id is None
    assert len(model.topics["topic-obstacles"].interface_ids) == 2

    updated, delta = build_synthetic_delta(model, "stream-1")
    assert updated.sequence == model.sequence + 1
    tracker = StreamTracker()
    tracker.apply_snapshot(SnapshotMessage(stream_id="stream-1", seq=model.sequence, model=model))
    assert tracker.apply_delta(delta) == "applied"
    assert tracker.last_seq == updated.sequence


def test_non_loopback_host_and_weak_tokens_refused() -> None:
    token = secrets.token_urlsafe(24)
    for host in ("0.0.0.0", "localhost", "::1", "192.168.1.5"):  # noqa: S104
        with pytest.raises(ValueError, match="non-loopback"):
            validate_loopback_host(host)
        with pytest.raises(ValueError, match="non-loopback"):
            CoreWsServer(token=token, host=host)

    for bad_token in ("", "short", "has space in token 1234", "newline\ntoken_12345678"):
        with pytest.raises(ValueError):
            CoreWsServer(token=bad_token)


def test_valid_auth_hello_snapshot_and_delta() -> None:
    async def scenario() -> None:
        token = secrets.token_urlsafe(24)
        server = CoreWsServer(token=token, mode="offline")
        host, port = await server.start()
        try:
            client = await _WsTestClient.connect(host, port)
            try:
                await client.send_json({"msg_type": "auth", "token": token})
                hello_raw = await client.recv_json()
                snap_raw = await client.recv_json()

                hello = HelloMessage.model_validate(hello_raw)
                assert hello.protocol_version == PROTOCOL_VERSION
                assert hello.schema_version == 1
                assert hello.mode == "offline"

                snap = SnapshotMessage.model_validate(snap_raw)
                assert snap.seq == snap.model.sequence
                assert snap.model.validate_references() == []

                tracker = StreamTracker()
                tracker.apply_snapshot(snap)

                await client.send_json({"msg_type": "ping", "cmd_id": "p1", "t": 1.0})
                ack = await client.recv_json()
                assert ack["msg_type"] == "ack"
                assert ack["status"] == "pong"

                await server.push_synthetic_delta()
                delta_raw = await client.recv_json()
                delta = DeltaMessage.model_validate(delta_raw)
                assert delta.stream_id == snap.stream_id
                assert tracker.apply_delta(delta) == "applied"
            finally:
                await client.close()
        finally:
            await server.stop()

    asyncio.run(scenario())


def test_negotiate_compat_mode_matrix() -> None:
    assert negotiate_compat_mode("1.0", "1.0") == "full"
    assert negotiate_compat_mode("1.0", "1.3") == "read_only"
    assert negotiate_compat_mode("1.2", "1.0") == "read_only"
    assert negotiate_compat_mode("1.0", None) == "read_only"
    assert negotiate_compat_mode("1.0", "2.0") is None
    assert negotiate_compat_mode("1.0", "garbage") is None
    assert negotiate_compat_mode("1.0", "1") is None


async def _auth_with_version(token: str, version: str | None) -> tuple[Any, ...]:
    server = CoreWsServer(token=token)
    host, port = await server.start()
    client = await _WsTestClient.connect(host, port)
    auth: dict[str, Any] = {"msg_type": "auth", "token": token}
    if version is not None:
        auth["client_protocol_version"] = version
    await client.send_json(auth)
    return server, client


def test_same_version_connects_full_mode_and_allows_commands() -> None:
    async def scenario() -> None:
        token = secrets.token_urlsafe(24)
        server, client = await _auth_with_version(token, PROTOCOL_VERSION)
        try:
            hello = HelloMessage.model_validate(await client.recv_json())
            assert hello.compat_mode == "full"
            await client.recv_json()  # snapshot
            await client.send_json(
                {
                    "msg_type": "request_ai_task",
                    "cmd_id": "ai-1",
                    "request_kind": "explain",
                    "source_id": "src-lidar-driver",
                }
            )
            err = await client.recv_json()
            assert err["code"] == "capability_unavailable"
        finally:
            await client.close()
            await server.stop()

    asyncio.run(scenario())


def test_minor_mismatch_connects_read_only_and_refuses_mutating_commands() -> None:
    async def scenario() -> None:
        token = secrets.token_urlsafe(24)
        major = PROTOCOL_VERSION.split(".")[0]
        server, client = await _auth_with_version(token, f"{major}.99")
        try:
            hello = HelloMessage.model_validate(await client.recv_json())
            assert hello.compat_mode == "read_only"
            assert hello.permissions == ["read"]
            snap = SnapshotMessage.model_validate(await client.recv_json())
            assert snap.model.validate_references() == []

            # Mutating command is refused core-side.
            await client.send_json(
                {
                    "msg_type": "request_ai_task",
                    "cmd_id": "ai-2",
                    "request_kind": "explain",
                    "source_id": "src-lidar-driver",
                }
            )
            err = await client.recv_json()
            assert err["msg_type"] == "error"
            assert err["code"] == "read_only_mode"
            assert err["cmd_id"] == "ai-2"

            # Read-only subset still works.
            await client.send_json({"msg_type": "ping", "cmd_id": "p-ro", "t": 1.0})
            ack = await client.recv_json()
            assert ack["status"] == "pong"
            await client.send_json({"msg_type": "request_snapshot", "cmd_id": "rs-ro"})
            assert (await client.recv_json())["msg_type"] == "snapshot"
        finally:
            await client.close()
            await server.stop()

    asyncio.run(scenario())


def test_missing_client_version_defaults_to_read_only() -> None:
    async def scenario() -> None:
        token = secrets.token_urlsafe(24)
        server, client = await _auth_with_version(token, None)
        try:
            hello = HelloMessage.model_validate(await client.recv_json())
            assert hello.compat_mode == "read_only"
        finally:
            await client.close()
            await server.stop()

    asyncio.run(scenario())


def test_major_mismatch_refused_with_clear_error_and_no_snapshot() -> None:
    async def scenario() -> None:
        token = secrets.token_urlsafe(24)
        server, client = await _auth_with_version(token, "99.0")
        try:
            err = await client.recv_json()
            assert err["msg_type"] == "error"
            assert err["code"] == "protocol_incompatible"
            assert err["recoverable"] is False
            assert "99.0" in err["message"]
            code, reason = await client.recv_close()
            assert code == CLOSE_PROTOCOL_INCOMPATIBLE
            assert reason == "protocol_incompatible"
            assert server.authenticated_count == 0
        finally:
            await client.close()
            await server.stop()

    asyncio.run(scenario())


def test_wrong_token_rejected_4401_without_snapshot() -> None:
    async def scenario() -> None:
        token = secrets.token_urlsafe(24)
        server = CoreWsServer(token=token)
        host, port = await server.start()
        try:
            client = await _WsTestClient.connect(host, port)
            try:
                await client.send_json({"msg_type": "auth", "token": "wrong_" + token})
                err = await client.recv_json()
                assert err["msg_type"] == "error"
                assert err["code"] == "auth_failed"
                assert err["recoverable"] is False
                code, reason = await client.recv_close()
                assert code == CLOSE_AUTH_FAILED
                assert reason == "auth_failed"
            finally:
                await client.close()
            assert server.authenticated_count == 0
        finally:
            await server.stop()

    asyncio.run(scenario())


def test_non_auth_first_message_rejected_4401() -> None:
    async def scenario() -> None:
        token = secrets.token_urlsafe(24)
        server = CoreWsServer(token=token)
        host, port = await server.start()
        try:
            client = await _WsTestClient.connect(host, port)
            try:
                await client.send_json({"msg_type": "request_snapshot", "cmd_id": "sneaky"})
                err = await client.recv_json()
                assert err["msg_type"] == "error"
                assert err["code"] == "auth_failed"
                code, _ = await client.recv_close()
                assert code == CLOSE_AUTH_FAILED
            finally:
                await client.close()
        finally:
            await server.stop()

    asyncio.run(scenario())


def test_missing_auth_times_out_4401() -> None:
    async def scenario() -> None:
        token = secrets.token_urlsafe(24)
        server = CoreWsServer(token=token, auth_timeout=0.15)
        host, port = await server.start()
        try:
            client = await _WsTestClient.connect(host, port)
            try:
                err = await client.recv_json(timeout=2.0)
                assert err["msg_type"] == "error"
                assert err["code"] == "auth_timeout"
                assert err["recoverable"] is False
                code, _ = await client.recv_close(timeout=2.0)
                assert code == CLOSE_AUTH_FAILED
            finally:
                await client.close()
        finally:
            await server.stop()

    asyncio.run(scenario())


def test_unexpected_origin_rejected() -> None:
    async def scenario() -> None:
        token = secrets.token_urlsafe(24)
        server = CoreWsServer(
            token=token,
            allowed_origins=frozenset({"app://kinevium"}),
        )
        host, port = await server.start()
        try:
            for bad_origin in ("https://evil.example", "null", "", "http://127.0.0.1:9999"):
                status_line, client = await _WsTestClient.open_raw(host, port, origin=bad_origin)
                await client.close()
                assert "403 Forbidden" in status_line

            ok_client = await _WsTestClient.connect(host, port, origin="app://kinevium")
            await ok_client.close()
        finally:
            await server.stop()

    asyncio.run(scenario())


def test_frame_size_and_masking_enforced() -> None:
    async def scenario() -> None:
        token = secrets.token_urlsafe(24)
        server = CoreWsServer(token=token, max_frame_size=1024)
        host, port = await server.start()
        try:
            # Oversized masked frame -> 1009
            big = await _WsTestClient.connect(host, port)
            try:
                await big.send_raw_frame(_make_masked_frame(0x1, b"x" * 2048))
                code, _ = await big.recv_close()
                assert code == CLOSE_MESSAGE_TOO_BIG
            finally:
                await big.close()

            # Unmasked client frame -> 1002
            unmasked = await _WsTestClient.connect(host, port)
            try:
                await unmasked.send_raw_frame(_encode_ws_frame(0x1, b'{"msg_type":"ping"}'))
                code, _ = await unmasked.recv_close()
                assert code == CLOSE_PROTOCOL_ERROR
            finally:
                await unmasked.close()
        finally:
            await server.stop()

    asyncio.run(scenario())


def test_request_snapshot_and_reconnect_issue_fresh_stream_ids() -> None:
    async def scenario() -> None:
        token = secrets.token_urlsafe(24)
        server = CoreWsServer(token=token)
        host, port = await server.start()
        seen_streams: set[str] = set()
        try:
            c1 = await _WsTestClient.connect(host, port)
            try:
                await c1.send_json({"msg_type": "auth", "token": token})
                _ = await c1.recv_json()  # hello
                snap1 = SnapshotMessage.model_validate(await c1.recv_json())
                seen_streams.add(snap1.stream_id)

                await c1.send_json({"msg_type": "request_snapshot", "cmd_id": "rs-1"})
                snap2 = SnapshotMessage.model_validate(await c1.recv_json())
                ack = await c1.recv_json()
                assert ack["msg_type"] == "ack"
                assert snap2.stream_id not in seen_streams
                seen_streams.add(snap2.stream_id)
            finally:
                await c1.close()

            c2 = await _WsTestClient.connect(host, port)
            try:
                await c2.send_json({"msg_type": "auth", "token": token})
                _ = await c2.recv_json()  # hello
                snap3 = SnapshotMessage.model_validate(await c2.recv_json())
                assert snap3.stream_id not in seen_streams
                seen_streams.add(snap3.stream_id)
            finally:
                await c2.close()
        finally:
            await server.stop()

        assert len(seen_streams) == 3

    asyncio.run(scenario())


def test_subprocess_serve_stdin_token_and_cmdline_hygiene() -> None:
    token = secrets.token_urlsafe(24)
    env = {**os.environ, "PYTHONPATH": str(CORE_ROOT)}
    proc = subprocess.Popen(
        [sys.executable, "-m", "kinevium_core", "--serve"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=env,
    )
    try:
        assert proc.stdin is not None
        assert proc.stdout is not None
        proc.stdin.write((json.dumps({"token": token, "mode": "offline"}) + "\n").encode("utf-8"))
        proc.stdin.flush()

        ready_line = proc.stdout.readline().decode("utf-8")
        assert ready_line, f"no readiness line; stderr={proc.stderr.read() if proc.stderr else ''}"
        ready = json.loads(ready_line)
        assert ready["ready"] is True
        assert ready["host"] == "127.0.0.1"
        assert ready["protocol_version"] == PROTOCOL_VERSION
        assert ready["schema_version"] == 1
        assert token not in ready_line

        cmdline_path = Path(f"/proc/{proc.pid}/cmdline")
        if cmdline_path.exists():
            cmdline_bytes = cmdline_path.read_bytes()
            assert token.encode("utf-8") not in cmdline_bytes

        async def verify_auth() -> None:
            bad = await _WsTestClient.connect(ready["host"], ready["port"])
            try:
                await bad.send_json({"msg_type": "auth", "token": "bad-" + token})
                err = await bad.recv_json()
                assert err["code"] == "auth_failed"
                code, _ = await bad.recv_close()
                assert code == CLOSE_AUTH_FAILED
            finally:
                await bad.close()

            good = await _WsTestClient.connect(ready["host"], ready["port"])
            try:
                await good.send_json({"msg_type": "auth", "token": token})
                hello = await good.recv_json()
                snap = await good.recv_json()
                assert hello["msg_type"] == "hello"
                assert snap["msg_type"] == "snapshot"
            finally:
                await good.close()

        asyncio.run(verify_auth())

        proc.stdin.close()
        exit_code = proc.wait(timeout=5.0)
        assert exit_code == 0
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=3.0)


def test_subprocess_refuses_token_on_argv_and_missing_stdin() -> None:
    token = secrets.token_urlsafe(24)
    env = {**os.environ, "PYTHONPATH": str(CORE_ROOT)}

    argv_res = subprocess.run(  # noqa: S603
        [sys.executable, "-m", "kinevium_core", "--serve", "--token", token],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    assert argv_res.returncode != 0

    empty_stdin = subprocess.run(
        [sys.executable, "-m", "kinevium_core", "--serve"],
        input="",
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    assert empty_stdin.returncode == 1
    assert "stdin" in empty_stdin.stderr

    short_tok = subprocess.run(
        [sys.executable, "-m", "kinevium_core", "--serve"],
        input=json.dumps({"token": "too-short"}) + "\n",
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    assert short_tok.returncode == 1
    assert "too-short" not in short_tok.stderr


_MODEL_COLLECTIONS = (
    "workspaces",
    "repositories",
    "revisions",
    "targets",
    "environments",
    "contexts",
    "sources",
    "runtime",
    "associations",
    "topics",
    "issues",
)


def _entity_ids(model: Any) -> dict[str, frozenset[str]]:
    return {name: frozenset(getattr(model, name).keys()) for name in _MODEL_COLLECTIONS}


async def _drain_until_close(client: _WsTestClient) -> list[dict[str, Any]]:
    """Collect every JSON frame the core sends until it closes the connection."""
    frames: list[dict[str, Any]] = []
    for _ in range(10):
        opcode, payload = await client.recv_frame()
        if opcode == 0x8:
            return frames
        frames.append(json.loads(payload.decode("utf-8")))
    raise AssertionError("core kept the connection open")


def test_no_model_data_before_auth_even_when_client_sends_requests_first() -> None:
    """P0-13 / E02: nothing but a generic auth error may precede successful authentication."""

    async def scenario() -> None:
        token = secrets.token_urlsafe(24)
        server = CoreWsServer(token=token)
        host, port = await server.start()
        try:
            for first in (
                {"msg_type": "request_snapshot", "cmd_id": "early-1"},
                {"msg_type": "select_scope", "cmd_id": "early-2"},
                {"msg_type": "ping", "cmd_id": "early-3", "t": 1.0},
                {"msg_type": "auth", "token": "wrong_" + token},
                # §24.1: read-only/minor-mismatch negotiation must not skip authentication.
                {
                    "msg_type": "auth",
                    "token": "wrong_" + token,
                    "client_protocol_version": "1.9",
                },
            ):
                client = await _WsTestClient.connect(host, port)
                try:
                    await client.send_json(first)
                    frames = await _drain_until_close(client)
                finally:
                    await client.close()
                assert [f["msg_type"] for f in frames] == ["error"]
                assert frames[0]["code"] == "auth_failed"
                blob = json.dumps(frames)
                for needle in ("srcver-lidar", "ws-demo", "stream_id", "topic-scan", token):
                    assert needle not in blob
            assert server.authenticated_count == 0
            assert server.command_dispatch_count == 0
        finally:
            await server.stop()

    asyncio.run(scenario())


def test_read_only_mode_still_requires_valid_auth_and_never_relaxes_it() -> None:
    async def scenario() -> None:
        token = secrets.token_urlsafe(24)
        server = CoreWsServer(token=token)
        host, port = await server.start()
        try:
            client = await _WsTestClient.connect(host, port)
            try:
                await client.send_json(
                    {"msg_type": "auth", "token": token, "client_protocol_version": "1.9"}
                )
                hello = await client.recv_json()
                assert hello["compat_mode"] == "read_only"
                assert "mutate" not in hello["permissions"]
                await client.recv_json()  # snapshot
                # Re-authenticating cannot upgrade the connection out of read-only mode.
                await client.send_json({"msg_type": "auth", "token": token})
                err = await client.recv_json()
                assert err["code"] == "already_authenticated"
                await client.send_json(
                    {
                        "msg_type": "request_ai_task",
                        "cmd_id": "m1",
                        "request_kind": "explain",
                        "source_id": "src-lidar-driver",
                    }
                )
                err = await client.recv_json()
                assert err["code"] == "read_only_mode"
                assert server.command_dispatch_count == 0
            finally:
                await client.close()
        finally:
            await server.stop()

    asyncio.run(scenario())


class _MutatingProbe:
    """Test-only mutating handler: counts executions; optionally never returns."""

    def __init__(self, *, hang: bool = False) -> None:
        self.executions = 0
        self.hang = hang
        self.started = asyncio.Event()

    async def __call__(self, msg: AppToCoreMessage) -> Literal["succeeded", "failed"]:
        self.executions += 1
        self.started.set()
        if self.hang:
            await asyncio.Event().wait()
        return "succeeded"


def _mutating_server(
    token: str, probe: _MutatingProbe, journal_dir: Path
) -> tuple[CoreWsServer, OperationJournal]:
    journal = OperationJournal(journal_dir)
    server = CoreWsServer(
        token=token,
        command_handlers={"request_ai_task": probe},
        operation_journal=journal,
    )
    return server, journal


def _mutating_command(operation_id: str, source_id: str = "src-lidar-driver") -> dict[str, Any]:
    return {
        "msg_type": "request_ai_task",
        "cmd_id": operation_id,
        "request_kind": "explain",
        "source_id": source_id,
    }


async def _authed_full(host: str, port: int, token: str) -> tuple[_WsTestClient, SnapshotMessage]:
    client = await _WsTestClient.connect(host, port)
    await client.send_json(
        {"msg_type": "auth", "token": token, "client_protocol_version": PROTOCOL_VERSION}
    )
    await client.recv_json()  # hello
    return client, SnapshotMessage.model_validate(await client.recv_json())


async def _assert_answered_from_journal(client: _WsTestClient, operation_id: str) -> None:
    await client.send_json(_mutating_command(operation_id))
    reply = await client.recv_json()
    assert (reply["msg_type"], reply["operation_id"], reply["status"]) == (
        "ack",
        operation_id,
        "ok",
    )


def test_core_restart_never_replays_pre_restart_commands(tmp_path: Path) -> None:
    """P0-13 / D70: a restarted core replays nothing and never re-executes an operation ID."""

    async def scenario() -> None:
        token = secrets.token_urlsafe(24)
        probe = _MutatingProbe()
        first, journal = _mutating_server(token, probe, tmp_path)
        host, port = await first.start()
        client = await _WsTestClient.connect(host, port)
        await client.send_json(
            {"msg_type": "auth", "token": token, "client_protocol_version": PROTOCOL_VERSION}
        )
        await client.recv_json()
        snap_before = SnapshotMessage.model_validate(await client.recv_json())
        await _assert_answered_from_journal(client, "mutating-1")
        assert first.command_dispatch_count == probe.executions == 1

        # Kill the core mid-session; the client keeps its stale view and unknown outcome.
        await first.stop()
        journal.close()
        await client.close()

        # Restarted process: fresh counters and streams, same journal on disk.
        second, journal2 = _mutating_server(token, probe, tmp_path)
        host2, port2 = await second.start()
        try:
            client2, snap_after = await _authed_full(host2, port2, token)
            try:
                assert snap_after.stream_id != snap_before.stream_id
                with pytest.raises(asyncio.TimeoutError):
                    await client2.recv_json(timeout=0.3)  # nothing replayed or pushed
                assert second.command_dispatch_count == 0
                assert probe.executions == 1
                await _assert_answered_from_journal(client2, "mutating-1")
                assert second.command_dispatch_count == 0
                assert probe.executions == 1
            finally:
                await client2.close()
        finally:
            await second.stop()
            journal2.close()

    asyncio.run(scenario())


def test_core_killed_mid_command_reports_unknown_and_never_reexecutes(tmp_path: Path) -> None:
    async def scenario() -> None:
        token = secrets.token_urlsafe(24)
        probe = _MutatingProbe(hang=True)
        first, journal = _mutating_server(token, probe, tmp_path)
        host, port = await first.start()
        client, _ = await _authed_full(host, port, token)
        await client.send_json(_mutating_command("mutating-2"))
        await asyncio.wait_for(probe.started.wait(), timeout=3.0)
        assert first.command_dispatch_count == 1
        await first.stop()
        journal.close()
        await client.close()

        second, journal2 = _mutating_server(token, probe, tmp_path)
        host, port = await second.start()
        try:
            client2, _ = await _authed_full(host, port, token)
            try:
                record = journal2.get("mutating-2")
                assert record is not None and record.state == "unknown"
                await client2.send_json(_mutating_command("mutating-2"))
                err = await client2.recv_json()
                assert err["code"] == "operation_outcome_unknown"
                await client2.send_json(_mutating_command("mutating-2", "src-other"))
                err = await client2.recv_json()
                assert err["code"] == "operation_id_conflict"
                assert probe.executions == 1
                assert second.command_dispatch_count == 0
            finally:
                await client2.close()
        finally:
            await second.stop()
            journal2.close()

    asyncio.run(scenario())


def test_d70_regression_4_duplicate_gap_old_stream_never_runs_mutation_twice(
    tmp_path: Path,
) -> None:
    """§17.2 regression scenario 4, with a mutation actually in flight across the gap."""

    async def scenario() -> None:
        token = secrets.token_urlsafe(24)
        probe = _MutatingProbe()
        server, journal = _mutating_server(token, probe, tmp_path)
        host, port = await server.start()
        try:
            tracker = StreamTracker()
            c1, snap1 = await _authed_full(host, port, token)
            tracker.apply_snapshot(snap1)
            await server.push_synthetic_delta()
            live = DeltaMessage.model_validate(await c1.recv_json())
            assert tracker.apply_delta(live) == "applied"

            # The command is sent; the link is abandoned before the ack is read.
            await c1.send_json(_mutating_command("mutating-3"))
            await asyncio.wait_for(probe.started.wait(), timeout=3.0)
            await c1.close()
            assert server.command_dispatch_count == probe.executions == 1

            assert tracker.apply_delta(live) == "ignored_duplicate"
            gap = live.model_copy(update={"prev_seq": live.seq + 1, "seq": live.seq + 2})
            assert tracker.apply_delta(gap) == "resync_required"

            c2, snap2 = await _authed_full(host, port, token)
            try:
                tracker.apply_snapshot(snap2)
                delayed = live.model_copy(update={"seq": live.seq + 1, "prev_seq": live.seq})
                assert tracker.apply_delta(delayed) == "ignored_old_stream"
                assert tracker.model == server.model
                assert probe.executions == server.command_dispatch_count == 1
                await _assert_answered_from_journal(c2, "mutating-3")
                assert probe.executions == server.command_dispatch_count == 1
            finally:
                await c2.close()
        finally:
            await server.stop()
            journal.close()

    asyncio.run(scenario())


def test_command_handler_injection_is_restricted_and_unused_in_production(
    tmp_path: Path,
) -> None:
    token = secrets.token_urlsafe(24)
    probe = _MutatingProbe()
    with pytest.raises(ValueError, match="operation_journal"):
        CoreWsServer(token=token, command_handlers={"request_ai_task": probe})
    journal = OperationJournal(tmp_path)
    with pytest.raises(ValueError, match="MUTATING_COMMANDS"):
        CoreWsServer(token=token, command_handlers={"ping": probe}, operation_journal=journal)

    async def scenario() -> None:
        server = CoreWsServer(
            token=token,
            command_handlers={"request_ai_task": probe},
            operation_journal=journal,
        )
        host, port = await server.start()
        try:
            client = await _WsTestClient.connect(host, port)
            try:
                await client.send_json({"msg_type": "auth", "token": token})  # read-only
                await client.recv_json()
                await client.recv_json()
                await client.send_json(_mutating_command("mutating-ro"))
                assert (await client.recv_json())["code"] == "read_only_mode"
                assert probe.executions == 0
                assert journal.records() == []
            finally:
                await client.close()
        finally:
            await server.stop()

    asyncio.run(scenario())
    journal.close()

    for source in (CORE_ROOT / "kinevium_core").rglob("*.py"):
        if source.name != "ws_server.py":
            assert "command_handlers" not in source.read_text(encoding="utf-8"), source


def test_e02_bad_token_then_two_revisions_duplicate_gap_late_stream_one_replacement(
    tmp_path: Path,
) -> None:
    """E02: bad credential, two revisions, duplicate + gap + late old-stream, one replacement."""

    async def scenario() -> None:
        token = secrets.token_urlsafe(24)
        probe = _MutatingProbe()
        server, journal = _mutating_server(token, probe, tmp_path)
        host, port = await server.start()
        try:
            bad = await _WsTestClient.connect(host, port)
            try:
                await bad.send_json({"msg_type": "auth", "token": "wrong_" + token})
                assert [f["msg_type"] for f in await _drain_until_close(bad)] == ["error"]
            finally:
                await bad.close()

            tracker = StreamTracker()
            c1 = await _WsTestClient.connect(host, port)
            try:
                await c1.send_json(
                    {
                        "msg_type": "auth",
                        "token": token,
                        "client_protocol_version": PROTOCOL_VERSION,
                    }
                )
                await c1.recv_json()
                snap1 = SnapshotMessage.model_validate(await c1.recv_json())
                tracker.apply_snapshot(snap1)
                assert tracker.model is not None
                revisions_of_lidar = {
                    s.revision_id
                    for s in tracker.model.sources.values()
                    if s.source_id == "src-lidar-driver"
                }
                assert revisions_of_lidar == {"rev-v1", "rev-v2"}
                ids_before = _entity_ids(tracker.model)
                await _assert_answered_from_journal(c1, "mutating-e02")
                assert server.command_dispatch_count == probe.executions == 1

                delta = await server.push_synthetic_delta()
                live = DeltaMessage.model_validate(await c1.recv_json())
                assert tracker.apply_delta(live) == "applied"
                old_stream_delta = live.model_copy()

                assert tracker.apply_delta(live) == "ignored_duplicate"
                assert not tracker.stale
                gap = delta.model_copy(
                    update={
                        "stream_id": snap1.stream_id,
                        "prev_seq": live.seq + 1,
                        "seq": live.seq + 2,
                    }
                )
                assert tracker.apply_delta(gap) == "resync_required"
                assert tracker.stale
                dispatched_before = server.command_dispatch_count
            finally:
                await c1.close()

            c2 = await _WsTestClient.connect(host, port)
            try:
                await c2.send_json(
                    {
                        "msg_type": "auth",
                        "token": token,
                        "client_protocol_version": PROTOCOL_VERSION,
                    }
                )
                await c2.recv_json()
                snap2 = SnapshotMessage.model_validate(await c2.recv_json())
                assert snap2.stream_id != snap1.stream_id
                # Frozen view ignores further events until the replacement snapshot arrives.
                assert tracker.apply_delta(old_stream_delta) == "ignored_stale"
                assert tracker.stale
                tracker.apply_snapshot(snap2)
                with pytest.raises(asyncio.TimeoutError):
                    await c2.recv_json(timeout=0.3)  # exactly one replacement snapshot
                # Late event from the pre-reconnect stream is ignored without touching the view.
                assert tracker.apply_delta(old_stream_delta) == "ignored_old_stream"
                assert not tracker.stale
                assert tracker.model is not None
                assert _entity_ids(tracker.model) == ids_before
                assert {
                    s.revision_id
                    for s in tracker.model.sources.values()
                    if s.source_id == "src-lidar-driver"
                } == {"rev-v1", "rev-v2"}
                assert server.command_dispatch_count == dispatched_before == 1
                assert probe.executions == 1
                await _assert_answered_from_journal(c2, "mutating-e02")
                assert server.command_dispatch_count == probe.executions == 1
            finally:
                await c2.close()
        finally:
            await server.stop()
            journal.close()

    asyncio.run(scenario())
