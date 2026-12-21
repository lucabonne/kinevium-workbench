#!/usr/bin/env python3
"""AST linter enforcing kinevium_agent apt-only and compat isolation rules (D30, D60).

Fails if:
- Any module outside ``compat/`` imports ``websockets`` or ``cryptography``.
- Inside ``compat/``, ``websockets`` is imported outside ``ws.py`` or ``cryptography`` is
  imported outside ``crypto.py``.
- Any module anywhere in ``kinevium_agent`` imports known pip-only packages.
"""

from __future__ import annotations

import argparse
import ast
import sys
from dataclasses import dataclass
from pathlib import Path

COMPAT_DIR_NAME = "compat"
COMPAT_MODULE_OWNERS: dict[str, str] = {
    "websockets": "ws.py",
    "cryptography": "crypto.py",
}
PIP_ONLY_PACKAGES: frozenset[str] = frozenset(
    {
        "aiohttp",
        "httpx",
        "pydantic",
        "qrcode",
        "requests",
        "typing_extensions",
    }
)


@dataclass(frozen=True)
class ImportViolation:
    """Single disallowed import discovered by AST inspection."""

    path: Path
    line: int
    module: str
    reason: str


def _top_level(name: str) -> str:
    return name.split(".", 1)[0]


def _check_module_name(
    path: Path,
    rel_parts: tuple[str, ...],
    line: int,
    raw_name: str,
) -> ImportViolation | None:
    top = _top_level(raw_name)
    if top in PIP_ONLY_PACKAGES:
        return ImportViolation(
            path=path,
            line=line,
            module=raw_name,
            reason=f"pip-only package '{top}' is forbidden in kinevium_agent (design D30)",
        )
    owner = COMPAT_MODULE_OWNERS.get(top)
    if owner is None:
        return None
    in_compat_owner = (
        len(rel_parts) == 2 and rel_parts[0] == COMPAT_DIR_NAME and rel_parts[1] == owner
    )
    if not in_compat_owner:
        return ImportViolation(
            path=path,
            line=line,
            module=raw_name,
            reason=(
                f"'{top}' may only be imported in compat/{owner}, "
                "never directly elsewhere in kinevium_agent (design D60)"
            ),
        )
    return None


def _extract_dynamic_import_target(node: ast.Call) -> str | None:
    func = node.func
    is_dunder_import = isinstance(func, ast.Name) and func.id == "__import__"
    is_import_module = (
        isinstance(func, ast.Attribute)
        and func.attr == "import_module"
        and isinstance(func.value, ast.Name)
        and func.value.id == "importlib"
    )
    if not (is_dunder_import or is_import_module):
        return None
    if not node.args:
        return None
    first = node.args[0]
    if isinstance(first, ast.Constant) and isinstance(first.value, str):
        return first.value
    return None


def scan_agent_tree(root: Path) -> list[ImportViolation]:
    """Scan all Python files under ``root`` and return disallowed import violations."""
    resolved_root = root.resolve()
    if not resolved_root.exists():
        raise FileNotFoundError(f"Agent source directory does not exist: {resolved_root}")

    violations: list[ImportViolation] = []
    for py_file in sorted(resolved_root.rglob("*.py")):
        rel_parts = py_file.relative_to(resolved_root).parts
        source = py_file.read_text(encoding="utf-8")
        tree = ast.parse(source, filename=str(py_file))

        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    violation = _check_module_name(py_file, rel_parts, node.lineno, alias.name)
                    if violation is not None:
                        violations.append(violation)
            elif isinstance(node, ast.ImportFrom):
                if node.level == 0 and node.module:
                    violation = _check_module_name(py_file, rel_parts, node.lineno, node.module)
                    if violation is not None:
                        violations.append(violation)
            elif isinstance(node, ast.Call):
                target = _extract_dynamic_import_target(node)
                if target is not None:
                    violation = _check_module_name(py_file, rel_parts, node.lineno, target)
                    if violation is not None:
                        violations.append(violation)

    return violations


def main(argv: list[str] | None = None) -> int:
    default_root = (
        Path(__file__).resolve().parents[1] / "core" / "kinevium_agent" / "kinevium_agent"
    )
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "root",
        nargs="?",
        type=Path,
        default=default_root,
        help="Path to kinevium_agent Python package directory",
    )
    args = parser.parse_args(argv)

    violations = scan_agent_tree(args.root)
    if violations:
        for item in violations:
            print(f"{item.path}:{item.line}: {item.module}: {item.reason}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
