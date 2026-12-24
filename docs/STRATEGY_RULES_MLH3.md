# MLH-3 v0.1 — Strategy Rules (APPROVED 2026-12-23)

> **Status: APPROVED by the owner on 2026-12-23, as written** (`docs/DECISIONS.md`, "MLH-3 v0.1 rules
> approved"). Implemented in `marketlab/strategies/mlh3.py`. This document is frozen: a test pins its
> hash, so any change must create MLH-3 v0.2 with a decision record.
>
> **Identity:** MLH-3 = "MarketLab Hypothesis 3", version 0.1. It is a **new research hypothesis**. It is
> not Blackswan's EDGE Strategy v2.1, not a reconstruction of it, and not a modified MLH-1 or MLH-2.
>
> **Who wrote it:** Claude drafted it at the owner's request ("design a new strategy MLH-3"), 2026-12-23.
>
> **Inspiration (public material):** the general "failed breakout" reversal idea. Price pushes past an
> obvious level such as the previous day's high, finds no follow-through and returns. It is known as
> "Turtle Soup" in L. Connors & L. Raschke, *Street Smarts* (1995). Only the general concept is borrowed;
> every number below is a starting choice by Claude, not taken from that book or proven for gold.

---

## 1. The hypothesis in one paragraph

**Hypothesis:** during the London and New York session, when XAUUSD trades beyond the previous day's
high (or low) and then closes back inside it shortly after, the break has failed often enough that a
trade the other way, with its stop just beyond the extreme of the failed break, wins more than it loses
**after spread, commission, slippage and swap**. If the evidence says it doesn't, that is a valid result.

## 2. How it differs from MLH-1 and MLH-2

| | MLH-1 (FAIL) | MLH-2 (INCONCLUSIVE) | MLH-3 (this draft) |
|---|---|---|---|
| Idea | a breakout continues | the multi-week trend continues | a break of yesterday's high/low **fails and reverses** |
| Level | first London hour's range | none | **previous trading day's high and low** |
| Stop | other side of the range | 1 × daily ATR | **just beyond the failed break's extreme**, usually tight |

It trades long and short by the same rule, so it doesn't depend on gold rising or falling.

## 3. Rules

Times are **Europe/London clock time** unless a rule says otherwise. MarketLab converts them to UTC with
IANA zones, so daylight saving is handled. Bars are M15, stamped with their open time.

### 3.1 Previous day's levels
- Trading days end at **17:00 America/New_York** (same daily bars as MLH-2).
- **PDH / PDL** = the high and low of the last **completed** trading day at the time of the bar.

### 3.2 Session window
- Only M15 bars opening from **08:00** up to (not including) **17:00** London are used for setups and signals.

### 3.3 Short setup (failed break of the previous day's high)
1. **Break:** the first bar in the window whose **high is above PDH**.
2. **Failure:** a bar at or after the break bar, within the break bar plus the next **3** bars (4 bars in
   all, 1 hour), whose **close is below PDH**. The first such bar is the signal bar.
3. **Stop:** the highest high from the break bar to the signal bar, inclusive.
4. **Target:** signal close − **1.5** × (stop − signal close).

### 3.4 Long setup (failed break of the previous day's low)
The mirror image: break = first bar with **low below PDL**; failure = a close back **above PDL** within the
same 4 bars; stop = lowest low from the break bar to the signal bar; target = signal close + 1.5 × (signal close − stop).

### 3.5 Exits and limits
- **One trade per day:** the first signal of either side. Later setups that day are ignored.
- **Time exit:** a trade still open is closed at the open of the first bar at or after **20:00 London**.
- The backtest engine enters at the **open of the next bar** after the signal bar.
- If a break is not followed by a failure within the 4 bars, that side is finished for the day; a later
  break of the same level does not start a new setup.

### 3.6 Days skipped (recorded with the reason)
- No completed previous day yet.
- No break of PDH or PDL inside the window, or a break without a failure in time.
- Stop distance zero or negative. That can't happen by construction, but it's checked.

## 4. Parameters and the sensitivity check

The values are fixed before any test. The neighbours below, chosen now, are tested one at a time on the
development period only, to check stability. They are never used to pick the best result.

| Parameter | Value | Neighbours tested |
|---|---|---|
| failure_bars (break bar + N) | 3 (1 hour in all) | 1, 7 |
| reward_risk | 1.5 | 1.0, 2.0 |
| window_end | 17:00 | 15:00, 19:00 |
| exit_time | 20:00 | 18:00, 21:00 (each must be after window_end) |

## 5. No look-ahead (what the tests will prove)

- PDH/PDL come only from a trading day that ended **before** the bar being checked.
- The break, the failure and the stop use only bars up to and including the signal bar.
- Changing any bar after the signal bar never changes that day's signal, stop or target.

## 6. Honest notes before testing

- **This is hypothesis 3 on the same data.** The development and validation periods have already been
  used for MLH-1 and MLH-2. The more ideas tried on the same history, the more likely a lucky pass. The
  count is kept.
- **This idea may have been influenced by earlier results.** MLH-1's breakouts lost money even before
  costs, which hints that some breaks fail. MLH-3 was chosen from a separate, published idea, with a
  different level and different rules, but the influence cannot be ruled out. That is a main reason for
  the next point.
- **The final exam must use new data.** The old holdout (2026-02-17 to 2026-12-22) has been seen, so it
  can't fairly judge an idea designed afterwards. Proposed new holdout: **2026-12-23 to 2027-06-30**,
  prices that don't exist yet. The old holdout period becomes "retired": it is not used to judge MLH-3.
  This is a change to `config/research.yaml` and needs the owner's approval, recorded in `docs/DECISIONS.md`.
- **Trade count is uncertain.** Failed breaks of yesterday's levels happen on some days, not all. If the
  validation period has fewer than 100 trades, the verdict will be INCONCLUSIVE, not PASS.
- **Tight stops help sizing but cost more.** A tight stop keeps the 0.01-lot minimum inside the 1% limit
  (the problem MLH-2 hit), but the spread and slippage take a bigger share of each trade.
