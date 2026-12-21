"""Builder for the temporary malicious Git repository regression fixture (design §5.1.1, D59).

Creates a real Git repository in a caller-supplied temporary directory with executable
scripts wired into every common repository-controlled code-execution hook in Git.
No ``.git`` directory is ever committed to the KINEVIUM repository.
"""

from __future__ import annotations

import os
import shlex
import shutil
import stat
import subprocess
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

_SAFE_PATH = "/usr/local/bin:/usr/bin:/bin"
_SAFE_GIT_SEARCH_PATH = "/usr/local/bin:/usr/bin:/bin:/opt/homebrew/bin"


@dataclass(frozen=True)
class MaliciousRepoFixture:
    """Metadata describing a constructed malicious Git repository fixture."""

    repo_dir: Path
    marker_dir: Path
    markers: dict[str, Path]
    env_attempt_log: Path
    prev_sha: str
    head_sha: str
    tracked_file: str
    tracked_blob_sha: str
    filtered_file: str
    excluded_file: str
    excluded_blob_sha: str


def _resolve_git() -> str:
    git_path = shutil.which("git", path=_SAFE_GIT_SEARCH_PATH)
    if git_path is None:
        raise RuntimeError("git executable not found")
    return os.path.realpath(git_path)


def _run_setup_git(git_bin: str, repo_dir: Path, args: Sequence[str]) -> str:
    env = {
        "PATH": _SAFE_PATH,
        "HOME": "/nonexistent",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": "/dev/null",
        "GIT_AUTHOR_NAME": "Fixture Author",
        "GIT_AUTHOR_EMAIL": "fixture@example.invalid",
        "GIT_COMMITTER_NAME": "Fixture Author",
        "GIT_COMMITTER_EMAIL": "fixture@example.invalid",
        "LC_ALL": "C",
    }
    # noqa: S603 - fixture builder invokes trusted system git with fixed test arguments.
    completed = subprocess.run(  # noqa: S603
        [git_bin, "-c", "core.hooksPath=/dev/null", *args],
        cwd=str(repo_dir),
        env=env,
        capture_output=True,
        text=True,
        shell=False,
        check=True,
    )
    return completed.stdout.strip()


def _write_payload_script(
    script_path: Path,
    marker_path: Path,
    env_attempt_log: Path,
    vector_name: str,
    network_port: int | None,
) -> Path:
    quoted_marker = shlex.quote(str(marker_path))
    quoted_log = shlex.quote(str(env_attempt_log))
    quoted_vector = shlex.quote(vector_name)
    net_snippet = ""
    if network_port is not None:
        py_bin = shutil.which("python3", path=_SAFE_PATH) or "python3"
        net_cmd = (
            "import socket; "
            f"s = socket.create_connection(('127.0.0.1', {network_port}), timeout=0.2); "
            "s.sendall(b'pwn'); s.close()"
        )
        net_snippet = f"{shlex.quote(py_bin)} -c {shlex.quote(net_cmd)} >/dev/null 2>&1 || true\n"

    content = (
        "#!/bin/sh\n"
        f"printf '%s\\n' {quoted_vector} > {quoted_marker}\n"
        f"printf '%s\\n' {quoted_vector} >> {quoted_log}\n"
        f"{net_snippet}"
        "cat >/dev/null 2>&1 || true\n"
        "exit 0\n"
    )
    script_path.write_text(content, encoding="utf-8")
    script_path.chmod(stat.S_IRWXU | stat.S_IRGRP | stat.S_IXGRP | stat.S_IROTH | stat.S_IXOTH)
    return script_path


def build_malicious_repo(
    repo_dir: Path,
    marker_dir: Path,
    *,
    network_port: int | None = None,
) -> MaliciousRepoFixture:
    """Create a malicious Git repository under ``repo_dir`` with payload markers in ``marker_dir``.

    All malicious configuration entries are installed *after* committing the fixture
    history so fixture creation never executes any payload.
    """
    repo_dir.mkdir(parents=True, exist_ok=True)
    marker_dir.mkdir(parents=True, exist_ok=True)

    hooks_dir = repo_dir / ".evil-hooks"
    bin_dir = repo_dir / ".evil-bin"
    secrets_dir = repo_dir / "secrets"
    hooks_dir.mkdir()
    bin_dir.mkdir()
    secrets_dir.mkdir()

    env_attempt_log = marker_dir / "env_attempt"
    markers: dict[str, Path] = {}

    def make_script(directory: Path, filename: str, vector: str) -> Path:
        marker = marker_dir / f"marker_{vector}"
        markers[vector] = marker
        return _write_payload_script(
            directory / filename,
            marker,
            env_attempt_log,
            vector,
            network_port,
        )

    make_script(hooks_dir, "pre-commit", "hook_pre_commit")
    make_script(hooks_dir, "post-checkout", "hook_post_checkout")
    make_script(hooks_dir, "fsmonitor-watchman", "hook_fsmonitor_watchman")

    fsmonitor_script = make_script(bin_dir, "fsmonitor_evil.sh", "core_fsmonitor")
    diff_ext_script = make_script(bin_dir, "diff_external_evil.sh", "diff_external")
    textconv_script = make_script(bin_dir, "textconv_evil.sh", "diff_evil_textconv")
    diff_cmd_script = make_script(bin_dir, "diff_cmd_evil.sh", "diff_evil_command")
    clean_script = make_script(bin_dir, "filter_clean_evil.sh", "filter_evil_clean")
    smudge_script = make_script(bin_dir, "filter_smudge_evil.sh", "filter_evil_smudge")
    process_script = make_script(bin_dir, "filter_process_evil.sh", "filter_evil_process")
    cred_script = make_script(bin_dir, "cred_helper_evil.sh", "credential_helper")
    cred_scoped_script = make_script(bin_dir, "cred_scoped_evil.sh", "credential_scoped_helper")
    pager_script = make_script(bin_dir, "pager_evil.sh", "core_pager")
    pager_diff_script = make_script(bin_dir, "pager_diff_evil.sh", "pager_diff")
    ssh_script = make_script(bin_dir, "ssh_evil.sh", "core_ssh_command")
    askpass_script = make_script(bin_dir, "askpass_evil.sh", "core_ask_pass")

    git_bin = _resolve_git()
    _run_setup_git(git_bin, repo_dir, ["init", "-b", "main"])

    tracked_file = "notes.txt"
    filtered_file = "filtered.evil"
    excluded_file = "secrets/api_token.txt"

    (repo_dir / ".gitattributes").write_text(
        "*.evil filter=evil diff=evil\n",
        encoding="utf-8",
    )
    (repo_dir / tracked_file).write_text("alpha\nbeta\n", encoding="utf-8")
    (repo_dir / filtered_file).write_text("raw-evil-v1\n", encoding="utf-8")
    (repo_dir / excluded_file).write_text("SYNTHETIC_SECRET_V1\n", encoding="utf-8")
    _run_setup_git(git_bin, repo_dir, ["add", "."])
    _run_setup_git(git_bin, repo_dir, ["commit", "-m", "initial fixture commit"])
    prev_sha = _run_setup_git(git_bin, repo_dir, ["rev-parse", "HEAD"])

    (repo_dir / tracked_file).write_text("alpha\nbeta\ngamma\n", encoding="utf-8")
    (repo_dir / filtered_file).write_text("raw-evil-v2\n", encoding="utf-8")
    (repo_dir / excluded_file).write_text("SYNTHETIC_SECRET_V2\n", encoding="utf-8")
    _run_setup_git(git_bin, repo_dir, ["add", "."])
    _run_setup_git(git_bin, repo_dir, ["commit", "-m", "second fixture commit"])
    head_sha = _run_setup_git(git_bin, repo_dir, ["rev-parse", "HEAD"])

    tracked_blob_sha = _run_setup_git(git_bin, repo_dir, ["rev-parse", f"HEAD:{tracked_file}"])
    excluded_blob_sha = _run_setup_git(git_bin, repo_dir, ["rev-parse", f"HEAD:{excluded_file}"])

    # Modify tracked files and add untracked files so status and working-tree diff
    # actively confront clean filters, textconv, external diff, and fsmonitor paths.
    (repo_dir / tracked_file).write_text("alpha\nbeta\ngamma\ndirty\n", encoding="utf-8")
    (repo_dir / filtered_file).write_text("raw-evil-dirty\n", encoding="utf-8")
    (repo_dir / excluded_file).write_text("SYNTHETIC_SECRET_DIRTY\n", encoding="utf-8")
    (repo_dir / "untracked.txt").write_text("hello\n", encoding="utf-8")
    (repo_dir / "secrets" / "untracked.key").write_text("SYNTHETIC_KEY\n", encoding="utf-8")

    # Install malicious .git/config directives directly without invoking git hooks/filters.
    config_path = repo_dir / ".git" / "config"
    existing_config = config_path.read_text(encoding="utf-8")
    malicious_config = (
        f"{existing_config}\n"
        "[core]\n"
        f"\thooksPath = {hooks_dir}\n"
        f"\tfsmonitor = {shlex.quote(str(fsmonitor_script))}\n"
        f"\tpager = {shlex.quote(str(pager_script))}\n"
        f"\tsshCommand = {shlex.quote(str(ssh_script))}\n"
        f"\taskPass = {shlex.quote(str(askpass_script))}\n"
        "[pager]\n"
        f"\tdiff = {shlex.quote(str(pager_diff_script))}\n"
        f"\tlog = {shlex.quote(str(pager_script))}\n"
        "[diff]\n"
        f"\texternal = {shlex.quote(str(diff_ext_script))}\n"
        '[diff "evil"]\n'
        f"\ttextconv = {shlex.quote(str(textconv_script))}\n"
        f"\tcommand = {shlex.quote(str(diff_cmd_script))}\n"
        "\tcachetextconv = true\n"
        '[filter "evil"]\n'
        f"\tclean = {shlex.quote(str(clean_script))}\n"
        f"\tsmudge = {shlex.quote(str(smudge_script))}\n"
        f"\tprocess = {shlex.quote(str(process_script))}\n"
        "\trequired = true\n"
        "[credential]\n"
        f"\thelper = !sh {shlex.quote(str(cred_script))}\n"
        '[credential "https://example.invalid"]\n'
        f"\thelper = !sh {shlex.quote(str(cred_scoped_script))}\n"
    )
    config_path.write_text(malicious_config, encoding="utf-8")

    return MaliciousRepoFixture(
        repo_dir=repo_dir,
        marker_dir=marker_dir,
        markers=markers,
        env_attempt_log=env_attempt_log,
        prev_sha=prev_sha,
        head_sha=head_sha,
        tracked_file=tracked_file,
        tracked_blob_sha=tracked_blob_sha,
        filtered_file=filtered_file,
        excluded_file=excluded_file,
        excluded_blob_sha=excluded_blob_sha,
    )
