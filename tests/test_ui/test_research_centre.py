"""Research Centre page: shows only what the research records say. Records here are TEST-ONLY, written through
the real queue API; nothing here is a result about gold."""

from __future__ import annotations

from pathlib import Path

from streamlit.testing.v1 import AppTest

from marketlab.research import engine as E
from marketlab.research.queue import ResearchQueue
from marketlab.strategies import templates as T
from marketlab.ui import auth
from tests.conftest import edit_yaml
from tests.test_research.test_research_engine import plan_dict
from tests.test_ui.test_dashboard import PASSWORD, _app, _sign_in


def _records(db: Path) -> None:
    q = ResearchQueue(db)
    specs = E.coverage_specs()[:4]
    for s in specs:
        q.add_candidate(family=s["family"], spec=s, spec_hash=T.spec_hash(s), origin="coverage",
                        question=f"Does {T.short_name(s)} have an edge?", difference="test difference")
    checks = [{"criterion": "min_trades", "required": 20, "actual": 250, "passed": True},
              {"criterion": "min_profit_factor", "required": 1.1, "actual": 0.8, "passed": False}]
    # C0001 rejected at screening; C0002 passed screening and validation; C0003 queued; C0004 untouched
    for cid, result in (("C0001", {"stage": "screening", "verdict": "FAIL", "passed": False, "z": -1.2, "checks": checks,
                                   "headline": {"trades": 250, "win_rate": 0.81, "profit_factor": 0.8, "expectancy_r": -0.05},
                                   "windows": [{"window": "2024-01-01..2024-02-01", "trades": 50, "expectancy_r": -0.1}]}),
                        ("C0002", {"stage": "screening", "verdict": "PASS", "passed": True, "z": 3.5, "checks": [],
                                   "headline": {"trades": 300, "win_rate": 0.55, "profit_factor": 1.3, "expectancy_r": 0.12}})):
        job = q.enqueue("screen", cid, E.PRIORITY_COVERAGE, "coverage plan")
        q.claim("w", exclude=frozenset(j.job_id for j in q.jobs() if j.job_id != job))
        q.finish(job, "w", result, "summary-x", result["verdict"])
    vjob = q.enqueue("validate", "C0002", E.PRIORITY_VALIDATION, "passed screening (z = 3.50)")
    q.claim("w", exclude=frozenset(j.job_id for j in q.jobs() if j.job_id != vjob))
    q.finish(vjob, "w", {"stage": "validation", "verdict": "PASS", "passed": True, "z": 3.4, "required_z": 3.09,
                         "checks": [], "reasons": ["every stage-2 test met"],
                         "headline": {"trades": 120, "win_rate": 0.5, "profit_factor": 1.4, "expectancy_r": 0.2}},
             "summary-y", "PASS")
    q.enqueue("screen", "C0003", E.PRIORITY_COVERAGE, "coverage plan: next untested hypothesis")
    q.log("screening", "C0001 screening: FAIL (250 trades).")


def test_research_centre_counts_come_from_the_records(monkeypatch, tmp_path: Path, ready_config_dir: Path) -> None:
    edit_yaml(ready_config_dir / "research.yaml", lambda d: d.update({"automated_research": plan_dict()}))
    _records(tmp_path / "db.sqlite")
    at = _sign_in(_app(monkeypatch, tmp_path, auth.hash_password(PASSWORD, iterations=1000), ready_config_dir).run(),
                  PASSWORD)
    at.sidebar.radio[0].set_value("Research Centre").run()
    assert not at.exception
    page = " ".join(m.value for m in at.markdown)
    assert "Hypotheses tested" in page and ">2 of 4<" in page            # C0001 and C0002 have finished tests
    assert "Awaiting forward test" in page and "Rejected" in page
    assert "1 candidate(s) passed validation" in page and "not yet proof" in page
    candidates = at.dataframe[2].value                                    # activity, up next, candidates
    assert list(candidates["Candidate"]) == ["C0001", "C0002", "C0003", "C0004"]
    status = dict(zip(candidates["Candidate"], candidates["Status"]))
    assert status == {"C0001": "Rejected at screening", "C0002": "Passed validation: waiting for its forward test",
                      "C0003": "Waiting for screening", "C0004": "Waiting for screening"}
    up_next = at.dataframe[1].value
    assert list(up_next["Candidate"]) == ["C0003"]
    at.selectbox[0].select("C0001").run()
    assert not at.exception
    detail = " ".join(m.value for m in at.markdown)
    assert "Exact rules" in detail and "Does " in detail and "Screening: FAIL" in detail


def test_research_centre_before_the_first_cycle_creates_nothing(monkeypatch, tmp_path: Path, ready_config_dir: Path) -> None:
    edit_yaml(ready_config_dir / "research.yaml", lambda d: d.update({"automated_research": plan_dict()}))
    at = _sign_in(_app(monkeypatch, tmp_path, auth.hash_password(PASSWORD, iterations=1000), ready_config_dir).run(),
                  PASSWORD)
    at.sidebar.radio[0].set_value("Research Centre").run()
    assert not at.exception
    assert any("run yet" in m.value and "research engine" in m.value for m in at.markdown)
    assert not (tmp_path / "db.sqlite").exists()


def test_an_existing_database_without_research_records_is_left_unchanged(monkeypatch, tmp_path: Path,
                                                                         ready_config_dir: Path) -> None:
    import sqlite3

    from marketlab.research.registry import ExperimentRegistry

    edit_yaml(ready_config_dir / "research.yaml", lambda d: d.update({"automated_research": plan_dict()}))
    ExperimentRegistry(tmp_path / "db.sqlite")                 # experiments exist, the engine never ran
    at = _sign_in(_app(monkeypatch, tmp_path, auth.hash_password(PASSWORD, iterations=1000), ready_config_dir).run(),
                  PASSWORD)
    at.sidebar.radio[0].set_value("Research Centre").run()
    assert not at.exception and any("run yet" in m.value for m in at.markdown)
    tables = {r[0] for r in sqlite3.connect(tmp_path / "db.sqlite").execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert "research_jobs" not in tables
