"""`python -m marketlab validate`: from a synthetic MT5 export to a recorded verdict, and every refusal.

The export is SYNTHETIC (random walk) and the config uses TEST-ONLY values. Nothing here is a
result about gold.
"""

from __future__ import annotations

import os
import stat
from pathlib import Path

import numpy as np
import pandas as pd

from marketlab.__main__ import main
from marketlab.data.raw_store import sha256_file
from marketlab.research.holdout import FINAL_HOLDOUT_CONFIRMATION
from marketlab.research.registry import ExperimentRegistry


def _write_mt5_export(path: Path, freq: str, start: str, end: str, seed: int = 4) -> None:
    rng = np.random.default_rng(seed)
    t = pd.date_range(start, end, freq=freq)
    t = t[t.day_of_week < 5]
    c = np.round(2000 + np.cumsum(rng.normal(0, 0.7, len(t))), 2)
    o = np.r_[2000.0, c[:-1]]
    h = np.round(np.maximum(o, c) + 0.3, 2)
    lo = np.round(np.minimum(o, c) - 0.3, 2)
    lines = ["<DATE>\t<TIME>\t<OPEN>\t<HIGH>\t<LOW>\t<CLOSE>\t<TICKVOL>\t<VOL>\t<SPREAD>"]
    lines += [f"{ts:%Y.%m.%d}\t{ts:%H:%M:%S}\t{a:.2f}\t{b:.2f}\t{d:.2f}\t{e:.2f}\t50\t0\t20"
              for ts, a, b, d, e in zip(t, o, h, lo, c)]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _base_args(tmp_path: Path, config_dir: Path) -> list[str]:
    return ["--config-dir", str(config_dir), "--db-path", str(tmp_path / "db.sqlite"),
            "--log-dir", str(tmp_path / "logs"), "--data-root", str(tmp_path / "data")]


def _import_and_process(tmp_path: Path, base: list[str], name: str, timeframe: str, *extra: str) -> str:
    src = tmp_path / name
    assert main(base + ["data", "import", str(src)]) == 0
    raw = tmp_path / "data" / "raw" / "XAUUSD" / name
    assert main(base + ["data", "process", str(raw), "--timeframe", timeframe, *extra]) == 0
    [manifest] = [p for p in (tmp_path / "data" / "manifests").glob(f"XAUUSD_{timeframe}_*.json")
                  if not p.name.endswith(".validation.json") and "__" not in p.name]
    return manifest.stem


def test_validate_end_to_end_then_final_holdout(tmp_path: Path, ready_config_dir: Path, capsys) -> None:
    base = _base_args(tmp_path, ready_config_dir)
    _write_mt5_export(tmp_path / "XAUUSD_M15.csv", "15min", "2024-01-01", "2024-12-31 23:45")
    dataset_id = _import_and_process(tmp_path, base, "XAUUSD_M15.csv", "M15")
    capsys.readouterr()

    code = main(base + ["validate", dataset_id, "--folds", "2", "--report-dir", str(tmp_path / "reports")])
    out = capsys.readouterr().out
    assert code == 0
    assert "MLH-1 v0.1 on " + dataset_id in out
    verdict = next(line for line in out.splitlines() if line.startswith("VERDICT: "))
    assert verdict.split()[1] in {"PASS", "FAIL", "INCONCLUSIVE"}   # approved, no failed runs: never INVALID
    assert "not a guarantee of future profit" in out

    registry = ExperimentRegistry(tmp_path / "db.sqlite")
    experiments = registry.list_experiments()
    # 2 folds + development + 3 spread levels + zero-cost + 10 parameter runs + 1 summary = 18
    assert len(experiments) == 18
    processed = tmp_path / "data" / "processed" / f"{dataset_id}.csv"
    assert {e["dataset_hash"] for e in experiments} == {sha256_file(processed)}
    assert registry.list_holdout_events() == []

    # Final holdout: refused without the exact sentence, then run once and recorded.
    assert main(base + ["validate", dataset_id, "--final-holdout", "--confirm", "yes", "--reason", "x"]) == 1
    assert registry.list_holdout_events() == []
    code = main(base + ["validate", dataset_id, "--final-holdout", "--confirm", FINAL_HOLDOUT_CONFIRMATION,
                        "--reason", "test of the final evaluation path", "--report-dir", str(tmp_path / "reports")])
    assert code == 0 and "FINAL HOLDOUT EVALUATION" in capsys.readouterr().out
    assert [e["event_type"] for e in registry.list_holdout_events()] == ["accessed"]


def test_validate_refuses_before_reading_data_when_not_ready(tmp_path: Path, unready_config_dir: Path) -> None:
    assert main(_base_args(tmp_path, unready_config_dir) + ["validate", "anything"]) == 2
    assert not (tmp_path / "db.sqlite").exists() or ExperimentRegistry(tmp_path / "db.sqlite").list_experiments() == []


def test_clean_dataset_loads_without_warnings(tmp_path: Path, ready_config_dir: Path) -> None:
    import warnings

    from marketlab.backtest.runner import load_processed_dataset

    base = _base_args(tmp_path, ready_config_dir)
    _write_mt5_export(tmp_path / "XAUUSD_M15.csv", "15min", "2024-01-02", "2024-01-03 23:45")
    dataset_id = _import_and_process(tmp_path, base, "XAUUSD_M15.csv", "M15")
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        bars, info = load_processed_dataset(tmp_path / "data" / "processed" / f"{dataset_id}.csv")
    assert info["error_rows"] == 0 and len(bars) == 192


def test_validate_refuses_unusable_datasets(tmp_path: Path, ready_config_dir: Path) -> None:
    import pytest

    from marketlab.research.datasets import ResearchDatasetError, load_research_dataset

    base = _base_args(tmp_path, ready_config_dir)
    root = tmp_path / "data"
    assert main(base + ["validate", "XAUUSD_M15_doesnotexist"]) == 1
    with pytest.raises(ResearchDatasetError, match="no manifest"):
        load_research_dataset("XAUUSD_M15_doesnotexist", root)

    _write_mt5_export(tmp_path / "XAUUSD_H1.csv", "1h", "2024-01-01", "2024-01-31 23:00")
    h1 = _import_and_process(tmp_path, base, "XAUUSD_H1.csv", "H1", "--resample", "H4")
    assert main(base + ["validate", h1]) == 1                                             # MLH-1 needs M15
    assert load_research_dataset(h1, root).timeframe == "H1"
    assert main(base + ["validate", f"{h1}__H4_server"]) == 1
    with pytest.raises(ResearchDatasetError, match="resampled"):
        load_research_dataset(f"{h1}__H4_server", root)
    assert main(base + ["validate", h1, "--confirm", "x"]) == 1                           # --confirm without --final-holdout

    csv = root / "processed" / f"{h1}.csv"
    os.chmod(csv, os.stat(csv).st_mode | stat.S_IWUSR)
    with csv.open("a", encoding="utf-8") as f:
        f.write("\n")
    with pytest.raises(ResearchDatasetError, match="manifest hash"):
        load_research_dataset(str(csv), root)
    assert ExperimentRegistry(tmp_path / "db.sqlite").list_experiments() == []


def test_validate_mlh2_end_to_end(tmp_path: Path, ready_config_dir: Path, capsys) -> None:
    base = _base_args(tmp_path, ready_config_dir)
    _write_mt5_export(tmp_path / "XAUUSD_M15.csv", "15min", "2024-01-01", "2024-12-31 23:45")
    dataset_id = _import_and_process(tmp_path, base, "XAUUSD_M15.csv", "M15")
    reports = ["--report-dir", str(tmp_path / "reports")]
    assert main(base + ["validate", dataset_id, "--strategy", "MLH-2", "--folds", "2",
                        "--no-parameter-sensitivity", *reports]) == 0
    out = capsys.readouterr().out
    assert "MLH-2 v0.1" in out and "VERDICT:" in out
    summaries = [e for e in ExperimentRegistry(tmp_path / "db.sqlite").list_experiments() if e.get("verdict")]
    assert [(e["strategy_name"], e["strategy_version"]) for e in summaries] == [("MLH-2", "0.1")]


def test_validate_mlh3_end_to_end(tmp_path: Path, ready_config_dir: Path, capsys) -> None:
    base = _base_args(tmp_path, ready_config_dir)
    _write_mt5_export(tmp_path / "XAUUSD_M15.csv", "15min", "2024-01-01", "2024-12-31 23:45")
    dataset_id = _import_and_process(tmp_path, base, "XAUUSD_M15.csv", "M15")
    assert main(base + ["validate", dataset_id, "--strategy", "MLH-3", "--folds", "2", "--no-parameter-sensitivity",
                        "--report-dir", str(tmp_path / "reports")]) == 0
    assert "MLH-3 v0.1" in capsys.readouterr().out
    summaries = [e for e in ExperimentRegistry(tmp_path / "db.sqlite").list_experiments() if e.get("verdict")]
    assert [(e["strategy_name"], e["strategy_version"]) for e in summaries] == [("MLH-3", "0.1")]
