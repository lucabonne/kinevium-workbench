"""Tests for SSH-style pairing, QR encoding, cert lifecycle, and protocol negotiation.

Runs on apt-only system Python (design D30) with zero external pip dependencies.
"""

from __future__ import annotations

import asyncio
import faulthandler
import json
import logging
import os
import secrets
import ssl
import stat
import time
from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest

from kinevium_agent.certs import (
    CERT_VALIDITY_DAYS,
    CertificateExpiredError,
    CertificateRevokedError,
    CertStore,
    CertStoreError,
    InsecureStateDirError,
    PinMismatchError,
    is_cert_valid,
    perform_client_cert_renewal,
)
from kinevium_agent.compat import (
    WsHandshakeError,
    build_client_ssl_context,
    build_pairing_client_ssl_context,
    connect_tls,
    format_fingerprint_colon,
)
from kinevium_agent.pairing import (
    MAX_FAILED_ATTEMPTS,
    MAX_PAIRING_WINDOW_S,
    FingerprintMismatchError,
    MtlsServer,
    PairingRejectedError,
    PairingServer,
    PairingWindow,
    RateLimitedError,
    RateLimiter,
    ReplayDetectedError,
    build_pairing_uri,
    default_manifest,
    generate_pairing_token,
    open_mtls_session,
    pair_with_agent,
    parse_pairing_uri,
)
from kinevium_agent.protocol import (
    DEFAULT_MUTATING_CAPABILITIES,
    DEFAULT_READ_ONLY_CAPABILITIES,
    CapabilityManifest,
    NegotiationResult,
    ProtocolEnvelope,
    ProtocolError,
    negotiate_capabilities,
    validate_command,
)
from kinevium_agent.qr import (
    _ALIGNMENT_COORDS,
    _FORMAT_MASK,
    _VERSION_SPECS,
    QrCode,
    compute_format_bits,
    compute_version_bits,
    encode_qr,
    render_qr_terminal,
    rs_check_syndrome,
)


@pytest.fixture(autouse=True)
def _test_watchdog() -> Iterator[None]:
    """Fail fast with a Python traceback if an async pairing test stalls."""
    faulthandler.dump_traceback_later(15.0, repeat=False, exit=True)
    try:
        yield
    finally:
        faulthandler.cancel_dump_traceback_later()


def _decode_qr_byte_mode(qr: QrCode) -> bytes:
    """Minimal ISO 18004 decoder used strictly to verify encoder round-trip correctness."""
    size = qr.size
    grid = qr.matrix

    # Read Copy 1 format bits and verify Copy 2 matches.
    tl_coords = (
        (0, 8),
        (1, 8),
        (2, 8),
        (3, 8),
        (4, 8),
        (5, 8),
        (7, 8),
        (8, 8),
        (8, 7),
        (8, 5),
        (8, 4),
        (8, 3),
        (8, 2),
        (8, 1),
        (8, 0),
    )
    fmt1 = 0
    for bit_idx, (row, col) in enumerate(tl_coords):
        if grid[row][col]:
            fmt1 |= 1 << bit_idx
    fmt2 = 0
    for offset in range(7):
        if grid[size - 1 - offset][8]:
            fmt2 |= 1 << (14 - offset)
    for offset in range(8):
        if grid[8][size - 8 + offset]:
            fmt2 |= 1 << (7 - offset)
    assert fmt1 == fmt2

    raw_fmt = fmt1 ^ _FORMAT_MASK
    ec_bits = (raw_fmt >> 13) & 0b11
    mask = (raw_fmt >> 10) & 0b111
    ec_level = {0b01: "L", 0b00: "M"}[ec_bits]
    assert ec_level == qr.ec_level
    assert mask == qr.mask
    assert compute_format_bits(ec_level, mask) == fmt1

    # Recompute reserved mask identically to spec geometry.
    reserved = [[False] * size for _ in range(size)]
    for top, left in ((0, 0), (0, size - 7), (size - 7, 0)):
        for dr in range(-1, 8):
            for dc in range(-1, 8):
                r, c = top + dr, left + dc
                if 0 <= r < size and 0 <= c < size:
                    reserved[r][c] = True
    coords = _ALIGNMENT_COORDS[qr.version]
    last = size - 7
    for rc in coords:
        for cc in coords:
            if (rc, cc) in ((6, 6), (6, last), (last, 6)):
                continue
            for dr in range(-2, 3):
                for dc in range(-2, 3):
                    reserved[rc + dr][cc + dc] = True
    for idx in range(8, size - 8):
        reserved[6][idx] = True
        reserved[idx][6] = True
    for col in range(9):
        reserved[8][col] = True
    for row in range(8):
        reserved[row][8] = True
    for col in range(size - 8, size):
        reserved[8][col] = True
    for row in range(size - 8, size):
        reserved[row][8] = True
    if qr.version >= 7:
        for bit_idx in range(18):
            r = size - 11 + (bit_idx % 3)
            c = bit_idx // 3
            reserved[r][c] = True
            reserved[c][r] = True

    def _is_masked(m: int, r: int, c: int) -> bool:
        return (
            (r + c) % 2 == 0
            if m == 0
            else r % 2 == 0
            if m == 1
            else c % 3 == 0
            if m == 2
            else (r + c) % 3 == 0
            if m == 3
            else (r // 2 + c // 3) % 2 == 0
            if m == 4
            else (r * c) % 2 + (r * c) % 3 == 0
            if m == 5
            else ((r * c) % 2 + (r * c) % 3) % 2 == 0
            if m == 6
            else ((r + c) % 2 + (r * c) % 3) % 2 == 0
        )

    bits: list[int] = []
    col = size - 1
    going_up = True
    while col > 0:
        if col == 6:
            col -= 1
        rows = range(size - 1, -1, -1) if going_up else range(size)
        for row in rows:
            for dc in (0, -1):
                cc = col + dc
                if not reserved[row][cc]:
                    val = grid[row][cc]
                    if _is_masked(mask, row, cc):
                        val = not val
                    bits.append(1 if val else 0)
        col -= 2
        going_up = not going_up

    spec = _VERSION_SPECS[(qr.version, qr.ec_level)]
    total_blocks = spec.g1_blocks + spec.g2_blocks
    total_cw = spec.total_data_codewords + total_blocks * spec.ec_per_block
    codewords: list[int] = []
    for idx in range(total_cw):
        byte = 0
        for bit in bits[idx * 8 : (idx + 1) * 8]:
            byte = (byte << 1) | bit
        codewords.append(byte)

    # De-interleave data and ECC blocks, checking RS syndromes for every block!
    block_lengths = [spec.g1_data] * spec.g1_blocks + [spec.g2_data] * spec.g2_blocks
    data_blocks: list[list[int]] = [[] for _ in range(total_blocks)]
    pos = 0
    max_data = max(block_lengths)
    for byte_idx in range(max_data):
        for blk_idx in range(total_blocks):
            if byte_idx < block_lengths[blk_idx]:
                data_blocks[blk_idx].append(codewords[pos])
                pos += 1
    ec_blocks: list[list[int]] = [[] for _ in range(total_blocks)]
    for _ in range(spec.ec_per_block):
        for blk_idx in range(total_blocks):
            ec_blocks[blk_idx].append(codewords[pos])
            pos += 1

    for blk_idx in range(total_blocks):
        assert rs_check_syndrome(data_blocks[blk_idx] + ec_blocks[blk_idx], spec.ec_per_block)

    data_stream = [b for blk in data_blocks for b in blk]
    data_bits: list[int] = []
    for byte in data_stream:
        for shift in range(7, -1, -1):
            data_bits.append((byte >> shift) & 1)

    def _read_bits(start: int, count: int) -> int:
        out = 0
        for bit in data_bits[start : start + count]:
            out = (out << 1) | bit
        return out

    mode = _read_bits(0, 4)
    assert mode == 0b0100
    length = _read_bits(4, 8)
    decoded = bytes(_read_bits(12 + i * 8, 8) for i in range(length))
    return decoded


def _assert_finder_pattern(matrix: tuple[tuple[bool, ...], ...], top: int, left: int) -> None:
    expected = [
        [1, 1, 1, 1, 1, 1, 1],
        [1, 0, 0, 0, 0, 0, 1],
        [1, 0, 1, 1, 1, 0, 1],
        [1, 0, 1, 1, 1, 0, 1],
        [1, 0, 1, 1, 1, 0, 1],
        [1, 0, 0, 0, 0, 0, 1],
        [1, 1, 1, 1, 1, 1, 1],
    ]
    for r in range(7):
        for c in range(7):
            assert matrix[top + r][left + c] is bool(expected[r][c])


def test_qr_format_and_version_vectors_and_roundtrip() -> None:
    # ISO/IEC 18004 Table C.1 & D.1 test vectors.
    assert compute_format_bits("L", 0) == 0x77C4
    assert compute_version_bits(7) == 0x07C94

    fake_fp = "a1b2c3d4" * 8
    tok = generate_pairing_token()
    uri = build_pairing_uri(fake_fp, tok)
    assert len(uri) == 123

    qr_l = encode_qr(uri, ec_level="L")
    assert qr_l.version == 6
    assert qr_l.size == 41
    _assert_finder_pattern(qr_l.matrix, 0, 0)
    _assert_finder_pattern(qr_l.matrix, 0, qr_l.size - 7)
    _assert_finder_pattern(qr_l.matrix, qr_l.size - 7, 0)
    assert qr_l.matrix[qr_l.size - 8][8] is True
    assert _decode_qr_byte_mode(qr_l) == uri.encode("utf-8")

    qr_m = encode_qr(uri, ec_level="M")
    assert qr_m.version == 8
    assert _decode_qr_byte_mode(qr_m) == uri.encode("utf-8")

    # Test short, boundary, and multi-block payloads across versions 1-9.
    for sample in (b"hi", b"kinevium-0123456789", b"A" * 50, b"B" * 84, b"C" * 160):
        for level in ("L", "M"):
            qr = encode_qr(sample, ec_level=level)
            assert _decode_qr_byte_mode(qr) == sample

    with pytest.raises(ValueError):
        encode_qr(b"X" * 300, ec_level="L")

    rendered = render_qr_terminal(uri, ec_level="L", quiet_zone=4)
    lines = rendered.splitlines()
    assert len(lines) == (qr_l.size + 8 + 1) // 2
    assert all(len(line) == qr_l.size + 8 for line in lines)
    # Top and bottom quiet-zone rows are completely solid light cells ('█') on dark terminals.
    assert lines[0] == "\u2588" * (qr_l.size + 8)
    assert lines[1] == "\u2588" * (qr_l.size + 8)
    assert lines[-1] == "\u2588" * (qr_l.size + 8)
    assert any(ch in rendered for ch in ("\u2580", "\u2584"))

    inverted = render_qr_terminal(uri, ec_level="L", quiet_zone=4, invert=True)
    inv_lines = inverted.splitlines()
    assert inv_lines[0] == " " * (qr_l.size + 8)


def test_pairing_uri_validation() -> None:
    fp = "0123456789abcdef" * 4
    tok = generate_pairing_token()
    uri = build_pairing_uri(fp, tok)
    parsed = parse_pairing_uri(uri)
    assert parsed.fingerprint_hex == fp
    assert parsed.token == tok
    assert tok not in repr(parsed)

    with pytest.raises(ValueError):
        generate_pairing_token(15)
    with pytest.raises(ValueError):
        parse_pairing_uri("https://example.com?fp=" + fp + "&tok=" + tok)
    with pytest.raises(ValueError):
        parse_pairing_uri(f"kinevium-pair://v1?fp=deadbeef&tok={tok}")
    with pytest.raises(ValueError):
        parse_pairing_uri(f"kinevium-pair://v1?fp={fp}&tok={tok}&extra=1")


def test_happy_path_pair_mtls_negotiate_renew_and_repair(tmp_path: Path) -> None:
    server_store = CertStore(tmp_path / "server")
    client_store = CertStore(tmp_path / "client")
    server_id = server_store.load_or_create_identity("kinevium-agent-test")
    # 30 days left: renewal is due.
    client_id = client_store.load_or_create_identity("kinevium-client-test", validity_days=30)

    assert server_id.not_after - server_id.not_before == timedelta(days=CERT_VALIDITY_DAYS)
    assert server_store.needs_renewal(now=server_id.not_after - timedelta(days=31)) is False
    assert server_store.needs_renewal(now=server_id.not_after - timedelta(days=30)) is True
    assert is_cert_valid(server_id.cert_pem) is True

    async def _run() -> None:
        limiter = RateLimiter(server_store.state_dir)
        window = PairingWindow(limiter, window_s=60)
        token = window.token
        uri = build_pairing_uri(server_id.fingerprint_hex, token)
        parsed = parse_pairing_uri(uri)
        pairing_server = PairingServer(server_store, window)

        seen_confirm: list[tuple[str, str]] = []

        def confirm(fp_hex: str, fp_colon: str) -> bool:
            seen_confirm.append((fp_hex, fp_colon))
            return fp_hex == parsed.fingerprint_hex

        async with pairing_server.serve() as p_handle:
            result = await pair_with_agent(
                ("127.0.0.1", p_handle.port),
                parsed.token,
                client_store,
                confirm,
                expected_fingerprint=parsed.fingerprint_hex,
                client_label="laptop",
            )

        assert result.server_fingerprint == server_id.fingerprint_hex
        assert result.client_fingerprint == client_id.fingerprint_hex
        assert seen_confirm == [
            (server_id.fingerprint_hex, format_fingerprint_colon(server_id.fingerprint_hex))
        ]
        assert window.is_open is False
        assert window.close_reason == "paired"
        assert server_store.get_peer(client_id.fingerprint_hex) is not None
        assert client_store.get_peer(server_id.fingerprint_hex) is not None

        async def _echo_snapshot(
            env: ProtocolEnvelope, _neg: NegotiationResult, peer_fp: str
        ) -> dict[str, Any]:
            return {"command": env.command, "peer": peer_fp}

        mtls_server = MtlsServer(
            server_store,
            local_manifest=default_manifest("robot-1"),
            command_handlers={"graph.get_snapshot": _echo_snapshot, "params.set": _echo_snapshot},
        )
        old_client_fp = client_id.fingerprint_hex

        async with (
            mtls_server.serve() as m_handle,
            open_mtls_session(
                ("127.0.0.1", m_handle.port),
                client_store,
                server_id.fingerprint_hex,
                local_manifest=default_manifest("desktop-1"),
            ) as session,
        ):
            assert session.negotiation.compatible is True
            assert session.negotiation.mutations_allowed is True
            assert session.negotiation.read_only_fallback is False
            env = ProtocolEnvelope(
                message_id=secrets.token_urlsafe(16),
                timestamp_s=time.time(),
                command="graph.get_snapshot",
                payload={},
            )
            await session.conn.send_text(env.encode())
            reply = json.loads(await session.conn.recv_text(timeout=5.0))
            assert reply["ok"] is True
            assert reply["result"]["peer"] == old_client_fp

            # Perform mutual cert renewal over the existing authenticated mTLS session.
            renewed = await perform_client_cert_renewal(
                session.conn,
                client_store,
                "kinevium-client-renewed",
                server_fingerprint=server_id.fingerprint_hex,
                confirm_renewal=lambda old_fp, new_fp: old_fp != new_fp,
            )

        assert renewed.fingerprint_hex != old_client_fp
        assert server_store.is_revoked(old_client_fp) is True
        assert server_store.get_peer(old_client_fp) is None
        assert server_store.get_peer(renewed.fingerprint_hex) is not None

        # Restarted mTLS server rejects old retired cert at TLS layer and accepts new cert!
        mtls_server2 = MtlsServer(
            server_store,
            local_manifest=default_manifest("robot-1"),
            command_handlers={"graph.get_snapshot": _echo_snapshot},
        )
        async with mtls_server2.serve() as m2_handle:
            old_ctx = build_client_ssl_context(
                cert_pem=client_id.cert_pem,
                key_pem=client_id.key_pem,
                server_ca_pem=server_id.cert_pem,
            )
            with pytest.raises((ssl.SSLError, WsHandshakeError)):
                async with connect_tls(
                    f"wss://127.0.0.1:{m2_handle.port}",
                    old_ctx,
                    server_hostname="127.0.0.1",
                ) as conn:
                    await conn.send_text("should-fail")
                    await conn.recv_text(timeout=2.0)

            async with open_mtls_session(
                ("127.0.0.1", m2_handle.port),
                client_store,
                server_id.fingerprint_hex,
                local_manifest=default_manifest("desktop-1"),
            ) as session2:
                assert session2.server_fingerprint == server_id.fingerprint_hex

        # repair_reset revokes old peer association, deletes local identity, enables re-pair.
        revoked = server_store.repair_reset()
        assert revoked == [renewed.fingerprint_hex]
        assert server_store.is_revoked(renewed.fingerprint_hex) is True
        assert not (server_store.state_dir / "identity.key").exists()
        repaired_server_id = server_store.load_or_create_identity("kinevium-agent-repaired")
        assert repaired_server_id.fingerprint_hex != server_id.fingerprint_hex

    asyncio.run(_run())


def test_negative_wrong_fingerprint_sends_zero_token_bytes(tmp_path: Path) -> None:
    server_store = CertStore(tmp_path / "server")
    client_store = CertStore(tmp_path / "client")
    server_id = server_store.load_or_create_identity("agent")
    client_store.load_or_create_identity("client")

    async def _run() -> None:
        limiter = RateLimiter(server_store.state_dir)
        window = PairingWindow(limiter, window_s=60)
        server = PairingServer(server_store, window)
        async with server.serve() as handle:
            with pytest.raises(FingerprintMismatchError):
                await pair_with_agent(
                    ("127.0.0.1", handle.port),
                    window.token,
                    client_store,
                    lambda _hex, _colon: False,
                )
            # Server must NEVER have received any token or client cert bytes!
            assert server.received_frame_count == 0
            assert window.is_open is True

            # URI expected_fingerprint mismatch also aborts before sending a single byte.
            wrong_fp = "f" * 64
            with pytest.raises(FingerprintMismatchError):
                await pair_with_agent(
                    ("127.0.0.1", handle.port),
                    window.token,
                    client_store,
                    lambda _hex, _colon: True,
                    expected_fingerprint=wrong_fp,
                )
            assert server.received_frame_count == 0
            assert server_store.list_peers() == []
            assert server_id.fingerprint_hex != wrong_fp

    asyncio.run(_run())


def test_negative_wrong_token_reuse_expiry_and_persistent_lockout(tmp_path: Path) -> None:
    now_holder = [1_700_000_000.0]

    def fake_clock() -> float:
        return now_holder[0]

    server_store = CertStore(tmp_path / "server")
    client_store = CertStore(tmp_path / "client")
    server_store.load_or_create_identity("agent")
    client_store.load_or_create_identity("client")

    async def _run() -> None:
        limiter = RateLimiter(server_store.state_dir, clock=fake_clock, base_backoff_s=10.0)
        window = PairingWindow(limiter, window_s=60, clock=fake_clock)
        real_token = window.token
        server = PairingServer(server_store, window)

        # Wrong token fails and counts attempts; 3 attempts close window.
        async with server.serve() as handle:
            for expected_rem in range(MAX_FAILED_ATTEMPTS - 1, -1, -1):
                with pytest.raises(PairingRejectedError):
                    await pair_with_agent(
                        ("127.0.0.1", handle.port),
                        "wrong-token-" + secrets.token_urlsafe(16),
                        client_store,
                        lambda _h, _c: True,
                    )
                assert window.attempts_remaining == expected_rem

        assert window.is_open is False
        assert window.close_reason == "max_attempts_exceeded"

        # Reopening a window using a FRESH RateLimiter instance cannot bypass lockout!
        fresh_limiter = RateLimiter(server_store.state_dir, clock=fake_clock, base_backoff_s=10.0)
        with pytest.raises(RateLimitedError) as exc_info:
            PairingWindow(fresh_limiter, window_s=60, clock=fake_clock)
        assert exc_info.value.retry_after_s == pytest.approx(10.0)

        # After backoff expires, a new failure doubles backoff exponentially (20s).
        now_holder[0] += 11.0
        reopened = PairingWindow(fresh_limiter, window_s=60, clock=fake_clock)
        ok, reason = reopened.validate_and_consume(
            "still-wrong-" + secrets.token_urlsafe(16),
            secrets.token_urlsafe(16),
            "127.0.0.1",
        )
        assert ok is False and reason == "invalid_token"
        assert fresh_limiter.global_retry_after() == pytest.approx(20.0)

        # Expired pairing window rejects token.
        now_holder[0] += 25.0
        exp_window = PairingWindow(fresh_limiter, window_s=30, clock=fake_clock)
        tok2 = exp_window.token
        now_holder[0] += 31.0
        assert exp_window.is_open is False
        assert exp_window.close_reason == "window_expired"
        ok, reason = exp_window.validate_and_consume(tok2, secrets.token_urlsafe(16), "127.0.0.1")
        assert ok is False and reason == "window_expired"

        # Reused one-time token is rejected both in same window and across reopened window.
        single_win = PairingWindow(fresh_limiter, window_s=60, clock=fake_clock)
        single_tok = single_win.token
        ok, reason = single_win.validate_and_consume(
            single_tok, secrets.token_urlsafe(16), "127.0.0.1"
        )
        assert ok is True and reason == "paired"
        assert single_win.is_open is False
        ok2, reason2 = single_win.validate_and_consume(
            single_tok, secrets.token_urlsafe(16), "127.0.0.1"
        )
        assert ok2 is False and reason2 == "paired"

        reuse_win = PairingWindow(fresh_limiter, window_s=60, clock=fake_clock, token=single_tok)
        ok3, reason3 = reuse_win.validate_and_consume(
            single_tok, secrets.token_urlsafe(16), "127.0.0.1"
        )
        assert ok3 is False and reason3 == "token_reused"
        assert real_token != single_tok

        # Window lifetime > 300s is forbidden.
        with pytest.raises(ValueError):
            PairingWindow(fresh_limiter, window_s=MAX_PAIRING_WINDOW_S + 1, clock=fake_clock)

    asyncio.run(_run())


def test_negative_revoked_cert_terminates_active_session_and_rejects_reconnect(
    tmp_path: Path,
) -> None:
    server_store = CertStore(tmp_path / "server")
    client1_store = CertStore(tmp_path / "client1")
    client2_store = CertStore(tmp_path / "client2")
    server_id = server_store.load_or_create_identity("agent")
    c1 = client1_store.load_or_create_identity("client-1")
    client2_store.load_or_create_identity("client-2")

    server_store.pin_peer(c1.cert_pem, label="c1")
    server_store.pin_peer(client2_store.load_identity().cert_pem, label="c2")
    client1_store.pin_peer(server_id.cert_pem, label="agent")

    invalidated: list[str] = []
    server_store.register_revocation_hook(lambda fp: invalidated.append(fp))

    approval_invalidated: list[str] = []

    async def _noop(env: ProtocolEnvelope, _n: NegotiationResult, _p: str) -> dict[str, Any]:
        return {"ok": env.command}

    async def _run() -> None:
        mtls_server = MtlsServer(
            server_store,
            command_handlers={"graph.get_snapshot": _noop},
            on_invalidate_approvals=lambda fp: approval_invalidated.append(fp),
        )
        async with mtls_server.serve() as handle:
            async with open_mtls_session(
                ("127.0.0.1", handle.port),
                client1_store,
                server_id.fingerprint_hex,
            ) as session:
                # Active session works before revocation.
                env = ProtocolEnvelope(
                    message_id=secrets.token_urlsafe(16),
                    timestamp_s=time.time(),
                    command="graph.get_snapshot",
                )
                await session.conn.send_text(env.encode())
                assert json.loads(await session.conn.recv_text(timeout=5.0))["ok"] is True

                # Revoke peer while session is active!
                server_store.revoke_peer(c1.fingerprint_hex, reason="compromised")
                assert invalidated == [c1.fingerprint_hex]
                assert approval_invalidated == [c1.fingerprint_hex]

                # Active session MUST be terminated (cannot deliver subsequent commands).
                env2 = ProtocolEnvelope(
                    message_id=secrets.token_urlsafe(16),
                    timestamp_s=time.time(),
                    command="graph.get_snapshot",
                )
                with pytest.raises(Exception):  # noqa: B017
                    await session.conn.send_text(env2.encode())
                    await session.conn.recv_text(timeout=2.0)

            # New connection on the SAME running server is rejected immediately.
            with pytest.raises((ssl.SSLError, WsHandshakeError, PairingRejectedError, Exception)):
                async with open_mtls_session(
                    ("127.0.0.1", handle.port),
                    client1_store,
                    server_id.fingerprint_hex,
                ):
                    pytest.fail("Revoked client must not open a new session")

        # Restarted server (client2 still trusted) rejects client1 at TLS layer!
        mtls_server2 = MtlsServer(server_store, command_handlers={"graph.get_snapshot": _noop})
        async with mtls_server2.serve() as handle2:
            ctx = build_client_ssl_context(
                cert_pem=c1.cert_pem,
                key_pem=c1.key_pem,
                server_ca_pem=server_id.cert_pem,
            )
            with pytest.raises((ssl.SSLError, WsHandshakeError)):
                async with connect_tls(
                    f"wss://127.0.0.1:{handle2.port}",
                    ctx,
                    server_hostname="127.0.0.1",
                ) as conn:
                    await conn.send_text("blocked")
                    await conn.recv_text(timeout=2.0)

    asyncio.run(_run())


def test_negative_expired_cert_changed_target_and_unauthenticated_client(tmp_path: Path) -> None:
    server_store = CertStore(tmp_path / "server")
    rogue_store = CertStore(tmp_path / "rogue")
    client_store = CertStore(tmp_path / "client")
    server_id = server_store.load_or_create_identity("agent")
    rogue_store.load_or_create_identity("rogue-agent")
    client_id = client_store.load_or_create_identity("client")

    future = datetime.now(timezone.utc) + timedelta(days=400)
    assert is_cert_valid(server_id.cert_pem, now=future) is False
    with pytest.raises(CertificateExpiredError):
        server_store.pin_peer(client_id.cert_pem, now=future)

    server_store.pin_peer(client_id.cert_pem)
    rogue_store.pin_peer(client_id.cert_pem)
    client_store.pin_peer(server_id.cert_pem)

    with pytest.raises(CertificateExpiredError):
        server_store.verify_peer_cert(client_id.cert_pem, now=future)

    async def _run() -> None:
        # 1. Expired cert rejected in open_mtls_session & pair_with_agent.
        with pytest.raises(CertificateExpiredError):
            async with open_mtls_session(
                ("127.0.0.1", 9443),
                client_store,
                server_id.fingerprint_hex,
                now=future,
            ):
                pytest.fail("Expired cert must be rejected")

        # 2. Changed target identity (rogue server presenting different cert on same port).
        rogue_server = MtlsServer(rogue_store)
        async with rogue_server.serve() as r_handle:
            with pytest.raises((ssl.SSLError, PinMismatchError, WsHandshakeError)):
                async with open_mtls_session(
                    ("127.0.0.1", r_handle.port),
                    client_store,
                    server_id.fingerprint_hex,
                ):
                    pytest.fail("Changed target cert must be rejected")

        # 3. Unauthenticated client (no cert AND unpinned cert) rejected at TLS layer.
        unauth_store = CertStore(tmp_path / "unauth")
        unauth_id = unauth_store.load_or_create_identity("intruder")
        called = False

        async def _handler(_e: ProtocolEnvelope, _n: NegotiationResult, _p: str) -> dict[str, Any]:
            nonlocal called
            called = True
            return {}

        mtls_server = MtlsServer(server_store, command_handlers={"graph.get_snapshot": _handler})
        async with mtls_server.serve() as handle:
            no_cert_ctx = build_client_ssl_context(server_ca_pem=server_id.cert_pem)
            with pytest.raises((ssl.SSLError, WsHandshakeError)):
                async with connect_tls(
                    f"wss://127.0.0.1:{handle.port}",
                    no_cert_ctx,
                    server_hostname="127.0.0.1",
                ) as conn:
                    await conn.send_text("no-cert")
                    await conn.recv_text(timeout=2.0)

            unpinned_ctx = build_client_ssl_context(
                cert_pem=unauth_id.cert_pem,
                key_pem=unauth_id.key_pem,
                server_ca_pem=server_id.cert_pem,
            )
            with pytest.raises((ssl.SSLError, WsHandshakeError)):
                async with connect_tls(
                    f"wss://127.0.0.1:{handle.port}",
                    unpinned_ctx,
                    server_hostname="127.0.0.1",
                ) as conn:
                    await conn.send_text("unpinned-cert")
                    await conn.recv_text(timeout=2.0)

        assert called is False

        # Revoked server pin rejected by client before connecting.
        client_store.revoke_peer(server_id.fingerprint_hex)
        with pytest.raises(CertificateRevokedError):
            async with open_mtls_session(
                ("127.0.0.1", 9443),
                client_store,
                server_id.fingerprint_hex,
            ):
                pytest.fail("Revoked server pin must be rejected")

    asyncio.run(_run())


def test_negative_replay_and_forged_client_cert_pop_failure(tmp_path: Path) -> None:
    server_store = CertStore(tmp_path / "server")
    victim_store = CertStore(tmp_path / "victim")
    attacker_store = CertStore(tmp_path / "attacker")
    server_id = server_store.load_or_create_identity("agent")
    victim_id = victim_store.load_or_create_identity("victim")
    attacker_id = attacker_store.load_or_create_identity("attacker")

    async def _run() -> None:
        limiter = RateLimiter(server_store.state_dir)
        window = PairingWindow(limiter, window_s=60)
        p_server = PairingServer(server_store, window, pop_timeout=0.5)
        fixed_nonce = secrets.token_urlsafe(24)

        async with p_server.serve() as handle:
            # 1. Attacker submits victim's public cert PEM without victim's private key!
            ctx = build_pairing_client_ssl_context()
            async with connect_tls(f"wss://127.0.0.1:{handle.port}", ctx) as conn:
                await conn.send_text(
                    json.dumps(
                        {
                            "type": "pair_request",
                            "token": window.token,
                            "nonce": fixed_nonce,
                            "client_cert_pem": victim_id.cert_pem.decode("ascii"),
                            "label": "forged",
                        }
                    )
                )
                challenge_msg = json.loads(await conn.recv_text(timeout=5.0))
                assert challenge_msg["type"] == "pair_pop_challenge"

                # Connect to PoP port with attacker's key (does not match victim cert!).
                bad_ctx = build_client_ssl_context(
                    cert_pem=attacker_id.cert_pem,
                    key_pem=attacker_id.key_pem,
                    server_ca_pem=server_id.cert_pem,
                )
                with pytest.raises((ssl.SSLError, WsHandshakeError)):
                    async with connect_tls(
                        f"wss://127.0.0.1:{challenge_msg['pop_port']}",
                        bad_ctx,
                        server_hostname="127.0.0.1",
                    ) as pop_conn:
                        await pop_conn.send_text(
                            json.dumps(
                                {
                                    "type": "pair_pop_response",
                                    "challenge": challenge_msg["challenge"],
                                }
                            )
                        )
                        await pop_conn.recv_text(timeout=2.0)
                err_msg = json.loads(await conn.recv_text(timeout=5.0))
                assert err_msg["type"] == "pair_error"
                assert err_msg["reason"] == "pop_failed"

            assert server_store.get_peer(victim_id.fingerprint_hex) is None

            # 2. Replaying the exact same pairing nonce is rejected!
            with pytest.raises(ReplayDetectedError):
                await pair_with_agent(
                    ("127.0.0.1", handle.port),
                    window.token,
                    victim_store,
                    lambda _h, _c: True,
                    nonce=fixed_nonce,
                )

        # 3. Replaying auth hello nonce and envelope message_id on mTLS server is rejected!
        server_store.pin_peer(victim_id.cert_pem)
        victim_store.pin_peer(server_id.cert_pem)
        exec_count = 0

        async def _count(_e: ProtocolEnvelope, _n: NegotiationResult, _p: str) -> dict[str, Any]:
            nonlocal exec_count
            exec_count += 1
            return {"count": exec_count}

        mtls_server = MtlsServer(server_store, command_handlers={"graph.get_snapshot": _count})
        auth_nonce = secrets.token_urlsafe(24)
        msg_id = secrets.token_urlsafe(16)
        async with mtls_server.serve() as m_handle:
            async with open_mtls_session(
                ("127.0.0.1", m_handle.port),
                victim_store,
                server_id.fingerprint_hex,
                handshake_nonce=auth_nonce,
            ) as session:
                env = ProtocolEnvelope(
                    message_id=msg_id,
                    timestamp_s=time.time(),
                    command="graph.get_snapshot",
                )
                await session.conn.send_text(env.encode())
                assert json.loads(await session.conn.recv_text(timeout=5.0))["ok"] is True
                # Replaying same envelope message_id must fail.
                await session.conn.send_text(env.encode())
                replay_resp = json.loads(await session.conn.recv_text(timeout=5.0))
                assert replay_resp["ok"] is False
                assert replay_resp["error"] == "replay_detected"

            with pytest.raises(ReplayDetectedError):
                async with open_mtls_session(
                    ("127.0.0.1", m_handle.port),
                    victim_store,
                    server_id.fingerprint_hex,
                    handshake_nonce=auth_nonce,
                ):
                    pytest.fail("Replayed hello nonce must be rejected")

        assert exec_count == 1

    asyncio.run(_run())


def test_secret_leak_audit_logs_output_and_state_files(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    captured_logs: list[str] = []

    class _ListHandler(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            captured_logs.append(self.format(record))

    root = logging.getLogger()
    handler = _ListHandler()
    old_level = root.level
    root.setLevel(logging.DEBUG)
    root.addHandler(handler)
    try:
        server_store = CertStore(tmp_path / "server")
        client_store = CertStore(tmp_path / "client")
        s_id = server_store.load_or_create_identity("agent")
        c_id = client_store.load_or_create_identity("client")
        server_key_body = s_id.key_pem.decode("ascii").splitlines()[1]
        client_key_body = c_id.key_pem.decode("ascii").splitlines()[1]

        async def _run() -> str:
            limiter = RateLimiter(server_store.state_dir)
            window = PairingWindow(limiter, window_s=60)
            tok = window.token
            p_server = PairingServer(server_store, window)
            async with p_server.serve() as handle:
                with pytest.raises(FingerprintMismatchError):
                    await pair_with_agent(
                        ("127.0.0.1", handle.port), tok, client_store, lambda _h, _c: False
                    )
                with pytest.raises(PairingRejectedError):
                    await pair_with_agent(
                        ("127.0.0.1", handle.port),
                        "bad-tok-" + secrets.token_urlsafe(16),
                        client_store,
                        lambda _h, _c: True,
                    )
                await pair_with_agent(
                    ("127.0.0.1", handle.port), tok, client_store, lambda _h, _c: True
                )
            return tok

        token = asyncio.run(_run())
    finally:
        root.removeHandler(handler)
        root.setLevel(old_level)

    io_cap = capsys.readouterr()
    log_text = "\n".join(captured_logs)
    for secret in (token, server_key_body, client_key_body):
        assert secret not in log_text
        assert secret not in io_cap.out
        assert secret not in io_cap.err

    for root_dir in (server_store.state_dir, client_store.state_dir):
        assert stat.S_IMODE(os.lstat(root_dir).st_mode) == 0o700
        for file_path in root_dir.iterdir():
            assert stat.S_IMODE(os.lstat(file_path).st_mode) == 0o600
            text = file_path.read_text(encoding="utf-8")
            assert token not in text
            if file_path.name != "identity.key":
                assert server_key_body not in text
                assert client_key_body not in text


def test_protocol_negotiation_mixed_versions_and_unknown_commands() -> None:
    full_caps = {**DEFAULT_READ_ONLY_CAPABILITIES, **DEFAULT_MUTATING_CAPABILITIES}
    base = CapabilityManifest(
        capabilities=full_caps,
        protocol_major=1,
        protocol_minor=0,
        schema_version="1.0",
        auth_version=1,
        mutating_capabilities=frozenset(DEFAULT_MUTATING_CAPABILITIES),
    )

    # 1. Exact match allows mutations.
    exact = negotiate_capabilities(base, base)
    assert exact.compatible is True
    assert exact.read_only_fallback is False
    assert exact.mutations_allowed is True
    assert validate_command("params.set", exact) == (True, "ok")
    assert validate_command("shell.exec", exact) == (False, "unknown_command")

    # 2. Compatible minor difference degrades to read-only subset (mutations_allowed=False).
    newer_minor = CapabilityManifest(
        capabilities={**full_caps, "diagnostics.extra": "1.0"},
        protocol_major=1,
        protocol_minor=1,
        schema_version="1.0",
        auth_version=1,
        mutating_capabilities=frozenset(DEFAULT_MUTATING_CAPABILITIES),
    )
    degraded = negotiate_capabilities(base, newer_minor)
    assert degraded.compatible is True
    assert degraded.read_only_fallback is True
    assert degraded.mutations_allowed is False
    assert "graph.inspect" in degraded.active_capabilities
    assert "params.write" not in degraded.active_capabilities
    assert "params.write" in degraded.disabled_capabilities
    assert validate_command("graph.get_snapshot", degraded) == (True, "ok")
    assert validate_command("params.set", degraded) == (False, "mutations_disabled")
    assert validate_command("shell.exec", degraded) == (False, "unknown_command")

    # 3. Partial capability major mismatch also disables all mutations.
    cap_mismatch = CapabilityManifest(
        capabilities={**full_caps, "graph.inspect": "1.0", "topics.sample": "2.0"},
        protocol_major=1,
        protocol_minor=0,
        schema_version="1.0",
        auth_version=1,
        mutating_capabilities=frozenset(DEFAULT_MUTATING_CAPABILITIES),
    )
    partial = negotiate_capabilities(base, cap_mismatch)
    assert partial.compatible is True
    assert partial.mutations_allowed is False
    assert "topics.sample" not in partial.active_capabilities

    # 4. Incompatible major / schema / auth fail closed!
    for bad_peer in (
        CapabilityManifest(capabilities=full_caps, protocol_major=2, schema_version="1.0"),
        CapabilityManifest(capabilities=full_caps, protocol_major=1, schema_version="2.0"),
        CapabilityManifest(capabilities=full_caps, protocol_major=1, auth_version=2),
    ):
        res = negotiate_capabilities(base, bad_peer)
        assert res.compatible is False
        assert res.mutations_allowed is False
        assert res.active_capabilities == {}

    # 5. Unknown extra envelope & manifest fields are ignored safely.
    raw_env = json.dumps(
        {
            "protocol_major": 1,
            "protocol_minor": 0,
            "schema_version": "1.0",
            "message_id": secrets.token_urlsafe(16),
            "timestamp_s": time.time(),
            "command": "graph.get_snapshot",
            "payload": {},
            "future_field": "ignored",
        }
    )
    decoded_env = ProtocolEnvelope.decode(raw_env)
    assert decoded_env.command == "graph.get_snapshot"

    # NaN compares false with everything, so it must never reach a freshness check.
    for bad_ts in ("NaN", "Infinity", "-Infinity", "1" + "0" * 400, "true", '"1"', "null"):
        fields = json.loads(raw_env) | {"timestamp_s": "@"}
        with pytest.raises(ProtocolError, match="timestamp_s"):
            ProtocolEnvelope.decode(json.dumps(fields).replace('"@"', bad_ts))

    manifest_dict = base.to_dict()
    manifest_dict["future_manifest_field"] = 42
    assert CapabilityManifest.from_dict(manifest_dict).capabilities == base.capabilities

    # End-to-end check on MtlsServer: read-only degradation blocks mutations on wire,
    # and incompatible major refuses connection fail-closed.
    import tempfile

    with tempfile.TemporaryDirectory() as tmp_str:
        tmp = Path(tmp_str)
        srv_store = CertStore(tmp / "srv")
        cli_store = CertStore(tmp / "cli")
        srv_id = srv_store.load_or_create_identity("srv")
        cli_id = cli_store.load_or_create_identity("cli")
        srv_store.pin_peer(cli_id.cert_pem)
        cli_store.pin_peer(srv_id.cert_pem)

        mut_called = False

        async def _handler(
            env: ProtocolEnvelope, _neg: NegotiationResult, _fp: str
        ) -> dict[str, Any]:
            nonlocal mut_called
            if env.command == "params.set":
                mut_called = True
            return {"cmd": env.command}

        async def _wire() -> None:
            server = MtlsServer(
                srv_store,
                local_manifest=base,
                command_handlers={"graph.get_snapshot": _handler, "params.set": _handler},
            )
            async with server.serve() as handle:
                async with open_mtls_session(
                    ("127.0.0.1", handle.port),
                    cli_store,
                    srv_id.fingerprint_hex,
                    local_manifest=newer_minor,
                ) as session:
                    assert session.negotiation.read_only_fallback is True
                    assert session.negotiation.mutations_allowed is False
                    ro_env = ProtocolEnvelope(
                        message_id=secrets.token_urlsafe(16),
                        timestamp_s=time.time(),
                        command="graph.get_snapshot",
                    )
                    await session.conn.send_text(ro_env.encode())
                    assert json.loads(await session.conn.recv_text(timeout=5.0))["ok"] is True

                    mut_env = ProtocolEnvelope(
                        message_id=secrets.token_urlsafe(16),
                        timestamp_s=time.time(),
                        command="params.set",
                    )
                    await session.conn.send_text(mut_env.encode())
                    mut_resp = json.loads(await session.conn.recv_text(timeout=5.0))
                    assert mut_resp["ok"] is False
                    assert mut_resp["error"] == "mutations_disabled"

                bad_major = CapabilityManifest(
                    capabilities=full_caps, protocol_major=2, schema_version="1.0"
                )
                with pytest.raises(PairingRejectedError):
                    async with open_mtls_session(
                        ("127.0.0.1", handle.port),
                        cli_store,
                        srv_id.fingerprint_hex,
                        local_manifest=bad_major,
                    ):
                        pytest.fail("Incompatible major must be refused")

        asyncio.run(_wire())
        assert mut_called is False


def test_negative_insecure_state_dir_and_symlinks(tmp_path: Path) -> None:
    # 1. Group/world-readable file (0644) rejected.
    state_dir = tmp_path / "state_bad_file"
    store = CertStore(state_dir)
    store.load_or_create_identity("agent")
    key_path = state_dir / "identity.key"
    os.chmod(key_path, 0o644)
    with pytest.raises(InsecureStateDirError):
        store.load_identity()

    # 2. Insecure directory mode (0755) rejected by both CertStore and RateLimiter.
    wide_dir = tmp_path / "wide_dir"
    wide_dir.mkdir(mode=0o755)
    os.chmod(wide_dir, 0o755)  # noqa: S103
    with pytest.raises(InsecureStateDirError):
        CertStore(wide_dir)
    with pytest.raises(InsecureStateDirError):
        RateLimiter(wide_dir)

    # 3. Symlink state directory rejected.
    real_dir = tmp_path / "real_dir"
    real_dir.mkdir(mode=0o700)
    os.chmod(real_dir, 0o700)
    link_dir = tmp_path / "link_dir"
    link_dir.symlink_to(real_dir)
    with pytest.raises(InsecureStateDirError):
        CertStore(link_dir)

    # 4. Symlink state file rejected.
    file_dir = tmp_path / "file_symlink_dir"
    file_store = CertStore(file_dir)
    decoy = tmp_path / "decoy.json"
    decoy.write_text("{}", encoding="utf-8")
    os.chmod(decoy, 0o600)
    (file_dir / "trust_state.json").symlink_to(decoy)
    with pytest.raises(InsecureStateDirError):
        file_store.list_peers()

    # 5. Symlink rate_limit.json rejected.
    (file_dir / "rate_limit.json").symlink_to(decoy)
    limiter = RateLimiter(file_dir)
    with pytest.raises(InsecureStateDirError):
        limiter.check_allowed("127.0.0.1")


async def _snapshot(env: ProtocolEnvelope, _n: NegotiationResult, peer_fp: str) -> dict[str, Any]:
    return {"command": env.command, "peer": peer_fp}


def _snapshot_request() -> str:
    return ProtocolEnvelope(
        message_id=secrets.token_urlsafe(16),
        timestamp_s=time.time(),
        command="graph.get_snapshot",
    ).encode()


def _pinned_pair(
    tmp_path: Path, client_days: int = CERT_VALIDITY_DAYS
) -> tuple[CertStore, CertStore]:
    server, client = CertStore(tmp_path / "server"), CertStore(tmp_path / "client")
    server_id = server.load_or_create_identity("agent")
    client_id = client.load_or_create_identity("desktop", validity_days=client_days)
    server.pin_peer(client_id.cert_pem, label="desktop")
    client.pin_peer(server_id.cert_pem, label="agent")
    return server, client


def test_pairing_and_sessions_work_at_an_address_the_certificate_does_not_name(
    tmp_path: Path,
) -> None:
    """A robot is reached at its own address. 127.0.0.2 is not in the certificate's names."""
    host = "127.0.0.2"
    server, client = CertStore(tmp_path / "server"), CertStore(tmp_path / "client")
    server_fp = server.load_or_create_identity("agent").fingerprint_hex
    client_fp = client.load_or_create_identity("desktop").fingerprint_hex

    async def _run() -> None:
        window = PairingWindow(RateLimiter(server.state_dir), window_s=60)
        async with PairingServer(server, window, host=host).serve() as handle:
            await pair_with_agent(
                (host, handle.port), window.token, client, lambda fp, _c: fp == server_fp
            )
        mtls = MtlsServer(server, host=host, command_handlers={"graph.get_snapshot": _snapshot})
        async with (
            mtls.serve() as handle,
            open_mtls_session((host, handle.port), client, server_fp) as session,
        ):
            await session.conn.send_text(_snapshot_request())
            reply = json.loads(await session.conn.recv_text(timeout=5.0))
            assert reply["result"]["peer"] == client_fp

        # Without name checks the pin alone must still refuse another agent at that address.
        rogue = CertStore(tmp_path / "rogue")
        rogue.load_or_create_identity("agent")
        rogue.pin_peer(client.load_identity().cert_pem)
        async with MtlsServer(rogue, host=host).serve() as handle:
            with pytest.raises((ssl.SSLError, PinMismatchError)):
                async with open_mtls_session((host, handle.port), client, server_fp):
                    pytest.fail("a different agent must be refused")

    asyncio.run(_run())


def test_certificates_valid_for_more_than_a_year_are_refused(tmp_path: Path) -> None:
    server, client = CertStore(tmp_path / "server"), CertStore(tmp_path / "client")
    long_server, long_client = CertStore(tmp_path / "long-s"), CertStore(tmp_path / "long-c")
    server.load_or_create_identity("agent")
    client_fp = client.load_or_create_identity("desktop").fingerprint_hex
    too_long = CERT_VALIDITY_DAYS + 1
    long_server.load_or_create_identity("agent", validity_days=too_long)
    long_cert = long_client.load_or_create_identity("desktop", validity_days=too_long).cert_pem

    with pytest.raises(CertStoreError, match="more than one year"):
        server.pin_peer(long_cert)
    server.pin_peer(client.load_identity().cert_pem)
    with pytest.raises(CertStoreError, match="more than one year"):
        server.rotate_peer_pin(client_fp, long_cert)
    assert server.get_peer(client_fp) is not None

    async def _pair(srv: CertStore, cli: CertStore, confirm: Any) -> tuple[PairingServer, str]:
        window = PairingWindow(RateLimiter(srv.state_dir), window_s=60)
        pairing = PairingServer(srv, window)
        async with pairing.serve() as handle:
            with pytest.raises(PairingRejectedError) as exc_info:
                await pair_with_agent(("127.0.0.1", handle.port), window.token, cli, confirm)
        return pairing, str(exc_info.value)

    async def _run() -> None:
        pairing, reason = await _pair(server, long_client, lambda _h, _c: True)
        assert "client_cert_lifetime" in reason
        assert pairing.paired_client_fingerprint is None
        # A long-lived agent certificate is refused before the user is asked or a token is sent.
        pairing, reason = await _pair(
            long_server, client, lambda _h, _c: pytest.fail("must not ask for confirmation")
        )
        assert "more than one year" in reason
        assert pairing.received_frame_count == 0

    asyncio.run(_run())


def test_renewal_only_inside_the_30_day_window_and_keeps_the_agent_reachable(
    tmp_path: Path,
) -> None:
    server, client = _pinned_pair(tmp_path, client_days=31)
    server_fp = server.load_identity().fingerprint_hex
    old = client.load_identity()

    async def _renew(port: int, now: datetime) -> str:
        async with open_mtls_session(("127.0.0.1", port), client, server_fp, now=now) as session:
            renewed = await perform_client_cert_renewal(
                session.conn, client, "desktop", server_fingerprint=server_fp, now=now
            )
            return renewed.fingerprint_hex

    async def _run() -> None:
        clock = [old.not_after - timedelta(days=30, seconds=60)]
        mtls = MtlsServer(
            server, command_handlers={"graph.get_snapshot": _snapshot}, now_fn=lambda: clock[0]
        )
        async with mtls.serve() as handle:
            with pytest.raises(CertStoreError, match="not due"):
                await _renew(handle.port, clock[0])

            # The agent refuses too, whatever the client believes the time is.
            async with open_mtls_session(
                ("127.0.0.1", handle.port), client, server_fp, now=clock[0]
            ) as session:
                with pytest.raises(CertStoreError, match="not_due"):
                    await perform_client_cert_renewal(
                        session.conn,
                        client,
                        "desktop",
                        server_fingerprint=server_fp,
                        now=clock[0] + timedelta(seconds=60),
                    )
            assert client.load_identity().fingerprint_hex == old.fingerprint_hex

            clock[0] += timedelta(seconds=60)
            new_fp = await _renew(handle.port, clock[0])
            assert new_fp != old.fingerprint_hex
            assert server.is_revoked(old.fingerprint_hex)

            # The renewed desktop reconnects to the same running agent.
            async with open_mtls_session(
                ("127.0.0.1", handle.port), client, server_fp, now=clock[0]
            ) as session:
                envelope = ProtocolEnvelope(
                    message_id=secrets.token_urlsafe(16),
                    timestamp_s=clock[0].timestamp(),
                    command="graph.get_snapshot",
                )
                await session.conn.send_text(envelope.encode())
                reply = json.loads(await session.conn.recv_text(timeout=5.0))
                assert reply["result"]["peer"] == new_fp

    asyncio.run(_run())


def test_revoking_an_old_certificate_also_revokes_the_ones_it_was_renewed_to(
    tmp_path: Path,
) -> None:
    server, client = _pinned_pair(tmp_path)
    chain = [client.load_identity().fingerprint_hex]
    for _ in range(2):
        candidate = client.prepare_renewal_candidate("desktop")
        server.rotate_peer_pin(chain[-1], candidate.cert_pem)
        chain.append(candidate.fingerprint_hex)
    other = CertStore(tmp_path / "other").load_or_create_identity("other")
    server.pin_peer(other.cert_pem)
    notified: list[str] = []
    server.register_revocation_hook(notified.append)

    assert server.current_peer_fingerprint(chain[0]) == chain[-1]
    server.revoke_peer(chain[0])
    assert notified == chain
    assert all(server.is_revoked(fp) for fp in chain)
    assert [peer.fingerprint_hex for peer in server.list_peers()] == [other.fingerprint_hex]


def test_a_used_token_is_refused_before_the_rest_of_the_request_is_looked_at(
    tmp_path: Path,
) -> None:
    limiter = RateLimiter(tmp_path / "state")
    used = PairingWindow(limiter, window_s=60)
    token = used.token
    assert used.validate_and_consume(token, secrets.token_urlsafe(16), "c") == (True, "paired")
    reopened = PairingWindow(limiter, window_s=60, token=token)
    assert reopened.check_attempt(token, secrets.token_urlsafe(16), "c") == (False, "token_reused")
    # Second barrier: even an attempt that passed the first check cannot consume it again.
    reopened = PairingWindow(
        RateLimiter(tmp_path / "state", clock=lambda: time.time() + 3600), window_s=60, token=token
    )
    assert reopened.complete_success(token, "c") is False


def test_revocation_closes_an_idle_session_at_once(tmp_path: Path) -> None:
    server, client = _pinned_pair(tmp_path)
    server_fp = server.load_identity().fingerprint_hex

    async def _run() -> None:
        async with (
            MtlsServer(server, recv_timeout=30.0).serve() as handle,
            open_mtls_session(("127.0.0.1", handle.port), client, server_fp) as session,
        ):
            server.revoke_peer(client.load_identity().fingerprint_hex)
            started = time.monotonic()
            with pytest.raises(Exception) as exc_info:
                await session.conn.recv_text(timeout=5.0)
            assert not isinstance(exc_info.value, (asyncio.TimeoutError, TimeoutError))
            assert time.monotonic() - started < 4.0

    asyncio.run(_run())


def test_revocation_by_another_process_stops_the_next_command(tmp_path: Path) -> None:
    """`kinevium-agent revoke` runs in its own process, so the running agent gets no callback."""
    server, client = _pinned_pair(tmp_path)
    server_fp = server.load_identity().fingerprint_hex
    ran: list[str] = []

    async def _handler(env: ProtocolEnvelope, _n: NegotiationResult, _p: str) -> dict[str, Any]:
        ran.append(env.command)
        return {}

    async def _run() -> None:
        mtls = MtlsServer(server, command_handlers={"graph.get_snapshot": _handler})
        async with (
            mtls.serve() as handle,
            open_mtls_session(("127.0.0.1", handle.port), client, server_fp) as session,
        ):
            await session.conn.send_text(_snapshot_request())
            assert json.loads(await session.conn.recv_text(timeout=5.0))["ok"] is True
            CertStore(server.state_dir).revoke_peer(client.load_identity().fingerprint_hex)
            await session.conn.send_text(_snapshot_request())
            with pytest.raises(Exception):  # noqa: B017
                await session.conn.recv_text(timeout=5.0)
        assert ran == ["graph.get_snapshot"]

    asyncio.run(_run())
