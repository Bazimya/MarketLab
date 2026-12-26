"""One opportunity scan from the files on disk: used by the server timer (`python -m marketlab opportunities-scan`)
and by the Trade opportunities page, so both do exactly the same thing.

It gathers the inputs (the latest imported M15 dataset, the live bars, the feed status, the agreement check and each
strategy's research verdict) and hands them to marketlab/live/opportunities.py, which does the deciding.
`marketlab.ui.data_access` is the shared read-only layer over those files; it does not use Streamlit.
"""

from __future__ import annotations

from typing import Optional

import pandas as pd

from marketlab.live import analysis as an
from marketlab.live import opportunities as op
from marketlab.live.feed import LiveStore, agreement, feed_status
from marketlab.research import catalog, insights
from marketlab.research.datasets import load_research_dataset
from marketlab.strategies import APPROVED_STRATEGIES
from marketlab.ui import data_access as da

HISTORY_DAYS = 420        # completed days enough for every strategy's warm-up (the longest is 20 daily bars)


def latest_dataset(paths: da.Paths) -> Optional[pd.Series]:
    table = da.list_datasets(paths)
    base = table[(table["kind"] == "base") & (table["timeframe"] == "M15") & table["has_file"]]
    return None if base.empty else base.sort_values("processed_at").iloc[-1]


def standings(paths: da.Paths) -> dict[str, op.Standing]:
    try:
        groups = catalog.group_experiments(da.list_experiments(paths))
    except Exception:                       # no experiment database yet
        groups = []
    out = {}
    for name, module in APPROVED_STRATEGIES.items():
        label = f"{name} v{module.VERSION}"
        val = insights.latest_validation(groups, label)
        hold = next((g for g in groups if g.kind == catalog.KIND_HOLDOUT and g.strategy == label
                     and g.status == "completed"), None)
        oos = next((g for g in groups if g.kind == catalog.KIND_OUT_OF_SAMPLE and g.strategy == label
                    and g.status == "completed"), None)
        out[name] = op.standing(val.verdict if val else None, hold.verdict if hold else None,
                                oos.verdict if oos else None,
                                str((oos.summary.get("metrics") or {}).get("check") or "") if oos else "")
    return out


def run(paths: da.Paths, now: Optional[pd.Timestamp] = None, record: bool = True) -> Optional[op.Scan]:
    """None when there is no imported dataset or no live data yet."""
    now = now or pd.Timestamp.now(tz="UTC")
    row = latest_dataset(paths)
    live_file = paths.live_dir / op.LOG_FILE
    if row is None or not live_file.exists():
        return None
    research = load_research_dataset(row["dataset_id"], paths.data_root).bars[an.PRICE_COLUMNS]
    store = LiveStore(live_file)
    live = store.bars(since=research["time_utc"].min())
    check = agreement(live, research)
    recent = research[research["time_utc"] >= research["time_utc"].max() - pd.Timedelta(days=HISTORY_DAYS)]
    combined = an.combine_bars(recent, live)
    status = feed_status(store, now=now)
    log = op.OpportunityLog(live_file) if record else None
    return op.scan(combined, APPROVED_STRATEGIES, standings(paths), status.usable, status.message,
                   check["verdict"], now, log)


def trading_models(paths: da.Paths):
    """The configured XAUUSD contract and cost model, and the configured maximum risk per trade (percent)."""
    from marketlab.config import load_config
    from marketlab.instruments.costs import CostModel
    from marketlab.instruments.model import InstrumentModel
    from marketlab.timeutils import parse_server_timezone

    config = load_config(paths.config_dir)
    spec = config.instruments.instruments["XAUUSD"]
    instrument = InstrumentModel.from_spec(spec)
    costs = CostModel(spec, instrument, parse_server_timezone(config.sessions.broker_server_timezone))
    return instrument, costs, float(config.research.account.risk_per_trade_percent)


def account_limits(paths: da.Paths):
    """The configured account limits for live trades, and the broker's server clock (whose day they count)."""
    from marketlab.config import load_config
    from marketlab.risk.limits import Limits
    from marketlab.timeutils import parse_server_timezone

    config = load_config(paths.config_dir)
    a = config.research.account
    return (Limits(a.daily_loss_limit_percent, a.max_open_risk_percent, a.max_open_positions, a.max_exposure_multiple),
            parse_server_timezone(config.sessions.broker_server_timezone))
