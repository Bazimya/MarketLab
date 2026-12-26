"""How often the server's background jobs run (PRODUCT_VISION.md section 12: "make job frequency configurable").

The settings are in config/schedule.yaml. The timer files in deploy/ are templates whose OnCalendar line is
`OnCalendar=@SCHEDULE@`; on every deploy the server runs `python -m marketlab render-timers` to fill it in from the
settings, so the settings file is the single place the times are set. All times are UTC (the server's own clock is
Europe/Berlin, so every timer names UTC explicitly).

Only values that divide the hour or the day evenly are accepted, so every run lands on the same minutes each hour
and the jobs keep apart from one another: the opportunity scan runs at :20 seconds, alert checks at :40 seconds,
research cycles at five past their slot.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Optional

import yaml
from pydantic import BaseModel, ConfigDict, field_validator

SCHEDULE_FILE = "schedule.yaml"
PLACEHOLDER = "@SCHEDULE@"
TIMERS = {"research": "marketlab-research.timer", "opportunities": "marketlab-opportunities.timer",
          "alerts": "marketlab-alerts.timer", "backup": "marketlab-backup.timer"}
RESEARCH_MINUTES = (10, 15, 20, 30, 60, 120, 180, 240, 360, 480, 720, 1440)
SCAN_MINUTES = (1, 2, 3, 5)                   # an opportunity is usable for 15 minutes only
ALERT_MINUTES = (1, 2, 3, 5, 10, 15, 30)


class ScheduleError(ValueError):
    """The schedule settings can't be used; the message says why."""


class Schedule(BaseModel):
    model_config = ConfigDict(extra="forbid")

    research_cycle_every_minutes: int = 30
    opportunity_scan_every_minutes: int = 1
    alert_check_every_minutes: int = 2
    backup_time_utc: str = "02:30"

    @field_validator("research_cycle_every_minutes")
    @classmethod
    def _research(cls, v: int) -> int:
        if v not in RESEARCH_MINUTES:
            raise ValueError(f"must be one of {', '.join(map(str, RESEARCH_MINUTES))}")
        return v

    @field_validator("opportunity_scan_every_minutes")
    @classmethod
    def _scan(cls, v: int) -> int:
        if v not in SCAN_MINUTES:
            raise ValueError(f"must be one of {', '.join(map(str, SCAN_MINUTES))} (an opportunity can only be used in "
                             "the 15 minutes after its bar closes)")
        return v

    @field_validator("alert_check_every_minutes")
    @classmethod
    def _alerts(cls, v: int) -> int:
        if v not in ALERT_MINUTES:
            raise ValueError(f"must be one of {', '.join(map(str, ALERT_MINUTES))}")
        return v

    @field_validator("backup_time_utc")
    @classmethod
    def _backup(cls, v: str) -> str:
        m = re.fullmatch(r"([01]\d|2[0-3]):([0-5]\d)", str(v))
        if not m:
            raise ValueError("must be a 24-hour time like 02:30")
        return v

    def on_calendar(self, job: str) -> str:
        """The systemd OnCalendar value for one job."""
        if job == "research":
            n = self.research_cycle_every_minutes
            if n < 60:
                return f"*-*-* *:05/{n}:00 UTC"
            if n == 1440:                                   # systemd refuses an hour step of 24
                return "*-*-* 00:05:00 UTC"
            return f"*-*-* 00/{n // 60}:05:00 UTC"
        if job == "opportunities":
            n = self.opportunity_scan_every_minutes
            return "*-*-* *:*:20 UTC" if n == 1 else f"*-*-* *:00/{n}:20 UTC"
        if job == "alerts":
            n = self.alert_check_every_minutes
            return "*-*-* *:*:40 UTC" if n == 1 else f"*-*-* *:00/{n}:40 UTC"
        if job == "backup":
            return f"*-*-* {self.backup_time_utc}:00 UTC"
        raise ScheduleError(f"unknown job {job!r}")

    def describe(self) -> list[tuple[str, str]]:
        return [("Research cycle", f"every {self.research_cycle_every_minutes} minutes"),
                ("Opportunity scan", f"every {self.opportunity_scan_every_minutes} minute(s)"),
                ("Alert check", f"every {self.alert_check_every_minutes} minute(s)"),
                ("Backup", f"daily at {self.backup_time_utc} UTC")]


def load_schedule(config_dir: Path) -> Schedule:
    path = Path(config_dir) / SCHEDULE_FILE
    if not path.exists():
        return Schedule()
    try:
        data = yaml.safe_load(path.read_text()) or {}
        return Schedule(**data)
    except Exception as exc:
        raise ScheduleError(f"{path.name}: {exc}") from exc


def render_timer(template: str, schedule: Schedule, job: str) -> str:
    lines = template.splitlines()
    hits = [i for i, line in enumerate(lines) if line.strip() == f"OnCalendar={PLACEHOLDER}"]
    if len(hits) != 1:
        raise ScheduleError(f"the {TIMERS[job]} template must have exactly one 'OnCalendar={PLACEHOLDER}' line")
    lines[hits[0]] = f"OnCalendar={schedule.on_calendar(job)}"
    return "\n".join(lines) + "\n"


def render_all(template_dir: Path, out_dir: Path, schedule: Optional[Schedule] = None,
               config_dir: Optional[Path] = None) -> dict[str, str]:
    """Write every timer from its template; returns {file name: OnCalendar}. Nothing is written if one fails."""
    schedule = schedule or load_schedule(config_dir or Path("config"))
    rendered = {name: render_timer((Path(template_dir) / name).read_text(), schedule, job)
                for job, name in TIMERS.items()}
    out = Path(out_dir)
    for name, text in rendered.items():
        (out / name).write_text(text)
    return {name: schedule.on_calendar(job) for job, name in TIMERS.items()}
