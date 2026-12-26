"""Dashboard, Datasets, Import data, Settings and Holdout log pages."""

from __future__ import annotations

import hashlib
import json
from datetime import timedelta

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from marketlab.analysis.daily import build_daily_bars
from marketlab.config import load_config
from marketlab.data import importer
from marketlab.data.formats import TIMEFRAME_MINUTES, load_data_formats
from marketlab.research import catalog
from marketlab.research.datasets import load_price_bars, suitability
from marketlab.strategies import APPROVED_STRATEGIES
from marketlab.ui import actions
from marketlab.ui import common as c
from marketlab.ui import data_access as da
from marketlab.ui import theme

TIMEZONES = ["Europe/Athens", "Europe/London", "Europe/Berlin", "Europe/Moscow", "America/New_York", "Asia/Dubai",
             "Asia/Tokyo", "Australia/Sydney", "UTC"]


# --- dashboard ------------------------------------------------------------------------------------------------


def page_dashboard(paths: da.Paths) -> None:
    theme.page_header("Research dashboard", "Where your XAUUSD research stands, from the stored records.",
                      eyebrow="MarketLab")
    status = da.project_status(paths)
    if status.get("config_error"):
        st.error(f"A settings file has a problem: {status['config_error']}")
        return
    datasets = da.list_datasets(paths)
    base = datasets[datasets["kind"] == "base"]
    records = da.list_experiments(paths)
    groups = catalog.group_experiments(records)
    runs = [r for r in records if r["status"] == "completed" and catalog.role(r) not in
            {"Validation summary", "Final holdout summary"}]
    instruments = sorted(status["instruments"])
    with_data = sorted(set(base["instrument"])) if not base.empty else []
    ready = not status["readiness_problems"]

    theme.kpi_row([
        ("Datasets", str(len(base)), f"{len(datasets) - len(base)} derived" if len(datasets) > len(base) else
         "Imported and converted to UTC"),
        ("Instruments", f"{len(with_data)} of {len(instruments)}", "With data / configured"),
        ("Strategies", str(len(APPROVED_STRATEGIES)), "Approved and implemented"),
        ("Research experiments", str(len(groups)), "Validations, holdouts and backtests"),
        ("Backtest runs", str(len(runs)), "Completed, every one recorded"),
        ("Readiness", "Ready" if ready else "Blocked", "Settings complete" if ready else
         f"{len(status['readiness_problems'])} input(s) missing"),
    ])
    st.write("")
    left, right = st.columns([3, 2], gap="large")
    with left:
        st.subheader("Latest findings")
        judged = [g for g in groups if g.verdict]
        latest: dict[str, catalog.ExperimentGroup] = {}
        for g in judged:  # newest first
            latest.setdefault(f"{g.strategy}|{g.kind}", g)
        if not latest:
            theme.empty_state("No verdicts yet", "Run a full validation to judge a strategy against the fixed criteria.")
        for g in sorted(latest.values(), key=lambda x: (x.strategy, x.kind)):
            m = g.headline_metrics
            reasons = (g.summary.get("metrics") or {}).get("reasons") or []
            with st.container(border=True):
                st.markdown(f"**{theme.esc(g.strategy)}** · {theme.esc(g.kind)} &nbsp; {theme.badge(g.verdict, g.verdict)}",
                            unsafe_allow_html=True)
                st.markdown(f"<div class='ml-note'>{theme.esc(g.period)} · {m.get('trades') or 0} trades · "
                            f"profit factor {theme.num(m.get('profit_factor'))} · expectancy "
                            f"{theme.num(m.get('expectancy_r'), 3)} R · net {theme.money(m.get('net_profit'), '')}"
                            f"</div>", unsafe_allow_html=True)
                if reasons:
                    st.caption(reasons[0])
        st.subheader("Recent experiments")
        if groups:
            table = c.group_table(groups[:6], c.dataset_labels(paths))
            st.dataframe(table[["Experiment", "Verdict", "Trades", "Net profit", "Profit factor", "Expectancy (R)"]],
                         hide_index=True, width="stretch", column_config=c.NUMBER_COLUMNS)
            c.go_button("All experiments", "Experiments", "dash_experiments")
        else:
            theme.empty_state("Nothing recorded yet", "Every backtest and validation will appear here.")
    with right:
        st.subheader("Continue working")
        with st.container(border=True):
            if actions.actions_enabled():
                c.go_button("Import data", "Import data", "dash_import", primary=base.empty)
                c.go_button("New backtest", "Backtest", "dash_backtest", primary=not base.empty)
                c.go_button("Run a full validation", "Validation", "dash_validation")
            c.go_button("Open results", "Results", "dash_results")
        st.subheader("Research readiness")
        with st.container(border=True):
            if ready:
                st.markdown(theme.badge("Ready", "ok") + " &nbsp;Every input a test needs is set.",
                            unsafe_allow_html=True)
            else:
                for problem in status["readiness_problems"]:
                    st.markdown(f"- {problem}")
            theme.rows([("Development", status["periods"]["development"] or "not set"),
                        ("Validation", status["periods"]["validation"] or "not set"),
                        ("Final holdout", status["periods"]["holdout"] or "not set"),
                        ("Pass/fail rules", status["criteria_status"])])
        st.subheader("Data quality")
        with st.container(border=True):
            warnings = []
            for _, row in base.iterrows():
                lbl = c.dataset_label(row, paths)
                if not row["has_file"]:
                    warnings.append((lbl, "only the record is here, not the prices", "blocked"))
                if row["rows_with_errors"]:
                    warnings.append((lbl, f"{row['rows_with_errors']} rows flagged as errors", "warning"))
                if not row["format_verified"]:
                    warnings.append((lbl, "file layout not marked verified", "neutral"))
            if base.empty:
                st.markdown("No datasets yet.")
            elif not warnings:
                st.markdown(theme.badge("No warnings", "ok"), unsafe_allow_html=True)
            for lbl, text, level in warnings:
                st.markdown(f"{theme.badge(level.capitalize() if level != 'neutral' else 'Note', level)} "
                            f"{theme.esc(lbl)}: {theme.esc(text)}", unsafe_allow_html=True)
    theme.note(c.DISCLAIMER)


# --- datasets ---------------------------------------------------------------------------------------------------


def page_datasets(paths: da.Paths) -> None:
    theme.page_header("Datasets", "Every dataset was converted to UTC from an original file that is never changed.")
    table = da.list_datasets(paths)
    if table.empty:
        theme.empty_state("No datasets yet", "Import an MT5 bar export to create your first dataset.")
        if actions.actions_enabled():
            c.go_button("Import data", "Import data", "ds_import", primary=True)
        return
    f1, f2, f3 = st.columns([2, 1, 1])
    query = f1.text_input("Search", placeholder="instrument, file name or id")
    instrument = f2.selectbox("Instrument", ["All"] + sorted(table["instrument"].dropna().unique()))
    timeframe = f3.selectbox("Bar size", ["All"] + [t for t in TIMEFRAME_MINUTES if t in set(table["timeframe"])])
    shown = table
    if query:
        q = query.lower()
        shown = shown[shown.apply(lambda r: q in " ".join(str(v) for v in r.values).lower(), axis=1)]
    if instrument != "All":
        shown = shown[shown["instrument"] == instrument]
    if timeframe != "All":
        shown = shown[shown["timeframe"] == timeframe]
    if shown.empty:
        theme.empty_state("No dataset matches", "Clear the search or filters.")
        return
    labels = {r["dataset_id"]: c.dataset_label(r, paths) for _, r in shown.iterrows()}
    listing = pd.DataFrame([{
        "Dataset": labels[r["dataset_id"]], "Bar size": r["timeframe"], "Candles": r["rows"],
        "Error rows": r["rows_with_errors"], "Source file": r["source_file"], "Server clock": r["server_clock"],
        "Imported": (r["processed_at"] or "")[:10], "Type": "original" if r["kind"] == "base" else "derived",
    } for _, r in shown.iterrows()])
    st.dataframe(listing, hide_index=True, width="stretch")

    ids = shown["dataset_id"].tolist()
    wanted = st.session_state.pop("open_dataset", None)
    choice = st.selectbox("Open a dataset", ids, index=ids.index(wanted) if wanted in ids else 0,
                          format_func=lambda i: labels[i])
    row = shown.set_index("dataset_id").loc[choice]
    manifest = da.dataset_manifest(paths, choice)
    cov = c.coverage(choice, str(paths.data_root)) if row["has_file"] else None

    st.divider()
    st.subheader(labels[choice])
    theme.kpi_row([
        ("Candles", theme.num(int(row["rows"])) if pd.notna(row["rows"]) else "—", f"{row['timeframe']} bars"),
        ("First bar (UTC)", f"{cov.first_bar_utc:%d %b %Y %H:%M}" if cov else "—", "Converted from server time"),
        ("Last bar (UTC)", f"{cov.last_bar_utc:%d %b %Y %H:%M}" if cov else "—", ""),
        ("Error rows", theme.num(cov.error_rows) if cov else "—", "Kept and flagged, never deleted"),
        ("Rows with warnings", theme.num(cov.warning_rows) if cov else "—", "e.g. weekend or gap neighbours"),
    ])
    tab_fit, tab_chart, tab_quality, tab_tech = st.tabs(["Suitability", "Price chart", "Data quality", "Technical record"])
    with tab_fit:
        status = da.project_status(paths)
        periods = load_config(paths.config_dir).research.periods if not status.get("config_error") else None
        for name, module in APPROVED_STRATEGIES.items():
            checks = suitability(manifest, cov, module.TIMEFRAME, periods)
            worst = "blocked" if any(x.status == "blocked" for x in checks) else (
                "warning" if any(x.status == "warning" for x in checks) else "ok")
            verdict = {"ok": "Suitable", "warning": "Usable, with notes", "blocked": "Not usable"}[worst]
            with st.expander(f"{name} v{module.VERSION}: {verdict}", expanded=name == list(APPROVED_STRATEGIES)[-1]):
                for x in checks:
                    st.markdown(f"{theme.badge(x.status.capitalize(), x.status)} **{theme.esc(x.check)}**: "
                                f"{theme.esc(x.detail)}", unsafe_allow_html=True)
    with tab_chart:
        if cov is None:
            theme.empty_state("No price file here", "Only the dataset's record is available on this machine.")
        else:
            _price_chart(choice, cov, paths)
    with tab_quality:
        report = da.dataset_validation_report(paths, choice)
        if not report:
            st.markdown("No quality report stored.")
        else:
            issues = report.get("issues", [])
            if issues:
                st.dataframe(pd.DataFrame([{"Check": i["check"], "Level": i["severity"], "Rows": i["count"],
                                            "Meaning": i["message"]} for i in issues]),
                             hide_index=True, width="stretch")
            else:
                st.success("No problems found.")
            gaps = report.get("gaps") or []
            if gaps:
                st.markdown(f"**Gaps in time** ({len(gaps)}): periods with no bars. Weekends and holidays are "
                            "expected; none is ever filled in.")
                st.dataframe(pd.DataFrame(gaps).head(500), hide_index=True, width="stretch")
    with tab_tech:
        theme.rows([("Dataset id", theme.esc(choice)), ("Source file", theme.esc(row["source_file"])),
                    ("Original file SHA-256", theme.esc(manifest.get("source", {}).get("sha256", ""))),
                    ("Dataset SHA-256", theme.esc(manifest.get("result", {}).get("sha256", ""))),
                    ("Server clock", theme.esc(row["server_clock"])),
                    ("Import layout", theme.esc(manifest.get("processing", {}).get("parameters", {}).get("format_name"))),
                    ("Processed at", theme.esc(row["processed_at"]))])
        with st.expander("Full manifest (provenance record)"):
            st.json(json.loads(da.clean_message(json.dumps(manifest), paths)), expanded=False)


def _price_chart(dataset_id: str, cov, paths: da.Paths) -> None:
    view = st.radio("View", ["Daily overview", "Bars in a date range"], horizontal=True, key=f"view_{dataset_id}")
    if view == "Daily overview":
        bars = load_price_bars(dataset_id, paths.data_root)
        bars = bars[bars["time_utc"].notna()]
        daily = build_daily_bars(bars[["time_utc", "open", "high", "low", "close"]])
        fig = go.Figure(go.Candlestick(x=daily["day"], open=daily["open"], high=daily["high"], low=daily["low"],
                                       close=daily["close"], increasing_line_color=theme.SERIES[0],
                                       decreasing_line_color=theme.LOSS, name="Daily"))
        fig.update_layout(xaxis_rangeslider_visible=False)
        st.plotly_chart(theme.style_figure(fig, 380, "Price"), width="stretch")
        theme.note("Daily candles built from the bars; a trading day ends 17:00 New York time. Bid prices.")
        return
    last = cov.last_bar_utc.date()
    first = cov.first_bar_utc.date()
    a, b = st.columns(2)
    start = a.date_input("From (UTC)", value=max(first, last - timedelta(days=5)), min_value=first, max_value=last,
                         key=f"from_{dataset_id}")
    end = b.date_input("To (UTC)", value=last, min_value=first, max_value=last, key=f"to_{dataset_id}")
    if start > end:
        st.warning("The start date is after the end date.")
        return
    if (end - start).days > 31:
        st.warning("Choose at most 31 days for bar-by-bar view (use the daily overview for longer spans).")
        return
    bars = load_price_bars(dataset_id, paths.data_root, pd.Timestamp(start, tz="UTC"),
                           pd.Timestamp(end, tz="UTC") + pd.Timedelta(days=1))
    if bars.empty:
        theme.empty_state("No bars in this range", "Weekends and holidays have no bars.")
        return
    fig = go.Figure(go.Candlestick(x=bars["time_utc"], open=bars["open"], high=bars["high"], low=bars["low"],
                                   close=bars["close"], increasing_line_color=theme.SERIES[0],
                                   decreasing_line_color=theme.LOSS, name="Bars"))
    fig.update_layout(xaxis_rangeslider_visible=False)
    st.plotly_chart(theme.style_figure(fig, 380, "Price"), width="stretch")
    flagged = bars[bars["flags"].fillna("") != ""]
    theme.note(f"{len(bars):,} bars, times in UTC, bid prices. {len(flagged)} of them carry a data flag.")


# --- import ---------------------------------------------------------------------------------------------------------


def page_import(paths: da.Paths) -> None:
    theme.page_header("Import data", "Upload a bar export. The original is stored read-only and never changed; a "
                                     "UTC research dataset is built from it.")
    if not actions.actions_enabled():
        st.info("Importing is switched off on this copy of MarketLab (MARKETLAB_UI_ACTIONS=off).")
        _import_history(paths)
        return
    status = da.project_status(paths)
    if status.get("config_error"):
        st.error(f"A settings file has a problem: {status['config_error']}")
        return
    config = load_config(paths.config_dir)
    formats = load_data_formats(paths.config_dir)

    st.subheader("1 · Choose the file")
    st.caption("In MetaTrader 5: View → Symbols → Bars, pick the symbol and bar size, choose the dates, Export Bars.")
    upload = st.file_uploader("Bar export (.csv, .txt, or an MT5 export with no extension)", type=None,
                              key="import_upload")
    if upload is None:
        _import_history(paths)
        return
    content = upload.getvalue()
    digest = hashlib.sha256(content).hexdigest()
    try:
        importer.safe_file_name(upload.name)
        sniffed = importer.sniff(content)
    except importer.ImportProblem as exc:
        st.error(f"This file can't be imported: {exc}")
        _import_history(paths)
        return
    theme.rows([("File", theme.esc(upload.name)), ("Size", f"{len(content) / 1024 / 1024:.1f} MB"),
                ("Columns found", theme.esc(", ".join(sniffed.columns))),
                ("Separator", importer.DELIMITERS[sniffed.delimiter])])

    st.subheader("2 · Describe the data")
    instruments = sorted(config.instruments.instruments)
    a, b, d = st.columns(3)
    guessed_inst = importer.guess_instrument(upload.name, instruments) or instruments[0]
    instrument = a.selectbox("Instrument", instruments, index=instruments.index(guessed_inst))
    tfs = list(TIMEFRAME_MINUTES)
    guessed_tf = importer.guess_timeframe(upload.name)
    timeframe = b.selectbox("Bar size", tfs, index=tfs.index(guessed_tf or "M15"),
                            help="Detected from the file name" if guessed_tf else "Not in the file name: check it")
    configured = config.sessions.broker_server_timezone
    zones = ([configured] if configured else []) + [z for z in TIMEZONES if z != configured] + ["Other…"]
    zone = d.selectbox("Server timezone of the file's times", zones,
                       format_func=lambda z: f"{z} (your broker, from settings)" if z == configured else z)
    if zone == "Other…":
        zone = d.text_input("IANA timezone, optionally with an hour shift", placeholder="e.g. America/New_York +7h")
    if zone and zone != configured:
        st.warning("This timezone differs from your broker setting. It is recorded with the dataset; a wrong "
                   "timezone shifts every session time.")

    st.subheader("3 · Match the columns")
    fields = [("datetime", "Date and time (one column)"), ("date", "Date"), ("time", "Time"), ("open", "Open"),
              ("high", "High"), ("low", "Low"), ("close", "Close"), ("tick_volume", "Tick volume"),
              ("volume", "Volume"), ("spread", "Spread (points)")]
    options = ["—"] + sniffed.columns
    mapping: dict[str, str | None] = {}
    cols = st.columns(5)
    for i, (key, text) in enumerate(fields):
        suggested = sniffed.mapping.get(key)
        pick = cols[i % 5].selectbox(text, options, index=options.index(suggested) if suggested in options else 0,
                                     key=f"map_{key}_{digest[:8]}")
        mapping[key] = None if pick == "—" else pick
    formats_all = sniffed.datetime_formats + [f for f in importer.DATETIME_FORMATS if f not in sniffed.datetime_formats]
    e, g = st.columns([2, 1])
    dt_format = e.selectbox("Timestamp format", formats_all, help="Formats that read every sample row are listed first",
                            format_func=lambda f: f + ("  ✓ matches the sample" if f in sniffed.datetime_formats else ""))
    decimal = g.selectbox("Decimal mark", [".", ","], index=0 if sniffed.decimal == "." else 1)
    for n in sniffed.notes:
        st.info(n)
    try:
        fmt = importer.build_format(sniffed, mapping, dt_format, decimal)
    except importer.ImportProblem as exc:
        st.warning(str(exc))
        _import_history(paths)
        return

    st.subheader("4 · Preview")
    try:
        sample = importer.preview(content, fmt)
        st.dataframe(sample.head(10), hide_index=True, width="stretch")
        if sample.attrs.get("problems"):
            st.warning("In these first rows: " + ", ".join(sample.attrs["problems"]).replace("_", " ")
                       + ". Check the column choices and timestamp format.")
    except importer.ImportProblem as exc:
        st.error(f"The preview can't be read with these choices: {exc}")
        _import_history(paths)
        return

    st.subheader("5 · Check and import")
    check_key = f"check_{digest}_{hashlib.sha256(fmt.model_dump_json().encode()).hexdigest()[:8]}_{timeframe}"
    if st.button("Check the whole file", key="import_check"):
        try:
            with st.spinner("Checking every row…"):
                st.session_state[check_key] = actions.check_upload(content, fmt, timeframe, paths)
        except Exception as exc:
            c.show_error(exc, paths)
    report = st.session_state.get(check_key)
    if report is not None:
        st.markdown(f"**{report.row_count:,} bars** from {report.first_time} to {report.last_time} (server time).")
        errors = [i for i in report.issues if i.severity == "error"]
        if report.issues:
            st.dataframe(pd.DataFrame([{"Check": i.check, "Level": i.severity, "Rows": i.count, "Meaning": i.message}
                                       for i in report.issues]), hide_index=True, width="stretch")
            st.caption("Flagged rows are kept and marked, never changed or deleted.")
        else:
            st.success("No problems found.")
        if errors:
            st.warning(f"{sum(i.count for i in errors)} rows are errors. You can still import; a backtest must then "
                       "leave them out explicitly, and that choice is recorded.")
        if st.button("Import this file", type="primary", key="import_go", disabled=not zone):
            try:
                with st.spinner("Storing the original and building the UTC dataset…"):
                    outcome = actions.import_upload(file_name=upload.name, content=content, instrument=instrument,
                                                    timeframe=timeframe, server_timezone=zone, fmt=fmt, paths=paths)
            except Exception as exc:
                c.show_error(exc, paths)
            else:
                c.coverage.clear()
                st.success(("This exact file was already stored; " if outcome.already_present else "Stored. ")
                           + f"Dataset ready: {outcome.result.dataset_id}")
                c.go_button("Open the dataset", "Datasets", "import_open", primary=True,
                            open_dataset=outcome.result.dataset_id)
                c.go_button("Start a backtest", "Backtest", "import_backtest")
    else:
        st.caption("Check the file first; nothing is stored until you import.")
    _import_history(paths)


def _import_history(paths: da.Paths) -> None:
    st.subheader("Import history")
    history = da.import_history(paths)
    if not history:
        theme.empty_state("No imports yet", "Every import attempt, successful or not, is listed here.")
        return
    st.dataframe(pd.DataFrame([{
        "When (UTC)": (h.get("at") or "")[:19].replace("T", " "), "File": h.get("file_name"),
        "Instrument": h.get("instrument"), "Bar size": h.get("timeframe"), "Timezone": h.get("server_timezone"),
        "Result": h.get("status"), "Dataset": h.get("dataset_id"), "Bars": h.get("rows"),
        "Error rows": h.get("rows_with_errors"), "Message": h.get("message", ""),
    } for h in history]), hide_index=True, width="stretch")


# --- settings ---------------------------------------------------------------------------------------------------------


def page_settings(paths: da.Paths) -> None:
    theme.page_header("Settings", "What every test uses. Required values must be set; assumptions are labelled as "
                                  "such in every report.")
    status = da.project_status(paths)
    if status.get("config_error"):
        st.error(f"A settings file has a problem: {status['config_error']}")
        return
    if status["readiness_problems"]:
        st.warning("These still need your input before a test can run:\n\n"
                   + "\n".join(f"- {p}" for p in status["readiness_problems"]))
    else:
        st.success("All the settings a test needs are set.")
    kinds = {"Required": "ok", "Optional": "neutral", "Assumption": "warning"}
    for section in da.settings_sections(paths):
        with st.container(border=True):
            st.markdown(f"**{theme.esc(section['title'])}**")
            st.caption(section["about"])
            st.markdown("".join(
                f"<div class='ml-row'><span class='k'>{theme.esc(name)} &nbsp;{theme.badge(kind, kinds[kind])}</span>"
                f"<span class='v'>{theme.esc(value)}<br><span class='ml-note'>{theme.esc(source)}</span></span></div>"
                for name, value, kind, source in section["rows"]), unsafe_allow_html=True)
    theme.note("Settings are version-controlled files (config/). Changing one is a project decision: it is recorded in "
               "docs/DECISIONS.md, and the pass/fail rules are never changed after seeing results.")
    _schedule(paths)
    _alerts(paths)
    theme.note(f"Code version {status.get('git_commit') or 'unknown'} · settings fingerprint {status.get('config_hash')}")


def _schedule(paths: da.Paths) -> None:
    from marketlab.scheduling import ScheduleError, load_schedule

    with st.container(border=True):
        st.markdown("**Background jobs on the server**")
        st.caption("How often MarketLab works by itself. Set in config/schedule.yaml (times in UTC); a redeploy applies "
                   "a change to the server's timers.")
        try:
            schedule = load_schedule(paths.config_dir)
        except ScheduleError as exc:
            st.error(f"config/schedule.yaml can't be used: {exc}")
            return
        theme.rows([(name, theme.esc(when)) for name, when in schedule.describe()])


def _alerts(paths: da.Paths) -> None:
    from marketlab import alerts
    from marketlab.live.opportunities import LOG_FILE

    with st.container(border=True):
        st.markdown("**Phone alerts (ntfy)**")
        st.caption("MarketLab sends a short alert when something needs you: the live feed stops while the market is "
                   "open, an opportunity waits for your decision, an open trade has no stop, an approved ticket isn't "
                   "recorded, or research jobs fail. Alerts carry no prices, balances or account details. They go "
                   "through ntfy.sh, a free public service: anyone who knows the channel name can read them, so it is "
                   "long and random. Keep it private.")
        info = alerts.channel_info(paths.live_dir)
        if info:
            st.markdown("**1.** Install the free **ntfy** app on your phone. **2.** Tap **+**, subscribe to this "
                        "channel (server ntfy.sh):")
            st.code(info["topic"], language=None)
            st.caption(f"Created {info['created_at'][:16].replace('T', ' ')} UTC.")
        elif not actions.actions_enabled():
            theme.note("No alert channel yet.")
        if not actions.actions_enabled():
            return
        left, right = st.columns(2)
        if left.button("Replace the alert channel" if info else "Create an alert channel", key="alerts_create",
                       help="A new random channel name. The old one stops receiving alerts."):
            alerts.create_channel(paths.live_dir)
            st.success("Channel created. Subscribe to it in the ntfy app, then send a test alert.")
            st.rerun()
        if info and right.button("Send a test alert", key="alerts_test"):
            try:
                alerts.send_test(paths.live_dir)
            except Exception as exc:
                st.error(f"The test alert could not be sent: {type(exc).__name__}. Check the server's internet "
                         "connection and try again.")
            else:
                st.success("Test alert sent. It should arrive on your phone within a few seconds.")
        live = paths.live_dir / LOG_FILE
        if info and live.exists():
            sent = alerts.AlertLog(live).entries(10)
            if not sent.empty:
                st.dataframe(pd.DataFrame({"When (UTC)": sent["at"].dt.strftime("%d %b %H:%M"),
                                           "What": sent["event"], "Alert": sent["text"]}),
                             hide_index=True, width="stretch")


# --- holdout log ----------------------------------------------------------------------------------------------------------


def page_holdout(paths: da.Paths) -> None:
    theme.page_header("Final holdout log", "The final holdout is reserved for one last test. Every access, and every "
                                           "retirement, is recorded here permanently.")
    events = da.holdout_events(paths)
    status = da.project_status(paths)
    st.markdown(f"Current holdout: **{(status.get('periods') or {}).get('holdout') or 'not set'}**")
    if events.empty:
        st.success("The final holdout has never been opened.")
    else:
        labels = {"accessed": "Opened for the final test", "contaminated": "Retired (seen; no longer independent)"}
        st.dataframe(pd.DataFrame([{"#": e["event_id"], "When (UTC)": e["occurred_at"][:19].replace("T", " "),
                                    "Event": labels.get(e["event_type"], e["event_type"]),
                                    "Holdout": f"{e['holdout_start']} to {e['holdout_end']}", "Reason": e["reason"],
                                    "event_type": e["event_type"]} for _, e in events.iterrows()]),
                     hide_index=True, width="stretch", column_config={"event_type": None})
    st.subheader("Pass/fail rule changes")
    changes = da.criteria_changes(paths)
    if changes.empty:
        st.markdown("None recorded: the rules have not changed since they were fixed.")
    else:
        st.dataframe(changes, hide_index=True, width="stretch")
