"""Swappable message decoder protocol, status types, and shared limits."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal, Protocol, runtime_checkable

DecodeStatus = Literal["decoded", "definition_only", "unresolved", "error"]

DEFAULT_MAX_PAYLOAD_BYTES = 16 * 1024 * 1024  # 16 MiB bounded preview safety cap


@dataclass(frozen=True, slots=True)
class DecodedMessage:
    """Result returned by any :class:`MessageDecoder` implementation."""

    schema_name: str
    decoder_id: str
    status: DecodeStatus
    fields: dict[str, Any] = field(default_factory=dict)
    reason: str | None = None
    elapsed_ms: float = 0.0
    type_hash: str | None = None
    raw_size_bytes: int = 0
    constants: dict[str, Any] = field(default_factory=dict)


@runtime_checkable
class MessageDecoder(Protocol):
    """Protocol implemented by interchangeable message decoding backends (D32, §7.4)."""

    @property
    def decoder_id(self) -> str:
        """Stable identifier for this decoder backend."""
        ...

    def has_schema(self, schema_name: str) -> bool:
        """Return True if the schema definition is known to this decoder."""
        ...

    def decode(
        self,
        schema_name: str,
        payload: bytes | bytearray | memoryview,
    ) -> DecodedMessage:
        """Decode serialized bytes for ``schema_name`` without executing workspace code."""
        ...
