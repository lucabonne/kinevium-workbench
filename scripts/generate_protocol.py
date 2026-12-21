#!/usr/bin/env python3
"""Generate deterministic JSON Schemas and strict TypeScript types from Pydantic models.

Usage:
    python3 scripts/generate_protocol.py [--output-dir DIR] [--check]

Outputs (relative to --output-dir, defaulting to repository root):
    schemas/system_model.schema.json
    schemas/protocol.schema.json
    app/src/lib/protocol.ts
"""

from __future__ import annotations

import argparse
import difflib
import json
import re
import sys
from pathlib import Path
from typing import Any

from pydantic import TypeAdapter

JSON_SCHEMA_DRAFT = "https://json-schema.org/draft/2020-12/schema"
_IDENT_RE = re.compile(r"^[A-Za-z_$][A-Za-z0-9_$]*$")
_REPO_ROOT = Path(__file__).resolve().parent.parent


def _ensure_core_importable() -> None:
    core_src = str(_REPO_ROOT / "core" / "kinevium_core")
    if core_src not in sys.path:
        sys.path.insert(0, core_src)


def _format_json(data: dict[str, Any]) -> str:
    return json.dumps(data, indent=2, sort_keys=True) + "\n"


def _ensure_discriminator_required(union_schema: dict[str, Any], defs: dict[str, Any]) -> None:
    """Ensure every discriminated union variant marks the discriminator field required."""
    discriminator = union_schema.get("discriminator")
    if not isinstance(discriminator, dict):
        return
    prop_name = discriminator.get("propertyName")
    mapping = discriminator.get("mapping")
    if not isinstance(prop_name, str) or not isinstance(mapping, dict):
        return
    for ref in mapping.values():
        if not isinstance(ref, str) or not ref.startswith("#/$defs/"):
            continue
        def_name = ref[len("#/$defs/") :]
        target = defs.get(def_name)
        if not isinstance(target, dict):
            continue
        required: list[str] = list(target.get("required", []))
        if prop_name not in required:
            required.append(prop_name)
            target["required"] = sorted(required)


def _merge_defs(dest: dict[str, Any], source: dict[str, Any], label: str) -> None:
    for name, schema in source.items():
        if name in dest and dest[name] != schema:
            raise ValueError(f"Conflicting $defs entry {name!r} while merging {label}")
        dest[name] = schema


def build_schemas() -> tuple[dict[str, Any], dict[str, Any], str, int]:
    """Build deterministic SystemModel and Protocol JSON Schemas."""
    _ensure_core_importable()
    from kinevium_core.model import MODEL_SCHEMA_VERSION, SystemModel
    from kinevium_core.protocol import PROTOCOL_VERSION, AppToCoreMessage, CoreToAppMessage

    system_model_schema = SystemModel.model_json_schema()
    system_model_schema["$schema"] = JSON_SCHEMA_DRAFT
    system_model_schema["x-model-schema-version"] = MODEL_SCHEMA_VERSION

    core_to_app_raw = TypeAdapter(CoreToAppMessage).json_schema(ref_template="#/$defs/{model}")
    app_to_core_raw = TypeAdapter(AppToCoreMessage).json_schema(ref_template="#/$defs/{model}")

    merged_defs: dict[str, Any] = {}
    core_defs = core_to_app_raw.pop("$defs", {})
    app_defs = app_to_core_raw.pop("$defs", {})
    _merge_defs(merged_defs, core_defs, "CoreToAppMessage")
    _merge_defs(merged_defs, app_defs, "AppToCoreMessage")

    _ensure_discriminator_required(core_to_app_raw, merged_defs)
    _ensure_discriminator_required(app_to_core_raw, merged_defs)

    merged_defs["CoreToAppMessage"] = core_to_app_raw
    merged_defs["AppToCoreMessage"] = app_to_core_raw

    protocol_schema: dict[str, Any] = {
        "$schema": JSON_SCHEMA_DRAFT,
        "$defs": merged_defs,
        "oneOf": [
            {"$ref": "#/$defs/AppToCoreMessage"},
            {"$ref": "#/$defs/CoreToAppMessage"},
        ],
        "title": "KineviumProtocol",
        "x-model-schema-version": MODEL_SCHEMA_VERSION,
        "x-protocol-version": PROTOCOL_VERSION,
    }
    return system_model_schema, protocol_schema, PROTOCOL_VERSION, MODEL_SCHEMA_VERSION


def _ts_literal(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, str):
        escaped = (
            value.replace("\\", "\\\\")
            .replace("'", "\\'")
            .replace("\n", "\\n")
            .replace("\r", "\\r")
        )
        return f"'{escaped}'"
    return json.dumps(value, sort_keys=True)


def _ts_prop_key(name: str) -> str:
    if _IDENT_RE.match(name):
        return name
    return _ts_literal(name)


def _dedupe_union(members: list[str]) -> str:
    seen: list[str] = []
    has_null = False
    for member in members:
        if member == "null":
            has_null = True
            continue
        if member not in seen:
            seen.append(member)
    if has_null:
        seen.append("null")
    return " | ".join(seen) if seen else "unknown"


def _schema_to_ts(schema: dict[str, Any], indent: int = 0) -> str:
    if "$ref" in schema:
        ref = schema["$ref"]
        if isinstance(ref, str) and ref.startswith("#/$defs/"):
            return ref[len("#/$defs/") :]
        return "unknown"

    if "const" in schema:
        return _ts_literal(schema["const"])

    if "enum" in schema and isinstance(schema["enum"], list):
        sorted_vals = sorted(
            schema["enum"], key=lambda v: (type(v).__name__, json.dumps(v, sort_keys=True))
        )
        return _dedupe_union([_ts_literal(v) for v in sorted_vals])

    for union_key in ("anyOf", "oneOf"):
        if union_key in schema and isinstance(schema[union_key], list):
            parts = [_schema_to_ts(sub, indent) for sub in schema[union_key]]
            return _dedupe_union(parts)

    schema_type = schema.get("type")
    if isinstance(schema_type, list):
        parts = [_schema_to_ts({"type": t}, indent) for t in schema_type]
        return _dedupe_union(parts)

    if schema_type == "string":
        return "string"
    if schema_type in ("integer", "number"):
        return "number"
    if schema_type == "boolean":
        return "boolean"
    if schema_type == "null":
        return "null"
    if schema_type == "array":
        items = schema.get("items")
        if isinstance(items, dict):
            item_ts = _schema_to_ts(items, indent)
            if "|" in item_ts and not item_ts.startswith("{"):
                return f"({item_ts})[]"
            return f"{item_ts}[]"
        return "unknown[]"
    if schema_type == "object" or "properties" in schema:
        props = schema.get("properties")
        additional = schema.get("additionalProperties")
        if isinstance(props, dict) and props:
            required = set(schema.get("required", []))
            pad = "  " * (indent + 1)
            close_pad = "  " * indent
            lines: list[str] = ["{"]
            for key in sorted(props):
                opt = "" if key in required else "?"
                prop_ts = _schema_to_ts(props[key], indent + 1)
                lines.append(f"{pad}{_ts_prop_key(key)}{opt}: {prop_ts};")
            if isinstance(additional, dict):
                lines.append(f"{pad}[key: string]: {_schema_to_ts(additional, indent + 1)};")
            lines.append(f"{close_pad}}}")
            return "\n".join(lines)
        if isinstance(additional, dict):
            return f"Record<string, {_schema_to_ts(additional, indent)}>"
        return "Record<string, unknown>"

    return "unknown"


def _render_typescript(
    protocol_schema: dict[str, Any],
    protocol_version: str,
    model_schema_version: int,
) -> str:
    defs: dict[str, Any] = protocol_schema["$defs"]
    union_names = {"AppToCoreMessage", "CoreToAppMessage"}

    lines: list[str] = [
        "/* Generated by scripts/generate_protocol.py — do not edit manually. */",
        "",
        f"export const PROTOCOL_VERSION = {_ts_literal(protocol_version)} as const;",
        f"export const MODEL_SCHEMA_VERSION = {model_schema_version} as const;",
        "",
    ]

    for name in sorted(defs):
        if name in union_names:
            continue
        schema = defs[name]
        if schema.get("type") == "object" or "properties" in schema:
            props = schema.get("properties", {})
            required = set(schema.get("required", []))
            lines.append(f"export interface {name} {{")
            for prop_name in sorted(props):
                opt = "" if prop_name in required else "?"
                prop_ts = _schema_to_ts(props[prop_name], indent=1)
                lines.append(f"  {_ts_prop_key(prop_name)}{opt}: {prop_ts};")
            lines.append("}")
            lines.append("")
        else:
            lines.append(f"export type {name} = {_schema_to_ts(schema)};")
            lines.append("")

    for union_name in sorted(union_names):
        union_schema = defs[union_name]
        members = sorted(_schema_to_ts(sub) for sub in union_schema.get("oneOf", []))
        joined = "\n  | ".join(members)
        lines.append(f"export type {union_name} =\n  | {joined};")
        lines.append("")

    lines.append("export type ProtocolMessage = AppToCoreMessage | CoreToAppMessage;")
    lines.append("")
    return "\n".join(lines)


def render_artifacts() -> dict[Path, str]:
    """Return mapping of relative output paths to generated file contents."""
    system_model_schema, protocol_schema, protocol_version, model_schema_version = build_schemas()
    ts_source = _render_typescript(protocol_schema, protocol_version, model_schema_version)
    return {
        Path("schemas/system_model.schema.json"): _format_json(system_model_schema),
        Path("schemas/protocol.schema.json"): _format_json(protocol_schema),
        Path("app/src/lib/protocol.ts"): ts_source,
    }


def write_or_check(output_dir: Path, check: bool) -> int:
    """Write generated artifacts to output_dir, or verify zero drift when check=True."""
    artifacts = render_artifacts()
    if check:
        drifted = False
        for rel_path, expected in sorted(artifacts.items()):
            target = output_dir / rel_path
            if not target.exists():
                print(f"MISSING: {rel_path}", file=sys.stderr)
                drifted = True
                continue
            actual = target.read_text(encoding="utf-8")
            if actual != expected:
                diff = list(
                    difflib.unified_diff(
                        actual.splitlines(),
                        expected.splitlines(),
                        fromfile=f"a/{rel_path}",
                        tofile=f"b/{rel_path}",
                        lineterm="",
                    )
                )
                print(f"DRIFT: {rel_path} ({len(diff)} diff lines)", file=sys.stderr)
                for line in diff[:40]:
                    print(line, file=sys.stderr)
                if len(diff) > 40:
                    print(f"... ({len(diff) - 40} more diff lines)", file=sys.stderr)
                drifted = True
        if drifted:
            print(
                "Run `python3 scripts/generate_protocol.py` to regenerate artifacts.",
                file=sys.stderr,
            )
            return 1
        return 0

    for rel_path, content in sorted(artifacts.items()):
        target = output_dir / rel_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Generate KINEVIUM JSON Schemas and TypeScript protocol definitions."
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=_REPO_ROOT,
        help="Destination repository root directory (default: repo root).",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Compare generated output against files on disk and exit non-zero on drift.",
    )
    args = parser.parse_args(argv)
    return write_or_check(args.output_dir.resolve(), check=args.check)


if __name__ == "__main__":
    sys.exit(main())
