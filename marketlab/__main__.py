"""Command line entry point:  python -m marketlab <command>

Commands
--------
status                 Check the configuration and show what is still missing.
init-db                Create the experiment database (db/marketlab.sqlite) if needed.
data import FILE       Copy an MT5 export into data/raw/ (read-only, hashed). Never overwrites.
data validate FILE     Check a file for data problems, in its own server time (no timezone needed).
data process FILE      Convert an imported raw file to a validated UTC dataset with a manifest.
                       Needs broker_server_timezone in config/sessions.yaml.
validate DATASET       Run M5 validation of an approved strategy (default MLH-1) on a processed
                       dataset and print the verdict. Never touches the final holdout.
validate DATASET --final-holdout --confirm "<sentence>" --reason "<why>"
                       The one-time final evaluation on the holdout. Recorded permanently.
oos-check DATASET --strategy NAME
                       Run the fixed out-of-sample plan in config/research.yaml for one approved
                       strategy (once per strategy and dataset). Never touches the final holdout.
ui-password            Set the dashboard password (stores only a hash, in .env).
ui                     Start the dashboard on this computer (http://127.0.0.1:8501).

Exit codes: 0 = OK (whatever the verdict), 1 = data error or refused, 2 = configuration error
(including "not ready for validation").
"""

from __future__ import annotations

import argparse
import getpass
import subprocess
import sys
from pathlib import Path
from typing import Optional

from marketlab import __version__
from marketlab.backtest.runner import DatasetQualityError
from marketlab.config import DEFAULT_CONFIG_DIR, PROJECT_ROOT, ConfigError, MarketLabConfig, config_hash, load_config
from marketlab.data.formats import TIMEFRAME_MINUTES, load_data_formats
from marketlab.data.pipeline import DatasetConflictError, TimezoneUnresolvedError, process_raw_file, validate_raw_file
from marketlab.data.raw_store import DEFAULT_DATA_ROOT, RawDataError, import_raw_file
from marketlab.data.reader import DataFormatError
from marketlab.logging_setup import DEFAULT_LOG_DIR, setup_logging
from marketlab.research.registry import DEFAULT_DB_PATH, ExperimentRegistry, git_state
from marketlab.research.datasets import ResearchDatasetError
from marketlab.research.holdout import HoldoutAccessError, HoldoutNotConfiguredError
from marketlab.research.jobs import run_dataset_out_of_sample_check, run_dataset_validation
from marketlab.research.validation import ValidationNotReadyError, readiness_problems
from marketlab.strategies import APPROVED_STRATEGIES

DEFAULT_REPORT_DIR = PROJECT_ROOT / "reports"


def _print_status(config: MarketLabConfig, db_path: Path) -> None:
    print(f"MarketLab {__version__}")
    print(f"Configuration hash: {config_hash(config)[:16]}")
    commit, dirty = git_state()
    print(f"Git commit:         {commit[:12] if commit else 'unavailable'}" + (" (uncommitted changes)" if dirty else ""))
    print(f"Experiment DB:      {db_path} ({'exists' if db_path.exists() else 'not created yet - run init-db'})")
    print()

    for symbol, spec in config.instruments.instruments.items():
        print(f"Instrument {symbol}: verification_status = {spec.verification_status}")
    holdout = config.research.periods.holdout
    print(f"Final holdout:      {f'{holdout.start} .. {holdout.end}' if holdout.is_set() else 'NOT DEFINED (research data loading is blocked)'}")
    print(f"Acceptance criteria: {config.research.acceptance_criteria.status}")
    print(f"Broker timezone:    {config.sessions.broker_server_timezone or 'UNRESOLVED (data processing is blocked)'}")
    for module in APPROVED_STRATEGIES.values():
        print(f"Strategy:           {module.NAME} v{module.VERSION} ({module.TIMEFRAME}), {module.APPROVAL}")
    print()

    problems = readiness_problems(config)
    print("M5 validation readiness: " + ("READY" if not problems else "BLOCKED"))
    for problem in problems:
        print(f"    - {problem}")
    print()

    for file_name, missing in config.missing_report().items():
        if missing:
            print(f"{file_name}: {len(missing)} value(s) MISSING")
            for path in missing:
                print(f"    - {path}")
        else:
            print(f"{file_name}: complete")


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="marketlab", description="MarketLab research system")
    parser.add_argument("--config-dir", type=Path, default=DEFAULT_CONFIG_DIR)
    parser.add_argument("--db-path", type=Path, default=DEFAULT_DB_PATH)
    parser.add_argument("--log-dir", type=Path, default=DEFAULT_LOG_DIR)
    parser.add_argument("--data-root", type=Path, default=DEFAULT_DATA_ROOT)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("status", help="check configuration and show missing values")
    commands.add_parser("init-db", help="create the experiment database")

    data = commands.add_parser("data", help="import, validate and process historical data")
    data_commands = data.add_subparsers(dest="data_command", required=True)
    timeframes = list(TIMEFRAME_MINUTES)

    imp = data_commands.add_parser("import", help="copy an export into data/raw/")
    imp.add_argument("file", type=Path)
    imp.add_argument("--instrument", default="XAUUSD")

    val = data_commands.add_parser("validate", help="check a file for data problems")
    val.add_argument("file", type=Path)
    val.add_argument("--timeframe", required=True, choices=timeframes)
    val.add_argument("--format", default="mt5_bars", dest="format_name")

    proc = data_commands.add_parser("process", help="build a validated UTC dataset from a raw file")
    proc.add_argument("file", type=Path)
    proc.add_argument("--instrument", default="XAUUSD")
    proc.add_argument("--timeframe", required=True, choices=timeframes)
    proc.add_argument("--format", default="mt5_bars", dest="format_name")
    proc.add_argument("--resample", nargs="*", default=[], choices=timeframes, help="higher timeframes to build")
    proc.add_argument("--boundary", choices=["server", "utc"], default="server", help="candle boundary clock")
    proc.add_argument("--exclude-before", default=None,
                      help="leave out raw rows stamped before this server time, e.g. '2020-03-30 00:00' (needs --reason)")
    proc.add_argument("--reason", default="", help="why rows are left out (recorded in the manifest)")

    val = commands.add_parser("validate", help="run M5 validation of an approved strategy and print the verdict")
    val.add_argument("dataset", help="dataset id from 'data process', or its CSV in data/processed/")
    val.add_argument("--strategy", default="MLH-1", choices=sorted(APPROVED_STRATEGIES))
    val.add_argument("--folds", type=int, default=4, help="walk-forward windows over the development period")
    val.add_argument("--no-parameter-sensitivity", action="store_true", help="skip the one-at-a-time parameter runs")
    val.add_argument("--exclude-error-rows", action="store_true",
                     help="explicitly exclude rows with error flags (the exclusion is recorded)")
    val.add_argument("--report-dir", type=Path, default=DEFAULT_REPORT_DIR)
    val.add_argument("--final-holdout", action="store_true", help="the ONE-TIME final evaluation on the holdout")
    val.add_argument("--confirm", default="", help="exact confirmation sentence for --final-holdout")
    val.add_argument("--reason", default="", help="why the final holdout is being opened now")
    val.add_argument("--version-id", default="", help="validate a recorded experimental version, e.g. 'MLH-2 v0.1-x1'")

    oos = commands.add_parser("oos-check", help="run the fixed out-of-sample plan for one approved strategy")
    oos.add_argument("dataset", help="the dataset id the plan names")
    oos.add_argument("--strategy", required=True, choices=sorted(APPROVED_STRATEGIES))
    oos.add_argument("--check", default=None, help="the plan's name, when more than one is configured")
    oos.add_argument("--report-dir", type=Path, default=DEFAULT_REPORT_DIR)

    ver = commands.add_parser("version", help="experimental versions of approved strategies (decisions: dashboard only)")
    ver_commands = ver.add_subparsers(dest="version_command", required=True)
    ver_commands.add_parser("list", help="list every recorded experimental version and its status")
    create = ver_commands.add_parser("create", help="permanently record a new experimental version")
    create.add_argument("--strategy", required=True, choices=sorted(APPROVED_STRATEGIES))
    create.add_argument("--skip-feature", default="", help="condition to filter on, e.g. trend_alignment")
    create.add_argument("--skip", nargs="*", default=[], help="condition value(s) whose trades are skipped")
    create.add_argument("--param", action="append", default=[], help="NAME=VALUE (VALUE read as JSON when possible)")
    create.add_argument("--reason", required=True, help="why this change is worth testing")
    create.add_argument("--evidence", default="{}", help="JSON object describing the evidence the idea came from")
    create.add_argument("--label", default="")

    feed = commands.add_parser("feed-serve", help="receive live prices from the MarketLab MT5 script")
    feed.add_argument("--host", default="127.0.0.1")
    feed.add_argument("--port", type=int, default=8502)
    feed.add_argument("--live-dir", type=Path, default=None,
                      help="live data folder (default: $MARKETLAB_LIVE_DIR or live/ in the project)")

    commands.add_parser("opportunities-scan",
                        help="look for live trade opportunities once and record any new ones (run by a server timer)")

    rc = commands.add_parser("research-cycle",
                             help="run one cycle of the continuous research engine (run by a server timer)")
    rc.add_argument("--max-jobs", type=int, default=None, help="at most this many jobs (default: the plan's limit)")
    commands.add_parser("research-status", help="what the research engine has done and what it will do next")
    rt = commands.add_parser("render-timers", help="write the server timers with the times in config/schedule.yaml")
    rt.add_argument("--templates", type=Path, default=PROJECT_ROOT / "deploy", help="folder with the timer templates")
    rt.add_argument("--out", type=Path, required=True, help="folder to write the finished timers to")
    commands.add_parser("alerts-check", help="send phone alerts for new events that need the owner (run by a timer)")

    pw = commands.add_parser("ui-password", help="set the dashboard password (only a hash is stored)")
    pw.add_argument("--env-file", type=Path, default=PROJECT_ROOT / ".env")
    pw.add_argument("--print-only", action="store_true", help="print the hash instead of writing it to .env")
    ui = commands.add_parser("ui", help="start the dashboard")
    ui.add_argument("--port", type=int, default=8501)
    return parser


def _run_ui_password(args: argparse.Namespace) -> int:
    from marketlab.ui.auth import ENV_VAR, hash_password, write_hash_to_env_file

    first = getpass.getpass("New dashboard password: ")
    if getpass.getpass("Type it again: ") != first:
        raise ValueError("the two passwords don't match; nothing was changed")
    password_hash = hash_password(first)
    if args.print_only:
        print(f"{ENV_VAR}='{password_hash}'")
    else:
        write_hash_to_env_file(args.env_file, password_hash)
        print(f"Password hash saved to {args.env_file} (owner-only file, excluded from git). Restart the dashboard.")
    return 0


def _run_ui(args: argparse.Namespace) -> int:
    app = PROJECT_ROOT / "marketlab" / "ui" / "app.py"
    command = [sys.executable, "-m", "streamlit", "run", str(app), "--server.port", str(args.port)]
    print(f"MarketLab dashboard: http://127.0.0.1:{args.port}  (Ctrl+C to stop)")
    return subprocess.call(command, cwd=PROJECT_ROOT)


def _run_data_command(args: argparse.Namespace, config: MarketLabConfig, logger) -> int:
    formats = load_data_formats(args.config_dir)
    if args.data_command == "import":
        raw = import_raw_file(args.file, args.instrument, args.data_root)
        state = "already present (identical)" if raw.already_present else "imported, read-only"
        logger.info("%s: %s  sha256=%s", raw.path, state, raw.sha256)
        return 0

    if args.data_command == "validate":
        fmt = formats.get(args.format_name)
        if not fmt.verified:
            print(f"NOTE: format '{args.format_name}' is not yet verified against a real export from your terminal.")
        report = validate_raw_file(args.file, args.timeframe, args.format_name, formats)
        print(report.summary_text())
        return 0

    result = process_raw_file(
        args.file,
        instrument=args.instrument,
        timeframe=args.timeframe,
        format_name=args.format_name,
        formats=formats,
        sessions=config.sessions,
        data_root=args.data_root,
        resample_to=args.resample,
        resample_boundary=args.boundary,
        exclude_before=args.exclude_before,
        exclusion_reason=args.reason,
    )
    print(result.report.summary_text())
    print(f"\nDataset:  {result.dataset_id}\nData:     {result.processed_path}\nManifest: {result.manifest_path}")
    for child in result.resampled:
        print(f"Resampled {child['target_timeframe']}: {child['path']} "
              f"({child['candles']} candles, {child['incomplete_candles']} incomplete)")
    return 0


def _run_version_command(args: argparse.Namespace) -> int:
    import json

    from marketlab.research import experimental

    registry = ExperimentRegistry(args.db_path)
    if args.version_command == "list":
        views = experimental.versions(registry)
        if not views:
            print("No experimental versions recorded yet.")
        for v in views:
            print(f"{v.record['version_id']}  [{v.status_text}]  {v.record['label']}")
            print(f"    {v.change_text}")
        return 0
    if args.skip_feature and args.param:
        raise ValueError("give either --skip-feature/--skip or --param, not both")
    if args.skip_feature:
        change_type, change = "skip_condition", {"feature": args.skip_feature, "conditions": list(args.skip)}
    else:
        params = {}
        for item in args.param:
            name, sep, raw = item.partition("=")
            if not sep:
                raise ValueError(f"--param must look like NAME=VALUE, got '{item}'")
            try:
                params[name] = json.loads(raw)
            except json.JSONDecodeError:
                params[name] = raw
        change_type, change = "parameters", {"params": params}
    record = experimental.create_version(registry, args.strategy, change_type, change, args.reason,
                                         json.loads(args.evidence), label=args.label)
    print(f"Recorded {record['version_id']}: {record['label']}")
    print(f"  {experimental.describe_change(record['change_type'], record['change'])}")
    print("It is NOT approved. Test it with: python -m marketlab validate <dataset> "
          f"--strategy {args.strategy} --version-id '{record['version_id']}'")
    return 0


def _run_validate_command(args: argparse.Namespace, config: MarketLabConfig) -> int:
    if args.final_holdout:
        print("FINAL HOLDOUT EVALUATION: this is recorded permanently and can only be done once per holdout.")
    job = run_dataset_validation(
        args.dataset, config=config, data_root=args.data_root, db_path=args.db_path, report_dir=args.report_dir,
        strategy_name=args.strategy, folds=args.folds, parameter_sensitivity=not args.no_parameter_sensitivity,
        exclude_error_rows=args.exclude_error_rows, final_holdout=args.final_holdout,
        confirm=args.confirm, reason=args.reason, version_id=args.version_id,
    )
    dataset, outcome, module = job.dataset, job.outcome, APPROVED_STRATEGIES[args.strategy]
    if args.version_id:
        print(f"EXPERIMENTAL version {args.version_id} (built on {module.NAME} v{module.VERSION})")
    print(f"{module.NAME} v{module.VERSION} on {dataset.dataset_id} ({len(dataset.bars)} bars"
          f"{', ' + str(dataset.data_info['excluded_error_rows']) + ' error rows excluded' if dataset.data_info['excluded_error_rows'] else ''})")
    if not dataset.data_info.get("format_verified"):
        print("NOTE: the import format is not yet verified against a real export from your terminal.")
    print()
    print(f"VERDICT: {outcome.verdict}")
    for reason in outcome.reasons:
        print(f"  - {reason}")
    for check in outcome.checks:
        print(f"  [{'pass' if check['passed'] else 'FAIL'}] {check['criterion']}: required {check['required']}, actual {check['actual']}")
    print(f"\nSummary experiment: {outcome.summary_experiment_id}")
    print(f"Report: {outcome.text_report}\n        {outcome.html_report}")
    print("A PASS means only that the fixed historical criteria were met. It is not a guarantee of future profit.")
    return 0


def _run_oos_command(args: argparse.Namespace, config: MarketLabConfig) -> int:
    job = run_dataset_out_of_sample_check(
        args.dataset, config=config, data_root=args.data_root, db_path=args.db_path, report_dir=args.report_dir,
        strategy_name=args.strategy, check_name=args.check)
    outcome, summary = job.outcome, job.outcome.summary
    print(f"Out-of-sample check '{summary['check']}': {args.strategy} on {job.dataset.dataset_id}, "
          f"evaluated {summary['evaluated']}")
    print(f"\nVERDICT: {outcome.verdict}")
    for reason in outcome.reasons:
        print(f"  - {reason}")
    for check in outcome.checks:
        print(f"  [{'pass' if check['passed'] else 'FAIL'}] {check['criterion']}: required {check['required']}, actual {check['actual']}")
    ci = summary["expectancy_r_95ci"]
    print(f"  95% range for expectancy (R): {ci[0]} .. {ci[1]}")
    for row in summary["cost_sensitivity"]:
        print(f"  spread x{row['spread_multiplier']}: {row['trades']} trades, net {row['net_profit']}, "
              f"PF {row['profit_factor']}, expectancy {row['expectancy_r']} R, max DD {row['max_drawdown_percent']}%")
    print(f"\nSummary experiment: {outcome.summary_experiment_id}")
    print(f"Report: {outcome.text_report}")
    print("A PASS is extra historical evidence only, not a guarantee of future profit. A FAIL counts against.")
    return 0


def _run_research_command(args: argparse.Namespace, config: MarketLabConfig) -> int:
    from marketlab.research import engine
    from marketlab.ui.data_access import Paths

    paths = Paths.from_environment()
    plan = config.research.automated_research
    if plan is None:
        print("config/research.yaml has no automated_research plan: the research engine is off")
        return 2
    if args.command == "research-cycle" and args.max_jobs is not None:
        if args.max_jobs < 1:
            raise ValueError("--max-jobs must be at least 1")
        plan.schedule.max_jobs_per_cycle = min(args.max_jobs, plan.schedule.max_jobs_per_cycle)
    try:
        ctx = engine.context_for(config, paths.db_path, paths.data_root, paths.report_dir)
        report = engine.run_cycle(ctx) if args.command == "research-cycle" else None
    except engine.EngineNotReady as exc:
        print(f"research engine not ready: {exc}")
        return 2
    if report is not None:
        verdicts = ", ".join(f"{r['candidate']} {r['kind']}: {r['verdict']}" for r in report.ran) or "no jobs"
        print(f"research cycle: {len(report.ran)} job(s) ({verdicts}); recovered {len(report.recovered)}; "
              f"queued {report.planned.get('hypotheses', 0)} hypotheses, {report.planned.get('validations', 0)} "
              f"validations; stopped: {report.stopped_because}")
        return 0
    ov = engine.overview(ctx.queue, plan.schedule.max_attempts, plan.multiple_testing.validation_budget)
    print(f"Candidates: {ov['candidates']} ({ov['screened']} tested, {ov['rejected']} rejected, "
          f"{ov['awaiting_validation']} waiting for validation, {ov['awaiting_forward_test']} waiting for a forward test)")
    print(f"Jobs: {ov['jobs_running']} running, {ov['jobs_queued']} queued, {ov['jobs_finished_today']} finished today, "
          f"{ov['jobs_failed_today']} failed today")
    print(f"Validation budget: {ov['budget_used']} of {ov['budget']} used")
    for a in ctx.queue.activity(10):
        print(f"  {a['occurred_at']}  {a['message']}")
    return 0


def main(argv: Optional[list[str]] = None) -> int:
    args = _build_parser().parse_args(argv)
    logger = setup_logging(args.log_dir)

    try:
        config = load_config(args.config_dir)
        if args.command == "init-db":
            ExperimentRegistry(args.db_path)
            logger.info("experiment database ready at %s", args.db_path)
        elif args.command == "status":
            _print_status(config, args.db_path)
        elif args.command == "data":
            return _run_data_command(args, config, logger)
        elif args.command == "validate":
            return _run_validate_command(args, config)
        elif args.command == "oos-check":
            return _run_oos_command(args, config)
        elif args.command == "version":
            return _run_version_command(args)
        elif args.command == "opportunities-scan":
            from marketlab.live import scanner
            from marketlab.ui.data_access import Paths

            result = scanner.run(Paths.from_environment())
            if result is None:
                print("nothing to scan: no imported M15 dataset or no live data yet")
                return 0
            state = "checks passed" if result.usable else "checks FAILED: " + " | ".join(result.problems)
            print(f"{result.now:%Y-%m-%d %H:%M:%S} UTC: {len(result.opportunities)} opportunity(ies) in the last 24 h, "
                  f"{result.new_records} new; {state}")
        elif args.command == "render-timers":
            from marketlab.scheduling import render_all

            for name, when in render_all(args.templates, args.out, config_dir=args.config_dir).items():
                print(f"{name}: {when}")
        elif args.command == "alerts-check":
            from marketlab import alerts
            from marketlab.ui.data_access import Paths

            print(alerts.run(Paths.from_environment()))
        elif args.command in ("research-cycle", "research-status"):
            return _run_research_command(args, config)
        elif args.command == "feed-serve":
            import os

            from marketlab.live.feed import DEFAULT_LIVE_DIR
            from marketlab.live.receiver import serve
            from marketlab.timeutils import parse_server_timezone

            live_dir = args.live_dir or Path(os.environ.get("MARKETLAB_LIVE_DIR", str(DEFAULT_LIVE_DIR)))
            serve(args.host, args.port, live_dir, parse_server_timezone(config.sessions.broker_server_timezone))
        elif args.command == "ui-password":
            return _run_ui_password(args)
        elif args.command == "ui":
            return _run_ui(args)
    except (ConfigError, ValidationNotReadyError, HoldoutNotConfiguredError) as exc:
        logger.error("configuration error: %s", exc)
        return 2
    except (RawDataError, DataFormatError, TimezoneUnresolvedError, DatasetConflictError, ResearchDatasetError,
            DatasetQualityError, HoldoutAccessError, ValueError) as exc:
        logger.error("%s", exc)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
