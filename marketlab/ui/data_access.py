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
from marketlab.live.feed import DEFAULT_LIVE_DIR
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
    live_dir: Path = DEFAULT_LIVE_DIR

    @classmethod
    def from_environment(cls) -> "Paths":
        """Defaults, each overridable by an environment variable (used on the server and in tests)."""
        env = os.environ.get
        return cls(
            config_dir=Path(env("MARKETLAB_CONFIG_DIR", str(DEFAULT_CONFIG_DIR))),
            db_path=Path(env("MARKETLAB_DB_PATH", str(DEFAULT_DB_PATH))),
            data_root=Path(env("MARKETLAB_DATA_ROOT", str(DEFAULT_DATA_ROOT))),
            report_dir=Path(env("MARKETLAB_REPORT_DIR", str(DEFAULT_REPORT_DIR))),
            live_dir=Path(env("MARKETLAB_LIVE_DIR", str(DEFAULT_LIVE_DIR))),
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
            "source_file": Path(m.get("source", {}).get("raw_file", "")).name or None,
            "server_clock": m.get("timezone", {}).get("server_clock"),
            "has_file": (paths.data_root / m["result"]["path"]).exists() if m.get("result") else False,
        })
    return pd.DataFrame(rows, columns=["dataset_id", "kind", "instrument", "timeframe", "rows", "rows_with_errors",
                                       "incomplete_candles", "format_verified", "processed_at", "source_file",
                                       "server_clock", "has_file"])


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


def _has_table(paths: Paths, name: str) -> bool:
    return bool(_query(paths, f"SELECT name FROM sqlite_master WHERE type = 'table' AND name = '{name}'"))


def list_strategy_versions(paths: Paths):
    """Every experimental strategy version with its events (read-only; empty on an older database)."""
    from marketlab.research.experimental import VersionView

    if not _has_table(paths, "strategy_versions"):
        return []
    events = _query(paths, "SELECT * FROM strategy_version_events ORDER BY event_id")
    views = []
    for r in _query(paths, "SELECT * FROM strategy_versions ORDER BY created_at, rowid"):
        r["change"], r["evidence"] = json.loads(r["change"]), json.loads(r["evidence"])
        views.append(VersionView(r, [e for e in events if e["version_id"] == r["version_id"]]))
    return views


def list_proposal_events(paths: Paths) -> list[dict[str, Any]]:
    """The owner's dismissals and reopenings of improvement ideas (read-only; empty on an older database)."""
    if not _has_table(paths, "proposal_events"):
        return []
    return _query(paths, "SELECT * FROM proposal_events ORDER BY event_id")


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
    stems = {experiment_id, f"validation_{experiment_id}", f"final_holdout_{experiment_id}",
             f"out_of_sample_{experiment_id}"}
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


def strategy_rules_markdown(doc: str = "docs/STRATEGY_RULES.md") -> str:
    path = PROJECT_ROOT / doc
    if path.parent.resolve() != (PROJECT_ROOT / "docs").resolve() or path.suffix != ".md":
        return "Only documents in the docs folder can be shown."
    return path.read_text(encoding="utf-8") if path.exists() else f"{doc} not found."


def import_history(paths: Paths) -> list[dict[str, Any]]:
    from marketlab.data.importer import read_history

    return read_history(paths.data_root)


def clean_message(text: str, paths: Paths) -> str:
    """An error message without the server's folder names."""
    for folder, label in ((paths.data_root, "data folder"), (paths.report_dir, "reports folder"),
                          (paths.db_path.parent, "database folder"), (paths.config_dir, "settings folder"),
                          (PROJECT_ROOT, "app folder")):
        for variant in {str(Path(folder).resolve()), str(folder)}:
            text = text.replace(variant + os.sep, "").replace(variant, label)
    return text


# --- settings, grouped for people ----------------------------------------------------------------------


_SOURCE = {"broker_specification": "Broker specification", "user_assumption": "Your assumption",
           "stress_test": "Stress-test assumption", "actual_historical": "Actual historical data", None: "—"}


def settings_sections(paths: Paths) -> list[dict[str, Any]]:
    """The configuration as sections of rows: setting, value, type (Required / Optional / Assumption), source."""
    config = load_config(paths.config_dir)
    research, sessions = config.research, config.sessions
    acc, crit, periods = research.account, research.acceptance_criteria, research.periods

    def value(v: Any, unit: str = "") -> str:
        return "not set" if v is None else f"{v}{unit}"

    def period(p: Any) -> str:
        return f"{p.start} to {p.end}" if p.is_set() else "not set"

    sections: list[dict[str, Any]] = [
        {"title": "Account and risk", "about": "The simulated account every test starts from.", "rows": [
            ("Account currency", value(acc.currency), "Required", "Your choice"),
            ("Starting balance", value(acc.starting_balance), "Required", "Your choice"),
            ("Risk per trade", value(acc.risk_per_trade_percent, "%"), "Required", "Your choice"),
        ]},
        {"title": "Research periods", "about": "Fixed before testing. The final holdout is reserved for one last test.",
         "rows": [
            ("Development period", period(periods.development), "Required", "Fixed 2026-12-23"),
            ("Validation period", period(periods.validation), "Required", "Fixed 2026-12-23"),
            ("Final holdout", period(periods.holdout), "Required", "Protected in code"),
         ]},
        {"title": "Pass/fail rules", "about": f"Status: {crit.status}"
                                              + (f" on {crit.fixed_on}" if getattr(crit, "fixed_on", None) else "")
                                              + ". Never changed after seeing results; any change "
                                              "is recorded permanently.", "rows": [
            (k.replace("_", " ").capitalize(), "not used" if v is None else str(v),
             "Optional" if v is None else "Required", "Fixed before testing")
            for k, v in crit.model_dump(mode="json").items() if k not in {"status", "fixed_on"}
        ]},
    ]
    for symbol, spec in config.instruments.instruments.items():
        sections.append({"title": f"Instrument: {symbol}", "about": f"Broker: {spec.broker.name or 'not set'}. "
                         f"Verification: {spec.verification_status}.", "rows": [
            ("Contract size", value(spec.contract_size), "Required", "Broker specification"),
            ("Tick size", value(spec.tick_size), "Required", "Broker specification"),
            ("Tick value", value(spec.tick_value), "Required", "Broker specification"),
            ("Price digits", value(spec.price_precision), "Required", "Broker specification"),
            ("Lots (min / max / step)", f"{value(spec.min_lot)} / {value(spec.max_lot)} / {value(spec.volume_step)}",
             "Required", "Broker specification"),
        ]})
        sections.append({"title": f"Trading costs: {symbol}", "about": "Every headline result includes these. Unknown "
                         "costs are never treated as zero.", "rows": [
            ("Spread", f"{spec.spread.model}: {value(spec.spread.fixed_points)} points",
             "Assumption" if spec.spread.source_category != "actual_historical" else "Required",
             _SOURCE.get(spec.spread.source_category, spec.spread.source_category)),
            ("Slippage", f"{value(spec.slippage.points)} points per market fill", "Assumption",
             _SOURCE.get(spec.slippage.source_category, spec.slippage.source_category)),
            ("Commission", f"{spec.commission.type}" + (f": {spec.commission.amount} {spec.commission.currency}"
                                                        if spec.commission.amount else ""),
             "Assumption" if spec.commission.source_category == "user_assumption" else "Required",
             _SOURCE.get(spec.commission.source_category, spec.commission.source_category)),
            ("Swap (long / short)", f"{value(spec.swap.long)} / {value(spec.swap.short)} {spec.swap.method or ''}"
             + (" (swap-free account)" if spec.swap.is_swap_free() else ""), "Required",
             _SOURCE.get(spec.swap.source_category, spec.swap.source_category)),
        ]})
    sections.append({"title": "Time and sessions", "about": "All prices are stored in UTC; this is how broker time is "
                     "converted.", "rows": [
        ("Broker server timezone", value(sessions.broker_server_timezone), "Required",
         (sessions.broker_timezone_source or "—").split(". ")[0]),
        *((f"Session: {name}", f"{w.start}–{w.end} {w.timezone}", "Optional", "Your choice")
          for name, w in sessions.sessions.items()),
    ]})
    return sections
