"""Canaries planted in a workspace must never survive in derived output (P0-05, E04)."""

from __future__ import annotations

import logging
import secrets
import shutil
from dataclasses import dataclass
from pathlib import Path

import pytest

from kinevium_core.security import (
    ApprovalBroker,
    ChannelRules,
    DerivedAccessError,
    DerivedChannel,
    DerivedStore,
    ExclusionPolicy,
    FileGrantBroker,
    LocalTrustStore,
    WorkspaceSecurity,
)

CHANNELS: tuple[DerivedChannel, ...] = ("search_index", "summary", "export", "log")
EXCLUDED = (".env", "secrets/creds.yaml", "private/notes.txt")


def _policy(*extra: str) -> ExclusionPolicy:
    # secrets/ and private/ are not default exclusions; the user adds them.
    rules = ChannelRules(deny_paths=("secrets/**", "private/**", *extra))
    return ExclusionPolicy.with_defaults(
        indexing=rules, ai_access=rules, export=rules, recording=rules
    )


@dataclass
class _Fixture:
    ws: Path
    trust: LocalTrustStore
    grants: FileGrantBroker
    store: DerivedStore
    grant_id: str
    canaries: dict[str, str]


def _setup(tmp_path: Path) -> _Fixture:
    ws = tmp_path / "ws"
    canaries: dict[str, str] = {}
    for name in (*EXCLUDED, "src/notes.txt", "other/kept.txt"):
        path = ws / name
        path.parent.mkdir(parents=True, exist_ok=True)
        canaries[name] = f"CANARY-{secrets.token_hex(16)}"
        path.write_text(f"value={canaries[name]}\n", encoding="utf-8")
    trust = LocalTrustStore(tmp_path / "store")
    checkout_id, _ = trust.get_workspace_trust(ws)
    grants = FileGrantBroker(checkout_id, _policy(), workspace_root=ws)
    # WorkspaceSecurity supplies the trust-revocation fan-out into the broker.
    WorkspaceSecurity(ws, trust, grants, ApprovalBroker())
    trust.set_state(checkout_id, "trusted", actor="alice")
    grant = grants.grant(
        client_id="ai", scope_kind="resource", allowed_roots=[ws / "src"], mode="read"
    )
    # The excluded files are deliberately inside a granted root: exclusions must still win.
    grants.grant(client_id="ai", scope_kind="resource", allowed_roots=[ws], mode="read")
    store = DerivedStore(grants, "ai")
    return _Fixture(ws, trust, grants, store, grant.grant_id, canaries)


def _derive(fx: _Fixture, name: str) -> list[DerivedChannel]:
    """Derive from one file into every channel; return the channels that accepted it."""
    source = fx.ws / name
    text = f"derived from {name}: {source.read_text(encoding='utf-8')}"
    accepted: list[DerivedChannel] = []
    for channel in CHANNELS:
        try:
            fx.store.ingest(channel, [source], text)
        except DerivedAccessError as exc:
            assert fx.canaries[name] not in str(exc)
        else:
            accepted.append(channel)
    return accepted


def _outputs(store: DerivedStore) -> dict[str, str]:
    return {
        "search": "\n".join(store.search("CANARY-")),
        "summary": store.summary_text(),
        "export": store.export_bytes().decode("utf-8"),
        "log": "\n".join(store.log_lines()),
    }


def _assert_absent(store: DerivedStore, canary: str) -> None:
    for channel, output in _outputs(store).items():
        assert canary not in output, channel
    assert store.search(canary) == []
    # Nothing is merely hidden at delivery: the item itself is gone.
    assert canary not in repr(vars(store))


def _assert_present(store: DerivedStore, canary: str) -> None:
    for channel, output in _outputs(store).items():
        assert canary in output, channel


def test_excluded_canaries_never_reach_any_channel(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    fx = _setup(tmp_path)
    caplog.set_level(logging.DEBUG)
    for name in EXCLUDED:
        assert _derive(fx, name) == []
    assert _derive(fx, "src/notes.txt") == list(CHANNELS)
    for name in EXCLUDED:
        _assert_absent(fx.store, fx.canaries[name])
        assert fx.canaries[name] not in caplog.text
    _assert_present(fx.store, fx.canaries["src/notes.txt"])


def test_ungranted_mixed_and_sourceless_items_are_refused(tmp_path: Path) -> None:
    fx = _setup(tmp_path)
    outsider = DerivedStore(fx.grants, "someone-else")
    with pytest.raises(DerivedAccessError, match="no_matching_grant"):
        outsider.ingest("summary", [fx.ws / "src/notes.txt"], "x")
    with pytest.raises(DerivedAccessError):
        fx.store.ingest("summary", [fx.ws / "src/notes.txt", fx.ws / ".env"], "x")
    with pytest.raises(DerivedAccessError):
        fx.store.ingest("summary", [], "x")
    assert len(fx.store) == 0 and len(outsider) == 0


def test_revoking_grants_purges_derived_output(tmp_path: Path) -> None:
    fx = _setup(tmp_path)
    _derive(fx, "src/notes.txt")
    _derive(fx, "other/kept.txt")
    # A summary mixing both sources must go when either one is revoked.
    mixed = [fx.ws / "other/kept.txt", fx.ws / "src/notes.txt"]
    fx.store.ingest("summary", mixed, f"mixed {fx.canaries['src/notes.txt']}")

    broad = [g.grant_id for g in fx.grants.list_grants() if g.grant_id != fx.grant_id]
    for grant_id in broad:
        fx.grants.revoke_grant(grant_id)
    # src/ is still covered by its own grant; other/ is not.
    _assert_present(fx.store, fx.canaries["src/notes.txt"])
    _assert_absent(fx.store, fx.canaries["other/kept.txt"])

    fx.grants.revoke_grant(fx.grant_id)
    _assert_absent(fx.store, fx.canaries["src/notes.txt"])
    assert len(fx.store) == 0


def test_newly_excluded_source_is_purged(tmp_path: Path) -> None:
    fx = _setup(tmp_path)
    _derive(fx, "src/notes.txt")
    _derive(fx, "other/kept.txt")
    fx.grants.set_exclusion_policy(_policy("src/**"))
    _assert_absent(fx.store, fx.canaries["src/notes.txt"])
    _assert_present(fx.store, fx.canaries["other/kept.txt"])
    assert _derive(fx, "src/notes.txt") == []
    # Lifting the exclusion does not resurrect what was purged.
    fx.grants.set_exclusion_policy(_policy())
    _assert_absent(fx.store, fx.canaries["src/notes.txt"])


def test_trust_revocation_purges_everything(tmp_path: Path) -> None:
    fx = _setup(tmp_path)
    _derive(fx, "src/notes.txt")
    _derive(fx, "other/kept.txt")
    fx.trust.revoke(fx.grants.checkout_id, actor="alice")
    _assert_absent(fx.store, fx.canaries["src/notes.txt"])
    _assert_absent(fx.store, fx.canaries["other/kept.txt"])


def test_repointed_symlink_source_is_purged(tmp_path: Path) -> None:
    fx = _setup(tmp_path)
    link = fx.ws / "src/current.txt"
    link.symlink_to("notes.txt")
    canary = fx.canaries["src/notes.txt"]
    fx.store.ingest("summary", [link], f"via link {canary}")
    link.unlink()
    link.symlink_to("../private/notes.txt")
    assert canary not in fx.store.summary_text()


def test_cloned_workspace_starts_with_empty_derived_store(tmp_path: Path) -> None:
    fx = _setup(tmp_path)
    _derive(fx, "src/notes.txt")
    clone = tmp_path / "clone"
    shutil.copytree(fx.ws, clone)
    clone_id, state = fx.trust.get_workspace_trust(clone)
    assert clone_id != fx.grants.checkout_id and state == "untrusted"
    grants = FileGrantBroker(clone_id, _policy(), workspace_root=clone)
    store = DerivedStore(grants, "ai")
    assert len(store) == 0
    _assert_absent(store, fx.canaries["src/notes.txt"])
    with pytest.raises(DerivedAccessError):
        store.ingest("summary", [clone / "src/notes.txt"], "x")
