"""Pure-Python checks for the deterministic reference graph generator (P0-15, E03)."""

from __future__ import annotations

from kinevium_core.benchmark.synthetic_graph import (
    build_reference_graph,
    model_digest,
    project_node_graph,
)


def test_reference_graph_is_deterministic_and_exact() -> None:
    a = build_reference_graph()
    b = build_reference_graph()
    assert model_digest(a) == model_digest(b)
    nodes, edges = project_node_graph(a)
    assert (len(nodes), len(edges)) == (500, 2000)
    assert a.validate_references() == []


def test_small_graph_and_seed_sensitivity() -> None:
    nodes, edges = project_node_graph(build_reference_graph(7, nodes=100, edges=250))
    assert (len(nodes), len(edges)) == (100, 250)
    assert model_digest(build_reference_graph(1)) != model_digest(build_reference_graph(2))
