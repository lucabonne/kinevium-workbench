"""Tests for kinevium_agent.compat using system apt packages only (design D30, D60)."""

from __future__ import annotations

import asyncio
import faulthandler
import importlib.util
import json
import ssl
import sys
from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from kinevium_agent.compat import (
    TESTED_CRYPTOGRAPHY_MAJORS,
    TESTED_WEBSOCKETS_MAJORS,
    CompatVersionError,
    WsConnection,
    WsHandshakeError,
    build_client_ssl_context,
    build_pairing_client_ssl_context,
    build_server_ssl_context,
    cert_fingerprint_sha256,
    cert_pem_to_der,
    cert_validity_window,
    connect_tls,
    create_self_signed_cert,
    format_fingerprint_colon,
    generate_ec_keypair,
    load_cert_pem,
    load_private_key_pem,
    public_key_matches_cert,
    serialize_cert_pem,
    serialize_private_key_pem,
    serve_tls,
    verify_runtime_versions,
)


@pytest.fixture(autouse=True)
def _test_watchdog() -> Iterator[None]:
    """Fail fast with a Python traceback if an async TLS test stalls."""
    faulthandler.dump_traceback_later(15.0, repeat=False, exit=True)
    try:
        yield
    finally:
        faulthandler.cancel_dump_traceback_later()


REPO_ROOT = Path(__file__).resolve().parents[3]
AGENT_PKG_ROOT = REPO_ROOT / "core" / "kinevium_agent" / "kinevium_agent"
IMPORT_CHECK_SCRIPT = REPO_ROOT / "scripts" / "check_agent_imports.py"


def _load_import_checker() -> ModuleType:
    spec = importlib.util.spec_from_file_location("check_agent_imports", IMPORT_CHECK_SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _make_identity(common_name: str, validity_days: int = 365) -> tuple[Any, bytes, bytes, str]:
    key = generate_ec_keypair()
    cert = create_self_signed_cert(key, common_name=common_name, validity_days=validity_days)
    cert_pem = serialize_cert_pem(cert)
    key_pem = serialize_private_key_pem(key)
    fp = cert_fingerprint_sha256(cert_pem)
    return key, cert_pem, key_pem, fp


def test_verify_runtime_versions_installed() -> None:
    report = verify_runtime_versions()
    print(f"COMPAT_REPORT_JSON: {json.dumps(report.to_dict(), sort_keys=True)}")
    assert report.websockets_major in TESTED_WEBSOCKETS_MAJORS
    assert report.cryptography_major in TESTED_CRYPTOGRAPHY_MAJORS
    assert report.python_version
    assert report.machine
    assert report.os_release


@pytest.mark.parametrize("bad_ws_version", ["8.1", "11.0", "12.0.1"])
def test_verify_runtime_versions_rejects_untested_websockets(bad_ws_version: str) -> None:
    with pytest.raises(CompatVersionError) as exc_info:
        verify_runtime_versions(websockets_version=bad_ws_version, cryptography_version="41.0.7")
    msg = str(exc_info.value)
    assert "websockets" in msg
    assert bad_ws_version in msg
    assert str(sorted(TESTED_WEBSOCKETS_MAJORS)) in msg


@pytest.mark.parametrize("bad_crypto_version", ["2.9", "40.0.1", "42.0.0", "99.0"])
def test_verify_runtime_versions_rejects_untested_cryptography(bad_crypto_version: str) -> None:
    with pytest.raises(CompatVersionError) as exc_info:
        verify_runtime_versions(websockets_version="10.4", cryptography_version=bad_crypto_version)
    msg = str(exc_info.value)
    assert "cryptography" in msg
    assert bad_crypto_version in msg
    assert str(sorted(TESTED_CRYPTOGRAPHY_MAJORS)) in msg


@pytest.mark.parametrize("malformed", ["", "not-a-version", "-1.0", "v10.4", "10.", "10..4"])
def test_verify_runtime_versions_rejects_malformed(malformed: str) -> None:
    with pytest.raises(CompatVersionError) as exc_info:
        verify_runtime_versions(websockets_version=malformed, cryptography_version="41.0.7")
    assert "websockets" in str(exc_info.value)

    with pytest.raises(CompatVersionError) as exc_info:
        verify_runtime_versions(websockets_version="10.4", cryptography_version=malformed)
    assert "cryptography" in str(exc_info.value)


def test_verify_runtime_versions_reports_both_errors() -> None:
    with pytest.raises(CompatVersionError) as exc_info:
        verify_runtime_versions(websockets_version="12.0", cryptography_version="42.0")
    msg = str(exc_info.value)
    assert "websockets" in msg
    assert "cryptography" in msg


def test_cert_generation_roundtrip_validity_and_key_matching() -> None:
    key1, cert_pem, key_pem, fp_pem = _make_identity("kinevium-agent-test", validity_days=365)
    key2 = generate_ec_keypair()

    reloaded_key = load_private_key_pem(key_pem)
    reloaded_cert = load_cert_pem(cert_pem)
    assert serialize_cert_pem(reloaded_cert) == cert_pem

    cert_der = cert_pem_to_der(cert_pem)
    fp_der = cert_fingerprint_sha256(cert_der)
    assert fp_pem == fp_der
    assert len(fp_pem) == 64
    assert fp_pem == fp_pem.lower()

    colon = format_fingerprint_colon(fp_pem)
    parts = colon.split(":")
    assert len(parts) == 32
    assert "".join(parts) == fp_pem

    with pytest.raises(ValueError):
        format_fingerprint_colon("abcd")
    with pytest.raises(ValueError):
        format_fingerprint_colon("z" * 64)

    now = datetime.now(timezone.utc)
    nb_pem, na_pem = cert_validity_window(cert_pem)
    nb_der, na_der = cert_validity_window(cert_der)
    assert nb_pem == nb_der
    assert na_pem == na_der
    assert nb_pem.tzinfo == timezone.utc
    assert na_pem.tzinfo == timezone.utc
    assert na_pem - nb_pem == timedelta(days=365)
    assert nb_pem <= now < na_pem

    assert public_key_matches_cert(key1, cert_pem) is True
    assert public_key_matches_cert(reloaded_key, cert_der) is True
    assert public_key_matches_cert(key2, cert_pem) is False

    with pytest.raises(ValueError):
        create_self_signed_cert(key1, common_name="   ")
    with pytest.raises(ValueError):
        create_self_signed_cert(key1, common_name="ok", validity_days=0)


def test_cert_validity_window_prefers_utc_attributes(monkeypatch: pytest.MonkeyPatch) -> None:
    from types import SimpleNamespace

    from kinevium_agent.compat import crypto as compat_crypto

    expected_before = datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc)
    expected_after = datetime(2027, 1, 2, 3, 4, 5, tzinfo=timezone.utc)
    fake_cert = SimpleNamespace(
        not_valid_before_utc=expected_before,
        not_valid_after_utc=expected_after,
    )
    monkeypatch.setattr(compat_crypto, "_load_cert_pem_or_der", lambda _data: fake_cert)
    assert cert_validity_window(b"ignored") == (expected_before, expected_after)


def test_ssl_context_guards_and_temp_cleanup(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    _, cert_pem, key_pem, _ = _make_identity("guard-test")
    monkeypatch.setenv("TMPDIR", str(tmp_path))

    with pytest.raises(ValueError):
        build_server_ssl_context(cert_pem, key_pem, client_ca_pems=None, require_client_cert=True)
    with pytest.raises(ValueError):
        build_server_ssl_context(cert_pem, key_pem, client_ca_pems=[], require_client_cert=True)
    with pytest.raises(ValueError):
        build_client_ssl_context(cert_pem=cert_pem, key_pem=None)
    with pytest.raises(ValueError):
        build_client_ssl_context(cert_pem=None, key_pem=key_pem)
    with pytest.raises(ValueError):
        build_client_ssl_context(server_ca_pem=b"")

    server_ctx = build_server_ssl_context(
        cert_pem, key_pem, client_ca_pems=[cert_pem], require_client_cert=True
    )
    assert server_ctx.minimum_version == ssl.TLSVersion.TLSv1_2
    assert server_ctx.verify_mode == ssl.CERT_REQUIRED

    client_ctx = build_client_ssl_context(
        cert_pem=cert_pem, key_pem=key_pem, server_ca_pem=cert_pem
    )
    assert client_ctx.minimum_version == ssl.TLSVersion.TLSv1_2
    assert client_ctx.verify_mode == ssl.CERT_REQUIRED
    assert client_ctx.check_hostname is True

    pairing_ctx = build_pairing_client_ssl_context()
    assert pairing_ctx.minimum_version == ssl.TLSVersion.TLSv1_2
    assert pairing_ctx.verify_mode == ssl.CERT_NONE
    assert pairing_ctx.check_hostname is False

    # Private temp cert/key files must be deleted immediately after loading.
    assert list(tmp_path.iterdir()) == []


def test_loopback_mtls_and_pairing_tls() -> None:
    _, server_cert, server_key, server_fp = _make_identity("kinevium-server")
    _, client_cert, client_key, client_fp = _make_identity("kinevium-client")
    _, second_trusted_cert, _, _ = _make_identity("kinevium-client-2")
    _, rogue_cert, rogue_key, _ = _make_identity("kinevium-rogue")

    async def _run() -> None:
        server_peer_fps: list[str] = []
        server_received: list[str] = []

        async def echo_handler(conn: WsConnection) -> None:
            der = conn.peer_cert_der()
            if der is not None:
                server_peer_fps.append(cert_fingerprint_sha256(der))
            msg = await conn.recv_text(timeout=5.0)
            server_received.append(msg)
            await conn.send_text(f"echo:{msg}")
            await conn.close(code=1000, reason="done")

        mtls_server_ctx = build_server_ssl_context(
            server_cert,
            server_key,
            client_ca_pems=[client_cert, second_trusted_cert],
            require_client_cert=True,
        )

        # 1. Valid pinned mTLS client succeeds and both sides match exact SHA-256 fingerprints.
        async with serve_tls(echo_handler, "127.0.0.1", 0, mtls_server_ctx) as handle:
            uri = f"wss://127.0.0.1:{handle.port}"
            good_client_ctx = build_client_ssl_context(
                cert_pem=client_cert,
                key_pem=client_key,
                server_ca_pem=server_cert,
            )
            async with connect_tls(uri, good_client_ctx, server_hostname="127.0.0.1") as conn:
                server_der = conn.peer_cert_der()
                assert server_der is not None
                assert cert_fingerprint_sha256(server_der) == server_fp
                assert conn.remote_address is not None
                assert conn.remote_address[1] == handle.port
                await conn.send_text("hello-mtls")
                assert await conn.recv_text(timeout=5.0) == "echo:hello-mtls"
                await conn.close()
            assert server_peer_fps == [client_fp]
            assert server_received == ["hello-mtls"]

            # 2. Missing client certificate is rejected without delivering app data.
            # Under TLS 1.3 the server aborts post-handshake, surfacing as WsHandshakeError
            # (ConnectionError subclass); under TLS 1.2 it raises ssl.SSLError directly.
            no_client_cert_ctx = build_client_ssl_context(server_ca_pem=server_cert)
            with pytest.raises((ssl.SSLError, WsHandshakeError)):
                async with connect_tls(
                    uri, no_client_cert_ctx, server_hostname="127.0.0.1"
                ) as conn:
                    await conn.send_text("should-fail-no-cert")
                    await conn.recv_text(timeout=2.0)
            assert server_peer_fps == [client_fp]
            assert server_received == ["hello-mtls"]

            # 3. Unpinned client certificate is rejected without delivering app data.
            rogue_client_ctx = build_client_ssl_context(
                cert_pem=rogue_cert,
                key_pem=rogue_key,
                server_ca_pem=server_cert,
            )
            with pytest.raises((ssl.SSLError, WsHandshakeError)):
                async with connect_tls(uri, rogue_client_ctx, server_hostname="127.0.0.1") as conn:
                    await conn.send_text("should-fail-rogue")
                    await conn.recv_text(timeout=2.0)
            assert server_peer_fps == [client_fp]
            assert server_received == ["hello-mtls"]

            # 4. Strict client rejects server presenting an unexpected certificate.
            wrong_pin_ctx = build_client_ssl_context(
                cert_pem=client_cert,
                key_pem=client_key,
                server_ca_pem=rogue_cert,
            )
            with pytest.raises(ssl.SSLError):
                async with connect_tls(uri, wrong_pin_ctx, server_hostname="127.0.0.1"):
                    pytest.fail("Expected TLS handshake failure for unpinned server")

        # 5. Timeout guard on recv_text works cleanly.
        async def quiet_handler(conn: WsConnection) -> None:
            await asyncio.sleep(0.5)
            await conn.close()

        open_server_ctx = build_server_ssl_context(
            server_cert, server_key, require_client_cert=False
        )
        async with serve_tls(quiet_handler, "127.0.0.1", 0, open_server_ctx) as handle:
            uri = f"wss://127.0.0.1:{handle.port}"
            # Pairing Step 2 context still connects over TLS and extracts exact server fingerprint.
            pairing_ctx = build_pairing_client_ssl_context()
            async with connect_tls(uri, pairing_ctx) as conn:
                der = conn.peer_cert_der()
                assert der is not None
                assert cert_fingerprint_sha256(der) == server_fp
                with pytest.raises(asyncio.TimeoutError):
                    await conn.recv_text(timeout=0.05)
                await conn.close()

    asyncio.run(_run())


def test_check_agent_imports_real_tree_and_synthetic(tmp_path: Path) -> None:
    checker = _load_import_checker()

    assert checker.scan_agent_tree(AGENT_PKG_ROOT) == []
    assert checker.main([str(AGENT_PKG_ROOT)]) == 0

    fake_pkg = tmp_path / "kinevium_agent"
    (fake_pkg / "compat").mkdir(parents=True)

    (fake_pkg / "bad_direct.py").write_text(
        "import websockets\nfrom cryptography.hazmat.primitives import hashes\n",
        encoding="utf-8",
    )
    (fake_pkg / "bad_lazy.py").write_text(
        "import importlib\n"
        "def f():\n"
        "    import pydantic\n"
        "    importlib.import_module('websockets.client')\n",
        encoding="utf-8",
    )
    (fake_pkg / "compat" / "crypto.py").write_text(
        "import cryptography\nimport websockets\nimport qrcode\n",
        encoding="utf-8",
    )
    (fake_pkg / "compat" / "ws.py").write_text(
        "import websockets\nimport cryptography\n",
        encoding="utf-8",
    )
    (fake_pkg / "ok.py").write_text(
        "from kinevium_agent.compat import verify_runtime_versions\nfrom . import websockets\n",
        encoding="utf-8",
    )

    violations = checker.scan_agent_tree(fake_pkg)
    flagged = {(v.path.name, v.module) for v in violations}
    assert flagged == {
        ("bad_direct.py", "websockets"),
        ("bad_direct.py", "cryptography.hazmat.primitives"),
        ("bad_lazy.py", "pydantic"),
        ("bad_lazy.py", "websockets.client"),
        ("crypto.py", "websockets"),
        ("crypto.py", "qrcode"),
        ("ws.py", "cryptography"),
    }
    assert checker.main([str(fake_pkg)]) == 1
