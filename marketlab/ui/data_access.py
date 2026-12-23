"""Read-only access to what the research engine recorded, shaped for display.

Every function here only READS: config files, dataset manifests, the experiment database and report
files. Nothing is calculated, and nothing is created: a missing database or folder simply means
"nothing recorded yet".
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

import pandas as pd

from marketlab.config import DEFAULT_CONFIG_DIR, PROJECT_ROOT, ConfigError, config_hash, load_config
from marketlab.data.raw_store import DEFAULT_DATA_ROOT
from marketlab.research.registry import DEFAULT_DB_PATH, git_state
from marketlab.research.validation import readiness_problems
from marketlab.strategies import APPROVED_STRATEGIES

DEFAULT_REPORT_DIR = PROJECT_ROOT / "reports"

# Metrics shown in the experiments table, in this order (values come from the stored metrics).
TABLE_METRICS = ["trades", "net_profit", "profit_factor", "expectancy_r", "max_drawdown_percent", "win_rate"]


@dataclass(frozen=True)
class Paths:
    config_dir: Path
    db_path: Path
    data_root: Path
    report_dir: Path

    @classmethod
    def from_environment(cls) -> "Paths":
        """Defaults, each overridable by an environment variable (used on the server and in tests)."""
        env = os.environ.get
        return cls(
            config_dir=Path(env("MARKETLAB_CONFIG_DIR", str(DEFAULT_CONFIG_DIR))),
            db_path=Path(env("MARKETLAB_DB_PATH", str(DEFAULT_DB_PATH))),
            data_root=Path(env("MARKETLAB_DATA_ROOT", str(DEFAULT_DATA_ROOT))),
            report_dir=Path(env("MARKETLAB_REPORT_DIR", str(DEFAULT_REPORT_DIR))),
        )


# --- project status ---------------------------------------------------------------------------------


def project_status(paths: Paths) -> dict[str, Any]:
    commit, dirty = git_state()
    revision_file = PROJECT_ROOT / "REVISION"  # written by deploy/deploy_dashboard.sh (no git on the server)
    if commit is None and revision_file.exists():
        commit = revision_file.read_text(encoding="utf-8").strip()
    status: dict[str, Any] = {
        "git_commit": commit[:24] if commit else None,
        "git_dirty": dirty,
        "db_exists": paths.db_path.exists(),
        "strategies": [
            {"name": m.NAME, "version": m.VERSION, "timeframe": m.TIMEFRAME, "approval": m.APPROVAL}
            for m in APPROVED_STRATEGIES.values()
        ],
    }
    try:
        config = load_config(paths.config_dir)
    except ConfigError as exc:
        status["config_error"] = str(exc)
        return status
    research = config.research
    holdout = research.periods.holdout
    status.update(
        config_error=None,
        config_hash=config_hash(config)[:16],
        instruments={s: spec.verification_status for s, spec in config.instruments.instruments.items()},
        periods={name: (f"{p.start} .. {p.end}" if p.is_set() else None)
                 for name, p in (("development", research.periods.development),
                                 ("validation", research.periods.validation), ("holdout", holdout))},
        criteria_status=research.acceptance_criteria.status,
        criteria=research.acceptance_criteria.model_dump(mode="json"),
        broker_timezone=config.sessions.broker_server_timezone,
        readiness_problems=readiness_problems(config),
        missing=config.missing_report(),
    )
    return status


# --- datasets ------------------------------------------------------------------------------------------


def list_datasets(paths: Paths) -> pd.DataFrame:
    manifest_dir = paths.data_root / "manifests"
    rows = []
    for path in sorted(manifest_dir.glob("*.json")) if manifest_dir.exists() else []:
        if path.name.endswith(".validation.json"):
            continue
        m = json.loads(path.read_text(encoding="utf-8"))
        records = m.get("records", {})
        details = m.get("processing", {}).get("details", {})
        rows.append({
            "dataset_id": m["dataset_id"],
            "kind": m.get("kind"),
            "instrument": m.get("instrument"),
            "timeframe": m.get("timeframe"),
            "rows": records.get("total", details.get("candles")),
            "rows_with_errors": records.get("rows_with_errors"),
            "incomplete_candles": details.get("incomplete_candles"),
            "format_verified": m.get("source", {}).get("format_verified"),
            "processed_at": m.get("processed_at"),
        })
    return pd.DataFrame(rows, columns=["dataset_id", "kind", "instrument", "timeframe", "rows", "rows_with_errors",
                                       "incomplete_candles", "format_verified", "processed_at"])


def dataset_manifest(paths: Paths, dataset_id: str) -> dict[str, Any]:
    return json.loads((paths.data_root / "manifests" / f"{dataset_id}.json").read_text(encoding="utf-8"))


def dataset_validation_report(paths: Paths, dataset_id: str) -> Optional[dict[str, Any]]:
    path = paths.data_root / "manifests" / f"{dataset_id}.validation.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


# --- experiment database (opened read-only) ---------------------------------------------------------------


def _query(paths: Paths, sql: str) -> list[dict[str, Any]]:
    if not paths.db_path.exists():
        return []
    conn = sqlite3.connect(f"file:{paths.db_path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in conn.execute(sql).fetchall()]
    finally:
        conn.close()


def _decode(record: dict[str, Any]) -> dict[str, Any]:
    for key in ("timeframes", "cost_assumptions", "metrics"):
        if record.get(key):
            record[key] = json.loads(record[key])
    return record


def list_experiments(paths: Paths) -> list[dict[str, Any]]:
    """Every recorded experiment, newest first, failed and abandoned ones included."""
    return [_decode(r) for r in _query(paths, "SELECT * FROM experiments ORDER BY created_at DESC, rowid DESC")]


def experiments_table(experiments: list[dict[str, Any]]) -> pd.DataFrame:
    rows = []
    for e in experiments:
        metrics = e.get("metrics") or {}
        headline = metrics.get("headline", metrics)  # validation summaries keep their numbers under 'headline'
        rows.append({
            "experiment_id": e["experiment_id"],
            "created_at": e["created_at"],
            "kind": _kind(e),
            "part_of": parent_summary_id(e),
            "strategy": f"{e['strategy_name']} v{e['strategy_version']}",
            "dataset_id": e["dataset_id"],
            "date_range": f"{e['date_range_start']} .. {e['date_range_end']}",
            "status": e["status"],
            "verdict": e.get("verdict"),
            **{k: headline.get(k) for k in TABLE_METRICS},
            "notes": e.get("notes", ""),
        })
    return pd.DataFrame(rows)


def _kind(e: dict[str, Any]) -> str:
    """What kind of record this is, from the notes the research module writes."""
    low = (e.get("notes") or "").lower()
    if low.startswith("m5 validation summary"):
        return "validation summary"
    if "final holdout evaluation" in low:
        return "final holdout summary"
    if low.startswith("m5 final holdout"):
        return "final holdout run"
    if low.startswith("m5 "):
        return "validation run"
    return "backtest"


def parent_summary_id(e: dict[str, Any]) -> Optional[str]:
    """For a run that belongs to a validation, the id of its summary experiment."""
    match = re.search(r"\(validation summary ([^)]+)\)", e.get("notes") or "")
    return match.group(1) if match else None


def holdout_events(paths: Paths) -> pd.DataFrame:
    return pd.DataFrame(_query(paths, "SELECT * FROM holdout_events ORDER BY event_id"))


def criteria_changes(paths: Paths) -> pd.DataFrame:
    return pd.DataFrame(_query(paths, "SELECT * FROM criteria_changes ORDER BY change_id"))


# --- report files ----------------------------------------------------------------------------------------


def find_reports(paths: Paths, experiment_id: str) -> dict[str, Optional[Path]]:
    """The report files the engine wrote for an experiment, wherever under the report folder they are."""
    found: dict[str, Optional[Path]] = {"html": None, "text": None, "trades": None}
    if not paths.report_dir.exists():
        return found
    stems = {experiment_id, f"validation_{experiment_id}", f"final_holdout_{experiment_id}"}
    for path in paths.report_dir.rglob(f"*{experiment_id}*"):
        if not path.is_file():
            continue
        if path.name.endswith(".trades.csv") and path.name[: -len(".trades.csv")] in stems:
            found["trades"] = path
        elif path.suffix == ".html" and path.stem in stems:
            found["html"] = path
        elif path.suffix == ".txt" and path.stem in stems:
            found["text"] = path
    return found


def load_trades(path: Optional[Path]) -> Optional[pd.DataFrame]:
    if path is None or not path.exists():
        return None
    trades = pd.read_csv(path)
    for col in ("signal_time", "entry_time", "exit_time"):
        if col in trades:
            trades[col] = pd.to_datetime(trades[col], utc=True)
    return trades


def read_text_file(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def strategy_rules_markdown() -> str:
    path = PROJECT_ROOT / "docs" / "STRATEGY_RULES.md"
    return path.read_text(encoding="utf-8") if path.exists() else "docs/STRATEGY_RULES.md not found."
