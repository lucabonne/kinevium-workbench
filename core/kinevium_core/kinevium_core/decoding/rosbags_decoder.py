"""Pure-Python CDR message decoder backed by optional ``rosbags`` (D32, §7.4).

No generated ROS code is built, imported, or executed. If ``rosbags`` is not
installed, definitions are still recorded so :meth:`RosbagsDecoder.decode`
degrades cleanly to ``definition_only`` (or ``unresolved`` when no schema was
registered).
"""

from __future__ import annotations

import dataclasses
import importlib
import importlib.metadata
import inspect
import re
import time
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, Protocol

from kinevium_core.decoding.base import (
    DEFAULT_MAX_PAYLOAD_BYTES,
    DecodedMessage,
    DecodeStatus,
)

_SECTION_SPLIT_RE = re.compile(r"^[ \t]*---[ \t]*$", re.MULTILINE)
_WSTRING_FIELD_RE = re.compile(
    r"^[ \t]*wstring(?:<=\d+)?(?:\[(?:<=\d+|\d+)?\])?[ \t]+[A-Za-z_][A-Za-z0-9_]*",
    re.MULTILINE,
)
_MAX_CONVERT_DEPTH = 64

_DISTRO_TO_STORE_ATTR: dict[str, str] = {
    "dashing": "ROS2_DASHING",
    "eloquent": "ROS2_ELOQUENT",
    "foxy": "ROS2_FOXY",
    "galactic": "ROS2_GALACTIC",
    "humble": "ROS2_HUMBLE",
    "iron": "ROS2_IRON",
    "jazzy": "ROS2_JAZZY",
    "kilted": "ROS2_KILTED",
    "lyrical": "ROS2_LYRICAL",
}


class _TypestoreLike(Protocol):
    @property
    def types(self) -> Mapping[str, Any]: ...

    def register(self, typs: Mapping[str, Any]) -> None: ...

    def deserialize_cdr(self, rawdata: bytes | memoryview, typename: str) -> Any: ...

    def serialize_cdr(
        self,
        message: Any,
        typename: str,
        *,
        little_endian: bool = True,
    ) -> bytes | bytearray | memoryview: ...

    def hash_rihs01(self, typename: str) -> str | None: ...


class _RosbagsBackend:
    """Thin compatibility shim spanning rosbags 0.9.x and 0.10+/0.11 APIs."""

    def __init__(
        self,
        *,
        api_version: str,
        package_version: str | None,
        store: _TypestoreLike,
        get_types_from_msg: Any,
        get_types_from_idl: Any,
        typesys_error: type[Exception],
        supports_hash: bool,
    ) -> None:
        self.api_version = api_version
        self.package_version = package_version
        self.store = store
        self.get_types_from_msg = get_types_from_msg
        self.get_types_from_idl = get_types_from_idl
        self.typesys_error = typesys_error
        self.supports_hash = supports_hash


class _LegacyTypestoreAdapter:
    """Adapts rosbags 0.9.x module-level typesys functions to _TypestoreLike."""

    def __init__(self, typesys_mod: Any) -> None:
        self._mod = typesys_mod
        serialize_fn = typesys_mod.serialize_cdr
        params = inspect.signature(serialize_fn).parameters
        self._accepts_little_endian = "little_endian" in params

    @property
    def types(self) -> dict[str, Any]:
        raw_types: dict[str, Any] = self._mod.types
        return raw_types

    def register(self, typs: Mapping[str, Any]) -> None:
        self._mod.register_types(dict(typs))

    def deserialize_cdr(self, rawdata: bytes | memoryview, typename: str) -> Any:
        return self._mod.deserialize_cdr(rawdata, typename)

    def serialize_cdr(
        self,
        message: Any,
        typename: str,
        *,
        little_endian: bool = True,
    ) -> bytes | bytearray | memoryview:
        if self._accepts_little_endian:
            result: bytes | bytearray | memoryview = self._mod.serialize_cdr(
                message,
                typename,
                little_endian=little_endian,
            )
            return result
        legacy_result: bytes | bytearray | memoryview = self._mod.serialize_cdr(
            message,
            typename,
        )
        return legacy_result

    def hash_rihs01(self, typename: str) -> str | None:
        return None


def _load_rosbags_backend(
    distro: str,
    max_sequence_length: int | None = None,
) -> _RosbagsBackend | None:
    """Load ``rosbags.typesys`` lazily, returning None if unavailable."""
    try:
        typesys = importlib.import_module("rosbags.typesys")
    except ImportError:
        return None

    try:
        pkg_version: str | None = importlib.metadata.version("rosbags")
    except importlib.metadata.PackageNotFoundError:
        pkg_version = None

    get_types_from_msg = getattr(typesys, "get_types_from_msg", None)
    get_types_from_idl = getattr(typesys, "get_types_from_idl", None)
    if get_types_from_msg is None or get_types_from_idl is None:
        return None

    typesys_error = getattr(typesys, "TypesysError", ValueError)
    if not (isinstance(typesys_error, type) and issubclass(typesys_error, Exception)):
        typesys_error = ValueError

    # rosbags 0.10+ / 0.11+ API: Stores + get_typestore()
    get_typestore = getattr(typesys, "get_typestore", None)
    stores = getattr(typesys, "Stores", None)
    if get_typestore is not None and stores is not None:
        attr = _DISTRO_TO_STORE_ATTR.get(distro.strip().lower(), "LATEST")
        store_enum = getattr(stores, attr, getattr(stores, "LATEST", None))
        if store_enum is None:
            return None
        store = get_typestore(store_enum)
        if max_sequence_length is not None and hasattr(store, "max_sequence_length"):
            store.max_sequence_length = max_sequence_length
        supports_hash = callable(getattr(store, "hash_rihs01", None))
        return _RosbagsBackend(
            api_version="modern",
            package_version=pkg_version,
            store=store,
            get_types_from_msg=get_types_from_msg,
            get_types_from_idl=get_types_from_idl,
            typesys_error=typesys_error,
            supports_hash=supports_hash,
        )

    # rosbags 0.9.x legacy module-level API
    if (
        callable(getattr(typesys, "register_types", None))
        and callable(getattr(typesys, "deserialize_cdr", None))
        and callable(getattr(typesys, "serialize_cdr", None))
        and hasattr(typesys, "types")
    ):
        return _RosbagsBackend(
            api_version="legacy",
            package_version=pkg_version,
            store=_LegacyTypestoreAdapter(typesys),
            get_types_from_msg=get_types_from_msg,
            get_types_from_idl=get_types_from_idl,
            typesys_error=typesys_error,
            supports_hash=False,
        )

    return None


def _strip_msg_comments(text: str) -> str:
    """Remove ``#`` comments outside quoted string lines for lightweight inspection."""
    cleaned_lines: list[str] = []
    for line in text.splitlines():
        hash_idx = line.find("#")
        cleaned_lines.append(line if hash_idx == -1 else line[:hash_idx])
    return "\n".join(cleaned_lines)


def _rekey_single_type(typs: Mapping[str, Any], target_name: str) -> dict[str, Any]:
    """Preserve explicit ``pkg/srv/<Name>`` keys when rosbags injects ``/msg/``."""
    if len(typs) == 1 and target_name not in typs:
        only_key, only_val = next(iter(typs.items()))
        if "/srv/msg/" in only_key and "/srv/" in target_name:
            return {target_name: only_val}
    return dict(typs)


def _normalize_schema_name(name: str) -> str:
    return name.strip().replace("\\", "/")


def _constant_field_names(msg_cls: Any) -> frozenset[str]:
    """Return names of ROS interface constant attributes (ClassVar, non-dunder)."""
    annotations = getattr(msg_cls, "__annotations__", {})
    names: set[str] = set()
    for attr_name, ann in annotations.items():
        if attr_name.startswith("_"):
            continue
        ann_str = ann if isinstance(ann, str) else repr(ann)
        if "ClassVar" in ann_str:
            names.add(attr_name)
    return frozenset(names)


def _extract_constants(msg_cls: Any) -> dict[str, Any]:
    """Extract ROS interface constants (ClassVar attributes excluding dunders)."""
    return {
        attr_name: _to_plain_value(getattr(msg_cls, attr_name))
        for attr_name in _constant_field_names(msg_cls)
    }


def _to_plain_value(value: Any, depth: int = 0) -> Any:
    """Convert rosbags dataclasses and numpy arrays/scalars into plain Python objects."""
    if depth > _MAX_CONVERT_DEPTH:
        raise ValueError(f"maximum decode nesting depth ({_MAX_CONVERT_DEPTH}) exceeded")

    # Handle numpy ndarray/scalars without requiring numpy at import time.
    if hasattr(value, "dtype"):
        if hasattr(value, "tolist") and not isinstance(value, (list, tuple)):
            return value.tolist()
        if hasattr(value, "item"):
            return value.item()

    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        const_names = _constant_field_names(type(value))
        return {
            f.name: _to_plain_value(getattr(value, f.name), depth + 1)
            for f in dataclasses.fields(value)
            if f.name != "__msgtype__" and f.name not in const_names
        }

    if isinstance(value, (bytes, bytearray, memoryview)):
        return bytes(value)
    if isinstance(value, list):
        return [_to_plain_value(item, depth + 1) for item in value]
    if isinstance(value, tuple):
        return [_to_plain_value(item, depth + 1) for item in value]
    return value


def _coerce_value(raw: Any, field_desc: Any, store: _TypestoreLike, depth: int = 0) -> Any:
    """Convert plain Python values into rosbags dataclass/array types for encode()."""
    if depth > _MAX_CONVERT_DEPTH:
        raise ValueError(f"maximum encode nesting depth ({_MAX_CONVERT_DEPTH}) exceeded")

    nodetype, payload = field_desc
    nodetype_name = getattr(nodetype, "name", "")
    if nodetype_name == "BASE":
        return raw
    if nodetype_name == "NAME":
        if dataclasses.is_dataclass(raw) and not isinstance(raw, type):
            return raw
        if not isinstance(raw, Mapping):
            raise TypeError(f"expected mapping for nested type {payload}, got {type(raw).__name__}")
        return _build_message(store, str(payload), raw, depth + 1)
    if nodetype_name in ("ARRAY", "SEQUENCE"):
        elem_desc, _bound = payload
        elem_nodetype_name = getattr(elem_desc[0], "name", "")
        items = list(raw)
        if elem_nodetype_name == "NAME":
            return [_coerce_value(item, elem_desc, store, depth + 1) for item in items]
        if elem_nodetype_name == "BASE":
            base_type = str(elem_desc[1][0])
            if base_type in ("string", "wstring"):
                return [str(item) for item in items]
            numpy = importlib.import_module("numpy")
            dtype_map: dict[str, str] = {
                "bool": "bool_",
                "byte": "uint8",
                "char": "uint8",
                "int8": "int8",
                "uint8": "uint8",
                "int16": "int16",
                "uint16": "uint16",
                "int32": "int32",
                "uint32": "uint32",
                "int64": "int64",
                "uint64": "uint64",
                "float32": "float32",
                "float64": "float64",
            }
            np_dtype = getattr(numpy, dtype_map.get(base_type, "object"))
            return numpy.asarray(items, dtype=np_dtype)
    return raw


def _build_message(
    store: _TypestoreLike,
    schema_name: str,
    values: Mapping[str, Any],
    depth: int = 0,
) -> Any:
    cls = store.types[schema_name]
    fielddefs_map = getattr(store, "fielddefs", None)
    if fielddefs_map is None:
        return cls(**dict(values))
    _consts, fields = fielddefs_map[schema_name]
    kwargs: dict[str, Any] = {}
    for field_name, field_desc in fields:
        if field_name not in values:
            raise KeyError(f"missing required field '{field_name}' for '{schema_name}'")
        kwargs[field_name] = _coerce_value(values[field_name], field_desc, store, depth + 1)
    return cls(**kwargs)


class RosbagsDecoder:
    """Swappable pure-Python CDR decoder using optional ``rosbags``."""

    def __init__(
        self,
        *,
        distro: str = "jazzy",
        max_payload_bytes: int = DEFAULT_MAX_PAYLOAD_BYTES,
        max_sequence_length: int | None = None,
    ) -> None:
        if max_payload_bytes <= 0:
            raise ValueError("max_payload_bytes must be positive")
        if max_sequence_length is not None and max_sequence_length <= 0:
            raise ValueError("max_sequence_length must be positive")
        self._distro = distro.strip().lower()
        self._max_payload_bytes = max_payload_bytes
        self._backend = _load_rosbags_backend(self._distro, max_sequence_length)
        self._definitions: dict[str, str] = {}
        self._definition_only_reasons: dict[str, str] = {}
        self._registered_schemas: set[str] = set()

    @property
    def decoder_id(self) -> str:
        """Identifier including rosbags availability and version."""
        if self._backend is None:
            return "rosbags:unavailable"
        version = self._backend.package_version or "unknown"
        return f"rosbags:{version}"

    @property
    def available(self) -> bool:
        """Return True when ``rosbags.typesys`` loaded successfully."""
        return self._backend is not None

    @property
    def api_version(self) -> str | None:
        """Return ``'modern'`` (0.10+/0.11+), ``'legacy'`` (0.9.x), or None."""
        return self._backend.api_version if self._backend is not None else None

    @property
    def rosbags_version(self) -> str | None:
        """Return the installed ``rosbags`` distribution version, if any."""
        return self._backend.package_version if self._backend is not None else None

    def has_schema(self, schema_name: str) -> bool:
        """Return True if ``schema_name`` is recorded or present in the typestore."""
        normalized = _normalize_schema_name(schema_name)
        if normalized in self._definitions or normalized in self._registered_schemas:
            return True
        if self._backend is not None:
            return normalized in self._backend.store.types
        return False

    def register_msg(self, name: str, text: str) -> None:
        """Register a ``.msg`` definition without building or importing generated code."""
        normalized = _normalize_schema_name(name)
        self._definitions[normalized] = text
        self._definition_only_reasons.pop(normalized, None)

        if _WSTRING_FIELD_RE.search(_strip_msg_comments(text)):
            self._definition_only_reasons[normalized] = (
                "unsupported field type 'wstring' in rosbags .msg parser"
            )
            return

        if self._backend is None:
            self._definition_only_reasons[normalized] = (
                "rosbags is not installed; definition recorded without CDR decoder"
            )
            return

        try:
            typs = self._backend.get_types_from_msg(text, normalized)
            rekeyed = _rekey_single_type(typs, normalized)
            self._backend.store.register(rekeyed)
            self._registered_schemas.update(rekeyed.keys())
        except Exception as exc:
            self._definition_only_reasons[normalized] = (
                f"rosbags failed to register .msg definition for '{normalized}': {exc}"
            )

    def register_srv(self, name: str, text: str) -> list[str]:
        """Split a ``.srv`` definition into ``_Request`` and ``_Response`` and register both."""
        normalized = _normalize_schema_name(name)
        self._definitions[normalized] = text
        parts = _SECTION_SPLIT_RE.split(text)
        if len(parts) != 2:
            raise ValueError(
                f"invalid .srv definition for '{normalized}': expected 2 sections, got {len(parts)}"
            )
        req_name = f"{normalized}_Request"
        res_name = f"{normalized}_Response"
        self.register_msg(req_name, parts[0])
        self.register_msg(res_name, parts[1])
        return [req_name, res_name]

    def register_action(self, name: str, text: str) -> list[str]:
        """Split an ``.action`` definition into Goal, Result, Feedback and register all three."""
        normalized = _normalize_schema_name(name)
        self._definitions[normalized] = text
        parts = _SECTION_SPLIT_RE.split(text)
        if len(parts) != 3:
            raise ValueError(
                f"invalid .action definition for '{normalized}': "
                f"expected 3 sections, got {len(parts)}"
            )
        goal_name = f"{normalized}_Goal"
        result_name = f"{normalized}_Result"
        feedback_name = f"{normalized}_Feedback"
        self.register_msg(goal_name, parts[0])
        self.register_msg(result_name, parts[1])
        self.register_msg(feedback_name, parts[2])
        return [goal_name, result_name, feedback_name]

    def register_idl(self, text: str) -> list[str]:
        """Register one or more types from an OMG ``.idl`` definition string."""
        if self._backend is None:
            raise RuntimeError(
                "rosbags is not installed; cannot parse .idl definitions without rosbags.typesys"
            )
        typs = self._backend.get_types_from_idl(text)
        names = sorted(typs.keys())
        self._backend.store.register(typs)
        for name in names:
            self._definitions[name] = text
            self._definition_only_reasons.pop(name, None)
            self._registered_schemas.add(name)
        return names

    def register_interface_dir(self, package_name: str, interface_dir: Path) -> list[str]:
        """Register all ``msg/*.msg``, ``srv/*.srv``, ``action/*.action``, and ``*.idl`` files."""
        registered: list[str] = []
        for msg_path in sorted((interface_dir / "msg").glob("*.msg")):
            name = f"{package_name}/msg/{msg_path.stem}"
            self.register_msg(name, msg_path.read_text(encoding="utf-8"))
            registered.append(name)
        for srv_path in sorted((interface_dir / "srv").glob("*.srv")):
            name = f"{package_name}/srv/{srv_path.stem}"
            registered.extend(self.register_srv(name, srv_path.read_text(encoding="utf-8")))
        for action_path in sorted((interface_dir / "action").glob("*.action")):
            name = f"{package_name}/action/{action_path.stem}"
            registered.extend(self.register_action(name, action_path.read_text(encoding="utf-8")))
        idl_paths: Sequence[Path] = sorted(
            set(interface_dir.glob("*.idl")) | set((interface_dir / "msg").glob("*.idl"))
        )
        for idl_path in idl_paths:
            if self._backend is not None:
                registered.extend(self.register_idl(idl_path.read_text(encoding="utf-8")))
        return registered

    def get_constants(self, schema_name: str) -> dict[str, Any]:
        """Return interface constants for ``schema_name``, or an empty dict if unavailable."""
        normalized = _normalize_schema_name(schema_name)
        if self._backend is None:
            return {}
        try:
            msg_cls = self._backend.store.types[normalized]
        except Exception:
            return {}
        return _extract_constants(msg_cls)

    def hash_rihs01(self, schema_name: str) -> str | None:
        """Return the RIHS01 type hash when supported by the installed ``rosbags`` version."""
        normalized = _normalize_schema_name(schema_name)
        if self._backend is None or not self._backend.supports_hash:
            return None
        try:
            result = self._backend.store.hash_rihs01(normalized)
            return str(result) if result is not None else None
        except Exception:
            return None

    def encode(
        self,
        schema_name: str,
        values: Mapping[str, Any],
        *,
        little_endian: bool = True,
    ) -> bytes:
        """Serialize a mapping to CDR bytes using ``rosbags`` (helper for tests/round-trips)."""
        if self._backend is None:
            raise RuntimeError("rosbags is not installed; cannot encode CDR payloads")
        normalized = _normalize_schema_name(schema_name)
        if normalized in self._definition_only_reasons:
            raise ValueError(self._definition_only_reasons[normalized])
        msg_obj = _build_message(self._backend.store, normalized, values)
        raw = self._backend.store.serialize_cdr(msg_obj, normalized, little_endian=little_endian)
        return bytes(raw)

    def decode(
        self,
        schema_name: str,
        payload: bytes | bytearray | memoryview,
    ) -> DecodedMessage:
        """Decode CDR ``payload`` for ``schema_name`` safely without running external code."""
        started = time.perf_counter()
        normalized = _normalize_schema_name(schema_name)
        raw_bytes = bytes(payload)
        raw_size = len(raw_bytes)

        def _finish(
            status: DecodeStatus,
            *,
            fields: dict[str, Any] | None = None,
            reason: str | None = None,
            constants: dict[str, Any] | None = None,
            type_hash: str | None = None,
        ) -> DecodedMessage:
            elapsed_ms = (time.perf_counter() - started) * 1000.0
            return DecodedMessage(
                schema_name=normalized,
                decoder_id=self.decoder_id,
                status=status,
                fields={} if fields is None else fields,
                reason=reason,
                elapsed_ms=elapsed_ms,
                type_hash=type_hash,
                raw_size_bytes=raw_size,
                constants={} if constants is None else constants,
            )

        if raw_size > self._max_payload_bytes:
            return _finish(
                "error",
                reason=(
                    f"payload size {raw_size} bytes exceeds max_payload_bytes "
                    f"({self._max_payload_bytes})"
                ),
            )

        if normalized in self._definition_only_reasons:
            return _finish("definition_only", reason=self._definition_only_reasons[normalized])

        if self._backend is None:
            if normalized in self._definitions:
                return _finish(
                    "definition_only",
                    reason="rosbags is not installed; definition recorded without CDR decoder",
                )
            return _finish(
                "unresolved",
                reason=f"rosbags is not installed and no definition recorded for '{normalized}'",
            )

        # Allow built-in typestore messages (e.g. std_msgs/msg/Header) without explicit register.
        if (
            normalized not in self._registered_schemas
            and normalized not in self._definitions
            and normalized not in self._backend.store.types
        ):
            return _finish("unresolved", reason=f"missing schema definition for '{normalized}'")

        try:
            decoded_obj = self._backend.store.deserialize_cdr(raw_bytes, normalized)
            plain_fields = _to_plain_value(decoded_obj)
            if not isinstance(plain_fields, dict):
                return _finish(
                    "error",
                    reason=f"unexpected decoded root type '{type(plain_fields).__name__}'",
                )
            constants = _extract_constants(type(decoded_obj))
            type_hash = self.hash_rihs01(normalized)
            return _finish(
                "decoded",
                fields=plain_fields,
                constants=constants,
                type_hash=type_hash,
            )
        except KeyError as exc:
            return _finish(
                "unresolved",
                reason=f"unresolved schema or nested dependency for '{normalized}': {exc}",
            )
        except self._backend.typesys_error as exc:
            return _finish(
                "unresolved",
                reason=f"unsupported or unresolved type definition for '{normalized}': {exc}",
            )
        except Exception as exc:
            return _finish(
                "error",
                reason=f"CDR decode failed for '{normalized}': {type(exc).__name__}: {exc}",
            )
