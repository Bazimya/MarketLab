"""Dashboard: password gate, read-only data access, and every page rendering on real records.

The records come from running the actual pipeline on a SYNTHETIC export with TEST-ONLY settings.
"""

from __future__ import annotations

import os
import stat
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from marketlab.__main__ import main
from marketlab.research.holdout import FINAL_HOLDOUT_CONFIRMATION
from marketlab.ui import auth
from marketlab.ui import data_access as da
from tests.test_research.test_validate_command import _base_args, _import_and_process, _write_mt5_export

APP = str(Path(__file__).resolve().parents[2] / "marketlab" / "ui" / "app.py")
PASSWORD = "correct horse battery"
FIXED_SALT = b"0123456789abcdef"


# --- password hashing ------------------------------------------------------------------------------


def test_hash_and_verify() -> None:
    stored = auth.hash_password(PASSWORD, iterations=1000, salt=FIXED_SALT)
    assert stored.startswith("pbkdf2_sha256$1000$") and PASSWORD not in stored
    assert auth.verify_password(PASSWORD, stored)
    assert not auth.verify_password(PASSWORD + "x", stored)
    assert auth.hash_password(PASSWORD) != auth.hash_password(PASSWORD)  # random salt each time


@pytest.mark.parametrize("bad", ["", "plaintext", "md5$1$a$b", "pbkdf2_sha256$x$y$z", "pbkdf2_sha256$1000$!!$!!"])
def test_malformed_hash_never_matches(bad: str) -> None:
    assert auth.verify_password(PASSWORD, bad) is False


def test_short_password_refused() -> None:
    with pytest.raises(auth.PasswordError):
        auth.hash_password("short")


def test_env_file_keeps_other_lines_and_is_owner_only(tmp_path: Path) -> None:
    env = tmp_path / ".env"
    env.write_text("OTHER=1\nMARKETLAB_UI_PASSWORD_HASH='old'\n")
    auth.write_hash_to_env_file(env, "new$hash")
    assert env.read_text().splitlines() == ["OTHER=1", "MARKETLAB_UI_PASSWORD_HASH='new$hash'"]
    assert stat.S_IMODE(os.stat(env).st_mode) == 0o600


# --- read-only data access ---------------------------------------------------------------------------


def test_empty_project_shows_nothing_and_creates_nothing(tmp_path: Path) -> None:
    paths = da.Paths(config_dir=tmp_path / "config", db_path=tmp_path / "db.sqlite",
                     data_root=tmp_path / "data", report_dir=tmp_path / "reports")
    assert da.list_experiments(paths) == [] and da.list_datasets(paths).empty
    assert da.holdout_events(paths).empty and da.find_reports(paths, "x") == {"html": None, "text": None, "trades": None}
    assert not (tmp_path / "db.sqlite").exists()   # reading never creates the database


# --- the app -----------------------------------------------------------------------------------------------


def _app(monkeypatch, tmp_path: Path, password_hash: str | None, config_dir: Path | None = None) -> AppTest:
    monkeypatch.setenv("MARKETLAB_ENV_FILE", str(tmp_path / "no-such.env"))
    if password_hash:
        monkeypatch.setenv(auth.ENV_VAR, password_hash)
    else:
        monkeypatch.delenv(auth.ENV_VAR, raising=False)
    monkeypatch.setenv("MARKETLAB_DB_PATH", str(tmp_path / "db.sqlite"))
    monkeypatch.setenv("MARKETLAB_DATA_ROOT", str(tmp_path / "data"))
    monkeypatch.setenv("MARKETLAB_REPORT_DIR", str(tmp_path / "reports"))
    if config_dir:
        monkeypatch.setenv("MARKETLAB_CONFIG_DIR", str(config_dir))
    return AppTest.from_file(APP, default_timeout=60)


def _sign_in(at: AppTest, password: str) -> AppTest:
    at.text_input[0].input(password)
    at.button[0].click()
    return at.run()


def test_locked_when_no_password_is_set(monkeypatch, tmp_path: Path) -> None:
    at = _app(monkeypatch, tmp_path, None).run()
    assert not at.exception
    assert "No dashboard password is set" in at.error[0].value
    assert len(at.sidebar.radio) == 0 and len(at.text_input) == 0


def test_wrong_password_then_lockout_then_right_password(monkeypatch, tmp_path: Path) -> None:
    at = _app(monkeypatch, tmp_path, auth.hash_password(PASSWORD, iterations=1000)).run()
    _sign_in(at, "not the password")
    assert at.error[0].value == "Wrong password." and len(at.sidebar.radio) == 0
    for _ in range(4):
        _sign_in(at, "still wrong!!")
    assert "Too many wrong passwords" in at.error[0].value       # 5th wrong attempt: locked at once
    at.run()
    assert "Too many wrong passwords" in at.error[0].value and len(at.text_input) == 0   # no form while locked
    at.session_state["locked_until"] = 0.0      # time passes
    _sign_in(at.run(), PASSWORD)
    assert not at.exception and at.sidebar.radio[0].value == "Dashboard"


def test_every_page_renders_on_an_empty_project(monkeypatch, tmp_path: Path) -> None:
    at = _sign_in(_app(monkeypatch, tmp_path, auth.hash_password(PASSWORD, iterations=1000)).run(), PASSWORD)
    for page in at.sidebar.radio[0].options:
        at.sidebar.radio[0].set_value(page).run()
        assert not at.exception, page
    assert at.sidebar.radio[0].value == "Holdout log"
    assert any("never been opened" in s.value for s in at.success)


def test_every_page_renders_real_records(monkeypatch, tmp_path: Path, ready_config_dir: Path) -> None:
    base = _base_args(tmp_path, ready_config_dir)
    _write_mt5_export(tmp_path / "XAUUSD_M15.csv", "15min", "2024-01-01", "2024-12-31 23:45")
    dataset_id = _import_and_process(tmp_path, base, "XAUUSD_M15.csv", "M15")
    reports = ["--report-dir", str(tmp_path / "reports")]
    assert main(base + ["validate", dataset_id, "--folds", "2", "--no-parameter-sensitivity", *reports]) == 0
    assert main(base + ["validate", dataset_id, "--final-holdout", "--confirm", FINAL_HOLDOUT_CONFIRMATION,
                        "--reason", "dashboard test", *reports]) == 0

    at = _app(monkeypatch, tmp_path, auth.hash_password(PASSWORD, iterations=1000), ready_config_dir).run()
    _sign_in(at, PASSWORD)
    assert at.sidebar.radio[0].value == "Dashboard" and not at.exception
    at.sidebar.radio[0].set_value("Research overview").run()
    assert not at.exception, at.exception
    page = " ".join(m.value for m in at.markdown)
    assert ">Ready<" in page and "Validation" in page and "Final holdout" in page   # readiness, latest findings

    at.sidebar.radio[0].set_value("Results").run()
    assert not at.exception
    assert len(at.selectbox[0].options) == 2                               # two experiments: validation, holdout
    assert any("verdict: " in m.value for m in at.markdown)
    text = " ".join(m.value for m in at.markdown)
    assert "What this result means" in text and "trades" in text and "After every cost it" in text
    assert any(x in text for x in ("PASS: every fixed rule", "FAIL: at least one", "INCONCLUSIVE: too little",
                                   "INVALID: the test"))
    for option in at.selectbox[0].options:                                  # every experiment opens
        at.selectbox[0].select(option).run()
        assert not at.exception
        assert "What this result means" in " ".join(m.value for m in at.markdown)

    at.sidebar.radio[0].set_value("Experiments").run()
    assert not at.exception and at.dataframe[0].value.shape[0] == 2
    assert set(at.dataframe[0].value["Kind"]) == {"Validation", "Final holdout"}
    at.multiselect(key="exp_compare").select(at.multiselect(key="exp_compare").options[0])
    at.multiselect(key="exp_compare").select(at.multiselect(key="exp_compare").options[1]).run()
    assert not at.exception

    at.sidebar.radio[0].set_value("Datasets").run()
    assert not at.exception and at.dataframe[0].value["Candles"].iloc[0] > 0
    assert dataset_id in " ".join(m.value for m in at.markdown)             # technical record keeps the id
    at.sidebar.radio[0].set_value("Strategies").run()
    assert not at.exception and any("Not available" in m.value for m in at.markdown)   # EDGE v2.1 shown honestly
    text = " ".join(m.value for m in at.markdown)
    assert "Research verdict" in text and "Out-of-sample check" in text and "signals watched" in text
    history = next(e for e in at.expander if e.label.startswith("Research history (2 experiment(s))"))
    assert history is not None
    tables = [d.value for d in at.dataframe if "Experiment" in d.value.columns and "Version" in d.value.columns]
    assert set(tables[0]["Experiment"]) == {"Validation", "Final holdout"}
    next(b for b in at.button if b.key.startswith("lib_open_")).click().run()
    assert not at.exception and at.sidebar.radio[0].value == "Results"
    assert "What this result means" in " ".join(m.value for m in at.markdown)
    at.sidebar.radio[0].set_value("Holdout log").run()
    assert not at.exception and at.dataframe[0].value["event_type"].tolist() == ["accessed"]


def test_dashboard_database_connection_is_read_only(tmp_path: Path) -> None:
    import sqlite3

    from marketlab.research.registry import ExperimentRegistry

    ExperimentRegistry(tmp_path / "db.sqlite")  # an existing database, created by the research side
    paths = da.Paths(config_dir=tmp_path, db_path=tmp_path / "db.sqlite", data_root=tmp_path, report_dir=tmp_path)
    with pytest.raises(sqlite3.OperationalError, match="readonly"):
        da._query(paths, "INSERT INTO holdout_events (occurred_at, event_type, holdout_start, holdout_end, reason) "
                         "VALUES ('x', 'accessed', 'a', 'b', 'c')")


def test_out_of_sample_check_from_the_command_line_shows_on_the_dashboard(monkeypatch, tmp_path: Path,
                                                                          ready_config_dir: Path, capsys) -> None:
    from tests.conftest import edit_yaml

    base = _base_args(tmp_path, ready_config_dir)
    _write_mt5_export(tmp_path / "XAUUSD_M15.csv", "15min", "2024-01-01", "2024-12-31 23:45")
    dataset_id = _import_and_process(tmp_path, base, "XAUUSD_M15.csv", "M15")

    def plan(d):  # TEST-ONLY plan: evaluated days before the development period, as the real plan requires
        d["periods"]["development"] = {"start": "2024-04-01", "end": "2024-07-31"}
        d["periods"]["validation"] = {"start": "2024-08-01", "end": "2024-09-30"}
        d["out_of_sample_checks"] = [{
            "name": "test plan", "status": "fixed", "fixed_on": "2026-12-24", "approved_by": "unit test",
            "dataset_id": dataset_id, "evaluate": {"start": "2024-02-01", "end": "2024-03-31"},
            "warmup_from": "2024-01-15", "strategies": ["MLH-1 v0.1"]}]
    edit_yaml(ready_config_dir / "research.yaml", plan)
    reports = ["--report-dir", str(tmp_path / "reports")]
    capsys.readouterr()
    assert main(base + ["oos-check", dataset_id, "--strategy", "MLH-1", *reports]) == 0
    printed = capsys.readouterr().out
    assert "VERDICT: " in printed and "spread x2.0" in printed
    assert main(base + ["oos-check", dataset_id, "--strategy", "MLH-2", *reports]) == 2   # not in the plan
    assert main(base + ["oos-check", dataset_id, "--strategy", "MLH-1", *reports]) == 2   # never re-run

    at = _app(monkeypatch, tmp_path, auth.hash_password(PASSWORD, iterations=1000), ready_config_dir).run()
    _sign_in(at, PASSWORD)
    at.sidebar.radio[0].set_value("Results").run()
    assert not at.exception and len(at.selectbox[0].options) == 1
    assert any("Out-of-sample check verdict: " in m.value for m in at.markdown)
    assert any(m.value.startswith("**Costs:**") for m in at.markdown)      # cost levels shown in the detail tab
    at.sidebar.radio[0].set_value("Experiments").run()
    assert not at.exception and set(at.dataframe[0].value["Kind"]) == {"Out-of-sample check"}


def test_every_page_sits_in_exactly_one_menu_group_in_workflow_order() -> None:
    import ast

    tree = ast.parse(Path(APP).read_text())
    values = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name) and node.targets[0].id in ("GROUPS", "PAGES"):
            values[node.targets[0].id] = node.value
    groups = [p.value for v in values["GROUPS"].values for p in v.elts[1].elts]
    pages = [k.value for k in values["PAGES"].keys]
    assert groups == pages                       # same pages, same order: the menu reads group by group
    assert len(set(pages)) == len(pages) and pages[0] == "Dashboard" and pages[-1] == "Holdout log"


def test_an_automated_research_result_says_its_bar_is_stricter_than_the_fixed_rules(monkeypatch, tmp_path: Path,
                                                                                    ready_config_dir: Path) -> None:
    from datetime import date as d

    from marketlab.research.registry import ExperimentRegistry

    reg = ExperimentRegistry(tmp_path / "db.sqlite")
    common = dict(strategy_name="C0001", strategy_version="1", dataset_id="ds", dataset_hash="h", config_hash="c",
                  date_range_start=d(2023, 1, 1), date_range_end=d(2023, 12, 31), timeframes=["M15"],
                  cost_assumptions={})
    summary = reg.start_experiment(**common, notes="Automated research summary: C0001 screening")
    reg.finish_experiment(summary, status="completed", metrics={"headline": {"trades": 168}}, verdict="FAIL")
    run = reg.start_experiment(**common, notes=f"Automated research screening, base costs (validation summary {summary})")
    reg.finish_experiment(run, status="completed", trade_count=168,
                          metrics={"trades": 168, "net_profit": 600.0, "expectancy_r": 0.048, "profit_factor": 1.06})
    at = _sign_in(_app(monkeypatch, tmp_path, auth.hash_password(PASSWORD, iterations=1000), ready_config_dir).run(),
                  PASSWORD)
    at.sidebar.radio[0].set_value("Results").run()
    assert not at.exception, at.exception
    text = " ".join(m.value for m in at.markdown)
    assert "FAIL: at least one fixed rule was not met" in text and "An average trade made 0.048 R" in text
    assert any("judges its candidates by a stricter bar" in c.value for c in at.caption)
