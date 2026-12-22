"""Agent envelope framing and capability/version negotiation (design §9.6, D46).

Enforces fail-closed compatibility checks:
- Incompatible protocol major, schema version, or auth version refuses connection.
- Compatible major/schema/auth with minor or partial capability mismatch exposes only the
  explicitly compatible read-only subset and disables ALL mutations.
- Unknown envelope fields are ignored safely; unknown commands are never executed.
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass, field
from typing import Any

PROTOCOL_MAJOR = 1
PROTOCOL_MINOR = 0
SCHEMA_VERSION = "1.0"
AUTH_VERSION = 1

_CAP_VERSION_RE = re.compile(r"^([0-9]+)\.([0-9]+)$")

KNOWN_MUTATING_CAPABILITIES: frozenset[str] = frozenset(
    {
        "params.write",
        "process.launch",
        "process.stop",
        "topic.publish",
        "service.call",
        "action.send_goal",
        "workspace.write",
        "workspace.build",
        "cert.renew",
    }
)

DEFAULT_READ_ONLY_CAPABILITIES: dict[str, str] = {
    "graph.inspect": "1.0",
    "params.read": "1.0",
    "logs.read": "1.0",
    "topics.sample": "1.0",
}

DEFAULT_MUTATING_CAPABILITIES: dict[str, str] = {
    "params.write": "1.0",
    "process.launch": "1.0",
    "process.stop": "1.0",
    "cert.renew": "1.0",
}

DEFAULT_COMMAND_CAPABILITIES: dict[str, str] = {
    "graph.get_snapshot": "graph.inspect",
    "params.get": "params.read",
    "logs.tail": "logs.read",
    "topics.sample": "topics.sample",
    "params.set": "params.write",
    "process.launch": "process.launch",
    "process.stop": "process.stop",
    "cert.renew": "cert.renew",
}


class ProtocolError(ValueError):
    """Raised when an envelope or capability manifest is malformed or invalid."""


def _parse_capability_version(name: str, version_str: str) -> tuple[int, int]:
    match = _CAP_VERSION_RE.match(version_str.strip()) if isinstance(version_str, str) else None
    if match is None:
        raise ProtocolError(f"Malformed version {version_str!r} for capability {name!r}")
    return int(match.group(1)), int(match.group(2))


def _require_non_neg_int(value: Any, field_name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ProtocolError(f"{field_name} must be a non-negative integer")
    return value


@dataclass(frozen=True)
class CapabilityManifest:
    """Versioned protocol and capability manifest exchanged after mTLS authentication."""

    capabilities: dict[str, str]
    protocol_major: int = PROTOCOL_MAJOR
    protocol_minor: int = PROTOCOL_MINOR
    schema_version: str = SCHEMA_VERSION
    auth_version: int = AUTH_VERSION
    target_id: str = ""
    agent_version: str = "0.0.0"
    mutating_capabilities: frozenset[str] = field(default_factory=frozenset)

    def __post_init__(self) -> None:
        _require_non_neg_int(self.protocol_major, "protocol_major")
        _require_non_neg_int(self.protocol_minor, "protocol_minor")
        _require_non_neg_int(self.auth_version, "auth_version")
        if not isinstance(self.schema_version, str) or not self.schema_version.strip():
            raise ProtocolError("schema_version must be a non-empty string")
        for cap_name, cap_ver in self.capabilities.items():
            if not isinstance(cap_name, str) or not cap_name.strip():
                raise ProtocolError("capability names must be non-empty strings")
            _parse_capability_version(cap_name, cap_ver)

    def to_dict(self) -> dict[str, Any]:
        """Serialize the manifest as a JSON-compatible dictionary."""
        return {
            "protocol_major": self.protocol_major,
            "protocol_minor": self.protocol_minor,
            "schema_version": self.schema_version,
            "auth_version": self.auth_version,
            "target_id": self.target_id,
            "agent_version": self.agent_version,
            "capabilities": dict(sorted(self.capabilities.items())),
            "mutating_capabilities": sorted(self.mutating_capabilities),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> CapabilityManifest:
        """Deserialize a manifest, ignoring unknown extra fields safely."""
        if not isinstance(data, dict):
            raise ProtocolError("Manifest must be a JSON object")
        raw_caps = data.get("capabilities")
        if not isinstance(raw_caps, dict):
            raise ProtocolError("Manifest 'capabilities' must be an object")
        caps: dict[str, str] = {}
        for key, value in raw_caps.items():
            if not isinstance(key, str) or not isinstance(value, str):
                raise ProtocolError("Manifest capability entries must map str -> str")
            caps[key] = value
        raw_mut = data.get("mutating_capabilities", [])
        if not isinstance(raw_mut, list) or not all(isinstance(item, str) for item in raw_mut):
            raise ProtocolError("Manifest 'mutating_capabilities' must be a list of strings")
        return cls(
            capabilities=caps,
            protocol_major=_require_non_neg_int(data.get("protocol_major"), "protocol_major"),
            protocol_minor=_require_non_neg_int(data.get("protocol_minor"), "protocol_minor"),
            schema_version=str(data.get("schema_version", "")),
            auth_version=_require_non_neg_int(data.get("auth_version"), "auth_version"),
            target_id=str(data.get("target_id", "")),
            agent_version=str(data.get("agent_version", "")),
            mutating_capabilities=frozenset(raw_mut),
        )


@dataclass(frozen=True)
class NegotiationResult:
    """Outcome of version/capability negotiation between two authenticated peers."""

    compatible: bool
    read_only_fallback: bool
    mutations_allowed: bool
    negotiated_major: int | None
    negotiated_minor: int | None
    schema_version: str | None
    active_capabilities: dict[str, str]
    disabled_capabilities: tuple[str, ...]
    reason: str


def _fail_closed(reason: str, disabled: tuple[str, ...] = ()) -> NegotiationResult:
    return NegotiationResult(
        compatible=False,
        read_only_fallback=False,
        mutations_allowed=False,
        negotiated_major=None,
        negotiated_minor=None,
        schema_version=None,
        active_capabilities={},
        disabled_capabilities=disabled,
        reason=reason,
    )


def negotiate_capabilities(
    local: CapabilityManifest,
    peer: CapabilityManifest,
) -> NegotiationResult:
    """Intersect local and peer manifests with fail-closed mutation semantics (design §9.6)."""
    if local.auth_version != peer.auth_version:
        return _fail_closed(
            f"Incompatible auth_version (local={local.auth_version}, peer={peer.auth_version})"
        )
    if local.protocol_major != peer.protocol_major:
        return _fail_closed(
            f"Incompatible protocol major (local={local.protocol_major}, "
            f"peer={peer.protocol_major})"
        )
    if local.schema_version != peer.schema_version:
        return _fail_closed(
            f"Incompatible schema_version (local={local.schema_version!r}, "
            f"peer={peer.schema_version!r})"
        )

    all_caps = sorted(set(local.capabilities) | set(peer.capabilities))
    mutating_set = (
        KNOWN_MUTATING_CAPABILITIES | local.mutating_capabilities | peer.mutating_capabilities
    )
    intersected: dict[str, str] = {}
    disabled: list[str] = []
    partial_mismatch = local.protocol_minor != peer.protocol_minor

    for cap in all_caps:
        local_ver_str = local.capabilities.get(cap)
        peer_ver_str = peer.capabilities.get(cap)
        if local_ver_str is None or peer_ver_str is None:
            disabled.append(cap)
            partial_mismatch = True
            continue
        l_maj, l_min = _parse_capability_version(cap, local_ver_str)
        p_maj, p_min = _parse_capability_version(cap, peer_ver_str)
        if l_maj != p_maj:
            disabled.append(cap)
            partial_mismatch = True
            continue
        if l_min != p_min:
            partial_mismatch = True
        intersected[cap] = f"{l_maj}.{min(l_min, p_min)}"

    negotiated_minor = min(local.protocol_minor, peer.protocol_minor)

    if partial_mismatch:
        read_only_caps: dict[str, str] = {}
        for cap, ver in intersected.items():
            if cap in mutating_set:
                disabled.append(cap)
            else:
                read_only_caps[cap] = ver
        if not read_only_caps:
            return _fail_closed(
                "No compatible read-only capabilities after version/capability mismatch",
                disabled=tuple(sorted(set(disabled))),
            )
        return NegotiationResult(
            compatible=True,
            read_only_fallback=True,
            mutations_allowed=False,
            negotiated_major=local.protocol_major,
            negotiated_minor=negotiated_minor,
            schema_version=local.schema_version,
            active_capabilities=read_only_caps,
            disabled_capabilities=tuple(sorted(set(disabled))),
            reason="Partial version or capability mismatch; restricted to read-only subset",
        )

    return NegotiationResult(
        compatible=True,
        read_only_fallback=False,
        mutations_allowed=True,
        negotiated_major=local.protocol_major,
        negotiated_minor=negotiated_minor,
        schema_version=local.schema_version,
        active_capabilities=intersected,
        disabled_capabilities=(),
        reason="Full protocol and capability match",
    )


def validate_command(
    command: str,
    negotiation: NegotiationResult,
    command_capabilities: dict[str, str] | None = None,
    mutating_capabilities: frozenset[str] | None = None,
) -> tuple[bool, str]:
    """Check whether ``command`` may be dispatched under the negotiated session state."""
    if not negotiation.compatible:
        return False, "incompatible_session"
    cmd_map = DEFAULT_COMMAND_CAPABILITIES if command_capabilities is None else command_capabilities
    required_cap = cmd_map.get(command)
    if required_cap is None:
        return False, "unknown_command"
    mut_set = (
        KNOWN_MUTATING_CAPABILITIES
        if mutating_capabilities is None
        else KNOWN_MUTATING_CAPABILITIES | mutating_capabilities
    )
    if required_cap in mut_set and not negotiation.mutations_allowed:
        return False, "mutations_disabled"
    if required_cap not in negotiation.active_capabilities:
        return False, "capability_disabled"
    return True, "ok"


def parse_timestamp(value: Any) -> float:
    """Return a finite timestamp; NaN would pass every freshness comparison."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ProtocolError("'timestamp_s' must be numeric")
    try:
        timestamp = float(value)
    except OverflowError as exc:
        raise ProtocolError("'timestamp_s' is out of range") from exc
    if not math.isfinite(timestamp):
        raise ProtocolError("'timestamp_s' must be finite")
    return timestamp


@dataclass(frozen=True)
class ProtocolEnvelope:
    """Versioned command envelope carried over authenticated mTLS WebSocket frames."""

    message_id: str
    timestamp_s: float
    command: str
    payload: dict[str, Any] = field(default_factory=dict)
    protocol_major: int = PROTOCOL_MAJOR
    protocol_minor: int = PROTOCOL_MINOR
    schema_version: str = SCHEMA_VERSION

    def encode(self) -> str:
        """Encode the envelope as canonical JSON."""
        return json.dumps(
            {
                "protocol_major": self.protocol_major,
                "protocol_minor": self.protocol_minor,
                "schema_version": self.schema_version,
                "message_id": self.message_id,
                "timestamp_s": self.timestamp_s,
                "command": self.command,
                "payload": self.payload,
            },
            sort_keys=True,
            separators=(",", ":"),
        )

    @classmethod
    def decode(cls, raw: str) -> ProtocolEnvelope:
        """Decode and validate an envelope JSON frame, ignoring unknown extra fields."""
        try:
            data = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ProtocolError(f"Invalid envelope JSON: {exc}") from exc
        if not isinstance(data, dict):
            raise ProtocolError("Envelope must be a JSON object")

        message_id = data.get("message_id")
        command = data.get("command")
        payload = data.get("payload", {})
        timestamp_s = parse_timestamp(data.get("timestamp_s"))
        schema_version = data.get("schema_version")

        if not isinstance(message_id, str) or len(message_id) < 16:
            raise ProtocolError("Envelope 'message_id' must be a string of >= 16 characters")
        if not isinstance(command, str) or not command.strip():
            raise ProtocolError("Envelope 'command' must be a non-empty string")
        if not isinstance(payload, dict):
            raise ProtocolError("Envelope 'payload' must be a JSON object")
        if not isinstance(schema_version, str) or not schema_version.strip():
            raise ProtocolError("Envelope 'schema_version' must be a non-empty string")

        return cls(
            message_id=message_id,
            timestamp_s=timestamp_s,
            command=command,
            payload=payload,
            protocol_major=_require_non_neg_int(data.get("protocol_major"), "protocol_major"),
            protocol_minor=_require_non_neg_int(data.get("protocol_minor"), "protocol_minor"),
            schema_version=schema_version,
        )
