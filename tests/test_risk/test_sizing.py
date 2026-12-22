"""Position sizing with hand-calculated results (fictional instrument)."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from marketlab.config import PROJECT_ROOT
from marketlab.risk.sizing import size_position
from tests.test_backtest.fictional import models


def test_hand_calculated_size() -> None:
    instrument, _ = models()
    # budget 10,000 * 1% = 100; loss per lot = 1.40 / 0.01 * 1.00 = 140; 100 / 140 = 0.714.. -> 0.71
    result = size_position(10_000, 1.0, 100.40, 99.00, instrument)
    assert result.lots == 0.71
    assert result.risk_money_at_stop == pytest.approx(99.40)
    assert result.risk_money_at_stop <= result.risk_money_budget


def test_too_small_for_min_lot_is_rejected_not_rounded_up() -> None:
    instrument, _ = models()
    # budget 100 * 1% = 1.00; loss per lot = 50.00 / 0.01 = 5000; 0.0002 lots < 0.01 minimum
    result = size_position(100, 1.0, 2050.0, 2000.0, instrument)
    assert not result.accepted and "minimum lot" in result.rejected_reason


def test_capped_at_max_lot() -> None:
    instrument, _ = models()
    result = size_position(10_000_000, 2.0, 100.0, 99.99, instrument)  # would be 200,000 lots
    assert result.lots == 50.0 and result.capped_at_max_lot


def test_stop_equal_to_entry_is_rejected() -> None:
    instrument, _ = models()
    assert not size_position(10_000, 1.0, 100.0, 100.0, instrument).accepted


def test_risk_module_never_imports_strategies() -> None:
    for path in Path(PROJECT_ROOT, "marketlab", "risk").glob("*.py"):
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                assert "strategies" not in (node.module or ""), path
            if isinstance(node, ast.Import):
                assert all("strategies" not in a.name for a in node.names), path
