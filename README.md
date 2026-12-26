# MarketLab

A research-first system for finding out, with evidence, whether a trading strategy has a real, repeatable edge on **XAUUSD (gold)** after realistic trading costs.

MarketLab is for **historical research only**. It doesn't trade, connect to a broker, or place orders.

> Project rules: [CLAUDE.md](CLAUDE.md). Decisions and current status: [docs/DECISIONS.md](docs/DECISIONS.md).

## Status (2026-12-22)

| Milestone | State |
|---|---|
| M0: strategy discovery | Done. The original "Blackswan's EDGE Strategy v2.1" **couldn't be recovered** ([report](docs/STRATEGY_DISCOVERY.md)). No strategy is approved yet. |
| M1: project foundation | Done |
| M2: historical data engine | Done, awaiting owner acceptance check. Built on synthetic test files; **not yet checked against a real MT5 export** |
| M3: strategy | Blocked: no approved strategy |
| M4: backtest engine | Done. Tested with fictional instruments and hand-made trades only; **no strategy has been backtested** |
| M3: strategy MLH-1 v0.1 | Done, awaiting owner acceptance check. Run it with `validate`. London opening-range breakout ([docs/STRATEGY_RULES.md](docs/STRATEGY_RULES.md)); tested on hand-built and synthetic bars only, **not yet on real gold data** |
| M5: validation and verdict | Machinery done, awaiting owner acceptance check. Tested on synthetic data with a test-only strategy; **no research verdict exists yet** |

## Setup (first time)

You need Python 3.12 (already installed on this Mac at `/usr/local/bin/python3.12`).

```bash
cd ~/Desktop/HUSKA/MarketLab
/usr/local/bin/python3.12 -m venv .venv        # create the virtual environment
.venv/bin/pip install -r requirements.txt     # install the exact pinned versions
```

## Everyday commands

```bash
.venv/bin/python -m marketlab status    # check the config and list every value still missing
.venv/bin/python -m marketlab init-db   # create the experiment database (db/marketlab.sqlite)
.venv/bin/python -m pytest              # run all automated tests
```

### Working with historical data (M2)

```bash
# 1. Copy an MT5 export into data/raw/ (made read-only; never overwritten)
.venv/bin/python -m marketlab data import ~/Downloads/XAUUSD_M1.csv

# 2. Check it for problems, in its own server time (no timezone needed yet)
.venv/bin/python -m marketlab data validate data/raw/XAUUSD/XAUUSD_M1.csv --timeframe M1

# 3. Build a validated UTC dataset (+ optional higher timeframes) with a manifest.
#    Needs broker_server_timezone in config/sessions.yaml.
.venv/bin/python -m marketlab data process data/raw/XAUUSD/XAUUSD_M1.csv --timeframe M1 --resample M5 H1 H4 D1
```

Results go to `data/processed/` (CSV) and `data/manifests/` (JSON provenance records).
Problem rows are never deleted. They're listed in the `flags` column and the validation report.
File layouts are defined in `config/data_formats.yaml`.

`status` exits with code 0 when the config is valid and 2 when a config file has an error. The error message names the file and the bad value.

### Backtesting (M4)

There is no backtest command yet, because no strategy is approved. The engine is used from Python through
`marketlab.backtest.runner.run_experiment(...)`, which:
- checks the date range against the holdout;
- records the experiment in the database;
- simulates the trades with all costs;
- writes text and HTML reports to `reports/`.

It refuses to run while any broker cost value is missing. The execution rules are listed in
[docs/DECISIONS.md](docs/DECISIONS.md) under "Execution model for the backtest".

## Folder layout

| Path | What lives there |
|---|---|
| `config/` | `instruments.yaml` (broker/contract specs), `research.yaml` (periods, holdout, criteria), `sessions.yaml` (broker timezone, sessions) |
| `marketlab/` | The application code |
| `marketlab/config.py` | Loads and checks the three config files |
| `marketlab/research/registry.py` | SQLite experiment registry (append-only) |
| `marketlab/research/holdout.py` | Final-holdout protection |
| `marketlab/logging_setup.py` | Log format; writes to `logs/marketlab.log` |
| `marketlab/timeutils.py` | Broker server clock ↔ UTC (daylight-saving aware) |
| `marketlab/data/` | Import, validation, resampling, manifests (M2) |
| `marketlab/signals.py` | The trade proposal a strategy hands to the backtest |
| `marketlab/instruments/` | Contract maths (`model.py`) and trading costs (`costs.py`) |
| `marketlab/risk/sizing.py` | Position sizing |
| `marketlab/backtest/` | Trade simulator, metrics, reports, experiment runner |
| `config/data_formats.yaml` | How to read each export layout (column names, delimiter, date format) |
| `tests/` | Automated tests (pytest) |
| `docs/` | Decisions, architecture, strategy discovery |
| `db/`, `logs/`, `data/`, `reports/` | Generated at run time; **never committed** |

### Strategy MLH-1 (M3)

MLH-1 v0.1 is a **new** research hypothesis, not EDGE v2.1: a London opening-range breakout on M15 bars.
Its rules are in [docs/STRATEGY_RULES.md](docs/STRATEGY_RULES.md), and its code is in `marketlab/strategies/mlh1.py`:
- `scan_days(bars)` gives one row per day: a signal, or the reason there was none;
- `generate(bars)` gives the trade proposals the backtest uses;
- `strategy_under_test()` packages the strategy for M5 validation. `SENSITIVITY_GRID` holds the parameter values to check.

### Validation and verdict (M5)

Once your settings and data are in place, one command runs the full check:

```bash
# 1. Export M15 XAUUSD bars from MT5, then import and process them (prints the dataset id):
.venv/bin/python -m marketlab data import ~/Downloads/XAUUSD_M15.csv
.venv/bin/python -m marketlab data process data/raw/XAUUSD/XAUUSD_M15.csv --timeframe M15

# 2. Validate MLH-1 on that dataset and print the verdict:
.venv/bin/python -m marketlab validate <dataset id>
```

What it runs:
- walk-forward windows over the development period;
- the validation period at base costs (the headline result), plus 1.5x and 2x spread and a zero-cost comparison;
- one-at-a-time parameter checks, on the development period only;
- a bootstrap uncertainty interval;
- a verdict of **PASS, FAIL, INCONCLUSIVE or INVALID** against the criteria fixed in `config/research.yaml`.

Every run is recorded in the database, and reports go to `reports/validation_<id>/`.

Useful options:
- `--folds N`;
- `--no-parameter-sensitivity`;
- `--exclude-error-rows`: only after you have looked at the flagged rows; the exclusion is recorded.

It refuses to start while anything is missing. `status` shows what ("M5 validation readiness").

**The final holdout is never touched by `validate`.** The one-time final evaluation is:

```bash
.venv/bin/python -m marketlab validate <dataset id> --final-holdout \
    --confirm "I am running the final holdout evaluation" --reason "why now"
```

It is recorded permanently. If the strategy is changed after seeing the holdout, that holdout is used up and a new one is needed.

**Out-of-sample check.** A plan fixed in advance in `config/research.yaml` (`out_of_sample_checks`) tests the
approved strategies, unchanged, on older days that no strategy was built or validated on:

```bash
.venv/bin/python -m marketlab oos-check <dataset id the plan names> --strategy MLH-2
```

It runs the plan's evaluated days at each cost level in the plan and judges the base-cost run against the same
fixed criteria. Every run is recorded and shown as "Out-of-sample check" on the Results and Experiments pages.
It refuses a dataset, strategy or version the plan doesn't name, and a second run of a finished check. It never
touches the final holdout. A PASS is extra evidence only; a FAIL counts against the strategy.

Datasets resampled inside MarketLab (for example M15 built from M1) aren't accepted yet. Export M15 directly from MT5.

### Continuous research engine

MarketLab researches new strategy ideas by itself (`docs/PRODUCT_VISION.md`). On the server a timer runs a
**research cycle** every 30 minutes; each cycle plans hypotheses, tests them, learns from the failures and records
everything. The plan is fixed in `config/research.yaml` (`automated_research`) and follows the strict option the
owner chose on 2026-12-26:

1. **Screening** (2020-05 to 2025-04, full costs, 1.5x spread, five time windows). Many candidates are screened,
   so passing here is not evidence of an edge.
2. **Validation** (the validation period) with the fixed acceptance criteria, cost stress, and a multiple-testing
   bar (z of at least 3.09) that keeps the chance of any lucky pass across the 50-candidate budget at 5% or less.
3. **Forward test** on live data recorded after the candidate was frozen, before it can be offered for approval.

Candidates are built from exact rule templates (`marketlab/strategies/templates.py`: breakout, Asian-range
breakout, trend pullback, failed-break reversal, momentum, with session, trend and volatility filters, stops
and targets). They never change MLH-1/2/3, never read the final holdout, and are never shown as trade
opportunities. Run a cycle by hand or see the state:

```bash
.venv/bin/python -m marketlab research-cycle --max-jobs 5
.venv/bin/python -m marketlab research-status
```

## The MarketLab application (web interface)

A private, password-protected research application. Everything it shows comes from stored records;
every button calls the same tested engine code as the commands above.

| Page | What you do there |
|---|---|
| Dashboard | The home page: the market now (status, price, condition, session), the live feed, what needs your attention (most urgent first, each with a button to the page that deals with it), what the research engine is doing and found, each strategy's research standing, and what to review next. Every item comes from a stored record; with nothing to report it says so |
| Activity | What MarketLab actually did, from its records: feed messages per day and every silence of 10 minutes or more, research engine log lines, failed jobs and daily job and experiment counts, opportunities seen, your decisions, trades recorded and corrected, holdout events. Last 24 hours, 7 or 30 days, filtered by area. Reads only; it never changes anything |
| Research overview | Datasets, strategies, experiments, the latest verdicts, data-quality warnings and readiness (the earlier dashboard) |
| Research Centre | What the research engine is doing: jobs running and queued, experiments today, hypotheses tested and rejected, candidates waiting for validation or a forward test, the validation budget, the activity history, what runs next, and every candidate with its exact rules, question, difference from earlier candidates and test results. Counted from records only |
| Datasets | Search and open datasets: date coverage, candle count, quality report, price charts, suitability per strategy |
| Import data | Upload an export, choose instrument, bar size and server timezone, match the columns, preview, check, import. Every attempt is listed in the import history |
| Strategies | The strategy library: plain-English rules, parameters, each strategy's standing (research verdict and where it comes from, the out-of-sample check, what that means for its live signals), and its full research history with a button to the latest verdict. EDGE v2.1 is listed as not available (rules unrecovered) |
| Strategy versions | Experimental versions of approved strategies: propose a change (skip trades in a market condition, or new parameter values) with its reason and evidence, run the same full validation, compare with the original side by side, and record your decision. The original never changes, and an unapproved version can never reach the final holdout |
| Insights | What the research has learned: strategy scoreboard, win rate against break-even, performance by market condition (trend, volatility, weekday, hour), winners versus losers, evidence-backed findings and proposed experiments |
| Improvement ideas | Every testable idea from the recorded evidence (market conditions where a strategy lost, nearby parameter values that did better), labelled "supported" or "exploratory lead", each with a success rule fixed before testing. Turn one into an experimental version or dismiss it. The track record shows how many tested ideas held up on new data |
| Live market | Live XAUUSD prices from your own MT5 (JustMarkets), from one or more terminals (each named by the script's FeedSource setting): market status (LIVE, MARKET CLOSED with when it usually reopens, NO PRICES, STALE or NO FEED) with the last update time, bid/ask/spread, recent 15-minute bars, an agreement check against your imported data, and the MT5 setup steps with the script and feed key. Nothing here trades. Three steps at the top separate the market prices (this page), the analysis and the trade proposals, each with a link |
| Market analysis | Today's market in the research's own terms: trend strength, volatility, weekday and hour (completed days only, plus "today so far"); the market condition (trending, ranging, volatile or mixed, with the reasons); the economic calendar from MT5 (script 1.10 or later); the 15-minute, 1-hour, 4-hour and daily timeframes (direction, volatility, swing structure, the bar forming now); key levels near the price (previous day and week high and low, confirmed swing points); the session; a 90-day chart; and how each strategy's past trades did in conditions like now. Says "Not live" when the market is closed or the feed is stale. Not a signal |
| Trade opportunities | What the approved strategies' frozen rules signal now (each card opens with one plain sentence: buy or sell, stop, target, time exit, and whether the research supports it), from live MT5 data only: direction, signal bar, stop, target, time exit, and whether the entry moment is now or has passed, and the market at the signal (condition, session, key levels between entry and target). Only used when the feed is LIVE, the agreement check passes and no bars are missing. Each card shows the strategy's research verdict (none has passed yet), and a red warning when the strategy failed the out-of-sample check. Every opportunity is recorded once, permanently, by a server timer; live results are not shown (the live period is the reserved holdout). **Prepare a trade** (same page): pick an opportunity, type your balance and risk (at most the configured 1%), and get the exact MT5 order: volume rounded down to 0.01 lots, stop loss, take profit, when to close, and the estimated loss at the stop and profit at the target with costs. It is refused, with reasons, outside the 15-minute entry window, when live data fails a check, when the price has already reached the stop or target, or below the minimum lot. Each ticket lists what cancels the setup and is checked against your **account limits** (from the trades in My trades and `config/research.yaml`): at most 2 trades open, at most 2.5% of the balance at risk across open trades, a daily loss limit of 3.5% counting today's closed losses, every open stop and the new trade, and open positions worth at most 20 times the balance (price × 100 oz × lots; this stops a very tight stop from giving a huge position). Then you **approve** it (only when every check passes) or **reject** it with a reason. The first decision is final and kept permanently. Approving saves the ticket and places no order: you enter the trade in MT5 yourself |
| Risk management | Your account limits and how much of each is in use now: open trades, money at risk if every stop is hit, exposure (open position value ÷ balance), today's closed losses and the room left today. Type the balance MT5 shows; the page says whether a new 1% trade fits, lists the open trades with their risk and value, and explains how each number is worked out. The same check runs before any ticket can be approved |
| My trades | Record the trades you actually took in MT5: link a saved ticket (or none), type the open time and price, volume, stop and target as MT5 shows them, then the close and MT5's profit, commission and swap. Impossible records are refused (a volume the broker can't trade, a stop on the wrong side, a close before the open, a time in the future, a daylight-saving gap). Each trade is compared with its plan: fill against the ticket, volume, stop and target changes, opened inside the tested window, held past the time exit, money at risk, MT5's profit checked against the prices, net result and R. Corrections are new versions with a reason; nothing is ever overwritten |
| Trading results | How your real trades were carried out: tickets followed, opened in the tested window, time exits kept, volume/stop/target changes, fills against the expected fill, risk against the 1% limit, commission and swap against the settings, typing checks, opportunities taken, and your decisions (approved, rejected and why, undecided, trades taken without an approved ticket). Results by strategy (win rate, net, average R with a 95% range) are **sealed** until the forward test ends on the holdout end date, unless you open them early by typing a confirmation sentence and a reason, which is recorded permanently on the Holdout log |
| Backtest | Guided single backtest: strategy, dataset, period, capital, risk, harsher-only costs, review, run |
| Validation | The full test that gives a verdict (walk-forward, cost stress, sensitivity), using your fixed settings |
| Results | **What this result means**: the verdict explained, then each finding in plain words, marked good, weak, caution or note: enough trades or not, the result after costs (and whether costs turned a gain into a loss), the average trade per 100 risked, whether the 95% range includes zero, profit factor, win rate against its break-even level, the deepest fall, and ambiguous bars. Then the equity curve, drawdown, trade history, every metric with an explanation, long/short, by year and month |
| Experiments | Every experiment with a readable name, filters, details and side-by-side comparison (automated research runs are hidden unless chosen in the Kind filter) |
| Glossary | Every trading and research word the application uses, in plain English, with a search |
| Settings | Settings grouped by topic, each marked required, optional or assumption. Also how often the server's background jobs run (`config/schedule.yaml`), and **phone alerts**: create a private alert channel, subscribe to it in the free ntfy app, and send a test alert |
| Holdout log | Every opening or retirement of the final holdout |

The final holdout is not available in the application; it stays a deliberate command-line step.

Experimental versions from the command line (decisions are made only on the dashboard):

```bash
.venv/bin/python -m marketlab version list
.venv/bin/python -m marketlab version create --strategy MLH-2 --skip-feature trend_alignment --skip "With a strong trend" --reason "why"
.venv/bin/python -m marketlab validate <dataset> --strategy MLH-2 --version-id "MLH-2 v0.1-x1"
```

```bash
.venv/bin/python -m marketlab ui-password   # once: choose a password (12+ characters); only a hash is saved, in .env
.venv/bin/python -m marketlab ui            # start it, then open http://127.0.0.1:8501
```

Without a password set, it stays locked. After 5 wrong passwords it locks for a minute. Streamlit's usage statistics are turned off.

### Online (marketlab.kigalicoffeelab.online)

The application runs on your VPS behind the server's existing Caddy web server (HTTPS). **The server is the main workspace:** imports, backtests and validations run there. What they write is kept in `/var/lib/marketlab` (data, experiment database, reports, import history). That folder survives restarts and redeploys.
- **Update the code there:** `deploy/deploy_dashboard.sh root@SERVER_IP`. Code and `config/` come from the commit; the research state is never touched.
- **One-time move of research done on the Mac:** `deploy/seed_server_state.sh root@SERVER_IP`. It refuses if the server already has a database, so online work can't be overwritten.

**Backups:** every day at 02:30 UTC (the time is set in `config/schedule.yaml`), `marketlab-backup.timer` writes one checked backup of `/var/lib/marketlab` to `/var/backups/marketlab/` (database snapshot, data, reports, with a checksum). Backups older than 30 days are removed, but the newest 7 are always kept.
- Check: `ssh root@SERVER_IP 'systemctl list-timers marketlab-backup.timer; ls -lh /var/backups/marketlab'`
- Back up now: `ssh root@SERVER_IP systemctl start marketlab-backup`
- Off-server copy to this Mac: `deploy/fetch_backup.sh root@SERVER_IP` (to `~/MarketLab-backups`, checksum verified). Do this now and then, because a backup on the server is lost if the server is.
- Restore: stop the app (`systemctl stop marketlab-dashboard`), unpack into an empty folder, move `db`, `data` and `reports` into `/var/lib/marketlab`, `chown -R marketlab:marketlab /var/lib/marketlab`, start the app.

**Live prices** come from the MT5 script `deploy/mt5/MarketLabFeed.mq5` running on your Mac, through `https://<site>/feed/v1/bars` to the `marketlab-feed` service, and are stored in `/var/lib/marketlab/live`. The Live market page has the setup steps. The script never trades.

**Trade opportunities** are found by `marketlab-opportunities.timer`, which runs `python -m marketlab opportunities-scan` every minute and appends any new opportunity to `/var/lib/marketlab/live/live.sqlite`. It has no network access and cannot trade.
- Check: `ssh root@SERVER_IP 'systemctl list-timers marketlab-opportunities.timer; journalctl -u marketlab-opportunities -n 3 -o cat'`

**How often the jobs run** is set in `config/schedule.yaml` (research cycle, opportunity scan, alert check, backup time; all times UTC). Only listed values are accepted. The timer files in `deploy/` are templates; `deploy/deploy_dashboard.sh` fills in the times (`python -m marketlab render-timers`), checks each with `systemd-analyze calendar` and installs them. Change the file, commit, redeploy.

**Phone alerts** are sent by `marketlab-alerts.timer` (`python -m marketlab alerts-check`, every 2 minutes) through ntfy.sh when something needs you: the live feed stops while the market is open, an opportunity is in its entry window, an open trade has no stop, an approved ticket isn't recorded as a trade, or research jobs failed. Each problem is alerted once, and again only after it has cleared. Alerts carry no prices, balances or account details. Anyone who knows the channel name can read them, so the name is long and random, created on the Settings page and shown only there. Every alert sent, failed or cleared is recorded (Activity page). This is the only job that uses the internet; it cannot trade.
- Check: `ssh root@SERVER_IP 'systemctl list-timers marketlab-alerts.timer; journalctl -u marketlab-alerts -n 3 -o cat'`

Details are in `docs/DECISIONS.md`, "MarketLab becomes a usable application; the server is the main workspace" and "Daily backups of the server workspace".

## What you need to provide next

MarketLab won't invent any of these. Until you supply them, they show as `MISSING` in `status`.

1. **Your broker's XAUUSD specification.** In MT5: right-click XAUUSD in Market Watch → Specification. Copy the values into `config/instruments.yaml` and fill in `specification_source`.
2. **Your broker's server timezone** (`config/sessions.yaml`).
3. **Research periods and the final holdout** (`config/research.yaml`). Research data loading is blocked until a holdout is defined.
4. **Account size, risk per trade, and pass/fail criteria** (`config/research.yaml`), fixed *before* any backtest. Optionally also `min_ci_lower_expectancy_r` and `must_pass_at_spread_multiplier`.
5. **MT5 data exports for M2.** In MT5: View → Symbols → Bars → XAUUSD → timeframe and dates → Request → Export Bars. Tick exports (bid/ask) help too, if your broker provides them.
6. **A strategy decision:** see section 6 of [docs/STRATEGY_DISCOVERY.md](docs/STRATEGY_DISCOVERY.md).

## Important

A passing test suite means the software behaves as designed. It says nothing about whether any strategy is profitable. A profitable historical backtest isn't proof of future profitability.
