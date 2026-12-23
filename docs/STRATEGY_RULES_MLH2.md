# MLH-2 v0.1 — Strategy Rules (APPROVED 2026-12-23)

> **Status: APPROVED by the owner on 2026-12-23, as written** (`docs/DECISIONS.md`, "MLH-2 v0.1 rules
> approved"). Implemented in `marketlab/strategies/mlh2.py`. This document is frozen: a test pins its
> hash, so any change must create MLH-2 v0.2 with a decision record.
>
> **Identity:** MLH-2 = "MarketLab Hypothesis 2", version 0.1. It is a **new research hypothesis**. It is
> not Blackswan's EDGE Strategy v2.1, not a reconstruction of it, and not a modified MLH-1.
>
> **Who wrote it:** Claude drafted it at the owner's request ("design a new strategy MLH-2"), 2026-12-23.
>
> **Inspiration (public material):** the general idea of *time-series momentum*: an asset's recent trend
> tends to persist for a while. Gold is among the markets studied in Moskowitz, Ooi & Pedersen, "Time
> Series Momentum", *Journal of Financial Economics* 104 (2012). Only the general concept is borrowed.
> That paper studies monthly returns, not intraday trading, and every number below is a starting choice
> by Claude, not taken from it or proven for gold.

---

## 1. The hypothesis in one paragraph

**Hypothesis:** on a normal trading day, XAUUSD tends to move during the London and New York session in
the same direction as its recent multi-week trend. If we take one trade a day in the trend's direction
at the London morning and close it in the afternoon, the gains beat the losses **after spread,
commission, slippage and swap**. If the evidence says it doesn't, that is a valid result.

## 2. How it differs from MLH-1

| | MLH-1 (failed) | MLH-2 (this draft) |
|---|---|---|
| What decides direction | a break of the first London hour's range | the multi-week **daily trend**, known before the day starts |
| When it enters | whenever a breakout happens, 09:00–12:00 | always at **08:00 London**, a fixed time |
| Exit | fixed stop, fixed 1.5R target, or 16:30 | fixed stop, or **16:30 London**; no fixed target |

MLH-2 was **not** built by adjusting MLH-1 until it looked better. It uses a different source of
direction (the trend of completed days) and does not reuse MLH-1's breakout signal or its trade results.

## 3. Rules

Times are **Europe/London clock time** unless a rule says otherwise. MarketLab converts them to UTC with
IANA zones, so daylight saving is handled. Bars are M15 and stamped with their open time, as MT5 does.

### 3.1 Daily bars (built from the M15 bars)
- A **trading day** ends at **17:00 America/New_York**, which is the usual end of the gold trading day.
- A day's daily bar has the first M15 open, the highest high, the lowest low and the last M15 close of
  that trading day.
- **Only completed days are used.** A day counts once its 17:00 New York end is before the signal time.

### 3.2 Trend
- **Trend average:** the simple average of the last **20** completed daily closes.
- **Long trend:** the last completed daily close is **above** the trend average.
- **Short trend:** the last completed daily close is **below** the trend average.
- If they are exactly equal, there is no trade that day.

### 3.3 Daily volatility
- **Daily ATR(14):** the simple average of the true ranges of the last **14** completed days. The true
  range is the largest of: high − low, |high − previous close|, |low − previous close|.

### 3.4 Entry
- On each weekday, the signal is taken at **08:00 London**, from the close of the **07:45** M15 bar.
- Direction is the trend from 3.2.
- The backtest engine enters at the **open of the next bar** (08:00), with spread and slippage applied.
- **One trade per day at most.** Positions never overlap.

### 3.5 Stop loss
- Long: signal close − **1.0 × daily ATR(14)**.
- Short: signal close + **1.0 × daily ATR(14)**.

### 3.6 Exit
- **No fixed profit target.**
- A trade still open is closed at the **open of the first bar at or after 16:30 London** (time exit).
- So positions are flat every evening, and swap never applies, even on a non-Islamic account.

### 3.7 Days skipped (recorded with the reason)
- Fewer than **21** completed days available (needed for the trend average plus one prior close for ATR).
- No **07:45** M15 bar on that date (missing data, holiday or market closed).
- Trend average equals the last close (no direction).
- The 16:30 London exit is not after the signal (it can't happen with these times, but it's checked).

## 4. Parameters and the sensitivity check

The values below are fixed before any test. The sensitivity check moves one at a time to these
neighbours, chosen now, to see whether results hold up. The neighbours are **not** used to pick the
best-looking setting.

| Parameter | Value | Neighbours tested |
|---|---|---|
| trend_days | 20 | 10, 50 |
| atr_days | 14 | (not varied) |
| stop_atr | 1.0 | 0.5, 1.5 |
| entry_time | 08:00 | 07:00, 09:00 |
| exit_time | 16:30 | 15:30, 20:00 |

## 5. No look-ahead (what the tests will prove)

- The trend and ATR at a signal use only days that ended **before** the signal time.
- Changing any bar after the signal bar never changes that day's signal, direction or stop.
- A day that has not ended at 17:00 New York is never treated as complete.
- The daily bars are built from M15 bars only, with no future bar.

## 6. Honest notes before testing

- **The data is not fresh.** The development and validation periods were already used to test MLH-1.
  MLH-2's rules were written from a general idea, not from MLH-1's trades, but every extra idea tested on
  the same data raises the chance of a lucky PASS. This is **hypothesis 2 of 2** tested on this dataset;
  the count will be kept.
- **The untouched final holdout (2026-02-17 to 2026-12-22) is the real test.** It may only be opened once,
  and only after a validation PASS.
- **Gold mostly rose from 2022 to 2026.** A trend rule will often be long, so results partly measure that
  one market phase. The report shows long and short trades separately.
- **The trade count is about one per weekday.** That should give roughly 200 trades in the validation
  period, enough for the 100-trade minimum.
