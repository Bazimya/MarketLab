"""Risk management page: the account limits, how much of each is in use now, and how every figure is worked out.

Presentation only. The limits are checked by marketlab/risk/limits.py with figures from the trade journal
(marketlab/live/approvals.py); the settings are in config/research.yaml under `account`. The same check runs before
any trade can be approved on Trade opportunities.
"""

from __future__ import annotations

import pandas as pd
import streamlit as st

from marketlab.config import load_config
from marketlab.live import approvals as ap
from marketlab.live import journal as j
from marketlab.live import opportunities as op
from marketlab.live import preparation as prep
from marketlab.live import scanner
from marketlab.ui import common as c
from marketlab.ui import data_access as da
from marketlab.ui import theme


def _limits_table(account, limits) -> None:
    def pct(v):
        return f"{v:g}% of the balance" if v is not None else "not set"

    st.dataframe(pd.DataFrame([
        {"Limit": "Risk per trade", "Setting": pct(account.risk_per_trade_percent),
         "What it means": "The most one trade may lose at its stop. The lot size is worked out from it."},
        {"Limit": "Daily loss limit", "Setting": pct(limits.daily_loss_limit_percent),
         "What it means": "Today's closed losses + every open stop + the new trade's stop may not lose more than "
                          "this. A profit earlier in the day gives no extra room."},
        {"Limit": "Open risk", "Setting": pct(limits.max_open_risk_percent),
         "What it means": "All open trades hitting their stops at once may not lose more than this."},
        {"Limit": "Open trades", "Setting": str(limits.max_open_positions or "not set"),
         "What it means": "Trades open at the same time."},
        {"Limit": "Exposure", "Setting": f"{limits.max_exposure_multiple:g} × the balance"
         if limits.max_exposure_multiple is not None else "not set",
         "What it means": "The value of all open positions (price × 100 oz × lots). It stops a very tight stop from "
                          "producing a huge position: a gap through the stop then costs far more than planned."},
    ]), hide_index=True, width="stretch")


def page_risk(paths: da.Paths) -> None:
    theme.page_header("Risk management", "Your account limits, how much of each is in use right now, and how every "
                                         "number is worked out. The same check runs before any trade can be "
                                         "approved.")
    try:
        config = load_config(paths.config_dir)
        instrument, costs, max_risk = scanner.trading_models(paths)
        limits, clock = scanner.account_limits(paths)
    except Exception as exc:
        c.show_error(exc, paths)
        return
    st.subheader("Your limits")
    _limits_table(config.research.account, limits)
    st.caption("Change them in config/research.yaml under `account` (then redeploy). Never raise a limit to win back a "
               "loss.")

    live = paths.live_dir / op.LOG_FILE
    trades = j.Journal(live).trades() if live.exists() else pd.DataFrame()
    last = prep.PreparationLog(live).last_balance() if live.exists() else None
    balance = st.number_input("Account balance (USD), as MT5 shows it", min_value=0.0, step=100.0,
                              value=last or float(config.research.account.starting_balance or 0.0), key="risk_balance",
                              help="The limits are percentages of it. It starts at the balance on your last ticket.")
    now = pd.Timestamp.now(tz="UTC")
    budget = balance * max_risk / 100
    a = ap.account_check(trades, now, clock, balance, budget, limits, instrument, costs)

    st.subheader("In use now")
    room = theme.money(a.room_today) if a.room_today is not None else "—"
    current = a.exposure / balance if balance > 0 else None
    theme.kpi_row([
        ("Open trades", f"{a.open_positions} of {a.max_positions if a.max_positions is not None else '—'}",
         "recorded in My trades, not closed"),
        ("Open risk", theme.money(a.open_risk), f"limit {theme.money(a.open_risk_limit)}"
         if a.open_risk_limit is not None else "limit not set"),
        ("Exposure", f"{current:.1f}×" if current is not None else "—", f"{theme.money(a.exposure)} open"),
        ("Lost today", theme.money(-a.loss_today) if a.loss_today else theme.money(0), "closed trades, broker's day"),
        ("Room left today", room, "before the daily limit"),
    ])
    if a.ok:
        theme.verdict_banner("PASS", [f"A new trade risking {max_risk:g}% ({theme.money(budget)}) fits the limits "
                                      "checked here. Its exposure is checked on its own ticket."],
                             kind="A new trade")
    else:
        theme.verdict_banner("FAIL", a.refusals + ["No new trade can be approved until this changes."],
                             kind="A new trade")

    st.subheader("Open trades")
    positions = {p.trade_id: p for p in ap.open_positions(trades, instrument, costs)}
    if not positions:
        theme.note("No open trades are recorded. Record every trade you open in MT5 on My trades: the limits only know "
                   "recorded trades.")
    else:
        rows = trades[trades["trade_id"].isin(list(positions))]
        st.dataframe(pd.DataFrame({
            "Trade": rows["trade_id"], "Side": rows["direction"].map({"long": "BUY", "short": "SELL"}),
            "Lots": rows["lots"], "Entry": rows["entry_price"].round(2), "Stop": rows["stop"].round(2),
            "Loss if the stop is hit (USD)": [None if positions[t].risk is None else round(positions[t].risk, 2)
                                              for t in rows["trade_id"]],
            "Position value (USD)": [round(positions[t].value, 2) for t in rows["trade_id"]],
        }), hide_index=True, width="stretch")
    c.go_button("Record or close a trade (My trades)", "My trades", "risk_journal")

    with st.expander("How each number is worked out"):
        slip = costs.slippage_price()
        st.markdown(f"""
- **Lot size** = (balance × risk %) ÷ (loss per lot at the stop), rounded **down** to 0.01 lots. Below 0.01 lots the
  trade is refused, never rounded up. On XAUUSD.m a 0.01 move is worth 1.00 USD per lot.
- **Loss if the stop is hit** = (distance from the entry to the stop + {slip:.2f} slippage) × 100 USD per 1.00 per lot
  × lots, plus commission. So a 1% trade puts slightly more than 1% at risk.
- **Open risk** = the loss if the stop is hit, added up over every open trade. A stop already moved past the entry
  counts as no risk (never as a gain).
- **Position value** = price × 100 oz × lots (the entry price for open trades). **Exposure** = all of them ÷ the
  balance.
- **Lost today** = the net result (profit + commission + swap, as MT5 shows them) of trades closed on the broker's
  day, if it is a loss. **Room left today** = daily limit − lost today − open risk.
- **Planned risk is not the realised loss:** a fill, a gap or slippage can make a real loss bigger than planned.
  Trading results compares each trade's plan with what MT5 shows.
""")
    theme.note("MarketLab places no orders. These limits decide only whether MarketLab lets you approve a ticket.")
