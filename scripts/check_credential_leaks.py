#!/usr/bin/env python3
"""Scan staged Git files, repositories, or user workspaces for leaked credentials.

Pure Python 3.10+ standard library CLI and reusable library. Never prints secret values.
Design §9.4, D58, D71.
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

MAX_SCAN_BYTES = 16 * 1024 * 1024

SKIP_DIR_NAMES = frozenset(
    {
        ".git",
        "node_modules",
        ".venv",
        "__pycache__",
        ".mypy_cache",
        ".ruff_cache",
        ".pytest_cache",
    }
)

FORBIDDEN_STORE_FILENAMES = frozenset(
    {
        "credentials.fallback.json",
        "credentials.keyring.json",
    }
)

_PLACEHOLDER_EXACT = frozenset(
    {
        "",
        "null",
        "none",
        "redacted",
        "example",
        "placeholder",
        "changeme",
        "change-me",
        "change_me",
        "todo",
        "tbd",
        "n/a",
        "empty",
        "unset",
        "dummy",
        "sample",
        "fake",
        "your-token",
        "your_token",
        "your-secret",
        "your_secret",
        "your-key",
        "your_key",
    }
)

_PLACEHOLDER_RE = re.compile(
    r"^(?:"
    r"<[^>]+>"
    r"|\$\{[^}]+\}"
    r"|\$[A-Z_][A-Z0-9_]*"
    r"|env:[A-Z_][A-Z0-9_]*"
    r"|x{3,}"
    r"|\*{3,}"
    r"|\.{3,}"
    r"|your[-_][a-z0-9_-]+"
    r"|(.)\1{5,}"
    r")$",
    re.IGNORECASE,
)


def _compile_patterns() -> tuple[tuple[str, re.Pattern[str]], ...]:
    """Build secret-detection regexes without embedding contiguous token prefixes."""
    pem_prefix = "".join(("-----", "BEGIN "))
    pem_key_tail = "".join(("PRIVATE ", "KEY-----"))
    openssh_tail = "".join(("OPENSSH ", pem_key_tail))
    gh_prefix = "".join(("gh", "[pousr]_"))
    gh_pat_prefix = "".join(("github", "_pat_"))
    aws_prefix = "|".join(("".join(("AK", "IA")), "".join(("AS", "IA")), "".join(("AB", "IA"))))
    sk_prefix = "".join(("s", "k-"))
    slack_prefix = "".join(("xo", "x[baprs]-"))
    kv_keys = "|".join(
        (
            "private_key_pem",
            "pairing_token",
            "auth_token",
            "mcp_token",
            "session_token",
            "client_private_key",
            "secret_token",
        )
    )

    return (
        (
            "openssh_private_key",
            re.compile(re.escape(pem_prefix) + re.escape(openssh_tail)),
        ),
        (
            "pem_private_key",
            re.compile(
                re.escape(pem_prefix) + r"(?:(?:RSA|EC|DSA|ENCRYPTED) )?" + re.escape(pem_key_tail)
            ),
        ),
        (
            "github_token",
            re.compile(
                rf"\b(?:{gh_prefix}[A-Za-z0-9]{{20,}}|{gh_pat_prefix}[A-Za-z0-9_]{{22,}})\b"
            ),
        ),
        (
            "aws_access_key_id",
            re.compile(rf"\b(?:{aws_prefix})[0-9A-Z]{{16}}\b"),
        ),
        (
            "sk_api_token",
            re.compile(
                rf"\b{re.escape(sk_prefix)}(?:(?:proj|live|test)[_-])?(?=[A-Za-z0-9_-]*[0-9])[A-Za-z0-9_-]{{20,}}\b"
            ),
        ),
        (
            "slack_token",
            re.compile(rf"\b{slack_prefix}[0-9A-Za-z-]{{16,}}\b"),
        ),
        (
            "kinevium_credential_marker",
            re.compile(
                rf"""["']?(?:{kv_keys})["']?\s*[:=]\s*["']([^"'\r\n]{{8,}})["']""",
                re.IGNORECASE,
            ),
        ),
        # The same keys without quotes, as in env files and logs. Requiring a digit and no
        # following call or attribute keeps ordinary code such as `auth_token = make()` out.
        (
            "kinevium_credential_marker",
            re.compile(
                rf"""\b(?:{kv_keys})\s*[:=]\s*(?=[A-Za-z_+/-]*[0-9])([A-Za-z0-9_+/-]{{16,}}=*)"""
                r"""(?![\w.(\[])""",
                re.IGNORECASE,
            ),
        ),
        # What `kinevium-agent pair` prints: the QR code's URI and the token line.
        (
            "kinevium_pairing_secret",
            re.compile(r"""kinevium-pair://[^\s"'<>]*[?&]tok=([^\s"'<>&]{8,})"""),
        ),
        (
            "kinevium_pairing_secret",
            re.compile(r"One-time token:[ \t]+([A-Za-z0-9_-]{16,})"),
        ),
    )


SECRET_PATTERNS = _compile_patterns()


@dataclass(frozen=True)
class LeakFinding:
    """Redacted description of a potential credential leak."""

    source: str
    line: int
    kind: str
    context: str
    message: str


def _classify_context(source: str) -> str:
    normalized = source.replace("\\", "/")
    parts = set(normalized.split("/"))
    lower = normalized.lower()
    if ".kinevium" in parts:
        return ".kinevium"
    if (
        lower.endswith((".mcap", ".db3", ".kinevium-session"))
        or "recordings" in parts
        or ".kinevium-session" in lower
    ):
        return "recording"
    if "exports" in parts or "export" in Path(normalized).name.lower():
        return "export"
    if "logs" in parts or lower.endswith(".log"):
        return "log"
    return "workspace"


def _is_placeholder(value: str) -> bool:
    stripped = value.strip()
    lower = stripped.lower()
    if lower in _PLACEHOLDER_EXACT:
        return True
    if _PLACEHOLDER_RE.match(stripped):
        return True
    return lower.startswith(("redacted", "placeholder", "example_", "example-"))


def _line_number_at(text: str, offset: int) -> int:
    return text.count("\n", 0, offset) + 1


def scan_text(
    text: str,
    source: str,
    extra_secrets: Sequence[str] | None = None,
) -> list[LeakFinding]:
    """Scan text for credential patterns and exact runtime secrets without echoing values."""
    context = _classify_context(source)
    findings: list[LeakFinding] = []
    seen: set[tuple[str, int, str]] = set()

    def record(line: int, kind: str, message: str) -> None:
        key = (source, line, kind)
        if key in seen:
            return
        seen.add(key)
        findings.append(
            LeakFinding(source=source, line=line, kind=kind, context=context, message=message)
        )

    for kind, pattern in SECRET_PATTERNS:
        for match in pattern.finditer(text):
            if kind.startswith("kinevium_"):
                candidate = match.group(1)
                if _is_placeholder(candidate):
                    continue
            line = _line_number_at(text, match.start())
            record(line, kind, f"Potential {kind} detected in {context} (value redacted)")

    if extra_secrets:
        for secret in extra_secrets:
            if not secret or not secret.strip():
                continue
            start = 0
            while True:
                idx = text.find(secret, start)
                if idx == -1:
                    break
                line = _line_number_at(text, idx)
                record(
                    line,
                    "extra_secret",
                    f"Runtime canary secret detected in {context} (value redacted)",
                )
                start = idx + len(secret)

    findings.sort(key=lambda f: (f.source, f.line, f.kind))
    return findings


def _decode_for_scan(raw: bytes) -> str:
    if len(raw) > MAX_SCAN_BYTES:
        raw = raw[:MAX_SCAN_BYTES]
    return raw.decode("utf-8", errors="ignore")


def _check_filename_leak(path_str: str) -> list[LeakFinding]:
    name = Path(path_str).name
    if name in FORBIDDEN_STORE_FILENAMES:
        context = _classify_context(path_str)
        return [
            LeakFinding(
                source=path_str,
                line=1,
                kind="kinevium_credential_store_file",
                context=context,
                message=f"Credential store file {name!r} must not exist inside {context}",
            )
        ]
    return []


def _scan_file(
    file_path: Path,
    display_source: str,
    extra_secrets: Sequence[str] | None = None,
) -> list[LeakFinding]:
    findings = _check_filename_leak(display_source)
    try:
        if file_path.is_symlink():
            return findings
        with file_path.open("rb") as fh:
            raw = fh.read(MAX_SCAN_BYTES)
    except OSError:
        return findings
    text = _decode_for_scan(raw)
    findings.extend(scan_text(text, display_source, extra_secrets=extra_secrets))
    return findings


def _iter_files(root: Path) -> list[Path]:
    result: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        # Only tool caches are skipped: builds and logs are where secrets end up.
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIR_NAMES)
        for filename in sorted(filenames):
            result.append(Path(dirpath) / filename)
    return result


def scan_paths(
    paths: Sequence[Path | str],
    extra_secrets: Sequence[str] | None = None,
    *,
    base_dir: Path | None = None,
) -> list[LeakFinding]:
    """Scan files or directory trees recursively for credential leaks."""
    findings: list[LeakFinding] = []
    for item in paths:
        target = Path(item)
        if not target.exists():
            continue
        if target.is_dir():
            for file_path in _iter_files(target):
                if base_dir is not None:
                    try:
                        display = str(file_path.relative_to(base_dir))
                    except ValueError:
                        display = str(file_path)
                else:
                    display = str(file_path)
                findings.extend(_scan_file(file_path, display, extra_secrets=extra_secrets))
        else:
            if base_dir is not None:
                try:
                    display = str(target.relative_to(base_dir))
                except ValueError:
                    display = str(target)
            else:
                display = str(target)
            findings.extend(_scan_file(target, display, extra_secrets=extra_secrets))
    findings.sort(key=lambda f: (f.source, f.line, f.kind))
    return findings


def _git_cmd() -> list[str]:
    git_bin = shutil.which("git")
    if git_bin is None:
        raise RuntimeError("git executable not found on PATH")
    return [
        git_bin,
        "--no-pager",
        "--no-optional-locks",
        "-c",
        "core.hooksPath=/dev/null",
        "-c",
        "core.fsmonitor=false",
        "-c",
        "diff.external=",
        "-c",
        "credential.helper=",
    ]


def scan_staged(
    repo_root: Path | None = None,
    extra_secrets: Sequence[str] | None = None,
) -> list[LeakFinding]:
    """Scan staged Git index blobs (not unstaged working-tree edits)."""
    cwd = repo_root if repo_root is not None else Path.cwd()
    base = _git_cmd()
    env = dict(os.environ)
    env["GIT_LITERAL_PATHSPECS"] = "1"
    listed = subprocess.run(  # noqa: S603
        [*base, "diff", "--cached", "--name-only", "--diff-filter=ACMR", "-z"],
        cwd=cwd,
        env=env,
        capture_output=True,
        check=False,
    )
    if listed.returncode != 0:
        stderr = listed.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"git diff --cached failed: {stderr}")

    entries = [e.decode("utf-8", errors="surrogateescape") for e in listed.stdout.split(b"\0") if e]
    findings: list[LeakFinding] = []
    for rel_path in entries:
        findings.extend(_check_filename_leak(rel_path))
        shown = subprocess.run(  # noqa: S603
            [*base, "show", f":{rel_path}"],
            cwd=cwd,
            env=env,
            capture_output=True,
            check=False,
        )
        if shown.returncode != 0:
            continue
        text = _decode_for_scan(shown.stdout)
        findings.extend(scan_text(text, rel_path, extra_secrets=extra_secrets))
    findings.sort(key=lambda f: (f.source, f.line, f.kind))
    return findings


def _list_repo_files(repo_root: Path) -> list[Path] | None:
    if shutil.which("git") is None:
        return None
    base = _git_cmd()
    listed = subprocess.run(  # noqa: S603
        [*base, "ls-files", "-z"],
        cwd=repo_root,
        capture_output=True,
        check=False,
    )
    if listed.returncode != 0:
        return None
    files: list[Path] = []
    for raw in listed.stdout.split(b"\0"):
        if not raw:
            continue
        rel = raw.decode("utf-8", errors="surrogateescape")
        files.append(repo_root / rel)
    return files


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Check staged files, repo files, or workspaces for leaked credentials."
    )
    parser.add_argument(
        "--staged",
        action="store_true",
        help="Scan staged Git index blobs (for pre-commit hooks).",
    )
    parser.add_argument(
        "--workspace",
        action="append",
        default=[],
        metavar="DIR",
        help="Scan a user workspace directory including .kinevium/, recordings, logs, and exports.",
    )
    parser.add_argument(
        "--secret-env",
        action="append",
        default=[],
        metavar="VAR",
        help="Environment variable name holding a runtime canary secret to detect (never logged).",
    )
    parser.add_argument(
        "paths",
        nargs="*",
        help="Explicit files or directories to scan.",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    extra_secrets: list[str] = []
    for var_name in args.secret_env:
        value = os.environ.get(var_name)
        if value:
            extra_secrets.append(value)

    findings: list[LeakFinding] = []
    try:
        if args.staged:
            findings.extend(scan_staged(extra_secrets=extra_secrets))
        for ws in args.workspace:
            ws_path = Path(ws)
            if not ws_path.exists():
                print(f"error: workspace path does not exist: {ws}", file=sys.stderr)
                return 2
            findings.extend(scan_paths([ws_path], extra_secrets=extra_secrets, base_dir=ws_path))
        if args.paths:
            findings.extend(scan_paths(args.paths, extra_secrets=extra_secrets))
        if not args.staged and not args.workspace and not args.paths:
            repo_files = _list_repo_files(Path.cwd())
            if repo_files is not None:
                findings.extend(
                    scan_paths(repo_files, extra_secrets=extra_secrets, base_dir=Path.cwd())
                )
            else:
                findings.extend(
                    scan_paths([Path.cwd()], extra_secrets=extra_secrets, base_dir=Path.cwd())
                )
    except RuntimeError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    if findings:
        for finding in findings:
            print(
                f"{finding.source}:{finding.line}: [{finding.kind}] "
                f"({finding.context}) {finding.message}",
                file=sys.stderr,
            )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
