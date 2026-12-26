"""Activity page: what MarketLab actually did, from its records (marketlab/ui/activity.py). Presentation only."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from marketlab.live import opportunities as op
from marketlab.ui import activity as act
from marketlab.ui import data_access as da
from marketlab.ui import theme

PERIODS = {"Last 24 hours": 1, "Last 7 days": 7, "Last 30 days": 30}


def page_activity(paths: da.Paths) -> None:
    theme.page_header("Activity", "What MarketLab actually did, read from its own records: the live feed, the "
                                  "research engine, opportunities, your decisions and trades, and the holdout log.")
    left, right = st.columns([1, 3])
    period = left.selectbox("Period", list(PERIODS), index=1, key="activity_period")
    areas = right.multiselect("Show", list(act.AREAS), default=list(act.AREAS), key="activity_areas")
    now = pd.Timestamp.now(tz="UTC")
    events = act.activity(paths.db_path, paths.live_dir / op.LOG_FILE, now - pd.Timedelta(days=PERIODS[period]), now)
    counts = events["area"].value_counts() if not events.empty else pd.Series(dtype=int)
    theme.kpi_row([(a, str(int(counts.get(a, 0))), "events") for a in act.AREAS])
    shown = events[events["area"].isin(areas)]
    if shown.empty:
        theme.empty_state("Nothing recorded in this period", "Choose a longer period, or more areas.")
        return
    st.dataframe(pd.DataFrame({"Time (UTC)": shown["time"].dt.strftime("%d %b %H:%M"), "Area": shown["area"],
                               "What happened": shown["event"]}), hide_index=True, width="stretch", height=520)
    st.caption(f"Feed messages are summed per day; a silence of {int(act.FEED_SILENCE.total_seconds() // 60)} minutes "
               "or more is listed on its own. Research jobs and experiments are summed per day; the research engine's "
               "own log lines and every failed job are listed one by one. Nothing here is estimated.")
