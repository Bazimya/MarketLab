"""Job schedules (marketlab/scheduling.py): settings, systemd times, and the timer templates in deploy/."""

from __future__ import annotations

from pathlib import Path

import pytest

from marketlab.__main__ import main
from marketlab.config import DEFAULT_CONFIG_DIR, PROJECT_ROOT
from marketlab.scheduling import (PLACEHOLDER, TIMERS, Schedule, ScheduleError, load_schedule, render_all,
                                  render_timer)

DEPLOY = PROJECT_ROOT / "deploy"


def test_the_committed_settings_are_the_old_fixed_times() -> None:
    s = load_schedule(DEFAULT_CONFIG_DIR)
    assert s == Schedule()                                            # the file states the defaults
    assert s.on_calendar("research") == "*-*-* *:05/30:00 UTC"        # :05 and :35, as before
    assert s.on_calendar("opportunities") == "*-*-* *:*:20 UTC"       # every minute at :20 s, as before
    assert s.on_calendar("alerts") == "*-*-* *:00/2:40 UTC"
    assert s.on_calendar("backup") == "*-*-* 02:30:00 UTC"             # 03:30 Berlin winter time


@pytest.mark.parametrize("field, value, expected", [
    ("research_cycle_every_minutes", 10, "*-*-* *:05/10:00 UTC"),
    ("research_cycle_every_minutes", 60, "*-*-* 00/1:05:00 UTC"),
    ("research_cycle_every_minutes", 240, "*-*-* 00/4:05:00 UTC"),
    ("research_cycle_every_minutes", 720, "*-*-* 00/12:05:00 UTC"),
    ("research_cycle_every_minutes", 1440, "*-*-* 00:05:00 UTC"),
    ("opportunity_scan_every_minutes", 5, "*-*-* *:00/5:20 UTC"),
    ("alert_check_every_minutes", 1, "*-*-* *:*:40 UTC"),
    ("alert_check_every_minutes", 30, "*-*-* *:00/30:40 UTC"),
])
def test_each_job_time(field: str, value: int, expected: str) -> None:
    job = {"research_cycle_every_minutes": "research", "opportunity_scan_every_minutes": "opportunities",
           "alert_check_every_minutes": "alerts"}[field]
    assert Schedule(**{field: value}).on_calendar(job) == expected


@pytest.mark.parametrize("data", [{"research_cycle_every_minutes": 7}, {"research_cycle_every_minutes": 90},
                                  {"opportunity_scan_every_minutes": 15}, {"alert_check_every_minutes": 0},
                                  {"backup_time_utc": "24:00"}, {"backup_time_utc": "2:30"}, {"cycle": 30}])
def test_values_that_do_not_divide_evenly_or_are_unknown_are_refused(tmp_path: Path, data: dict) -> None:
    import yaml

    (tmp_path / "schedule.yaml").write_text(yaml.safe_dump(data))
    with pytest.raises(ScheduleError):
        load_schedule(tmp_path)


def test_every_template_has_one_placeholder_and_renders(tmp_path: Path) -> None:
    for job, name in TIMERS.items():
        text = (DEPLOY / name).read_text()
        assert text.count(f"OnCalendar={PLACEHOLDER}") == 1, name
        out = render_timer(text, Schedule(), job)
        assert PLACEHOLDER not in out and f"OnCalendar={Schedule().on_calendar(job)}" in out
    with pytest.raises(ScheduleError, match="exactly one"):
        render_timer("[Timer]\nOnCalendar=*-*-* 01:00:00\n", Schedule(), "backup")


def test_render_timers_command_writes_all_four(tmp_path: Path, capsys) -> None:
    assert main(["--config-dir", str(DEFAULT_CONFIG_DIR), "render-timers", "--templates", str(DEPLOY),
                 "--out", str(tmp_path)]) == 0
    assert sorted(p.name for p in tmp_path.iterdir()) == sorted(TIMERS.values())
    assert "marketlab-research.timer: *-*-* *:05/30:00 UTC" in capsys.readouterr().out
    assert render_all(DEPLOY, tmp_path, Schedule(alert_check_every_minutes=5))["marketlab-alerts.timer"] == \
        "*-*-* *:00/5:40 UTC"


def test_the_deploy_installs_the_rendered_timers_and_the_alert_service() -> None:
    script = (DEPLOY / "deploy_dashboard.sh").read_text()
    assert "render-timers --templates deploy" in script and "systemd-analyze calendar" in script
    assert "marketlab-alerts.service" in script and "enable --now marketlab-alerts.timer" in script
    assert "app/deploy/marketlab-research.timer" not in script              # never the raw template
