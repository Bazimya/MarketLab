# MLH-1 v0.1 — Strategy Rules (APPROVED 2026-12-22)

> **Status: APPROVED by the owner on 2026-12-22, as written** (`docs/DECISIONS.md`, "MLH-1 v0.1 rules
> approved"). Implemented in `marketlab/strategies/mlh1.py`. This document is frozen: a test pins its
> hash, so any change must create MLH-1 v0.2 with a decision record. Implementation details the rules
> left open are recorded in `docs/DECISIONS.md`.
>
> **Identity:** MLH-1 = "MarketLab Hypothesis 1", version 0.1. This is a **new research hypothesis**.
> It is **not** Blackswan's EDGE Strategy v2.1, it is not a reconstruction of EDGE's rules (they are
> unknown, see `docs/STRATEGY_DISCOVERY.md`), and it must never be presented as either.
>
> **Who wrote it:** Claude drafted it at the owner's request ("you draft a candidate", day trading),
> 2026-12-22. It is **not** the owner's own trading method.
>
> **Inspiration (public material):** the general opening-range breakout idea, long described in
> trading literature (for example Toby Crabel, *Day Trading with Short Term Price Patterns and
> Opening Range Breakout*, 1990). Only the general concept is borrowed. Every number below is a
> starting choice by Claude, **not** taken from that book or proven for gold.

---

## 1. The hypothesis in one paragraph

London's opening hour often sets the day's first meaningful high and low in gold. **Hypothesis:** when
XAUUSD later closes outside that first-hour range during the London morning, price continues in the
breakout direction often enough, and far enough, to beat the losses **after spread, commission,
slippage and swap**. If the evidence says it doesn't, that is a valid and useful result.

## 2. Why this candidate

- **Fully mechanical.** Every rule is a number or a time, so nothing subjective has to be guessed.
- **Easy to test for look-ahead.** The range is complete at a known moment, and nothing after the
  signal bar is used.
- **Fits day trading.** Positions are flat before the daily rollover, so swap normally doesn't apply.
- **Few parameters.** Fewer settings mean less room to fit noise.

## 3. Rules

Times are **Europe/London clock time**, which handles daylight saving automatically (IANA zone).
MarketLab converts them to UTC internally. Bars are stamped with their **open** time, as MT5 does.

| # | Rule | Default value | Source | Look-ahead safeguard |
|---|---|---|---|---|
| R1 | **Data:** M15 bars of XAUUSD (bid prices), validated by the M2 pipeline. | M15 | Claude's choice | — |
| R2 | **Opening range:** the highest high and lowest low of the M15 bars that **open** from 08:00 up to, but not including, 09:00 London (normally 4 bars). | 08:00, 60 min | Concept: ORB; times: Claude | The range is known only when the 08:45 bar **closes** (09:00). Nothing earlier may use it. |
| R3 | **Complete range only:** if any of those bars is missing or excluded as an error, there is **no trade that day**. Missing bars are never filled in. | — | CLAUDE.md Rule 2 | — |
| R4 | **Minimum range size:** skip the day if range width (high − low) is below `min_range_atr` × ATR(14). ATR(14) uses M15 bars, computed from the 14 bars completed by 09:00. Purpose: tiny ranges put the stop inside normal noise and spread. | 0.5 × ATR(14) | Claude's choice | ATR uses only completed bars up to 09:00. |
| R5 | **Entry window:** a signal can come only from a bar that **opens** from 09:00 up to, but not including, 12:00 London. | 09:00–12:00 | Claude's choice | — |
| R6 | **Long signal:** the first bar in the window whose **close** is above the range high. | — | Concept: ORB | Uses the signal bar's close, known when it completes. |
| R7 | **Short signal:** the first bar in the window whose **close** is below the range low. | — | Concept: ORB | Same as R6. |
| R8 | **One trade per day:** only the first breakout counts, whichever side comes first. Later breakouts that day are ignored, even if the first trade was stopped out. | 1 | Claude's choice | — |
| R9 | **Entry:** at the **open of the next bar** after the signal bar, at the ask price for longs and the bid price for shorts, plus slippage. This is the backtest engine's existing rule. | next bar open | Engine (M4) | Never enters on the signal bar itself. |
| R10 | **Stop-loss:** the opposite side of the range. A long's stop is the range low; a short's stop is the range high. | — | Concept: ORB | Known at signal time. |
| R11 | **Take-profit:** `reward_risk` × the risk distance, measured from the signal bar's close. For a long: close + 1.5 × (close − stop). | 1.5 | Claude's choice | Known at signal time. |
| R12 | **Time exit:** any position still open at 16:30 London is closed at the **open of the first bar at or after 16:30**, at the market price including spread and slippage. | 16:30 | Claude's choice | Clock time only. |
| R13 | **No other filters** in v0.1: no news filter, no trend filter, no day-of-week filter. | — | Claude's choice | — |
| R14 | **Position size:** decided by the risk module from the configured risk %, never by the strategy. | config | CLAUDE.md §9 | — |

**Parameters** (the values used in sensitivity checks):

| Parameter | Default | Sensitivity range to check |
|---|---|---|
| `range_minutes` | 60 | 30, 90 |
| `min_range_atr` | 0.5 | 0.25, 0.75 |
| `reward_risk` | 1.5 | 1.0, 2.0 |
| `entry_window_end` | 12:00 | 11:00, 13:00 |
| `exit_time` | 16:30 | 15:30, 17:30 |

The sensitivity check moves one parameter at a time, on the development period only (M5). The defaults
above are fixed **before** any test and are not tuned on results.

## 4. Ambiguities and choices to confirm

1. **London open at 08:00 London time.** Gold trades almost 24 hours. 08:00 is the conventional London
   start, but some traders use the 07:00 pre-open. **Confirm or change.**
2. **Signal on close vs on touch.** The draft waits for a bar **close** outside the range. That is
   slower, but it avoids false triggers and can be tested on OHLC bars. A "touch" entry would need
   intrabar order assumptions.
3. **Stop at the far side of the range** can be wide on big ranges. Risk-based sizing keeps the money
   risk constant, so wide stops mean smaller positions, not bigger losses.
4. **M15 timeframe.** Chosen as a compromise between detail and noise. M5 would give more signals but
   more cost drag.
5. **Daylight saving.** The London clock moves. Broker server time may move on a different date, for
   example a broker that follows US DST. MarketLab converts both properly, but the broker timezone must
   be confirmed first (`config/sessions.yaml`).

## 5. What has to be built after approval (M3, plus one engine addition)

- `marketlab/analysis/`: opening range and ATR, each with no-look-ahead tests.
- `marketlab/strategies/mlh1.py`: rules R2–R11, producing `TradeProposal`s with explanations.
- **Engine addition (extends M4):** the engine has no time exit today. R12 needs an optional
  "close at" time on a proposal, filled at that bar's open with full costs. It will come with
  hand-calculated tests, and existing behaviour stays unchanged when it isn't used.
- Tests for every rule:
  - boundary times, including 08:00, 08:59, 09:00, 11:45 and 12:00;
  - DST change days;
  - missing range bars;
  - a range exactly at the ATR threshold;
  - a breakout on the first window bar;
  - both sides broken on the same day;
  - a no-look-ahead test showing that appending future bars never changes past signals.

## 6. What approval does and doesn't mean

Approving this document means: "test this exact idea, honestly". It does **not** mean the idea is
expected to work. The verdict comes only from M5, against acceptance criteria fixed in
`config/research.yaml` **before** the first backtest. Changing any rule after seeing results creates
**MLH-1 v0.2** with its own record. Results from v0.1 are never overwritten.
