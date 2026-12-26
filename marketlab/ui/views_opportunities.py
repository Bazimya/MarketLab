"""Trade opportunities page: what the approved strategies' frozen rules signal right now, from live data only.

Presentation only. The checks, detection and the record are in marketlab/live/opportunities.py, and the scan that
gathers their inputs is marketlab/live/scanner.py (the server timer runs the same scan every minute). No position
size is worked out only in "Prepare a trade" (stage 7, marketlab/live/preparation.py); nothing places an order,
and there is no win/loss result for live opportunities (they fall in the reserved holdout).
"""

from __future__ import annotations

import pandas as pd
import streamlit as st

from marketlab.config import load_config
from marketlab.live import intelligence as it
from marketlab.live import opportunities as op
from marketlab.live import preparation as prep
from marketlab.live import scanner
from marketlab.live.feed import LiveStore, feed_status
from marketlab.timeutils import parse_server_timezone
from marketlab.ui import actions
from marketlab.ui import data_access as da
from marketlab.ui.views_live import combined_history, market_banner, market_hours
from marketlab.ui import theme

LONDON = "Europe/London"
STATE_STYLE = {op.ENTRY_NOW: "ok", op.ENTRY_PASSED: "warning", op.ENDED: "neutral"}
STATE_TEXT = {
    op.ENTRY_NOW: "The bar the research enters on is forming now. The research entered at its open ({entry}); "
                  "the price has moved since, so entering now is close to, not the same as, what was tested.",
    op.ENTRY_PASSED: "The research entry ({entry}) has passed. Entering later is not what was tested.",
    op.ENDED: "The strategy's time exit has passed; this opportunity is over.",
}


def _clock(t: pd.Timestamp) -> str:
    return f"{t.tz_convert(LONDON):%H:%M} London ({t:%H:%M} UTC)"


def _standing_line(s: op.Standing) -> tuple[str, str]:
    if s.verdict is None:
        return "Never tested: the research knows nothing about this strategy", "blocked"
    if s.supported:
        return f"Research verdict {s.verdict} ({s.source})", "ok"
    return (f"Research verdict {s.verdict} ({s.source}): the research does not show this strategy has an edge",
            "blocked" if s.verdict in ("FAIL", "INVALID") else "warning")


def _market_at_signals(paths: da.Paths, found: list[op.Opportunity]) -> dict[int, it.Intelligence]:
    """The market as it was when each signal bar closed (only bars finished by then), for the explanation."""
    history = combined_history(paths) if found else None
    if history is None:
        return {}
    clock = parse_server_timezone(load_config(paths.config_dir).sessions.broker_server_timezone)
    out = {}
    for i, o in enumerate(found):
        try:
            out[i] = it.analyse(history[1].bars, clock, o.entry_time)
        except ValueError:
            pass
    return out


def _market_lines(o: op.Opportunity, intel: it.Intelligence, calendar: pd.DataFrame | None = None) -> list[str]:
    lines = [f"Market condition at the signal: {intel.condition.label}. " + " ".join(intel.condition.reasons),
             f"Session: {intel.session}."]
    if calendar is not None:
        near = it.news_near(calendar, o.entry_time)
        lines.append(("High-importance news within 30 minutes of the research entry: " + "; ".join(
            f"{e['name']} ({e['currency']}) at {e['time_utc']:%H:%M} UTC" for _, e in near.iterrows()) + ". Prices "
            "can jump around news, and a stop can fill worse than planned.") if not near.empty else
            "No high-importance news within 30 minutes of the research entry (MT5 calendar).")
    if o.target is not None:
        way = it.in_the_way(intel.levels, o.signal_close, o.target)
        lines.append("Key levels between the signal close and the target: " + "; ".join(
            f"{l.price:.2f} ({l.name})" for l in way) + "." if way else
            "No key level lies between the signal close and the target.")
    return lines


def _card(o: op.Opportunity, s: op.Standing, now: pd.Timestamp, usable: bool, quote: tuple | None,
          intel: it.Intelligence | None = None, calendar: pd.DataFrame | None = None) -> None:
    state = o.state(now)
    side = "BUY" if o.direction == "long" else "SELL"
    standing_text, standing_style = _standing_line(s)
    with st.container(border=True):
        st.markdown(f"### {theme.esc(side)} gold · {theme.esc(o.strategy)} v{theme.esc(o.version)} "
                    f"{theme.badge(state, STATE_STYLE[state] if usable else 'neutral')} "
                    f"{theme.badge(standing_text, standing_style)}"
                    + (f" {theme.badge('Failed out-of-sample check', 'blocked')}" if s.warning else ""),
                    unsafe_allow_html=True)
        if s.warning:
            st.warning(s.warning)
        st.markdown(theme.esc(STATE_TEXT[state].format(entry=_clock(o.entry_time))))
        target = theme.num(o.target, 2) if o.target is not None else "none (time exit only)"
        rr = f"{o.reward_risk:.2f} : 1" if o.reward_risk is not None else "no fixed target"
        theme.rows([
            ("Signal", theme.esc(f"bar {_clock(o.signal_time)}, closed at {o.signal_close:.2f}")),
            ("Stop loss", theme.esc(f"{o.stop:.2f}, {o.risk:.2f} USD per ounce from the signal close")),
            ("Take profit", theme.esc(target)),
            ("Planned reward : risk", theme.esc(rr)),
            ("Time exit", theme.esc(_clock(o.exit_at) if o.exit_at is not None else "none")),
        ])
        if quote is not None and state == op.ENTRY_NOW and usable:
            bid, ask = quote
            pay = ask if o.direction == "long" else bid
            st.caption(f"Now: bid {bid:.2f} / ask {ask:.2f}. A {side.lower()} now fills near {pay:.2f}, "
                       f"{pay - o.signal_close:+.2f} from the signal close; the stop distance changes by the same amount.")
        with st.expander("Why the rules signalled"):
            st.write(o.explanation)
        if intel is not None:
            with st.expander("The market at the signal"):
                for line in _market_lines(o, intel, calendar):
                    st.markdown(f"- {theme.esc(line)}")
                st.caption("Context only: the strategy's frozen rules don't use these levels or the condition, and "
                           "MarketLab has not tested whether they change the outcome.")


def page_opportunities(paths: da.Paths) -> None:
    theme.page_header("Trade opportunities", "What the approved strategies' frozen rules signal right now, found in "
                                             "live MT5 data only. Not advice, and nothing is traded for you.")

    @st.fragment(run_every=30)
    def _live_part() -> None:
        result = scanner.run(paths)
        if result is None:
            theme.empty_state("Nothing to scan yet", "Import an M15 dataset and connect MT5 on the Live market page.")
            return
        market_banner(it.current_status(LiveStore(paths.live_dir / op.LOG_FILE), market_hours(paths), result.now))
        standings = scanner.standings(paths)
        if not any(s.supported for s in standings.values()):
            theme.verdict_banner("INCONCLUSIVE", [
                "No approved strategy has passed MarketLab's research. Each signal below is what its frozen rules "
                "would do, shown and recorded for the forward test, not a recommendation to trade.",
                "Strategy standings: " + "; ".join(f"{k} {v.verdict or 'untested'} ({v.source})"
                                                   + (", FAILED the out-of-sample check" if v.warning else "")
                                                   for k, v in sorted(standings.items())) + "."],
                kind="Research support")
        if result.usable:
            theme.verdict_banner("PASS", [f"Feed live, agreement check passes, no missing bars. Checked "
                                          f"{result.now:%H:%M:%S} UTC; this section refreshes every 30 seconds."],
                                 kind="Live data checks")
        else:
            theme.verdict_banner("FAIL", result.problems + ["Until these are fixed, nothing below is an opportunity."],
                                 kind="Live data checks")
        store = LiveStore(paths.live_dir / op.LOG_FILE)
        status = feed_status(store, now=result.now)
        quote = (status.bid, status.ask) if status.usable and status.bid is not None else None

        st.subheader("In the last 24 hours")
        if not result.opportunities:
            theme.note("No approved strategy has signalled on live bars in the last 24 hours. MLH-1 and MLH-2 decide "
                       "in the London morning; MLH-3 between its window times. Weekends and holidays have none.")
        context = _market_at_signals(paths, result.opportunities)
        calendar = store.calendar() if store.calendar_delivered_at() is not None else None
        for i, o in enumerate(result.opportunities):
            _card(o, standings.get(o.strategy, op.Standing(None, "never tested")), result.now, result.usable, quote,
                  context.get(i), calendar)

    _live_part()
    _prepare(paths)

    st.subheader("Every opportunity recorded")
    st.caption("Each one is kept from the first minute it was seen, whether or not anyone was looking, and can't be "
               "changed or removed. Results are deliberately not shown: live data from 23 Dec 2026 is the reserved "
               "final holdout, judged once at the end, not trade by trade.")
    log_file = paths.live_dir / op.LOG_FILE
    entries = op.OpportunityLog(log_file).entries() if log_file.exists() else pd.DataFrame()
    if entries.empty:
        theme.note("None yet.")
        return
    st.dataframe(pd.DataFrame({
        "Seen first (UTC)": entries["detected_at"].dt.strftime("%d %b %H:%M"),
        "Strategy": entries["strategy"] + " v" + entries["version"],
        "Side": entries["direction"].map({"long": "BUY", "short": "SELL"}),
        "Research entry (UTC)": entries["entry_time"].dt.strftime("%d %b %H:%M"),
        "Signal close": entries["signal_close"].round(2),
        "Stop": entries["stop"].round(2),
        "Target": entries["target"].round(2),
        "Data checks": entries["checks_passed"].map({1: "passed", 0: "failed"}),
        "Research verdict": entries["research_verdict"].fillna("untested"),
        "Research basis": entries["research_source"],
    }), hide_index=True, width="stretch")


def _prepare(paths: da.Paths) -> None:
    st.subheader("Prepare a trade")
    st.caption("Turns an opportunity into the exact MT5 order: lot size from your balance and risk, stop, target and "
               "when to close. MarketLab places no order; you enter it in MT5 yourself, or not at all.")
    result = scanner.run(paths, record=False)
    choices = [o for o in (result.opportunities if result else []) if o.state(result.now) != op.ENDED]
    if not choices:
        theme.note("No opportunity to prepare right now. A ticket can only be used in the 15 minutes after a signal "
                   "bar closes (ENTRY NOW).")
        return
    try:
        instrument, costs, max_risk = scanner.trading_models(paths)
    except Exception as exc:                         # missing contract or cost settings: say so, never guess
        st.error(f"The XAUUSD contract or cost settings are incomplete, so no lot size can be worked out: {exc}")
        return
    labels = {f"{'BUY' if o.direction == 'long' else 'SELL'} · {o.strategy} v{o.version} · research entry "
              f"{_clock(o.entry_time)} · {o.state(result.now)}": o for o in choices}
    o = labels[st.selectbox("Opportunity", list(labels), key="prep_choice")]
    warning = scanner.standings(paths).get(o.strategy, op.Standing(None, "never tested")).warning
    if warning:
        st.warning(warning)
    log = prep.PreparationLog(paths.live_dir / op.LOG_FILE)
    left, right = st.columns(2)
    balance = left.number_input("Account balance (USD), as MT5 shows it", min_value=0.0, step=100.0,
                                value=log.last_balance() or 0.0, key="prep_balance")
    risk = right.number_input(f"Risk on this trade (% of balance, at most {max_risk:g}%)", min_value=0.0,
                              max_value=max_risk, value=max_risk, step=0.1, key="prep_risk")

    status = feed_status(LiveStore(paths.live_dir / op.LOG_FILE), now=result.now)
    quote = (prep.Quote(status.bid, status.ask, status.quote_time or result.now)
             if status.bid is not None and status.ask is not None else None)
    t = prep.prepare(o, result.now, result.problems, status.usable, quote, balance, risk, max_risk, instrument, costs,
                     broker_symbol=status.broker_symbol or "XAUUSD.m")
    if t.usable:
        theme.verdict_banner("PASS", [f"Ready: every check passes (price at {t.quote.time:%H:%M:%S} UTC). Prices move, "
                                      "so check the volume and stop again in MT5 before you press the button."],
                             kind="Ticket")
    else:
        theme.verdict_banner("FAIL", t.refusals + ["Preview only: don't use these numbers for a trade."], kind="Ticket")

    rr = f"{t.reward_risk:.2f} : 1" if t.reward_risk is not None else "no target"
    theme.kpi_row([
        ("Volume", f"{t.lots:.2f} lots", f"budget {theme.money(t.risk_budget)} ({t.risk_percent:g}%)"),
        ("If the stop is hit", theme.money(-t.loss_at_stop) if t.loss_at_stop is not None else "—",
         "estimated, costs included"),
        ("If the target is hit", theme.money(t.profit_at_target) if t.profit_at_target is not None else "—",
         "estimated, costs included" if t.target is not None else "no target: closed at the time exit"),
        ("Reward : risk", rr, "from the expected fill"),
    ])
    if t.entry_estimate is not None:
        theme.rows([
            ("Live price", theme.esc(f"bid {t.quote.bid:.2f} / ask {t.quote.ask:.2f}")),
            ("Expected fill", theme.esc(f"{t.entry_estimate:.2f} (with slippage); the research's signal close was "
                                        f"{t.signal_close:.2f}, {t.entry_estimate - t.signal_close:+.2f} away")),
        ])
    st.markdown("**In MT5**")
    st.markdown("\n".join(f"{i}. {theme.esc(step)}" for i, step in enumerate(t.mt5_steps(), start=1)))
    if t.capped_at_max_lot:
        theme.note(f"The size was capped at the broker's maximum of {instrument.max_lot:g} lots.")
    st.caption(" ".join(t.cost_notes) + " Not checked: margin and the broker's minimum stop distance; MT5 shows both "
               "in its order window.")

    if not actions.actions_enabled():
        st.info("Saving is switched off on this copy of MarketLab (MARKETLAB_UI_ACTIONS=off).")
    elif st.button("Save this ticket", disabled=not t.usable, key="prep_save",
                   help="Keeps this ticket permanently so the real trade can be linked to it later. It places no order."):
        pid = log.save(t, result.now)
        st.success(f"Saved as ticket {pid}. Nothing was sent to MT5.")

    saved = log.entries()
    if not saved.empty:
        st.markdown("**Saved tickets**")
        st.dataframe(pd.DataFrame({
            "Ticket": saved["preparation_id"],
            "Saved (UTC)": saved["saved_at"].dt.strftime("%d %b %H:%M"),
            "Strategy": saved["strategy"] + " v" + saved["version"],
            "Side": saved["direction"].map({"long": "BUY", "short": "SELL"}),
            "Lots": saved["lots"],
            "Expected fill": saved["entry_estimate"].round(2),
            "Stop": saved["stop"].round(2),
            "Target": saved["target"].round(2),
            "Risk (USD)": saved["loss_at_stop"].round(2),
        }), hide_index=True, width="stretch")
