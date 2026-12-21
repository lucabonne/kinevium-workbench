"""E06 / P0-09 acceptance run: pairing, throttling, renewal, expiry, revocation, re-pairing.

One scripted scenario with a controllable test clock. Everything printed, logged or persisted
during the whole run is audited for token and private-key material (design §9.4, D51, D52).
"""

from __future__ import annotations

import asyncio
import faulthandler
import logging
import secrets
import ssl
from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from kinevium_agent.certs import (
    CertificateExpiredError,
    CertificateRevokedError,
    CertStore,
    CertStoreError,
    PinMismatchError,
)
from kinevium_agent.compat import CompatVersionError, WsHandshakeError, verify_runtime_versions
from kinevium_agent.pairing import (
    MAX_FAILED_ATTEMPTS,
    FingerprintMismatchError,
    MtlsServer,
    PairingRejectedError,
    PairingServer,
    PairingWindow,
    RateLimitedError,
    RateLimiter,
    open_mtls_session,
    pair_with_agent,
)


@pytest.fixture(autouse=True)
def _watchdog() -> Iterator[None]:
    faulthandler.dump_traceback_later(60.0, repeat=False, exit=True)
    try:
        yield
    finally:
        faulthandler.cancel_dump_traceback_later()


class _Clock:
    """Controllable test clock exposing epoch seconds and datetime views."""

    def __init__(self) -> None:
        self.dt = datetime.now(timezone.utc)

    def epoch(self) -> float:
        return self.dt.timestamp()

    def now(self) -> datetime:
        return self.dt

    def advance(self, delta: timedelta) -> None:
        self.dt += delta


def _key_body(store: CertStore) -> str:
    return store.load_identity().key_pem.decode("ascii").splitlines()[1]


def test_e06_pairing_throttle_renewal_expiry_revocation_and_repair(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    logs: list[str] = []

    class _Capture(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            logs.append(self.format(record))

    root = logging.getLogger()
    handler, old_level = _Capture(), root.level
    root.addHandler(handler)
    root.setLevel(logging.DEBUG)

    clock = _Clock()
    agent = CertStore(tmp_path / "agent")
    desktop = CertStore(tmp_path / "desktop")
    agent_id = agent.load_or_create_identity("agent")
    desktop_id = desktop.load_or_create_identity("desktop")
    key_bodies = {_key_body(agent), _key_body(desktop)}
    tokens: list[str] = []
    old_agent_fp = agent_id.fingerprint_hex

    async def _run() -> None:
        nonlocal agent_id
        # --- unsupported apt API: refused before any pairing state is touched ---
        with pytest.raises(CompatVersionError, match="Unsupported websockets"):
            verify_runtime_versions(websockets_version="11.0")
        verify_runtime_versions()  # the installed (tested) combination is accepted

        limiter = RateLimiter(agent.state_dir, clock=clock.epoch, base_backoff_s=10.0)
        # --- exactly three failed attempts lock the window; lockout survives reopening ---
        assert MAX_FAILED_ATTEMPTS == 3
        bad_window = PairingWindow(limiter, window_s=120, clock=clock.epoch)
        tokens.append(bad_window.token)
        bad_server = PairingServer(agent, bad_window)
        async with bad_server.serve() as handle:
            for attempt in range(1, MAX_FAILED_ATTEMPTS + 1):
                assert bad_window.is_open, f"window closed early at attempt {attempt}"
                with pytest.raises(PairingRejectedError):
                    await pair_with_agent(
                        ("127.0.0.1", handle.port),
                        "wrong-" + secrets.token_urlsafe(16),
                        desktop,
                        lambda _h, _c: True,
                    )
        assert bad_window.close_reason == "max_attempts_exceeded"
        with pytest.raises(RateLimitedError):
            PairingWindow(
                RateLimiter(agent.state_dir, clock=clock.epoch, base_backoff_s=10.0),
                window_s=60,
                clock=clock.epoch,
            )
        clock.advance(timedelta(seconds=11))  # backoff elapsed: a new window may open
        limiter = RateLimiter(agent.state_dir, clock=clock.epoch, base_backoff_s=10.0)

        window = PairingWindow(limiter, window_s=120, clock=clock.epoch)
        tokens.append(window.token)
        server = PairingServer(agent, window)
        async with server.serve() as handle:
            addr = ("127.0.0.1", handle.port)
            # --- wrong fingerprint: confirmation declined, window and token stay unused ---
            with pytest.raises(FingerprintMismatchError):
                await pair_with_agent(addr, window.token, desktop, lambda _h, _c: False)
            assert window.is_open
            # --- valid pairing (token used exactly once) ---
            res = await pair_with_agent(
                addr,
                window.token,
                desktop,
                lambda h, _c: h == agent_id.fingerprint_hex,
                expected_fingerprint=agent_id.fingerprint_hex,
                client_label="laptop",
            )
        assert res.server_fingerprint == agent_id.fingerprint_hex
        assert window.close_reason == "paired"

        # --- reused token is rejected, even in a reopened window ---
        reuse = PairingWindow(limiter, window_s=60, clock=clock.epoch, token=tokens[-1])
        assert reuse.validate_and_consume(tokens[-1], secrets.token_urlsafe(16), "127.0.0.1") == (
            False,
            "token_reused",
        )

        # --- renewal starts at 30 days remaining, not before ---
        not_after = agent_id.not_after
        assert agent.needs_renewal(now=not_after - timedelta(days=31)) is False
        assert agent.needs_renewal(now=not_after - timedelta(days=30)) is True

        async def _connect(store: CertStore, srv: MtlsServer, now: datetime | None) -> None:
            async with (
                srv.serve() as h,
                open_mtls_session(
                    ("127.0.0.1", h.port),
                    store,
                    agent_id.fingerprint_hex,
                    now=now,
                ),
            ):
                pass

        def _mtls() -> MtlsServer:
            return MtlsServer(agent, now_fn=clock.now)

        # --- in-window use works at 31 and 30 days remaining ---
        clock.dt = not_after - timedelta(days=31)
        await _connect(desktop, _mtls(), clock.dt)
        clock.dt = not_after - timedelta(days=30)
        await _connect(desktop, _mtls(), clock.dt)

        # --- expiry blocks use (client side and server side) ---
        clock.dt = not_after + timedelta(seconds=1)
        with pytest.raises(CertificateExpiredError):
            await _connect(desktop, _mtls(), clock.dt)
        with pytest.raises((CertStoreError, ssl.SSLError, WsHandshakeError, OSError)):
            await _connect(desktop, _mtls(), None)  # server clock expired, client real time
        with pytest.raises(CertificateExpiredError):
            agent.verify_peer_cert(desktop_id.cert_pem, now=clock.dt + timedelta(days=400))

        # --- changed target identity is rejected by the pin ---
        clock.dt = datetime.now(timezone.utc)
        rogue = CertStore(tmp_path / "rogue")
        rogue.load_or_create_identity("rogue")
        key_bodies.add(_key_body(rogue))
        rogue.pin_peer(desktop_id.cert_pem)
        async with MtlsServer(rogue).serve() as h:
            with pytest.raises((ssl.SSLError, PinMismatchError, WsHandshakeError)):
                async with open_mtls_session(
                    ("127.0.0.1", h.port), desktop, agent_id.fingerprint_hex
                ):
                    pass
        with pytest.raises(PinMismatchError):
            desktop.verify_peer_cert(rogue.load_identity().cert_pem)

        # --- revocation blocks use ---
        await _connect(desktop, _mtls(), None)
        agent.revoke_peer(desktop_id.fingerprint_hex, reason="operator_revoked")
        with pytest.raises(CertificateRevokedError):
            agent.verify_peer_cert(desktop_id.cert_pem)
        with pytest.raises((CertStoreError, ssl.SSLError, WsHandshakeError, OSError)):
            await _connect(desktop, _mtls(), None)

        # --- explicit re-pairing: repair reset, new identities, fresh token ---
        agent.repair_reset()
        agent_id = agent.load_or_create_identity("agent-repaired")
        assert agent_id.fingerprint_hex != old_agent_fp
        desktop_new = CertStore(tmp_path / "desktop2")
        new_desktop_id = desktop_new.load_or_create_identity("desktop2")
        key_bodies.update({_key_body(agent), _key_body(desktop_new)})
        clock.dt = datetime.now(timezone.utc) + timedelta(hours=1)
        window3 = PairingWindow(
            RateLimiter(agent.state_dir, clock=clock.epoch, base_backoff_s=10.0),
            window_s=60,
            clock=clock.epoch,
        )
        tokens.append(window3.token)
        async with PairingServer(agent, window3).serve() as handle:
            await pair_with_agent(
                ("127.0.0.1", handle.port),
                window3.token,
                desktop_new,
                lambda h, _c: h == agent_id.fingerprint_hex,
                expected_fingerprint=agent_id.fingerprint_hex,
            )
        async with (
            MtlsServer(agent).serve() as h,
            open_mtls_session(
                ("127.0.0.1", h.port), desktop_new, agent_id.fingerprint_hex
            ) as session,
        ):
            assert session.negotiation.compatible is True
        assert agent.get_peer(new_desktop_id.fingerprint_hex) is not None

    try:
        asyncio.run(_run())
    finally:
        root.removeHandler(handler)
        root.setLevel(old_level)

    captured = capsys.readouterr()
    log_text = "\n".join(logs)
    haystacks = [log_text, captured.out, captured.err]
    for store_dir in (agent.state_dir, desktop.state_dir, tmp_path / "desktop2"):
        for path in store_dir.iterdir():
            if path.name != "identity.key":
                haystacks.append(path.read_text(encoding="utf-8"))
            else:
                assert path.stat().st_mode & 0o077 == 0
    for hay in haystacks:
        assert "PRIVATE KEY" not in hay
        for secret in (*tokens, *key_bodies):
            assert secret not in hay
