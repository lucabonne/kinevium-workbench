#!/usr/bin/env python3
"""AST-based linter forbidding direct Git subprocess calls outside git_safe (design §5.1.1).

Scans Python sources under ``core/`` and ``scripts/`` and, under ``app/``, JavaScript/TypeScript
sources (``.ts``, ``.mjs``, ``.cjs``, ``.js``, ``.svelte``; ``node_modules``/``dist`` skipped) for
``child_process`` calls whose command is ``git``. Python scan excludes:
- ``core/kinevium_core/kinevium_core/git_safe/wrapper.py``
- any file under a ``test/`` directory
- third-party or generated trees: ``node_modules``, ``dist``, ``build``, ``install``,
  ``.venv``, ``.claude``
"""

from __future__ import annotations

import ast
import re
import sys
from collections.abc import Sequence
from pathlib import Path

_GIT_TOKEN_RE = re.compile(r"(?<![A-Za-z0-9_-])git(?:\.exe)?(?![A-Za-z0-9_-])")
_GIT_VAR_NAMES: frozenset[str] = frozenset(
    {"git", "git_bin", "git_exe", "git_executable", "git_cmd", "git_command", "git_path"}
)

_SUBPROCESS_ATTRS: frozenset[str] = frozenset(
    {"run", "Popen", "check_output", "check_call", "call"}
)
_ASYNCIO_SUBPROCESS_ATTRS: frozenset[str] = frozenset(
    {"create_subprocess_exec", "create_subprocess_shell"}
)
_OS_SUBPROCESS_ATTRS: frozenset[str] = frozenset({"system", "popen"})

_JS_SUFFIXES: frozenset[str] = frozenset({".ts", ".mjs", ".cjs", ".js", ".svelte"})
_JS_SKIP_DIRS: frozenset[str] = frozenset({"node_modules", "dist"})
_PY_SKIP_DIRS: frozenset[str] = frozenset(
    {"node_modules", "dist", "build", "install", ".venv", ".claude"}
)
_JS_CHILD_PROCESS_CALL_RE = re.compile(
    r"""\b(?P<fn>execFileSync|execFile|spawnSync|spawn|execSync|exec|fork)\s*"""
    r"""(?:<[^>()]*>)?\(\s*(?:\[\s*)?(?P<q>['"`])(?P<cmd>(?:(?!(?P=q)).)*)(?P=q)""",
    re.DOTALL,
)
_JS_SHELL_FNS: frozenset[str] = frozenset({"exec", "execSync"})

_ALLOWED_WRAPPER_REL = Path("core/kinevium_core/kinevium_core/git_safe/wrapper.py")


def _string_references_git(value: str, *, is_shell: bool) -> bool:
    if is_shell:
        return bool(_GIT_TOKEN_RE.search(value))
    stripped = value.strip()
    if stripped in ("git", "git.exe"):
        return True
    basename = Path(stripped.replace("\\", "/")).name
    if basename in ("git", "git.exe"):
        return True
    return bool(_GIT_TOKEN_RE.search(stripped))


def _is_git_variable_name(name: str) -> bool:
    lower = name.lower()
    return (
        lower in _GIT_VAR_NAMES
        or lower.endswith("_git")
        or lower.endswith("_git_cmd")
        or lower.startswith("git_cmd")
    )


def _extract_string_parts(node: ast.AST) -> list[str]:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return [node.value]
    if isinstance(node, ast.JoinedStr):
        parts: list[str] = []
        for item in node.values:
            if isinstance(item, ast.Constant) and isinstance(item.value, str):
                parts.append(item.value)
        return parts
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        return _extract_string_parts(node.left) + _extract_string_parts(node.right)
    return []


def _node_references_git(
    node: ast.AST,
    env_bindings: dict[str, ast.AST],
    *,
    is_shell: bool,
    seen: set[str] | None = None,
) -> bool:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return _string_references_git(node.value, is_shell=is_shell)

    if isinstance(node, ast.JoinedStr):
        joined = " ".join(_extract_string_parts(node))
        if _string_references_git(joined, is_shell=True):
            return True
        for item in node.values:
            if isinstance(item, ast.FormattedValue) and _node_references_git(
                item.value, env_bindings, is_shell=True, seen=seen
            ):
                return True
        return False

    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        return _node_references_git(
            node.left, env_bindings, is_shell=is_shell, seen=seen
        ) or _node_references_git(node.right, env_bindings, is_shell=is_shell, seen=seen)

    if isinstance(node, (ast.List, ast.Tuple)):
        return any(
            _node_references_git(elt, env_bindings, is_shell=is_shell, seen=seen)
            for elt in node.elts
        )

    if isinstance(node, ast.Name):
        if _is_git_variable_name(node.id):
            return True
        visited = set() if seen is None else set(seen)
        if node.id in visited:
            return False
        visited.add(node.id)
        bound = env_bindings.get(node.id)
        if bound is not None:
            return _node_references_git(bound, env_bindings, is_shell=is_shell, seen=visited)

    return False


class _GitSubprocessVisitor(ast.NodeVisitor):
    """AST visitor detecting direct Git subprocess invocations."""

    def __init__(self, filename: str) -> None:
        self._filename = filename
        self.violations: list[str] = []
        self._module_aliases: dict[str, str] = {}
        self._func_aliases: dict[str, str] = {}
        self._bindings: dict[str, ast.AST] = {}

    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            if alias.name in ("subprocess", "asyncio", "os"):
                self._module_aliases[alias.asname or alias.name] = alias.name
        self.generic_visit(node)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        mod = node.module
        if mod == "subprocess":
            for alias in node.names:
                if alias.name in _SUBPROCESS_ATTRS:
                    self._func_aliases[alias.asname or alias.name] = f"subprocess.{alias.name}"
        elif mod == "asyncio":
            for alias in node.names:
                if alias.name in _ASYNCIO_SUBPROCESS_ATTRS:
                    self._func_aliases[alias.asname or alias.name] = f"asyncio.{alias.name}"
        elif mod == "os":
            for alias in node.names:
                if alias.name in _OS_SUBPROCESS_ATTRS:
                    self._func_aliases[alias.asname or alias.name] = f"os.{alias.name}"
        self.generic_visit(node)

    def visit_Assign(self, node: ast.Assign) -> None:
        for target in node.targets:
            if isinstance(target, ast.Name):
                self._bindings[target.id] = node.value
        self.generic_visit(node)

    def visit_AnnAssign(self, node: ast.AnnAssign) -> None:
        if isinstance(node.target, ast.Name) and node.value is not None:
            self._bindings[node.target.id] = node.value
        self.generic_visit(node)

    def _resolve_call_name(self, func: ast.expr) -> str | None:
        if isinstance(func, ast.Name):
            return self._func_aliases.get(func.id)
        if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
            mod = self._module_aliases.get(func.value.id)
            if mod == "subprocess" and func.attr in _SUBPROCESS_ATTRS:
                return f"subprocess.{func.attr}"
            if mod == "asyncio" and func.attr in _ASYNCIO_SUBPROCESS_ATTRS:
                return f"asyncio.{func.attr}"
            if mod == "os" and func.attr in _OS_SUBPROCESS_ATTRS:
                return f"os.{func.attr}"
        return None

    def visit_Call(self, node: ast.Call) -> None:
        resolved = self._resolve_call_name(node.func)
        if resolved is not None:
            self._check_subprocess_call(node, resolved)
        self.generic_visit(node)

    def _check_subprocess_call(self, node: ast.Call, call_name: str) -> None:
        shell_kw = any(
            kw.arg == "shell" and isinstance(kw.value, ast.Constant) and bool(kw.value.value)
            for kw in node.keywords
        )
        is_shell = shell_kw or call_name in (
            "asyncio.create_subprocess_shell",
            "os.system",
            "os.popen",
        )

        cmd_nodes: list[ast.AST] = []
        if call_name == "asyncio.create_subprocess_exec":
            cmd_nodes.extend(node.args)
        else:
            if node.args:
                cmd_nodes.append(node.args[0])
            for kw in node.keywords:
                if kw.arg == "args":
                    cmd_nodes.append(kw.value)

        for cmd_node in cmd_nodes:
            if _node_references_git(cmd_node, self._bindings, is_shell=is_shell):
                self.violations.append(
                    f"{self._filename}:{node.lineno}: "
                    f"forbidden direct Git subprocess call via {call_name} "
                    "(use kinevium_core.git_safe.HardenedGitReader instead)"
                )
                return


def scan_source(source: str, filename: str) -> list[str]:
    """Scan a single Python source string for forbidden direct Git subprocess calls."""
    tree = ast.parse(source, filename=filename)
    visitor = _GitSubprocessVisitor(filename)
    visitor.visit(tree)
    return visitor.violations


def scan_js_source(source: str, filename: str) -> list[str]:
    """Flag ``child_process`` calls (spawn/exec/execFile...) whose command is ``git``."""
    violations: list[str] = []
    for match in _JS_CHILD_PROCESS_CALL_RE.finditer(source):
        fn = match.group("fn")
        if _string_references_git(match.group("cmd"), is_shell=fn in _JS_SHELL_FNS):
            lineno = source.count("\n", 0, match.start()) + 1
            violations.append(
                f"{filename}:{lineno}: forbidden direct Git child_process call via {fn} "
                "(Git must go through the core HardenedGitReader)"
            )
    return violations


def scan_js_directory(target_dir: Path, repo_root: Path) -> list[str]:
    """Recursively scan JS/TS/Svelte files under ``target_dir``."""
    violations: list[str] = []
    if not target_dir.exists():
        return violations
    for path in sorted(target_dir.rglob("*")):
        if path.suffix not in _JS_SUFFIXES or not path.is_file():
            continue
        if _JS_SKIP_DIRS & set(path.relative_to(target_dir).parts):
            continue
        try:
            display = str(path.resolve().relative_to(repo_root.resolve()))
        except ValueError:
            display = str(path)
        violations.extend(scan_js_source(path.read_text(encoding="utf-8"), display))
    return violations


def _is_excluded_path(path: Path, repo_root: Path) -> bool:
    try:
        rel = path.resolve().relative_to(repo_root.resolve())
    except ValueError:
        rel = path
    if rel == _ALLOWED_WRAPPER_REL:
        return True
    # Third-party and generated trees (e.g. node-gyp's Python under app/node_modules after
    # `pnpm install`) are not KINEVIUM code and must not fail the repository scan.
    return "test" in rel.parts or bool(_PY_SKIP_DIRS & set(rel.parts))


def scan_directory(target_dir: Path, repo_root: Path) -> list[str]:
    """Recursively scan Python files under ``target_dir``."""
    violations: list[str] = []
    if not target_dir.exists():
        return violations
    for py_file in sorted(target_dir.rglob("*.py")):
        if _is_excluded_path(py_file, repo_root):
            continue
        source = py_file.read_text(encoding="utf-8")
        try:
            display = str(py_file.resolve().relative_to(repo_root.resolve()))
        except ValueError:
            display = str(py_file)
        violations.extend(scan_source(source, display))
    return violations


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point returning 0 when clean and 1 when violations are found."""
    repo_root = Path(__file__).resolve().parent.parent
    raw_args = list(sys.argv[1:] if argv is None else argv)
    targets = (
        [Path(arg) for arg in raw_args]
        if raw_args
        else [repo_root / "core", repo_root / "scripts", repo_root / "app"]
    )

    violations: list[str] = []
    for target in targets:
        if target.is_file():
            text = target.read_text(encoding="utf-8")
            if target.suffix in _JS_SUFFIXES:
                violations.extend(scan_js_source(text, str(target)))
            elif not _is_excluded_path(target, repo_root):
                violations.extend(scan_source(text, str(target)))
        else:
            violations.extend(scan_directory(target, repo_root))
            violations.extend(scan_js_directory(target, repo_root))

    for violation in violations:
        print(violation, file=sys.stderr)
    return 1 if violations else 0


if __name__ == "__main__":
    raise SystemExit(main())
