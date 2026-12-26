"""What a recorded result means, in plain English (PRODUCT_VISION.md section 11: "explain what the results mean").

`explain_run()` turns one run's stored metrics (marketlab/backtest/metrics.py), the fixed acceptance criteria
(config/research.yaml) and, when the run has one, the 95% bootstrap range for expectancy into short sentences, each
with a tone:
    good     meets the fixed rule, or is favourable on its own terms
    bad      fails the fixed rule, or is unfavourable
    caution  limits how much the number can be trusted (small sample, a range that crosses zero, ambiguous bars)
    neutral  a plain description
`explain_verdict()` says what a verdict does and does not mean.

Every number shown is a stored metric. The only arithmetic added here is labelled in the sentence:
    per 100 risked     = expectancy (R) x 100: what an average trade made or lost for each 100 of money at risk
    break-even win rate = average loss / (average win + average loss): winning more often than this makes money
                          with these average sizes
    costs taken         = result before costs - result after costs
Nothing is judged more kindly than the fixed criteria: where a criterion is not set, no pass or fail is claimed.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Optional, Sequence

SMALL_SAMPLE = 30          # used only when the criteria set no minimum: the research's own default minimum


@dataclass(frozen=True)
class Line:
    tone: str
    text: str


def _money(v: float, ccy: str) -> str:
    return f"{'−' if v < 0 else ''}{abs(v):,.2f} {ccy}"


def break_even_win_rate(average_win: Optional[float], average_loss: Optional[float]) -> Optional[float]:
    """Share of winning trades at which the average win and loss cancel out (0..1); None without both."""
    if average_win is None or average_loss is None or average_win <= 0 or average_loss == 0:
        return None
    loss = abs(average_loss)
    return loss / (average_win + loss)


def explain_run(m: dict[str, Any], criteria: Any = None, ci: Optional[Sequence[Optional[float]]] = None,
                ccy: str = "USD") -> list[Line]:
    out: list[Line] = []
    n = int(m.get("trades") or 0)
    if n == 0:
        return [Line("caution", "This run made no trades, so it says nothing about whether the strategy works.")]

    need = getattr(criteria, "min_trades", None)
    if need:
        out.append(Line("good", f"{n} trades: enough to judge, by the fixed rule of at least {need}.") if n >= need
                   else Line("caution", f"Only {n} trades; the fixed rule needs at least {need}. With so few, "
                                        "a good or bad result can easily be luck."))
    elif n < SMALL_SAMPLE:
        out.append(Line("caution", f"Only {n} trades: too few for a reliable conclusion."))

    net = m.get("net_profit")
    if net is not None:
        ret = m.get("return_percent")
        share = f" ({ret:+.1f}% of the starting balance)" if ret is not None else ""
        out.append(Line("good" if net > 0 else "bad",
                        f"After every cost it {'made' if net > 0 else 'lost'} {_money(abs(net), ccy)}{share}."))
    before = m.get("net_profit_before_costs")
    if before is not None and net is not None:
        taken = before - net
        share = m.get("cost_share_of_gross_move")
        extra = f", {share:.0%} of the price movement it traded" if share is not None else ""
        if before > 0 >= net:
            out.append(Line("bad", f"Before costs it would have made {_money(before, ccy)}; costs took "
                                   f"{_money(taken, ccy)}{extra} and turned the gain into a loss."))
        else:
            out.append(Line("neutral", f"Before costs the result was {_money(before, ccy)}; costs took "
                                       f"{_money(taken, ccy)}{extra}."))

    r = m.get("expectancy_r")
    if r is not None:
        need_r = getattr(criteria, "min_expectancy_r", None)
        tone = ("good" if r >= need_r else "bad") if need_r is not None else ("good" if r > 0 else "bad")
        rule = f" (the fixed rule needs at least {need_r:+.2f} R)" if need_r is not None else ""
        out.append(Line(tone, f"An average trade {'made' if r > 0 else 'lost'} {abs(r):.3f} R: about "
                              f"{abs(r) * 100:.1f} for every 100 risked{rule}."))
    if ci is not None and len(ci) == 2 and ci[0] is not None and ci[1] is not None:
        lo, hi = ci
        if lo > 0:
            out.append(Line("good", f"The 95% range for that average, {lo:+.3f} to {hi:+.3f} R, is entirely above "
                                    "zero: unlikely to be luck alone (if trades are independent)."))
        elif hi < 0:
            out.append(Line("bad", f"The 95% range for that average, {lo:+.3f} to {hi:+.3f} R, is entirely below "
                                   "zero: even its best end is a loss."))
        else:
            out.append(Line("caution", f"The 95% range for that average, {lo:+.3f} to {hi:+.3f} R, includes zero: "
                                       "the true average could be a gain or a loss, so the result could be luck."))

    pf = m.get("profit_factor")
    if pf is not None:
        need_pf = getattr(criteria, "min_profit_factor", None)
        tone = ("good" if pf >= need_pf else "bad") if need_pf is not None else ("good" if pf > 1 else "bad")
        rule = f" (the fixed rule needs at least {need_pf:g})" if need_pf is not None else ""
        out.append(Line(tone, f"Profit factor {pf:.2f}: winning trades made {pf:.2f} for every 1 that losing trades "
                              f"lost{rule}."))

    wr, aw, al = m.get("win_rate"), m.get("average_win"), m.get("average_loss")
    be = break_even_win_rate(aw, al)
    if wr is not None and be is not None:
        out.append(Line("good" if wr > be else "bad",
                        f"It won {wr:.0%} of trades. With an average win of {_money(aw, ccy)} and an average loss of "
                        f"{_money(abs(al), ccy)}, it needs to win more than {be:.0%} to make money."))

    dd = m.get("max_drawdown_percent")
    if dd is not None:
        limit = getattr(criteria, "max_drawdown_percent", None)
        tone = ("good" if dd <= limit else "bad") if limit is not None else "neutral"
        rule = f" (the fixed limit is {limit:g}%)" if limit is not None else ""
        out.append(Line(tone, f"The balance fell at most {dd:.1f}% below a previous high{rule}."))

    amb, amb_pct = m.get("ambiguous_trades"), m.get("ambiguous_percent")
    if amb:
        out.append(Line("caution", f"{int(amb)} trade(s) ({amb_pct:.1f}%) reached both the stop and the target inside "
                                   "one bar, so the order is unknown; each was counted as a loss (the cautious "
                                   "choice)."))
    return out


VERDICT_MEANING = {
    "PASS": "PASS: every fixed rule was met on data the strategy was not built on. It is evidence, not a promise: "
            "past results don't guarantee future ones, and a forward test on new prices still matters most.",
    "FAIL": "FAIL: at least one fixed rule was not met. On this evidence the strategy has no reliable edge after "
            "costs. That is a useful result, not a failure of the research.",
    "INCONCLUSIVE": "INCONCLUSIVE: too little evidence either way, usually too few trades. Neither a reason to trade "
                    "nor proof that it doesn't work.",
    "INVALID": "INVALID: the test itself can't be trusted (for example a run failed, or the strategy version was not "
               "approved), so no conclusion is drawn.",
}


def explain_verdict(verdict: Optional[str]) -> str:
    if verdict is None:
        return ("No verdict: a single backtest is a look at the data, not a judgement. Only a full validation "
                "compares a strategy with the fixed rules.")
    return VERDICT_MEANING.get(verdict, f"{verdict}: no explanation is recorded for this verdict.")
