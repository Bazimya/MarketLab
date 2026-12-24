"""My trades page: record the trades actually taken in MT5 and compare each with its plan.

Presentation only. Storage, checks and the per-trade review are in marketlab/live/journal.py. Times are typed as
MT5 shows them (the broker's server clock) and stored in UTC. Nothing here reads from or sends to the broker.
"""

from __future__ import annotations

from datetime import datetime, time
from typing import Any, Optional

import pandas as pd
import streamlit as st

from marketlab.config import load_config
from marketlab.live import journal as j
from marketlab.live import opportunities as op
from marketlab.live import preparation as prep
from marketlab.live import scanner
from marketlab.strategies import APPROVED_STRATEGIES
from marketlab.timeutils import parse_server_timezone, utc_to_server
from marketlab.ui import actions
from marketlab.ui import data_access as da
from marketlab.ui import theme

NO_TICKET = "Not from a saved ticket"
NO_STRATEGY = "No strategy (my own decision)"


def _server(t: Any, clock) -> str:
    if t is None or pd.isna(t):
        return "—"
    return f"{utc_to_server(pd.Series([pd.Timestamp(t)]), clock).iloc[0]:%d %b %Y %H:%M}"


def _when(label: str, key: str, clock, default_utc: Optional[pd.Timestamp] = None) -> datetime:
    base = utc_to_server(pd.Series([default_utc or pd.Timestamp.now(tz="UTC")]), clock).iloc[0]
    left, right = st.columns(2)
    day = left.date_input(f"{label} date (MT5 time)", value=base.date(), key=f"{key}_date")
    clock_time = right.time_input(f"{label} time (MT5 time)", value=time(base.hour, base.minute), step=60,
                                  key=f"{key}_time")
    return datetime.combine(day, clock_time)


def _optional(value: float) -> Optional[float]:
    return value if value and value > 0 else None


def _save(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs), None
    except j.JournalError as exc:
        return None, str(exc)


def _done(message: str) -> None:
    """Redraw the page so every form and table shows the new record; the message is shown at the top."""
    st.session_state["journal_flash"] = message
    st.rerun()


def _record_open(book: j.Journal, tickets: pd.DataFrame, linked: set, clock, instrument) -> None:
    free = tickets[~tickets["preparation_id"].isin(linked)] if not tickets.empty else tickets
    labels = {NO_TICKET: None}
    for _, t in free.iterrows():
        labels[f"Ticket {t['preparation_id']}: {'BUY' if t['direction'] == 'long' else 'SELL'} {t['lots']:.2f} lots, "
               f"{t['strategy']} v{t['version']}, saved {t['saved_at']:%d %b %H:%M} UTC"] = t
    choice = st.selectbox("Which saved ticket did you follow?", list(labels), key="open_ticket")
    ticket = labels[choice]
    k = f"open_{'none' if ticket is None else ticket['preparation_id']}"     # new defaults when the ticket changes
    strategy: Optional[str] = None
    if ticket is None:
        pick = st.selectbox("Strategy", [NO_STRATEGY] + sorted(APPROVED_STRATEGIES), key=f"{k}_strategy")
        strategy = None if pick == NO_STRATEGY else pick
    side = st.radio("Side", ["BUY", "SELL"], horizontal=True, key=f"{k}_side",
                    index=0 if ticket is None or ticket["direction"] == "long" else 1, disabled=ticket is not None)
    opened = _when("Opened", f"{k}_opened", clock)
    c1, c2 = st.columns(2)
    price = c1.number_input("Open price", min_value=0.0, step=0.01, format="%.2f", key=f"{k}_price",
                            value=float(ticket["entry_estimate"]) if ticket is not None else 0.0)
    lots = c2.number_input("Volume (lots)", min_value=0.0, step=0.01, format="%.2f", key=f"{k}_lots",
                           value=float(ticket["lots"]) if ticket is not None else 0.01)
    c3, c4 = st.columns(2)
    stop = c3.number_input("Stop loss (0 = none)", min_value=0.0, step=0.01, format="%.2f", key=f"{k}_stop",
                           value=float(ticket["stop"]) if ticket is not None else 0.0)
    target = c4.number_input("Take profit (0 = none)", min_value=0.0, step=0.01, format="%.2f", key=f"{k}_target",
                             value=float(ticket["target"]) if ticket is not None and pd.notna(ticket["target"]) else 0.0)
    position = st.text_input("MT5 position number (optional)", key=f"{k}_position")
    note = st.text_input("Note (optional)", key=f"{k}_note")
    if st.button("Save this trade", key="open_save", type="primary"):
        try:
            opened_utc = j.server_time_to_utc(pd.Timestamp(opened), clock)
        except j.JournalError as exc:
            st.error(str(exc))
            return
        record = j.OpenRecord(direction="long" if side == "BUY" else "short", opened_at=opened_utc,
                              entry_price=price, lots=lots, stop=_optional(stop), target=_optional(target),
                              preparation_id=None if ticket is None else int(ticket["preparation_id"]),
                              strategy=strategy, mt5_position=position, note=note)
        tid, error = _save(book.record_open, record, instrument, pd.Timestamp.now(tz="UTC"))
        st.error(error) if error else _done(f"Saved as trade {tid}.")


def _close_fields(prefix: str, clock, default: Optional[dict] = None) -> tuple[j.CloseRecord, datetime]:
    closed = _when("Closed", prefix, clock, pd.Timestamp(default["closed_at"]) if default else None)
    c1, c2 = st.columns(2)
    price = c1.number_input("Close price", min_value=0.0, step=0.01, format="%.2f", key=f"{prefix}_price",
                            value=float(default["exit_price"]) if default else 0.0)
    reasons = list(j.EXIT_REASONS)
    reason = c2.selectbox("Why it closed", reasons, key=f"{prefix}_reason",
                          index=reasons.index(default["exit_reason"]) if default else 0)
    c3, c4, c5 = st.columns(3)
    profit = c3.number_input("Profit (USD, as MT5 shows it)", step=0.01, format="%.2f", key=f"{prefix}_profit",
                             value=float(default["profit"]) if default else 0.0)
    commission = c4.number_input("Commission (USD)", step=0.01, format="%.2f", key=f"{prefix}_commission",
                                 value=float(default["commission"]) if default else 0.0)
    swap = c5.number_input("Swap (USD)", step=0.01, format="%.2f", key=f"{prefix}_swap",
                           value=float(default["swap"]) if default else 0.0)
    note = st.text_input("Note (optional)", key=f"{prefix}_note")
    return j.CloseRecord(closed_at=pd.Timestamp("1970-01-01", tz="UTC"), exit_price=price, exit_reason=reason,
                         profit=profit, commission=commission, swap=swap, note=note), closed


def _record_close(book: j.Journal, trades: pd.DataFrame, clock) -> None:
    open_now = trades[trades["exit_price"].isna()] if not trades.empty else trades
    if open_now.empty:
        theme.note("No open trades.")
        return
    labels = {f"Trade {t['trade_id']}: {'BUY' if t['direction'] == 'long' else 'SELL'} {t['lots']:.2f} lots at "
              f"{t['entry_price']:.2f}, opened {_server(t['opened_at'], clock)} (MT5 time)": int(t["trade_id"])
              for _, t in open_now.iterrows()}
    tid = labels[st.selectbox("Trade", list(labels), key="close_trade")]
    record, closed = _close_fields(f"close_{tid}", clock)
    if st.button("Save the close", key="close_save", type="primary"):
        try:
            record.closed_at = j.server_time_to_utc(pd.Timestamp(closed), clock)
        except j.JournalError as exc:
            st.error(str(exc))
            return
        _, error = _save(book.record_close, tid, record, pd.Timestamp.now(tz="UTC"))
        st.error(error) if error else _done(f"Trade {tid} closed.")


def _correct(book: j.Journal, trades: pd.DataFrame, clock, instrument) -> None:
    st.caption("A correction is saved as a new version with your reason. The earlier version stays in the history.")
    labels = {f"Trade {t['trade_id']}": t for _, t in trades.iterrows()}
    t = labels[st.selectbox("Trade to correct", list(labels), key="fix_trade")]
    part = st.radio("Part", ["Opening", "Closing"], horizontal=True, key="fix_part",
                    disabled=pd.isna(t["exit_price"]))
    k = f"fix_{t['trade_id']}"
    if part == "Opening" or pd.isna(t["exit_price"]):
        opened = _when("Opened", f"{k}_opened", clock, pd.Timestamp(t["opened_at"]))
        c1, c2, c3, c4 = st.columns(4)
        price = c1.number_input("Open price", min_value=0.0, step=0.01, format="%.2f", value=float(t["entry_price"]),
                                key=f"{k}_price")
        lots = c2.number_input("Volume", min_value=0.0, step=0.01, format="%.2f", value=float(t["lots"]), key=f"{k}_lots")
        stop = c3.number_input("Stop (0 = none)", min_value=0.0, step=0.01, format="%.2f",
                               value=float(t["stop"]) if pd.notna(t["stop"]) else 0.0, key=f"{k}_stop")
        target = c4.number_input("Target (0 = none)", min_value=0.0, step=0.01, format="%.2f",
                                 value=float(t["target"]) if pd.notna(t["target"]) else 0.0, key=f"{k}_target")
        reason = st.text_input("Reason for the correction (required)", key=f"{k}_reason")
        if st.button("Save the correction", key="fix_open_save"):
            try:
                opened_utc = j.server_time_to_utc(pd.Timestamp(opened), clock)
            except j.JournalError as exc:
                st.error(str(exc))
                return
            record = j.OpenRecord(direction=t["direction"], opened_at=opened_utc, entry_price=price, lots=lots,
                                  stop=_optional(stop), target=_optional(target),
                                  preparation_id=None if pd.isna(t["preparation_id"]) else int(t["preparation_id"]),
                                  strategy=None if pd.isna(t["strategy"]) else t["strategy"],
                                  mt5_position=t["mt5_position"] or "", note=t["note"] or "")
            _, error = _save(book.record_open, record, instrument, pd.Timestamp.now(tz="UTC"),
                             trade_id=int(t["trade_id"]), reason=reason)
            st.error(error) if error else _done(f"Trade {t['trade_id']} corrected.")
    else:
        record, closed = _close_fields(f"{k}_closed", clock, default=t.to_dict())
        reason = st.text_input("Reason for the correction (required)", key=f"{k}_creason")
        if st.button("Save the correction", key="fix_close_save"):
            try:
                record.closed_at = j.server_time_to_utc(pd.Timestamp(closed), clock)
            except j.JournalError as exc:
                st.error(str(exc))
                return
            _, error = _save(book.record_close, int(t["trade_id"]), record, pd.Timestamp.now(tz="UTC"), reason=reason)
            st.error(error) if error else _done(f"Trade {t['trade_id']} corrected.")


def _table(book: j.Journal, trades: pd.DataFrame, tickets: pd.DataFrame, opportunities: pd.DataFrame, clock,
           instrument) -> None:
    st.subheader("My trades")
    if trades.empty:
        theme.empty_state("No trades recorded yet", "Record a trade above after you open it in MT5.")
        return
    by_ticket = {int(t["preparation_id"]): t.to_dict() for _, t in tickets.iterrows()} if not tickets.empty else {}
    by_setup = ({(o["strategy"], o["setup_id"]): o.to_dict() for _, o in opportunities.iterrows()}
                if not opportunities.empty else {})
    rows, reviews = [], {}
    for _, t in trades.iterrows():
        ticket = by_ticket.get(int(t["preparation_id"])) if pd.notna(t["preparation_id"]) else None
        opp = by_setup.get((ticket["strategy"], ticket["setup_id"])) if ticket else None
        r = j.review(t.to_dict(), instrument, ticket, opp)
        reviews[int(t["trade_id"])] = r
        rows.append({
            "Trade": int(t["trade_id"]),
            "Strategy": t["strategy"] if pd.notna(t["strategy"]) else "none",
            "Side": "BUY" if t["direction"] == "long" else "SELL",
            "Opened (MT5)": _server(t["opened_at"], clock),
            "Open": round(float(t["entry_price"]), 2),
            "Lots": float(t["lots"]),
            "Stop": t["stop"], "Target": t["target"],
            "Closed (MT5)": _server(t["closed_at"], clock),
            "Close": t["exit_price"],
            "Net (USD)": round(r["net"], 2) if r.get("net") is not None else None,
            "R": round(r["r_multiple"], 2) if r.get("r_multiple") is not None else None,
            "Checks": len(r["notes"]),
            "Corrections": int(t["corrections"]),
        })
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
    st.caption("Net = MT5 profit + commission + swap. R = net result ÷ money at risk to the stop. Checks counts the "
               "differences from the plan listed below. Totals across trades come in the next stage.")
    opens, closes = book.history()
    for tid, r in reviews.items():
        with st.expander(f"Trade {tid}: plan against what happened"):
            facts = []
            if r.get("fill_vs_ticket") is not None:
                facts.append(("Fill against the ticket", f"{r['fill_vs_ticket']:+.2f} per ounce "
                              f"({'worse' if r['fill_vs_ticket'] > 0 else 'better or equal'}), "
                              f"{theme.money(r['fill_vs_ticket_money'])}"))
            if r.get("risk_money") is not None:
                pct = (f", {r['risk_percent_of_balance']:.2f}% of the ticket's balance"
                       if r.get("risk_percent_of_balance") is not None else "")
                facts.append(("Money at risk to the stop", f"{theme.money(r['risk_money'])}{pct}"))
            if r.get("profit_from_prices") is not None:
                facts.append(("Profit from the typed prices", theme.money(r["profit_from_prices"])))
            if r.get("opened_in_window") is not None:
                facts.append(("Opened in the tested window", "yes" if r["opened_in_window"] else "no"))
            if facts:
                theme.rows([(theme.esc(a), theme.esc(b)) for a, b in facts])
            for n in r["notes"]:
                st.markdown(f"- {theme.esc(n)}")
            history = pd.concat([opens[opens["trade_id"] == tid].assign(part="opening"),
                                 closes[closes["trade_id"] == tid].assign(part="closing")])
            if len(history) > 1 + (0 if pd.isna(trades.set_index("trade_id").loc[tid, "exit_price"]) else 1):
                st.markdown("**Every version**")
                st.dataframe(history[["part", "version", "recorded_at", "correction_reason"]], hide_index=True,
                             width="stretch")


def page_journal(paths: da.Paths) -> None:
    theme.page_header("My trades", "Record the trades you actually took in MT5 and see how each compares with its "
                                   "plan. MarketLab reads nothing from your broker and places no order.")
    try:
        instrument, _, _ = scanner.trading_models(paths)
        clock = parse_server_timezone(load_config(paths.config_dir).sessions.broker_server_timezone)
    except Exception as exc:
        st.error(f"The XAUUSD contract or the broker clock setting is incomplete: {exc}")
        return
    live_file = paths.live_dir / op.LOG_FILE
    book = j.Journal(live_file)
    tickets = prep.PreparationLog(live_file).entries()
    opportunities = op.OpportunityLog(live_file).entries()
    trades = book.trades()
    linked = set(trades["preparation_id"].dropna().astype(int)) if not trades.empty else set()
    flash = st.session_state.pop("journal_flash", None)
    if flash:
        st.success(flash)
    st.caption(f"Type times exactly as MT5 shows them (server clock {clock.spec}); they are stored in UTC.")

    if not actions.actions_enabled():
        st.info("Recording is switched off on this copy of MarketLab (MARKETLAB_UI_ACTIONS=off).")
    else:
        with st.expander("Record a trade you opened", expanded=trades.empty):
            _record_open(book, tickets, linked, clock, instrument)
        with st.expander("Record how a trade closed"):
            _record_close(book, trades, clock)
        if not trades.empty:
            with st.expander("Correct a record"):
                _correct(book, trades, clock, instrument)
    _table(book, book.trades(), tickets, opportunities, clock, instrument)
