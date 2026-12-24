"""The strategy library summarises approved strategies and never invents EDGE v2.1 rules."""

from __future__ import annotations

from pathlib import Path

from marketlab.strategies import APPROVED_STRATEGIES, library

ROOT = Path(__file__).resolve().parents[2]


def test_every_approved_strategy_has_a_card_with_the_running_parameters() -> None:
    assert library.missing_cards() == []
    for name, module in APPROVED_STRATEGIES.items():
        card = library.card(name)
        assert card.runnable and card.version == module.VERSION and card.timeframe == module.TIMEFRAME
        assert card.params == module.DEFAULT_PARAMS and card.sensitivity == module.SENSITIVITY_GRID
        assert (ROOT / card.rules_doc).exists()
        assert "not EDGE v2.1" in card.provenance or "Not EDGE v2.1" in card.provenance


def test_edge_is_listed_as_unavailable_with_no_rules() -> None:
    edge = library.card("EDGE-2.1")
    assert edge is not None and not edge.runnable and edge.key not in APPROVED_STRATEGIES
    assert edge.entry == () and edge.exit == () and edge.conditions == () and edge.params == {}
    assert edge.rules_doc == "docs/STRATEGY_DISCOVERY.md"
