"""Trading results page (stage 9): execution quality now; results totals sealed until the forward test ends.

Presentation only. The analysis and the seal are in marketlab/live/outcomes.py; the per-trade review is in
marketlab/live/journal.py. The split follows the owner's decision of 2026-12-24 (docs/DECISIONS.md).
"""

from __future__ import annotations

import pandas as pd
import streamlit as st

from marketlab.config import load_config
from marketlab.live import approvals as ap
from marketlab.live import journal as j
from marketlab.live import opportunities as op
from marketlab.live import outcomes as oc
from marketlab.live import preparation as prep
from marketlab.live import scanner
from marketlab.ui import actions
from marketlab.ui import data_access as da
from marketlab.ui import theme


def _execution(e: dict, max_risk: float) -> None:
    st.subheader("How the trading was done")
    st.caption("Compared with the plan (the saved tickets) and with the research's assumptions. No profit, win rate "
               "or R is shown here.")
    window = f"{e['in_window']} of {e['window_known']}" if e["window_known"] else "—"
    theme.kpi_row([
        ("Trades recorded", str(e["trades"]), f"{e['closed']} closed, {e['open']} open"),
        ("From a saved ticket", f"{e['from_ticket']} of {e['trades']}", f"{e['without_ticket']} without a plan"),
        ("Opened in the tested window", window, "the 15 minutes after the signal bar"),
        ("Opportunities taken", f"{e['opportunities_taken']} of {e['opportunities']}",
         "recorded opportunities whose live-data checks passed"),
    ])
    fill = (f"average {e['fill_mean']:+.2f}, worst {e['fill_worst']:+.2f} per ounce "
            f"({theme.money(e['fill_money'])} in total; + means worse than expected)" if e["fill_mean"] is not None
            else "no trades from a ticket yet")
    risk = (f"average {e['risk_mean']:.2f}%, highest {e['risk_max']:.2f}% of the ticket's balance (limit {max_risk:g}%)"
            if e["risk_mean"] is not None else "—")
    theme.rows([
        ("Fill against the ticket", theme.esc(fill)),
        ("Money at risk to the stop", theme.esc(risk)),
        ("Changed from the ticket", theme.esc(f"volume {e['volume_changed']}, stop {e['stop_changed']}, take profit "
                                              f"{e['target_changed']} trade(s)")),
        ("Held past the time exit", theme.esc(f"{e['held_past_exit']} trade(s)")),
        ("Commission and swap charged", theme.esc(f"{theme.money(e['commission'])} and {theme.money(e['swap'])} "
                                                  "(closed trades)")),
        ("Typing checks", theme.esc(f"{e['typing_checks']} trade(s) where MT5's profit doesn't match the typed prices")),
    ])
    for w in e["warnings"]:
        theme.verdict_banner("INCONCLUSIVE", [w], kind="Check")


def _decisions(d: dict) -> None:
    st.subheader("Your decisions")
    st.caption("Every opportunity that passed the live-data checks, and what you decided. Counts only: whether the "
               "decisions were right is part of the sealed results.")
    theme.kpi_row([
        ("Opportunities", str(d["opportunities"]), "passed the live-data checks"),
        ("Approved", str(d["approved"]), f"{d['approved_recorded']} recorded as trades, "
                                         f"{d['approved_not_recorded']} not (yet)"),
        ("Rejected", str(d["rejected"]), "reasons below" if d["rejected"] else "none"),
        ("No decision", str(d["undecided"]), "seen but neither approved nor rejected"),
    ])
    if d["rejected_by_reason"]:
        st.dataframe(pd.DataFrame({"Reason": list(d["rejected_by_reason"]),
                                   "Rejected": list(d["rejected_by_reason"].values())}),
                     hide_index=True, width="stretch")
    if d["trades_without_approval"]:
        theme.note(f"{d['trades_without_approval']} recorded trade(s) don't come from an approved ticket: they were "
                   "taken without MarketLab's checks, or before approvals existed (26 Dec 2026).")


def _results(paths: da.Paths, items, seal: oc.Seal, start, end, min_trades: int) -> None:
    st.subheader("Results by strategy")
    if seal.sealed:
        theme.verdict_banner("INVALID", [seal.reason, "Your account balance in MT5 is yours to see at any time; this "
                                         "seal only keeps MarketLab from adding up results by strategy mid-test."],
                             kind="Sealed")
        if not actions.actions_enabled():
            return
        with st.expander("Open the results early (permanently recorded)"):
            st.markdown("Opening now is recorded on the Holdout log as a holdout event and can't be undone. If you then "
                        "change a strategy because of what you saw, the forward test no longer counts for it and a new "
                        "holdout is needed.")
            confirmation = st.text_input(f"Type exactly: {oc.EARLY_OPEN_CONFIRMATION}", key="open_confirm")
            reason = st.text_input("Why open them now? (kept with the event)", key="open_reason")
            if st.button("Open the results", key="open_results"):
                try:
                    eid = actions.open_live_results_early(paths, start, end, confirmation, reason)
                except oc.OpenRefused as exc:
                    st.error(str(exc))
                else:
                    st.session_state["results_flash"] = f"Opened. Recorded as holdout event {eid}."
                    st.rerun()
        return
    theme.note(seal.reason)
    table = oc.results(items, min_trades)
    if table.empty:
        theme.empty_state("No closed trades yet", "Results appear here once trades are closed on the My trades page.")
        return
    st.dataframe(pd.DataFrame({
        "Strategy": table["group"], "Closed trades": table["trades"], "Wins": table["wins"],
        "Win rate": [theme.pct(x, ratio=True) for x in table["win_rate"]],
        "Net (USD)": table["net"].round(2),
        "Average R": [theme.num(x, 3) if x is not None and not pd.isna(x) else "—" for x in table["mean_r"]],
        "95% range (R)": [f"{lo:+.2f} to {hi:+.2f}" if lo is not None and not pd.isna(lo) else "—"
                          for lo, hi in zip(table["ci_low"], table["ci_high"])],
        "Evidence": ["enough trades" if ok else f"too few trades (under {min_trades})" for ok in table["enough"]],
    }), hide_index=True, width="stretch")
    st.caption("Net = MT5 profit + commission + swap. R = net ÷ money at risk to the stop (trades without a stop are "
               "left out of R). A range that crosses zero means the results can't tell an edge from luck.")


def page_outcomes(paths: da.Paths) -> None:
    theme.page_header("Trading results", "How your real trades were carried out, and, once the forward test allows "
                                         "it, how they turned out.")
    flash = st.session_state.pop("results_flash", None)
    if flash:
        st.success(flash)
    try:
        config = load_config(paths.config_dir)
        instrument, _, max_risk = scanner.trading_models(paths)
    except Exception as exc:
        st.error(f"The settings are incomplete: {exc}")
        return
    holdout = config.research.periods.holdout
    if holdout is None or holdout.start is None or holdout.end is None:
        st.error("No holdout period is set, so it can't be decided what may be shown.")
        return
    spec = config.instruments.instruments["XAUUSD"]
    live_file = paths.live_dir / op.LOG_FILE
    book = j.Journal(live_file)
    opportunities = op.OpportunityLog(live_file).entries()
    items = j.reviewed(book.trades(), prep.PreparationLog(live_file).entries(), opportunities, instrument)
    if not items:
        theme.empty_state("No trades recorded yet", "Record your trades on the My trades page; they are analysed here.")
    else:
        _execution(oc.execution(items, opportunities, max_risk, commission_configured=spec.commission.type != "none",
                                swap_free=spec.swap.is_swap_free()), max_risk)
    _decisions(ap.decision_summary(ap.DecisionLog(live_file).entries(), opportunities, book.trades()))
    seal = oc.seal_state(da.holdout_events(paths), holdout.start, holdout.end, pd.Timestamp.now(tz="UTC").date())
    _results(paths, items, seal, holdout.start, holdout.end, int(config.research.acceptance_criteria.min_trades))
