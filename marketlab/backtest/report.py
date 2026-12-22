"""Text and HTML backtest reports (CLAUDE.md Rule 12: data, version, assumptions, costs,
sample size, limitations, uncertainty, results).

The HTML report is a single self-contained file with an inline SVG equity curve, so no
charting library is needed.
"""

from __future__ import annotations

import html
from typing import Any, Optional

import pandas as pd

from marketlab.backtest.engine import BacktestResult
from marketlab.backtest.metrics import DESCRIPTIONS

ASSUMPTIONS = [
    "Bar prices are treated as BID prices; ask = bid + spread of the same bar (unverified for the owner's broker).",
    "Entry is a market order at the open of the first bar starting at or after the signal bar closes.",
    "Position size is computed from the signal bar's close (the last known price), rounded down to the volume step.",
    "Stops are filled at the stop level minus slippage; if a bar opens beyond the stop, at that open (worse).",
    "Take-profits are limit fills exactly at the target; favourable gaps are never credited.",
    "If stop and target are both touched in one bar, the stop is assumed first and the trade is marked ambiguous.",
    "A proposal may carry a time exit: the position is then closed at the open of the first bar at or after that time (market order, slippage applied).",
    "One position at a time; proposals arriving while a position is open are rejected and listed.",
    "Swap is charged per rollover crossed on the broker server clock; the rollover-to-trading-day convention is an assumption.",
]

LIMITATIONS = [
    "Drawdown is measured on the closed-trade balance; losses during open trades can make the real drawdown larger.",
    "Bar data cannot show the order of prices inside a bar; ambiguous trades are resolved conservatively.",
    "Spreads and slippage are modelled, not observed fills; actual execution may differ.",
    "A historical result, positive or negative, is not proof of future performance.",
]


def _fmt(value: Any) -> str:
    if value is None:
        return "n/a"
    if isinstance(value, float):
        return f"{value:,.4f}" if abs(value) < 10 else f"{value:,.2f}"
    return str(value)


def _sample_note(trades: int, min_trades: Optional[int]) -> str:
    if min_trades is None:
        return f"{trades} trades. No minimum sample size is fixed yet in config/research.yaml, so sufficiency can't be judged."
    verdict = "meets" if trades >= min_trades else "does NOT meet"
    return f"{trades} trades; {verdict} the fixed minimum of {min_trades}."


def build_report_data(result: BacktestResult, metrics: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    zero = bool(result.costs.get("zero_cost"))
    rejected_by_reason: dict[str, int] = {}
    for r in result.rejected:
        rejected_by_reason[r["reason"]] = rejected_by_reason.get(r["reason"], 0) + 1
    return {
        "title": "ZERO-COST COMPARISON ONLY - NOT A HEADLINE RESULT" if zero else "Backtest report (costs included)",
        "context": context,
        "costs": result.costs,
        "settings": result.settings.__dict__,
        "bars": {"first": str(result.bars_first), "last": str(result.bars_last), "count": result.bar_count},
        "proposals": {"received": result.proposals_received, "traded": metrics["trades"], "rejected": rejected_by_reason},
        "sample": _sample_note(metrics["trades"], context.get("min_trades")),
        "metrics": metrics,
        "assumptions": ASSUMPTIONS,
        "limitations": LIMITATIONS,
    }


def render_text(data: dict[str, Any]) -> str:
    ctx = data["context"]
    lines = [
        "=" * 78,
        data["title"],
        "=" * 78,
        f"Strategy:  {ctx.get('strategy_name')} v{ctx.get('strategy_version')}",
        f"Dataset:   {ctx.get('dataset_id')}  (sha256 {str(ctx.get('dataset_hash'))[:16]}...)",
        f"Bars:      {data['bars']['count']} from {data['bars']['first']} to {data['bars']['last']}",
        f"Settings:  {data['settings']}",
        f"Costs:     {data['costs']}",
        "",
        f"Sample size: {data['sample']}",
        f"Proposals: {data['proposals']['received']} received, {data['proposals']['traded']} traded, "
        f"rejected by reason: {data['proposals']['rejected'] or 'none'}",
        "",
        "RESULTS (net = after all costs)",
    ]
    for key, description in DESCRIPTIONS.items():
        if key in data["metrics"]:
            lines.append(f"  {key:28} {_fmt(data['metrics'][key]):>16}   {description}")
    for group in ("by_direction", "by_year", "by_month", "by_session"):
        lines.append(f"\n{group}:")
        value = data["metrics"].get(group)
        if isinstance(value, list):
            for row in value:
                lines.append(f"  {row['group']:20} trades {row['trades']:>4}  net {_fmt(row['net_profit']):>12}  win rate {_fmt(row['win_rate'])}")
        else:
            lines.append(f"  {value}")
    lines += ["", "ASSUMPTIONS"] + [f"  - {a}" for a in data["assumptions"]]
    lines += ["", "LIMITATIONS"] + [f"  - {x}" for x in data["limitations"]]
    return "\n".join(lines) + "\n"


def _equity_svg(equity: pd.DataFrame, width: int = 720, height: int = 220) -> str:
    values = equity["balance"].astype(float).tolist()
    if len(values) < 2:
        return "<p>Not enough trades for an equity curve.</p>"
    lo, hi = min(values), max(values)
    span = (hi - lo) or 1.0
    points = " ".join(
        f"{i / (len(values) - 1) * (width - 20) + 10:.1f},{height - 10 - (v - lo) / span * (height - 20):.1f}"
        for i, v in enumerate(values)
    )
    return (f'<svg width="{width}" height="{height}" role="img" aria-label="Closed-trade balance">'
            f'<rect width="100%" height="100%" fill="#fafafa" stroke="#ccc"/>'
            f'<polyline fill="none" stroke="#1f5fa8" stroke-width="2" points="{points}"/>'
            f'<text x="12" y="16" font-size="11">max {hi:,.2f}</text>'
            f'<text x="12" y="{height - 14}" font-size="11">min {lo:,.2f}</text></svg>')


def render_html(data: dict[str, Any], equity: pd.DataFrame) -> str:
    e = html.escape
    rows = "".join(
        f"<tr><td>{e(k)}</td><td style='text-align:right'>{e(_fmt(data['metrics'][k]))}</td><td>{e(d)}</td></tr>"
        for k, d in DESCRIPTIONS.items() if k in data["metrics"]
    )
    ctx = data["context"]
    banner = "background:#b00020;color:white" if data["costs"].get("zero_cost") else "background:#1f5fa8;color:white"
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>MarketLab backtest</title>
<style>body{{font-family:system-ui,sans-serif;max-width:980px;margin:2rem auto;padding:0 1rem}}
table{{border-collapse:collapse;width:100%}}td,th{{border-bottom:1px solid #ddd;padding:4px 6px;font-size:14px;vertical-align:top}}
h1{{padding:.5rem;{banner}}}</style></head><body>
<h1>{e(data['title'])}</h1>
<p><b>Strategy:</b> {e(str(ctx.get('strategy_name')))} v{e(str(ctx.get('strategy_version')))}<br>
<b>Dataset:</b> {e(str(ctx.get('dataset_id')))}<br>
<b>Bars:</b> {data['bars']['count']} from {e(data['bars']['first'])} to {e(data['bars']['last'])}<br>
<b>Sample size:</b> {e(data['sample'])}<br>
<b>Proposals:</b> {data['proposals']['received']} received, {data['proposals']['traded']} traded, rejected: {e(str(data['proposals']['rejected'] or 'none'))}</p>
<h2>Closed-trade balance</h2>{_equity_svg(equity)}
<h2>Results (net = after all costs)</h2><table><tr><th>Metric</th><th>Value</th><th>What it means</th></tr>{rows}</table>
<h2>Costs used</h2><pre>{e(str(data['costs']))}</pre>
<h2>Assumptions</h2><ul>{''.join(f'<li>{e(a)}</li>' for a in data['assumptions'])}</ul>
<h2>Limitations</h2><ul>{''.join(f'<li>{e(x)}</li>' for x in data['limitations'])}</ul>
</body></html>
"""
