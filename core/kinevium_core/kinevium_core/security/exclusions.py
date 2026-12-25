"""Independent per-channel exclusion policy schema and redaction helpers.

Design references: §5.1.1, D44.

Channels (``indexing``, ``recording``, ``export``, ``ai_access``) are evaluated
independently. Deny rules always win over allow rules, symlinks are resolved
relative to the workspace root, and symlink escapes outside the root are blocked.
"""

from __future__ import annotations

import os
import posixpath
import re
from collections.abc import Sequence
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

PolicyChannel = Literal["indexing", "recording", "export", "ai_access"]
SubjectKind = Literal["path", "topic", "parameter", "log_stream", "derived_metadata"]

ALL_CHANNELS: tuple[PolicyChannel, ...] = ("indexing", "recording", "export", "ai_access")

DEFAULT_DENY_PATH_GLOBS: tuple[str, ...] = (
    "*.pem",
    "*.key",
    "id_rsa*",
    "id_ed25519*",
    ".env",
    ".env.*",
    ".ssh/**",
    "**/.ssh/**",
    ".gnupg/**",
    "**/.gnupg/**",
    ".aws/**",
    "**/.aws/**",
    ".netrc",
    ".git-credentials",
    "*credentials*",
    ".kinevium/local/**",
    "**/.kinevium/local/**",
    "build/**",
    "install/**",
    "log/**",
    "__pycache__/**",
    "**/__pycache__/**",
)


def _glob_to_regex(pattern: str) -> re.Pattern[str]:
    """Compile a POSIX glob pattern supporting ``**``, ``*``, and ``?``."""
    norm = pattern.replace("\\", "/")
    while norm.startswith("./"):
        norm = norm[2:]
    parts: list[str] = ["^"]
    idx = 0
    length = len(norm)
    while idx < length:
        if norm.startswith("**/", idx):
            parts.append("(?:.*/)?")
            idx += 3
        elif norm.startswith("/**", idx):
            parts.append("(?:/.*)?")
            idx += 3
        elif norm.startswith("**", idx):
            parts.append(".*")
            idx += 2
        elif norm[idx] == "*":
            parts.append("[^/]*")
            idx += 1
        elif norm[idx] == "?":
            parts.append("[^/]")
            idx += 1
        else:
            parts.append(re.escape(norm[idx]))
            idx += 1
    parts.append("$")
    # DOTALL: file names may hold line breaks, and ``**`` must not stop at them.
    return re.compile("".join(parts), re.IGNORECASE | re.DOTALL)


def _normalize_rel_posix(value: str) -> str:
    norm = value.replace("\\", "/")
    while norm.startswith("./"):
        norm = norm[2:]
    return norm.lstrip("/")


def _matches_path_glob(rel_posix: str, pattern: str) -> bool:
    norm_pattern = _normalize_rel_posix(pattern)
    norm_path = _normalize_rel_posix(rel_posix)
    if not norm_path:
        return False

    regex = _glob_to_regex(norm_pattern)
    if regex.match(norm_path):
        return True

    # Directory-tree globs like ".ssh/**" also deny the directory entry ".ssh" itself.
    if norm_pattern.endswith("/**"):
        dir_pattern = norm_pattern[:-3]
        if dir_pattern and _glob_to_regex(dir_pattern).match(norm_path):
            return True

    # Bare filename/component patterns like "*.key", ".env", "*credentials*" apply
    # to every segment so nested secrets and secret directories are matched too.
    if "/" not in norm_pattern:
        return any(regex.match(segment) is not None for segment in norm_path.split("/"))
    return False


def _matches_subject_glob(subject: str, pattern: str) -> bool:
    return _glob_to_regex(pattern).match(subject) is not None


class PolicyDecision(BaseModel):
    """Structured result of evaluating an exclusion policy rule."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    allowed: bool
    channel: PolicyChannel
    kind: SubjectKind
    reason: str
    matched_rule: str | None = None


class ChannelRules(BaseModel):
    """Independent allow/deny rule set for a single ``PolicyChannel``."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    allow_paths: tuple[str, ...] = ()
    deny_paths: tuple[str, ...] = ()
    allow_topics: tuple[str, ...] = ()
    deny_topics: tuple[str, ...] = ()
    allow_parameters: tuple[str, ...] = ()
    deny_parameters: tuple[str, ...] = ()
    allow_log_streams: tuple[str, ...] = ()
    deny_log_streams: tuple[str, ...] = ()
    allow_derived: tuple[str, ...] = ()
    deny_derived: tuple[str, ...] = ()


def _default_channels() -> dict[PolicyChannel, ChannelRules]:
    defaults = ChannelRules(deny_paths=DEFAULT_DENY_PATH_GLOBS)
    return {channel: defaults for channel in ALL_CHANNELS}


def _resolve_workspace_candidate(workspace_root: Path, candidate: Path) -> tuple[str | None, str]:
    """Return ``(rel_posix_or_none, error_reason)`` for a symlink-checked path."""
    raw_str = os.fspath(candidate)
    if "\x00" in raw_str:
        return None, "invalid_path"

    real_root = Path(os.path.realpath(os.fspath(workspace_root)))
    joined = candidate if candidate.is_absolute() else workspace_root / candidate
    if "\x00" in os.fspath(joined):
        return None, "invalid_path"

    real_target = Path(os.path.realpath(os.fspath(joined)))
    try:
        rel_target = real_target.relative_to(real_root)
    except ValueError:
        return None, "path_outside_root"

    return rel_target.as_posix(), ""


def _candidate_link_rel(workspace_root: Path, candidate: Path) -> str | None:
    """Return the unresolved relative path inside ``workspace_root`` when available."""
    real_root = Path(os.path.realpath(os.fspath(workspace_root)))
    if not candidate.is_absolute():
        raw = os.path.normpath(os.fspath(candidate))
        if raw.startswith("..") or os.path.isabs(raw):
            return None
        return _normalize_rel_posix(raw)

    # For absolute paths, compare parent resolved against root so symlinked root
    # aliases still produce the correct workspace-relative link path.
    parent_real = Path(os.path.realpath(os.fspath(candidate.parent)))
    try:
        parent_rel = parent_real.relative_to(real_root)
    except ValueError:
        return None
    name = candidate.name
    if not name or name in {".", ".."}:
        return parent_rel.as_posix()
    joined = parent_rel / name if parent_rel.as_posix() != "." else Path(name)
    return joined.as_posix()


class ExclusionPolicy(BaseModel):
    """Per-channel exclusion policies where deny always takes precedence over allow."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    channels: dict[PolicyChannel, ChannelRules] = Field(default_factory=_default_channels)

    @classmethod
    def with_defaults(cls, **overrides: ChannelRules) -> ExclusionPolicy:
        """Create a policy with conservative defaults merged with per-channel overrides."""
        channels = _default_channels()
        channel_key: dict[str, PolicyChannel] = {ch: ch for ch in ALL_CHANNELS}
        for name, rules in overrides.items():
            if name not in channel_key:
                raise ValueError(f"Unknown policy channel: {name!r}")
            merged_deny = tuple(dict.fromkeys((*DEFAULT_DENY_PATH_GLOBS, *rules.deny_paths)))
            channels[channel_key[name]] = rules.model_copy(update={"deny_paths": merged_deny})
        return cls(channels=channels)

    def rules_for(self, channel: PolicyChannel) -> ChannelRules:
        """Return rules for ``channel`` (defaults to conservative deny set if absent)."""
        if channel in self.channels:
            return self.channels[channel]
        return ChannelRules(deny_paths=DEFAULT_DENY_PATH_GLOBS)

    def _evaluate_path_strings(
        self,
        channel: PolicyChannel,
        rel_candidates: Sequence[str],
    ) -> PolicyDecision:
        rules = self.rules_for(channel)
        # Deny ALWAYS wins over allow across both unresolved link and canonical target.
        for rel in rel_candidates:
            for pattern in rules.deny_paths:
                if _matches_path_glob(rel, pattern):
                    return PolicyDecision(
                        allowed=False,
                        channel=channel,
                        kind="path",
                        reason="denied_by_rule",
                        matched_rule=pattern,
                    )

        if rules.allow_paths:
            # Every candidate (canonical target) must be explicitly allowed; require
            # the canonical (first) candidate to match at least one allow pattern.
            canonical = rel_candidates[0]
            for pattern in rules.allow_paths:
                if _matches_path_glob(canonical, pattern):
                    return PolicyDecision(
                        allowed=True,
                        channel=channel,
                        kind="path",
                        reason="allowed_by_rule",
                        matched_rule=pattern,
                    )
            return PolicyDecision(
                allowed=False,
                channel=channel,
                kind="path",
                reason="not_in_allowlist",
            )

        return PolicyDecision(
            allowed=True,
            channel=channel,
            kind="path",
            reason="allowed",
        )

    def check_path(
        self,
        channel: PolicyChannel,
        workspace_root: Path,
        candidate_path: Path | str,
    ) -> PolicyDecision:
        """Evaluate ``candidate_path`` relative to ``workspace_root`` on ``channel``.

        Resolves symlinks and rejects any path escaping ``workspace_root``.
        Checks both the canonical target path and the link path (if inside root).
        """
        candidate = Path(candidate_path)
        rel_target, error = _resolve_workspace_candidate(workspace_root, candidate)
        if rel_target is None:
            return PolicyDecision(
                allowed=False,
                channel=channel,
                kind="path",
                reason=error,
            )

        candidates = [rel_target]
        link_rel = _candidate_link_rel(workspace_root, candidate)
        if link_rel and link_rel != rel_target:
            candidates.append(link_rel)

        return self._evaluate_path_strings(channel, candidates)

    def check_repository_path(
        self,
        channel: PolicyChannel,
        workspace_root: Path,
        repository_path: str,
    ) -> PolicyDecision:
        """Evaluate a path as Git recorded it, possibly in an older commit.

        A link in today's working tree says nothing about what the path held in a commit, so
        the recorded path must be allowed as written. The ``check_path`` rules apply as well.
        """
        recorded = posixpath.normpath(_normalize_rel_posix(repository_path))
        decision = self._evaluate_path_strings(channel, [recorded])
        if not decision.allowed:
            return decision
        return self.check_path(channel, workspace_root, workspace_root / repository_path)

    def _check_named_subject(
        self,
        channel: PolicyChannel,
        kind: SubjectKind,
        subject: str,
        allow_rules: tuple[str, ...],
        deny_rules: tuple[str, ...],
    ) -> PolicyDecision:
        if "\x00" in subject:
            return PolicyDecision(
                allowed=False,
                channel=channel,
                kind=kind,
                reason="invalid_subject",
            )

        for pattern in deny_rules:
            if _matches_subject_glob(subject, pattern):
                return PolicyDecision(
                    allowed=False,
                    channel=channel,
                    kind=kind,
                    reason="denied_by_rule",
                    matched_rule=pattern,
                )

        if allow_rules:
            for pattern in allow_rules:
                if _matches_subject_glob(subject, pattern):
                    return PolicyDecision(
                        allowed=True,
                        channel=channel,
                        kind=kind,
                        reason="allowed_by_rule",
                        matched_rule=pattern,
                    )
            return PolicyDecision(
                allowed=False,
                channel=channel,
                kind=kind,
                reason="not_in_allowlist",
            )

        return PolicyDecision(
            allowed=True,
            channel=channel,
            kind=kind,
            reason="allowed",
        )

    def check_topic(self, channel: PolicyChannel, topic_name: str) -> PolicyDecision:
        rules = self.rules_for(channel)
        return self._check_named_subject(
            channel, "topic", topic_name, rules.allow_topics, rules.deny_topics
        )

    def check_parameter(self, channel: PolicyChannel, parameter_name: str) -> PolicyDecision:
        rules = self.rules_for(channel)
        return self._check_named_subject(
            channel, "parameter", parameter_name, rules.allow_parameters, rules.deny_parameters
        )

    def check_log_stream(self, channel: PolicyChannel, log_stream: str) -> PolicyDecision:
        rules = self.rules_for(channel)
        return self._check_named_subject(
            channel, "log_stream", log_stream, rules.allow_log_streams, rules.deny_log_streams
        )

    def check_derived(
        self,
        channel: PolicyChannel,
        subject: str,
        *,
        workspace_root: Path | None = None,
        source_paths: Sequence[Path | str] = (),
        source_topics: Sequence[str] = (),
        source_parameters: Sequence[str] = (),
        source_log_streams: Sequence[str] = (),
    ) -> PolicyDecision:
        """Evaluate derived metadata and all referenced source items on ``channel``."""
        rules = self.rules_for(channel)
        # Check deny rules across derived, path, topic, parameter, and log-stream rules
        # so derived summaries referencing a sensitive subject are blocked immediately.
        decision = self._check_named_subject(
            channel, "derived_metadata", subject, rules.allow_derived, rules.deny_derived
        )
        if not decision.allowed:
            return decision

        for pattern in rules.deny_paths:
            if _matches_path_glob(subject, pattern):
                return PolicyDecision(
                    allowed=False,
                    channel=channel,
                    kind="derived_metadata",
                    reason="denied_by_rule",
                    matched_rule=pattern,
                )

        for pattern in rules.deny_topics:
            if _matches_subject_glob(subject, pattern):
                return PolicyDecision(
                    allowed=False,
                    channel=channel,
                    kind="derived_metadata",
                    reason="denied_by_rule",
                    matched_rule=pattern,
                )

        for pattern in rules.deny_parameters:
            if _matches_subject_glob(subject, pattern):
                return PolicyDecision(
                    allowed=False,
                    channel=channel,
                    kind="derived_metadata",
                    reason="denied_by_rule",
                    matched_rule=pattern,
                )

        for pattern in rules.deny_log_streams:
            if _matches_subject_glob(subject, pattern):
                return PolicyDecision(
                    allowed=False,
                    channel=channel,
                    kind="derived_metadata",
                    reason="denied_by_rule",
                    matched_rule=pattern,
                )

        for source_path in source_paths:
            if workspace_root is not None:
                path_dec = self.check_path(channel, workspace_root, source_path)
            else:
                path_dec = self._evaluate_path_strings(
                    channel, [_normalize_rel_posix(os.fspath(source_path))]
                )
            if not path_dec.allowed:
                return PolicyDecision(
                    allowed=False,
                    channel=channel,
                    kind="derived_metadata",
                    reason=f"source_excluded:{path_dec.reason}",
                    matched_rule=path_dec.matched_rule,
                )

        for topic in source_topics:
            t_dec = self.check_topic(channel, topic)
            if not t_dec.allowed:
                return PolicyDecision(
                    allowed=False,
                    channel=channel,
                    kind="derived_metadata",
                    reason=f"source_excluded:{t_dec.reason}",
                    matched_rule=t_dec.matched_rule,
                )

        for param in source_parameters:
            p_dec = self.check_parameter(channel, param)
            if not p_dec.allowed:
                return PolicyDecision(
                    allowed=False,
                    channel=channel,
                    kind="derived_metadata",
                    reason=f"source_excluded:{p_dec.reason}",
                    matched_rule=p_dec.matched_rule,
                )

        for stream in source_log_streams:
            l_dec = self.check_log_stream(channel, stream)
            if not l_dec.allowed:
                return PolicyDecision(
                    allowed=False,
                    channel=channel,
                    kind="derived_metadata",
                    reason=f"source_excluded:{l_dec.reason}",
                    matched_rule=l_dec.matched_rule,
                )

        return decision

    def redact_derived_item(
        self,
        channel: PolicyChannel,
        subject: str,
        content: str,
        *,
        kind: SubjectKind = "derived_metadata",
        workspace_root: Path | None = None,
        source_paths: Sequence[Path | str] = (),
        source_topics: Sequence[str] = (),
        source_parameters: Sequence[str] = (),
        source_log_streams: Sequence[str] = (),
    ) -> str:
        """Return ``content`` if allowed, else a placeholder with zero secret leakage."""
        if kind == "path":
            if workspace_root is not None:
                decision = self.check_path(channel, workspace_root, subject)
            else:
                decision = self._evaluate_path_strings(channel, [_normalize_rel_posix(subject)])
        elif kind == "topic":
            decision = self.check_topic(channel, subject)
        elif kind == "parameter":
            decision = self.check_parameter(channel, subject)
        elif kind == "log_stream":
            decision = self.check_log_stream(channel, subject)
        else:
            decision = self.check_derived(
                channel,
                subject,
                workspace_root=workspace_root,
                source_paths=source_paths,
                source_topics=source_topics,
                source_parameters=source_parameters,
                source_log_streams=source_log_streams,
            )

        if not decision.allowed:
            return f"[excluded by policy: {channel}]"
        return content
