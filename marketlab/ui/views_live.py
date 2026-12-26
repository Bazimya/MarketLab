"""Live market page: is the MT5 feed live, what are the latest prices, and do they match the research data?

Presentation only. Storage, freshness and the agreement check live in marketlab/live/feed.py; the feed key
in marketlab/live/key.py. This page never trades and never contacts the broker.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from marketlab.config import PROJECT_ROOT, load_config
from marketlab.live import analysis as an
from marketlab.live import intelligence as it
from marketlab.live import key as feed_key
from marketlab.live.feed import FRESH_SECONDS, LiveStore, agreement, feed_status
from marketlab.research.datasets import load_research_dataset
from marketlab.ui import actions
from marketlab.ui import common as c
from marketlab.ui import data_access as da
from marketlab.ui import theme

SCRIPT = PROJECT_ROOT / "deploy" / "mt5" / "MarketLabFeed.mq5"
FEED_SITE = "https://marketlab.kigalicoffeelab.online"
STATE_BADGE = {"LIVE": "PASS", "STALE": "INCONCLUSIVE", "NO FEED": "INVALID", "MARKET CLOSED": "neutral",
               "NO PRICES": "INCONCLUSIVE"}
STATE_ICON = {"LIVE": "●", "STALE": "!", "NO FEED": "○", "MARKET CLOSED": "■", "NO PRICES": "!"}
HISTORY_DAYS = 420          # enough completed days for ATR(14) plus the 250-day volatility comparison
LONDON = "Europe/London"


def _store(paths: da.Paths) -> LiveStore | None:
    """The live database, or None before the first delivery (the page never creates it)."""
    path = Path(paths.live_dir) / "live.sqlite"
    return LiveStore(path) if path.exists() else None


def _when(ts: pd.Timestamp | None) -> str:
    if ts is None:
        return "—"
    return f"{ts.strftime('%d %b %H:%M:%S')} UTC ({ts.tz_convert(LONDON).strftime('%H:%M')} London)"


@st.cache_data(show_spinner=False, max_entries=4)
def _research_bars(dataset_id: str, data_root: str) -> pd.DataFrame:
    return load_research_dataset(dataset_id, Path(data_root)).bars[["time_utc", "open", "high", "low", "close"]]


def _banner(state: str, message: str, kind: str = "Live feed") -> None:
    bg, fg = theme.STATUS[STATE_BADGE[state]]
    st.markdown(f"<div class='ml-verdict' style='background:{bg};color:{fg};border-color:{fg}22'>"
                f"<b>{STATE_ICON[state]} {theme.esc(kind)}: {theme.esc(state)}</b><p>{theme.esc(message)}</p></div>",
                unsafe_allow_html=True)


def latest_dataset(paths: da.Paths) -> pd.Series | None:
    table = da.list_datasets(paths)
    base = table[(table["kind"] == "base") & (table["timeframe"] == "M15") & table["has_file"]]
    return None if base.empty else base.sort_values("processed_at").iloc[-1]


@st.cache_data(show_spinner=False, max_entries=4)
def _market_hours(dataset_id: str, data_root: str) -> it.MarketHours:
    return it.market_hours(_research_bars(dataset_id, data_root))


def market_hours(paths: da.Paths) -> it.MarketHours:
    """When the market is normally open, learned from the latest imported M15 history (none: no claim made)."""
    row = latest_dataset(paths)
    if row is None:
        return it.market_hours(pd.DataFrame(columns=an.PRICE_COLUMNS))
    return _market_hours(row["dataset_id"], str(paths.data_root))


def market_banner(status: it.MarketStatus) -> None:
    _banner(status.state, f"{status.headline}. {status.detail}", kind="Market")


def combined_history(paths: da.Paths) -> tuple[pd.Series, an.Combined, LiveStore | None] | None:
    """The latest imported M15 history (last HISTORY_DAYS) continued by live bars; None without an import."""
    row = latest_dataset(paths)
    if row is None:
        return None
    research = _research_bars(row["dataset_id"], str(paths.data_root))
    research = research[research["time_utc"] >= research["time_utc"].max() - pd.Timedelta(days=HISTORY_DAYS)]
    store = _store(paths)
    live = store.bars(since=research["time_utc"].min()) if store is not None else pd.DataFrame(columns=an.PRICE_COLUMNS)
    return row, an.combine_bars(research, live), store


def _status_panel(paths: da.Paths, tick: float) -> None:
    store = _store(paths)
    market_banner(it.current_status(store, market_hours(paths)))
    if store is None:
        theme.note("Follow “Connect MT5” below to start the feed.")
        return
    status = feed_status(store)
    spread = (status.ask - status.bid) if status.bid is not None and status.ask is not None else None
    theme.kpi_row([
        ("Bid", theme.num(status.bid, 2) if status.bid is not None else "—", "Price you could sell at"),
        ("Ask", theme.num(status.ask, 2) if status.ask is not None else "—", "Price you could buy at"),
        ("Spread", f"{theme.num(spread, 2)} ({round(spread / tick)} points)" if spread is not None else "—",
         "Ask minus bid, the cost of crossing"),
        ("Last completed bar", status.last_bar.strftime("%H:%M UTC") if status.last_bar is not None else "—",
         "Start time of the newest finished 15-minute bar"),
    ])
    theme.rows([("Feed", theme.esc(f"{status.state}: {status.message}")),
                ("Last update received", theme.esc(_when(status.last_received))),
                ("Broker's quote time", theme.esc(_when(status.quote_time))),
                ("Symbol in MT5", theme.esc(status.broker_symbol or "—")),
                ("Counts as live for", f"{FRESH_SECONDS} seconds after each update")])
    _terminals(store)


SCRIPT_VERSION = "1.10"


def _version(text: str | None) -> tuple[int, ...]:
    try:
        return tuple(int(x) for x in (text or "0").split("."))
    except ValueError:
        return (0,)


def _terminals(store: LiveStore) -> None:
    now = pd.Timestamp.now(tz="UTC")
    sent = store.sources(now - pd.Timedelta(days=7))
    if sent.empty:
        return
    rows = []
    for _, r in sent.iterrows():
        age = (now - r["last"]).total_seconds()
        state = "sending" if age <= FRESH_SECONDS else f"last sent {_when(r['last'])}"
        rows.append((theme.esc(r["source"] or "unnamed (script before 1.10)"),
                     theme.esc(f"{state}; script {r['script_version'] or '?'}")))
    st.markdown("**MT5 terminals sending to MarketLab (last 7 days)**")
    theme.rows(rows)
    if any(_version(v) < _version(SCRIPT_VERSION) for v in sent["script_version"]):
        theme.note(f"A terminal runs a script older than {SCRIPT_VERSION}: download the new script below and "
                   "replace it in MT5 to get the economic calendar and the terminal's name.")


def _chart(store: LiveStore) -> None:
    bars = store.bars(since=pd.Timestamp.now(tz="UTC") - pd.Timedelta(days=3))
    if bars.empty:
        return
    fig = go.Figure(go.Candlestick(
        x=bars["time_utc"], open=bars["open"], high=bars["high"], low=bars["low"], close=bars["close"],
        increasing={"line": {"color": theme.SERIES[2], "width": 1}, "fillcolor": theme.SERIES[2]},
        decreasing={"line": {"color": theme.LOSS, "width": 1}, "fillcolor": theme.LOSS}, name="XAUUSD M15"))
    fig.update_layout(xaxis_rangeslider_visible=False)
    st.markdown("**Last 3 days, 15-minute bars (UTC)**")
    st.plotly_chart(theme.style_figure(fig, 340, "Price (USD)"), width="stretch", key="live_chart")


def _agreement(paths: da.Paths, store: LiveStore) -> None:
    st.subheader("Does the live feed match your research data?")
    datasets = da.list_datasets(paths)
    base = datasets[(datasets["kind"] == "base") & (datasets["timeframe"] == "M15") & datasets["has_file"]]
    if base.empty:
        theme.note("No imported M15 dataset to compare with.")
        return
    row = base.sort_values("processed_at").iloc[-1]          # the latest import
    research = _research_bars(row["dataset_id"], str(paths.data_root))
    live = store.bars(since=research["time_utc"].min())
    result = agreement(live, research)
    if result["overlap"] == 0:
        theme.note(f"No live bar overlaps {c.dataset_label(row, paths)} yet. When the MT5 script starts it sends about "
                   "two weeks of bars; those that overlap the imported history are compared here.")
        return
    verdict = result["verdict"]
    share = f" ({result['share']:.1%})" if result["share"] is not None else ""
    largest = f"{result['max_difference']:.2f}" if result["max_difference"] is not None else "-"
    reasons = [f"{result['agree']} of {result['compared']} shared bars{share} match {row['dataset_id']} to within "
               f"half a tick; the largest difference is {largest} USD. Shared period: "
               f"{result['first']:%d %b %H:%M} to {result['last']:%d %b %H:%M} UTC."]
    unfinished = result["unfinished_last"]
    if unfinished is not None:
        reasons.append(f"Set apart, not counted: the research file's last bar ({unfinished['time_utc']:%d %b %H:%M} "
                       f"UTC) was still forming when the file was exported from MT5. It has the same open and a "
                       f"narrower range, and closes at {unfinished['close_data']:.2f} where the finished bar closed at "
                       f"{unfinished['close_live']:.2f}. The research data holds that one unfinished bar.")
    if verdict == "FAIL":
        reasons.append("Differences mean the live feed, or its clock conversion, is not the data the strategies were "
                       "tested on. Check the broker timezone setting and the symbol before relying on live data.")
    theme.verdict_banner(verdict, reasons, kind="Agreement check")
    if verdict == "FAIL" and result.get("examples"):
        st.dataframe(pd.DataFrame(result["examples"]), hide_index=True, width="stretch")
    conflicts = store.conflicts()
    if conflicts:
        theme.note(f"{len(conflicts)} bar(s) arrived again with different prices. The first copy was kept and each "
                   "difference is recorded.")


def _connect(paths: da.Paths, open_: bool) -> None:
    with st.expander("Connect MT5 (on your Mac)", expanded=open_):
        st.markdown(
            f"1. **Get a feed key** below and copy it. It lets the script deliver prices to MarketLab; it is not a "
            "broker password and can't trade.\n"
            f"2. In MT5: **Tools → Options → Expert Advisors**, tick **Allow WebRequest for listed URL** and add "
            f"`{FEED_SITE}`.\n"
            "3. **Download the script** below. In MT5 open **File → Open Data Folder**, put it in **MQL5/Experts**, "
            "then in MetaEditor (F4) open it and press **Compile**.\n"
            "4. Open an **XAUUSD.m** chart, drag **MarketLabFeed** from Navigator → Expert Advisors onto it, paste the "
            "key into **FeedKey**, press OK. The **Experts** tab shows “delivered … bars”.\n"
            "5. This page then turns **LIVE**. It stays live only while your Mac is awake and MT5 is open.")
        if SCRIPT.exists():
            st.download_button("Download MarketLabFeed.mq5", SCRIPT.read_bytes(), file_name="MarketLabFeed.mq5",
                               mime="text/plain", key="live_download")
        st.caption("The script only reads prices. It contains no trading functions and sends no account details.")
        if not actions.actions_enabled():
            return
        info = feed_key.key_info(paths.live_dir)
        if info:
            st.markdown(f"A feed key exists (created {theme.esc(info['created_at'][:16].replace('T', ' '))} UTC). "
                        "It can't be shown again. If you lost it, create a new one: the old one stops working "
                        "immediately.")
        if st.button("Create a new feed key" if info else "Create a feed key", key="live_new_key"):
            key = feed_key.create_key(paths.live_dir)
            st.success("Copy this key now into the script's FeedKey setting. It is shown only once.")
            st.code(key, language=None)


def _workflow(paths: da.Paths) -> None:
    """The three separate steps from prices to a trade, each on its own page (PRODUCT_VISION.md section 11)."""
    from marketlab.ui.views_home import _opportunities_now

    now = pd.Timestamp.now(tz="UTC")
    waiting = _opportunities_now(paths.live_dir / "live.sqlite", now)
    steps = [
        ("1 · Market prices", "This page: is MT5 sending, is the market open, do live bars match the research "
                              "data.", None),
        ("2 · Market analysis", "Condition (trending, ranging, volatile), timeframes, key levels and the economic "
                                "calendar. A description, not a signal.", "Market analysis"),
        ("3 · Trade proposals", f"{len(waiting)} opportunity(ies) in their 15-minute entry window now. Each can be "
                                "prepared, checked against your limits, and approved or rejected.",
         "Trade opportunities"),
    ]
    columns = st.columns(3)
    for i, (column, (title, text, page)) in enumerate(zip(columns, steps)):
        with column.container(border=True):
            st.markdown(f"**{theme.esc(title)}**")
            st.caption(text)
            if page:
                c.go_button(f"Open {page}", page, f"live_step_{i}")


def page_live(paths: da.Paths) -> None:
    theme.page_header("Live market", "XAUUSD prices from your own MT5 terminal (JustMarkets), checked and stored "
                                     "on the server. Live data shows its age and is never used once it goes stale. "
                                     "Nothing here trades.")
    try:
        tick = float(load_config(paths.config_dir).instruments.instruments["XAUUSD"].tick_size)
    except Exception as exc:
        c.show_error(exc, paths)
        return

    @st.fragment(run_every=10)
    def live_status() -> None:
        _status_panel(paths, tick)

    live_status()
    _workflow(paths)
    store = _store(paths)
    if store is not None:
        _chart(store)
        _agreement(paths, store)
    _connect(paths, open_=store is None)
    theme.note("Live prices are for monitoring. MarketLab does not place orders and does not connect to your broker.")
