"""Sole hardened read-only Git entry point for untrusted repositories.

Implements design §5.1.1 and decision D59:
- Strict allowlist of read-only subcommands.
- Validation rejecting config, path, pager, external-diff, filter, and file-output flags.
- Hardened ``-c`` overrides prepended before every subcommand, including dynamic
  neutralization of repository-defined ``filter.*``, ``diff.*``, ``credential.*``,
  ``gpg.*``, ``tar.*``, and ``remote.*`` sections parsed without executing Git.
- Minimal freshly built environment (no inherited Git config, credential, or loader vars).
- Raw blob reads via ``git cat-file --batch`` so clean/smudge filters and textconv never run.
- Workspace exclusion callbacks enforced on paths, blob reads, status, tree listings, and diffs.
"""

from __future__ import annotations

import os
import posixpath
import re
import shutil
import subprocess
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

ALLOWED_SUBCOMMANDS: frozenset[str] = frozenset(
    {
        "rev-parse",
        "status",
        "log",
        "cat-file",
        "ls-tree",
        "diff",
        "show-ref",
        "for-each-ref",
        "symbolic-ref",
        "merge-base",
        "rev-list",
    }
)

_SAFE_SYSTEM_PATH = "/usr/local/bin:/usr/bin:/bin"
_SAFE_GIT_SEARCH_PATH = "/usr/local/bin:/usr/bin:/bin:/opt/homebrew/bin"
_MAX_CONFIG_BYTES = 1024 * 1024
_MAX_CONFIG_FILES = 16
_MAX_INCLUDE_DEPTH = 4

_BASE_CONFIG_OVERRIDES: tuple[tuple[str, str], ...] = (
    ("core.hooksPath", "/dev/null"),
    ("core.fsmonitor", "false"),
    ("core.sshCommand", "false"),
    ("core.pager", "cat"),
    ("core.askPass", ""),
    ("core.editor", "false"),
    ("core.gitProxy", ""),
    ("core.alternateRefsCommand", "false"),
    ("core.attributesFile", "/dev/null"),
    ("core.excludesFile", "/dev/null"),
    ("core.autocrlf", "false"),
    ("core.untrackedCache", "false"),
    ("core.useReplaceRefs", "false"),
    ("core.symlinks", "false"),
    ("core.quotepath", "false"),
    ("diff.external", ""),
    ("diff.textconv", ""),
    ("diff.mnemonicPrefix", "false"),
    ("diff.noprefix", "false"),
    ("credential.helper", ""),
    ("protocol.allow", "never"),
    ("filter.evil.clean", ""),
    ("filter.evil.smudge", ""),
    ("filter.evil.process", ""),
    ("filter.evil.required", "false"),
    ("gc.auto", "0"),
    ("maintenance.auto", "false"),
    ("gpg.program", "false"),
    ("gpg.ssh.program", "false"),
    ("gpg.x509.program", "false"),
    ("color.ui", "never"),
    ("color.diff", "never"),
    ("color.status", "never"),
    ("log.showSignature", "false"),
    ("log.follow", "false"),
)

_FORBIDDEN_EXACT_FLAGS: frozenset[str] = frozenset(
    {
        "-c",
        "-O",
        "-S",
        "--config-env",
        "--git-dir",
        "--work-tree",
        "--namespace",
        "--super-prefix",
        "--exec-path",
        "--upload-pack",
        "--receive-pack",
        "--ext-diff",
        "--textconv",
        "--output",
        "--order-file",
        "--pager",
        "--open-files-in-pager",
        "--recurse-submodules",
        "--submodule",
        "--paginate",
        "--no-index",
        "--attr-source",
        "--show-signature",
        "--gpg-sign",
        "--filter",
        "--filters",
        "--batch-command",
    }
)

_FORBIDDEN_FLAG_PREFIXES: tuple[str, ...] = (
    "--config-env=",
    "--git-dir=",
    "--work-tree=",
    "--namespace=",
    "--super-prefix=",
    "--exec-path=",
    "--upload-pack=",
    "--receive-pack=",
    "--output=",
    "--order-file=",
    "--pager=",
    "--open-files-in-pager=",
    "--recurse-submodules=",
    "--submodule=",
    "--attr-source=",
    "--gpg-sign=",
    "--filter=",
)

_FORBIDDEN_SUBCOMMAND_FLAGS: dict[str, frozenset[str]] = {
    "cat-file": frozenset({"-p", "--textconv", "--filters", "--batch-command"}),
    "diff": frozenset({"--ext-diff", "--textconv", "--no-index", "--output", "--order-file"}),
    "log": frozenset({"-p", "--patch", "--ext-diff", "--textconv", "--show-signature"}),
}

_SECTION_RE = re.compile(r'^\s*\[\s*([A-Za-z][A-Za-z0-9-]*)(?:\s+"((?:\\.|[^"\\])*)")?\s*\](.*)$')
_KV_RE = re.compile(r"^\s*([A-Za-z][A-Za-z0-9-]*)\s*=\s*(.*)$")
_DIFF_HEADER_UNQUOTED_RE = re.compile(r"^diff --git a/(.+?) b/(.+)$")
_DIFF_HEADER_PREFIX = "diff --git "
_OCTAL_ESCAPE_RE = re.compile(r"\\([0-7]{3})")
_INDEX_STAGE_RE = re.compile(r"^[0-3]:(.+)$")
_HEX_OID_RE = re.compile(r"^[0-9a-fA-F]{40}(?:[0-9a-fA-F]{24})?$")
_DIFF_METADATA_PREFIXES: tuple[str, ...] = (
    "--- ",
    "+++ ",
    "rename from ",
    "rename to ",
    "copy from ",
    "copy to ",
)
_DANGEROUS_SECTIONS: frozenset[str] = frozenset(
    {"filter", "diff", "credential", "gpg", "tar", "remote"}
)
_REDACTED_SECTION = "diff --git [excluded]\n[redacted: path excluded by workspace policy]\n"
_REDACTED_UNPARSEABLE = "diff --git [excluded]\n[redacted: unparseable diff header]\n"


class SafeGitError(Exception):
    """Base exception for hardened read-only Git operations."""


class UnsafeGitCommandError(SafeGitError):
    """Raised when a Git command, argument, or repository configuration is rejected."""


class ExcludedPathError(SafeGitError):
    """Raised when an operation targets a path excluded by workspace policy."""


class GitExecutionError(SafeGitError):
    """Raised when a validated Git subprocess fails or emits malformed output."""


@dataclass(frozen=True)
class StatusEntry:
    """Single parsed entry from ``git status --porcelain=v1 -z -uall``."""

    code: str
    path: str
    orig_path: str | None = None


@dataclass(frozen=True)
class TreeEntry:
    """Single parsed entry from ``git ls-tree -r -z``."""

    mode: str
    object_type: str
    sha: str
    path: str


@dataclass(frozen=True)
class CommitInfo:
    """Single parsed commit summary from ``git log``."""

    sha: str
    parents: tuple[str, ...]
    author_name: str
    author_email: str
    author_date: str
    subject: str


@dataclass(frozen=True)
class _DiscoveredConfig:
    """Dynamic repository config names requiring explicit CLI neutralization."""

    filters: frozenset[str]
    diff_drivers: frozenset[str]
    credential_scopes: frozenset[str]
    gpg_formats: frozenset[str]
    tar_formats: frozenset[str]
    remotes: frozenset[str]


def build_sanitized_env(repo_parent: Path | None = None) -> dict[str, str]:
    """Build a fresh, minimal environment for hardened Git execution."""
    env = {
        "PATH": _SAFE_SYSTEM_PATH,
        "HOME": "/nonexistent",
        "XDG_CONFIG_HOME": "/nonexistent",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": "/dev/null",
        "GIT_ATTR_NOSYSTEM": "1",
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_ALLOW_PROTOCOL": "",
        "GIT_EXTERNAL_DIFF": "",
        "GIT_PAGER": "cat",
        "GIT_SSH": "false",
        "GIT_SSH_COMMAND": "false",
        "GIT_ASKPASS": "",
        "GIT_OPTIONAL_LOCKS": "0",
        "GIT_NO_REPLACE_OBJECTS": "1",
        "LC_ALL": "C",
    }
    if repo_parent is not None:
        env["GIT_CEILING_DIRECTORIES"] = str(repo_parent)
    return env


def _resolve_git_executable() -> str:
    """Resolve the absolute path to Git using trusted system directories only."""
    git_path = shutil.which("git", path=_SAFE_GIT_SEARCH_PATH)
    if git_path is None:
        raise GitExecutionError("git executable not found in trusted system directories")
    resolved = os.path.realpath(git_path)
    if not os.path.isabs(resolved) or not os.access(resolved, os.X_OK):
        raise GitExecutionError("resolved git executable is invalid")
    return resolved


def _is_within(path: Path, root: Path) -> bool:
    """Return True if resolved ``path`` equals or is contained inside ``root``."""
    try:
        path.relative_to(root)
    except ValueError:
        return False
    return True


def _unescape_config_subsection(raw: str) -> str:
    """Unescape ``\\\"`` and ``\\\\`` sequences in a Git config subsection name."""
    out: list[str] = []
    idx = 0
    while idx < len(raw):
        ch = raw[idx]
        if ch == "\\" and idx + 1 < len(raw):
            out.append(raw[idx + 1])
            idx += 2
        else:
            out.append(ch)
            idx += 1
    return "".join(out)


def _strip_inline_comment(value: str) -> str:
    """Strip an unquoted trailing ``#`` or ``;`` comment and surrounding whitespace."""
    in_quotes = False
    escaped = False
    out: list[str] = []
    for ch in value:
        if escaped:
            out.append(ch)
            escaped = False
            continue
        if ch == "\\":
            out.append(ch)
            escaped = True
            continue
        if ch == '"':
            in_quotes = not in_quotes
            out.append(ch)
            continue
        if not in_quotes and ch in ("#", ";"):
            break
        out.append(ch)
    result = "".join(out).strip()
    if len(result) >= 2 and result[0] == '"' and result[-1] == '"':
        return _unescape_config_subsection(result[1:-1])
    return result


def _validate_subsection_name(section: str, subsection: str) -> None:
    """Reject subsection names that cannot be safely overridden with ``-c``."""
    if any(ch in subsection for ch in ("=", "\x00", "\n", "\r")):
        raise UnsafeGitCommandError(f"unsupported characters in [{section}] config subsection name")


def _discover_repo_config(repo_root: Path, git_dir: Path) -> _DiscoveredConfig:
    """Inspect repository Git config without executing Git to collect active sections."""
    filters: set[str] = set()
    diff_drivers: set[str] = set()
    credential_scopes: set[str] = set()
    gpg_formats: set[str] = set()
    tar_formats: set[str] = set()
    remotes: set[str] = set()

    visited: set[Path] = set()
    queue: list[tuple[Path, int]] = []
    for candidate in (git_dir / "config", git_dir / "config.worktree"):
        if candidate.exists() or candidate.is_symlink():
            queue.append((candidate, 0))

    while queue:
        cfg_path, depth = queue.pop(0)
        if depth > _MAX_INCLUDE_DEPTH:
            raise UnsafeGitCommandError("Git config include nesting limit exceeded")
        if cfg_path.is_symlink():
            raise UnsafeGitCommandError("symlinked Git config file is rejected")
        resolved = Path(os.path.realpath(cfg_path))
        if not _is_within(resolved, repo_root):
            raise UnsafeGitCommandError("Git config file escapes repository root")
        if resolved in visited:
            continue
        if not resolved.is_file():
            continue
        visited.add(resolved)
        if len(visited) > _MAX_CONFIG_FILES:
            raise UnsafeGitCommandError("too many included Git config files")
        if resolved.stat().st_size > _MAX_CONFIG_BYTES:
            raise UnsafeGitCommandError("Git config file exceeds maximum allowed size")

        text = resolved.read_bytes().decode("utf-8", errors="surrogateescape")
        current_section = ""
        current_subsection: str | None = None

        for raw_line in text.splitlines():
            stripped = raw_line.strip()
            if not stripped or stripped[0] in ("#", ";"):
                continue

            sec_match = _SECTION_RE.match(raw_line)
            if sec_match is not None:
                current_section = sec_match.group(1).lower()
                raw_sub = sec_match.group(2)
                current_subsection = (
                    _unescape_config_subsection(raw_sub) if raw_sub is not None else None
                )
                trailing = sec_match.group(3).strip()
                if current_section in _DANGEROUS_SECTIONS and current_subsection is not None:
                    _validate_subsection_name(current_section, current_subsection)
                    _record_section(
                        current_section,
                        current_subsection,
                        filters,
                        diff_drivers,
                        credential_scopes,
                        gpg_formats,
                        tar_formats,
                        remotes,
                    )
                if trailing and trailing[0] not in ("#", ";"):
                    _handle_kv_line(
                        trailing,
                        current_section,
                        resolved.parent,
                        repo_root,
                        depth,
                        queue,
                    )
                continue

            _handle_kv_line(
                raw_line,
                current_section,
                resolved.parent,
                repo_root,
                depth,
                queue,
            )

    return _DiscoveredConfig(
        filters=frozenset(filters),
        diff_drivers=frozenset(diff_drivers),
        credential_scopes=frozenset(credential_scopes),
        gpg_formats=frozenset(gpg_formats),
        tar_formats=frozenset(tar_formats),
        remotes=frozenset(remotes),
    )


def _record_section(
    section: str,
    subsection: str,
    filters: set[str],
    diff_drivers: set[str],
    credential_scopes: set[str],
    gpg_formats: set[str],
    tar_formats: set[str],
    remotes: set[str],
) -> None:
    if section == "filter":
        filters.add(subsection)
    elif section == "diff":
        diff_drivers.add(subsection)
    elif section == "credential":
        credential_scopes.add(subsection)
    elif section == "gpg":
        gpg_formats.add(subsection)
    elif section == "tar":
        tar_formats.add(subsection)
    elif section == "remote":
        remotes.add(subsection)


def _handle_kv_line(
    line: str,
    section: str,
    config_dir: Path,
    repo_root: Path,
    depth: int,
    queue: list[tuple[Path, int]],
) -> None:
    kv_match = _KV_RE.match(line)
    if kv_match is None:
        return
    key = kv_match.group(1).lower()
    value = _strip_inline_comment(kv_match.group(2))

    if section in ("include", "includeif") and key == "path":
        if not value or value.startswith("~"):
            raise UnsafeGitCommandError("unsafe include.path in repository Git config")
        include_path = Path(value) if os.path.isabs(value) else (config_dir / value)
        if include_path.is_symlink():
            raise UnsafeGitCommandError("symlinked include.path in repository Git config")
        resolved_include = Path(os.path.realpath(include_path))
        if not _is_within(resolved_include, repo_root):
            raise UnsafeGitCommandError("include.path escapes repository root")
        queue.append((include_path, depth + 1))
    elif section == "core" and key == "worktree":
        if not value:
            raise UnsafeGitCommandError("empty core.worktree in repository Git config")
        worktree_path = Path(value) if os.path.isabs(value) else (config_dir / value)
        resolved_wt = Path(os.path.realpath(worktree_path))
        if not _is_within(resolved_wt, repo_root):
            raise UnsafeGitCommandError("core.worktree escapes repository root")


def _resolve_git_dir(repo_root: Path) -> Path:
    """Resolve and validate the repository's ``.git`` directory inside ``repo_root``."""
    dot_git = repo_root / ".git"
    if dot_git.is_symlink():
        raise UnsafeGitCommandError(".git symlink is not permitted for untrusted repositories")
    if dot_git.is_dir():
        resolved = Path(os.path.realpath(dot_git))
        if not _is_within(resolved, repo_root):
            raise UnsafeGitCommandError(".git directory escapes repository root")
        return resolved
    if dot_git.is_file():
        if dot_git.stat().st_size > 4096:
            raise UnsafeGitCommandError(".git gitdir file exceeds maximum size")
        content = dot_git.read_text(encoding="utf-8", errors="strict").strip()
        if not content.startswith("gitdir:"):
            raise UnsafeGitCommandError("malformed .git file")
        raw_target = content[len("gitdir:") :].strip()
        if not raw_target or "\x00" in raw_target:
            raise UnsafeGitCommandError("invalid gitdir target in .git file")
        target = Path(raw_target) if os.path.isabs(raw_target) else (repo_root / raw_target)
        resolved = Path(os.path.realpath(target))
        if not _is_within(resolved, repo_root) or not resolved.is_dir():
            raise UnsafeGitCommandError(".git gitdir target escapes repository root")
        return resolved
    raise UnsafeGitCommandError("repository does not contain a valid .git directory")


def _build_hardened_config_args(config: _DiscoveredConfig) -> list[str]:
    """Build prepended ``-c key=value`` flags neutralizing config-driven code execution."""
    overrides: list[tuple[str, str]] = list(_BASE_CONFIG_OVERRIDES)

    for subcmd in sorted(ALLOWED_SUBCOMMANDS):
        overrides.append((f"pager.{subcmd}", "false"))

    for name in sorted(config.filters):
        overrides.append((f"filter.{name}.clean", ""))
        overrides.append((f"filter.{name}.smudge", ""))
        overrides.append((f"filter.{name}.process", ""))
        overrides.append((f"filter.{name}.required", "false"))

    for name in sorted(config.diff_drivers):
        overrides.append((f"diff.{name}.textconv", ""))
        overrides.append((f"diff.{name}.command", ""))
        overrides.append((f"diff.{name}.cachetextconv", "false"))

    for scope in sorted(config.credential_scopes):
        overrides.append((f"credential.{scope}.helper", ""))

    for fmt in sorted(config.gpg_formats):
        overrides.append((f"gpg.{fmt}.program", "false"))

    for fmt in sorted(config.tar_formats):
        overrides.append((f"tar.{fmt}.command", "false"))

    for remote in sorted(config.remotes):
        overrides.append((f"remote.{remote}.uploadpack", "false"))
        overrides.append((f"remote.{remote}.receivepack", "false"))

    args: list[str] = []
    for key, value in overrides:
        args.extend(["-c", f"{key}={value}"])
    return args


def _validate_args(subcommand: str, args: Sequence[str]) -> list[str]:
    """Validate subcommand and caller-supplied arguments against injection flags."""
    if subcommand not in ALLOWED_SUBCOMMANDS:
        raise UnsafeGitCommandError(f"disallowed Git subcommand: {subcommand!r}")

    sub_forbidden = _FORBIDDEN_SUBCOMMAND_FLAGS.get(subcommand, frozenset())
    validated: list[str] = []
    after_double_dash = False

    for arg in args:
        if "\x00" in arg:
            raise UnsafeGitCommandError("NUL byte rejected in Git argument")
        if after_double_dash:
            validated.append(arg)
            continue
        if arg == "--":
            after_double_dash = True
            validated.append(arg)
            continue
        if arg in _FORBIDDEN_EXACT_FLAGS or arg in sub_forbidden:
            raise UnsafeGitCommandError(f"disallowed Git flag: {arg!r}")
        if any(arg.startswith(prefix) for prefix in _FORBIDDEN_FLAG_PREFIXES):
            raise UnsafeGitCommandError(f"disallowed Git flag: {arg!r}")
        if arg.startswith("-c") and not arg.startswith("--"):
            raise UnsafeGitCommandError("disallowed inline -c config override")
        if arg.startswith("-O") and not arg.startswith("--"):
            raise UnsafeGitCommandError("disallowed -O order-file flag")
        if subcommand == "cat-file" and arg.startswith("-p") and not arg.startswith("--"):
            raise UnsafeGitCommandError("disallowed cat-file pretty-print flag")
        if subcommand == "log" and arg.startswith("-p") and not arg.startswith("--"):
            raise UnsafeGitCommandError("disallowed log patch flag")
        validated.append(arg)

    if subcommand == "diff":
        return ["--no-ext-diff", "--no-textconv", "--no-color", "--no-renames", *validated]
    return validated


def _validate_ref(ref: str) -> str:
    """Reject empty, NUL-containing, newline-containing, or option-looking refs."""
    if not ref or "\x00" in ref or "\n" in ref or "\r" in ref:
        raise UnsafeGitCommandError("invalid Git revision specifier")
    if ref.startswith("-"):
        raise UnsafeGitCommandError("option-looking Git revision specifier rejected")
    return ref


def _normalize_repo_path(path: str) -> str:
    """Normalize a repository-relative POSIX path and reject traversal escapes."""
    if "\x00" in path or "\n" in path or "\r" in path:
        raise UnsafeGitCommandError("control character rejected in repository path")
    replaced = path.replace("\\", "/")
    while replaced.startswith("./"):
        replaced = replaced[2:]
    normalized = posixpath.normpath(replaced)
    if normalized == "..":
        raise UnsafeGitCommandError("path traversal rejected")
    if normalized.startswith("../"):
        raise UnsafeGitCommandError("path traversal rejected")
    return normalized.lstrip("/")


def _unquote_c_path(raw: str) -> str | None:
    """Decode a Git C-quoted path token, returning None if malformed."""
    if len(raw) < 2 or raw[0] != '"' or raw[-1] != '"':
        return None
    inner = raw[1:-1]
    out = bytearray()
    idx = 0
    while idx < len(inner):
        ch = inner[idx]
        if ch != "\\":
            out.extend(ch.encode("utf-8"))
            idx += 1
            continue
        if idx + 1 >= len(inner):
            return None
        nxt = inner[idx + 1]
        oct_match = _OCTAL_ESCAPE_RE.match(inner, idx)
        if oct_match is not None:
            out.append(int(oct_match.group(1), 8))
            idx += 4
            continue
        simple = {
            "a": b"\a",
            "b": b"\b",
            "f": b"\f",
            "n": b"\n",
            "r": b"\r",
            "t": b"\t",
            "v": b"\v",
            "\\": b"\\",
            '"': b'"',
        }.get(nxt)
        if simple is None:
            return None
        out.extend(simple)
        idx += 2
    return out.decode("utf-8", errors="surrogateescape")


def _parse_two_quoted_paths(rest: str) -> tuple[str, str] | None:
    """Parse ``\"a/...\" \"b/...\"`` or mixed tokens after ``diff --git ``."""
    tokens: list[str] = []
    idx = 0
    n = len(rest)
    while idx < n and len(tokens) < 2:
        if rest[idx] == '"':
            end = idx + 1
            escaped = False
            while end < n:
                ch = rest[end]
                if escaped:
                    escaped = False
                elif ch == "\\":
                    escaped = True
                elif ch == '"':
                    break
                end += 1
            if end >= n or rest[end] != '"':
                return None
            decoded = _unquote_c_path(rest[idx : end + 1])
            if decoded is None:
                return None
            tokens.append(decoded)
            idx = end + 1
        else:
            space = rest.find(" ", idx)
            if space == -1:
                tokens.append(rest[idx:])
                idx = n
            else:
                tokens.append(rest[idx:space])
                idx = space
        while idx < n and rest[idx] == " ":
            idx += 1
    if len(tokens) != 2 or idx != n:
        return None
    left, right = tokens
    if not left.startswith("a/") or not right.startswith("b/"):
        return None
    return (left[2:], right[2:])


def _extract_diff_section_paths(section: str) -> list[str] | None:
    """Extract all referenced repository paths from a single unified diff section."""
    lines = section.splitlines()
    if not lines or not lines[0].startswith(_DIFF_HEADER_PREFIX):
        return None
    header = lines[0]
    paths: list[str] = []

    if '"' in header:
        parsed = _parse_two_quoted_paths(header[len(_DIFF_HEADER_PREFIX) :])
        if parsed is None:
            return None
        paths.extend(parsed)
    else:
        match = _DIFF_HEADER_UNQUOTED_RE.match(header)
        if match is None:
            return None
        paths.extend([match.group(1), match.group(2)])

    for line in lines[1:]:
        if line.startswith("@@ "):
            break
        for prefix in _DIFF_METADATA_PREFIXES:
            if line.startswith(prefix):
                candidate = line[len(prefix) :]
                if candidate == "/dev/null":
                    continue
                if candidate.startswith('"'):
                    decoded = _unquote_c_path(candidate)
                    if decoded is None:
                        return None
                    candidate = decoded
                if prefix in ("--- ", "+++ ") and (
                    candidate.startswith("a/") or candidate.startswith("b/")
                ):
                    candidate = candidate[2:]
                paths.append(candidate)
                break
    return paths


def _redact_diff(diff_text: str, is_excluded: Callable[[str], bool]) -> str:
    """Redact diff sections touching excluded paths or having unparseable headers."""
    if not diff_text:
        return ""
    if not diff_text.startswith(_DIFF_HEADER_PREFIX):
        return _REDACTED_UNPARSEABLE

    parts = diff_text.split(f"\n{_DIFF_HEADER_PREFIX}")
    redacted_parts: list[str] = []

    for idx, part in enumerate(parts):
        section = part if idx == 0 else f"{_DIFF_HEADER_PREFIX}{part}"
        if not section.endswith("\n"):
            section += "\n"
        paths = _extract_diff_section_paths(section)
        if paths is None:
            redacted_parts.append(_REDACTED_UNPARSEABLE)
            continue
        excluded = False
        for raw_path in paths:
            norm = _normalize_repo_path(raw_path)
            if is_excluded(raw_path) or is_excluded(norm):
                excluded = True
                break
        redacted_parts.append(_REDACTED_SECTION if excluded else section)

    return "".join(redacted_parts)


def _extract_object_spec_path(object_spec: str) -> str | None:
    """Return the path portion of ``<rev>:<path>`` or ``:<stage>:<path>``, else None."""
    if ":" not in object_spec:
        return None
    if object_spec.startswith(":"):
        tail = object_spec[1:]
        stage_match = _INDEX_STAGE_RE.match(tail)
        return stage_match.group(1) if stage_match is not None else tail
    _, path_part = object_spec.split(":", 1)
    return path_part


class HardenedGitReader:
    """Read-only hardened Git wrapper for a single untrusted repository."""

    def __init__(
        self,
        repo_root: str | Path,
        is_excluded: Callable[[str], bool] | None = None,
        *,
        timeout_seconds: float = 30.0,
    ) -> None:
        if "\x00" in str(repo_root):
            raise UnsafeGitCommandError("NUL byte rejected in repository path")
        resolved = Path(os.path.realpath(repo_root))
        if not resolved.is_dir():
            raise UnsafeGitCommandError("repository root does not exist or is not a directory")
        self._repo_root = resolved
        self._git_dir = _resolve_git_dir(resolved)
        self._is_excluded = is_excluded
        self._timeout_seconds = timeout_seconds
        self._git_executable = _resolve_git_executable()
        # Validate eagerly (fail closed at construction); the denylist itself is rebuilt on
        # every run() so config added after construction is still neutralised (D59).
        self._config_args_for_run()
        self._env = build_sanitized_env(repo_parent=self._repo_root.parent)

    @property
    def repo_root(self) -> Path:
        """Return the canonicalized repository root directory."""
        return self._repo_root

    def _path_is_excluded(self, raw_path: str) -> bool:
        if self._is_excluded is None:
            return False
        normalized = _normalize_repo_path(raw_path)
        return bool(self._is_excluded(raw_path) or self._is_excluded(normalized))

    def _assert_path_allowed(self, raw_path: str) -> str:
        normalized = _normalize_repo_path(raw_path)
        if not normalized or normalized == ".":
            raise UnsafeGitCommandError("empty repository path rejected")
        if self._is_excluded is not None and (
            self._is_excluded(raw_path) or self._is_excluded(normalized)
        ):
            raise ExcludedPathError("requested path is excluded by workspace policy")
        return normalized

    def _assert_ref_allowed(self, ref: str) -> str:
        validated = _validate_ref(ref)
        spec_path = _extract_object_spec_path(validated)
        if spec_path is not None:
            self._assert_path_allowed(spec_path)
        return validated

    def _config_args_for_run(self) -> list[str]:
        """Re-discover repository config and build the hardened ``-c`` overrides."""
        self._git_dir = _resolve_git_dir(self._repo_root)
        discovered = _discover_repo_config(self._repo_root, self._git_dir)
        return _build_hardened_config_args(discovered)

    def run(
        self,
        subcommand: str,
        args: Sequence[str] = (),
        *,
        input_bytes: bytes | None = None,
    ) -> bytes:
        """Execute an allowlisted, hardened read-only Git subcommand."""
        validated_args = _validate_args(subcommand, args)
        argv = [
            self._git_executable,
            *self._config_args_for_run(),
            "--no-optional-locks",
            "--no-pager",
            subcommand,
            *validated_args,
        ]
        try:
            # noqa: S603 - argv[0] is a trusted absolute git path, shell=False,
            # subcommand/args are allowlisted and env is freshly built.
            completed = subprocess.run(  # noqa: S603
                argv,
                cwd=str(self._repo_root),
                env=self._env,
                input=input_bytes,
                stdin=None if input_bytes is not None else subprocess.DEVNULL,
                capture_output=True,
                shell=False,
                check=False,
                close_fds=True,
                timeout=self._timeout_seconds,
            )
        except subprocess.TimeoutExpired as exc:
            raise GitExecutionError(f"git {subcommand} timed out") from exc
        except OSError as exc:
            raise GitExecutionError(f"failed to execute git {subcommand}") from exc

        if completed.returncode != 0:
            raise GitExecutionError(f"git {subcommand} exited with status {completed.returncode}")
        return completed.stdout

    def rev_parse(self, ref: str = "HEAD") -> str:
        """Resolve a Git revision to its full object ID."""
        checked_ref = self._assert_ref_allowed(ref)
        raw = self.run("rev-parse", ["--verify", "--end-of-options", checked_ref])
        return raw.decode("utf-8", errors="strict").strip()

    def status_porcelain(self) -> list[StatusEntry]:
        """Return repository working-tree status, omitting excluded paths."""
        raw = self.run("status", ["--porcelain=v1", "-z", "-uall"])
        tokens = raw.split(b"\x00")
        entries: list[StatusEntry] = []
        idx = 0
        while idx < len(tokens):
            token = tokens[idx]
            idx += 1
            if not token:
                continue
            decoded = token.decode("utf-8", errors="surrogateescape")
            if len(decoded) < 4 or decoded[2] != " ":
                raise GitExecutionError("malformed git status porcelain record")
            code = decoded[:2]
            path = decoded[3:]
            orig_path: str | None = None
            if "R" in code or "C" in code:
                if idx >= len(tokens) or not tokens[idx]:
                    raise GitExecutionError("truncated rename/copy record in git status")
                orig_path = tokens[idx].decode("utf-8", errors="surrogateescape")
                idx += 1
            if self._path_is_excluded(path):
                continue
            if orig_path is not None and self._path_is_excluded(orig_path):
                continue
            entries.append(StatusEntry(code=code, path=path, orig_path=orig_path))
        return entries

    def log(self, max_count: int = 20, ref: str = "HEAD") -> list[CommitInfo]:
        """Return commit summaries up to ``max_count`` entries starting at ``ref``."""
        if isinstance(max_count, bool) or max_count < 1:
            raise UnsafeGitCommandError("max_count must be a positive integer")
        checked_ref = self._assert_ref_allowed(ref)
        fmt = "%H%x00%P%x00%an%x00%ae%x00%aI%x00%s%x1e"
        raw = self.run(
            "log",
            [
                "--no-decorate",
                f"--max-count={max_count}",
                f"--format={fmt}",
                checked_ref,
                "--",
            ],
        )
        commits: list[CommitInfo] = []
        for record in raw.split(b"\x1e"):
            cleaned = record.lstrip(b"\n")
            if not cleaned:
                continue
            fields = cleaned.split(b"\x00")
            if len(fields) != 6:
                raise GitExecutionError("malformed git log record")
            sha, parents_raw, author_name, author_email, author_date, subject = (
                f.decode("utf-8", errors="surrogateescape") for f in fields
            )
            parents = tuple(p for p in parents_raw.split(" ") if p)
            commits.append(
                CommitInfo(
                    sha=sha,
                    parents=parents,
                    author_name=author_name,
                    author_email=author_email,
                    author_date=author_date,
                    subject=subject,
                )
            )
        return commits

    def _raw_list_tree(self, ref: str) -> list[TreeEntry]:
        checked_ref = _validate_ref(ref)
        raw = self.run("ls-tree", ["-r", "-z", checked_ref, "--"])
        entries: list[TreeEntry] = []
        for record in raw.split(b"\x00"):
            if not record:
                continue
            meta_bytes, sep, path_bytes = record.partition(b"\t")
            if not sep:
                raise GitExecutionError("malformed git ls-tree record")
            meta = meta_bytes.decode("utf-8", errors="strict").split(" ")
            if len(meta) != 3:
                raise GitExecutionError("malformed git ls-tree metadata")
            path = path_bytes.decode("utf-8", errors="surrogateescape")
            entries.append(TreeEntry(mode=meta[0], object_type=meta[1], sha=meta[2], path=path))
        return entries

    def list_tree(self, ref: str = "HEAD") -> list[TreeEntry]:
        """List tree entries recursively for ``ref``, omitting excluded paths."""
        spec_path = _extract_object_spec_path(ref)
        prefix = ""
        if spec_path is not None:
            prefix = self._assert_path_allowed(spec_path).rstrip("/")
        entries = self._raw_list_tree(ref)
        visible: list[TreeEntry] = []
        for entry in entries:
            full_path = f"{prefix}/{entry.path}" if prefix else entry.path
            if self._path_is_excluded(full_path) or self._path_is_excluded(entry.path):
                continue
            visible.append(entry)
        return visible

    def _excluded_head_blob_shas(self) -> frozenset[str]:
        """Return blob SHAs referenced by excluded paths in HEAD (best-effort defense)."""
        if self._is_excluded is None:
            return frozenset()
        try:
            entries = self._raw_list_tree("HEAD")
        except GitExecutionError:
            return frozenset()
        return frozenset(entry.sha for entry in entries if self._path_is_excluded(entry.path))

    def read_blob(self, object_spec: str) -> bytes:
        """Read raw blob bytes via ``git cat-file --batch`` without filters or textconv.

        Path-qualified specs (``<rev>:<path>`` or ``:<stage>:<path>``) are strictly checked
        against the exclusion callback. SHA-only lookups are additionally checked against
        blob SHAs mapped to excluded paths in ``HEAD``.
        """
        checked_spec = _validate_ref(object_spec)
        spec_path = _extract_object_spec_path(checked_spec)
        if spec_path is not None:
            self._assert_path_allowed(spec_path)

        payload_in = (checked_spec + "\n").encode("utf-8")
        raw = self.run("cat-file", ["--batch"], input_bytes=payload_in)
        header_bytes, sep, rest = raw.partition(b"\n")
        if not sep:
            raise GitExecutionError("malformed cat-file --batch header")
        header = header_bytes.decode("utf-8", errors="strict")
        if header.endswith(" missing"):
            raise GitExecutionError("requested Git object was not found")

        parts = header.split(" ")
        if len(parts) != 3:
            raise GitExecutionError("malformed cat-file --batch header fields")
        oid, obj_type, size_str = parts
        if not _HEX_OID_RE.match(oid):
            raise GitExecutionError("invalid object ID returned by cat-file --batch")
        if obj_type != "blob":
            raise GitExecutionError(f"requested Git object is not a blob ({obj_type})")
        if not (size_str.isascii() and size_str.isdigit()):
            raise GitExecutionError("invalid blob size returned by cat-file --batch")

        size = int(size_str)
        if len(rest) != size + 1 or rest[size : size + 1] != b"\n":
            raise GitExecutionError("cat-file --batch output length mismatch")

        if (
            self._is_excluded is not None
            and spec_path is None
            and oid in self._excluded_head_blob_shas()
        ):
            raise ExcludedPathError("requested blob is excluded by workspace policy")

        return rest[:size]

    def diff(
        self,
        from_ref: str,
        to_ref: str | None = None,
        path: str | None = None,
    ) -> str:
        """Compute a unified diff with ext-diff/textconv disabled and exclusions redacted."""
        args: list[str] = [self._assert_ref_allowed(from_ref)]
        if to_ref is not None:
            args.append(self._assert_ref_allowed(to_ref))
        args.append("--")
        if path is not None:
            if path.startswith("-"):
                raise UnsafeGitCommandError("option-looking repository path rejected")
            args.append(self._assert_path_allowed(path))

        raw = self.run("diff", args)
        text = raw.decode("utf-8", errors="surrogateescape")
        if self._is_excluded is not None:
            return _redact_diff(text, self._is_excluded)
        return text
