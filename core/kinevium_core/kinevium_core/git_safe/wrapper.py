"""Sole hardened read-only Git entry point for untrusted repositories.

Implements design §5.1.1 and decision D59:
- Strict allowlist of read-only subcommands.
- Validation rejecting config, path, pager, external-diff, filter, and file-output flags.
- Repository Git config is never loaded. Every call runs against a private, throwaway Git
  directory whose ``config`` this module writes; it only links to the repository's objects,
  refs and index. Repository-defined filters, drivers, helpers, includes and hooks therefore
  do not exist for Git, however they are spelled. A few inert settings (object format, bare,
  file mode, case) are read as data with Git's own parser.
- Submodules and embedded repositories are never entered: their config is not covered above.
- Hardened ``-c`` overrides prepended before every subcommand as a second layer.
- Minimal freshly built environment (no inherited Git config, credential, or loader vars).
- Raw blob reads via ``git cat-file --batch`` so clean/smudge filters and textconv never run.
- Workspace exclusion callbacks enforced on paths, blob reads, status, tree listings, and
  diffs. With exclusions active, content is only reachable through a commit (or the index) and
  a path, never through a bare object ID.
"""

from __future__ import annotations

import os
import posixpath
import re
import shutil
import stat
import subprocess
import tempfile
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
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
_MAX_HEAD_BYTES = 4096
_FILE_FORMAT_EXTENSIONS: frozenset[str] = frozenset(
    {
        "extensions.noop",
        "extensions.objectformat",
        "extensions.partialclone",
        "extensions.preciousobjects",
        "extensions.refstorage",
        "extensions.relativeworktrees",
        "extensions.worktreeconfig",
    }
)
_COPIED_BOOLEANS: tuple[str, ...] = ("core.bare", "core.filemode", "core.ignorecase")

# Subcommands whose output is names of refs or commits, never file paths or content.
_METADATA_SUBCOMMANDS: frozenset[str] = frozenset(
    {"rev-parse", "show-ref", "for-each-ref", "symbolic-ref", "merge-base"}
)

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
        "--ignore-submodules",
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
    "--ignore-submodules=",
    "--attr-source=",
    "--gpg-sign=",
    "--filter=",
)

_FORBIDDEN_SUBCOMMAND_FLAGS: dict[str, frozenset[str]] = {
    "cat-file": frozenset({"-p", "--textconv", "--filters", "--batch-command"}),
    "diff": frozenset({"--ext-diff", "--textconv", "--no-index", "--output", "--order-file"}),
    "log": frozenset({"-p", "--patch", "--ext-diff", "--textconv", "--show-signature"}),
}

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
class _RepoSettings:
    """Inert repository settings copied into the throwaway Git config."""

    object_format: str
    booleans: tuple[tuple[str, bool], ...]

    @property
    def bare(self) -> bool:
        return dict(self.booleans).get("core.bare", False)

    def render(self) -> str:
        """Render the only config file Git will load for this repository."""
        sha256 = self.object_format == "sha256"
        lines = ["[core]", f"\trepositoryformatversion = {1 if sha256 else 0}"]
        lines += [
            f"\t{key.partition('.')[2]} = {str(value).lower()}" for key, value in self.booleans
        ]
        if sha256:
            lines += ["[extensions]", "\tobjectformat = sha256"]
        return "\n".join(lines) + "\n"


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


def _checked_source(path: Path, root: Path) -> Path | None:
    """Return the real location of a repository file, or None if it does not exist."""
    if not os.path.lexists(path):
        return None
    resolved = Path(os.path.realpath(path))
    if not _is_within(resolved, root):
        raise UnsafeGitCommandError(f".git/{path.name} escapes repository root")
    if not (resolved.is_file() or resolved.is_dir()):
        raise UnsafeGitCommandError(f".git/{path.name} is not a regular file or directory")
    return resolved


def _check_tree(root: Path, name: str) -> None:
    """Refuse anything below ``root`` that could make Git read outside the repository."""

    def refuse(exc: OSError) -> None:
        raise UnsafeGitCommandError(f".git/{name} cannot be read safely") from exc

    for directory, subdirs, files in os.walk(root, onerror=refuse):
        for entry in (*subdirs, *files):
            path = os.path.join(directory, entry)
            mode = os.lstat(path).st_mode
            if not (stat.S_ISREG(mode) or stat.S_ISDIR(mode)):
                raise UnsafeGitCommandError(f".git/{name} contains a link or special file")


def _read_repo_file(path: Path, max_bytes: int) -> bytes | None:
    """Read a small regular repository file without following a symlink at ``path``."""
    if not os.path.lexists(path):
        return None
    try:
        # O_NONBLOCK: a FIFO planted here must not hang the reader.
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    except OSError as exc:
        raise UnsafeGitCommandError(f".git/{path.name} cannot be read safely") from exc
    with os.fdopen(fd, "rb") as handle:
        if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
            raise UnsafeGitCommandError(f".git/{path.name} is not a regular file")
        data = handle.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise UnsafeGitCommandError(f".git/{path.name} exceeds maximum allowed size")
    return data


def _resolve_common_dir(repo_root: Path, git_dir: Path) -> Path:
    """Resolve ``commondir`` (used by linked worktrees) inside ``repo_root``."""
    raw = _read_repo_file(git_dir / "commondir", _MAX_HEAD_BYTES)
    if raw is None:
        return git_dir
    target = os.fsdecode(raw).rstrip("\r\n")
    if not target or "\x00" in target or "\n" in target:
        raise UnsafeGitCommandError("malformed .git/commondir")
    resolved = Path(os.path.realpath(git_dir / target))
    if not _is_within(resolved, repo_root) or not resolved.is_dir():
        raise UnsafeGitCommandError(".git/commondir escapes repository root")
    return resolved


def _parse_git_bool(value: str | None) -> bool:
    """Parse a Git config boolean; a key without a value means true."""
    if value is None or value.lower() in ("true", "yes", "on", "1"):
        return True
    if value.lower() in ("", "false", "no", "off", "0"):
        return False
    raise UnsafeGitCommandError("invalid boolean in repository Git config")


def _parse_repo_settings(listing: bytes) -> _RepoSettings:
    """Pick the inert settings out of ``git config --null --list`` output."""
    values: dict[str, str | None] = {}
    for record in listing.split(b"\x00"):
        if record:
            key, sep, value = record.decode("utf-8", errors="surrogateescape").partition("\n")
            values[key] = value if sep else None

    object_format = (values.get("extensions.objectformat") or "sha1").lower()
    if object_format not in ("sha1", "sha256"):
        raise UnsafeGitCommandError("unsupported repository object format")
    if (values.get("extensions.refstorage") or "files").lower() != "files":
        raise UnsafeGitCommandError("unsupported repository ref storage format")
    if values.get("core.repositoryformatversion") not in (None, "0"):
        unknown = {k for k in values if k.startswith("extensions.")} - _FILE_FORMAT_EXTENSIONS
        if unknown:
            raise UnsafeGitCommandError("unsupported repository format extension")
    return _RepoSettings(
        object_format=object_format,
        booleans=tuple(
            (key, _parse_git_bool(values[key])) for key in _COPIED_BOOLEANS if key in values
        ),
    )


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


def _build_hardened_config_args() -> list[str]:
    """Build prepended ``-c key=value`` flags, the second layer behind the private config."""
    overrides = [
        *_BASE_CONFIG_OVERRIDES,
        *((f"pager.{subcommand}", "false") for subcommand in sorted(ALLOWED_SUBCOMMANDS)),
    ]
    args: list[str] = []
    for key, value in overrides:
        args.extend(["-c", f"{key}={value}"])
    return args


def _is_forbidden_abbreviation(arg: str) -> bool:
    """Git accepts unique prefixes of long options, so ``--outpu=x`` means ``--output=x``."""
    name = arg.partition("=")[0]
    if arg == "--batch":  # a complete option of its own, not short for --batch-command
        return False
    return arg.startswith("--") and any(flag.startswith(name) for flag in _FORBIDDEN_EXACT_FLAGS)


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
        if _is_forbidden_abbreviation(arg):
            raise UnsafeGitCommandError(f"disallowed abbreviated Git flag: {arg!r}")
        if arg.startswith("-c") and not arg.startswith("--"):
            raise UnsafeGitCommandError("disallowed inline -c config override")
        if arg.startswith("-O") and not arg.startswith("--"):
            raise UnsafeGitCommandError("disallowed -O order-file flag")
        if subcommand == "cat-file" and arg.startswith("-p") and not arg.startswith("--"):
            raise UnsafeGitCommandError("disallowed cat-file pretty-print flag")
        if subcommand == "log" and arg.startswith("-p") and not arg.startswith("--"):
            raise UnsafeGitCommandError("disallowed log patch flag")
        validated.append(arg)

    # "dirty" keeps recorded submodule commits visible but never runs Git inside a submodule,
    # which would load that repository's own config.
    if subcommand == "status":
        return ["--ignore-submodules=dirty", *validated]
    if subcommand == "diff":
        return [
            "--no-ext-diff",
            "--no-textconv",
            "--no-color",
            "--no-renames",
            "--ignore-submodules=dirty",
            *validated,
        ]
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


def _parse_unquoted_path(rest: str) -> str | None:
    """Parse ``a/<path> b/<path>``; both paths are equal because renames are disabled.

    Splitting at " b/" would be ambiguous, since a path may contain it.
    """
    size = (len(rest) - len("a/ b/")) // 2
    path = rest[2 : 2 + size]
    return path if path and rest == f"a/{path} b/{path}" else None


def _extract_diff_section_paths(section: str) -> list[str] | None:
    """Extract all referenced repository paths from a single unified diff section."""
    lines = section.split("\n")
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
        path = _parse_unquoted_path(header[len(_DIFF_HEADER_PREFIX) :])
        if path is None:
            return None
        paths.append(path)

    for line in lines[1:]:
        if line.startswith("@@ "):
            break
        for prefix in _DIFF_METADATA_PREFIXES:
            if line.startswith(prefix):
                # Git ends these lines with a tab when the path contains a space.
                candidate = line[len(prefix) :].removesuffix("\t")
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


def _split_object_spec(object_spec: str) -> tuple[str, str] | None:
    """Split ``<rev>:<path>`` or ``:[<stage>:]<path>`` the way Git does, else return None.

    Git ignores colons inside braces: ``HEAD^{/a:b}:c`` is revision ``HEAD^{/a:b}``, path ``c``.
    For index specs the first element is ``:<stage>``.
    """
    if object_spec.startswith(":"):
        if object_spec.startswith(":/"):
            return None  # commit-message search, not a path
        tail = object_spec[1:]
        stage_match = _INDEX_STAGE_RE.match(tail)
        if stage_match is not None:
            return (f":{tail[0]}", stage_match.group(1))
        return (":0", tail)
    depth = 0
    for idx, ch in enumerate(object_spec):
        if ch == "{":
            depth += 1
        elif ch == "}" and depth:
            depth -= 1
        elif ch == ":" and not depth:
            return (object_spec[:idx], object_spec[idx + 1 :])
    return None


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
        self._is_excluded = is_excluded
        self._timeout_seconds = timeout_seconds
        self._git_executable = _resolve_git_executable()
        # Validate eagerly (fail closed at construction). The private Git directory is rebuilt
        # for every call, so later changes to the repository are validated again (D59).
        with self._private_git_dir():
            pass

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
        spec = _split_object_spec(validated)
        if spec is not None:
            self._assert_path_allowed(spec[1])
        return validated

    def _resolve_commit(self, ref: str) -> str:
        """Resolve ``ref`` to a commit ID; blob and tree IDs are refused.

        A bare blob or tree ID carries no repository path, so exclusions could not be applied.
        """
        raw = self._run("rev-parse", ["--verify", "--end-of-options", f"{ref}^{{commit}}"])
        oid = raw.decode("ascii", errors="replace").strip()
        if not _HEX_OID_RE.match(oid):
            raise GitExecutionError("revision does not name a commit")
        return oid

    def _resolve_path_spec(self, spec: tuple[str, str]) -> str:
        """Rebuild a path spec from a resolved commit (or index stage) and a checked path."""
        rev, raw_path = spec
        self._assert_path_allowed(raw_path)
        path = posixpath.normpath(raw_path).lstrip("/")
        return f"{rev}:{path}" if rev.startswith(":") else f"{self._resolve_commit(rev)}:{path}"

    @contextmanager
    def _private_git_dir(self) -> Iterator[tuple[Path, _RepoSettings]]:
        """Yield a throwaway Git directory that never exposes the repository's config."""
        root = self._repo_root
        git_dir = _resolve_git_dir(root)
        common_dir = _resolve_common_dir(root, git_dir)
        with tempfile.TemporaryDirectory(prefix="kinevium-git-") as tmp:
            private = Path(tmp)
            raw_config = _read_repo_file(common_dir / "config", _MAX_CONFIG_BYTES)
            listing = b""
            if raw_config is not None:
                listing = self._exec(
                    ["config", "--file", "-", "--no-includes", "--null", "--list"],
                    cwd=private,
                    env=build_sanitized_env(repo_parent=private.parent),
                    input_bytes=raw_config,
                )
            settings = _parse_repo_settings(listing)
            (private / "config").write_text(settings.render(), encoding="utf-8")

            head = _read_repo_file(git_dir / "HEAD", _MAX_HEAD_BYTES)
            if head is None:
                raise UnsafeGitCommandError("repository has no HEAD")
            (private / "HEAD").write_bytes(head)

            sources = [git_dir / "index", *sorted(git_dir.glob("sharedindex.*"))]
            sources += [common_dir / name for name in ("objects", "refs", "packed-refs", "shallow")]
            for source in sources:
                resolved = _checked_source(source, root)
                if resolved is None:
                    continue
                if source.name in ("objects", "refs"):
                    _check_tree(resolved, source.name)
                if source.name == "objects":
                    # These name object stores elsewhere, whose content Git would serve too.
                    for alternates in ("alternates", "http-alternates"):
                        if os.path.lexists(resolved / "info" / alternates):
                            raise UnsafeGitCommandError(
                                f".git/objects/info/{alternates} is not permitted"
                            )
                (private / source.name).symlink_to(resolved)
            exclude = _checked_source(common_dir / "info" / "exclude", root)
            if exclude is not None:
                (private / "info").mkdir()
                (private / "info" / "exclude").symlink_to(exclude)
            yield private, settings

    def _exec(
        self,
        args: Sequence[str],
        *,
        cwd: Path,
        env: dict[str, str],
        input_bytes: bytes | None = None,
    ) -> bytes:
        """Run Git with a fresh environment and return its stdout."""
        subcommand = next(arg for arg in args if arg in ALLOWED_SUBCOMMANDS or arg == "config")
        try:
            # noqa: S603 - argv[0] is a trusted absolute git path, shell=False,
            # subcommand/args are allowlisted and env is freshly built.
            completed = subprocess.run(  # noqa: S603
                [self._git_executable, *args],
                cwd=str(cwd),
                env=env,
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

    def run(
        self,
        subcommand: str,
        args: Sequence[str] = (),
        *,
        input_bytes: bytes | None = None,
    ) -> bytes:
        """Execute an allowlisted, hardened read-only Git subcommand.

        Raw output is not filtered, so with exclusions active only subcommands that print ref
        and commit names are available here. Use the typed methods for everything else.
        """
        validated_args = _validate_args(subcommand, args)
        if self._is_excluded is not None and subcommand not in _METADATA_SUBCOMMANDS:
            raise ExcludedPathError(f"raw git {subcommand} output would bypass workspace policy")
        # "<rev>:<path>" would reveal the object ID of an excluded path.
        names_path = subcommand in ("rev-parse", "merge-base") and any(
            ":" in arg or arg == "--stdin" for arg in validated_args
        )
        if self._is_excluded is not None and names_path:
            raise ExcludedPathError("use rev_parse() for revisions that may name a path")
        return self._run_validated(subcommand, validated_args, input_bytes)

    def _run(
        self, subcommand: str, args: Sequence[str] = (), *, input_bytes: bytes | None = None
    ) -> bytes:
        """Internal ``run`` for methods that apply exclusions to the output themselves."""
        return self._run_validated(subcommand, _validate_args(subcommand, args), input_bytes)

    def _run_validated(
        self, subcommand: str, validated_args: Sequence[str], input_bytes: bytes | None
    ) -> bytes:
        with self._private_git_dir() as (private, settings):
            env = build_sanitized_env(repo_parent=self._repo_root.parent)
            env["GIT_DIR"] = str(private)
            if not settings.bare:
                env["GIT_WORK_TREE"] = str(self._repo_root)
            return self._exec(
                [
                    *_build_hardened_config_args(),
                    "--no-optional-locks",
                    "--no-pager",
                    subcommand,
                    *validated_args,
                ],
                cwd=self._repo_root,
                env=env,
                input_bytes=input_bytes,
            )

    def rev_parse(self, ref: str = "HEAD") -> str:
        """Resolve a Git revision to its full object ID."""
        checked_ref = self._assert_ref_allowed(ref)
        raw = self._run("rev-parse", ["--verify", "--end-of-options", checked_ref])
        return raw.decode("utf-8", errors="strict").strip()

    def status_porcelain(self) -> list[StatusEntry]:
        """Return repository working-tree status, omitting excluded paths."""
        raw = self._run("status", ["--porcelain=v1", "-z", "-uall"])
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
        raw = self._run(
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
        raw = self._run("ls-tree", ["-r", "-z", ref, "--"])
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
        checked_ref = _validate_ref(ref)
        spec = _split_object_spec(checked_ref)
        prefix = ""
        if spec is None:
            entries = self._raw_list_tree(self._resolve_commit(checked_ref))
        else:
            if spec[0].startswith(":"):
                raise UnsafeGitCommandError("the index cannot be listed as a tree")
            prefix = self._assert_path_allowed(spec[1]).rstrip("/")
            entries = self._raw_list_tree(self._resolve_path_spec(spec))
        visible: list[TreeEntry] = []
        for entry in entries:
            full_path = f"{prefix}/{entry.path}" if prefix else entry.path
            if self._path_is_excluded(full_path) or self._path_is_excluded(entry.path):
                continue
            visible.append(entry)
        return visible

    def read_blob(self, object_spec: str) -> bytes:
        """Read raw blob bytes via ``git cat-file --batch`` without filters or textconv.

        Path-qualified specs (``<rev>:<path>`` or ``:<stage>:<path>``) are checked against the
        exclusion callback; ``<rev>`` must name a commit. A bare object ID has no path to check,
        so it is refused while exclusions are active.
        """
        checked_spec = _validate_ref(object_spec)
        spec = _split_object_spec(checked_spec)
        if spec is not None:
            checked_spec = self._resolve_path_spec(spec)
        elif self._is_excluded is not None:
            raise ExcludedPathError("object IDs without a path are refused by workspace policy")

        payload_in = (checked_spec + "\n").encode("utf-8")
        raw = self._run("cat-file", ["--batch"], input_bytes=payload_in)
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

        return rest[:size]

    def diff(
        self,
        from_ref: str,
        to_ref: str | None = None,
        path: str | None = None,
    ) -> str:
        """Diff two commits, or a commit and the working tree, with exclusions redacted."""
        args: list[str] = [self._resolve_commit(self._assert_ref_allowed(from_ref))]
        if to_ref is not None:
            args.append(self._resolve_commit(self._assert_ref_allowed(to_ref)))
        args.append("--")
        if path is not None:
            if path.startswith("-"):
                raise UnsafeGitCommandError("option-looking repository path rejected")
            args.append(self._assert_path_allowed(path))

        raw = self._run("diff", args)
        text = raw.decode("utf-8", errors="surrogateescape")
        if self._is_excluded is not None:
            return _redact_diff(text, self._is_excluded)
        return text
