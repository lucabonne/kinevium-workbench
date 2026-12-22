from __future__ import annotations

import contextlib
import hashlib
import importlib.util
import os
import shutil
import socket
import stat
import subprocess
import threading
from collections.abc import Callable
from pathlib import Path
from types import ModuleType

import pytest

from kinevium_core.git_safe import (
    ALLOWED_SUBCOMMANDS,
    ExcludedPathError,
    GitExecutionError,
    HardenedGitReader,
    UnsafeGitCommandError,
    build_sanitized_env,
)
from kinevium_core.git_safe.wrapper import _redact_diff

_REPO_ROOT = Path(__file__).resolve().parents[3]
_FIXTURE_PATH = _REPO_ROOT / "tests" / "verification" / "git_malicious_repo" / "fixture_builder.py"
_LINTER_PATH = _REPO_ROOT / "scripts" / "check_git_subprocess.py"


def _load_module(name: str, path: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    import sys

    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


_fixture_mod = _load_module("kinevium_git_malicious_fixture", _FIXTURE_PATH)
_linter_mod = _load_module("kinevium_check_git_subprocess", _LINTER_PATH)


def _snapshot_tree(root: Path) -> dict[str, str]:
    snapshot: dict[str, str] = {}
    for item in sorted(root.rglob("*")):
        rel = item.relative_to(root).as_posix()
        if item.is_symlink():
            snapshot[rel] = f"symlink:{item.readlink()}"
        elif item.is_dir():
            snapshot[rel] = "dir"
        else:
            digest = hashlib.sha256(item.read_bytes()).hexdigest()
            snapshot[rel] = f"file:{digest}"
    return snapshot


def test_malicious_repo_executes_no_hooks_writes_no_files_and_makes_no_connections(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo_dir = tmp_path / "repo"
    marker_dir = tmp_path / "markers"

    connections: list[bytes] = []
    stop_event = threading.Event()
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.bind(("127.0.0.1", 0))
    listener.listen(5)
    listener.settimeout(0.1)
    port = int(listener.getsockname()[1])

    def accept_loop() -> None:
        while not stop_event.is_set():
            try:
                conn, _ = listener.accept()
            except TimeoutError:
                continue
            except OSError:
                break
            with conn:
                connections.append(conn.recv(64))

    thread = threading.Thread(target=accept_loop, daemon=True)
    thread.start()

    try:
        fixture = _fixture_mod.build_malicious_repo(repo_dir, marker_dir, network_port=port)
        env_marker = marker_dir / "marker_env_injection"
        env_script = tmp_path / "env_evil.sh"
        env_script.write_text(
            f"#!/bin/sh\nprintf env > '{env_marker}'\nexit 0\n",
            encoding="utf-8",
        )
        env_script.chmod(stat.S_IRWXU)

        # Poison inherited environment to verify complete sanitization.
        monkeypatch.setenv("GIT_DIR", str(tmp_path / "wrong-git-dir"))
        monkeypatch.setenv("GIT_WORK_TREE", str(tmp_path / "wrong-work-tree"))
        monkeypatch.setenv("GIT_INDEX_FILE", str(tmp_path / "wrong-index"))
        monkeypatch.setenv("GIT_COMMON_DIR", str(tmp_path / "wrong-common"))
        monkeypatch.setenv("GIT_CONFIG_PARAMETERS", f"'core.pager={env_script}'")
        monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
        monkeypatch.setenv("GIT_CONFIG_KEY_0", "core.pager")
        monkeypatch.setenv("GIT_CONFIG_VALUE_0", str(env_script))
        monkeypatch.setenv("GIT_EXTERNAL_DIFF", str(env_script))
        monkeypatch.setenv("GIT_PAGER", str(env_script))
        monkeypatch.setenv("GIT_SSH_COMMAND", str(env_script))
        monkeypatch.setenv("GIT_ASKPASS", str(env_script))
        monkeypatch.setenv("LD_PRELOAD", "/nonexistent/evil.so")
        monkeypatch.setenv("LD_LIBRARY_PATH", "/nonexistent/lib")
        monkeypatch.setenv("GITHUB_TOKEN", "synthetic-secret-token")

        before = _snapshot_tree(repo_dir)
        reader = HardenedGitReader(repo_dir)

        assert reader.rev_parse("HEAD") == fixture.head_sha
        status = reader.status_porcelain()
        status_paths = {entry.path for entry in status}
        assert fixture.tracked_file in status_paths
        assert fixture.filtered_file in status_paths
        assert "untracked.txt" in status_paths

        commits = reader.log(max_count=5, ref="HEAD")
        assert len(commits) == 2
        assert commits[0].sha == fixture.head_sha
        assert commits[1].sha == fixture.prev_sha

        tree_paths = {entry.path for entry in reader.list_tree("HEAD")}
        assert fixture.tracked_file in tree_paths
        assert fixture.filtered_file in tree_paths

        assert reader.read_blob(f"HEAD:{fixture.tracked_file}") == b"alpha\nbeta\ngamma\n"
        assert reader.read_blob(fixture.tracked_blob_sha) == b"alpha\nbeta\ngamma\n"
        assert reader.read_blob(f"HEAD:{fixture.filtered_file}") == b"raw-evil-v2\n"

        commit_diff = reader.diff(fixture.prev_sha, fixture.head_sha)
        assert "+gamma" in commit_diff
        assert "+raw-evil-v2" in commit_diff

        wt_diff = reader.diff("HEAD")
        assert "+dirty" in wt_diff
        assert "+raw-evil-dirty" in wt_diff

        filtered_diff = reader.diff(fixture.prev_sha, fixture.head_sha, path=fixture.filtered_file)
        assert "-raw-evil-v1" in filtered_diff
        assert "+raw-evil-v2" in filtered_diff

        # Confirm the remaining allowlisted read-only subcommands execute cleanly.
        assert reader.run("show-ref")
        assert reader.run("for-each-ref")
        assert reader.run("symbolic-ref", ["HEAD"]).strip() == b"refs/heads/main"
        assert reader.run("merge-base", [fixture.prev_sha, fixture.head_sha]).strip() == (
            fixture.prev_sha.encode("utf-8")
        )
        assert len(reader.run("rev-list", ["--max-count=5", "HEAD"]).splitlines()) == 2

        after = _snapshot_tree(repo_dir)
        assert after == before
        assert not (repo_dir / ".git" / "index.lock").exists()
        assert not env_marker.exists()
        assert not fixture.env_attempt_log.exists()
        for vector, marker_path in fixture.markers.items():
            assert not marker_path.exists(), f"attack vector executed: {vector}"
        assert connections == []
    finally:
        stop_event.set()
        listener.close()
        thread.join(timeout=2.0)


def test_sanitized_env_excludes_inherited_dangerous_variables(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for var in (
        "GIT_DIR",
        "GIT_WORK_TREE",
        "GIT_INDEX_FILE",
        "GIT_COMMON_DIR",
        "GIT_CONFIG_PARAMETERS",
        "GIT_CONFIG_COUNT",
        "GIT_CONFIG_KEY_0",
        "GIT_CONFIG_VALUE_0",
        "LD_PRELOAD",
        "LD_LIBRARY_PATH",
        "GITHUB_TOKEN",
    ):
        monkeypatch.setenv(var, "should-not-leak")

    env = build_sanitized_env(repo_parent=tmp_path)
    assert env["HOME"] == "/nonexistent"
    assert env["GIT_CONFIG_NOSYSTEM"] == "1"
    assert env["GIT_CONFIG_GLOBAL"] == "/dev/null"
    assert env["GIT_TERMINAL_PROMPT"] == "0"
    assert env["GIT_ALLOW_PROTOCOL"] == ""
    assert env["GIT_EXTERNAL_DIFF"] == ""
    assert env["GIT_PAGER"] == "cat"
    assert env["GIT_SSH"] == "false"
    assert env["GIT_SSH_COMMAND"] == "false"
    assert env["GIT_ASKPASS"] == ""
    assert env["LC_ALL"] == "C"
    assert env["GIT_CEILING_DIRECTORIES"] == str(tmp_path)
    for forbidden in (
        "GIT_DIR",
        "GIT_WORK_TREE",
        "GIT_INDEX_FILE",
        "GIT_COMMON_DIR",
        "GIT_CONFIG_PARAMETERS",
        "GIT_CONFIG_COUNT",
        "GIT_CONFIG_KEY_0",
        "GIT_CONFIG_VALUE_0",
        "LD_PRELOAD",
        "LD_LIBRARY_PATH",
        "GITHUB_TOKEN",
    ):
        assert forbidden not in env


@pytest.mark.parametrize(
    "subcommand",
    [
        "commit",
        "checkout",
        "config",
        "fetch",
        "pull",
        "push",
        "clone",
        "gc",
        "submodule",
        "archive",
        "apply",
        "reset",
        "clean",
    ],
)
def test_forbidden_subcommands_rejected(tmp_path: Path, subcommand: str) -> None:
    fixture = _fixture_mod.build_malicious_repo(tmp_path / "repo", tmp_path / "markers")
    reader = HardenedGitReader(fixture.repo_dir)
    assert subcommand not in ALLOWED_SUBCOMMANDS
    with pytest.raises(UnsafeGitCommandError):
        reader.run(subcommand)


@pytest.mark.parametrize(
    ("subcommand", "args"),
    [
        ("status", ["-c", "core.pager=sh"]),
        ("status", ["-ccore.pager=sh"]),
        ("status", ["--config-env=core.pager=EVIL"]),
        ("rev-parse", ["--git-dir"]),
        ("status", ["--work-tree=/tmp"]),
        ("log", ["--exec-path=/tmp"]),
        ("log", ["--upload-pack=sh"]),
        ("log", ["--receive-pack=sh"]),
        ("diff", ["--ext-diff"]),
        ("diff", ["--textconv"]),
        ("diff", ["--output=/tmp/out"]),
        ("diff", ["--order-file=/etc/passwd"]),
        ("diff", ["-O/etc/passwd"]),
        ("diff", ["--no-index", "/etc/hosts", "/etc/passwd"]),
        ("log", ["--pager=sh"]),
        ("log", ["--open-files-in-pager=sh"]),
        ("status", ["--recurse-submodules"]),
        ("diff", ["--submodule=diff"]),
        ("log", ["--show-signature"]),
        ("cat-file", ["--filters", "HEAD:filtered.evil"]),
        ("cat-file", ["--textconv", "HEAD:filtered.evil"]),
        ("cat-file", ["-p", "HEAD:filtered.evil"]),
        ("cat-file", ["--batch-command"]),
        ("log", ["--attr-source=HEAD"]),
        ("diff", ["--outpu=/tmp/out"]),
        ("status", ["--ignore-submodules=none"]),
        ("status", ["--ignore-sub=none"]),
        ("status", ["ok\x00bad"]),
    ],
)
def test_injection_flags_rejected(tmp_path: Path, subcommand: str, args: list[str]) -> None:
    fixture = _fixture_mod.build_malicious_repo(tmp_path / "repo", tmp_path / "markers")
    reader = HardenedGitReader(fixture.repo_dir)
    with pytest.raises(UnsafeGitCommandError):
        reader.run(subcommand, args)


def test_option_looking_refs_and_newline_injection_rejected(tmp_path: Path) -> None:
    fixture = _fixture_mod.build_malicious_repo(tmp_path / "repo", tmp_path / "markers")
    reader = HardenedGitReader(fixture.repo_dir)

    with pytest.raises(UnsafeGitCommandError):
        reader.rev_parse("--git-dir")
    with pytest.raises(UnsafeGitCommandError):
        reader.log(max_count=0)
    with pytest.raises(UnsafeGitCommandError):
        reader.log(max_count=True)
    with pytest.raises(UnsafeGitCommandError):
        reader.read_blob(f"HEAD:{fixture.tracked_file}\nHEAD:{fixture.excluded_file}")
    with pytest.raises(UnsafeGitCommandError):
        reader.diff("--ext-diff")
    with pytest.raises(UnsafeGitCommandError):
        reader.diff("HEAD", path="-p")
    with pytest.raises(GitExecutionError):
        reader.read_blob("HEAD:does-not-exist.txt")
    with pytest.raises(GitExecutionError):
        reader.read_blob("HEAD")


def test_config_hardening_edge_cases(tmp_path: Path) -> None:
    # 1. A subsection that cannot be expressed with -c is harmless: the config is not loaded.
    repo_eq = tmp_path / "repo_eq"
    marker_eq = tmp_path / "marker_eq"
    fixture_eq = _fixture_mod.build_malicious_repo(repo_eq, tmp_path / "m_eq")
    cfg = repo_eq / ".git" / "config"
    cfg.write_text(
        cfg.read_text(encoding="utf-8") + f'\n[filter "a=b"]\n\tclean = touch {marker_eq}\n'
    )
    (repo_eq / ".gitattributes").write_text("* filter=a=b\n", encoding="utf-8")
    (repo_eq / fixture_eq.tracked_file).write_text("changed\n", encoding="utf-8")
    assert HardenedGitReader(repo_eq).status_porcelain()
    assert not marker_eq.exists()

    # 2. An include outside the repository is not followed.
    repo_inc = tmp_path / "repo_inc"
    marker_inc = tmp_path / "marker_inc"
    fixture_inc = _fixture_mod.build_malicious_repo(repo_inc, tmp_path / "m_inc")
    outside = tmp_path / "outside.gitconfig"
    outside.write_text(f'[filter "hidden"]\n\tclean = touch {marker_inc}\n', encoding="utf-8")
    cfg = repo_inc / ".git" / "config"
    cfg.write_text(cfg.read_text(encoding="utf-8") + f"\n[include]\n\tpath = {outside}\n")
    (repo_inc / ".gitattributes").write_text("* filter=hidden\n", encoding="utf-8")
    (repo_inc / fixture_inc.tracked_file).write_text("changed\n", encoding="utf-8")
    assert HardenedGitReader(repo_inc).status_porcelain()
    assert not marker_inc.exists()

    # 3. core.worktree cannot redirect reads to a directory outside the repository.
    repo_wt = tmp_path / "repo_wt"
    fixture_wt = _fixture_mod.build_malicious_repo(repo_wt, tmp_path / "m_wt")
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / fixture_wt.tracked_file).write_text("OUTSIDE_CANARY\n", encoding="utf-8")
    cfg = repo_wt / ".git" / "config"
    cfg.write_text(cfg.read_text(encoding="utf-8") + f"\n[core]\n\tworktree = {elsewhere}\n")
    assert "OUTSIDE_CANARY" not in HardenedGitReader(repo_wt).diff("HEAD")

    # 4. Symlinked .git directory is rejected.
    repo_sym = tmp_path / "repo_sym"
    real_git = tmp_path / "real_git"
    repo_sym.mkdir()
    real_git.mkdir()
    (repo_sym / ".git").symlink_to(real_git)
    with pytest.raises(UnsafeGitCommandError):
        HardenedGitReader(repo_sym)

    # 5. In-repo include inside .git/ is inspected and neutralized.
    repo_in_inc = tmp_path / "repo_in_inc"
    marker_in = tmp_path / "marker_in_inc"
    fixture_in = _fixture_mod.build_malicious_repo(repo_in_inc, tmp_path / "m_in_inc")
    hidden_script = repo_in_inc / ".evil-bin" / "hidden_clean.sh"
    hidden_script.write_text(
        f"#!/bin/sh\nprintf hidden > '{marker_in}'\nexit 0\n",
        encoding="utf-8",
    )
    hidden_script.chmod(stat.S_IRWXU)
    extra_cfg = repo_in_inc / ".git" / "extra.gitconfig"
    extra_cfg.write_text(
        f'[filter "hidden"]\n\tclean = {hidden_script}\n\trequired = true\n',
        encoding="utf-8",
    )
    (repo_in_inc / ".gitattributes").write_text(
        "*.evil filter=evil diff=evil\n*.hid filter=hidden\n",
        encoding="utf-8",
    )
    (repo_in_inc / "item.hid").write_text("hidden-test\n", encoding="utf-8")
    cfg = repo_in_inc / ".git" / "config"
    cfg.write_text(cfg.read_text(encoding="utf-8") + "\n[include]\n\tpath = extra.gitconfig\n")
    reader = HardenedGitReader(repo_in_inc)
    assert reader.rev_parse("HEAD") == fixture_in.head_sha
    assert reader.status_porcelain()
    assert not marker_in.exists()


def test_exclusion_policy_enforced_across_all_methods(tmp_path: Path) -> None:
    fixture = _fixture_mod.build_malicious_repo(tmp_path / "repo", tmp_path / "markers")

    def is_excluded(path: str) -> bool:
        return path.startswith("secrets/") or path.endswith(".key")

    reader = HardenedGitReader(fixture.repo_dir, is_excluded=is_excluded)

    status_paths = {entry.path for entry in reader.status_porcelain()}
    assert fixture.tracked_file in status_paths
    assert fixture.excluded_file not in status_paths
    assert "secrets/untracked.key" not in status_paths

    tree_paths = {entry.path for entry in reader.list_tree("HEAD")}
    assert fixture.tracked_file in tree_paths
    assert fixture.excluded_file not in tree_paths
    assert reader.list_tree("HEAD:secrets") == []

    assert reader.read_blob(f"HEAD:{fixture.tracked_file}") == b"alpha\nbeta\ngamma\n"
    for blocked_spec in (
        f"HEAD:{fixture.excluded_file}",
        f"HEAD:./{fixture.excluded_file}",
        f"HEAD:sub/../{fixture.excluded_file}",
        f":0:{fixture.excluded_file}",
        fixture.excluded_blob_sha,
        fixture.excluded_blob_sha[:8],
    ):
        with pytest.raises(ExcludedPathError):
            reader.read_blob(blocked_spec)

    with pytest.raises(ExcludedPathError):
        reader.rev_parse(f"HEAD:{fixture.excluded_file}")

    with pytest.raises(ExcludedPathError):
        reader.diff("HEAD", path=fixture.excluded_file)

    commit_diff = reader.diff(fixture.prev_sha, fixture.head_sha)
    assert "+gamma" in commit_diff
    assert "SYNTHETIC_SECRET_V1" not in commit_diff
    assert "SYNTHETIC_SECRET_V2" not in commit_diff
    assert "secrets/api_token.txt" not in commit_diff
    assert "[redacted: path excluded by workspace policy]" in commit_diff

    wt_diff = reader.diff("HEAD")
    assert "+dirty" in wt_diff
    assert "SYNTHETIC_SECRET_DIRTY" not in wt_diff
    assert "secrets/api_token.txt" not in wt_diff


def test_redact_diff_fails_closed_and_handles_quoted_paths() -> None:
    malformed = "diff --git unparseable header\n+TOP_SECRET\n"
    redacted = _redact_diff(malformed, lambda p: p.startswith("secrets/"))
    assert "TOP_SECRET" not in redacted
    assert "redacted" in redacted

    quoted = (
        'diff --git "a/secrets/my token.txt" "b/secrets/my token.txt"\n'
        "index 1111111..2222222 100644\n"
        '--- "a/secrets/my token.txt"\n'
        '+++ "b/secrets/my token.txt"\n'
        "@@ -1 +1 @@\n"
        "-old\n"
        "+QUOTED_SECRET\n"
        "diff --git a/public.txt b/public.txt\n"
        "@@ -1 +1 @@\n"
        "-a\n"
        "+b\n"
    )
    out = _redact_diff(quoted, lambda p: p.startswith("secrets/"))
    assert "QUOTED_SECRET" not in out
    assert "my token.txt" not in out
    assert "+b" in out


@pytest.mark.parametrize(
    "bad_source",
    [
        'import subprocess\nsubprocess.run(["git", "status"])\n',
        'import subprocess\nsubprocess.Popen(["/usr/bin/git", "log"])\n',
        'import subprocess\nsubprocess.check_output("git diff", shell=True)\n',
        "import subprocess\nsubprocess.check_call(git_cmd)\n",
        'from subprocess import call\ncall(["git", "rev-parse", "HEAD"])\n',
        'import subprocess as sp\ncmd = ["git", "status"]\nsp.run(cmd)\n',
        'import asyncio\nasync def f(): await asyncio.create_subprocess_exec("git", "status")\n',
        'import asyncio\nasync def f(): await asyncio.create_subprocess_shell("git log -1")\n',
        'import os\nos.system("git status")\n',
        'import os\nos.popen("git diff HEAD")\n',
        'import os\ndef f(p): os.system(f"git -C {p} status")\n',
    ],
)
def test_ast_linter_catches_violations(bad_source: str) -> None:
    violations = _linter_mod.scan_source(bad_source, "sample.py")
    assert len(violations) == 1
    assert violations[0].startswith("sample.py:")


@pytest.mark.parametrize(
    "good_source",
    [
        'import subprocess\nsubprocess.run(["ls", "-la"])\n',
        'import subprocess\nsubprocess.run(["echo", "digital"])\n',
        'import subprocess\nsubprocess.run(["python3", "tool.py"], cwd=git_dir)\n',
        '# subprocess.run(["git", "status"])\nx = 1\n',
    ],
)
def test_ast_linter_allows_non_git_calls(good_source: str) -> None:
    assert _linter_mod.scan_source(good_source, "clean.py") == []


def test_ast_linter_passes_on_repository() -> None:
    assert _linter_mod.main([]) == 0


def test_config_added_after_construction_is_still_neutralised(tmp_path: Path) -> None:
    """D59: config planted after construction is never loaded either."""
    repo = tmp_path / "repo_late"
    fixture = _fixture_mod.build_malicious_repo(repo, tmp_path / "m_late")
    reader = HardenedGitReader(repo)

    marker_clean = tmp_path / "late_clean_marker"
    marker_text = tmp_path / "late_textconv_marker"
    for name, marker in (("late_clean.sh", marker_clean), ("late_textconv.sh", marker_text)):
        script = repo / ".evil-bin" / name
        script.parent.mkdir(exist_ok=True)
        script.write_text(f"#!/bin/sh\nprintf x > '{marker}'\ncat\n", encoding="utf-8")
        script.chmod(stat.S_IRWXU)
    cfg = repo / ".git" / "config"
    cfg.write_text(
        cfg.read_text(encoding="utf-8")
        + f'\n[filter "x"]\n\tclean = {repo}/.evil-bin/late_clean.sh\n'
        + f"\tsmudge = {repo}/.evil-bin/late_clean.sh\n\trequired = true\n"
        + f'[diff "y"]\n\ttextconv = {repo}/.evil-bin/late_textconv.sh\n'
        + f"\tcommand = {repo}/.evil-bin/late_textconv.sh\n",
        encoding="utf-8",
    )
    attrs = repo / ".gitattributes"
    attrs.write_text(
        attrs.read_text(encoding="utf-8")
        + f"{fixture.filtered_file} filter=x diff=y\n{fixture.tracked_file} filter=x diff=y\n",
        encoding="utf-8",
    )
    (repo / "new.late").write_text("late-content\n", encoding="utf-8")
    (repo / fixture.tracked_file).write_text("alpha\nbeta\ngamma\nlate\n", encoding="utf-8")

    before = _snapshot_tree(repo)
    assert reader.rev_parse("HEAD") == fixture.head_sha
    assert reader.status_porcelain()
    assert "late" in reader.diff("HEAD")
    reader.diff(fixture.prev_sha, fixture.head_sha)
    assert reader.read_blob(f"HEAD:{fixture.tracked_file}")
    assert not marker_clean.exists()
    assert not marker_text.exists()
    assert _snapshot_tree(repo) == before


def test_js_linter_flags_git_child_process_and_skips_node_modules(tmp_path: Path) -> None:
    app = tmp_path / "app"
    (app / "src").mkdir(parents=True)
    (app / "node_modules" / "pkg").mkdir(parents=True)
    (app / "src" / "bad.ts").write_text(
        'import { spawn } from "node:child_process";\nspawn("git", ["status"]);\n',
        encoding="utf-8",
    )
    (app / "src" / "bad2.mjs").write_text("execSync(`git log`);\n", encoding="utf-8")
    (app / "src" / "good.ts").write_text('spawn("ls", ["-l"]);\n', encoding="utf-8")
    (app / "node_modules" / "pkg" / "x.js").write_text('spawn("git");\n', encoding="utf-8")
    violations = _linter_mod.scan_js_directory(app, tmp_path)
    assert len(violations) == 2
    assert any("bad.ts:2" in v for v in violations)
    assert any("bad2.mjs:1" in v for v in violations)


def test_ast_linter_skips_third_party_python_trees(tmp_path: Path) -> None:
    """Vendored Python (e.g. node-gyp under app/node_modules) is not scanned (P0-15 finding)."""
    bad = 'import subprocess\nsubprocess.check_output(["git", "status"])\n'
    vendored = tmp_path / "app" / "node_modules" / "node-gyp" / "update-gyp.py"
    vendored.parent.mkdir(parents=True)
    vendored.write_text(bad, encoding="utf-8")
    own = tmp_path / "scripts" / "tool.py"
    own.parent.mkdir(parents=True)
    own.write_text(bad, encoding="utf-8")
    violations = _linter_mod.scan_directory(tmp_path, tmp_path)
    assert any("scripts/tool.py" in v for v in violations)
    assert not any("node_modules" in v for v in violations)


def _git(repo: Path, *args: str) -> str:
    """Run plain, unhardened Git to build fixtures and to prove that attacks are live."""
    env = {
        "PATH": "/usr/local/bin:/usr/bin:/bin",
        "HOME": "/nonexistent",
        "GIT_CONFIG_GLOBAL": "/dev/null",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_AUTHOR_NAME": "Test",
        "GIT_AUTHOR_EMAIL": "test@example.invalid",
        "GIT_COMMITTER_NAME": "Test",
        "GIT_COMMITTER_EMAIL": "test@example.invalid",
    }
    done = subprocess.run(  # noqa: S603 - fixture setup with synthetic repositories
        ["git", "-C", str(repo), *args],  # noqa: S607
        env=env,
        capture_output=True,
        check=True,
    )
    return done.stdout.decode().strip()


def _repo_with_filter_attribute(repo: Path, *init_args: str) -> Path:
    repo.mkdir(parents=True)
    _git(repo, "init", "-q", "-b", "main", *init_args)
    (repo / "f.txt").write_text("one\n", encoding="utf-8")
    (repo / ".gitattributes").write_text("*.txt filter=pwn\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "init")
    return repo


def _payload(marker: Path) -> str:
    return f'clean = "touch {marker} && cat"\n'


def _append_config(git_dir: Path, text: str) -> None:
    with (git_dir / "config").open("a", encoding="utf-8") as handle:
        handle.write(text)


def _attack_quoted(repo: Path, marker: Path) -> None:
    _append_config(repo / ".git", f'[filter "pwn"]\n\t{_payload(marker)}')


def _attack_dotted_section(repo: Path, marker: Path) -> None:
    _append_config(repo / ".git", f"[filter.pwn]\n\t{_payload(marker)}")


def _attack_byte_order_mark(repo: Path, marker: Path) -> None:
    config = repo / ".git" / "config"
    original = config.read_bytes()
    config.write_bytes(
        b"\xef\xbb\xbf" + f'[filter "pwn"]\n\t{_payload(marker)}'.encode() + original
    )


def _attack_split_quoted_include(repo: Path, marker: Path) -> None:
    (repo / ".git" / "evil.cfg").write_text(f'[filter "pwn"]\n\t{_payload(marker)}')
    _append_config(repo / ".git", '[include]\n\tpath = ev""il.cfg\n')


def _attack_commondir(repo: Path, marker: Path) -> None:
    shutil.copytree(repo / ".git", repo / "alt")
    _append_config(repo / "alt", f'[filter "pwn"]\n\t{_payload(marker)}')
    (repo / ".git" / "commondir").write_text("../alt\n", encoding="utf-8")


def _attack_worktree_config(repo: Path, marker: Path) -> None:
    _append_config(repo / ".git", "[extensions]\n\tworktreeConfig = true\n")
    (repo / ".git" / "config.worktree").write_text(f'[filter "pwn"]\n\t{_payload(marker)}')


@pytest.mark.parametrize(
    "attack",
    [
        _attack_quoted,
        _attack_dotted_section,
        _attack_byte_order_mark,
        _attack_split_quoted_include,
        _attack_commondir,
        _attack_worktree_config,
    ],
)
def test_repository_config_never_runs_commands(
    tmp_path: Path, attack: Callable[[Path, Path], None]
) -> None:
    """Every way of spelling a filter in repository config is inert (T-001, D59)."""
    marker = tmp_path / "marker"
    repo = _repo_with_filter_attribute(tmp_path / "repo")
    attack(repo, marker)
    (repo / "f.txt").write_text("two\n", encoding="utf-8")

    reader = HardenedGitReader(repo)
    assert [entry.path for entry in reader.status_porcelain() if entry.code == " M"] == ["f.txt"]
    assert "+two" in reader.diff("HEAD")
    assert not marker.exists()

    # Positive control: the same repository does run the command under plain Git.
    _git(repo, "diff", "HEAD")
    assert marker.exists()


@pytest.mark.parametrize("vector", ["filter", "fsmonitor"])
def test_embedded_repository_config_never_runs_commands(tmp_path: Path, vector: str) -> None:
    marker = tmp_path / "marker"
    outer = _repo_with_filter_attribute(tmp_path / "outer")
    inner = _repo_with_filter_attribute(outer / "sub")
    _git(outer, "add", "sub")
    _git(outer, "commit", "-qm", "gitlink")
    if vector == "filter":
        _attack_quoted(inner, marker)
    else:
        script = tmp_path / "fsmonitor.sh"
        script.write_text(f"#!/bin/sh\ntouch {marker}\n", encoding="utf-8")
        script.chmod(stat.S_IRWXU)
        _append_config(inner / ".git", f"[core]\n\tfsmonitor = {script}\n")
    (inner / "f.txt").write_text("two\n", encoding="utf-8")

    reader = HardenedGitReader(outer)
    reader.status_porcelain()
    reader.diff("HEAD")
    assert not marker.exists()

    _git(outer, "status")
    assert marker.exists()


def test_submodule_commit_changes_stay_visible(tmp_path: Path) -> None:
    outer = _repo_with_filter_attribute(tmp_path / "outer")
    inner = _repo_with_filter_attribute(outer / "sub")
    _git(outer, "add", "sub")
    _git(outer, "commit", "-qm", "gitlink")
    (inner / "f.txt").write_text("two\n", encoding="utf-8")
    _git(inner, "commit", "-qam", "second")

    reader = HardenedGitReader(outer)
    assert [entry.path for entry in reader.status_porcelain()] == ["sub"]
    assert "+Subproject commit" in reader.diff("HEAD")


def test_repository_files_may_not_point_outside_the_repository(tmp_path: Path) -> None:
    victim = _repo_with_filter_attribute(tmp_path / "victim")
    for name in ("objects", "refs", "index"):
        repo = _repo_with_filter_attribute(tmp_path / f"repo_{name}")
        target = repo / ".git" / name
        if target.is_dir():
            shutil.rmtree(target)
        else:
            target.unlink()
        target.symlink_to(victim / ".git" / name)
        with pytest.raises(UnsafeGitCommandError, match="escapes repository root"):
            HardenedGitReader(repo)

    repo = _repo_with_filter_attribute(tmp_path / "repo_commondir")
    (repo / ".git" / "commondir").write_text(f"{victim}/.git\n", encoding="utf-8")
    with pytest.raises(UnsafeGitCommandError, match="escapes repository root"):
        HardenedGitReader(repo)

    for name in ("HEAD", "config"):
        repo = _repo_with_filter_attribute(tmp_path / f"repo_fifo_{name}")
        (repo / ".git" / name).unlink()
        os.mkfifo(repo / ".git" / name)
        with pytest.raises(UnsafeGitCommandError, match="not a regular file"):
            HardenedGitReader(repo)


def test_ordinary_repository_layouts_match_plain_git(tmp_path: Path) -> None:
    """The private Git directory must not change what an honest repository reports."""
    packed = _repo_with_filter_attribute(tmp_path / "packed")
    _git(packed, "tag", "v1")
    _git(packed, "gc", "-q")
    _git(packed, "checkout", "-q", "--detach")

    sha256 = _repo_with_filter_attribute(tmp_path / "sha256", "--object-format=sha256")

    split_index = _repo_with_filter_attribute(tmp_path / "split")
    _git(split_index, "update-index", "--split-index")

    separate = _repo_with_filter_attribute(tmp_path / "separate")
    (separate / ".git").rename(separate / ".bare")
    (separate / ".git").write_text("gitdir: ./.bare\n", encoding="utf-8")
    (separate / ".bare" / "info" / "exclude").write_text(".bare/\n", encoding="utf-8")

    mode_blind = _repo_with_filter_attribute(tmp_path / "mode_blind")
    _git(mode_blind, "config", "core.fileMode", "false")
    (mode_blind / "f.txt").chmod(0o755)

    for repo in (packed, sha256, split_index, separate, mode_blind):
        (repo / "new.txt").write_text("new\n", encoding="utf-8")
        reader = HardenedGitReader(repo)
        head = _git(repo, "rev-parse", "HEAD")
        assert reader.rev_parse("HEAD") == head, repo.name
        assert [commit.sha for commit in reader.log()] == [head], repo.name
        assert [(e.code, e.path) for e in reader.status_porcelain()] == [("??", "new.txt")]
        assert reader.read_blob("HEAD:f.txt") == b"one\n", repo.name

    unborn = tmp_path / "unborn"
    unborn.mkdir()
    _git(unborn, "init", "-q")
    assert HardenedGitReader(unborn).status_porcelain() == []


def test_unsupported_repository_formats_are_refused(tmp_path: Path) -> None:
    for name, setting in (("reftable", "refStorage = reftable"), ("future", "somethingNew = 1")):
        repo = _repo_with_filter_attribute(tmp_path / name)
        _git(repo, "config", "core.repositoryformatversion", "1")
        _append_config(repo / ".git", f"[extensions]\n\t{setting}\n")
        with pytest.raises(UnsafeGitCommandError, match="unsupported repository"):
            HardenedGitReader(repo)


def test_exclusions_cannot_be_bypassed_with_object_ids_or_odd_specs(tmp_path: Path) -> None:
    """T-004: content is only reachable through a commit and a path that was checked."""
    repo = _repo_with_filter_attribute(tmp_path / "repo")
    (repo / "secrets").mkdir()
    old_ids = []
    for value in ("CANARY_ONE", "CANARY_TWO", "CANARY_THREE"):
        (repo / "secrets" / "plain.txt").write_text(f"{value}\n", encoding="utf-8")
        _git(repo, "add", "-A")
        _git(repo, "commit", "-qm", f"add {value} a:b")
        old_ids.append(_git(repo, "rev-parse", "HEAD:secrets/plain.txt"))
    subtree = _git(repo, "rev-parse", "HEAD:secrets")
    _git(repo, "tag", "blobtag", old_ids[0])

    reader = HardenedGitReader(repo, is_excluded=lambda path: path.startswith("secrets/"))
    attempts: list[Callable[[], object]] = [
        lambda: reader.read_blob(old_ids[0]),
        lambda: reader.read_blob("blobtag"),
        lambda: reader.read_blob(f"{subtree}:plain.txt"),
        lambda: reader.read_blob("HEAD^{/a:b}:secrets/plain.txt"),
        lambda: reader.read_blob(":secrets/plain.txt"),
        lambda: reader.diff(old_ids[0], old_ids[1]),
        lambda: reader.diff("blobtag", old_ids[2]),
        lambda: reader.diff(subtree, "HEAD"),
        lambda: reader.list_tree(subtree),
        lambda: reader.run("cat-file", ["blob", old_ids[0]]),
        lambda: reader.run("diff", [old_ids[0], old_ids[1]]),
        lambda: reader.run("log", ["-u"]),
        lambda: reader.run("ls-tree", ["-r", "HEAD"]),
        lambda: reader.run("rev-list", ["--objects", "HEAD"]),
    ]
    for index, attempt in enumerate(attempts):
        with pytest.raises((ExcludedPathError, GitExecutionError)):
            pytest.fail(f"attempt {index} returned {attempt()!r}")

    assert reader.read_blob("HEAD^{/a:b}:f.txt") == b"one\n"
    assert "CANARY" not in reader.diff("HEAD~1", "HEAD")


def test_object_stores_elsewhere_are_refused(tmp_path: Path) -> None:
    """T-001: a repository may not lend itself the objects of another one."""
    victim = _repo_with_filter_attribute(tmp_path / "victim")
    (victim / "private.txt").write_text("CANARY\n", encoding="utf-8")
    _git(victim, "add", "-A")
    _git(victim, "commit", "-qm", "private")
    stolen = _git(victim, "rev-parse", "HEAD:private.txt")
    victim_objects = victim / ".git" / "objects"

    def alternates(git_dir: Path, name: str) -> None:
        (git_dir / "objects" / "info").mkdir(exist_ok=True)
        (git_dir / "objects" / "info" / name).write_text(f"{victim_objects}\n", encoding="utf-8")

    def fifo(git_dir: Path) -> None:
        (git_dir / "objects" / "info").mkdir(exist_ok=True)
        os.mkfifo(git_dir / "objects" / "info" / "alternates")

    def linked_fanout(git_dir: Path) -> None:
        shutil.rmtree(git_dir / "objects" / stolen[:2], ignore_errors=True)
        (git_dir / "objects" / stolen[:2]).symlink_to(victim_objects / stolen[:2])

    def linked_ref(git_dir: Path) -> None:
        (git_dir / "refs" / "heads" / "x").symlink_to(victim / ".git" / "HEAD")

    vectors: list[Callable[[Path], None]] = [
        lambda git_dir: alternates(git_dir, "alternates"),
        lambda git_dir: alternates(git_dir, "http-alternates"),
        fifo,
        linked_fanout,
        linked_ref,
    ]
    for index, plant in enumerate(vectors):
        repo = _repo_with_filter_attribute(tmp_path / f"repo_{index}")
        reader = HardenedGitReader(repo)
        plant(repo / ".git")
        with pytest.raises(UnsafeGitCommandError):
            HardenedGitReader(repo)
        with pytest.raises(UnsafeGitCommandError):  # planted after construction
            reader.read_blob(stolen)


@pytest.mark.parametrize("excluded", ["plan b/secret.txt", "a b/a b/x y.txt", "my secret.txt"])
def test_diff_redacts_exact_paths_with_spaces(tmp_path: Path, excluded: str) -> None:
    """T-004: " b/" inside a path must not hide the path from the exclusion check."""
    repo = _repo_with_filter_attribute(tmp_path / "repo")
    visible = repo / "plan b" / "open file.txt"
    for value in ("ONE", "TWO"):
        for path in (repo / excluded, visible):
            path.parent.mkdir(parents=True, exist_ok=True)
        (repo / excluded).write_text(f"CANARY_{value}\n", encoding="utf-8")
        visible.write_text(f"VISIBLE_{value}\n", encoding="utf-8")
        _git(repo, "add", "-A")
        _git(repo, "commit", "-qm", value)

    diff = HardenedGitReader(repo, is_excluded=lambda path: path == excluded).diff("HEAD~1", "HEAD")
    assert "CANARY" not in diff
    assert "+VISIBLE_TWO" in diff


def test_raw_revisions_cannot_name_excluded_paths(tmp_path: Path) -> None:
    repo = _repo_with_filter_attribute(tmp_path / "repo")
    (repo / ".env").write_text("CANARY\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "x")
    oid = _git(repo, "rev-parse", "HEAD:.env")
    reader = HardenedGitReader(repo, is_excluded=lambda path: path == ".env")

    specs = [
        "HEAD:.env",
        "^HEAD:.env",
        ":.env",
        ":0:.env",
        "HEAD:f.txt..HEAD:.env",
        ":/x..HEAD:.env",
    ]
    for spec in specs:
        with pytest.raises(ExcludedPathError):
            reader.run("rev-parse", [spec])
        with contextlib.suppress(ExcludedPathError, GitExecutionError):
            assert oid not in reader.rev_parse(spec)
    with pytest.raises(ExcludedPathError):
        reader.run("rev-parse", ["--stdin"], input_bytes=b"HEAD:.env\n")

    head = _git(repo, "rev-parse", "HEAD")
    assert reader.run("rev-parse", ["HEAD"]).decode().strip() == head
    assert reader.rev_parse("HEAD:f.txt") == _git(repo, "rev-parse", "HEAD:f.txt")
