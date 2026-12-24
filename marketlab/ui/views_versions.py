"""Strategy versions page: experimental versions of approved strategies, side by side with their originals.

Presentation only. Creating a version, running its validation and recording the owner's decision all go
through marketlab/ui/actions.py into marketlab/research/experimental.py; every number shown was recorded
by the research engine.
"""

from __future__ import annotations

import json
from typing import Any, Optional

import pandas as pd
import streamlit as st

from marketlab.config import load_config
from marketlab.research import catalog, conditions, experimental as ex, insights
from marketlab.strategies import APPROVED_STRATEGIES
from marketlab.ui import actions
from marketlab.ui import common as c
from marketlab.ui import data_access as da
from marketlab.ui import theme
from marketlab.ui.views_research import _datasets_for

STATUS_BADGE = {"proposed": "neutral", "validated": "warning", "approved": "ok", "rejected": "blocked",
                "keep_researching": "neutral"}
DECISION_TEXT = {"approved": "Approve this version", "rejected": "Reject it",
                 "keep_researching": "Keep researching (no decision yet)"}


def _evidence_text(evidence: dict[str, Any]) -> str:
    if not evidence:
        return "none recorded"
    return "<br>".join(f"{theme.esc(str(k).replace('_', ' '))}: {theme.esc(v)}" for k, v in evidence.items())


def _value(key: str, value: Any, ccy: str) -> str:
    if value is None:
        return "—"
    if key in ("verdict", "folds"):
        return str(value)
    return c.format_metric(key, value, ccy)


def _change(key: str, value: Optional[float], ccy: str) -> str:
    if value is None:
        return ""
    sign = "+" if value > 0 else ("−" if value < 0 else "")
    if key == "win_rate":
        return f"{sign}{abs(value) * 100:.1f} pts"
    if key == "trades":
        return f"{sign}{abs(int(value))}"
    return sign + c.format_metric(key, abs(value), ccy)


def _comparison(original: catalog.ExperimentGroup, candidate: catalog.ExperimentGroup, paths: da.Paths,
                key: str) -> None:
    problems = insights.comparison_problems(original, candidate)
    if problems:
        theme.note("These two validations can't be compared fairly: " + "; ".join(problems) + ".")
        return
    ccy = c.currency(paths)
    rows = insights.compare_versions(original, candidate)
    table = pd.DataFrame([{"Period": r["period"], "Measure": r["measure"],
                           "Original": _value(r["key"], r["original"], ccy),
                           "Experimental": _value(r["key"], r["experimental"], ccy),
                           "Difference": _change(r["key"], r["change"], ccy)} for r in rows])
    st.dataframe(table, hide_index=True, width="stretch")
    curves = []
    for name, group in (("Original", original), ("Experimental", candidate)):
        run = insights.run_by_role(group, "Validation period, base costs")
        trades = c.trades_for(run, paths) if run else None
        if trades is not None and not trades.empty:
            curves.append((name, c.equity_series(trades)))
    if len(curves) == 2:
        st.markdown("**Validation period (out-of-sample), base costs: return since start**")
        st.plotly_chart(c.returns_overlay(curves), width="stretch", key=f"ver_curve_{key}")


def _run_form(view: ex.VersionView, paths: da.Paths, default_dataset: Optional[str], key: str) -> None:
    module = APPROVED_STRATEGIES[view.record["base_name"]]
    datasets = _datasets_for(paths, module.TIMEFRAME)
    if datasets.empty:
        theme.note(f"No {module.TIMEFRAME} dataset to test on yet.")
        return
    labels = {r["dataset_id"]: c.dataset_label(r, paths) for _, r in datasets.iterrows()}
    ids = list(labels)
    index = ids.index(default_dataset) if default_dataset in ids else 0
    dataset_id = st.selectbox("Dataset (the original's dataset is chosen, so the two are comparable)", ids,
                              index=index, format_func=lambda i: labels[i], key=f"ver_ds_{key}")
    if st.button("Run the full validation of this version", key=f"ver_run_{key}", type="primary"):
        try:
            with st.spinner("Running… this can take a few minutes. Keep this page open."):
                job = actions.run_test(dataset_id, paths, strategy_name=view.record["base_name"],
                                       version_id=view.record["version_id"])
        except Exception as exc:
            c.show_error(exc, paths)
            return
        theme.verdict_banner(job.outcome.verdict, job.outcome.reasons, kind="Experimental verdict")
        st.button("Show the comparison", key=f"ver_refresh_{key}")


def _decision_form(view: ex.VersionView, paths: da.Paths, key: str) -> None:
    st.markdown("**Your decision**")
    choice = st.radio("Decision", list(DECISION_TEXT), format_func=DECISION_TEXT.get, key=f"ver_dec_{key}",
                      horizontal=True, label_visibility="collapsed")
    if choice == "approved":
        theme.note("Approving records that you accept this version as a strategy of its own. The original stays "
                   "as it is. Only an approved version may later be tested on the final holdout, once that period "
                   "has data.")
    note = st.text_input("Why (one sentence, kept with the decision)", key=f"ver_note_{key}")
    if st.button("Record my decision", key=f"ver_decide_{key}"):
        try:
            actions.decide_version(paths, view.record["version_id"], choice, note)
        except Exception as exc:
            c.show_error(exc, paths)
            return
        st.success("Decision recorded.")
        st.rerun()


def _version_card(view: ex.VersionView, groups: list[catalog.ExperimentGroup], records: list[dict[str, Any]],
                  periods, paths: da.Paths) -> None:
    rec = view.record
    key = rec["version_id"].replace(" ", "_").replace(".", "_")
    base = f"{rec['base_name']} v{rec['base_version']}"
    with st.container(border=True):
        st.markdown(f"### {theme.esc(rec['label'])}")
        st.markdown(f"{theme.badge(rec['version_id'], 'neutral')} "
                    f"{theme.badge(view.status_text, STATUS_BADGE[view.status])} "
                    f"{theme.badge('Experimental', 'warning')}", unsafe_allow_html=True)
        theme.rows([("Built on", theme.esc(base) + " (unchanged)"), ("What changed", theme.esc(view.change_text)),
                    ("Why", theme.esc(rec["reason"])), ("Evidence it came from", _evidence_text(rec["evidence"])),
                    ("Recorded", theme.esc(rec["created_at"][:16].replace("T", " ")) + " UTC")])

        candidate = insights.latest_validation(groups, rec["version_id"])
        original = insights.latest_validation(groups, base)
        if candidate is None:
            theme.empty_state("Not tested yet", "Run the full validation below. It uses the same periods, costs and "
                                                "pass/fail rules as the original.")
        else:
            theme.verdict_banner(candidate.verdict, (candidate.summary.get("metrics") or {}).get("reasons", []),
                                 kind="Experimental verdict")
            uses = ex.validation_uses(records, rec["base_name"], str(periods.development.start),
                                      str(periods.validation.end))
            if len(uses) > 1:
                theme.note(f"The validation period has now judged {len(uses)} versions of {rec['base_name']} "
                           f"({', '.join('v' + u for u in uses)}). Each extra version tried on the same period "
                           "raises the chance that one passes by luck, so treat a better result here as weaker "
                           "evidence than the first test of the original.")
            if original is None:
                theme.note(f"{base} has no completed validation to compare with.")
            else:
                st.markdown(f"**{theme.esc(base)} (original) compared with this version**")
                _comparison(original, candidate, paths, key)
                c.go_button("Open this version's full result", "Results", key=f"ver_open_{key}",
                            open_result=candidate.group_id)

        if actions.actions_enabled():
            with st.expander("Test this version" if candidate is None else "Test it again"):
                _run_form(view, paths, original.dataset_id if original else None, key)
            if view.validations:
                _decision_form(view, paths, key)
        if view.events:
            with st.expander("History"):
                st.dataframe(pd.DataFrame([{"When (UTC)": e["occurred_at"][:16].replace("T", " "),
                                            "What": ex.STATUS_TEXT.get(e["event"], e["event"]),
                                            "Note": e["note"]} for e in view.events]),
                             hide_index=True, width="stretch")


def _parse(raw: str) -> Any:
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return raw.strip()


def _create_form(paths: da.Paths) -> None:
    st.subheader("Propose a new experimental version")
    st.caption("Two kinds of change are possible, both mechanical, so no rule is made up: leave out the original's "
               "trades in one market condition, or use different values for existing parameters.")
    base_name = st.selectbox("Strategy to build on", sorted(APPROVED_STRATEGIES), key="ver_new_base")
    module = APPROVED_STRATEGIES[base_name]
    kind = st.radio("Kind of change", ["skip_condition", "parameters"], horizontal=True, key="ver_new_kind",
                    format_func={"skip_condition": "Skip trades in a market condition",
                                 "parameters": "Change a parameter value"}.get)
    if kind == "skip_condition":
        feature = st.selectbox("Condition", list(ex.CONDITION_VALUES), format_func=conditions.FEATURES.get,
                               key="ver_new_feature")
        st.caption(conditions.EXPLANATIONS[feature])
        values = st.multiselect("Skip the trades taken when it is…", ex.CONDITION_VALUES[feature],
                                key="ver_new_values")
        change: dict[str, Any] = {"feature": feature, "conditions": values}
    else:
        name = st.selectbox("Parameter", list(module.DEFAULT_PARAMS), key="ver_new_param")
        raw = st.text_input(f"New value (approved value: {module.DEFAULT_PARAMS[name]})",
                            value=str(module.DEFAULT_PARAMS[name]), key="ver_new_value")
        change = {"params": {name: _parse(raw)}}
    reason = st.text_area("Why is this worth testing?", key="ver_new_reason",
                          placeholder="e.g. On the Insights page, strong-trend trades averaged below zero on the "
                                      "development period (a leaning, not a finding).")
    evidence = st.text_input("Where the idea came from (optional)", key="ver_new_evidence",
                             placeholder="e.g. Insights, development period, 344 trades, -0.041 R")
    problems = ex.change_problems(base_name, kind, change)
    if problems:
        theme.note("Not ready yet: " + "; ".join(problems) + ".")
    else:
        theme.note("Preview: " + ex.describe_change(kind, change) + " The original stays unchanged.")
    if st.button("Record this version", key="ver_new_create", type="primary", disabled=bool(problems)):
        try:
            record = actions.create_version(paths, base_name=base_name, change_type=kind, change=change,
                                            reason=reason, evidence={"note": evidence} if evidence.strip() else {})
        except Exception as exc:
            c.show_error(exc, paths)
            return
        st.success(f"Recorded {record['version_id']}. It is not approved; test it above.")
        st.rerun()


def page_versions(paths: da.Paths) -> None:
    theme.page_header("Strategy versions", "Ideas for improving an approved strategy are tested as separate, "
                                           "permanently recorded versions. The original never changes.")
    with st.container(border=True):
        st.markdown("**How it works**")
        st.markdown(
            "- A version records **what changed, why, and the evidence** the idea came from. Records can't be "
            "edited or deleted.\n"
            "- It goes through the **same full validation** as the original: same data, periods, costs and "
            "pass/fail rules.\n"
            "- The fair test is the **validation period**. If the idea was found on development data, the "
            "development numbers are in-sample and flatter it.\n"
            "- It **can't reach the final holdout** unless you approve it, and you can only approve after a test.")
    try:
        periods = load_config(paths.config_dir).research.periods
    except Exception as exc:
        c.show_error(exc, paths)
        return
    views = da.list_strategy_versions(paths)
    groups = c.groups(paths)
    records = da.list_experiments(paths)
    names = sorted({v.record["base_name"] for v in views})
    if views:
        chosen = st.selectbox("Show versions of", ["All strategies", *names], key="ver_filter")
        shown = [v for v in reversed(views) if chosen == "All strategies" or v.record["base_name"] == chosen]
        for view in shown:
            _version_card(view, groups, records, periods, paths)
    else:
        theme.empty_state("No experimental versions yet", "Propose one below, or start from an idea on the "
                                                          "Insights page.")
    if actions.actions_enabled():
        st.divider()
        _create_form(paths)
    theme.note(c.DISCLAIMER)
