"""Deterministic, seeded manifest for the ``mixed_robot_ws`` fixture (P0-03, E03).

The manifest is derived purely from files committed in the fixture workspace
(``expected_observations.yaml``, ``package.xml``, launch files, interface files)
plus an integer seed. It contains nothing run-local: no timestamps, PIDs or
absolute paths. Output is canonical JSON (sorted keys, LF newlines), so
generating twice with the same seed is byte-identical.

Usage::

    python -m kinevium_core.fixture_manifest --seed 20261221 \
        --output examples/mixed_robot_ws/fixture_manifest.json
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

import yaml

DEFAULT_SEED = 20261221
MANIFEST_SCHEMA_VERSION = 1
MANIFEST_FILENAME = "fixture_manifest.json"

_LAUNCH_REF_RE = re.compile(r"[A-Za-z0-9_]+\.launch\.(?:py|xml|yaml)")
_DOMAIN_RE = re.compile(r"ROS_DOMAIN_ID[\"']?\s*[:=,]\s*[\"']?(\d+)")
_LAUNCH_FORMATS = {".py": "python", ".xml": "xml", ".yaml": "yaml"}


def fixture_root_from_repo(repo_root: Path) -> Path:
    return repo_root / "examples" / "mixed_robot_ws"


def _sha256_file(path: Path) -> str:
    """Hash file content with CRLF normalised so checkouts agree across platforms."""
    data = path.read_bytes().replace(b"\r\n", b"\n")
    return hashlib.sha256(data).hexdigest()


def _rel(path: Path, root: Path) -> str:
    return path.relative_to(root).as_posix()


def _package_info(package_xml: Path) -> dict[str, Any]:
    tree = ET.parse(package_xml)  # noqa: S314  (trusted, repo-local fixture file)
    root = tree.getroot()
    name = (root.findtext("name") or "").strip()
    build_type = ""
    export = root.find("export")
    if export is not None:
        build_type = (export.findtext("build_type") or "").strip()
    deps = sorted(
        {
            (el.text or "").strip()
            for tag in ("depend", "build_depend", "exec_depend", "buildtool_depend")
            for el in root.findall(tag)
            if (el.text or "").strip()
        }
    )
    return {
        "name": name,
        "version": (root.findtext("version") or "").strip(),
        "license": (root.findtext("license") or "").strip(),
        "build_type": build_type,
        "dependencies": deps,
    }


def _source_files(root: Path) -> list[Path]:
    return sorted(
        p
        for p in (root / "src").rglob("*")
        if p.is_file() and "__pycache__" not in p.parts and p.suffix != ".pyc"
    )


def _launch_files(root: Path) -> list[Path]:
    return sorted(
        p
        for p in _source_files(root)
        if p.name.endswith((".launch.py", ".launch.xml", ".launch.yaml"))
    )


def _launch_entry(path: Path, root: Path, all_launch: dict[str, Path]) -> dict[str, Any]:
    text = path.read_text(encoding="utf-8")
    includes = sorted(
        {ref for ref in _LAUNCH_REF_RE.findall(text) if ref in all_launch and ref != path.name}
    )
    domains = sorted({int(m) for m in _DOMAIN_RE.findall(text)})
    return {
        "path": _rel(path, root),
        "format": _LAUNCH_FORMATS[path.suffix],
        "sha256": _sha256_file(path),
        "includes": [_rel(all_launch[ref], root) for ref in includes],
        "cross_format_includes": [
            _rel(all_launch[ref], root)
            for ref in includes
            if _LAUNCH_FORMATS[all_launch[ref].suffix] != _LAUNCH_FORMATS[path.suffix]
        ],
        "ros_domain_ids": domains,
    }


def _scenario_id(seed: int, fault_id: str) -> str:
    return hashlib.sha256(f"{seed}:{fault_id}".encode()).hexdigest()[:12]


def _include_tree(entries: list[dict[str, Any]], roots: list[str]) -> dict[str, Any]:
    by_path = {e["path"]: e for e in entries}

    def walk(path: str, seen: tuple[str, ...]) -> dict[str, Any]:
        children = [
            walk(child, (*seen, path)) for child in by_path[path]["includes"] if child not in seen
        ]
        return {"path": path, "format": by_path[path]["format"], "includes": children}

    return {"roots": [walk(r, ()) for r in roots]}


def build_manifest(fixture_root: Path, seed: int = DEFAULT_SEED) -> dict[str, Any]:
    """Build the canonical manifest dict for the fixture at ``fixture_root``."""
    obs_path = fixture_root / "expected_observations.yaml"
    obs = yaml.safe_load(obs_path.read_text(encoding="utf-8"))

    packages = []
    for pkg_xml in sorted((fixture_root / "src").glob("*/package.xml")):
        info = _package_info(pkg_xml)
        info["path"] = _rel(pkg_xml.parent, fixture_root)
        info["package_xml_sha256"] = _sha256_file(pkg_xml)
        packages.append(info)
    packages.sort(key=lambda p: str(p["name"]))

    launch_paths = _launch_files(fixture_root)
    all_launch = {p.name: p for p in launch_paths}
    launch_entries = [_launch_entry(p, fixture_root, all_launch) for p in launch_paths]
    included = {c for e in launch_entries for c in e["includes"]}
    roots = sorted(e["path"] for e in launch_entries if e["path"] not in included)

    interfaces = sorted(
        (
            {"path": _rel(p, fixture_root), "sha256": _sha256_file(p)}
            for p in _source_files(fixture_root)
            if p.suffix in {".msg", ".srv", ".action"}
        ),
        key=lambda d: str(d["path"]),
    )

    sources = sorted(
        (
            {"path": _rel(p, fixture_root), "sha256": _sha256_file(p)}
            for p in _source_files(fixture_root)
        ),
        key=lambda d: str(d["path"]),
    )

    nodes = sorted(
        (
            {
                "fqn": n["fqn"],
                "package": n["package"],
                "executable": n.get("executable"),
                "plugin": n.get("plugin"),
                "kind": n["kind"],
                "language": n["language"],
                "container": n.get("container"),
                "launch_source": n["launch_source"],
                "publishers": sorted(n.get("publishers", []), key=lambda e: str(e["topic"])),
                "subscribers": sorted(n.get("subscribers", []), key=lambda e: str(e["topic"])),
                "services": sorted(n.get("services", []), key=lambda e: str(e["name"])),
            }
            for n in obs["nodes"]
        ),
        key=lambda d: str(d["fqn"]),
    )

    faults = sorted(
        (
            {
                "id": f["id"],
                "scenario_id": _scenario_id(seed, f["id"]),
                "summary": f["summary"],
                "expected_checks": sorted(f.get("expected_checks", [])),
                "expect_no_warning": bool(f.get("expect_no_warning", False)),
                "expect_separate_runtime_instances": bool(
                    f.get("expect_separate_runtime_instances", False)
                ),
                "trigger": f.get("trigger", {}),
                "subjects": f.get("subjects", {}),
                "reproduction_command": " ".join(str(f["reproduction_command"]).split()),
            }
            for f in obs["faults"]
        ),
        key=lambda d: str(d["id"]),
    )

    content_digest = hashlib.sha256(
        json.dumps(
            [sources, obs_path.name, _sha256_file(obs_path)], sort_keys=True, separators=(",", ":")
        ).encode()
    ).hexdigest()

    return {
        "schema_version": MANIFEST_SCHEMA_VERSION,
        "fixture_name": obs["fixture_name"],
        "seed": seed,
        "manifest_id": hashlib.sha256(f"{seed}:{content_digest}".encode()).hexdigest()[:16],
        "expected_observations_sha256": _sha256_file(obs_path),
        "supported_distros": sorted(obs.get("supported_distros", [])),
        "supported_architectures": sorted(obs.get("supported_architectures", [])),
        "packages": packages,
        "interfaces": interfaces,
        "launch": {
            "files": launch_entries,
            "entry_points": roots,
            "include_tree": _include_tree(launch_entries, roots),
        },
        "expected_graph": {
            "nodes": nodes,
            "topics": sorted(obs.get("topics", []), key=lambda t: str(t["name"])),
            "services": sorted(obs.get("services", []), key=lambda s: str(s["name"])),
        },
        "faults": faults,
        "sources": sources,
    }


def render_manifest(manifest: dict[str, Any]) -> str:
    """Canonical serialisation: sorted keys, 2-space indent, LF, trailing newline."""
    return json.dumps(manifest, indent=2, sort_keys=True, ensure_ascii=True) + "\n"


def generate(fixture_root: Path, seed: int = DEFAULT_SEED) -> str:
    return render_manifest(build_manifest(fixture_root, seed))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0] if __doc__ else None)
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument(
        "--fixture-root",
        type=Path,
        default=Path("examples/mixed_robot_ws"),
        help="Path to the mixed_robot_ws fixture (default: examples/mixed_robot_ws).",
    )
    parser.add_argument("--output", type=Path, help="Write here instead of stdout.")
    parser.add_argument(
        "--check", action="store_true", help="Exit 1 if --output differs from fresh output."
    )
    args = parser.parse_args(argv)

    rendered = generate(args.fixture_root, args.seed)
    if args.check:
        if args.output is None:
            parser.error("--check requires --output")
        current = args.output.read_text(encoding="utf-8") if args.output.is_file() else ""
        if current != rendered:
            sys.stderr.write(f"{args.output} is out of date; regenerate it.\n")
            return 1
        return 0
    if args.output is not None:
        args.output.write_text(rendered, encoding="utf-8", newline="\n")
    else:
        sys.stdout.write(rendered)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
