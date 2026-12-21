"""Loopback WebSocket server and synthetic offline ROS 2 graph (Phase 0)."""

from __future__ import annotations

from kinevium_core.server.synthetic import build_synthetic_delta, build_synthetic_model
from kinevium_core.server.ws_server import (
    AUTH_TIMEOUT_SECONDS,
    CLOSE_AUTH_FAILED,
    DEFAULT_CAPABILITIES,
    MAX_FRAME_SIZE,
    MIN_TOKEN_LENGTH,
    CoreWsServer,
    validate_loopback_host,
)

__all__ = [
    "AUTH_TIMEOUT_SECONDS",
    "CLOSE_AUTH_FAILED",
    "DEFAULT_CAPABILITIES",
    "MAX_FRAME_SIZE",
    "MIN_TOKEN_LENGTH",
    "CoreWsServer",
    "build_synthetic_delta",
    "build_synthetic_model",
    "validate_loopback_host",
]
