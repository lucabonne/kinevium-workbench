"""Hardened read-only Git wrapper for untrusted repositories (design §5.1.1, D59)."""

from __future__ import annotations

from kinevium_core.git_safe.wrapper import (
    ALLOWED_SUBCOMMANDS,
    CommitInfo,
    ExcludedPathError,
    GitExecutionError,
    HardenedGitReader,
    SafeGitError,
    StatusEntry,
    TreeEntry,
    UnsafeGitCommandError,
    build_sanitized_env,
)

__all__ = [
    "ALLOWED_SUBCOMMANDS",
    "CommitInfo",
    "ExcludedPathError",
    "GitExecutionError",
    "HardenedGitReader",
    "SafeGitError",
    "StatusEntry",
    "TreeEntry",
    "UnsafeGitCommandError",
    "build_sanitized_env",
]
