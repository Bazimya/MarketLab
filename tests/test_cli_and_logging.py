"""Tests for the command line (python -m marketlab) and logging setup."""

from __future__ import annotations

import logging
from pathlib import Path

from marketlab.__main__ import main
from marketlab.logging_setup import setup_logging
from tests.conftest import edit_yaml


def test_status_runs_and_lists_missing_values(unready_config_dir: Path, tmp_path: Path, capsys) -> None:
    code = main(["--config-dir", str(unready_config_dir), "--db-path", str(tmp_path / "x.sqlite"),
                 "--log-dir", str(tmp_path / "logs"), "status"])
    out = capsys.readouterr().out
    assert code == 0
    assert "MISSING" in out and "broker_server_timezone" in out
    assert "NOT DEFINED" in out  # holdout


def test_init_db_creates_the_database(config_dir: Path, tmp_path: Path) -> None:
    db = tmp_path / "db" / "marketlab.sqlite"
    code = main(["--config-dir", str(config_dir), "--db-path", str(db), "--log-dir", str(tmp_path / "logs"), "init-db"])
    assert code == 0 and db.is_file()


def test_bad_config_exits_with_code_2(config_dir: Path, tmp_path: Path) -> None:
    edit_yaml(config_dir / "research.yaml", lambda d: d["account"].update({"risk_per_trade_percent": -1}))
    code = main(["--config-dir", str(config_dir), "--log-dir", str(tmp_path / "logs"), "status"])
    assert code == 2


def test_logging_writes_to_file_without_duplicates(tmp_path: Path) -> None:
    setup_logging(tmp_path)
    logger = setup_logging(tmp_path)  # second call must not add a second set of handlers
    logger.info("hello research")
    for handler in logger.handlers:
        handler.flush()
    lines = (tmp_path / "marketlab.log").read_text(encoding="utf-8").splitlines()
    assert len([line for line in lines if "hello research" in line]) == 1
    assert lines[-1].split(" ")[0].endswith("Z")  # UTC timestamp
    assert len(logger.handlers) == 2
    logging.getLogger("marketlab").handlers.clear()
