"""Tests for protocol v1.0 messages, StreamTracker (D70), and deterministic codegen."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from typing import Any

import pytest
from pydantic import TypeAdapter

from kinevium_core.model import (
    MODEL_SCHEMA_VERSION,
    DomainContext,
    RuntimeInstance,
    SystemModel,
    Workspace,
)
from kinevium_core.protocol import (
    PROTOCOL_VERSION,
    AckMessage,
    AppToCoreMessage,
    AuthMessage,
    CoreToAppMessage,
    DeltaMessage,
    DeltaOp,
    ErrorMessage,
    HelloMessage,
    PingMessage,
    RequestAiTaskMessage,
    RequestSnapshotMessage,
    SelectScopeMessage,
    SnapshotMessage,
    StreamTracker,
)

REPO_ROOT = Path(__file__).resolve().parents[3]
GEN_SCRIPT = REPO_ROOT / "scripts" / "generate_protocol.py"


def _load_generator() -> Any:
    spec = importlib.util.spec_from_file_location("generate_protocol", GEN_SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _make_snapshot(stream_id: str = "stream-1", seq: int = 0) -> SnapshotMessage:
    model = SystemModel(
        schema_version=MODEL_SCHEMA_VERSION,
        sequence=seq,
        t=10.0,
        workspaces={"ws-1": Workspace(id="ws-1")},
        contexts={
            "ctx-1": DomainContext(
                id="ctx-1",
                domain_id=0,
                distro="jazzy",
                collector_id="col-1",
            )
        },
    )
    return SnapshotMessage(stream_id=stream_id, seq=seq, model=model)


def test_protocol_version_constants() -> None:
    assert PROTOCOL_VERSION == "1.0"
    assert MODEL_SCHEMA_VERSION == 1


def test_protocol_discriminated_unions_round_trip_no_type_collision() -> None:
    core_adapter: TypeAdapter[Any] = TypeAdapter(CoreToAppMessage)
    app_adapter: TypeAdapter[Any] = TypeAdapter(AppToCoreMessage)

    core_messages: list[Any] = [
        HelloMessage(supported_capabilities=["graph"], mode="connected"),
        _make_snapshot(),
        DeltaMessage(
            stream_id="stream-1",
            seq=1,
            prev_seq=0,
            t=11.0,
            ops=[DeltaOp(op="remove", collection="workspaces", key="ws-1")],
        ),
        AckMessage(cmd_id="cmd-1", operation_id="op-1", status="ok"),
        ErrorMessage(code="E_BAD", message="invalid", cmd_id="cmd-1", recoverable=False),
    ]
    for msg in core_messages:
        encoded = msg.model_dump_json()
        parsed_raw = json.loads(encoded)
        assert "msg_type" in parsed_raw
        assert "type" not in parsed_raw
        round_tripped = core_adapter.validate_json(encoded)
        assert round_tripped == msg

    app_messages: list[Any] = [
        AuthMessage(token="tok-123"),  # noqa: S106
        RequestSnapshotMessage(cmd_id="cmd-2", workspace_ids=["ws-1"]),
        SelectScopeMessage(cmd_id="cmd-3", target_ids=["tgt-1"]),
        PingMessage(cmd_id="cmd-4", t=42.5),
        RequestAiTaskMessage(
            cmd_id="cmd-5",
            request_kind="summary",
            source_id="src:nav/controller",
            revision_id="rev-1",
        ),
    ]
    for msg in app_messages:
        encoded = msg.model_dump_json()
        parsed_raw = json.loads(encoded)
        assert "msg_type" in parsed_raw
        assert "type" not in parsed_raw
        round_tripped = app_adapter.validate_json(encoded)
        assert round_tripped == msg


def test_generator_is_deterministic_and_check_detects_drift(tmp_path: Path) -> None:
    gen = _load_generator()
    run1 = tmp_path / "run1"
    run2 = tmp_path / "run2"

    assert gen.write_or_check(run1, check=False) == 0
    assert gen.write_or_check(run2, check=False) == 0

    expected_files = [
        Path("schemas/system_model.schema.json"),
        Path("schemas/protocol.schema.json"),
        Path("app/src/lib/protocol.ts"),
    ]
    for rel in expected_files:
        assert (run1 / rel).read_bytes() == (run2 / rel).read_bytes()

    # Check mode passes on committed repository outputs and clean temp output.
    assert gen.write_or_check(REPO_ROOT, check=True) == 0
    assert gen.write_or_check(run1, check=True) == 0

    # Mutating one generated artifact must fail --check with exit code 1.
    drifted_ts = run1 / "app/src/lib/protocol.ts"
    drifted_ts.write_text(drifted_ts.read_text(encoding="utf-8") + "\n// drift\n", encoding="utf-8")
    assert gen.write_or_check(run1, check=True) == 1

    # Deleting a generated artifact must fail --check with exit code 1.
    drifted_ts.unlink()
    assert gen.write_or_check(run1, check=True) == 1


def test_generated_schemas_and_ts_contracts() -> None:
    system_schema = json.loads((REPO_ROOT / "schemas/system_model.schema.json").read_text("utf-8"))
    proto_schema = json.loads((REPO_ROOT / "schemas/protocol.schema.json").read_text("utf-8"))
    ts_text = (REPO_ROOT / "app/src/lib/protocol.ts").read_text("utf-8")

    assert system_schema["$schema"] == "https://json-schema.org/draft/2020-12/schema"
    assert system_schema["x-model-schema-version"] == 1
    assert proto_schema["x-protocol-version"] == "1.0"
    assert proto_schema["x-model-schema-version"] == 1

    for union_name in ("CoreToAppMessage", "AppToCoreMessage"):
        union_def = proto_schema["$defs"][union_name]
        assert union_def["discriminator"]["propertyName"] == "msg_type"
        for ref in union_def["discriminator"]["mapping"].values():
            variant_name = ref.removeprefix("#/$defs/")
            assert "msg_type" in proto_schema["$defs"][variant_name]["required"]

    assert "export const PROTOCOL_VERSION = '1.0' as const;" in ts_text
    assert "export const MODEL_SCHEMA_VERSION = 1 as const;" in ts_text
    assert "export type CoreToAppMessage =" in ts_text
    assert "export type AppToCoreMessage =" in ts_text
    assert ": any" not in ts_text


def test_stream_tracker_snapshot_and_delta_happy_path() -> None:
    tracker = StreamTracker()
    assert tracker.needs_resync is True
    assert tracker.stale is False

    early_delta = DeltaMessage(stream_id="s1", seq=1, prev_seq=0, t=10.5, ops=[])
    assert tracker.apply_delta(early_delta) == "resync_required"

    tracker.apply_snapshot(_make_snapshot(stream_id="s1", seq=0))
    assert tracker.stale is False
    assert tracker.needs_resync is False
    assert tracker.last_seq == 0

    rt = RuntimeInstance(
        id="rt-1",
        context_id="ctx-1",
        fqn="/demo",
        presence="running",
        first_seen=11.0,
        last_seen=11.0,
    )
    delta1 = DeltaMessage(
        stream_id="s1",
        seq=1,
        prev_seq=0,
        t=11.0,
        ops=[DeltaOp(op="set", collection="runtime", key="rt-1", value=rt.model_dump(mode="json"))],
    )
    assert tracker.apply_delta(delta1) == "applied"
    assert tracker.last_seq == 1
    assert tracker.model is not None
    assert tracker.model.sequence == 1
    assert tracker.model.t == 11.0
    assert "rt-1" in tracker.model.runtime

    delta2 = DeltaMessage(
        stream_id="s1",
        seq=2,
        prev_seq=1,
        t=12.0,
        ops=[DeltaOp(op="remove", collection="runtime", key="rt-1")],
    )
    assert tracker.apply_delta(delta2) == "applied"
    assert tracker.last_seq == 2
    assert "rt-1" not in tracker.model.runtime


def test_stream_tracker_ignores_duplicates_and_old_stream_and_freezes_on_gap() -> None:
    tracker = StreamTracker()
    tracker.apply_snapshot(_make_snapshot(stream_id="stream-a", seq=5))

    step1 = DeltaMessage(stream_id="stream-a", seq=6, prev_seq=5, t=12.0, ops=[])
    assert tracker.apply_delta(step1) == "applied"
    assert tracker.last_seq == 6

    # Duplicate and older deltas on active stream are ignored safely.
    assert tracker.apply_delta(step1) == "ignored_duplicate"
    assert (
        tracker.apply_delta(DeltaMessage(stream_id="stream-a", seq=5, prev_seq=4, t=10.0, ops=[]))
        == "ignored_duplicate"
    )
    assert tracker.stale is False
    assert tracker.needs_resync is False

    # Reconnect with fresh stream_id; delayed delta from stream-a must be ignored.
    tracker.apply_snapshot(_make_snapshot(stream_id="stream-b", seq=10))
    old_delta = DeltaMessage(stream_id="stream-a", seq=99, prev_seq=98, t=20.0, ops=[])
    assert tracker.apply_delta(old_delta) == "ignored_old_stream"
    assert tracker.stale is False
    assert tracker.needs_resync is False
    assert tracker.last_seq == 10

    # Gap on active stream freezes view as stale and requests resync.
    gap_delta = DeltaMessage(stream_id="stream-b", seq=12, prev_seq=11, t=21.0, ops=[])
    assert tracker.apply_delta(gap_delta) == "resync_required"
    assert tracker.stale is True
    assert tracker.needs_resync is True
    assert tracker.last_seq == 10

    # Subsequent deltas while stale are ignored until fresh snapshot arrives.
    next_delta = DeltaMessage(stream_id="stream-b", seq=11, prev_seq=10, t=21.5, ops=[])
    assert tracker.apply_delta(next_delta) == "ignored_stale"

    # Reusing an old stream_id for a snapshot is rejected per D70.
    with pytest.raises(ValueError, match="fresh"):
        tracker.apply_snapshot(_make_snapshot(stream_id="stream-a", seq=10))

    # A brand new stream_id clears stale state.
    tracker.apply_snapshot(_make_snapshot(stream_id="stream-c", seq=12))
    assert tracker.stale is False
    assert tracker.needs_resync is False
    assert tracker.last_seq == 12


def test_stream_tracker_invalid_patch_rolls_back_atomically() -> None:
    tracker = StreamTracker()
    tracker.apply_snapshot(_make_snapshot(stream_id="stream-1", seq=0))

    # First op is valid, second op violates key/id consistency -> entire delta rejected.
    bad_delta = DeltaMessage(
        stream_id="stream-1",
        seq=1,
        prev_seq=0,
        t=15.0,
        ops=[
            DeltaOp(
                op="set",
                collection="workspaces",
                key="ws-2",
                value=Workspace(id="ws-2").model_dump(mode="json"),
            ),
            DeltaOp(
                op="set",
                collection="workspaces",
                key="ws-mismatch",
                value=Workspace(id="ws-other").model_dump(mode="json"),
            ),
        ],
    )
    assert tracker.apply_delta(bad_delta) == "resync_required"
    assert tracker.stale is True
    assert tracker.needs_resync is True
    assert tracker.last_seq == 0
    assert tracker.model is not None
    assert "ws-2" not in tracker.model.workspaces


def test_stream_tracker_dangling_remove_and_bad_snapshot_validation() -> None:
    tracker = StreamTracker()
    snap = _make_snapshot(stream_id="stream-1", seq=0)
    snap.model.runtime["rt-1"] = RuntimeInstance(
        id="rt-1",
        context_id="ctx-1",
        fqn="/demo",
        presence="running",
        first_seen=1.0,
        last_seen=1.0,
    )
    tracker.apply_snapshot(snap)

    # Removing ctx-1 while rt-1 still references it fails reference validation atomically.
    dangling_remove = DeltaMessage(
        stream_id="stream-1",
        seq=1,
        prev_seq=0,
        t=2.0,
        ops=[DeltaOp(op="remove", collection="contexts", key="ctx-1")],
    )
    assert tracker.apply_delta(dangling_remove) == "resync_required"
    assert tracker.stale is True
    assert tracker.model is not None
    assert "ctx-1" in tracker.model.contexts

    # Snapshot with mismatched seq is rejected without discarding existing model.
    bad_seq = _make_snapshot(stream_id="stream-2", seq=99)
    bad_seq.model.sequence = 5
    with pytest.raises(ValueError, match="does not match"):
        tracker.apply_snapshot(bad_seq)
    assert tracker.stream_id == "stream-1"

    tracker.mark_disconnected("socket closed")
    assert tracker.stale is True
    assert tracker.needs_resync is True
