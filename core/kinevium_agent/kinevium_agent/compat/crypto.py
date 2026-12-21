"""Cryptographic and TLS helpers backed by Ubuntu's python3-cryptography.

This is the sole module in ``kinevium_agent`` permitted to import ``cryptography``
(design §15.2, D30, D60). All other modules must import these helpers through
``kinevium_agent.compat``.

Compatibility notes:
- Ubuntu 22.04 ships ``python3-cryptography`` 3.4.8; Ubuntu 24.04 ships 41.0.7.
- ``not_valid_before_utc`` / ``not_valid_after_utc`` were added in cryptography 42.0, so
  this module checks for those properties and falls back to naive-UTC ``not_valid_before``
  / ``not_valid_after``, always returning timezone-aware UTC datetimes.
- Naive UTC datetimes are passed to ``CertificateBuilder`` for 3.4.8 compatibility.
"""

from __future__ import annotations

import contextlib
import hashlib
import hmac
import ipaddress
import os
import ssl
import tempfile
from collections.abc import Sequence
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from cryptography import x509
    from cryptography.hazmat.primitives.asymmetric import ec

_PEM_CERT_MARKER = b"-----BEGIN CERTIFICATE-----"
_DEFAULT_SAN_DNS: tuple[str, ...] = ("localhost",)
_DEFAULT_SAN_IPS: tuple[str, ...] = ("127.0.0.1", "::1")


def _import_cryptography() -> tuple[Any, Any, Any, Any, Any, Any]:
    """Import cryptography lazily so compat version checks can run without it."""
    import cryptography
    from cryptography import x509 as x509_mod
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec as ec_mod
    from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

    return cryptography, x509_mod, hashes, serialization, ec_mod, (ExtendedKeyUsageOID, NameOID)


def installed_cryptography_version() -> str:
    """Return the installed ``cryptography`` package version string."""
    try:
        cryptography, *_ = _import_cryptography()
    except ImportError as exc:
        raise RuntimeError(
            "python3-cryptography is not installed; install it with "
            "'sudo apt-get install -y python3-cryptography' (design D30)."
        ) from exc
    version: str = cryptography.__version__
    return version


def generate_ec_keypair() -> ec.EllipticCurvePrivateKey:
    """Generate a new SECP256R1 (P-256) private key."""
    _, _, _, _, ec_mod, _ = _import_cryptography()
    key: ec.EllipticCurvePrivateKey = ec_mod.generate_private_key(ec_mod.SECP256R1())
    return key


def create_self_signed_cert(
    private_key: ec.EllipticCurvePrivateKey,
    common_name: str,
    validity_days: int = 365,
    serial_number: int | None = None,
    *,
    san_dns_names: Sequence[str] | None = None,
    san_ip_addresses: Sequence[str] | None = None,
) -> x509.Certificate:
    """Create a self-signed X.509 v3 certificate suitable for OpenSSL 3 mTLS pinning.

    Sets ``BasicConstraints(ca=True, path_length=0)`` and ``key_cert_sign=True`` so that
    standard OpenSSL 3.0 verification accepts the pinned self-signed peer certificate via
    ``load_verify_locations(cadata=...)`` without disabling verification flags.
    """
    if not common_name.strip():
        raise ValueError("common_name must not be empty")
    if validity_days < 1:
        raise ValueError("validity_days must be >= 1")

    _, x509_mod, hashes, _, _, oids = _import_cryptography()
    extended_key_usage_oid, name_oid = oids

    now_utc = datetime.now(timezone.utc).replace(microsecond=0)
    not_before = now_utc.replace(tzinfo=None)
    not_after = (now_utc + timedelta(days=validity_days)).replace(tzinfo=None)

    subject = x509_mod.Name([x509_mod.NameAttribute(name_oid.COMMON_NAME, common_name)])
    public_key = private_key.public_key()
    serial = serial_number if serial_number is not None else x509_mod.random_serial_number()

    dns_names = _DEFAULT_SAN_DNS if san_dns_names is None else tuple(san_dns_names)
    ip_strings = _DEFAULT_SAN_IPS if san_ip_addresses is None else tuple(san_ip_addresses)
    san_entries: list[Any] = [x509_mod.DNSName(name) for name in dns_names]
    san_entries.extend(x509_mod.IPAddress(ipaddress.ip_address(addr)) for addr in ip_strings)

    builder = (
        x509_mod.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(subject)
        .public_key(public_key)
        .serial_number(serial)
        .not_valid_before(not_before)
        .not_valid_after(not_after)
        .add_extension(x509_mod.BasicConstraints(ca=True, path_length=0), critical=True)
        .add_extension(
            x509_mod.KeyUsage(
                digital_signature=True,
                content_commitment=False,
                key_encipherment=False,
                data_encipherment=False,
                key_agreement=False,
                key_cert_sign=True,
                crl_sign=False,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .add_extension(
            x509_mod.ExtendedKeyUsage(
                [
                    extended_key_usage_oid.SERVER_AUTH,
                    extended_key_usage_oid.CLIENT_AUTH,
                ]
            ),
            critical=False,
        )
        .add_extension(
            x509_mod.SubjectKeyIdentifier.from_public_key(public_key),
            critical=False,
        )
        .add_extension(
            x509_mod.AuthorityKeyIdentifier.from_issuer_public_key(public_key),
            critical=False,
        )
    )
    if san_entries:
        builder = builder.add_extension(
            x509_mod.SubjectAlternativeName(san_entries),
            critical=False,
        )

    cert: x509.Certificate = builder.sign(private_key=private_key, algorithm=hashes.SHA256())
    return cert


def _load_cert_pem_or_der(cert_pem_or_der: bytes) -> x509.Certificate:
    _, x509_mod, *_ = _import_cryptography()
    if cert_pem_or_der.lstrip().startswith(_PEM_CERT_MARKER):
        cert: x509.Certificate = x509_mod.load_pem_x509_certificate(cert_pem_or_der)
    else:
        cert = x509_mod.load_der_x509_certificate(cert_pem_or_der)
    return cert


def cert_pem_to_der(cert_pem: bytes) -> bytes:
    """Convert a PEM-encoded X.509 certificate to DER bytes."""
    _, x509_mod, _, serialization, _, _ = _import_cryptography()
    cert = x509_mod.load_pem_x509_certificate(cert_pem)
    der: bytes = cert.public_bytes(serialization.Encoding.DER)
    return der


def cert_fingerprint_sha256(cert_pem_or_der: bytes) -> str:
    """Return the full lowercase 64-hex-character SHA-256 fingerprint of a certificate."""
    _, _, _, serialization, _, _ = _import_cryptography()
    cert = _load_cert_pem_or_der(cert_pem_or_der)
    der: bytes = cert.public_bytes(serialization.Encoding.DER)
    return hashlib.sha256(der).hexdigest()


def format_fingerprint_colon(fp_hex: str) -> str:
    """Format a 64-character SHA-256 hex fingerprint as colon-separated byte pairs."""
    normalized = fp_hex.strip().lower()
    if len(normalized) != 64:
        raise ValueError(
            f"Expected 64 hex characters for SHA-256 fingerprint, got {len(normalized)}"
        )
    try:
        bytes.fromhex(normalized)
    except ValueError as exc:
        raise ValueError("SHA-256 fingerprint contains non-hexadecimal characters") from exc
    return ":".join(normalized[i : i + 2] for i in range(0, 64, 2))


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def cert_validity_window(cert_pem_or_der: bytes) -> tuple[datetime, datetime]:
    """Return ``(not_valid_before, not_valid_after)`` as timezone-aware UTC datetimes."""
    cert = _load_cert_pem_or_der(cert_pem_or_der)
    raw_before: datetime | None = getattr(cert, "not_valid_before_utc", None)
    raw_after: datetime | None = getattr(cert, "not_valid_after_utc", None)
    if raw_before is None:
        raw_before = cert.not_valid_before
    if raw_after is None:
        raw_after = cert.not_valid_after
    return _ensure_utc(raw_before), _ensure_utc(raw_after)


def serialize_private_key_pem(key: ec.EllipticCurvePrivateKey) -> bytes:
    """Serialize an elliptic-curve private key as unencrypted PKCS#8 PEM bytes."""
    _, _, _, serialization, _, _ = _import_cryptography()
    pem: bytes = key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
    return pem


def serialize_cert_pem(cert: x509.Certificate) -> bytes:
    """Serialize an X.509 certificate as PEM bytes."""
    _, _, _, serialization, _, _ = _import_cryptography()
    pem: bytes = cert.public_bytes(serialization.Encoding.PEM)
    return pem


def load_private_key_pem(data: bytes) -> ec.EllipticCurvePrivateKey:
    """Load an unencrypted PEM-encoded elliptic-curve private key."""
    _, _, _, serialization, ec_mod, _ = _import_cryptography()
    key = serialization.load_pem_private_key(data, password=None)
    if not isinstance(key, ec_mod.EllipticCurvePrivateKey):
        raise ValueError(f"Expected elliptic-curve private key, got {type(key).__name__}")
    return key


def load_cert_pem(data: bytes) -> x509.Certificate:
    """Load a PEM-encoded X.509 certificate."""
    _, x509_mod, *_ = _import_cryptography()
    cert: x509.Certificate = x509_mod.load_pem_x509_certificate(data)
    return cert


def public_key_matches_cert(
    private_key: ec.EllipticCurvePrivateKey,
    cert_pem_or_der: bytes,
) -> bool:
    """Return True when ``private_key`` matches the public key inside ``cert_pem_or_der``."""
    _, _, _, serialization, _, _ = _import_cryptography()
    cert = _load_cert_pem_or_der(cert_pem_or_der)
    key_spki: bytes = private_key.public_key().public_bytes(
        encoding=serialization.Encoding.DER,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    cert_spki: bytes = cert.public_key().public_bytes(
        encoding=serialization.Encoding.DER,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    return hmac.compare_digest(key_spki, cert_spki)


def _write_private_file(directory: Path, name: str, data: bytes) -> Path:
    path = directory / name
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
    except Exception:
        # os.fdopen takes ownership only when it succeeds.
        with contextlib.suppress(OSError):
            path.unlink()
        raise
    return path


def _load_cert_chain_from_pem(ctx: ssl.SSLContext, cert_pem: bytes, key_pem: bytes) -> None:
    if not cert_pem or not key_pem:
        raise ValueError("cert_pem and key_pem must both be non-empty")
    # TemporaryDirectory uses mode 0700 and cleans up immediately on exit.
    with tempfile.TemporaryDirectory(prefix="kinevium-tls-") as tmp_dir:
        base = Path(tmp_dir)
        cert_path = _write_private_file(base, "cert.pem", cert_pem)
        key_path = _write_private_file(base, "key.pem", key_pem)
        ctx.load_cert_chain(certfile=str(cert_path), keyfile=str(key_path))


def _combine_pems(pems: Sequence[bytes]) -> str:
    decoded: list[str] = []
    for pem in pems:
        text = pem.decode("ascii").strip()
        if not text:
            raise ValueError("PEM entry must not be empty")
        decoded.append(text)
    if not decoded:
        raise ValueError("At least one certificate PEM is required")
    return "\n".join(decoded) + "\n"


def build_server_ssl_context(
    cert_pem: bytes,
    key_pem: bytes,
    client_ca_pems: Sequence[bytes] | None = None,
    require_client_cert: bool = False,
) -> ssl.SSLContext:
    """Build a TLS 1.2+ server ``SSLContext``, optionally enforcing pinned mTLS clients."""
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    _load_cert_chain_from_pem(ctx, cert_pem, key_pem)

    if require_client_cert:
        if not client_ca_pems:
            raise ValueError("client_ca_pems must be non-empty when require_client_cert=True")
        ctx.load_verify_locations(cadata=_combine_pems(client_ca_pems))
        ctx.verify_mode = ssl.CERT_REQUIRED
    else:
        if client_ca_pems:
            ctx.load_verify_locations(cadata=_combine_pems(client_ca_pems))
        ctx.verify_mode = ssl.CERT_NONE
    return ctx


def build_client_ssl_context(
    cert_pem: bytes | None = None,
    key_pem: bytes | None = None,
    server_ca_pem: bytes | None = None,
    *,
    check_hostname: bool = True,
) -> ssl.SSLContext:
    """Build a strictly verifying TLS 1.2+ client ``SSLContext`` (``CERT_REQUIRED``).

    For SSH-style pairing Step 2 pre-authentication fingerprint extraction only, use
    :func:`build_pairing_client_ssl_context` instead.
    """
    if (cert_pem is None) != (key_pem is None):
        raise ValueError("cert_pem and key_pem must either both be provided or both be omitted")

    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.check_hostname = check_hostname
    ctx.verify_mode = ssl.CERT_REQUIRED

    if server_ca_pem is not None:
        ctx.load_verify_locations(cadata=_combine_pems([server_ca_pem]))

    if cert_pem is not None and key_pem is not None:
        _load_cert_chain_from_pem(ctx, cert_pem, key_pem)
    return ctx


def build_pairing_client_ssl_context(
    cert_pem: bytes | None = None,
    key_pem: bytes | None = None,
) -> ssl.SSLContext:
    """Build a pre-auth TLS 1.2+ client context for SSH-style pairing Step 2 only.

    WARNING: Certificate verification and hostname checking are disabled so the client can
    retrieve the server's peer certificate DER bytes and display its full SHA-256
    fingerprint for operator confirmation (design §9.4). Callers MUST verify the exact
    SHA-256 fingerprint before sending any pairing token or application data.
    """
    if (cert_pem is None) != (key_pem is None):
        raise ValueError("cert_pem and key_pem must either both be provided or both be omitted")

    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE

    if cert_pem is not None and key_pem is not None:
        _load_cert_chain_from_pem(ctx, cert_pem, key_pem)
    return ctx
