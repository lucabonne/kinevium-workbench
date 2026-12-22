"""Scanner logic of scripts/check_journald_secrets.py (P0-06, KL-16). The systemd run is in CI."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location(
    "check_journald_secrets", ROOT / "scripts" / "check_journald_secrets.py"
)
assert _spec and _spec.loader
cj = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cj)

KIND = "PRIVATE " + "KEY"  # split so that the credential scanner does not see a key header
PEM = f"-----BEGIN {KIND}-----\nAAAAsynthetic1\nBBBBsynthetic2\n-----END {KIND}-----\n"


def test_any_single_key_line_or_a_token_inside_a_uri_is_a_leak() -> None:
    labelled = {"key": cj.key_lines(PEM), "token": ["synthetic-token"]}
    assert cj.find_leaks(b"MESSAGE=nothing here\n", labelled) == []
    assert cj.find_leaks(b"MESSAGE=x BBBBsynthetic2 y\n", labelled) == ["key"]
    leaked = cj.find_leaks(b"MESSAGE=kinevium://pair?token=synthetic-token&v=1\n", labelled)
    assert leaked == ["token"]


def test_pem_armour_is_not_treated_as_secret() -> None:
    assert cj.key_lines(PEM) == ["AAAAsynthetic1", "BBBBsynthetic2"]


@pytest.mark.parametrize("values", [[], [""]])
def test_an_empty_search_is_an_error_not_a_pass(values: list[str]) -> None:
    with pytest.raises(ValueError, match="nothing to search for: token"):
        cj.find_leaks(b"MESSAGE=x\n", {"token": values})
