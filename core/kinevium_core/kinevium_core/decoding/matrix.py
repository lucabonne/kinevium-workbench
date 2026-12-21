"""Machine-checkable compatibility matrix enforcing D72 evidence rules.

No platform, ROS distribution, architecture, or transport combination may be
reported as supported unless an explicit ``status == "verified"`` entry with a
non-empty ``evidence_ref`` exists for that exact ``(feature, distro, arch)``
tuple. Values are never extrapolated across architectures or distributions.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Literal

SupportStatus = Literal["verified", "untested", "blocked", "unsupported"]

_VALID_STATUSES: frozenset[str] = frozenset({"verified", "untested", "blocked", "unsupported"})

REFERENCE_COMBINATIONS: tuple[tuple[str, str, str], ...] = (
    ("humble", "22.04", "x86_64"),
    ("jazzy", "24.04", "x86_64"),
    ("humble", "22.04", "aarch64"),
    ("jazzy", "24.04", "aarch64"),
)

_ARCH_ALIASES: dict[str, str] = {
    "x86_64": "x86_64",
    "x86-64": "x86_64",
    "amd64": "x86_64",
    "aarch64": "aarch64",
    "arm64": "aarch64",
}


def normalize_arch(arch: str) -> str:
    """Normalize synonymous CPU arch labels without merging distinct architectures."""
    cleaned = arch.strip().lower()
    return _ARCH_ALIASES.get(cleaned, cleaned)


def normalize_distro(distro: str) -> str:
    """Normalize a ROS distribution identifier."""
    return distro.strip().lower()


@dataclass(frozen=True, slots=True)
class CompatibilityEntry:
    """Single evidence-backed row in the KINEVIUM compatibility matrix (D72)."""

    feature: str
    distro: str
    os_release: str
    arch: str
    status: SupportStatus
    evidence_ref: str = ""
    versions: dict[str, str] = field(default_factory=dict)
    notes: str = ""

    def __post_init__(self) -> None:
        if not self.feature.strip():
            raise ValueError("feature must not be empty")
        if self.status not in _VALID_STATUSES:
            raise ValueError(f"invalid status {self.status!r}; expected one of {_VALID_STATUSES}")
        if self.status == "verified" and not self.evidence_ref.strip():
            raise ValueError(
                f"D72 violation: verified entry for ({self.feature}, {self.distro}, {self.arch}) "
                "must include a non-empty evidence_ref"
            )


def _matching_entries(
    matrix: Sequence[CompatibilityEntry],
    feature: str,
    distro: str,
    arch: str,
) -> list[CompatibilityEntry]:
    target_feature = feature.strip()
    target_distro = normalize_distro(distro)
    target_arch = normalize_arch(arch)
    return [
        entry
        for entry in matrix
        if entry.feature.strip() == target_feature
        and normalize_distro(entry.distro) == target_distro
        and normalize_arch(entry.arch) == target_arch
    ]


def resolve_entry(
    matrix: Sequence[CompatibilityEntry],
    feature: str,
    distro: str,
    arch: str,
) -> CompatibilityEntry | None:
    """Return the exact entry for ``(feature, distro, arch)``, or None if absent/conflicting."""
    matches = _matching_entries(matrix, feature, distro, arch)
    if len(matches) != 1:
        return None
    return matches[0]


def is_feature_supported(
    matrix: Sequence[CompatibilityEntry],
    feature: str,
    distro: str,
    arch: str,
) -> bool:
    """Return True ONLY for an unambiguous verified entry matching the exact tuple.

    Never extrapolates from ``x86_64`` to ``aarch64`` or between ROS distributions.
    """
    matches = _matching_entries(matrix, feature, distro, arch)
    if not matches:
        return False
    statuses = {entry.status for entry in matches}
    if statuses != {"verified"}:
        return False
    return all(bool(entry.evidence_ref.strip()) for entry in matches)


def format_support_summary(
    matrix: Sequence[CompatibilityEntry],
    feature: str,
    distro: str,
    arch: str,
) -> str:
    """Format a truthful status line that never claims support for unverified tuples."""
    norm_distro = normalize_distro(distro)
    norm_arch = normalize_arch(arch)
    matches = _matching_entries(matrix, feature, norm_distro, norm_arch)
    if not matches:
        return f"{feature} ({norm_distro}/{norm_arch}): untested — no matrix entry"
    statuses = {entry.status for entry in matches}
    if len(statuses) > 1:
        return f"{feature} ({norm_distro}/{norm_arch}): blocked — conflicting matrix entries"
    entry = matches[0]
    if entry.status == "verified" and entry.evidence_ref.strip():
        return f"{feature} ({norm_distro}/{norm_arch}): verified [{entry.evidence_ref}]"
    if entry.status == "untested":
        detail = f" ({entry.notes})" if entry.notes else ""
        return f"{feature} ({norm_distro}/{norm_arch}): untested{detail}"
    if entry.status == "blocked":
        detail = f" ({entry.notes})" if entry.notes else ""
        return f"{feature} ({norm_distro}/{norm_arch}): blocked{detail}"
    detail = f" ({entry.notes})" if entry.notes else ""
    return f"{feature} ({norm_distro}/{norm_arch}): unsupported{detail}"


def format_matrix_table(matrix: Sequence[CompatibilityEntry]) -> str:
    """Render compatibility entries as a Markdown table with exact per-tuple statuses."""
    lines = [
        "| Feature | Distro | OS | Arch | Status | Evidence | Notes |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for entry in matrix:
        evidence = entry.evidence_ref or "—"
        notes = entry.notes or "—"
        lines.append(
            f"| `{entry.feature}` | {entry.distro} | {entry.os_release} | {entry.arch} "
            f"| `{entry.status}` | {evidence} | {notes} |"
        )
    return "\n".join(lines)


_TABLE_HEADER = ("feature", "distro", "os", "arch", "status", "evidence", "notes")


def _strip_cell(cell: str) -> str:
    return cell.strip().strip("`").strip()


def parse_matrix_markdown(text: str) -> list[CompatibilityEntry]:
    """Parse the Markdown tables in ``docs/compatibility/matrix.md`` into entries.

    Only tables whose header is ``Feature | Distro | OS | Arch | Status | Evidence | Notes`` are
    read. An evidence cell of ``—`` or ``-`` means "no evidence". Raises ``ValueError`` for an
    unknown status or a ``verified`` row without evidence (via :class:`CompatibilityEntry`).
    """
    entries: list[CompatibilityEntry] = []
    in_table = False
    for raw in text.splitlines():
        line = raw.strip()
        if not line.startswith("|"):
            in_table = False
            continue
        cells = [_strip_cell(c) for c in line.strip("|").split("|")]
        if tuple(c.lower() for c in cells) == _TABLE_HEADER:
            in_table = True
            continue
        if not in_table or all(set(c) <= {"-", ":", " "} for c in cells):
            continue
        if len(cells) != len(_TABLE_HEADER):
            raise ValueError(f"malformed matrix row ({len(cells)} cells): {line!r}")
        feature, distro, os_release, arch, status, evidence, notes = cells
        if evidence in {"—", "-"}:
            evidence = ""
        if notes in {"—", "-"}:
            notes = ""
        entries.append(
            CompatibilityEntry(
                feature=feature,
                distro=distro,
                os_release=os_release,
                arch=arch,
                status=status,  # type: ignore[arg-type]
                evidence_ref=evidence,
                notes=notes,
            )
        )
    return entries
