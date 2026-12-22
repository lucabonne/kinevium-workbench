"""SSH-style TLS WebSocket pairing, persistent rate limiting, and mTLS sessions.

Implements design §9.4, D29, D40, D46, D51, D52, and D57:
- Full 64-hex SHA-256 certificate fingerprint confirmed BEFORE sending the pairing token
  or client certificate (zero secret bytes leave the client on mismatch/rejection).
- CSPRNG >=128-bit one-time token (default 192 bits via ``secrets.token_urlsafe(24)``).
- Pairing window bounded to <= 300 seconds, single-use, closed after 3 failed attempts.
- On-disk owner-only rate limiter (0600 file in 0700 dir) with per-client AND global
  exponential backoff so reopening a window cannot bypass rate limits.
- Real TLS-library proof-of-possession handshake (``CERT_REQUIRED``) before pinning the
  client certificate on the server.
- Zero secrets (tokens, URIs, private keys) ever written to logs, stderr, or state files.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
import os
import secrets
import ssl
import time
import urllib.parse
from collections import OrderedDict
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from kinevium_agent.certs import (
    CertificateExpiredError,
    CertificateRevokedError,
    CertStore,
    CertStoreError,
    PinMismatchError,
    ensure_private_dir,
    exceeds_max_validity,
    handle_peer_cert_renewal,
    is_cert_valid,
    normalize_fingerprint,
    read_private_file,
    validate_private_dir,
    write_private_file,
)
from kinevium_agent.compat import (
    WsConnection,
    WsHandshakeError,
    WsServerHandle,
    build_client_ssl_context,
    build_pairing_client_ssl_context,
    build_server_ssl_context,
    cert_fingerprint_sha256,
    connect_tls,
    format_fingerprint_colon,
    serve_tls,
)
from kinevium_agent.protocol import (
    DEFAULT_COMMAND_CAPABILITIES,
    DEFAULT_MUTATING_CAPABILITIES,
    DEFAULT_READ_ONLY_CAPABILITIES,
    CapabilityManifest,
    NegotiationResult,
    ProtocolEnvelope,
    ProtocolError,
    negotiate_capabilities,
    parse_timestamp,
    validate_command,
)

logger = logging.getLogger(__name__)

PAIRING_URI_SCHEME = "kinevium-pair"
PAIRING_URI_VERSION = "v1"
MAX_PAIRING_WINDOW_S = 300
MAX_FAILED_ATTEMPTS = 3
DEFAULT_TOKEN_BYTES = 24
MIN_TOKEN_BYTES = 16
MIN_TOKEN_CHARS = 22
BASE_BACKOFF_S = 2.0
MAX_BACKOFF_S = 300.0
MAX_HANDSHAKE_SKEW_S = 300.0
MAX_NONCE_CACHE_SIZE = 4096
MAX_USED_TOKEN_HASHES = 1024
_RATE_LIMIT_FILE = "rate_limit.json"
_RATE_LIMIT_VERSION = 1


class PairingError(RuntimeError):
    """Base error for pairing and mTLS session failures."""


class RateLimitedError(PairingError):
    """Raised when pairing is blocked by persistent per-client or global backoff."""

    def __init__(self, retry_after_s: float, message: str = "Pairing is rate-limited") -> None:
        super().__init__(f"{message} (retry after {retry_after_s:.1f}s)")
        self.retry_after_s = retry_after_s


class FingerprintMismatchError(PairingError):
    """Raised when the operator rejects the server fingerprint or the URI pin differs."""


class PairingRejectedError(PairingError):
    """Raised when the agent rejects a pairing attempt or protocol negotiation."""


class ReplayDetectedError(PairingError):
    """Raised when a replayed nonce, token, or stale auth frame is detected."""


def _sha256_hex(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def generate_pairing_token(num_bytes: int = DEFAULT_TOKEN_BYTES) -> str:
    """Generate a CSPRNG one-time pairing token with at least 128 bits of entropy."""
    if num_bytes < MIN_TOKEN_BYTES:
        raise ValueError(f"Pairing token must use >= {MIN_TOKEN_BYTES} random bytes (128 bits)")
    return secrets.token_urlsafe(num_bytes)


def build_pairing_uri(fingerprint_hex: str, token: str) -> str:
    """Build ``kinevium-pair://v1?fp=<64hex>&tok=<token>`` URI for QR rendering."""
    fp = normalize_fingerprint(fingerprint_hex)
    if not isinstance(token, str) or len(token) < MIN_TOKEN_CHARS:
        raise ValueError(f"Pairing token must be at least {MIN_TOKEN_CHARS} characters")
    encoded_tok = urllib.parse.quote(token, safe="-_.~")
    return f"{PAIRING_URI_SCHEME}://{PAIRING_URI_VERSION}?fp={fp}&tok={encoded_tok}"


@dataclass(frozen=True)
class PairingUriInfo:
    """Parsed pairing URI carrying a full SHA-256 fingerprint and one-time token."""

    fingerprint_hex: str
    token: str

    def __repr__(self) -> str:
        return f"PairingUriInfo(fingerprint_hex={self.fingerprint_hex!r}, token='<redacted>')"


def parse_pairing_uri(uri: str) -> PairingUriInfo:
    """Parse and strictly validate a ``kinevium-pair://v1`` URI."""
    parsed = urllib.parse.urlsplit(uri.strip())
    if parsed.scheme != PAIRING_URI_SCHEME or parsed.netloc != PAIRING_URI_VERSION:
        raise ValueError(
            f"Unsupported pairing URI; expected {PAIRING_URI_SCHEME}://{PAIRING_URI_VERSION}"
        )
    if parsed.path not in ("", "/") or parsed.fragment:
        raise ValueError("Pairing URI must not contain a path or fragment")
    params = urllib.parse.parse_qs(parsed.query, strict_parsing=True, keep_blank_values=False)
    if set(params.keys()) != {"fp", "tok"}:
        raise ValueError("Pairing URI must contain exactly 'fp' and 'tok' query parameters")
    if len(params["fp"]) != 1 or len(params["tok"]) != 1:
        raise ValueError("Pairing URI parameters must not be duplicated")
    fp = normalize_fingerprint(params["fp"][0])
    tok = params["tok"][0]
    if len(tok) < MIN_TOKEN_CHARS:
        raise ValueError(f"Pairing token must be at least {MIN_TOKEN_CHARS} characters")
    return PairingUriInfo(fingerprint_hex=fp, token=tok)


def _resolve_endpoint(target: str | tuple[str, int]) -> tuple[str, int, str]:
    """Return ``(host, port, wss_uri)`` from a host/port tuple, ``host:port``, or ``wss://`` URI."""
    if isinstance(target, tuple):
        host, port = target
        if not host or not (1 <= port <= 65535):
            raise ValueError(f"Invalid host/port endpoint: {target!r}")
        uri_host = f"[{host}]" if ":" in host and not host.startswith("[") else host
        return host, port, f"wss://{uri_host}:{port}"

    text = target.strip()
    if text.startswith("wss://"):
        parsed = urllib.parse.urlsplit(text)
        if not parsed.hostname or parsed.port is None:
            raise ValueError(f"WebSocket URI must include host and port: {text!r}")
        return parsed.hostname, parsed.port, text
    if text.startswith(f"{PAIRING_URI_SCHEME}://"):
        raise ValueError(
            "Pairing URI does not carry a network endpoint; pass 'host:port' or 'wss://host:port'"
        )
    if text.startswith("["):
        parsed = urllib.parse.urlsplit(f"wss://{text}")
    else:
        parsed = urllib.parse.urlsplit(f"wss://{text}")
    if not parsed.hostname or parsed.port is None:
        raise ValueError(f"Endpoint must be 'host:port' or 'wss://host:port', got {text!r}")
    return parsed.hostname, parsed.port, f"wss://{text}"


class NonceCache:
    """Bounded in-memory replay guard tracking seen nonces/message IDs."""

    def __init__(self, max_size: int = MAX_NONCE_CACHE_SIZE) -> None:
        if max_size < 1:
            raise ValueError("max_size must be >= 1")
        self._max_size = max_size
        self._seen: OrderedDict[str, None] = OrderedDict()

    def check_and_record(self, value: str) -> bool:
        """Return True and record ``value`` if unseen; return False on replay."""
        digest = _sha256_hex(value)
        if digest in self._seen:
            return False
        self._seen[digest] = None
        if len(self._seen) > self._max_size:
            self._seen.popitem(last=False)
        return True


class RateLimiter:
    """On-disk owner-only rate limiter with per-client and global exponential backoff.

    Because counters and lockout timestamps persist in ``state_dir/rate_limit.json`` (mode
    ``0600``), repeatedly reopening a pairing window cannot bypass rate limits (design §9.4).
    Only SHA-256 digests of consumed tokens are stored — never plaintext secrets.
    """

    def __init__(
        self,
        state_dir: Path,
        *,
        lockout_threshold: int = MAX_FAILED_ATTEMPTS,
        base_backoff_s: float = BASE_BACKOFF_S,
        max_backoff_s: float = MAX_BACKOFF_S,
        clock: Callable[[], float] = time.time,
    ) -> None:
        if lockout_threshold < 1:
            raise ValueError("lockout_threshold must be >= 1")
        if base_backoff_s <= 0 or max_backoff_s < base_backoff_s:
            raise ValueError("Invalid backoff parameters")
        self._state_dir = state_dir
        self._lockout_threshold = lockout_threshold
        self._base_backoff_s = base_backoff_s
        self._max_backoff_s = max_backoff_s
        self._clock = clock
        ensure_private_dir(self._state_dir)

    @property
    def state_path(self) -> Path:
        return self._state_dir / _RATE_LIMIT_FILE

    def _empty_state(self) -> dict[str, Any]:
        return {
            "version": _RATE_LIMIT_VERSION,
            "global_failures": 0,
            "global_lockout_until": 0.0,
            "clients": {},
            "used_token_hashes": [],
        }

    def _load(self) -> dict[str, Any]:
        validate_private_dir(self._state_dir)
        path = self.state_path
        if not os.path.lexists(path):
            return self._empty_state()
        raw = read_private_file(path)
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise PairingError(f"Corrupt rate-limit state file {path}: {exc}") from exc
        if not isinstance(data, dict):
            raise PairingError(f"Rate-limit state must be a JSON object: {path}")
        state = self._empty_state()
        state["global_failures"] = int(data.get("global_failures", 0))
        state["global_lockout_until"] = float(data.get("global_lockout_until", 0.0))
        if isinstance(data.get("clients"), dict):
            state["clients"] = dict(data["clients"])
        if isinstance(data.get("used_token_hashes"), list):
            state["used_token_hashes"] = [
                str(item) for item in data["used_token_hashes"] if isinstance(item, str)
            ]
        return state

    def _save(self, state: dict[str, Any]) -> None:
        encoded = (json.dumps(state, indent=2, sort_keys=True) + "\n").encode("utf-8")
        write_private_file(self._state_dir, _RATE_LIMIT_FILE, encoded)

    def _backoff_duration(self, failure_count: int) -> float:
        if failure_count < self._lockout_threshold:
            return 0.0
        exponent = min(failure_count - self._lockout_threshold, 16)
        return float(min(self._max_backoff_s, self._base_backoff_s * (2**exponent)))

    def global_retry_after(self) -> float:
        """Return seconds remaining on global lockout (0.0 if not locked out)."""
        state = self._load()
        remaining = float(state["global_lockout_until"]) - self._clock()
        return max(0.0, remaining)

    def check_allowed(self, client_id: str) -> tuple[bool, float]:
        """Return ``(allowed, retry_after_s)`` checking both global and per-client lockouts."""
        state = self._load()
        now = self._clock()
        global_rem = max(0.0, float(state["global_lockout_until"]) - now)
        client_entry = state["clients"].get(client_id, {})
        client_until = (
            float(client_entry.get("lockout_until", 0.0)) if isinstance(client_entry, dict) else 0.0
        )
        client_rem = max(0.0, client_until - now)
        retry_after = max(global_rem, client_rem)
        return retry_after <= 0.0, retry_after

    def record_failure(self, client_id: str) -> float:
        """Increment global and per-client counters; return applied lockout duration."""
        state = self._load()
        now = self._clock()

        global_failures = int(state["global_failures"]) + 1
        state["global_failures"] = global_failures
        global_backoff = self._backoff_duration(global_failures)
        if global_backoff > 0.0:
            state["global_lockout_until"] = max(
                float(state["global_lockout_until"]), now + global_backoff
            )

        prev = state["clients"].get(client_id)
        client_failures = (int(prev.get("failures", 0)) if isinstance(prev, dict) else 0) + 1
        client_backoff = self._backoff_duration(client_failures)
        client_until = (
            max(float(prev.get("lockout_until", 0.0)), now + client_backoff)
            if isinstance(prev, dict) and client_backoff > 0.0
            else (now + client_backoff if client_backoff > 0.0 else 0.0)
        )
        state["clients"][client_id] = {
            "failures": client_failures,
            "lockout_until": client_until,
        }
        self._save(state)
        logger.warning(
            "pairing_failure client=%s client_failures=%d global_failures=%d backoff_s=%.1f",
            client_id,
            client_failures,
            global_failures,
            max(global_backoff, client_backoff),
        )
        return max(global_backoff, client_backoff)

    def record_success(self, client_id: str) -> None:
        """Reset failure counters for ``client_id`` while leaving global history intact."""
        state = self._load()
        state["clients"].pop(client_id, None)
        state["global_failures"] = 0
        state["global_lockout_until"] = 0.0
        self._save(state)

    def is_token_used(self, token: str) -> bool:
        state = self._load()
        digest = _sha256_hex(token)
        return digest in state["used_token_hashes"]

    def mark_token_used(self, token: str) -> bool:
        """Atomically record SHA-256 digest of ``token``; return False if already recorded."""
        state = self._load()
        digest = _sha256_hex(token)
        used: list[str] = state["used_token_hashes"]
        if digest in used:
            return False
        used.append(digest)
        if len(used) > MAX_USED_TOKEN_HASHES:
            state["used_token_hashes"] = used[-MAX_USED_TOKEN_HASHES:]
        self._save(state)
        return True


class PairingWindow:
    """Short-lived, single-use pairing window bounded to <= 300s and 3 failed attempts."""

    def __init__(
        self,
        rate_limiter: RateLimiter,
        *,
        window_s: float = MAX_PAIRING_WINDOW_S,
        max_attempts: int = MAX_FAILED_ATTEMPTS,
        token: str | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        if window_s <= 0 or window_s > MAX_PAIRING_WINDOW_S:
            raise ValueError(f"window_s must be within (0, {MAX_PAIRING_WINDOW_S}]")
        if max_attempts < 1 or max_attempts > MAX_FAILED_ATTEMPTS:
            raise ValueError(f"max_attempts must be within [1, {MAX_FAILED_ATTEMPTS}]")

        retry_after = rate_limiter.global_retry_after()
        if retry_after > 0.0:
            raise RateLimitedError(
                retry_after, "Cannot reopen pairing window while global backoff is active"
            )

        self._rate_limiter = rate_limiter
        self._clock = clock
        self._token: str | None = generate_pairing_token() if token is None else token
        if len(self._token) < MIN_TOKEN_CHARS:
            raise ValueError(f"Pairing token must be at least {MIN_TOKEN_CHARS} characters")
        self._window_s = window_s
        self._expires_at = self._clock() + window_s
        self._attempts_remaining = max_attempts
        self._closed = False
        self._close_reason: str | None = None
        self._seen_nonces = NonceCache()
        self._events: list[str] = []

    def __repr__(self) -> str:
        return (
            f"PairingWindow(is_open={self.is_open}, "
            f"attempts_remaining={self._attempts_remaining}, "
            f"close_reason={self._close_reason!r}, token='<redacted>')"
        )

    @property
    def token(self) -> str:
        """Return the active in-memory pairing token (caller must never log or persist it)."""
        if self._closed or self._token is None:
            raise PairingError("Pairing window is closed; token is no longer available")
        return self._token

    @property
    def expires_at(self) -> float:
        return self._expires_at

    @property
    def attempts_remaining(self) -> int:
        return self._attempts_remaining

    @property
    def close_reason(self) -> str | None:
        return self._close_reason

    @property
    def events(self) -> tuple[str, ...]:
        """Non-secret audit event codes recorded by this window."""
        return tuple(self._events)

    def _close(self, reason: str) -> None:
        if not self._closed:
            self._closed = True
            self._close_reason = reason
            self._token = None
            self._events.append(reason)

    @property
    def is_open(self) -> bool:
        if self._closed:
            return False
        if self._clock() >= self._expires_at:
            self._close("window_expired")
            return False
        return True

    def cancel(self) -> None:
        """Immediately cancel the window and clear the secret token from memory."""
        self._close("cancelled")

    def _record_failure(self, client_id: str, reason: str) -> str:
        self._events.append(reason)
        self._rate_limiter.record_failure(client_id)
        self._attempts_remaining = max(0, self._attempts_remaining - 1)
        if self._attempts_remaining == 0:
            self._close("max_attempts_exceeded")
        return reason

    def check_attempt(self, candidate_token: str, nonce: str, client_id: str) -> tuple[bool, str]:
        """Validate window state, rate limit, nonce freshness, and token without consuming yet."""
        if not self.is_open or self._token is None:
            return False, self._close_reason or "window_closed"

        allowed, _retry_after = self._rate_limiter.check_allowed(client_id)
        if not allowed:
            self._events.append("rate_limited")
            return False, "rate_limited"

        if not isinstance(nonce, str) or not (16 <= len(nonce) <= 128):
            return False, self._record_failure(client_id, "invalid_nonce")
        if not self._seen_nonces.check_and_record(nonce):
            return False, self._record_failure(client_id, "replay_detected")

        if self._rate_limiter.is_token_used(candidate_token):
            return False, self._record_failure(client_id, "token_reused")

        if not isinstance(candidate_token, str) or not hmac.compare_digest(
            candidate_token.encode("utf-8"), self._token.encode("utf-8")
        ):
            return False, self._record_failure(client_id, "invalid_token")

        return True, "ok"

    def record_pop_failure(self, client_id: str, reason: str = "pop_failed") -> str:
        """Record a failed client key proof-of-possession attempt against this window."""
        return self._record_failure(client_id, reason)

    def complete_success(self, candidate_token: str, client_id: str) -> bool:
        """Mark the token used, reset client failure count, and close the window immediately."""
        if not self.is_open or self._token is None:
            return False
        if not self._rate_limiter.mark_token_used(candidate_token):
            self._record_failure(client_id, "token_reused")
            return False
        self._rate_limiter.record_success(client_id)
        self._close("paired")
        return True

    def validate_and_consume(
        self, candidate_token: str, nonce: str, client_id: str
    ) -> tuple[bool, str]:
        """Validate and immediately consume the one-time token (single-step helper)."""
        ok, reason = self.check_attempt(candidate_token, nonce, client_id)
        if not ok:
            return False, reason
        if not self.complete_success(candidate_token, client_id):
            return False, "token_reused"
        return True, "paired"


def _client_id_from_conn(conn: WsConnection) -> str:
    addr = conn.remote_address
    if addr is None:
        return "unknown"
    return addr[0]


async def _safe_send_json(conn: WsConnection, payload: dict[str, Any]) -> None:
    with suppress(Exception):
        await conn.send_text(json.dumps(payload))


async def _safe_close(conn: WsConnection, code: int = 1000, reason: str = "") -> None:
    with suppress(Exception):
        await conn.close(code=code, reason=reason)


class PairingServer:
    """TLS WebSocket pairing endpoint requiring fingerprint confirmation and mTLS PoP."""

    def __init__(
        self,
        server_store: CertStore,
        window: PairingWindow,
        *,
        host: str = "127.0.0.1",
        port: int = 0,
        recv_timeout: float = 10.0,
        pop_timeout: float = 5.0,
        now_fn: Callable[[], datetime] | None = None,
        server_nonce_cache: NonceCache | None = None,
    ) -> None:
        self._server_store = server_store
        self._window = window
        self._host = host
        self._port = port
        self._recv_timeout = recv_timeout
        self._pop_timeout = pop_timeout
        self._now_fn = now_fn or (lambda: datetime.now(timezone.utc))
        self._server_nonce_cache = server_nonce_cache or NonceCache()
        self._lock = asyncio.Lock()
        self._closed_event = asyncio.Event()

        # Non-secret counters for auditing/tests (never store raw tokens!).
        self.received_frame_count = 0
        self.paired_client_fingerprint: str | None = None
        self.failure_reasons: list[str] = []

    @property
    def closed_event(self) -> asyncio.Event:
        return self._closed_event

    def _record_window_closed_if_needed(self) -> None:
        if not self._window.is_open:
            self._closed_event.set()

    async def _verify_client_pop(
        self,
        step2_conn: WsConnection,
        server_cert_pem: bytes,
        server_key_pem: bytes,
        client_cert_pem: bytes,
        expected_client_fp: str,
    ) -> bool:
        """Verify proof-of-possession of client private key via real mTLS CertificateVerify."""
        challenge = secrets.token_urlsafe(24)
        pop_verified = False
        pop_done = asyncio.Event()

        async def _pop_handler(pop_conn: WsConnection) -> None:
            nonlocal pop_verified
            try:
                peer_der = pop_conn.peer_cert_der()
                if peer_der is None:
                    return
                actual_fp = cert_fingerprint_sha256(peer_der)
                if not hmac.compare_digest(actual_fp, expected_client_fp):
                    return
                raw = await pop_conn.recv_text(timeout=self._pop_timeout)
                msg = json.loads(raw)
                if (
                    isinstance(msg, dict)
                    and msg.get("type") == "pair_pop_response"
                    and isinstance(msg.get("challenge"), str)
                    and hmac.compare_digest(msg["challenge"], challenge)
                ):
                    pop_verified = True
                    await _safe_send_json(
                        pop_conn,
                        {
                            "type": "pair_complete",
                            "server_fingerprint": cert_fingerprint_sha256(server_cert_pem),
                            "client_fingerprint": expected_client_fp,
                        },
                    )
            except Exception as exc:
                logger.warning("pairing_pop_error error_type=%s", type(exc).__name__)
            finally:
                await _safe_close(pop_conn)
                pop_done.set()

        pop_ssl_ctx = build_server_ssl_context(
            server_cert_pem,
            server_key_pem,
            client_ca_pems=[client_cert_pem],
            require_client_cert=True,
        )
        async with serve_tls(_pop_handler, self._host, 0, pop_ssl_ctx) as pop_handle:
            await step2_conn.send_text(
                json.dumps(
                    {
                        "type": "pair_pop_challenge",
                        "pop_port": pop_handle.port,
                        "challenge": challenge,
                    }
                )
            )
            with suppress(asyncio.TimeoutError):
                await asyncio.wait_for(pop_done.wait(), timeout=self._pop_timeout)
        return pop_verified

    async def _handle_connection(self, conn: WsConnection) -> None:
        client_id = _client_id_from_conn(conn)
        try:
            raw = await conn.recv_text(timeout=self._recv_timeout)
        except Exception:
            # Client disconnected before sending any frame (e.g. rejected fingerprint).
            await _safe_close(conn)
            return

        self.received_frame_count += 1
        if len(raw.encode("utf-8")) > 16384:
            self.failure_reasons.append("payload_too_large")
            await _safe_send_json(conn, {"type": "pair_error", "reason": "payload_too_large"})
            await _safe_close(conn, code=1009, reason="payload_too_large")
            return

        try:
            msg = json.loads(raw)
        except json.JSONDecodeError:
            self.failure_reasons.append("invalid_json")
            await _safe_send_json(conn, {"type": "pair_error", "reason": "invalid_json"})
            await _safe_close(conn, code=1003, reason="invalid_json")
            return

        if not isinstance(msg, dict) or msg.get("type") != "pair_request":
            self.failure_reasons.append("invalid_message")
            await _safe_send_json(conn, {"type": "pair_error", "reason": "invalid_message"})
            await _safe_close(conn, code=1003, reason="invalid_message")
            return

        candidate_token = msg.get("token")
        nonce = msg.get("nonce")
        client_cert_pem_raw = msg.get("client_cert_pem")
        label = str(msg.get("label", ""))[:64]

        if not isinstance(candidate_token, str) or not isinstance(nonce, str):
            self.failure_reasons.append("invalid_request")
            await _safe_send_json(conn, {"type": "pair_error", "reason": "invalid_request"})
            await _safe_close(conn, code=1008, reason="invalid_request")
            return

        async with self._lock:
            if not self._server_nonce_cache.check_and_record(nonce):
                self._window.record_pop_failure(client_id, "replay_detected")
                self.failure_reasons.append("replay_detected")
                await _safe_send_json(conn, {"type": "pair_error", "reason": "replay_detected"})
                await _safe_close(conn, code=1008, reason="replay_detected")
                self._record_window_closed_if_needed()
                return

            ok, reason = self._window.check_attempt(candidate_token, nonce, client_id)
            if not ok:
                self.failure_reasons.append(reason)
                await _safe_send_json(conn, {"type": "pair_error", "reason": reason})
                await _safe_close(conn, code=1008, reason=reason)
                self._record_window_closed_if_needed()
                return

            if not isinstance(client_cert_pem_raw, str):
                self._window.record_pop_failure(client_id, "missing_client_cert")
                self.failure_reasons.append("missing_client_cert")
                await _safe_send_json(conn, {"type": "pair_error", "reason": "missing_client_cert"})
                await _safe_close(conn, code=1008, reason="missing_client_cert")
                self._record_window_closed_if_needed()
                return

            client_cert_pem = client_cert_pem_raw.encode("ascii")
            now = self._now_fn()
            try:
                client_fp = cert_fingerprint_sha256(client_cert_pem)
            except (ValueError, TypeError):
                self._window.record_pop_failure(client_id, "invalid_client_cert")
                self.failure_reasons.append("invalid_client_cert")
                await _safe_send_json(conn, {"type": "pair_error", "reason": "invalid_client_cert"})
                await _safe_close(conn, code=1008, reason="invalid_client_cert")
                self._record_window_closed_if_needed()
                return

            if not is_cert_valid(client_cert_pem, now=now):
                self._window.record_pop_failure(client_id, "client_cert_expired")
                self.failure_reasons.append("client_cert_expired")
                await _safe_send_json(conn, {"type": "pair_error", "reason": "client_cert_expired"})
                await _safe_close(conn, code=1008, reason="client_cert_expired")
                self._record_window_closed_if_needed()
                return

            if exceeds_max_validity(client_cert_pem):
                self._window.record_pop_failure(client_id, "client_cert_lifetime")
                self.failure_reasons.append("client_cert_lifetime")
                await _safe_send_json(
                    conn, {"type": "pair_error", "reason": "client_cert_lifetime"}
                )
                await _safe_close(conn, code=1008, reason="client_cert_lifetime")
                self._record_window_closed_if_needed()
                return

            if self._server_store.is_revoked(client_fp):
                self._window.record_pop_failure(client_id, "client_cert_revoked")
                self.failure_reasons.append("client_cert_revoked")
                await _safe_send_json(conn, {"type": "pair_error", "reason": "client_cert_revoked"})
                await _safe_close(conn, code=1008, reason="client_cert_revoked")
                self._record_window_closed_if_needed()
                return

            # If peer cert was already presented at TLS layer, enforce exact match.
            tls_peer_der = conn.peer_cert_der()
            if tls_peer_der is not None and not hmac.compare_digest(
                cert_fingerprint_sha256(tls_peer_der), client_fp
            ):
                self._window.record_pop_failure(client_id, "client_cert_mismatch")
                self.failure_reasons.append("client_cert_mismatch")
                await _safe_send_json(
                    conn, {"type": "pair_error", "reason": "client_cert_mismatch"}
                )
                await _safe_close(conn, code=1008, reason="client_cert_mismatch")
                self._record_window_closed_if_needed()
                return

            identity = self._server_store.load_identity()
            pop_ok = await self._verify_client_pop(
                conn,
                identity.cert_pem,
                identity.key_pem,
                client_cert_pem,
                client_fp,
            )
            if not pop_ok:
                self._window.record_pop_failure(client_id, "pop_failed")
                self.failure_reasons.append("pop_failed")
                await _safe_send_json(conn, {"type": "pair_error", "reason": "pop_failed"})
                await _safe_close(conn, code=1008, reason="pop_failed")
                self._record_window_closed_if_needed()
                return

            if not self._window.complete_success(candidate_token, client_id):
                self.failure_reasons.append("token_reused")
                await _safe_send_json(conn, {"type": "pair_error", "reason": "token_reused"})
                await _safe_close(conn, code=1008, reason="token_reused")
                self._record_window_closed_if_needed()
                return

            self._server_store.pin_peer(
                client_cert_pem,
                label=label,
                provenance="interactive_pairing",
                now=now,
            )
            self.paired_client_fingerprint = client_fp
            logger.info("pairing_succeeded client=%s peer_fp=%s", client_id, client_fp[:12])
            self._closed_event.set()
            await _safe_close(conn, code=1000, reason="paired")

    @asynccontextmanager
    async def serve(self) -> AsyncIterator[WsServerHandle]:
        """Start the TLS WebSocket pairing server."""
        identity = self._server_store.load_identity()
        ssl_ctx = build_server_ssl_context(
            identity.cert_pem,
            identity.key_pem,
            require_client_cert=False,
        )
        async with serve_tls(self._handle_connection, self._host, self._port, ssl_ctx) as handle:
            yield handle


@dataclass(frozen=True)
class PairingResult:
    """Result returned after successful interactive SSH-style pairing."""

    server_fingerprint: str
    client_fingerprint: str
    server_host: str
    server_port: int


async def pair_with_agent(
    uri_or_host_port: str | tuple[str, int],
    token: str,
    client_store: CertStore,
    confirm_fingerprint: Callable[[str, str], bool],
    *,
    expected_fingerprint: str | None = None,
    client_label: str = "",
    server_hostname: str | None = None,
    open_timeout: float = 10.0,
    recv_timeout: float = 10.0,
    nonce: str | None = None,
    now: datetime | None = None,
) -> PairingResult:
    """Execute SSH-style pairing Step 2 + Step 3 proof-of-possession.

    CRITICAL: ``confirm_fingerprint(fp_hex, fp_colon)`` runs BEFORE sending a single byte of
    the pairing token or client certificate. Returning ``False`` (or mismatching
    ``expected_fingerprint``) aborts immediately and closes the socket.
    """
    host, port, wss_uri = _resolve_endpoint(uri_or_host_port)
    client_identity = client_store.load_identity()
    if not is_cert_valid(client_identity.cert_pem, now=now):
        raise CertificateExpiredError("Client identity certificate is not currently valid")

    # Pre-auth context carries NO client certificate so nothing leaks before confirmation.
    pairing_ctx = build_pairing_client_ssl_context()
    async with connect_tls(wss_uri, pairing_ctx, open_timeout=open_timeout) as conn:
        server_der = conn.peer_cert_der()
        if server_der is None:
            raise PairingRejectedError("Server did not present a TLS certificate")

        if not is_cert_valid(server_der, now=now):
            raise CertificateExpiredError("Server certificate is expired or not yet valid")

        server_fp = cert_fingerprint_sha256(server_der)
        if client_store.is_revoked(server_fp):
            raise CertificateRevokedError("Server certificate fingerprint is revoked")

        if expected_fingerprint is not None:
            expected_norm = normalize_fingerprint(expected_fingerprint)
            if not hmac.compare_digest(server_fp, expected_norm):
                await _safe_close(conn, code=1008, reason="fingerprint_mismatch")
                raise FingerprintMismatchError(
                    "Server certificate fingerprint does not match expected pairing URI"
                )

        if exceeds_max_validity(server_der):
            await _safe_close(conn, code=1008, reason="cert_lifetime")
            raise PairingRejectedError("Server certificate is valid for more than one year")

        fp_colon = format_fingerprint_colon(server_fp)
        if not confirm_fingerprint(server_fp, fp_colon):
            await _safe_close(conn, code=1000, reason="fingerprint_rejected")
            raise FingerprintMismatchError("Operator rejected server certificate fingerprint")

        # Only AFTER explicit fingerprint confirmation do we transmit token + client cert.
        req_nonce = secrets.token_urlsafe(24) if nonce is None else nonce
        await conn.send_text(
            json.dumps(
                {
                    "type": "pair_request",
                    "token": token,
                    "nonce": req_nonce,
                    "client_cert_pem": client_identity.cert_pem.decode("ascii"),
                    "label": client_label,
                }
            )
        )

        reply_raw = await conn.recv_text(timeout=recv_timeout)
        reply = json.loads(reply_raw)
        if not isinstance(reply, dict):
            raise PairingRejectedError("Malformed pairing response from server")
        if reply.get("type") == "pair_error":
            reason = str(reply.get("reason", "rejected"))
            if reason == "replay_detected":
                raise ReplayDetectedError("Server rejected replayed pairing payload")
            raise PairingRejectedError(f"Pairing rejected: {reason}")
        if reply.get("type") != "pair_pop_challenge":
            raise PairingRejectedError("Unexpected pairing protocol response")

        pop_port = reply.get("pop_port")
        challenge = reply.get("challenge")
        if (
            isinstance(pop_port, bool)
            or not isinstance(pop_port, int)
            or not (1 <= pop_port <= 65535)
            or not isinstance(challenge, str)
            or len(challenge) < 16
        ):
            raise PairingRejectedError("Malformed proof-of-possession challenge")

        # Step 3: Real mTLS handshake proving possession of client private key while pinning
        # the exact server certificate confirmed in Step 2.
        from kinevium_agent.certs import der_to_pem

        server_pem = der_to_pem(server_der)
        strict_ctx = build_client_ssl_context(
            cert_pem=client_identity.cert_pem,
            key_pem=client_identity.key_pem,
            server_ca_pem=server_pem,
            # The exact certificate is pinned and compared below. Its name proves nothing more,
            # and a robot's address can change.
            check_hostname=False,
        )
        pop_host = f"[{host}]" if ":" in host and not host.startswith("[") else host
        pop_uri = f"wss://{pop_host}:{pop_port}"
        effective_hostname = host if server_hostname is None else server_hostname
        async with connect_tls(
            pop_uri,
            strict_ctx,
            server_hostname=effective_hostname,
            open_timeout=open_timeout,
        ) as pop_conn:
            pop_server_der = pop_conn.peer_cert_der()
            if pop_server_der is None or not hmac.compare_digest(
                cert_fingerprint_sha256(pop_server_der), server_fp
            ):
                raise FingerprintMismatchError("Server identity changed during proof-of-possession")
            await pop_conn.send_text(
                json.dumps({"type": "pair_pop_response", "challenge": challenge})
            )
            complete_raw = await pop_conn.recv_text(timeout=recv_timeout)
            complete = json.loads(complete_raw)
            if (
                not isinstance(complete, dict)
                or complete.get("type") != "pair_complete"
                or not hmac.compare_digest(str(complete.get("server_fingerprint", "")), server_fp)
                or not hmac.compare_digest(
                    str(complete.get("client_fingerprint", "")),
                    client_identity.fingerprint_hex,
                )
            ):
                raise PairingRejectedError("Server did not confirm pairing completion")

        client_store.pin_peer(
            server_pem,
            label=f"{host}:{port}",
            provenance="interactive_pairing",
            now=now,
        )
        return PairingResult(
            server_fingerprint=server_fp,
            client_fingerprint=client_identity.fingerprint_hex,
            server_host=host,
            server_port=port,
        )


def default_manifest(target_id: str = "kinevium-agent") -> CapabilityManifest:
    """Return the default Phase 0 agent capability manifest."""
    caps = dict(DEFAULT_READ_ONLY_CAPABILITIES)
    caps.update(DEFAULT_MUTATING_CAPABILITIES)
    return CapabilityManifest(
        capabilities=caps,
        target_id=target_id,
        mutating_capabilities=frozenset(DEFAULT_MUTATING_CAPABILITIES.keys()),
    )


@dataclass(frozen=True)
class MtlsSession:
    """Authenticated, version-negotiated mTLS WebSocket session."""

    conn: WsConnection
    server_fingerprint: str
    negotiation: NegotiationResult
    peer_manifest: CapabilityManifest


@asynccontextmanager
async def open_mtls_session(
    uri_or_host_port: str | tuple[str, int],
    client_store: CertStore,
    expected_server_fingerprint: str,
    *,
    local_manifest: CapabilityManifest | None = None,
    server_hostname: str | None = None,
    open_timeout: float = 10.0,
    recv_timeout: float = 10.0,
    handshake_nonce: str | None = None,
    now: datetime | None = None,
) -> AsyncIterator[MtlsSession]:
    """Open a strictly pinned mTLS session and run capability negotiation."""
    host, _port, wss_uri = _resolve_endpoint(uri_or_host_port)
    expected_fp = normalize_fingerprint(expected_server_fingerprint)
    identity = client_store.load_identity()
    if not is_cert_valid(identity.cert_pem, now=now):
        raise CertificateExpiredError("Client identity certificate is expired or not yet valid")
    if client_store.is_revoked(expected_fp):
        raise CertificateRevokedError(f"Server certificate {expected_fp} is revoked")

    peer = client_store.get_peer(expected_fp)
    if peer is None:
        raise PinMismatchError(f"Server certificate {expected_fp} is not pinned")
    if not is_cert_valid(peer.cert_pem, now=now):
        raise CertificateExpiredError(f"Pinned server certificate {expected_fp} is expired")

    strict_ctx = build_client_ssl_context(
        cert_pem=identity.cert_pem,
        key_pem=identity.key_pem,
        server_ca_pem=peer.cert_pem,
        # The pin identifies the agent (verify_peer_cert below), not the address it is reached at.
        check_hostname=False,
    )
    effective_hostname = host if server_hostname is None else server_hostname
    manifest = default_manifest("client") if local_manifest is None else local_manifest

    async with connect_tls(
        wss_uri,
        strict_ctx,
        server_hostname=effective_hostname,
        open_timeout=open_timeout,
    ) as conn:
        server_der = conn.peer_cert_der()
        if server_der is None:
            raise PairingRejectedError("Server presented no certificate during mTLS handshake")
        verified_fp = client_store.verify_peer_cert(
            server_der,
            expected_fingerprint=expected_fp,
            now=now,
        )

        nonce = secrets.token_urlsafe(24) if handshake_nonce is None else handshake_nonce
        ts = _now_epoch(now)
        await conn.send_text(
            json.dumps(
                {
                    "type": "hello",
                    "nonce": nonce,
                    "timestamp_s": ts,
                    "manifest": manifest.to_dict(),
                }
            )
        )
        ack_raw = await conn.recv_text(timeout=recv_timeout)
        ack = json.loads(ack_raw)
        if not isinstance(ack, dict) or ack.get("type") != "hello_ack":
            raise PairingRejectedError("Invalid negotiation response from server")
        if not ack.get("accepted"):
            reason = str(ack.get("reason", "incompatible"))
            if reason == "replay_detected":
                raise ReplayDetectedError("Server rejected replayed auth handshake")
            raise PairingRejectedError(f"Session rejected: {reason}")
        peer_manifest = CapabilityManifest.from_dict(ack["manifest"])
        negotiation = negotiate_capabilities(manifest, peer_manifest)
        if not negotiation.compatible:
            raise PairingRejectedError(f"Negotiation failed closed: {negotiation.reason}")

        yield MtlsSession(
            conn=conn,
            server_fingerprint=verified_fp,
            negotiation=negotiation,
            peer_manifest=peer_manifest,
        )


def _now_epoch(now: datetime | None) -> float:
    if now is None:
        return time.time()
    if now.tzinfo is None:
        return now.replace(tzinfo=timezone.utc).timestamp()
    return now.astimezone(timezone.utc).timestamp()


CommandHandler = Callable[[ProtocolEnvelope, NegotiationResult, str], Awaitable[dict[str, Any]]]


class MtlsServer:
    """Post-pairing mTLS WebSocket server enforcing pins, expiry, revocation, and negotiation."""

    def __init__(
        self,
        server_store: CertStore,
        *,
        host: str = "127.0.0.1",
        port: int = 0,
        local_manifest: CapabilityManifest | None = None,
        command_handlers: dict[str, CommandHandler] | None = None,
        command_capabilities: dict[str, str] | None = None,
        on_invalidate_approvals: Callable[[str], None] | None = None,
        confirm_renewal: Callable[[str, str], bool] | None = None,
        recv_timeout: float = 10.0,
        now_fn: Callable[[], datetime] | None = None,
        replay_cache: NonceCache | None = None,
    ) -> None:
        self._server_store = server_store
        self._host = host
        self._port = port
        self._local_manifest = default_manifest() if local_manifest is None else local_manifest
        self._command_handlers = {} if command_handlers is None else dict(command_handlers)
        self._command_capabilities = (
            DEFAULT_COMMAND_CAPABILITIES if command_capabilities is None else command_capabilities
        )
        self._on_invalidate_approvals = on_invalidate_approvals
        self._confirm_renewal = confirm_renewal
        self._recv_timeout = recv_timeout
        self._now_fn = now_fn or (lambda: datetime.now(timezone.utc))
        self._replay_cache = replay_cache or NonceCache()
        self._active_sessions: dict[str, set[WsConnection]] = {}
        self._loop: asyncio.AbstractEventLoop | None = None
        self._ssl_ctx: ssl.SSLContext | None = None
        self._server_store.register_revocation_hook(self._on_peer_revoked)

    def _on_peer_revoked(self, fp_hex: str) -> None:
        conns = list(self._active_sessions.pop(fp_hex, set()))
        for conn in conns:
            if self._loop is not None and not self._loop.is_closed():
                self._loop.call_soon_threadsafe(
                    self._loop.create_task,
                    _safe_close(conn, 4401, "certificate revoked"),
                )
        if self._on_invalidate_approvals is not None:
            self._on_invalidate_approvals(fp_hex)

    def _build_ssl_context(self) -> ssl.SSLContext:
        identity = self._server_store.load_identity()
        now = self._now_fn()
        if not is_cert_valid(identity.cert_pem, now=now):
            raise CertificateExpiredError("Server identity certificate is expired or not yet valid")
        trusted_pems = self._server_store.trusted_peer_pems(now=now)
        if not trusted_pems:
            raise CertStoreError("No valid trusted peer certificates available for mTLS")
        return build_server_ssl_context(
            identity.cert_pem,
            identity.key_pem,
            client_ca_pems=trusted_pems,
            require_client_cert=True,
        )

    async def _handle_connection(self, conn: WsConnection) -> None:
        peer_der = conn.peer_cert_der()
        if peer_der is None:
            await _safe_close(conn, code=4401, reason="missing client certificate")
            return

        now = self._now_fn()
        try:
            peer_fp = self._server_store.verify_peer_cert(peer_der, now=now)
        except (CertificateRevokedError, CertificateExpiredError, PinMismatchError):
            await _safe_close(conn, code=4401, reason="client certificate rejected")
            return

        try:
            hello_raw = await conn.recv_text(timeout=self._recv_timeout)
            hello = json.loads(hello_raw)
        except Exception:
            await _safe_close(conn)
            return

        if not isinstance(hello, dict) or hello.get("type") != "hello":
            await _safe_send_json(conn, {"type": "hello_ack", "accepted": False, "reason": "hello"})
            await _safe_close(conn, code=4400, reason="expected hello")
            return

        nonce = hello.get("nonce")
        ts: float | None
        try:
            ts = parse_timestamp(hello.get("timestamp_s"))
        except ProtocolError:
            ts = None
        if not isinstance(nonce, str) or len(nonce) < 16 or ts is None:
            await _safe_send_json(
                conn, {"type": "hello_ack", "accepted": False, "reason": "invalid_hello"}
            )
            await _safe_close(conn, code=4400, reason="invalid_hello")
            return

        if abs(_now_epoch(now) - ts) > MAX_HANDSHAKE_SKEW_S:
            await _safe_send_json(
                conn, {"type": "hello_ack", "accepted": False, "reason": "stale_timestamp"}
            )
            await _safe_close(conn, code=4401, reason="stale_timestamp")
            return

        if not self._replay_cache.check_and_record(nonce):
            await _safe_send_json(
                conn, {"type": "hello_ack", "accepted": False, "reason": "replay_detected"}
            )
            await _safe_close(conn, code=4401, reason="replay_detected")
            return

        try:
            peer_manifest = CapabilityManifest.from_dict(hello["manifest"])
            negotiation = negotiate_capabilities(self._local_manifest, peer_manifest)
        except (KeyError, ProtocolError) as exc:
            await _safe_send_json(
                conn, {"type": "hello_ack", "accepted": False, "reason": str(exc)}
            )
            await _safe_close(conn, code=4400, reason="invalid_manifest")
            return

        await _safe_send_json(
            conn,
            {
                "type": "hello_ack",
                "accepted": negotiation.compatible,
                "reason": negotiation.reason,
                "manifest": self._local_manifest.to_dict(),
                "mutations_allowed": negotiation.mutations_allowed,
                "read_only_fallback": negotiation.read_only_fallback,
            },
        )
        if not negotiation.compatible:
            await _safe_close(conn, code=4400, reason="incompatible_protocol")
            return

        self._active_sessions.setdefault(peer_fp, set()).add(conn)
        try:
            while True:
                try:
                    frame = await conn.recv_text(timeout=self._recv_timeout)
                except Exception:
                    break

                cur_now = self._now_fn()
                try:
                    self._server_store.verify_peer_cert(peer_der, now=cur_now)
                except (CertificateRevokedError, CertificateExpiredError, PinMismatchError):
                    await _safe_close(conn, code=4401, reason="certificate invalidated")
                    break

                try:
                    parsed = json.loads(frame)
                except json.JSONDecodeError:
                    await _safe_send_json(conn, {"ok": False, "error": "invalid_json"})
                    continue

                if isinstance(parsed, dict) and parsed.get("type") == "renew_request":
                    try:
                        record = await handle_peer_cert_renewal(
                            conn,
                            self._server_store,
                            parsed,
                            confirm_renewal=self._confirm_renewal,
                            timeout=self._recv_timeout,
                            now=cur_now,
                        )
                        if self._ssl_ctx is not None:
                            # Let the renewed peer reconnect without restarting the agent. The
                            # retired certificate is refused by verify_peer_cert.
                            self._ssl_ctx.load_verify_locations(
                                cadata=record.cert_pem.decode("ascii")
                            )
                        logger.info("peer_cert_rotated new_fp=%s", record.fingerprint_hex[:12])
                    except CertStoreError as exc:
                        logger.warning("peer_cert_renewal_failed reason=%s", type(exc).__name__)
                    break

                try:
                    envelope = ProtocolEnvelope.decode(frame)
                except ProtocolError:
                    await _safe_send_json(conn, {"ok": False, "error": "invalid_envelope"})
                    continue

                if abs(_now_epoch(cur_now) - envelope.timestamp_s) > MAX_HANDSHAKE_SKEW_S:
                    await _safe_send_json(conn, {"ok": False, "error": "stale_timestamp"})
                    continue
                if not self._replay_cache.check_and_record(envelope.message_id):
                    await _safe_send_json(conn, {"ok": False, "error": "replay_detected"})
                    continue

                allowed, reason = validate_command(
                    envelope.command,
                    negotiation,
                    command_capabilities=self._command_capabilities,
                )
                if not allowed:
                    await _safe_send_json(
                        conn,
                        {
                            "ok": False,
                            "message_id": envelope.message_id,
                            "error": reason,
                        },
                    )
                    continue

                handler = self._command_handlers.get(envelope.command)
                if handler is None:
                    await _safe_send_json(
                        conn,
                        {
                            "ok": False,
                            "message_id": envelope.message_id,
                            "error": "unknown_command",
                        },
                    )
                    continue

                result = await handler(envelope, negotiation, peer_fp)
                await _safe_send_json(
                    conn,
                    {
                        "ok": True,
                        "message_id": envelope.message_id,
                        "result": result,
                    },
                )
        finally:
            bucket = self._active_sessions.get(peer_fp)
            if bucket is not None:
                bucket.discard(conn)
                if not bucket:
                    self._active_sessions.pop(peer_fp, None)
            await _safe_close(conn)

    @asynccontextmanager
    async def serve(self) -> AsyncIterator[WsServerHandle]:
        """Start the strictly verifying mTLS WebSocket server."""
        self._loop = asyncio.get_running_loop()
        ssl_ctx = self._ssl_ctx = self._build_ssl_context()
        async with serve_tls(self._handle_connection, self._host, self._port, ssl_ctx) as handle:
            yield handle


__all__ = [
    "BASE_BACKOFF_S",
    "DEFAULT_TOKEN_BYTES",
    "MAX_BACKOFF_S",
    "MAX_FAILED_ATTEMPTS",
    "MAX_PAIRING_WINDOW_S",
    "PAIRING_URI_SCHEME",
    "FingerprintMismatchError",
    "MtlsServer",
    "MtlsSession",
    "NonceCache",
    "PairingError",
    "PairingRejectedError",
    "PairingResult",
    "PairingServer",
    "PairingUriInfo",
    "PairingWindow",
    "RateLimitedError",
    "RateLimiter",
    "ReplayDetectedError",
    "WsHandshakeError",
    "build_pairing_uri",
    "default_manifest",
    "generate_pairing_token",
    "open_mtls_session",
    "pair_with_agent",
    "parse_pairing_uri",
]
