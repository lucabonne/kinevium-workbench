"""Message decoding, MCAP storage checks, and compatibility matrix helpers."""

from __future__ import annotations

from kinevium_core.decoding.base import (
    DEFAULT_MAX_PAYLOAD_BYTES,
    DecodedMessage,
    DecodeStatus,
    MessageDecoder,
)
from kinevium_core.decoding.matrix import (
    REFERENCE_COMBINATIONS,
    CompatibilityEntry,
    SupportStatus,
    format_matrix_table,
    format_support_summary,
    is_feature_supported,
    normalize_arch,
    normalize_distro,
    parse_matrix_markdown,
    resolve_entry,
)
from kinevium_core.decoding.mcap_check import (
    HUMBLE_MCAP_INSTALL_CMD,
    McapPluginStatus,
    McapUnavailableError,
    check_mcap_plugin,
    ensure_mcap_recording_allowed,
    mcap_install_command,
    mcap_package_name,
)
from kinevium_core.decoding.rosbags_decoder import RosbagsDecoder

__all__ = [
    "DEFAULT_MAX_PAYLOAD_BYTES",
    "HUMBLE_MCAP_INSTALL_CMD",
    "REFERENCE_COMBINATIONS",
    "CompatibilityEntry",
    "DecodeStatus",
    "DecodedMessage",
    "McapPluginStatus",
    "McapUnavailableError",
    "MessageDecoder",
    "RosbagsDecoder",
    "SupportStatus",
    "check_mcap_plugin",
    "ensure_mcap_recording_allowed",
    "format_matrix_table",
    "format_support_summary",
    "is_feature_supported",
    "mcap_install_command",
    "mcap_package_name",
    "normalize_arch",
    "normalize_distro",
    "parse_matrix_markdown",
    "resolve_entry",
]
