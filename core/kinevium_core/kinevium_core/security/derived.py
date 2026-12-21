"""In-memory prototype of policy-governed derived output (P0-05, E04).

Design references: §5.1.1, §5.1.2, D44, D48.

Every derived item records the files it came from. It is admitted only while the
client holds a live read grant for all of them on the channel's exclusion policy,
and it is deleted as soon as that stops being true. Revocation and policy changes
purge eagerly through the :class:`FileGrantBroker`; every read rechecks as well,
which covers grant expiry and repointed symlinks.

The store is never persisted, so a clone or restart starts empty.
"""

from __future__ import annotations

import os
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from kinevium_core.security.exclusions import PolicyChannel
from kinevium_core.security.grants import FileGrantBroker

DerivedChannel = Literal["search_index", "summary", "export", "log"]

_POLICY_CHANNELS: dict[DerivedChannel, PolicyChannel] = {
    "search_index": "indexing",
    "summary": "ai_access",
    "export": "export",
    "log": "recording",
}


class DerivedAccessError(PermissionError):
    """Raised when a source may not feed derived output. Never carries content."""


@dataclass(frozen=True)
class _Source:
    path: str
    target: str


@dataclass(frozen=True)
class _Item:
    channel: DerivedChannel
    sources: tuple[_Source, ...]
    text: str


class DerivedStore:
    """Derived items for one client, governed by that client's grants and exclusions."""

    def __init__(self, grants: FileGrantBroker, client_id: str) -> None:
        self._grants = grants
        self._client_id = client_id
        self._items: list[_Item] = []
        grants.register_change_callback(self.purge_denied)

    def _denial(self, channel: DerivedChannel, source: _Source) -> str | None:
        if os.path.realpath(source.path) != source.target:
            return "source_target_changed"
        decision = self._grants.check_access(
            self._client_id, source.path, "read", channel=_POLICY_CHANNELS[channel]
        )
        return None if decision.allowed else decision.reason

    def ingest(self, channel: DerivedChannel, source_paths: Sequence[Path], text: str) -> None:
        """Store ``text`` derived from ``source_paths``; refuse if any source is denied."""
        if not source_paths:
            raise DerivedAccessError("Derived output must name at least one source")
        sources = tuple(_Source(os.fspath(p), os.path.realpath(p)) for p in source_paths)
        for source in sources:
            reason = self._denial(channel, source)
            if reason is not None:
                raise DerivedAccessError(f"Source denied for {channel}: {reason}")
        self._items.append(_Item(channel, sources, text))

    def purge_denied(self) -> int:
        """Delete every item with a source that is no longer allowed; return the count."""
        kept = [
            item
            for item in self._items
            if all(self._denial(item.channel, source) is None for source in item.sources)
        ]
        removed = len(self._items) - len(kept)
        self._items = kept
        return removed

    def __len__(self) -> int:
        self.purge_denied()
        return len(self._items)

    def _texts(self, channel: DerivedChannel) -> list[str]:
        self.purge_denied()
        return [item.text for item in self._items if item.channel == channel]

    def search(self, query: str) -> list[str]:
        return [text for text in self._texts("search_index") if query in text]

    def summary_text(self) -> str:
        return "\n".join(self._texts("summary"))

    def export_bytes(self) -> bytes:
        return "\n".join(self._texts("export")).encode("utf-8")

    def log_lines(self) -> list[str]:
        return self._texts("log")
