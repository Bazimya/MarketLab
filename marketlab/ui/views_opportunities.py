"""Trade opportunities page: what the approved strategies' frozen rules signal right now, from live data only.

Presentation only. The checks, detection and the record are in marketlab/live/opportunities.py, and the scan that
gathers their inputs is marketlab/live/scanner.py (the server timer runs the same scan every minute). No position
size (stage 7), no orders, and no win/loss result for live opportunities (they fall in the reserved holdout).
"""

from __future__ import annotations

import pandas as pd
import streamlit as st

from marketlab.live import opportunities as op
from marketlab.live import scanner
from marketlab.live.feed import LiveStore, feed_status
from marketlab.ui import data_access as da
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


def _card(o: op.Opportunity, s: op.Standing, now: pd.Timestamp, usable: bool, quote: tuple | None) -> None:
    state = o.state(now)
    side = "BUY" if o.direction == "long" else "SELL"
    standing_text, standing_style = _standing_line(s)
    with st.container(border=True):
        st.markdown(f"### {theme.esc(side)} gold · {theme.esc(o.strategy)} v{theme.esc(o.version)} "
                    f"{theme.badge(state, STATE_STYLE[state] if usable else 'neutral')} "
                    f"{theme.badge(standing_text, standing_style)}", unsafe_allow_html=True)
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


def page_opportunities(paths: da.Paths) -> None:
    theme.page_header("Trade opportunities", "What the approved strategies' frozen rules signal right now, found in "
                                             "live MT5 data only. Not advice, and nothing is traded for you.")

    @st.fragment(run_every=30)
    def _live_part() -> None:
        result = scanner.run(paths)
        if result is None:
            theme.empty_state("Nothing to scan yet", "Import an M15 dataset and connect MT5 on the Live market page.")
            return
        standings = scanner.standings(paths)
        if not any(s.supported for s in standings.values()):
            theme.verdict_banner("INCONCLUSIVE", [
                "No approved strategy has passed MarketLab's research. Each signal below is what its frozen rules "
                "would do, shown and recorded for the forward test, not a recommendation to trade.",
                "Strategy standings: " + "; ".join(f"{k} {v.verdict or 'untested'} ({v.source})"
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
        for o in result.opportunities:
            _card(o, standings.get(o.strategy, op.Standing(None, "never tested")), result.now, result.usable, quote)

    _live_part()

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
    }), hide_index=True, width="stretch")
