"""Shared test helpers. Tests never touch the real config/, db/ or logs/ folders."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
import yaml

from marketlab.config import PROJECT_ROOT


@pytest.fixture
def config_dir(tmp_path: Path) -> Path:
    """A temporary copy of the real config folder that a test may freely edit."""
    target = tmp_path / "config"
    shutil.copytree(PROJECT_ROOT / "config", target)
    return target


@pytest.fixture
def unready_config_dir(config_dir: Path) -> Path:
    """A copy of the real config with the research periods and broker clock removed: not ready to validate."""
    edit_yaml(config_dir / "sessions.yaml",
              lambda d: d.update({"broker_server_timezone": None, "broker_timezone_source": None}))
    edit_yaml(config_dir / "research.yaml",
              lambda d: d["periods"].update({k: {"start": None, "end": None}
                                             for k in ("development", "validation", "holdout")}))
    return config_dir


def edit_yaml(path: Path, change) -> None:
    """Load a YAML file, let `change(data)` modify it, and write it back."""
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    change(data)
    path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")


# Fictional values used ONLY to test the "broker_verified" rule. They are not real
# broker specifications and must never be copied into config/instruments.yaml.
TEST_ONLY_COMPLETE_INSTRUMENT = {
    "symbol": "XAUUSD",
    "description": "test fixture",
    "broker": {"name": "Test Broker", "server": "Test-Server", "account_currency": "USD"},
    "specification_source": "unit-test fixture",
    "verification_status": "broker_verified",
    "contract_size": 100.0,
    "tick_size": 0.01,
    "tick_value": 1.0,
    "price_precision": 2,
    "min_lot": 0.01,
    "max_lot": 50.0,
    "volume_step": 0.01,
    "commission": {"type": "none", "amount": None, "currency": None, "source_category": "broker_specification"},
    "spread": {"model": "historical_bid_ask", "fixed_points": None, "source_category": "actual_historical"},
    "slippage": {"points": 5.0, "source_category": "user_assumption"},
    "swap": {
        "method": "points",
        "long": -50.0,
        "short": 20.0,
        "triple_swap_day": "wednesday",
        "rollover_time": "00:00",
        "source_category": "broker_specification",
    },
}


@pytest.fixture
def ready_config_dir(config_dir: Path) -> Path:
    """A config copy with every M5 input filled in with TEST-ONLY values (fictional instrument, 2024 periods)."""
    from tests.test_backtest.fictional import SPEC_DATA

    edit_yaml(config_dir / "instruments.yaml", lambda d: d["instruments"].update({"XAUUSD": SPEC_DATA}))
    edit_yaml(config_dir / "sessions.yaml", lambda d: d.update({"broker_server_timezone": "Etc/UTC"}))

    def research(d):
        d["account"] = {"currency": "USD", "starting_balance": 10000.0, "risk_per_trade_percent": 1.0,
                        "daily_loss_limit_percent": 3.5, "max_open_risk_percent": 2.5, "max_open_positions": 2,
                        "max_exposure_multiple": 20}
        d["periods"] = {
            "development": {"start": "2024-01-01", "end": "2024-06-30"},
            "validation": {"start": "2024-07-01", "end": "2024-09-30"},
            "holdout": {"start": "2024-10-01", "end": "2024-12-31"},
        }
        d["acceptance_criteria"].update({"status": "fixed", "fixed_on": "2026-12-22", "min_trades": 30,
                                         "min_profit_factor": 1.1, "min_expectancy_r": 0.05, "max_drawdown_percent": 25.0})
        # The real automated-research plan uses 2020-2025 dates that clash with these TEST-ONLY periods;
        # tests of the research engine add their own test plan (tests/test_research/test_research_engine.py).
        d.pop("automated_research", None)

    edit_yaml(config_dir / "research.yaml", research)
    return config_dir
