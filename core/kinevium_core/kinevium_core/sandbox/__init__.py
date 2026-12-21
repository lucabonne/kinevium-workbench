"""Deny-by-default bubblewrap (``bwrap``) sandbox prototype for launch evaluation.

See ``docs/design.md`` §5.1.2, §5.4, §17.2, and decision D33.
"""

from __future__ import annotations

from kinevium_core.sandbox.bwrap import (
    ALLOWED_ENV_KEYS,
    FORBIDDEN_EXACT_ROOTS,
    BwrapProbeResult,
    SandboxError,
    SandboxOutputLimitError,
    SandboxPolicy,
    SandboxPolicyError,
    SandboxResult,
    SandboxTimeoutError,
    SandboxUnavailableError,
    build_bwrap_argv,
    default_runtime_ro_mounts,
    evaluate_launch_json,
    probe_bwrap_isolation,
    run_sandboxed,
    verify_mount_snapshot,
)

__all__ = [
    "ALLOWED_ENV_KEYS",
    "FORBIDDEN_EXACT_ROOTS",
    "BwrapProbeResult",
    "SandboxError",
    "SandboxOutputLimitError",
    "SandboxPolicy",
    "SandboxPolicyError",
    "SandboxResult",
    "SandboxTimeoutError",
    "SandboxUnavailableError",
    "build_bwrap_argv",
    "default_runtime_ro_mounts",
    "evaluate_launch_json",
    "probe_bwrap_isolation",
    "run_sandboxed",
    "verify_mount_snapshot",
]
