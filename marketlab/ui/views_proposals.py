"""Improvement ideas page: testable ideas drawn from recorded evidence, their fixed success rule, and the
track record of ideas already tested. Presentation only; the logic is in marketlab/research/proposals.py."""

from __future__ import annotations

from typing import Any

import pandas as pd
import streamlit as st

from marketlab.config import load_config
from marketlab.research import experimental as ex, insights, proposals as pr
from marketlab.strategies import APPROVED_STRATEGIES
from marketlab.ui import actions
from marketlab.ui import common as c
from marketlab.ui import data_access as da
from marketlab.ui import theme
from marketlab.ui.views_insights import _labelled

STRENGTH_BADGE = {pr.SUPPORTED: ("Supported by evidence", "ok"), pr.EXPLORATORY: ("Exploratory lead", "warning")}


def _key(idea: pr.Idea) -> str:
    return f"idea_{idea.key}"


def _evidence(evidence: dict[str, Any]) -> str:
    return "<br>".join(f"{theme.esc(str(k).replace('_', ' '))}: {theme.esc(v)}" for k, v in evidence.items())


def _ideas(paths: da.Paths, groups) -> tuple[list[pr.Idea], list[str]]:
    """Every idea for each approved strategy's latest validation, and the strategies that have none to learn from."""
    ideas: list[pr.Idea] = []
    missing = []
    for name, module in sorted(APPROVED_STRATEGIES.items()):
        group = insights.latest_validation(groups, f"{name} v{module.VERSION}")
        if group is None:
            missing.append(name)
            continue
        dev = insights.development_run(group)
        labelled = _labelled(dev["experiment_id"], dev["dataset_id"], str(paths.data_root),
                             str(paths.report_dir)) if dev else None
        if labelled is not None:
            ideas += pr.condition_ideas(name, labelled, group)
        ideas += pr.parameter_ideas(name, group)
    return pr.rank(ideas), missing


def _track(paths: da.Paths, versions, groups, min_trades: int) -> None:
    st.subheader("Track record")
    rows = pr.track_record(versions, groups, min_trades)
    tested = [r for r in rows if r.held_up is not None]
    held = [r for r in tested if r.held_up]
    theme.kpi_row([
        ("Ideas tested", str(len(tested)), "Experimental versions with a validation to judge"),
        ("Held up on new data", f"{len(held)} of {len(tested)}" if tested else "—",
         "Better average R than the original on the validation period, with enough trades"),
        ("Waiting for a test", str(len(rows) - len(tested)), "Recorded versions not yet judged"),
    ])
    if rows:
        st.dataframe(pd.DataFrame([{
            "Version": r.version_id, "Idea": r.label, "Status": r.status,
            "Original R / trade": theme.num(r.original_r, 3) if r.original_r is not None else "—",
            "Version R / trade": theme.num(r.experimental_r, 3) if r.experimental_r is not None else "—",
            "Version trades": r.experimental_trades if r.experimental_trades is not None else "—",
            "Held up?": {True: "Yes", False: "No", None: "Not judged yet"}[r.held_up]} for r in rows]),
            hide_index=True, width="stretch")
        theme.note("This is the honest base rate: how often an idea that looked good on old data still worked on "
                   "data it had not seen. Trust the next idea about that much.")
    else:
        theme.empty_state("Nothing tested yet", "Turn an idea below into an experimental version and test it.")


def _idea_card(idea: pr.Idea, versions, events, paths: da.Paths, min_trades: int, uses: dict[str, list[str]]) -> None:
    key = _key(idea)
    tested = pr.tested_as(idea, versions)
    with st.container(border=True):
        label, status = STRENGTH_BADGE[idea.strength]
        st.markdown(f"### {theme.esc(idea.title)}")
        st.markdown(f"{theme.badge(label, status)} {theme.badge(idea.source, 'neutral')}"
                    + (f" {theme.badge('Tested as ' + tested.record['version_id'], 'neutral')}" if tested else ""),
                    unsafe_allow_html=True)
        st.markdown(theme.esc(idea.hypothesis))
        theme.rows([
            ("What would change", theme.esc(ex.describe_change(idea.change_type, idea.change))),
            ("Development period (in-sample)",
             theme.esc(f"original {idea.before['mean_r']:+.3f} R over {idea.before['trades']} trades → with the change "
                       f"{idea.after['mean_r']:+.3f} R over {idea.after['trades']} trades")),
            ("Evidence", _evidence(idea.evidence)),
            ("Success rule, fixed now", theme.esc(pr.prediction_text(min_trades))),
        ])
        for n in idea.notes:
            theme.note(n)
        if pr.still_losing(idea):
            theme.note(f"Even on the data this idea came from, {idea.base_name} would still lose on average with the "
                       "change. At best it makes a losing strategy lose less.")
        if tested:
            c.go_button("See its result", "Strategy versions", key=f"{key}_open",
                        ver_filter=idea.base_name)
            return
        tried = uses.get(idea.base_name, [])
        if tried:
            theme.note(f"Testing it uses the validation period again: it has already judged {len(tried)} version(s) "
                       f"of {idea.base_name}. Each extra test makes a lucky pass more likely.")
        if not actions.actions_enabled():
            return
        left, right = st.columns([1, 2])
        if left.button("Turn into an experimental version", key=f"{key}_create", type="primary"):
            try:
                record = actions.turn_idea_into_version(paths, idea)
            except Exception as exc:
                c.show_error(exc, paths)
                return
            st.success(f"Recorded {record['version_id']}, not approved and not tested yet. Test it on the "
                       "Strategy versions page.")
            c.go_button("Go to Strategy versions", "Strategy versions", key=f"{key}_go", ver_filter=idea.base_name)
        with right.expander("Dismiss this idea"):
            note = st.text_input("Why (kept with the decision)", key=f"{key}_note")
            if st.button("Dismiss", key=f"{key}_dismiss"):
                try:
                    actions.dismiss_idea(paths, idea, note)
                except Exception as exc:
                    c.show_error(exc, paths)
                    return
                st.rerun()


def page_proposals(paths: da.Paths) -> None:
    theme.page_header("Improvement ideas", "Testable ideas drawn from the recorded research, each with its evidence "
                                           "and a success rule fixed before any test. Nothing is changed or tested "
                                           "until you choose to.")
    with st.container(border=True):
        st.markdown("**How ideas are found and judged**")
        st.markdown(
            "- Ideas come from the **development period** only: market conditions where a strategy lost (Insights), "
            "and nearby parameter values that did clearly better in the sensitivity runs.\n"
            "- **Supported by evidence**: at least 30 trades and a 99% range wholly below zero. "
            "**Exploratory lead**: a clear difference (0.05 R or more per trade) without that evidence. Most leads "
            "turn out to be noise.\n"
            "- The **success rule** is the same for every idea and fixed before it is tested: a higher average result "
            "per trade than the original on the validation period, with enough trades.\n"
            "- An idea becomes a separate **experimental version** only when you click; the original never changes.")
    try:
        config = load_config(paths.config_dir)
    except Exception as exc:
        c.show_error(exc, paths)
        return
    min_trades = int(config.research.acceptance_criteria.min_trades)
    periods = config.research.periods
    groups = c.groups(paths)
    versions = da.list_strategy_versions(paths)
    events = da.list_proposal_events(paths)
    records = da.list_experiments(paths)
    _track(paths, versions, groups, min_trades)

    st.subheader("Ideas")
    with st.spinner("Reading the recorded trades…"):
        ideas, missing = _ideas(paths, groups)
    if missing:
        theme.note("No completed validation yet for " + ", ".join(missing) + ", so no ideas for it.")
    uses = {name: ex.validation_uses(records, name, str(periods.development.start), str(periods.validation.end))
            for name in APPROVED_STRATEGIES}
    open_ideas = [i for i in ideas if not pr.dismissed(i, events)]
    shown_dismissed = [i for i in ideas if pr.dismissed(i, events)]
    if not open_ideas:
        theme.empty_state("No ideas right now", "No market condition or nearby parameter value stands out clearly "
                                                "enough. That is a result too: more data or new strategy ideas are the "
                                                "honest next step.")
    for idea in open_ideas:
        _idea_card(idea, versions, events, paths, min_trades, uses)
    if shown_dismissed:
        with st.expander(f"Dismissed ideas ({len(shown_dismissed)})"):
            for idea in shown_dismissed:
                d = pr.dismissed(idea, events)
                st.markdown(f"**{theme.esc(idea.title)}**: dismissed {theme.esc(d['occurred_at'][:10])}, "
                            f"“{theme.esc(d['note'])}”", unsafe_allow_html=True)
                if actions.actions_enabled() and st.button("Reopen", key=f"{_key(idea)}_reopen"):
                    actions.reopen_idea(paths, idea)
                    st.rerun()
    theme.note(c.DISCLAIMER)
