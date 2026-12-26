# MarketLab — Decision Record

Format and rules: see `CLAUDE.md`, section 15. Newest entries go at the bottom.

A decision marked **PROVISIONAL** has not yet been confirmed by the owner. Confirm it or change it, then record the outcome as a new entry. Do not edit an old entry silently.

---

## Current status (update whenever it changes)

| Item | Status (2026-12-26) |
|---|---|
| Master instructions | Replaced by the updated version (see "Master instructions replaced") |
| Bottom line | **The software works; no strategy has shown a reliable edge after costs.** No strategy has research support, and none should be traded with real money |
| M0: strategy discovery | **Complete.** EDGE v2.1 can't be recovered (`docs/STRATEGY_DISCOVERY.md`). The owner approved separate reconstructed hypotheses (MLH-1, MLH-2, MLH-3); none is presented as EDGE v2.1 |
| M1: project foundation | Complete. The owner moved on to M2 without a formal acceptance check |
| M2: historical data engine | Complete. Used with the owner's real JustMarkets MT5 M15 exports: research dataset from 2022-09-20, and longer history from 2020-03-30 with a recorded exclusion ("Longer history imported from 30 Mar 2020"). The broker clock is `Europe/Athens` |
| M3: strategy implementation | **MLH-1 v0.1, MLH-2 v0.1 and MLH-3 v0.1 approved, frozen and implemented.** Experimental version MLH-2 v0.1-x1 was rejected by the owner |
| M4: backtesting engine | Complete. Costs come from the JustMarkets swap-free account settings (`config/instruments.yaml`, `user_provided`). Commission (none) is an assumption and not yet confirmed by a real demo trade |
| M5: validation and verdict | **Verdicts exist.** MLH-1: validation FAIL. MLH-2: validation PASS (weak), final holdout INCONCLUSIVE (that holdout is now used). MLH-3: validation INCONCLUSIVE (losing). 2020–2022 out-of-sample check: **all three FAIL**. Verdicts are recorded in the experiment database |
| Final holdout | Old holdout (2026-02-17 to 2026-12-22) retired as contaminated. New holdout **2026-12-23 to 2027-06-30** is the live forward test; strategies stay frozen and live results stay sealed until it ends |
| Application (UI) | Online and password-protected on the owner's VPS; the server is the main workspace. Research pages plus the live stages 1–9 (research intelligence, experimental versions, improvement proposals, live MT5 prices, live analysis with timeframes, levels and market condition, trade opportunities, trade preparation, trade journal, execution quality). Strategies that failed the out-of-sample check show a red warning on the live pages. Awaiting owner acceptance check |
| Live feed | Working when MT5 runs on the owner's Mac (connected on 2026-12-26; the market is closed until Sunday 23:00 UTC). Script 1.10 adds MT5's economic calendar and a terminal name; the owner must install it. A second feed from MT5 on the server **could not be made to run** (MT5's copy protection refuses Wine; see "Owner decisions 1A, 2A + 2B and 3A") |
| Backups | Daily on the server (`/var/backups/marketlab`), latest 2026-12-26. Copies off the server are the owner's step (`deploy/fetch_backup.sh`) |
| Tests | 706 passing (2026-12-26) |
| Product direction | **Permanent product vision adopted 2026-12-26** (`docs/PRODUCT_VISION.md`). **Priority 2 built 2026-12-26:** the continuous research engine (strict option) runs on the server every 30 minutes; see the Research Centre page and "Continuous research engine (Priority 2), strict option". **Priority 3 started 2026-12-26:** market status (open/closed from the broker's own hours), multi-timeframe view, key levels, market condition and opportunity context; see "Live market intelligence (Priority 3), first part". Next: market events (needs a source the owner chooses), feed independence from the Mac (owner decision), then Priority 4. **Priority 4 completed 2026-12-26:** account risk limits, approve/reject decisions and what cancels a setup; see "Trade assistance (Priority 4)". **Priority 5 started 2026-12-26:** a new home dashboard, an activity history, a glossary and a menu grouped by workflow; then result explanations, the strategy library's standing and history, and clearer live and trade pages; see "Product experience (Priority 5)", first and second parts. **Also built 2026-12-26:** a Risk management page, an exposure limit, background-job times in `config/schedule.yaml` and phone alerts through ntfy; see "Risk page, exposure limit, job schedule and phone alerts" |
| Owner actions outstanding | Replace the exposed feed key; restart the MT5 feed; confirm commission and swap with one demo trade; copy a backup to the Mac (`deploy/fetch_backup.sh`); install feed script 1.10 in MT5 (it adds the calendar); create the alert channel on Settings and subscribe to it in the ntfy app; choose an option for a feed while the Mac is off (keep the Mac awake, a paid Windows VPS, or more investigation). Root password logins on the server were **turned off on 2026-12-26** (owner decision 3A) |

---

### Decision: Initial project scope

**Date:** 2026-12-22

**Decision:** MarketLab is a research and historical-testing application only. In scope: XAUUSD historical data, Blackswan's EDGE Strategy v2.1, signal generation, backtesting with realistic costs, risk and position sizing for backtests, experiment tracking, validation and reports. Out of scope: live trading, order execution, broker or MT5 order connections, real-time feeds, in-app AI/LLM calls, machine-learning predictions, paid services. Any of these needs a separate written scope and approval.

**Reason:** The project's purpose is to find out, with evidence, whether EDGE v2.1 has an edge after costs. Execution features would add risk and complexity before that question is answered.

**Alternatives considered:** Building research and execution together, which was rejected by the owner's master instructions.

**Impact:** Affects all milestones (M0–M5). The research engine must run without MT5 installed.

---

### Decision: CLAUDE.md governs all sessions

**Date:** 2026-12-22

**Decision:** The root `CLAUDE.md` holds the owner's master instructions word for word. Every session reads it first. It takes precedence over `docs/PROJECT_BRIEF_ORIGINAL.md` if that file is ever added and the two conflict.

**Reason:** Owner instruction (Stage B).

**Alternatives considered:** None.

**Impact:** Changing `CLAUDE.md` is itself a decision and must be recorded here.

---

### Decision: Strategy source material is missing, so M0 Stage C is blocked

**Date:** 2026-12-22

**Decision:** M0 Stage C (writing `docs/EDGE_RULES.md`) waits until the owner supplies the EDGE v2.1 rules. No rules will be written from general trading knowledge or internet descriptions.

**Reason:** None of the expected sources exist: `docs/PROJECT_BRIEF_ORIGINAL.md`, `docs/PREP_ANSWERS.md`, `docs/EDGE_v2.1.pdf`, `docs/edge_screenshots/`. These places were searched on 2026-12-22:
- the project folder;
- `~/Desktop`, `~/Downloads` and `~/Documents` by file name;
- the whole home folder by file name;
- Spotlight's index of file names and contents;
- recent PDFs, including iCloud Drive and messaging-app folders;
- the owner's connected Gmail.

The owner confirmed that nothing exists locally. One web search found no public source matching "Blackswan EDGE Strategy v2.1". Results for other, unrelated gold strategies were ignored, as `CLAUDE.md` section 5 forbids filling gaps from internet descriptions.

**Alternatives considered:**
1. Reconstruct the rules from similar strategies found online. Rejected because it breaks the research-integrity rules and would test a strategy that isn't EDGE v2.1.
2. Let the owner's own written description or interview answers become the authoritative source. This is proposed and waiting for the owner's choice. Under `CLAUDE.md` section 5, the owner's clarifications already count as an authoritative source.

**Impact:** M1 cannot start under the milestone rules until `EDGE_RULES.md` is approved, unless the owner records a decision to reorder milestones.

---

### Decision: Repository layout — one Python project at the MarketLab root (PROVISIONAL)

**Date:** 2026-12-22

**Decision:** Build MarketLab as a single Python project in the `MarketLab/` root git repo, using the structure in `CLAUDE.md` section 7. The existing nested repos `MarketLab_back/` and `MarketLab_front/` (each holds only a README and has its own GitHub remote) stay untouched. Deleting or archiving them needs separate approval. The uncommitted deletion of the root `README.md` is also left as it is until the owner confirms it was intended.

**Reason:** The architecture is one Python package, with Streamlit added later as a viewer inside it. A front-end/back-end split across separate repos doesn't match, and nested repos make git status confusing.

**Alternatives considered:** (a) build inside `MarketLab_back/`; (b) keep the front/back split.

**Impact:** This decides where all code, config and docs live. When M1 creates `.gitignore`, it must exclude the nested repos from the root repo unless the owner decides otherwise.

---

### Decision: Python 3.12 for the project environment (PROVISIONAL)

**Date:** 2026-12-22

**Decision:** Use Python 3.12, which is already installed at `/usr/local/bin/python3.12`, for the project's virtual environment. The machine's default is Python 3.14.0.

**Reason:** 3.12 meets the "3.11 or newer" requirement and is the most mature installed version. The scientific packages are most likely to have ready-built wheels for it on an Intel (x86_64) Mac. This compatibility has **not yet been tested**. M1 will install the pinned packages and run the tests before `requirements.txt` is finalised.

**Alternatives considered:** 3.13 (also installed), 3.14 (the default; newest, so the most compatibility risk), 3.11 (not installed, but `uv` could install it).

**Impact:** M1 environment setup. If verification fails, record the change here.

---

### Decision: Keep strategy source material out of git (PROVISIONAL)

**Date:** 2026-12-22

**Decision:** When the strategy PDF and screenshots are added, `.gitignore` excludes them. Rules in `docs/EDGE_RULES.md` cite them by page or filename, without copying large passages.

**Reason:** The material may be someone else's paid or private content, and the project has GitHub remotes. The owner has not yet said whether those repos are public.

**Alternatives considered:** Committing them, which is acceptable only if the owner confirms the repo is private and that they are allowed to store the material.

**Impact:** M1 `.gitignore` contents. Reproducibility depends on the owner keeping a local copy.

---

### Decision: Master instructions replaced

**Date:** 2026-12-22

**Decision:** The owner supplied updated master instructions, and they replace the earlier version in `CLAUDE.md`. Main changes:
- Strategy discovery is now M0.
- The foundation (M1) and data engine (M2) no longer wait for strategy rules.
- The rules document is now `docs/STRATEGY_RULES.md`, not `EDGE_RULES.md`.
- If EDGE v2.1 can't be recovered, any replacement must be a separately named new strategy.

**Reason:** The owner confirmed they don't have the EDGE v2.1 source material and don't remember where they encountered it.

**Alternatives considered:** Keeping the earlier instructions, which would have blocked all development.

**Impact:**
- The earlier entry "Strategy source material is missing, so M0 Stage C is blocked" is **superseded**. Its search record is still accurate and continues in `docs/STRATEGY_DISCOVERY.md`.
- `EDGE_RULES.md` won't be created.

---

### Decision: Owner approval and delegation of open choices

**Date:** 2026-12-22

**Decision:** The owner approved the Stage B plan for M0 and M1 and asked for the work to be done without further questions. That turns the three PROVISIONAL decisions above (repo layout, Python 3.12, strategy material kept out of git) into **adopted** decisions. The owner can still reverse any of them.

**Reason:** Owner instruction: "implement everything in the best way, later tell me how it went".

**Alternatives considered:** Pausing for each choice, which the owner declined.

**Impact:**
- `.gitignore` excludes `MarketLab_back/`, `MarketLab_front/` and `docs/strategy_sources/`.
- A new root `README.md` replaces the deleted one. The deleted version held only a heading and stray `git remote` output.
- Nothing has been committed to git. Committing is left to the owner.

---

### Decision: M0 conclusion — EDGE v2.1 can't be recovered

**Date:** 2026-12-22

**Decision:**
- Mark Blackswan's EDGE Strategy v2.1 as unrecoverable from available sources.
- Don't implement it.
- Propose a separately named reconstruction project. The working name is `MLH-1 v0.1`, built from the owner's own written trading hypothesis. It is **not approved and not started**.

**Reason:**
- Searches covered local files, email and the web (8 queries, plus 2 pages read directly).
- No source names this strategy or gives its rules.
- Every result was a different product that shares the words "edge" or "black swan".
- Full record: `docs/STRATEGY_DISCOVERY.md`.

**Alternatives considered:** Treating the closest name match (a TradingView author's trend-following "EDGE strategy", or the Whop "Blackswan" community) as EDGE v2.1. Rejected because CLAUDE.md §2 forbids renaming an unrelated strategy.

**Impact:**
- M3 is blocked until the owner either supplies authentic EDGE material or approves a reconstruction.
- M1 and M2 can continue.

---

### Decision: Python 3.12.13 with pinned dependencies (verified)

**Date:** 2026-12-22

**Decision:**
- The project environment is `.venv`, built with `/usr/local/bin/python3.12` (3.12.13).
- Every package version is pinned in `requirements.txt`.
- Direct dependencies:
  - pandas 3.1.2
  - numpy 2.5.5
  - pydantic 2.14.4
  - PyYAML 6.0.5
  - pytest 9.2.0
- python-dotenv is **not** installed. Nothing in scope uses secrets: broker credentials are forbidden in the current scope, so there's no `.env`.
- Plotly and Streamlit wait until the milestones that need them.

**Reason:** All of these packages installed from ready-made Intel-Mac wheels (no compiling), and the full test suite passes on 3.12. 3.14 (the system default) wasn't used: it's the newest, so it carries the most compatibility risk, and it offers nothing the project needs.

**Alternatives considered:** 3.13 and 3.14 (both installed); 3.11 (not installed).

**Impact:** Every command should use `.venv/bin/python`. The PROVISIONAL Python entry above is now verified.

---

### Decision: Configuration design — unknown means `null`, and the kind of source is always recorded

**Date:** 2026-12-22

**Decision:**
- Every broker, cost and research value the owner hasn't supplied is `null`.
- Pydantic models check types and rules when the files load.
- Unknown keys are errors (catches typos).
- `python -m marketlab status` lists every missing value.
- Each instrument has a `verification_status`: missing, assumed, user_provided or broker_verified. `broker_verified` is refused while any value is missing.
- Each cost block has a `source_category`: actual_historical, broker_specification, user_assumption or stress_test (CLAUDE.md §11).
- The broker server timezone lives **only** in `sessions.yaml`, as an IANA zone name, so it can't be defined twice with two values.
- Research periods must be chronological and non-overlapping.
- Acceptance criteria marked `fixed` must be complete.
- Cost-stress multipliers must include 1.0, 1.5 and 2.0.

**Reason:** CLAUDE.md Rules 6, 7 and 10. Missing information has to stay visible and must never become a silent zero.

**Alternatives considered:** Filling in typical XAUUSD values (for example a 100-ounce contract). Rejected because CLAUDE.md forbids inventing broker values, and contract specs differ by broker.

**Impact:** The cost model, position sizing and backtests (M4) can't produce results until the owner supplies their broker's specifications, or explicitly approves labelled assumptions.

---

### Decision: Holdout protection design

**Date:** 2026-12-22

**Decision:**
- `marketlab/research/holdout.py` provides `ensure_outside_holdout()`. Every research data loader must call it.
- It refuses:
  - any range that shares even one UTC day with the holdout;
  - **all** research loading while no holdout is defined;
  - datetimes without a timezone.
- `open_final_holdout()` is the only access route. It needs the exact sentence "I am running the final holdout evaluation" and a reason, and it logs an `accessed` event.
- A holdout marked `contaminated` can never be opened again. A new, independent period has to be defined.

**Reason:** CLAUDE.md Rule 8 requires the protection to live in code, not just in documentation. Blocking research until a holdout exists stops data from being looked at before it's set aside.

**Alternatives considered:** Allowing research while no holdout is defined. Rejected because any data examined then could later be chosen as the "unseen" holdout.

**Impact:** The owner must define the three research periods in `config/research.yaml` before any research run (M4/M5). M2 data import and validation isn't research and isn't blocked.

---

### Decision: The experiment registry is append-only, enforced by the database

**Date:** 2026-12-22

**Decision:**
- `db/marketlab.sqlite` has the tables `experiments`, `criteria_changes`, `holdout_events` and `schema_info`.
- SQLite triggers forbid deleting from any of them.
- They also forbid editing an experiment once it is completed, failed or abandoned, and forbid editing criteria changes or holdout events.
- Each experiment records:
  - git commit **and** whether there were uncommitted changes;
  - dataset and config hashes;
  - date range, timeframes and cost assumptions;
  - metrics and verdict (PASS, FAIL, INCONCLUSIVE or INVALID).

**Reason:** CLAUDE.md Rules 9 and 10. A trigger holds even against hand-written SQL. A rule that exists only in Python code doesn't.

**Alternatives considered:** Protection only in the Python API. Rejected as too easy to bypass.

**Impact:** A wrong record can't be fixed by editing it. Record a new experiment and explain the correction in its notes.

---

### Decision: M2 started on the owner's instruction, with no separate plan review

**Date:** 2026-12-22

**Decision:** The owner said "go ahead with M2 data engine". I treated that as approval to plan and implement M2 in one pass, as the owner had asked earlier ("dont ask me anything while am gone"). The plan below is recorded here instead of being presented for approval first.

**Reason:** Explicit owner instruction.

**Alternatives considered:** Presenting the M2 plan and waiting (CLAUDE.md §18). Not done, because the owner asked for uninterrupted work.

**Impact:** The owner should review the M2 design choices below as part of the acceptance check.

---

### Decision: Importer built around a configurable format; MT5 layout marked unverified

**Date:** 2026-12-22

**Decision:**
- New file `config/data_formats.yaml` defines import formats: delimiter, decimal mark, timestamp columns and format, and column mapping.
- The `mt5_bars` format describes the generally documented MT5 "Export Bars" layout:
  - tab-separated;
  - headers `<DATE> <TIME> <OPEN> <HIGH> <LOW> <CLOSE> <TICKVOL> <VOL> <SPREAD>`;
  - dates like `2024.01.02`, times like `00:00:00`.
- `mt5_bars` is marked `verified: false`. Every `data validate` run prints that, and every manifest records it.
- The file encoding (UTF-8 or UTF-16) is detected from the file, not assumed.

**Reason:**
- CLAUDE.md §10 says not to assume a CSV layout before inspecting real samples.
- M2 says that without real samples, the importer should be built on documented fixtures plus a configurable column mapping.
- No real export was available. The MT5 install on this Mac has no XAUUSD history.

**Alternatives considered:** Hard-coding the MT5 layout. Rejected because a different export layout would need code changes rather than a config edit.

**Impact:** Once the owner provides a real export, check it with `python -m marketlab data validate`, fix the format if needed, set `verified: true`, and record that here.

---

### Decision: Broker clock conversion — IANA zones, plus an optional whole-hour shift

**Date:** 2026-12-22

**Decision:**
- `broker_server_timezone` accepts either an IANA zone (e.g. `Europe/London`) or an IANA zone shifted by whole hours (e.g. `America/New_York +7h`).
- The shifted form exists because some MT5 brokers keep their server clock at New York time plus 7 hours, so their trading day starts at 17:00 New York. **It isn't assumed for the owner's broker.**
- Server times that don't exist (clock jumps forward) or happen twice (clock falls back) at a DST change get **no** UTC time and are flagged. They're never guessed.
- Processing refuses to run while the broker clock is unresolved. Validation works without it, in server time.

**Reason:** CLAUDE.md §10 says never hardcode a fixed offset, follow DST rules, and mark the timezone unresolved rather than assume it. No IANA zone alone matches a "New York + 7h" clock exactly.

**Alternatives considered:**
- A fixed UTC offset. Rejected because it's wrong for half of each year.
- Using `Europe/Athens` as an approximation. Rejected because EU and US DST change on different dates, which would misplace about 3 weeks of data a year.

**Impact:** The owner must confirm the broker's server clock before `data process` can run.

---

### Decision: Validation flags problems and deletes nothing; resampling skips only error rows

**Date:** 2026-12-22

**Decision:**
- The processed base dataset contains **every** raw row, with its original line number, its original server time, its UTC time, and a `flags` column.
- Checks and severities are listed in `marketlab/data/validation.py`:
  - **error:** unparseable value, missing or impossible price, conflicting duplicate, unsorted, misaligned timestamp, negative volume or spread, impossible local time.
  - **warning:** identical duplicate, Saturday bar, first bar after a non-weekend gap, outlier move or range, zero tick volume, missing volume.
  - **info:** weekend gaps, absent columns, no ask prices.
- Outliers are bars more than `outlier_threshold` (default 10) robust standard deviations from typical, measured with the median absolute deviation. They're only flagged, never removed.
- Resampling skips error rows, counts repeated identical duplicates once, and records every exclusion in the derived dataset's manifest.
- Every candle carries `source_bar_count`, `expected_source_bars` and `complete`. Empty periods produce **no** candle.
- Candle boundaries default to the broker server clock, matching how MT5 draws H4 and D1 candles. UTC boundaries are available as an option.
- Spread is aggregated as both the min and the max of the source bars, because the exact meaning of MT5's per-bar spread value hasn't been verified.

**Reason:** CLAUDE.md Rule 2 and §10 say flag rather than delete, and never fabricate candles.

**Alternatives considered:**
- Dropping bad rows during import. Rejected because it breaks raw-data traceability.
- Forward-filling gaps. Rejected because it fabricates prices.

**Impact:** Later milestones (M3/M4) must decide explicitly how to treat flagged rows and incomplete candles. That decision belongs in this file.

---

### Decision: Raw files and processed outputs are write-once

**Date:** 2026-12-22

**Decision:**
- `data import` copies an export into `data/raw/<INSTRUMENT>/`, verifies the copy byte-for-byte (SHA-256), makes it read-only, and writes an import record to `data/manifests/raw/`.
- A different file with an existing name is refused.
- Processing:
  - only reads files inside `data/raw/`;
  - re-hashes the raw file afterwards to prove it wasn't changed;
  - never overwrites a processed file whose content differs.
- `dataset_id` = instrument, timeframe, raw-file hash and processing-settings hash. A re-run gives the same dataset, and changed settings give a new one.
- Processed data is CSV, which avoids adding a Parquet library.

**Reason:** CLAUDE.md Rule 1 (raw data is immutable, and nothing is silently replaced) and the reproducibility requirement.

**Alternatives considered:** Parquet output (faster and smaller, but needs `pyarrow`, an extra ~40 MB dependency). Can be reconsidered when dataset sizes call for it.

**Impact:** To change a processed dataset, change a setting: that produces a new dataset id.

---

### Decision: M4 started on the owner's instruction, with no separate plan review

**Date:** 2026-12-22

**Decision:** The owner said "go ahead with M4 backtest engine". Implemented in one pass, like M2. The design choices are recorded below for review at the acceptance check.

**Reason:** Explicit owner instruction.

**Alternatives considered:** Presenting a plan first (CLAUDE.md §18).

**Impact:** Review the execution model below before any real backtest.

---

### Decision: Execution model for the backtest (conservative by default)

**Date:** 2026-12-22

**Decision:**
- **Prices and spread.** Bar prices are treated as **bid** prices, and ask = bid + that bar's spread. Longs buy at the ask and exit at the bid. Shorts sell at the bid and exit at the ask. Stops and targets are checked against the price the exit would actually trade at.
- **Timing.** Bars are stamped with their open time. A signal from bar t is known when bar t closes, so the entry is a market order at the open of the first bar starting at or after t + one timeframe. Position size uses the signal bar's close, the last known price.
- **Stops.** Filled at the stop minus slippage. If a bar opens beyond the stop, the fill is that worse open price.
- **Targets.** Filled exactly at the target, with no slippage. A favourable gap is **never** credited.
- **Stop and target in the same bar.** The stop is assumed first, and the trade is marked ambiguous (Rule 5).
- **End of data.** An open position is closed at the last close with slippage, and marked `end_of_data`.
- **Positions.** One position at a time. Every rejected proposal is kept, with its reason.
- **Supported orders.** Market entries only. Limit and stop entry orders, break-even, partial exits and trailing stops will be added only when an approved strategy needs them.

**Reason:** CLAUDE.md Rules 4, 5 and 6 and §12. Where the data can't settle a question, the less favourable outcome is used.

**Alternatives considered:**
- Filling at the signal bar's close. Rejected because that close isn't known until the bar ends, so acting on it would use information from later than the decision.
- Using mid prices. Rejected because they understate costs.

**Impact:** Results will be somewhat pessimistic compared with real execution. That's intended.

---

### Decision: Position sizing rules

**Date:** 2026-12-22

**Decision:**
- lots = (balance × risk %) ÷ (stop distance ÷ tick_size × tick_value), **rounded down** to the volume step.
- A size below the minimum lot is **rejected**, never rounded up.
- A size above the maximum lot is capped and flagged.
- The stop distance is measured from the expected entry price, which includes the spread for longs. Commission and slippage are not included in it, so the actual loss at the stop can be a little larger than the risk budget. Reports show actual results.
- Sizing compounds on the closed-trade balance.
- No pip-value shortcut: all money maths uses the configured tick_size and tick_value (Rule 7).

**Reason:** CLAUDE.md §12 (position sizing) and Rule 7.

**Alternatives considered:** Rounding to the nearest lot. Rejected because it can exceed the risk limit.

**Impact:** The owner must confirm the risk model (balance-based, compounding) when fixing `research.yaml`.

---

### Decision: Cost model details

**Date:** 2026-12-22

**Decision:**
- Any missing cost setting **blocks** the backtest. It is never treated as zero. The broker server clock is required too, for swap.
- A zero-cost run must be requested explicitly, and its report is titled "ZERO-COST COMPARISON ONLY".
- The spread multiplier exists for the M5 stress tests.
- **Commission:** per lot per side (doubled for a round trip) or per lot round trip.
- **Commission currency:** must equal the account currency, because no FX conversion is done.
- **Swap methods:** `points` and `money_per_lot` are supported. `percent_per_year` is refused until a day-count convention is specified.
- **ASSUMPTION — swap day counting:**
  - A rollover closes the calendar day just before the rollover moment on the server clock.
  - Rollovers that close a Saturday or Sunday aren't charged.
  - The rollover closing `triple_swap_day` counts 3x.
  - This must be checked against the broker's rules.

**Reason:** CLAUDE.md Rule 6 and §11.

**Alternatives considered:** Assuming zero commission or swap when unknown. Forbidden by Rule 6.

**Impact:** No backtest on the real config is possible until the owner supplies the broker's cost specifications.

---

### Decision: Datasets with error-flagged rows need an explicit exclusion

**Date:** 2026-12-22

**Decision:**
- `load_processed_dataset()` refuses a processed dataset that contains error-flagged rows, unless the caller passes `exclude_error_rows=True`.
- Excluded rows are counted and stored with the experiment's metrics (`data_info`).
- Warning-flagged rows (outliers, Saturday bars and so on) stay in the data.
- The backtest itself also refuses bar data that is unsorted, duplicated, missing prices or impossible.

**Reason:** This settles the open question from M2 ("later milestones must decide how to treat flagged rows") while keeping every exclusion explicit and recorded (Rule 2).

**Alternatives considered:** Silently skipping bad rows. Rejected.

**Impact:** Excluded rows leave time gaps, which the engine handles as normal gaps.

---

### Decision: Reports and metrics

**Date:** 2026-12-22

**Decision:**
- Every experiment writes `reports/<experiment_id>.txt` and `.html`. The HTML is self-contained, with an SVG equity curve and no plotting library.
- Reports include: strategy and version, dataset id and hash, bar range, settings, cost assumptions with their source categories, sample-size statement, rejected proposals by reason, all CLAUDE.md §12 metrics with plain-English explanations, breakdowns by direction, year, month and session, the assumptions, and the limitations.
- Drawdown is measured on the closed-trade balance, and that limitation is stated in each report.
- A single backtest records **no verdict**. PASS, FAIL, INCONCLUSIVE and INVALID are reserved for M5 against the fixed criteria.

**Reason:** CLAUDE.md Rule 12 and §12.

**Alternatives considered:** Plotly charts. Deferred to avoid a dependency while a simple SVG is enough.

**Impact:** M5 builds walk-forward, cost-stress and verdict logic on top of `run_experiment`.

---

### Decision: M5 started without a separate plan review

**Date:** 2026-12-22

**Decision:** The owner wrote "go ahead with M5 validation". As with M2 and M4, the plan was not presented for separate approval first. The milestone was built under the standing delegation, and every design choice is recorded below so it can be reviewed and changed.

**Reason:** The owner's instruction and earlier delegation ("implement everything in the best way").

**Alternatives considered:** Stopping to present a plan first (CLAUDE.md §18). Not done, given the explicit go-ahead.

**Impact:** Every entry below is **PROVISIONAL** until the owner's acceptance check.

---

### Decision: Validation design (walk-forward, cost stress, parameters, verdict) — PROVISIONAL

**Date:** 2026-12-22

**Decision:** `marketlab/research/validation.py`, `run_validation()`:
- **Refuses to start** unless the instrument specification and costs, broker timezone, account and risk settings, all three periods (development, validation, holdout) and fixed acceptance criteria are all set. `python -m marketlab status` lists what is missing ("M5 validation readiness").
- **Walk-forward:** the development period is split into N chronological, equal-length windows (default 4; leftover days go to the first windows). The strategy is run on each window separately to show whether results are stable over time. Nothing is shuffled. The strategy has no fitting step, so these are out-of-sample stability checks rather than train/test refits.
- **Headline result = the validation period at base costs.** The verdict is judged on data the strategy was not developed on.
- **Cost sensitivity:** the validation period is re-run at every configured spread multiplier (at least 1.0, 1.5 and 2.0), plus one **zero-cost run labelled "comparison only"**, which never drives the verdict.
- **Parameter sensitivity:** one parameter at a time, on the **development period only**, over values the caller lists. There is no search for the best combination and no parameter run on the validation or holdout period. The results are shown, and they do not change the strategy.
- **Warm-up:** each window may receive up to `warmup_bars` earlier bars for indicators, never later bars. Proposals whose signal falls outside the window are dropped and counted.
- **Uncertainty:** a 95% percentile bootstrap interval for expectancy (R per trade) on the headline trades, with a fixed seed (20261222) and 10,000 resamples, so it is reproducible. It assumes trades are independent; that limitation is printed.
- **Verdict** (`check_criteria`), in this order:
  1. **INVALID** if the strategy version is not marked as owner-approved, or any run failed.
  2. **INCONCLUSIVE** if there are fewer trades than `min_trades`.
  3. **FAIL** if any fixed criterion is missed.
  4. **PASS** otherwise, worded as "historical result only".
- **Recording:** one summary experiment (with the verdict) plus one experiment per component run, all in the registry, so failed runs are recorded too. Text and HTML reports go to `reports/validation_<id>/`.
- **Two optional, stricter criteria** in `config/research.yaml`: `min_ci_lower_expectancy_r` (the bootstrap lower bound must reach this value) and `must_pass_at_spread_multiplier` (profit factor and expectancy must still meet the criteria at, for example, 1.5x spread). Both are `null` (not used) until the owner sets them before testing.

**Reason:** CLAUDE.md §13 and Rules 8, 9, 10 and 12. The validation period is used for the headline so the verdict is never judged on the data that shaped the strategy.

**Alternatives considered:** Rolling train/test walk-forward with refitting (no fitting step exists yet; can be added if an approved strategy has fitted parameters). Grid search (rejected; it is optimisation, which §13 warns against). Judging on the development period (rejected).

**Impact:** A verdict can only exist once an approved strategy (M3), a real processed dataset and all the owner inputs exist.

---

### Decision: Final holdout access needs a recorded grant — PROVISIONAL

**Date:** 2026-12-22

**Decision:**
- `open_final_holdout()` now returns a `HoldoutGrant`.
- `run_experiment()` refuses any date range touching the holdout unless it is given a grant that `verify_grant()` confirms. Confirmation needs a matching "accessed" event in the registry, and the holdout must not be marked contaminated.
- A holdout run must end inside the granted period. Warm-up bars before it are allowed.
- `run_final_holdout_evaluation()` is the only routine that opens the holdout. It requires the exact confirmation sentence, records the access, and runs the holdout at base costs and each stress multiplier.
- Once the holdout is marked contaminated, it refuses.

**Reason:** CLAUDE.md Rule 8 says the holdout must be protected in code, not by convention. A grant object that cannot be forged without a registry record makes accidental access impossible from validation code.

**Alternatives considered:** A boolean flag on `run_experiment` (rejected; too easy to pass by mistake).

**Impact:** `run_validation()` never receives the holdout: a test records the latest bar the strategy ever sees and checks that it falls before the holdout starts.

---

### Decision: Strategy reconstruction approved as MLH-1 (day trading); rules drafted by Claude

**Date:** 2026-12-22

**Decision:**
- The owner approved the reconstruction process from `docs/STRATEGY_DISCOVERY.md` §6 ("go ahead with MLH-1 reconstruction").
- When asked where the rules should come from, the owner chose to have **Claude draft a candidate** rather than describe their own method, with **day trading** as the first style.
- Claude drafted MLH-1 v0.1, a London opening-range breakout on M15 bars, in `docs/STRATEGY_RULES.md`. It is labelled as a new hypothesis, not EDGE, not the owner's method, and its public inspiration is cited.
- The document's status is DRAFT. **No signal code until the owner approves it.**

**Reason:** CLAUDE.md §2 and M3: a new strategy needs its own name and version, independent documentation, and owner approval before implementation.

**Alternatives considered:** The owner describing their own method (offered; not chosen). A questionnaire file (offered; not chosen).

**Impact:**
- M3 can start once the rules are approved.
- Rule R12 (time exit) needs a small extension to the M4 engine.
- Acceptance criteria must be fixed in `config/research.yaml` before the first backtest.

---

### Decision: MLH-1 v0.1 rules approved

**Date:** 2026-12-22

**Decision:**
- The owner approved `docs/STRATEGY_RULES.md` as written ("approved, go ahead with M3").
- The document's status changed to APPROVED and is now frozen. A test pins its SHA-256 hash, so any edit fails the suite until MLH-1 gets a new version and a decision record.
- `mlh1.strategy_under_test()` marks v0.1 as approved for M5.

**Reason:** CLAUDE.md M3: implement only a fully approved strategy, and never change an approved version silently.

**Alternatives considered:** None. This is the approval gate.

**Impact:** M3 implementation started.

---

### Decision: MLH-1 implementation details the rules left open — PROVISIONAL

**Date:** 2026-12-22

**Decision:**
1. **ATR(14)** is the simple mean of the last 14 true ranges, taken at the last opening-range bar (08:45 London). The first bar of the data has no previous close, so its true range is unknown (NaN), not estimated. If fewer than 15 bars precede 09:00, the day is skipped.
2. **Entry window start for non-default `range_minutes`:** the window opens when the range ends (`range_start + range_minutes`). With the default 60 minutes this is exactly R5's 09:00. With 30 minutes it is 08:30, and with 90 minutes it is 09:30, so the window never overlaps the range.
3. **Missing bars inside the entry window** are not filled in. The first available bar that closes outside the range is the signal.
4. **Breakouts are strict:** a close exactly at the range high or low is not a breakout. The R4 size filter skips only widths *below* the threshold; equal widths pass.
5. **Target reference:** R11 measures risk from the signal bar's close, which is a bid price. The backtest sizes longs from the ask (close + spread), so a long's *reported* planned reward:risk is slightly below 1.5. Shorts match. The rule itself is unchanged.
6. **Bars must be M15**, aligned to :00/:15/:30/:45, and never closer than 15 minutes apart. Otherwise the strategy refuses to run.
7. **DST:** all rule times are Europe/London clock times, converted through the IANA zone. They fall inside normal hours, so they are never skipped or repeated by a clock change.

**Reason:** The approved rules don't specify these details. Each choice is the simplest reading that keeps the default behaviour exactly as written and can't use future data.

**Alternatives considered:** Wilder-smoothed ATR (needs a long seed history and more assumptions). A fixed 09:00 window start for all `range_minutes` (would overlap a 90-minute range).

**Impact:** The owner should confirm these details. A change to any of them is a new version (v0.2).

---

### Decision: Time exit added to the backtest engine (extends M4)

**Date:** 2026-12-22

**Decision:**
- `TradeProposal` has an optional `exit_at` (UTC).
- A position still open is closed at the **open** of the first bar starting at or after `exit_at`, as a market order with slippage and spread. It is marked `time_exit`.
- A gap through the stop or target at that same open is handled first, using the existing conservative rules.
- If `exit_at` falls after the data ends, the end-of-data rule applies.
- A proposal whose entry bar is at or after `exit_at` is rejected with a reason.
- Metrics count `time_exits`, and reports list the assumption.
- Proposals without `exit_at` behave exactly as before.

**Reason:** MLH-1 rule R12 (close by 16:30 London).

**Alternatives considered:** Exiting at the close of the bar before `exit_at`. Rejected: the open of the exit bar is the first price available once the clock time is reached.

**Impact:** Five hand-calculated engine tests. All existing tests are unchanged and pass.

---

### Decision: `validate` command — PROVISIONAL

**Date:** 2026-12-22

**Decision:** `python -m marketlab validate DATASET` runs the full M5 validation for an approved strategy (default MLH-1) and prints the verdict, every criterion check and the report paths.
- **Readiness first:** if any input is missing it stops before reading any data (exit code 2).
- **Datasets:**
  - named by the id printed by `data process`, or by the CSV path in `data/processed/`;
  - the manifest must exist, and the file's SHA-256 must match the manifest, or the dataset is refused;
  - the timeframe must match the strategy (M15 for MLH-1);
  - error-flagged rows are refused unless `--exclude-error-rows` is given, and the exclusion is recorded.
- **Only directly processed datasets are accepted for now.** Resampled candles (for example M15 built from M1) are refused, because a policy for incomplete candles hasn't been agreed.
- **Parameter sensitivity** uses the strategy's documented grid. `--no-parameter-sensitivity` skips it.
- **Final holdout:** `--final-holdout` additionally needs the exact confirmation sentence and a `--reason`. It is recorded permanently, and `--confirm` without `--final-holdout` is refused.
- **Exit codes:** 0 = validation ran (whatever the verdict); 1 = data problem or refusal; 2 = configuration or not ready.
- `status` now lists the approved strategies.

**Reason:** The owner asked for a command so validation doesn't need Python code.

**Alternatives considered:**
- Accepting resampled datasets, by excluding incomplete candles and using the maximum spread. Deferred: it needs the owner's agreement.
- A separate holdout command. Rejected: one command with an explicit flag and confirmation is enough.

**Impact:** Once the inputs exist, a single command gives the research verdict.

---

### Decision: Fix — clean datasets loaded the flags column as numbers

**Date:** 2026-12-22

**Decision:** `load_processed_dataset()` now reads the `flags` column as text.
- In a dataset with no flagged rows, pandas read the empty column as numbers. Blanking it then raised a deprecation warning, and a future pandas release will turn that into an error.
- This was found by the first end-to-end test on a clean processed file. A regression test treats warnings as errors.

**Reason:** A clean dataset must never fail to load.

**Alternatives considered:** None.

**Impact:** No change to results. Flag handling is otherwise identical.

---

### Decision: Dashboard built before deployment — PROVISIONAL

**Date:** 2026-12-22

**Decision:** At the owner's request (deploy on `marketlab.kigalicoffeelab.online`, own VPS, password for the owner only, "first work on the interface"), a dashboard was built in `marketlab/ui/` using Streamlit, which CLAUDE.md §7 names as the presentation layer.
- **Read-only, presentation only.**
  - It shows status and readiness, datasets and their quality flags, every experiment (failed ones too), validation verdicts with their criteria checks, equity curves, reports, the strategy rules and the holdout log.
  - It calculates nothing (§9). Charts plot the balances the engine recorded.
  - The database is opened in SQLite read-only mode, and a missing database is never created.
  - Research is still run from the terminal.
- **Password:**
  - only a salted PBKDF2-SHA256 hash (600,000 iterations) is stored, in `MARKETLAB_UI_PASSWORD_HASH`: the git-ignored `.env` locally (owner-only permissions), or the server environment;
  - set with `python -m marketlab ui-password`, minimum 12 characters;
  - with no hash configured, the dashboard stays locked;
  - after 5 wrong attempts, the session is locked for 60 seconds.
- **Privacy:** Streamlit's usage statistics are turned off (`.streamlit/config.toml`), and the server listens on 127.0.0.1 only. On the VPS, a web server with HTTPS will sit in front of it.
- **Recording improvements made for the dashboard:**
  - each backtest now also writes `<experiment>.trades.csv`;
  - validation summaries now store the criteria checks behind the verdict.
- **New dependencies:** streamlit 1.69.0, plotly 7.2.0, python-dotenv 1.2.4, plus their sub-dependencies (pinned in `requirements.txt`). pandas and numpy are unchanged.

**Reason:** The owner's request. A read-only view keeps all calculations in the tested engine and keeps the server's attack surface small.

**Alternatives considered:**
- Running validations from the browser: not built, since it needs uploads, storage and more security work. It can be added if wanted.
- A login system with accounts: unnecessary for a single owner.
- Basic auth at the web server only: planned *in addition* at deployment, not instead.

**Impact:** `python -m marketlab ui` starts it locally. Deployment needs the VPS details. The planned approach: the dashboard and its results are copied to the server, and raw market data stays on the Mac.

---

### Decision: Dashboard deployment on the owner's VPS — PROVISIONAL

**Date:** 2026-12-22

**Decision:** With the owner's approval, deploy to `marketlab.kigalicoffeelab.online` on the owner's existing Ubuntu 24.04 VPS.
- **Existing setup kept:** the server's existing Caddy container (`kitchenlink-caddy`) already serves the owner's other sites. MarketLab gets one added block (`deploy/Caddyfile.marketlab`). The live Caddyfile is backed up, the new version validated, and Caddy reloaded only after the DNS record exists.
- **Isolation:**
  - the dashboard runs as a systemd service (`deploy/marketlab-dashboard.service`) under a dedicated `marketlab` system user with no login shell;
  - it listens only on the Docker bridge address (172.17.0.1:8501), which Caddy reaches through `host.docker.internal`, and is never directly reachable from the internet (checked);
  - its code and results are owned by root and only readable by the service, and the systemd sandboxing is on.
- **What goes to the server:**
  - code, via `deploy/deploy_dashboard.sh`: committed files only by default, never `.env`, data or logs;
  - results, via `deploy/publish_results.sh`: config, the experiment database, reports and dataset manifests;
  - **raw and processed market data never leave the Mac.**
- **Access:** the app password only, chosen by the owner. No second password at the web server.
- **The server address is never written into the repository:** the scripts take it as an argument.

**Reason:** The owner's request. Reusing the existing Caddy avoids a second web server fighting for ports 80/443, and doesn't disturb the other sites.

**Alternatives considered:**
- Running the host nginx: installed but not running, and ports 80/443 belong to Caddy.
- A separate Caddy container: it would conflict on ports 80/443.
- Basic auth at Caddy: offered, not chosen.

**Impact:**
- Anyone changing the shared Caddyfile must keep the MarketLab block.
- **Separate, still open:** the server allows root password logins, with about 4,800 failed bot attempts a day. The owner also logs in by password from several networks, so turning that off waits for the owner's confirmation.

### Decision: Guided dashboard with action buttons

**Date:** 2026-12-23

**Decision:** The dashboard gained a guided "Home" page with four steps, plus three action pages. "Add data" uploads an MT5 export, which goes into `data/raw/` read-only and is never replaced, then checks and prepares it. "Run a test" runs a validation. "Settings" shows in plain words what is still missing. The buttons call the same engine code as the command line: `marketlab/ui/actions.py` calls `marketlab/research/jobs.py`, which the `validate` command now uses too. The UI contains no calculations. The final holdout is deliberately not available in the dashboard; it stays a command-line step with its confirmation sentence. On the online server the buttons are switched off (`MARKETLAB_UI_ACTIONS=off` in the systemd unit), because that server only shows published results.

**Reason:** The owner asked for an easy interface instead of typing commands.

**Alternatives considered:** A separate JavaScript frontend. Rejected: it adds a second language and a build toolchain the owner would have to maintain, for no research benefit. Editing the settings files from forms was also left out for now, because rewriting the YAML would lose its explanatory comments and criteria changes must stay deliberate.

**Impact:** The dashboard is no longer read-only on the owner's computer. Added tests in `tests/test_ui/test_actions.py`; mutation checks on the online switch-off and on filename cleaning were caught.

### Decision: Account assumptions, research periods method and acceptance criteria fixed

**Date:** 2026-12-23

**Decision:** The owner approved:
- **Account:** a starting balance of 10,000 in the account currency, risking 1% per trade. The currency itself is set once the broker account details arrive.
- **Periods:** the owner's XAUUSD M15 export is split chronologically: the oldest 60% is development, the next 20% is validation, and the newest 20% is the final holdout. Exact dates are written once the data file is inspected, before any backtest.
- **Acceptance criteria (status fixed):** min_trades 100, min_profit_factor 1.2, min_expectancy_r 0.01 (the owner said "positive average profit per trade after costs"; the checks use at least, so the smallest clearly positive value is recorded), max_drawdown_percent 25.0. The optional criteria are left unused.

**Reason:** Rule 10 requires the criteria to be fixed before testing. The owner accepted the proposed starting values.

**Alternatives considered:** A larger minimum sample, and the optional bootstrap-interval and 1.5x-spread criteria. Not chosen for now; adding them later requires a recorded criteria change.

**Impact:** Validation remains blocked only by the broker specifications, the account currency, the broker timezone and the period dates. No backtest has been run.

### Decision: Broker specification for XAUUSD — JustMarkets, swap-free account

**Date:** 2026-12-23

**Decision:** `config/instruments.yaml` is filled in for JustMarkets (server JustMarkets-Demo, symbol XAUUSD.m, account currency USD), with status `user_provided`. Sources:
- Contract size 100, digits 2, lots 0.01–100 in steps of 0.01: the owner's Specification-window screenshots.
- Tick value 1.00 USD: derived from the window's "Forex" calculation mode (0.01 × 100). It isn't shown in the window.
- Commission none: assumed (third-party reviews describe Standard accounts as commission-free). The account type is still to be confirmed.
- Spread fixed at 26 points: measured from a 39-minute live tick export on 2026-12-23 at 18:00–18:39 UTC, where every tick was 26 points. This is an assumption, stress-tested at 1.5× and 2×.
- Slippage 5 points: a research assumption.
- Swap 0/0: the owner confirmed a swap-free (Islamic) account, and the window shows no swap rows.

An earlier screenshot from the MetaQuotes-Demo server was not used.

The code now treats a swap with both rates at zero as swap-free. Rollover day and time are then not required, and no swap is charged. A non-zero swap still requires them (tested).

**Reason:** These are the owner's chosen broker and account. Every value is labelled with where it came from.

**Alternatives considered:** HFM. The owner chose JustMarkets. The MetaQuotes-Demo values were rejected because they are not the owner's broker.

**Impact:** Contract maths and costs can be calculated. Still open: the broker server timezone (one reading shows UTC+2 in December; the daylight-saving behaviour will be checked from the M15 export), the research period dates, and confirmation of the account type and commission.

### Decision: Broker server timezone and research periods

**Date:** 2026-12-23

**Decision:**
- **Broker server timezone:** `broker_server_timezone: "Europe/Athens"`, which is UTC+2 in winter and UTC+3 in summer, on EU switch dates. The evidence is in `config/sessions.yaml`. A live clock reading gave UTC+2 in December. In the export, the daily first bar is at 01:00 server time all year, except between the US and EU clock changes, when it is at 00:00 (checked in March and October/November 2024–2025).
- **Data:** the owner's JustMarkets-Demo XAUUSD.m M15 export (2022-09-20 to 2026-12-23 server time, 100,756 bars) was imported read-only as dataset `XAUUSD_M15_d30afee46a_de720e04`. It has 0 error rows. The warnings (daily-break gaps and flagged outliers) are kept and only flagged.
- **Periods:** a 60/20/20 split by bars at whole UTC days, excluding the unfinished 2026-12-23:
  - development 2022-09-19 to 2025-04-09;
  - validation 2025-04-10 to 2026-02-16;
  - holdout 2026-02-17 to 2026-12-22.

  The periods were set before any backtest.

**Reason:** These are the owner's approved method and broker.

**Alternatives considered:** A fixed UTC+2 clock, or one following US daylight-saving rules. Both are rejected by the March/October pattern in the data.

**Impact:** All validation readiness checks pass. Note that the sample is about 4.25 years.

### Result: first MLH-1 v0.1 validation — FAIL

**Date:** 2026-12-23

**Result:** Validation summary `09490010b756410891427baddfb93fa2` on dataset `XAUUSD_M15_d30afee46a_de720e04` (JustMarkets) gave the verdict **FAIL**.
- **Validation period:** 177 trades, profit factor 0.89, expectancy −0.057R, net −960.43 USD on 10,000, max drawdown 18.7%. The 95% bootstrap interval for expectancy is −0.22R to +0.10R.
- **Without costs:** it still loses (profit factor 0.93), so the strategy shows no edge even before costs.
- **Walk-forward:** 1 of 4 development windows was positive.
- **Parameter sensitivity:** every variation was negative.
- **Holdout:** not accessed.

**Finding:** the `min_range_atr` filter (0.5) never removed a day. On this data the 08:00–09:00 range is at least 0.88× the M15 ATR(14) (median 2.1×), so the 0.25/0.5/0.75 variations were identical. The filter is ineffective as specified; changing it would be a new version (MLH-1 v0.2) needing owner approval.

**Impact:** M5 decision point reached. Results were published to the online dashboard. Nothing further is done without the owner's decision.

### Decision: MLH-2 v0.1 rules approved and implemented

**Date:** 2026-12-23

**Decision:** The owner approved `docs/STRATEGY_RULES_MLH2.md` as written ("approved, build and test MLH-2"). It is now frozen; a test pins its sha256 `5bd2a3f6…31de6`. The strategy is implemented in `marketlab/strategies/mlh2.py`, with daily bars in `marketlab/analysis/daily.py` (trading day ends 17:00 America/New_York; completed days only). It is registered in `APPROVED_STRATEGIES`, and the dashboard's Run page now has a strategy selector.

Implementation details the rules left open:
- `signal_time` is the open time of the 07:45 London bar (the engine's convention). The information cut-off is that bar's close (08:00).
- The warm-up is (minimum completed days + 2) × 96 bars × 1.5.

**Reason:** This is hypothesis 2 on this dataset. It was written from the general time-series-momentum idea, not from MLH-1's trades.

**Tests:** 15 strategy tests (day boundary in winter and summer, hand-calculated true range and stop, 21-day minimum, missing signal bar, no look-ahead from future bars or from the unfinished day, engine integration, frozen rules) and a validate end-to-end test. Mutation checks were caught for using the unfinished day, a wrong stop distance and a relaxed day minimum.

### Result: first MLH-2 v0.1 validation — PASS (weak)

**Date:** 2026-12-23

**Result:** Validation summary `d37f84b1f7d54b4fa846e7034f32481d` on dataset `XAUUSD_M15_d30afee46a_de720e04` gave the verdict **PASS**: every fixed criterion was met in the validation period.
- **Validation period:** 193 trades, profit factor 1.25 (1.21 at 2× spread), expectancy +0.043R, net +587 USD on 10,000, max drawdown 3.7%.
- **Holdout:** not accessed.

**Weaknesses recorded with the verdict:**
- The 95% bootstrap interval for expectancy is −0.020R to +0.105R. It includes zero.
- The development period (2022-09 to 2025-04, 638 trades) lost: profit factor 0.94, −599 USD.
- Walk-forward: only 2 of 4 windows were positive.
- Parameter sensitivity on development: 7 of 8 variations were negative.
- In both periods, all of the profit came from long trades during gold's rise (validation: longs +805, shorts −218). This is consistent with a market-phase effect rather than a robust edge.
- This is hypothesis 2 tested on the same data.

**Impact:** M5 decision point. The final holdout may be opened once, by the owner's decision, through the CLI with the confirmation sentence. Nothing further is done without the owner's decision.

### Result: MLH-2 v0.1 final holdout evaluation — INCONCLUSIVE (holdout now used)

**Date:** 2026-12-23

**Result:** The owner requested the one-time final evaluation ("open the final holdout for MLH-2"). It ran through the CLI with the confirmation sentence: holdout event 1, summary `3813b5b72382479fa4958d26a10bbaaf`, holdout 2026-02-17 to 2026-12-22. The verdict is **INCONCLUSIVE**: 91 trades against the fixed minimum of 100.
- **Other criteria:** profit factor 1.43, expectancy +0.067R, net +531 USD, max drawdown 1.7%.
- **Uncertainty:** the 95% bootstrap interval for expectancy is −0.028R to +0.164R. It includes zero.
- **Direction:** shorts made +575 USD and longs lost −44 USD. That is the opposite of the validation period, where all the profit came from longs.

**Why so few trades:** 129 proposals were rejected. The rejection reasons are not stored in the experiment record. The likely cause was checked using only pre-holdout data, not by re-reading the holdout: the minimum-lot sizing limit in `marketlab/risk/sizing.py`. MLH-2's stop is 1 × daily ATR. When daily ATR exceeds 100 USD, even 0.01 lot (1 USD per 1.00 move) risks more than 1% of 10,000, so the trade is refused rather than over-risked. Daily ATR rose from about 92 in January 2026 to about 276 in February 2026, and 28 validation-period days were already refused for this reason. The trades taken are therefore a volatility-filtered subset.

**Consequences:**
- The holdout has been used. Any change made after this result (to the account size, the risk or the stop) would be shaped by it and must not be judged on this holdout again (Rule 8). A future final evaluation needs new, independent data: for example, forward data from 2026-12-23 onward.
- Follow-up: store rejection reasons in experiment records, so this kind of question can be answered without re-reading data.

### Decision: MLH-3 v0.1 rules approved and implemented; holdout replaced with future data

**Date:** 2026-12-23

**Decision:**
- **Rules:** the owner approved `docs/STRATEGY_RULES_MLH3.md` as written ("approved, build and test MLH-3"). It is now frozen; a test pins its sha256 `f4404d8e…c271f`. The strategy is implemented in `marketlab/strategies/mlh3.py` and registered.
- **Holdout replaced:** the owner also approved the new holdout of **2026-12-23 to 2027-06-30** (future data). The old holdout (2026-02-17 to 2026-12-22) was recorded in the database as holdout event 2 (`contaminated`), with the reason "retired: seen in the MLH-2 final evaluation, MLH-3 designed afterwards; MLH-2 not changed". It is not used to judge MLH-3 or later strategies. Validation only uses the development and validation periods, so the retired period is never read by it.

Implementation details the rules left open:
- The failure window ("break bar plus the next 3 bars") is measured in time (3 × 15 minutes after the break bar's open), so data gaps can't stretch it.
- If both sides signal on the same bar, the day is skipped, because the order inside the bar is unknown.
- PDH/PDL come from the last trading day completed before 08:00 London.
- Warm-up is 4 × 96 bars.

**Before testing:** a structure-only count on development data (signals, not results) showed signals on about 44% of days. The validation period may therefore have fewer than 100 trades. This is a known risk listed in the rules.

**Tests:** 16 strategy tests and a validate end-to-end test. Mutation checks were caught for using the unfinished day, for no failure deadline and for allowing both sides on one bar. A fourth mutation (stop taken from the signal bar only) was missed at first. A test where the break bar holds the extreme was added, and it now catches it.

**Impact:** This is hypothesis 3 on this dataset.

### Result: first MLH-3 v0.1 validation — INCONCLUSIVE (losing)

**Date:** 2026-12-23

**Result:** Validation summary `960f1d3507ee4ff689480154bfaf2bce` gave the verdict **INCONCLUSIVE**: only 73 validation trades against the fixed minimum of 100.
- **Validation period:** the other criteria also failed. Profit factor 0.78, expectancy −0.138R, net −955 USD, max drawdown 15.9%. The 95% bootstrap interval for expectancy is −0.40R to +0.13R.
- **Development period:** lost too (285 trades, profit factor 0.89, −1,554 USD).
- **Without costs:** it loses even with zero costs (profit factor 0.86).
- **Walk-forward:** 2 of 4 windows were positive.
- **No trades were rejected for sizing.** The tight stops worked as intended.
- **Parameter sensitivity on development:** 7 of 8 variations were negative. One (reward_risk = 2.0) was positive. It is not adopted: picking it after seeing results would be fitting, and would be a new version judged on new data.
- **Holdout:** not accessed. The new holdout is future data.

**Impact:** M5 decision point. No evidence of an edge.

### Decision: MarketLab becomes a usable application; the server is the main workspace

**Date:** 2026-12-24

**Decision:** On the owner's instruction ("audit the deployed application and turn it into a usable product"), the Streamlit interface was rebuilt around ten pages: Dashboard, Datasets, Import data, Strategies, Backtest, Validation, Results, Experiments, Settings and Holdout log. Streamlit was kept: the problems were information design and missing workflows, not the framework. The UI still contains no core calculation; new logic lives in tested modules:
- `marketlab/data/importer.py`: guided import (format detection, column mapping, preview, a whole-file check that stores nothing, import, append-only import history in `data/import_history.jsonl`). Failed attempts are logged too, without server paths.
- `marketlab/research/jobs.py`: `run_single_backtest`. An approved strategy runs exactly as approved, on a chosen period, with chosen capital and risk (0–10%). Costs can only be made harsher than configured (spread × 1–5, slippage ≥ configured), and changed costs are labelled `stress_test`. The holdout is refused, and so are dates outside the dataset. It gets no verdict.
- `marketlab/research/catalog.py`: readable experiment names and grouping.
- `marketlab/research/datasets.py`: coverage and suitability checks.
- `marketlab/backtest/metrics.py`: `equity_and_drawdown`, the same definition as `max_drawdown`.
- `marketlab/strategies/library.py`: plain-English strategy cards. They summarise the frozen rules documents and read parameter values from the code.
- Validation runs now record their evaluated window (`data_info.evaluated_window`), so the tested period can be shown without warm-up bars.

**Server:**
- The server is now where research runs (`MARKETLAB_UI_ACTIONS=on`). Data, the database and reports are written to `/var/lib/marketlab` (the systemd unit sets `MARKETLAB_DATA_ROOT`, `MARKETLAB_DB_PATH` and `MARKETLAB_REPORT_DIR`), the unit's only writable path. Code and `config/` stay root-owned and read-only.
- Deploys no longer carry `db`, `reports`, `data` or `config` over from the old app folder; config now comes from the commit.
- `deploy/publish_results.sh` was removed: copying the Mac's database over the server's would erase online research. It is replaced by `deploy/seed_server_state.sh`, a one-time copy that refuses if the server already has a database.
- Without git, the registry records the deployed `REVISION` as the code version, and an `-uncommitted` revision as dirty.

**Audit findings that shaped this:**
- **Repeated experiment rows:** they were legitimate, not duplicate writes. One validation writes a summary plus one row per run: 4 walk-forward folds, the full development period, 4 validation cost scenarios, and 8–10 sensitivity runs. That is 19–20 rows each, 58 in total including the 2-row holdout. They are now grouped into 4 experiments with readable names; ids stay in the detail view.
- **MLH-1 identity:** a separately approved MarketLab hypothesis (2026-12-22, "MLH-1 v0.1 rules approved"). It is not EDGE v2.1 and is not presented as it. EDGE v2.1 now appears in the library as "not available: rules could not be recovered", with no rules.
- **Strategy rules page:** it only ever showed MLH-1's rules; now each strategy shows its own document.
- **File names without an extension:** MT5 wrote the owner's real export with no extension, and the old upload check refused such names. They are now accepted, and real extensions other than .csv/.txt are still refused. The test that expected refusal was changed to match.

**Single user:** there is one password and no user accounts. "Files belonging to other accounts" therefore doesn't apply yet. Uploaded files are not served back by URL, and error messages hide server folder names.

**Alternatives considered:** a framework migration (rejected: no demonstrated need); keeping the server read-only with publishing from the Mac (rejected: the owner wants to work online, and two writable copies of one append-only registry would diverge).

**Impact:** The local copy is now for development. Research done in the browser stays on the server. The final holdout remains a command-line step.

### Decision: Daily backups of the server workspace

**Date:** 2026-12-24

**Decision:** On the owner's instruction, a systemd timer (`deploy/marketlab-backup.timer`, daily 03:30 server time, catch-up after downtime) runs `deploy/backup_state.sh`. It writes one archive per day to `/var/backups/marketlab/` (root-only, mode 0600). The archive holds:
- a consistent snapshot of the experiment database (SQLite backup API, safe while the app runs);
- `data/`: original exports, processed datasets, manifests and the import history;
- `reports/`;
- a SHA-256 checksum file.

A backup is kept only if the snapshot passes SQLite's integrity check and the archive lists cleanly; a failed run leaves no file and the unit fails visibly. Pruning removes backups older than 30 days but always keeps the newest 7. `deploy/deploy_dashboard.sh` installs and enables the timer. `deploy/fetch_backup.sh` copies the newest backup to the Mac and verifies its checksum.

**Verified on the server (2026-12-24):** a dry run against the live folder into a temporary folder gave a 6.9 MB archive with a valid checksum. Restoring it gave a database that opens with all 76 experiment records, and the raw export's hash is identical to the live file. A pruning test with 9 backups older than 30 days plus newer ones kept exactly the newest 7.

**Alternatives considered:** a paid off-site backup service (rejected: zero budget); backups only on the Mac (rejected: they depend on the Mac being on). Server backups don't survive loss of the server, so the periodic off-server copy is the owner's step.

**Impact:** The research history, which the registry never deletes, now also survives disk mistakes and bad restores, within the retention window.

### Decision: Scope extended to research intelligence, live monitoring and trade preparation (staged)

**Date:** 2026-12-24

**Decision:** The owner gave fresh written scope ("New core vision: MarketLab as an intelligent trading research and trade-preparation system", plus JustMarkets and UI-quality requirements). It covers:
- research intelligence;
- experimental strategy versions;
- improvement proposals;
- live XAUUSD market data and analysis;
- trade-opportunity detection;
- position sizing and trade preparation;
- manual trade recording;
- analysis of actual outcomes.

`CLAUDE.md` §4 and §15 list live feeds, automated strategy modification and autonomous strategy discovery as needing "fresh written scope and approval". This message is that written scope. It is built in the owner's nine stages, each tested before the next. Unchanged:
- no automatic order execution and no broker connection for execution;
- research never silently changes an approved strategy;
- the holdout stays protected.

Rules carried into the later stages:
- **Experimental versions:** MarketLab may formulate and test an experimental version itself. It must:
  - be a separate, newly named version with its change and reason recorded;
  - be discovered on development-period data only and judged out-of-sample on the validation period;
  - never touch the final holdout;
  - count, in reports, every candidate tried on the same validation period, because trying many candidates there wears it out.

  Only the owner promotes a version to approved.
- **The 80% win-rate objective** is investigated, not targeted. A strategy is judged by its fixed criteria (profit factor, expectancy, drawdown, sample size), and win rate is always shown next to the win rate needed to break even. A high win rate made of small wins and large losses can still lose money.
- **Live data:** the source and its cost are investigated and put to the owner before anything is connected. The MT5 Python package works only on Windows, so a Mac or Linux setup needs a bridge or another source. Live data is labelled live, carries its last-update time, and stops opportunities when stale.

**Impact:** `CLAUDE.md` is not edited; this entry records the scope change, as `CLAUDE.md` requires.

### Decision: Stage 1 — research intelligence (market conditions, scoreboard, findings)

**Date:** 2026-12-24

**Decision:** A new "Insights" page, backed by `marketlab/research/conditions.py` and `marketlab/research/insights.py`.
- **Conditions at entry:** each trade is labelled from daily bars complete before its decision, with no look-ahead (tested, including a mutation check):
  - **Trend alignment:** (last close − 20-day average) ÷ daily ATR(14), relative to the trade's direction. "Strong" means at least 1 ATR.
  - **Volatility:** today's ATR(14) compared with the previous 250 days, in thirds. At least 60 days of history are needed.
  - **Weekday and entry hour,** on the London clock. Sessions are not configured, so none are assumed.

  The thresholds were fixed in code before the analysis ran.
- **Discovery data:** development-period runs only.
- **Findings** need at least 30 trades and a **99%** bootstrap range for average R that excludes zero. The stricter level is used because about 20 conditions are checked per strategy. Other differences of at least 0.05 R are shown as "leanings (not proven)" and never acted on. Each weakness becomes a proposed experiment: "skip this condition", with a test plan. Its in-sample effect is labelled as the reason for the idea, not as evidence.
- **Scoreboard:** each strategy's latest validation, measured on the validation period at base costs. It shows every metric the owner listed, plus total costs and the **break-even win rate**, |avg loss| ÷ (avg win + |avg loss|).
- **Also on the page:** winners versus losers (results, R, holding time, exits, R distribution) and a glossary of plain-English terms.

**First result (2026-12-24):** no market condition gives a reliable finding for MLH-1, MLH-2 or MLH-3. Every 95% range crosses zero, so no improvement is proposed. Changing a strategy on this evidence would be fitting it to the past. MLH-2 wins 54.9% of validation trades against a break-even of 49.4%, which is why it is profitable.


---

### Decision: Stage 2 — experimental strategy versions and side-by-side comparison

**Date:** 2026-12-24

**Decision:** An idea for improving an approved strategy is tested as a separate, permanently recorded **experimental version**. The approved original never changes. Built in `marketlab/research/experimental.py`, two new registry tables, and a new "Strategy versions" page.
- **Record:** table `strategy_versions` holds what changed, why, and the evidence the idea came from. The id looks like `MLH-2 v0.1-x1`: the base version plus `-xN`, numbered automatically. Database triggers forbid editing or deleting a version. Table `strategy_version_events` holds what happened next (validated, approved, rejected, keep researching), also append-only.
- **Only two kinds of change**, both mechanical, so no rule is invented:
  - **skip_condition:** the original's trades minus those taken in a named market condition. These are the Stage 1 conditions (trend alignment, volatility, weekday, entry hour), labelled from completed daily bars at the decision moment, the signal bar's close. Tests check that no future bar is used, including the last bar of an unfinished day. They also check that the warm-up gives the same labels as the full data.
  - **parameters:** the original rules with new values for existing parameters, checked by the strategy's own parameter rules.
- **Same test as the original:** the same `run_validation`, data, periods, costs and fixed criteria. The result is labelled EXPERIMENTAL in the database (`validation_status`), the summary (`experimental_version`), the report and the dashboard. The verdict reasons always say that development-period runs are in-sample when the change was found on development data.
- **Holdout barrier:** `run_final_holdout_evaluation` now refuses **any** unapproved strategy *before* the holdout is opened. Previously it opened the holdout and then returned INVALID, so a refused attempt would have used the holdout up. An experimental version counts as approved only after an `approved` event, and the code allows approval only after a recorded validation.
- **Owner decisions only on the dashboard:** the command line can create and validate versions (`python -m marketlab version create|list`, `validate --version-id`) but has no decision command, so only the owner can approve.
- **Validation-period wear:** each version judged on the validation period is counted, and from the second one onwards the dashboard says that every extra try raises the chance of a lucky pass.
- **Comparison:** original against version on the validation period at base and 2× spread, and on the development period, which is marked in-sample. It shows trades, win rate, profit factor, average R, net profit, worst drawdown, verdict, walk-forward windows and an overlaid return curve. The Insights scoreboard marks experimental rows.

**Reason:** The owner's vision (2026-12-24): improvements need "a new strategy version, a record of what changed, a reason, the experiments supporting it, performance comparisons, out-of-sample validation", and the original and experimental versions must be visible separately.

**Alternatives considered:**
- Editing parameters of the approved strategy in place: refused by CLAUDE.md ("do not modify an approved strategy version silently").
- Free-form rule changes: these would be invented rules with no tests, so they need the normal M3 route (written rules, approval, tests).
- Judging experimental versions as INVALID because they are unapproved: that would give no usable evidence. Instead they are judged on the criteria and kept away from the holdout.

**Impact:**
- `StrategyUnderTest` gains `experimental` and `definition`.
- Registry schema: two new tables, created automatically on an existing database; existing tables are unchanged.
- New page "Strategy versions", with links from the Strategies page.

**Limitations:**
- Weekday and hour filters read the planned entry (signal close), not the actual fill bar, which can differ after a gap.
- Each version uses up some of the validation period's independence; this can't be avoided, only counted and shown.

**First result (2026-12-24, server workspace):** `MLH-2 v0.1-x1`, "MLH-2 without strong-trend trades", was recorded *before* it was tested. Its evidence was the Stage 1 leaning on the development period: 344 strong-trend trades averaging −0.041 R, with a 95% range of −0.097 to +0.015, which crosses zero. Validation summary `d050d2f3e4644ef591048c0478953b37`, same dataset and settings as the original:

| | MLH-2 v0.1 (original) | v0.1-x1 (experimental) |
|---|---|---|
| Development period, in-sample: net / profit factor / positive walk-forward windows | −598.80 USD / 0.94 / 2 of 4 | +502.78 USD / 1.11 / 4 of 4 |
| Validation period, out-of-sample: trades / win rate / profit factor / R per trade / net | 193 / 54.9% / 1.25 / +0.04 / +587.25 USD | 91 / 53.8% / 1.05 / +0.01 / +58.92 USD |
| Verdict | PASS | INCONCLUSIVE (91 trades, below 100; profit factor below 1.2) |

The change looked like a large improvement on the data it was found on and made things worse on data it hadn't seen. That is the textbook sign of fitting noise. The original stays as it is. The owner's decision on the version is pending.

---

### Decision: Stage 3 — research improvement proposals with a fixed success rule and a track record

**Date:** 2026-12-24

**Decision:** A new "Improvement ideas" page, backed by `marketlab/research/proposals.py`. It lists every testable idea that the recorded development-period evidence suggests, and turns one into an experimental version (Stage 2) only when the owner clicks.
- **Sources:**
  - **Market conditions** (Stage 1 labels). A condition qualifies if its trades averaged below zero, it has at least 30 trades, at least 30 trades remain without it, and the rest averaged at least 0.05 R more. The labels "No trend data yet" and "Not enough history" are excluded, because they mean too little history, not a market state.
  - **Parameter sensitivity.** A run from the validation's sensitivity grid qualifies if it averaged at least 0.05 R more than the approved value on the development period, with at least 30 trades. The value is matched against the strategy's own grid, never read from free text.
- **Labels:**
  - **Supported by evidence:** the condition is a Stage 1 finding, meaning its 99% range lies wholly below zero.
  - **Exploratory lead:** everything else. Parameter ideas are always exploratory, because the best of several nearby values looks good partly by chance; the number of values tried is shown.
  - Ranking: supported first, then by the in-sample gain per trade.
- **Success rule, fixed before any test:** an idea holds up only if, on the validation period at base costs, its average R per trade is higher than the original's *and* it has at least the minimum trade count from `config/research.yaml`. It must also be comparable: same dataset and window. The rule is stored in the version's evidence when the idea is turned into a version, so it can't be changed after seeing results.
- **Track record:** for every experimental version, held up / didn't / not judged yet, with the original's and the version's R per trade. The page calls this the honest base rate for trusting the next idea.
- **Decisions:**
  - An idea is turned into a version at most once. A version created by hand with the same change is recognised as the same idea, through a stable key.
  - Dismissals and reopenings need a note and are kept in a new append-only table, `proposal_events`.
  - Every idea card shows how many versions the validation period has already judged.

**Reason:** This is stage 3 of the owner's vision, "research improvement proposals". Stage 1 proposed ideas only from findings, and none exist, which left the owner with nothing testable and no sense of how often ideas work. Listing leads as clearly labelled leads, with a fixed success rule and a visible track record, lets research move forward without presenting weak evidence as strong.

**Alternatives considered:**
- Testing ideas automatically: rejected. Every test reuses the validation period, so the owner decides which ideas are worth that.
- Searching parameter values beyond the approved sensitivity grid: rejected. That would be optimisation, which CLAUDE.md §13 rules out.
- A looser success rule, such as "not worse": rejected. An improvement must improve.

**Impact:**
- Registry: new `proposal_events` table, created automatically.
- New page between Insights and Backtest. Insights links to it.

**Track record at adoption:** 1 idea tested (`MLH-2 v0.1-x1`), 0 held up.

---

### Decision: Stage 4 — live XAUUSD prices from the owner's own MT5 terminal

**Date:** 2026-12-24

**Decision:** The owner chose this source on 2026-12-24 from three options, shown with their costs:
- **MT5 on the Mac (chosen):** free, exact JustMarkets prices, no new login anywhere.
- **MT5 on the server under Wine:** 24/7, but it needs a broker login on the server.
- **A free price API such as Twelve Data:** not JustMarkets prices, and it is unconfirmed whether gold is in the free tier.

MetaApi was not offered: it needs broker credentials held by a third party, which runs against CLAUDE.md Rule 11.

How it works:
- **MT5 script** `deploy/mt5/MarketLabFeed.mq5`, run in the owner's MT5:
  - every 5 s it sends the bid/ask with the broker's server time and the latest *completed* M15 bars; the first delivery sends about two weeks of bars;
  - it contains no trading functions and sends no account details.
- **Receiver** `marketlab/live/receiver.py`, service `marketlab-feed`:
  - Python standard library only, listening on 172.17.0.1:8502; Caddy forwards `/feed/*` only;
  - every request needs the **feed key**, compared in constant time;
  - limits: 120 requests a minute, 512 KB per message, and a one-minute lockout after 10 wrong keys;
  - it can only store prices.
- **Feed key** `marketlab/live/key.py`:
  - created on the dashboard, behind the password, and shown once; only its SHA-256 hash is stored (`live/feed_key.json`, mode 600);
  - a new key disables the old one;
  - it is not a broker credential, and it never passes through Claude.
- **Checks and storage** `marketlab/live/feed.py`, in a separate database `live/live.sqlite`, so research records are untouched:
  - bar times are converted with the configured broker timezone, using the same function as the importer. Bars in a daylight-saving gap or overlap are refused, not guessed;
  - only completed bars are accepted. Each bar's prices are checked (low ≤ open/close ≤ high, all above zero) and its time must fall on a 15-minute boundary;
  - a stored bar is never changed or deleted (database triggers); a different later copy is recorded as a conflict;
  - every delivery is logged with its receive time.
- **Freshness:** LIVE only while the last delivery is at most 60 s old, otherwise STALE. `FeedStatus.usable` is the gate later stages must use, so nothing live runs on stale data.
- **Agreement check:** live bars are compared with the latest imported M15 dataset on shared times, to within half a tick. This proves the feed, its clock conversion and the research data are the same prices.
- **Page** "Live market": status (refreshing every 10 s), bid/ask/spread, a 3-day M15 chart, the agreement check, step-by-step MT5 setup, the script download and the feed key.
- **Backups:** the daily backup now also snapshots `live/live.sqlite` and the key's hash.

**Reason:** This is stage 4 of the owner's vision. The strategies were researched on JustMarkets bars, so a different feed could produce signals the broker would not, and the agreement check makes that testable rather than assumed.

**Limitations:**
- Live only while the Mac is awake and MT5 is running.
- The script was written for MT5 but **could not be compiled here** (no MetaEditor on this machine). Its message format is tested by a test that builds messages the same way.
- WebRequest has to be allowed for the site in MT5's options.

**Impact:**
- New package `marketlab/live`, a new systemd service, a `/feed/*` route in the shared Caddyfile (the marketlab block only), and a new state folder `/var/lib/marketlab/live`.
- No broker connection for execution, and no orders.

---

### Decision: Stage 5 — live market analysis in the research's own terms

**Date:** 2026-12-24

**Decision:** A new "Market analysis" page, backed by `marketlab/live/analysis.py`.
- **One price history:** the latest imported M15 dataset continued by live bars from the MT5 feed. Where both have a bar, the research copy is used, since the agreement check shows they match. A gap between them is reported with its start and end and never filled.
- **Snapshot of the moment, using exactly the Stage 1 definitions:**
  - trend = (last completed daily close − 20-day average) ÷ daily ATR(14), "strong" at 1 ATR or more;
  - volatility percentile against the previous 250 days, in thirds;
  - weekday and hour on the London clock.

  Only bars complete at that moment are used. Trend and volatility come from completed days only (a day ends at 17:00 New York). "Today so far" (open, range in ATRs, last price) is shown separately and labelled unfinished. Tests cover a later-price collapse, a crash of the unfinished day, a bar still forming, and every trend wording, all mutation-checked.
- **Research context:** for each approved strategy, its development-period trades taken in the same condition as now. The trend condition is like-for-like by direction ("if buying now" counts past longs only). Each row shows the trade count, win rate, average R, 95% range and an evidence note ("too few trades", "range crosses zero").
- **Freshness:** when the feed is not LIVE, the page says "Not live" and describes the market as of the newest bar available. It never presents old figures as current.
- **Small addition to Stage 1:** `conditions.daily_context` also returns the close, 20-day average and ATR it already computed. Existing outputs are unchanged and tested.

**Reason:** This is stage 5 of the owner's vision, "live market analysis". Describing today in the research's own terms is what makes the research usable live, and it keeps stage 6 (opportunities) honest: a condition the research knows little about is shown as such.

**Not included:** no signals, entries, stops or advice; those are stage 6, from LIVE data only.

### Decision: The agreement check sets apart a research file's unfinished last bar

**Date:** 2026-12-24

**Decision:** The Live market agreement check failed on the first real connection: 941 of 942 shared bars matched to the cent. The one mismatch was the research dataset's own last bar (23 Dec 18:45 UTC, 20:45 server time). Both copies had the same open, high and low, but the close differed (live 3606.45 against research 3606.26), and the research copy had 1,290 ticks against the live feed's 2,439. So the MT5 export was made while that candle was still forming. The feed and its clock conversion were correct.

`feed.agreement` now treats one case separately. If the dataset's **last** bar has the same open as the live bar, and a high-low range inside the finished live bar's range (the shape a candle has part-way through forming), that bar is reported as `unfinished_last`. It is shown on the page with both closes, and it is left out of the match count and the largest difference. Every other bar must still agree to within half a tick, or the check fails. A lookalike anywhere other than the file's last bar still fails, as does a last bar with a different open or a wider range. All of these are tested, and the guards are mutation-checked (6 of 6 caught).

**Reason:** This is an honest difference, not a broken feed. Calling it FAIL pointed the owner at the timezone and the symbol, which were both right. Hiding it would also be wrong, so it is stated on the page.

**Impact on research data:** the dataset `XAUUSD_M15_d30afee46a_de720e04` contains one unfinished final bar, and past backtests read it as a normal bar. Its effect is limited to anything that used the dataset's final bar, which is at most one 15-minute candle at the very end. The raw file is unchanged (Rule 1). A future import should be exported after the last candle has closed, or have its final bar treated as unconfirmed.

**Alternatives considered:** dropping the last bar of every dataset (rejected: it would silently remove data), or comparing tick volume (not possible, because the processed bars do not carry it).

### Decision: Stage 6 — trade opportunities from live data, recorded blind; live results withheld

**Date:** 2026-12-24

**Decision:** A new "Trade opportunities" page backed by `marketlab/live/opportunities.py`, with `marketlab/live/scanner.py` gathering its inputs, plus a server timer that runs the same scan every minute.
- **Live data only, behind three checks.** The MT5 feed must be LIVE, the agreement check must pass, and no bars may be missing between the imported history and the live bars. If any check fails, the page says which one and states that nothing shown is an opportunity.
- **The strategies' own rules, unchanged.** Each approved strategy's frozen `generate` runs with its frozen default parameters on the imported history continued by live bars. Only signals whose signal bar came from the live feed are kept. A strategy is never given a bar that has not closed. Experimental versions are never scanned.
- **Timing.** A signal is known when its bar closes, and the research enters at the next bar's open, which is the same moment. Each opportunity shows one of three states:
  - ENTRY NOW: within the 15 minutes after the signal bar closes;
  - ENTRY PASSED: entering later is not what was tested;
  - ENDED: the strategy's time exit has passed.
- **Research standing on every card.** The final holdout verdict, where one exists, outranks the validation verdict. Only PASS counts as research support. Today: MLH-1 FAIL (validation), MLH-2 INCONCLUSIVE (final holdout), MLH-3 INCONCLUSIVE (validation). So a banner says that no approved strategy has passed and that the signals are not recommendations.
- **Blind, append-only record.** `marketlab-opportunities.timer` scans every minute, whether or not anyone has the page open. Each opportunity is kept once, from the first minute it was seen, together with that moment, the data-check result and the research verdict at that time. Database triggers refuse any change or deletion. This makes the record impossible to cherry-pick for stages 8 and 9.
- **No live results.** The page shows no win/loss outcome for any live opportunity. It also shows no position size (stage 7) and places no order.

**The live period is the forward holdout (owner decision, 2026-12-24).** The reserved final holdout, **2026-12-23 to 2027-06-30**, is exactly the live period. The owner chose to treat it as a forward test, answering "treat live as the forward test" to the choice between that and setting a different holdout. What follows from this:
- Live signals may be watched as they happen.
- Strategy rules stay frozen, every signal is recorded blind, and no running scoreboard of live results is shown.
- The holdout is judged once, at the end, by the final evaluation.
- If any strategy is changed after watching the live period, that is recorded as a holdout event (CLAUDE.md Rule 8), and the changed version needs a new, independent holdout for its final evaluation.

**Tests:** 10 module tests and 1 page test:
- every data check;
- holdout-over-validation standing;
- signals on live bars only;
- no unclosed bar given to a strategy;
- old signals not shown;
- exact state boundaries;
- the first sighting kept and the record append-only;
- every opportunity recorded even when checks fail;
- the real MLH-2 rules finding a live signal, with identical results when history is cut off at that moment.

13 of 13 mutation checks were caught.

**Data check:** on the real data of 24 Dec 2026, the scan finds MLH-2 SELL (signal bar 07:45 UTC, stop 3749.61, time exit 16:30) and MLH-1 BUY (signal bar 09:00 UTC, stop 3650.99, target 3671.94).

### Decision: Stage 7 — position sizing and trade preparation (an MT5 ticket, never an order)

**Date:** 2026-12-24

**Decision:** The Trade opportunities page gains a "Prepare a trade" section, backed by `marketlab/live/preparation.py`. The owner picks an opportunity, types the account balance as MT5 shows it, and chooses a risk percentage. The result is an exact MT5 ticket: symbol XAUUSD.m, side, volume, stop loss, take profit (or none), and the time to close the trade by hand at the strategy's time exit.
- **Size:** the existing tested sizer (`marketlab/risk/sizing.py`) with the configured XAUUSD.m contract (0.01 worth 1 USD per lot). It always rounds down to the 0.01 volume step, refuses below the minimum lot, and caps at the maximum lot.
- **Prices:** the expected fill is the live ask plus slippage for a buy, and the live bid minus slippage for a sell. The estimated loss at the stop includes stop slippage and commission; the profit at the target includes commission, with no slippage on a limit order. Each cost shows its source category. The research sized from the signal close; here the size comes from the live price, so the money at risk stays at the chosen percentage. Both prices are shown.
- **Refusals,** matching the backtest's own rejections. A ticket is refused:
  - outside ENTRY NOW;
  - if any live-data check fails, or there is no fresh quote;
  - if risk is 0% or more than the configured 1% per trade;
  - if no balance is entered;
  - if the price has already reached the stop or target (checked against the bid for a buy and the ask for a sell, which is how MT5 triggers them and how the backtest checks them);
  - below the minimum lot.

  A refused ticket is still shown, marked "Preview only", so the owner can learn the screen, but it cannot be saved. When the price has already passed the stop, no size or money figure is shown, because the stop distance would be measured the wrong way.
- **Saving:** a usable ticket can be saved to an append-only table (`trade_preparations` in `live.sqlite`, included in the daily backup) so stage 8 can link the real trade to it. Saving sends nothing to MT5.
- **Not checked:** margin and the broker's minimum stop distance. They are not in the configured specification, so they are not invented. The page tells the owner that MT5 shows both in its order window.

**Tests:** 13 module tests with hand-calculated figures (for example, 10,000 USD at 1% with a buy at ask 2000.26 and stop 1995.31 gives 0.20 lots, −101.00 USD at the stop and +200.00 USD at the target), and a page test of the ticket, saving and refusal. 11 of 11 mutation checks were caught. One (sizing from the signal close instead of the live price) survived at first; a test where the price had moved now catches it.

### Decision: Stage 8 — manual trade recording, append-only, each trade compared with its plan

**Date:** 2026-12-24

**Decision:** A new "My trades" page, backed by `marketlab/live/journal.py`. The owner types in the trades actually taken in MT5. MarketLab reads nothing from the broker and places no order. The MT5 script was not extended to read the account's trade history, because its header promises that it reads no account details.
- **Records:** `trade_opens` records the side, open time, open price, volume, stop, target, the linked stage-7 ticket (if any), the MT5 position number and a note. `trade_closes` records the close time, close price, reason, and the profit, commission and swap MT5 shows. Both tables are append-only, and database triggers refuse any change or deletion. **A correction is a new version with a required reason.** The latest version counts, and every earlier version stays visible on the page.
- **Times:** entered as MT5 shows them, on the broker's server clock (Europe/Athens), and stored in UTC. A time that falls in a daylight-saving gap, or happens twice, is refused rather than guessed.
- **Refused:**
  - a volume outside the broker's range or off the 0.01 step;
  - a stop or target on the wrong side of the entry;
  - an open or close in the future, or a close before the open;
  - a missing price or reason;
  - a ticket that does not exist, is already linked to another trade, is the other side, or was saved after the trade opened.
- **Linking:** a trade linked to a ticket takes that ticket's strategy. A trade without a ticket can name an approved strategy or none.
- **Per-trade review:** each trade is compared with its plan:
  - the fill against the ticket's expected fill (in USD per ounce and in money);
  - any volume, stop or target change;
  - whether it opened inside the tested 15-minute window, and whether it was held past the time exit;
  - the money at risk to the stop (also as % of the ticket's balance);
  - MT5's profit checked against the typed prices (a typo shows up as a difference);
  - the net result after commission and swap, and that result in R.

  Totals across trades are stage 9.
- **The holdout:** these are the owner's own account records, which the owner sees in MT5 anyway. Showing each trade back adds no new look at the holdout. A scoreboard across trades, which would amount to judging the live period piecemeal, is left to stage 9 and its own decision.

**Tests:** 15 module tests with hand-calculated figures (for example, a buy filled 0.10 worse than its ticket at 0.20 lots costs 2.00 USD, risk is 102.00 USD = 1.02% of 10,000, and a net of 196.60 USD is 1.93 R), and a page test that records, closes and corrects a trade. 14 of 14 mutation checks were caught. One (the sell-side direction of "fill worse than planned") survived at first; a sell case now catches it. The page test also found that forms stayed out of date after a save. The page now redraws itself after every save.

### Decision: Stage 9 — analysis of actual trading outcomes: execution now, results sealed until the forward test ends

**Date:** 2026-12-24

**Owner decision:** Asked what Stage 9 should show while live trades fall inside the forward holdout (2026-12-23 to 2027-06-30), the owner chose **"Split it"**:
- show execution quality now;
- keep results totals by strategy sealed until the forward test ends;
- or open them earlier only on purpose, recorded permanently as a holdout event.

The options rejected were "show everything now" (record the holdout as looked at) and "execution only".

**Decision:** A new "Trading results" page, backed by `marketlab/live/outcomes.py`.
- **Execution quality (shown now)** contains no profit, win rate or R. It covers:
  - trades recorded, open and closed, and from a ticket or not;
  - opened inside the tested 15-minute window, and held past the time exit;
  - volume, stop and target changes against the ticket;
  - fills against the ticket's expected fill (which already includes the research's slippage assumption);
  - money at risk against the configured 1% limit (flagged above 1.05%);
  - commission and swap actually charged;
  - typing checks;
  - recorded opportunities taken.

  It warns:
  - when fills average worse than expected (beyond half a price step);
  - when MT5 charges commission although the settings assume none (the research costs would then be understated, and the settings need a recorded decision);
  - on swap on a swap-free account;
  - on over-limit risk;
  - on trades without a stop.
- **Results (sealed):** per strategy and for all trades: closed trades, wins (a net of exactly 0 is not a win), win rate, net result, average R with a 95% bootstrap range, and "too few trades" below the research minimum of 30. `seal_state()` unseals them only after the holdout end date, or after an `accessed` holdout event for the **same holdout dates** whose reason carries the early-opening tag. `open_early()` records that event, and requires the exact sentence "I am opening the live results before the final evaluation" and a reason. The event appears on the Holdout log. If a strategy is later changed because of what was seen, Rule 8 applies (contaminated holdout, and a new holdout for the changed version).
- **Shared code:** the per-trade matching of trades to tickets and opportunities moved from the My trades page into `journal.reviewed()`, so both pages use the same code.

**Tests:** 4 module tests and a page test. The page test shows that nothing about results appears while sealed, that a wrong sentence is refused and recorded nowhere, and that the correct sentence records holdout event 1 and shows the table. 16 of 16 mutation checks were caught. Two found gaps: matching each holdout date on its own needed its own test case, and the module tests found a rounding bug (a zero average fill of 0.000000000005 was reported as "worse"), now fixed with a half-price-step tolerance.

### Decision: MLH-2 v0.1-x1 rejected

**Date:** 2026-12-24

**Decision:** The owner rejected the experimental version **MLH-2 v0.1-x1**, "MLH-2 without strong-trend trades" ("reject MLH-2 v0.1-x1"). It is recorded as a `rejected` event in the server's research database, after its `validated` event, together with this reason.

**Reason:** the idea looked better on the development period (net +503 against −599 USD) but did not hold up on the validation period. It was INCONCLUSIVE, with 91 trades, profit factor 1.05 and 0.012 R per trade. The original MLH-2 v0.1 passed validation with 193 trades, profit factor 1.25 and 0.043 R. The Improvement ideas track record stays at "1 tested, 0 held up".

**Impact:** MLH-2 v0.1 is unchanged and remains the approved version. The experimental version stays in the history and is never scanned for live opportunities.

### Decision: Longer history imported from 30 Mar 2020, with a recorded exclusion

**Date:** 2026-12-24

**Decision:** The owner exported XAUUSD.m M15 from MT5 with unlimited bars (`XAUUSD.m_M15_201111020000_202612241930`, sha256 `be69624c…`). It is imported read-only into `data/raw/XAUUSD/` and processed as **XAUUSD_M15_be69624cea_e838f8f7**: 159,365 bars from 30 Mar 2020 (server time) to 24 Dec 2026, with 0 error rows. The owner chose "import from 30 Mar 2020".
- **What the file holds before that date:**
  - 2 Nov 2011 – 27 Sep 2019: one bar per day stamped 00:00 with spread 0, not 15-minute bars. The broker filled its missing M15 history with daily bars.
  - 27 Sep – 16 Dec 2019: real M15 bars, followed by a 3½-month hole to 30 Mar 2020.

  Using these as M15 would fabricate data.
- **New pipeline option:** `data process --exclude-before "<server time>" --reason "<why>"` leaves out earlier raw rows. It records the rule, the number of rows left out (8,847), their first and last time, and the reason in the manifest, and adds the cut to the processing parameters, so the dataset ID differs from an uncut one. Without the option every row is kept and existing dataset IDs are unchanged. The raw file is never changed (Rule 1), and exclusions are documented and reproducible (Rule 2).
- **Checks:**
  - The 100,756 bars shared with the earlier dataset are identical, except its unfinished last bar (23 Dec 18:45 UTC), which this export holds finished.
  - Unexplained gaps occur at the same rate (8.8 per 1,000 bars, mostly gold's daily break).
  - Only the relative "outlier" flags shift slightly, because they are measured against the whole file.
- **Note:** the newest import becomes the default history for the live pages. Its overlap matches the earlier dataset, so the agreement check is unaffected.

**Tests:** 3 pipeline tests (the cut, its record and flag alignment; a reason and a server-clock time are required; uncut IDs are unchanged). 5 of 5 mutation checks were caught, and a no-op control survived.

### Decision: 2020–2022 out-of-sample check of the frozen strategies — plan fixed before running

**Date:** 2026-12-24

**Decision:** The owner approved the plan ("approve the plan"). It is written to `config/research.yaml` under `out_of_sample_checks`, with status `fixed`, **before any code to run it exists and before any result has been seen.**
- **Data:** XAUUSD_M15_be69624cea_e838f8f7.
- **Evaluated days:** 4 May 2020 – 18 Sep 2022, ending the day before the development period (2022-09-19). Bars from 30 Mar 2020 are used only for indicator warm-up.
- **Strategies:** MLH-1 v0.1, MLH-2 v0.1 and MLH-3 v0.1, exactly as approved, with default parameters. No parameter search and no experimental versions.
- **Costs:** the configured base costs (spread 26 points, harsher than the period's typical 15–18, plus 5 points of slippage), and spread ×1.5 and ×2.
- **Account:** 10,000 USD, 1% risk.
- **Verdict:** the existing fixed acceptance criteria, unchanged (at least 100 trades, profit factor ≥ 1.2, expectancy ≥ 0.01 R, drawdown ≤ 25%). The result is PASS / FAIL / INCONCLUSIVE per strategy, and every run is recorded in the experiment database, including failures.
- **Meaning:** a PASS is extra supporting evidence only; it does not replace the forward test. A FAIL counts against the strategy. No strategy is changed because of it.
- **Caveat:** MarketLab never used this data, but the rule ideas came from general trading knowledge.

**Enforced in code:** `OutOfSampleCheck` in `marketlab/config.py` refuses a check:
- that isn't `fixed`;
- whose evaluated days reach the development period;
- that touches the holdout;
- that has no strategy;
- that leaves out the base costs;
- whose warm-up starts after its evaluated days.

Each guard has a test, and all were mutation-checked. The runner that executes the check is the next step.

### Decision: 2020–2022 out-of-sample check run: all three strategies FAIL

**Date:** 2026-12-24

**Decision:** The runner was built and the fixed plan was run once on the server, as approved ("build the runner and run the check"). Nothing in the plan, the strategies or the criteria was changed.

**Results** (evaluated 4 May 2020 – 18 Sep 2022; 10,000 USD, 1% risk; base costs = spread 26 points + 5 points slippage):

| Strategy | Verdict | Trades | Profit factor | Expectancy (R) | 95% range (R) | Max drawdown | Net (USD) |
|---|---|---|---|---|---|---|---|
| MLH-1 v0.1 | **FAIL** | 522 | 0.83 | −0.085 | −0.181 .. +0.006 | 42.6% | −3,707 |
| MLH-2 v0.1 | **FAIL** | 615 | 0.93 | −0.013 | −0.052 .. +0.027 | 11.6% | −665 |
| MLH-3 v0.1 | **FAIL** | 301 | 0.88 | −0.063 | −0.194 .. +0.067 | 27.5% | −1,932 |

Higher spread made every strategy worse (at ×2: MLH-1 PF 0.78, MLH-2 PF 0.88, MLH-3 PF 0.79). Summary experiments: MLH-1 `0525565cc70844ddab2e9c16b73ff7b3`, MLH-2 `d5d6e88d01fc40df86bc11bf29cde4ce`, MLH-3 `f993f7020dc440c39455ee6b8e5e985b`. Reports are in the server's report folder as `out_of_sample_<id>.txt`.

**What it means:**
- As fixed in advance, a FAIL counts against the strategy.
- **MLH-2**, the only strategy that passed validation (weakly), lost money on these older days. Its profit factor is well short of 1.2, and its expectancy is slightly negative. The 95% range includes zero, so the result does not prove a negative edge. It does mean the positive validation result did not repeat on 2.4 years of unseen data.
- MLH-1 and MLH-3 failed here as they failed or were inconclusive in validation.
- The plan's base spread (26 points) is harsher than the period's typical 15–18 points. The cost runs show costs move these results only a little compared with the gap to the criteria, so cheaper spreads would not change the verdicts.
- No strategy is changed because of this result. The live forward test (the holdout, to 30 Jun 2027) still runs as planned. The live pages still label MLH-2's standing from validation and the holdout. This check is extra evidence, shown separately on the Results page.

**Built:**
- `marketlab/research/out_of_sample.py`: refuses a plan that isn't fixed, a dataset other than the one named, a strategy or version not in the plan, an unapproved or experimental version, unready settings, and a second run of a finished check. It uses bars only from the plan's warm-up date (server time). It runs each cost level in the plan on the evaluated days and judges the base-cost run with the existing `check_criteria`.
- The `oos-check` command.
- The "Out-of-sample check" kind on the Results and Experiments pages, including a cost table.
- Reports named `out_of_sample_<id>`, without the walk-forward lines and with this check's own limitations.

**Tests:**
- 15 new tests: 14 for the runner, its refusals, the report and the catalog, plus 1 dashboard test from the command line to the pages.
- 14 mutations were caught, and a no-op control survived as it should. Two survived at first and showed real test gaps: a warm-up test that could never reach the warm-up date, and a "never re-run" guard that was never tested on a second strategy. Both now have tests.
- The dataset match inside the "never re-run" guard stays as a backstop. It can't be reached, because the plan pins one dataset.
- The full suite passed (483 tests). The second-strategy test was added after that run, and it passes together with the runner and config tests.
- The code was deployed as revision 64379fa-uncommitted, so the experiment records carry that revision.


### Decision: Out-of-sample warning on the live pages

**Date:** 2026-12-24

**Decision:** The owner chose "add the warning to MLH-2 on the live pages", from three options: warn, retire it from the live pages, or leave it. Any strategy whose latest completed out-of-sample check is **FAIL** now gets a warning on the Trade opportunities page:
- each signal card has a red "Failed out-of-sample check" badge and a written warning;
- the "Prepare a trade" section repeats the warning above the ticket;
- the research-support banner lists it.

The warning is also kept in each newly recorded opportunity's research basis (for example "final holdout evaluation; out-of-sample check FAIL (2020-2022 out-of-sample check)"). Opportunities recorded earlier are unchanged, because the record is append-only.

**Scope:** MLH-2 asked for this. The rule is general, so MLH-1 and MLH-3, which also failed the check, carry the same warning. The warning never changes a verdict. MLH-2's standing stays "INCONCLUSIVE (final holdout evaluation)", and signals are still shown and recorded for the forward test. A check that crashed does not count as a verdict.

**Tests:** 9 new or extended tests: which verdicts warn (only FAIL), that verdicts stay unchanged, the stored record, the standings lookup, and the card and ticket warnings on the page. 8 mutations were caught. One survived at first (crashed runs could hide a FAIL) and is now tested. The full suite passed, 491 tests.

---

### Decision: Permanent product vision adopted

**Date:** 2026-12-26

**Decision:** The owner supplied a permanent product vision, kept in its own words in `docs/PRODUCT_VISION.md`. MarketLab is to become a continuously operating research, market-analysis and trade-preparation system. The owner reviews its findings and approves or rejects trades; the owner always places trades by hand. `CLAUDE.md` now points to the vision near the top. Where `CLAUDE.md`'s scope lists conflict with it, the vision governs.

**What changes in scope:**
- **Now in scope:** continuous automated research with a real job system: queue, schedule, recovery, history and duplicate prevention. Also automatic generation and testing of new strategy hypotheses, multi-timeframe live analysis, configurable risk limits and a trade approval workflow. Previously listed as out of scope: autonomous strategy discovery and automated strategy changes.
- **Unchanged:** the research integrity rules (`CLAUDE.md` section 6); no automatic order execution, and approval never triggers broker execution; no real money while no strategy has passed every research requirement. Also no in-app LLM calls: the vision doesn't ask for them, and they would cost money. Hypotheses will therefore be generated by tested code from exact rule templates.
- **The sealed forward test is untouched:** MLH-1, MLH-2 and MLH-3 v0.1 stay frozen, and their live results stay sealed until 2027-06-30. New research uses separate candidate strategies and eligible datasets only.
- **Aspirational target:** an 80% win rate. It is recorded as a research objective, **not** an acceptance criterion. The criteria in `config/research.yaml` are unchanged. A high win rate alone does not pass.

**Audit against the vision (2026-12-26):**
- **Exists:** data import and validation; the backtest engine with costs; walk-forward, cost stress, the protected holdout and the out-of-sample check; the append-only experiment registry; live MT5 prices; a scan every minute; live analysis; trade opportunities recorded blind; trade preparation (an MT5 ticket); the trade journal; execution quality; daily backups. The improvement-proposal and experimental-version pages exist, but each run is started by hand.
- **Missing:**
  - a research job queue, scheduler and worker;
  - automatic hypothesis generation;
  - a Research Centre page;
  - an explicit approve/reject step on proposals;
  - daily loss, maximum open risk and maximum positions limits (only risk per trade exists);
  - multi-timeframe analysis;
  - notifications;
  - an activity history across all jobs;
  - live data that doesn't depend on the Mac staying awake.
- **Pages:** the dashboard's 18 pages are organised by build stage, not by the vision's 13 workflow areas.

**Priority 1, done today:**
- The status table is updated.
- **Backup restore verified:** the newest backup (2026-12-26 02:36 UTC) passed its checksum and restored into a temporary folder. Its experiment database passed the integrity check, with 107 experiment records and 2 holdout events, both equal to live. A raw export in it is byte-identical to the live copy. The backup also contains the live database, which holds live prices, the sealed opportunity record and the trade journal.
- **Data freshness:** the feed's last price arrived on 2026-12-24 (holiday and weekend closure). The scanner reports it as not live and records no opportunities, as intended.

**Priority 1, still the owner's:** replace the exposed feed key; restart MT5 and the feed when the market reopens; confirm commission and swap with a demo trade. No local copy of the server backups exists yet (`deploy/fetch_backup.sh`).

**Reason:** The owner's written instruction. It is the fresh written scope that `CLAUDE.md` section 15 requires.

**Alternatives considered:** keeping the original out-of-scope list. That is not possible: the owner has extended the scope in writing.

**Impact:** The priorities in vision section 13 set the order of work. The continuous research engine (Priority 2) comes next, after its design is approved (see the next entry when it is recorded).

---

### Decision: Continuous research engine (Priority 2), strict option

**Date:** 2026-12-26

**Decision:** The owner chose the strict option ("go with the strict option, commit and start building"). MarketLab now researches new hypotheses by itself, on a fixed plan recorded before any automated candidate was tested (`config/research.yaml`, `automated_research`, status fixed 2026-12-26).

**Candidates:**
- **Building blocks:** each candidate is one exact combination of rule templates (`marketlab/strategies/templates.py`, template version 1, M15 bars, London clock).
  - Entry family: breakout of the previous N bars, Asian-range breakout, trend pullback to an N-bar average, failed-break reversal of yesterday's high/low, or N-bar momentum.
  - Session (Asia, London morning, New York overlap); trend filter (none / with / against the daily trend); volatility filter (any / not low / not high).
  - Stop = k × ATR(14); target = r × the stop; time exit 20:00 London; one trade per day.
- **Shared definitions:** the daily trend and volatility regime use the Insights page definitions (`conditions.daily_context`).
- **Identity:** each candidate gets an id (C0001…) and a fingerprint of its rules. The same rules are never recorded twice, and a different rule is a different candidate. Candidates are not approved strategies: they are never shown as trade opportunities and never change MLH-1/2/3.
- **Coverage plan:** fixed, 513 hypotheses, families interleaved. Round 1 (171) uses a 2 × ATR stop; round 2 (342) uses 1 and 3 × ATR stops. Targets are 0.5R, 1R and 2R.
- **Learning:** a failed candidate gets at most one refined child, one level deep. That happens only when one condition clearly lost while the rest did better: low or high volatility, or with or against the trend, at least 40 trades each, from a parent with at least 150 trades. The child is recorded with the parent's numbers as its question, labelled as found on screening data.

**Stages:**
1. **Screening** on 2020-05-04 to 2025-04-09 (warm-up from 2020-03-30), dataset `XAUUSD_M15_be69624cea_e838f8f7`. Requirements:
   - at least 200 trades;
   - profit factor of at least 1.1 and expectancy of at least 0.02R, after costs;
   - drawdown of at most 30%;
   - a positive average in at least 4 of 5 equal time windows;
   - expectancy above 0 at 1.5× spread.

   The windows are computed from the base run's trades by entry time. Passing is not evidence: hundreds of candidates are screened.
2. **Validation** on the validation period (2025-04-10 to 2026-02-16). Requirements:
   - the fixed acceptance criteria, unchanged;
   - expectancy above 0 at 1.5× spread, with runs at 1×, 1.5× and 2×;
   - a **multiple-testing bar**: a one-sided z of at least 3.09 for the average R. This is the Bonferroni correction for a family-wise 5% across a **fixed budget of 50** validations.

   Validations wait until no screening is queued, then go best-screened-first, so the budget goes to the strongest candidates. When the budget is used up, further screened candidates are recorded as "budget used up": they can't be judged on this validation period.
3. **Forward test:** a candidate that passes validation must then pass the acceptance criteria on live data recorded after it was frozen (at least 50 trades) before it can be offered for approval. The forward-test runner is not built yet; it is built when the first candidate reaches that stage. Until then such a candidate shows as "waiting for its forward test".

**Data and integrity:**
- The bars handed to candidates are cut before the final holdout's first day.
- Every backtest goes through `run_experiment`'s holdout guard.
- Nothing reads the live opportunity record or the trade journal. The validation period was used before to judge MLH-1/2/3, but no candidate's rules were chosen on it.

**Job system:**
- **Tables:** four append-only tables in the experiment database (`marketlab/research/queue.py`): candidates, jobs, job events and the activity history. Triggers refuse every edit and deletion.
- **States from events:** a job's state comes from its events (queued, running, done, gave up). Claiming happens in one write transaction, and only one cycle runs at a time (file lock).
- **Recovery:** a job "running" for over 60 minutes is recorded as abandoned and retried. A failed job is retried in the next cycle, at most 3 attempts.
- **Experiments:** each stage records a summary experiment plus one experiment per cost run. They are grouped as "Automated research" and hidden from the Experiments page unless chosen in the Kind filter.

**Running it:**
- **Server:** `marketlab-research.timer` runs `research-cycle` every 30 minutes (:05 and :35) with at most 30 jobs or 20 minutes. It has low CPU and I/O priority, one core at most, a 2 GB memory limit and no network.
- **Command line:** `research-cycle [--max-jobs N]` and `research-status`.
- **Cost:** one job takes about 8 seconds and writes about 0.9 MB of reports, so the full coverage plan adds roughly 0.5 GB.

**Research Centre page:** jobs running and queued, experiments and new hypotheses today, hypotheses tested and rejected, candidates awaiting validation or a forward test, strategies with research support, the validation budget, the activity history, what runs next, a table of every candidate, and per candidate its question, difference, exact rules and stage results. Every number is counted from the records, and the page creates nothing.

**Correction made while building:** the first draft of the plan's comment stated z ≥ 3.29. That is the two-sided value; the test is one-sided, so the bar is 3.09. The code always computed 3.09, a test pins it, and the comment is corrected.

**Alternatives considered:** the faster option, where the owner approves right after validation. It was not chosen: a strategy that only got lucky would reach the owner far more often. In-app AI hypothesis generation was also rejected: it is out of scope and costs money.

**Impact:**
- The aspirational 80% win rate is reported for every candidate, never used as a pass rule.
- Approved strategies remain MLH-1/2/3 only; none has research support.
- The validation budget is a finite resource for this validation period. A new validation period (for example newer data) would need a recorded decision.

---

### Decision: Live market intelligence (Priority 3), first part

**Date:** 2026-12-26

**Decision:** Build the first part of Priority 3 (vision section 6) in `marketlab/live/intelligence.py`, shown on the Market analysis, Live market and Trade opportunities pages:

1. **Market status.** One of LIVE, MARKET CLOSED, NO PRICES, STALE or NO FEED, based on three things:
   - how fresh MT5's messages are;
   - when the bid or ask last changed ("not moving" after 5 minutes);
   - the market's usual hours.

   **Found while checking on the server:** the MT5 script's `server_time` is the broker's clock at sending (`TimeTradeServer()`), not the time of the last price. On Saturday 26 Dec it showed LIVE with a 1-second-old "quote time", although the newest bar was from 24 Dec. "Prices moving" is therefore read from the stored messages: the time the bid or ask last changed (`LiveStore.price_changed_at`). The script does not need to change.

   The usual hours are learned from the imported broker history, not an assumed schedule. An hour of the New York week counts as usually open when at least half of the last 26 whole weeks had a bar in it. When the market is closed, the page says when it usually reopens.

   Prices that stop at an hour that is usually open are reported as NO PRICES (MT5 still connected) or STALE (MT5 no longer sending). MarketLab can't tell a holiday from a broker pause, and says so.
2. **Timeframes.** The page shows M15, H1 and H4 bars on the broker-server clock (as MT5 draws them), and D1 bars on the research trading day (ending 17:00 New York). They are built from finished M15 bars only, with the existing resampler.
   - The bar still forming is labelled as such.
   - Bars built from fewer M15 bars than a full bar are counted. These are mostly the broker's daily break. Missing bars are never filled in.
   - Per timeframe, the page shows:
     - direction, measured as (close − 20-bar average) / ATR(14), using the Stage 1 definition;
     - volatility, as ATR(14) against the previous 250 bars;
     - swing structure, from the last two confirmed swing highs and lows.

   A swing needs two finished bars on each side, so it is used only from its confirmation time.
3. **Key levels.** The nearest three levels above and below the price. Sources: the previous finished day's and week's high and low, and confirmed H1 and H4 swing points.
4. **Market condition.** Named with fixed rules, checked in this order:
   - **Volatile:** the hourly ATR is above 90% of the previous 250 hours.
   - **Trending:** H4 and daily point the same way, at least one is 1 ATR or more from its average, and the H4 swings agree.
   - **Ranging:** H4 is within 0.5 ATR of its average and its swings are unclear.
   - **Mixed:** anything else.
5. **Session.** The research engine's London-clock windows.
6. **Opportunity explanations.** Each opportunity card shows the market as it was when the signal bar closed: the condition, the session, and the key levels between the signal close and the target.

**Reason:** Vision Priority 3 asks for reliable market data, a multi-timeframe view, a market condition, and clear explanations. It also asks the app to say plainly when the market is closed or the feed is stale. Before this change the pages could only say STALE on a weekend, which read like a fault.

**Integrity:**
- Everything uses only bars finished by the moment described. Tests show that changing every later bar changes nothing, and that every swing and level existed by then.
- The condition, levels and structure are descriptions. They have not been tested as predictors.
- Approved strategies don't use them, and the pages say this.
- Nothing is a new trade signal. Strategies, verdicts, opportunity detection and the holdout are unchanged.
- The thresholds (90%, 1 ATR, 0.5 ATR, 2 swing bars, 26 weeks, 5 minutes) are display choices, not research criteria.

**Checked:**
- 52 tests in `tests/test_live/test_intelligence.py`, with hand-worked bars, swings, levels, direction and status cases.
- A mutation check of 30 protections (25 in the analysis, 5 in the price-change check).
  - Analysis: four survived at first (an unconfirmed swing high, the open-hours threshold, a level exactly at the price, and a session's end time). Boundary tests were added for each, and all 25 are now caught.
  - Price-change check: one mutant was first "caught" only because it named a variable that doesn't exist. It was rerun as valid code and is caught; all 5 are caught.
- On the real data (420 days), the full analysis takes about 0.4 s.

**Not built, and why:**
- **Market events (economic calendar).** No free, official source with clear terms of use was found. Unofficial calendar feeds exist, but their reliability and permitted use are unclear. None was added, and none will be invented. This needs the owner's choice of a source.
- **Feed independence from the Mac (investigated).** The server already runs everything except the price source:
  - the dashboard;
  - the feed receiver;
  - the opportunity scan every minute;
  - the research engine every 30 minutes;
  - the daily backup.

  Only MT5 itself, with the feed script, runs on the Mac. There are two ways to remove that dependency:
  - (a) Run MT5 under Wine on the VPS (Linux, 4 cores, 8 GB is enough). MetaQuotes documents MT5 on Linux through Wine. The owner would log in to the demo account in it themselves, through a remote desktop. This brings a broker login onto the server, so it needs the owner's explicit approval (CLAUDE.md Rule 11).
  - (b) A Windows VPS for MT5. This is a cost, so it also needs approval.

  Until then, the analysis pages fall back to the imported history and label it "Not live".

**Alternatives considered:**
- A fixed weekly schedule for market hours. Rejected: it would be an assumption about the broker, while the broker's own data shows its hours.
- Using unconfirmed swing points. Rejected: that would be look-ahead.
- Showing levels as buy or sell zones. Rejected: they are untested.

**Impact:** New module `marketlab/live/intelligence.py`. Changed pages: Live market (status banner), Market analysis (condition, timeframes, levels, session) and Trade opportunities (status banner and a "The market at the signal" panel). Three page tests now look for the new banner wording and send a price that changes, as an open market does. The opportunity scan's own data checks are unchanged. On a closed market they can still say "passed", but no new bars arrive, so no signal can appear. No research data, strategy, verdict or criterion changed.

---

### Decision: Owner decisions 1A, 2A + 2B and 3A: calendar from MT5, two price feeds, server key-only logins

**Date:** 2026-12-26

**Decision:** The owner chose "go with your recommendations, but on 2 do both, since my Mac might not always be on". That means: 1A (MT5's own economic calendar), 2A and 2B (keep the Mac feed and add MT5 on the server) and 3A (server logins with key files only).

1. **3A, done and verified.** `/etc/ssh/sshd_config.d/01-marketlab-keys-only.conf` sets `PasswordAuthentication no`, `KbdInteractiveAuthentication no` and `PermitRootLogin prohibit-password`.
   - It sorts before cloud-init's file, which had turned passwords on. `sshd -T` now shows `passwordauthentication no`.
   - A new key login works, and a password attempt is refused ("Permission denied (publickey)").
   - The hosting provider's web console is unaffected.
2. **1A, built.** MarketLab feed script **1.10** (`deploy/mt5/MarketLabFeed.mq5`). Every 10 minutes it also sends MT5's economic calendar (MetaQuotes) for the chosen currencies (default USD): moderate and high importance, from yesterday to a week ahead. It also sends a terminal name (`FeedSource`, for example "mac" or "server"). It still has no trading code.
   - **Storage:** the receiver checks each event and converts its server time to UTC. It stores each version once, in the append-only table `calendar_values` (never changed or deleted). A revision, such as a published actual value or a changed forecast, is stored as a new version. A bad event is refused alone, and the prices in the same message are kept. A bad terminal name refuses the message.
   - **Old databases:** they get two new receipt columns (`source`, `calendar_sent`) automatically.
   - **Pages:** Market analysis shows the events from 12 hours ago to 48 hours ahead. Each opportunity card says whether high-importance news falls within 30 minutes of the research entry. The Live market page lists the terminals sending and flags scripts older than 1.10.
   - **Integrity:** the calendar is shown as received. Strategies don't use it, and it has not been tested as a filter.
   - **Tests:** 20 new tests (18 for the feed, 2 for the calendar helpers). A mutation check of 10 protections: one survived at first (replacing a stored copy instead of ignoring it, which would move its first-arrival time), and the test was strengthened.
   - **Not yet verified:** the script could not be compiled here. It must compile in MT5 on the Mac, and the first real calendar delivery must be checked.
3. **2A, unchanged.** The Mac feed keeps working as before.
4. **2B, attempted; not working.** MT5 would not run on the server under Wine. What was done and found:
   - Separate `mt5` system user. Virtual screen (Xvfb), protected with an access cookie: tested, and other users such as `marketlab` are refused.
   - The official installer from MetaQuotes' download site was used, and its code signature was verified (MetaQuotes Ltd, "Succeeded").
   - With Ubuntu's Wine 9.0, MT5 installed, but the terminal stopped with "A debugger has been found running in your system".
   - With WineHQ's official Wine 11.0 (WineHQ apt repository added), the installer itself stopped with the same message.
   - Two common fixes didn't help: removing Wine's crash-debugger registry entry, and setting Windows 10.
   - The attempt was stopped there instead of guessing further on the production server. MT5 processes are stopped and `mt5-display` is disabled. The MarketLab services were unaffected.
   - Left in place, inactive: the WineHQ packages and repository, Xvfb, x11vnc, ImageMagick, osslsigncode and the `mt5` user. Removing them is a one-line step if the owner prefers.

**Reason:** These were the owner's choices. The calendar comes from the trading platform the owner already uses, so no new service or cost is needed. Key-only logins stop password-guessing attacks before any broker login goes onto the server.

**Alternatives for 2B, for the owner:**
- (a) Keep the Mac awake while the market is open: in System Settings > Battery (or Energy), "Prevent automatic sleeping when the display is off". This is free.
- (b) A small Windows VPS for MT5. It runs MT5 natively, which is the most reliable option, but costs money every month.
- (c) Investigate further on this server: other Wine builds, CPU or virtualisation settings. Uncertain to work.

**Impact:** Script 1.10 and the receiver accept the new fields; old 1.00 scripts keep working unchanged. The server's SSH settings changed. 2B is not working.

---

### Decision: Trade assistance (Priority 4): account limits, approve or reject, what cancels a setup

**Date:** 2026-12-26

**Decision:** The owner asked to "start priority 4". Most of it already existed from live stages 7–9: entry and exit planning, position sizing, per-trade risk checks, recording executions and analysing them. Checked against `docs/PRODUCT_VISION.md` sections 7–10, four gaps remained. All four are now built:

1. **Account risk limits** (`marketlab/risk/limits.py`, tested by hand calculation). Before a ticket may be approved:
   - at most `max_open_positions` trades may be open;
   - all open trades hitting their stops together may lose at most `max_open_risk_percent` of the balance;
   - the worst case for the day may be at most `daily_loss_limit_percent` of the balance. The worst case is today's closed losses + every open stop + the new trade's stop. A profit earlier in the day gives no extra room, and once today's closed losses reach the limit there is no new trade until the next broker day.

   Reaching a limit exactly is allowed; going above it is refused. An open trade with no stop, or a limit that isn't set, is a refusal, never "no limit". Open trades and today's results come from the trade journal. "Today" is the broker's server day (`config/sessions.yaml`), the day MT5 shows. Each open trade's risk is measured from its recorded entry to its stop, with the configured slippage and commission, the same way a ticket's loss at the stop is estimated.
2. **Approve or reject** (`marketlab/live/approvals.py`): this replaces "Save this ticket".
   - Approving needs every ticket check and every account limit to pass. It saves the ticket and the decision in one database transaction, with the account figures at that moment.
   - Rejecting needs a reason from a fixed list (a note is required with "Other"). It works even when the ticket was refused, so the reason for not trading is recorded too.
   - The table `trade_decisions` in `live.sqlite` is append-only (database triggers) and holds one decision per opportunity. The first decision is final, so the record can't become a record of hindsight.
   - Approving places no order: the module imports no network code, and a test checks that for approvals, preparation, the journal and the limits.
3. **What cancels the setup** (`Ticket.invalidated_if()`), shown on every ticket:
   - the end of the tested entry window, in London and UTC time;
   - the bid (buy) or ask (sell) reaching the stop or the take profit before entry;
   - the live-data checks failing;
   - MT5's order window showing different values from the ticket.
4. **Decision counts on Trading results:** opportunities that passed the live-data checks; approved (and whether each became a recorded trade); rejected by reason; undecided; and trades taken without an approved ticket. Counts only: whether the decisions were right is part of the sealed results (stage 9).

**Limit values (chosen by Claude, owner may change):** `daily_loss_limit_percent: 3.5`, `max_open_risk_percent: 2.5`, `max_open_positions: 2`, in `config/research.yaml` under `account`.
- A 1% ticket's estimated loss at the stop includes slippage, so it is slightly above 1% (101 USD on a 10,000 USD balance in the tests).
- Limits of exactly 2% and 3% would therefore refuse the second open trade, or the third trade of a day, on the cost margin alone.
- With these values, two 1% trades may be open together, and after two stopped-out trades that day no third one fits.

These settings are used only by the live pages. They change the settings fingerprint recorded with later experiments, but not any research result.

**Reason:**
- Vision section 8 asks for configurable daily loss, open risk and position limits, and warnings when a trade exceeds them.
- Section 9 asks for an explicit approve-or-reject step that can't trigger execution.
- Section 7 asks for the conditions that invalidate a setup.
- Section 10 asks for the decisions to be compared with what was traded.

**Alternatives considered:**
- Warnings only, with approval still possible above a limit. Rejected: a limit that can be clicked past is not a limit. The owner can still change the numbers in the config.
- Letting a profit earlier in the day add room. Rejected: it encourages risking winnings.
- Allowing a decision to be changed. Rejected: the first decision is the honest record. A change of mind shows as an approved ticket that was never traded, or a trade without an approved ticket.
- Strategy-specific cancellation rules. Not added: the frozen rules don't define any beyond the stop, target and time window.

**Impact:**
- New: `marketlab/risk/limits.py`, `marketlab/live/approvals.py`, `scanner.account_limits()`.
- Changed: `PreparationLog.insert()`, `Ticket.invalidated_if()` and `Ticket.entry_until`; the "Prepare and decide" section of Trade opportunities; the "Your decisions" section of Trading results.
- Tickets saved before today have no decision and are counted as "trades without an approved ticket" when traded.
- Only trades recorded in My trades are known to the limits: a trade opened in MT5 and not recorded is invisible to them.
- 28 new tests (649 in all). A mutation check caught 21 of 25 deliberate breaks at first. Two of the four survivors were real gaps (room left today below zero, a trade linked to an old ticket); tests were added and now catch both. The other two were equivalent: `>` against `>=` with a one-billionth tolerance, which no input separates.

---

### Decision: Product experience (Priority 5), first part

**Date:** 2026-12-26

**Decision:** The owner asked to "start priority 5". Vision section 11 lists eight questions the dashboard must answer, and section 12 asks for a visible activity history. This first part covers those, the glossary and the menu:

1. **A new home page, "Dashboard"** (`marketlab/ui/views_home.py`). It shows the market now (status, live price, condition, session), the live feed, what needs attention, what the research engine is doing (the numbers from the end of the vision document) and its latest log lines, each strategy's research standing, and what to review next.
   - What needs attention is decided by tested rules in `marketlab/ui/home.py`, from recorded facts only. Each item has a level:
     - *blocked*: a dead feed while the market is open (or its state unknown), or an open trade without a stop;
     - *action*: an opportunity in its entry window with no decision, an approved ticket not recorded as a trade after 30 minutes, a feed script older than 1.10, or research jobs that failed today;
     - *note*: candidates awaiting a forward test, high-importance news within 2 hours, no calendar yet, or no strategy with research support.
   - Items are listed most urgent first, each with a button to the page that deals with it. With nothing to report, the page says so; nothing is invented.
   - The earlier dashboard is kept, unchanged, as "Research overview".
2. **Activity** (`marketlab/ui/activity.py`, `views_activity.py`): one table of what MarketLab did, newest first, for the last 24 hours, 7 or 30 days. It covers:
   - feed messages per day (terminals, refused bars, calendar deliveries) and every silence of 10 minutes or more. A silence is not explained, because the record can't tell MT5 being off from the market being closed;
   - the research engine's own log, every failed or abandoned job, and jobs and experiments per day;
   - opportunities, decisions, trades and their corrections;
   - holdout events.

   Every database is opened read-only, and a missing one is never created.
3. **Glossary**: about 30 new plain-English terms (prices and orders, timeframes, sessions, opportunities, tickets, limits, research stages and verdicts), on their own page with a search.
4. **Menu grouped by workflow**: Today, Market, Trading, Research, Data, Help and settings. Each group has its own icon, in workflow order. Page names are unchanged, so every existing link and test still works.

**Reason:** `docs/PRODUCT_VISION.md` sections 11 and 12, and Priority 5 ("Improve the dashboard", "Improve the Live Market experience", "Ensure the application works reliably on the deployed server").

**Alternatives considered:**
- Streamlit's multipage navigation (`st.navigation`) with real section headings. Not used yet: every page test drives the single sidebar menu, and the grouped order with icons gives most of the benefit without rewriting them.
- Writing scan or service runs into a new activity table. Not done: the activity history uses only records that already exist, so it can't drift from what really happened.

**Impact:**
- New: `marketlab/ui/home.py`, `activity.py`, `views_home.py`, `views_activity.py`, `views_glossary.py`. Changed: `app.py` (menu), `glossary.py`.
- 15 new tests (664 in all). A mutation check caught 12 of 16 deliberate breaks at first (counted by command).
- One survivor was a real gap: the activity test's events all had the same time, so sorting wasn't tested. It now uses different times, and that break is caught.
- Two survivors showed redundant code, now removed: a sort the rules' own order made unnecessary, and a level check. The fourth (read-only mode on SELECT-only queries) can't be observed and stays as a safeguard.
- **Still to do in Priority 5:** the Strategy Library (rules, versions, research history and validation status in one place), Reports that explain what the results mean, and the remaining polish of the Live market and trade proposal pages.

---

### Decision: Product experience (Priority 5), second part

**Date:** 2026-12-26

**Decision:** The owner asked to "continue priority 5". This part covers the remaining vision section 11 items: the Strategy Library, Reports that explain what results mean, and the Live market and trade proposal pages.

1. **What this result means** (`marketlab/research/explain.py`, on the Results page for every run). It starts with the verdict's meaning, including that a PASS is evidence, not a promise. Then one short sentence per finding, each marked good, weak, caution or note:
   - whether there are enough trades, by the fixed minimum;
   - the result after every cost, and the cost taken, flagged when costs turned a gain into a loss;
   - the average trade in R and "per 100 risked";
   - whether the 95% range includes zero;
   - profit factor and the deepest fall, against the fixed rules;
   - the win rate against its break-even level;
   - ambiguous bars, counted as losses.

   The numbers are the stored metrics. The only added arithmetic is labelled (R x 100; average loss / (average win + average loss); before-cost result − after-cost result). Where a criterion isn't set, no pass or fail is claimed. Reaching a fixed rule exactly counts as meeting it, the same as the validation itself. The range is shown only for the run it was computed from. Report files written by earlier experiments are unchanged; the explanation is worked out when a result is viewed.
2. **Strategy library:** for each strategy:
   - its standing: the research verdict and the test it comes from, the out-of-sample check, and what that means for its live signals, with the verdict explained;
   - a research history table of every recorded experiment, any version, newest first, with a button to the latest verdict in Results.
3. **Live market:** three steps at the top, "1 · Market prices" (this page), "2 · Market analysis" and "3 · Trade proposals", with the number of opportunities in their entry window now. Each links to its page, so prices, analysis and proposals are clearly separate (section 11).
4. **Trade opportunity cards** open with one plain sentence: what the rules say (buy or sell gold now), the stop with its distance, the target or none, the time exit, and whether the research supports the strategy. If it doesn't, the sentence says it is not a recommendation.

**Reason:** `docs/PRODUCT_VISION.md` section 11: the Strategy Library should show "rules, versions, research history and validation status"; the Reports section should "explain what the results mean"; the Live Market "should clearly separate market conditions, analysis and trade proposals"; simple English for a learner.

**Alternatives considered:**
- Writing the explanation into the HTML and text report files. Not done: earlier reports are kept as they were written, and one explanation, worked out from the stored metrics when viewed, can't disagree between old and new reports.
- A separate Strategy Library page. Not done: the existing Strategies page is the library and now holds all four things the vision asks for.

**Impact:**
- New: `marketlab/research/explain.py`. Changed: `views_research.py` (Results, Strategies), `views_live.py`, `views_opportunities.py`.
- 9 new tests (673 in all), one checking that an automated research result says the engine judges by a stricter bar than the fixed rules. A mutation check caught 9 of 12 deliberate breaks at first (counted by command). The 3 survivors were missing boundary cases: a range starting exactly at zero, exactly 30 trades, a win rate below break-even. Tests were added and all 3 are now caught.
- Priority 5 is complete as far as the vision lists it. Further polish follows owner feedback after use.

---

### Decision: Risk page, exposure limit, job schedule and phone alerts

**Date:** 2026-12-26

**Decision:** The owner asked to "build the risk page, exposure limit and job frequency, use ntfy". These were the gaps left after Priorities 4 and 5.

1. **Risk management page** (Trading group). It shows:
   - the account limits;
   - what is in use now: open trades, open risk, exposure, today's closed losses and the room left today, from the trades in My trades and a balance the owner types;
   - whether a new trade at the configured risk fits;
   - the open trades with their risk and position value;
   - how each number is worked out.

   The figures come from the same `account_check` that runs before a ticket can be approved; the page does no calculation of its own.
2. **Exposure limit** (`account.max_exposure_multiple: 20` in `config/research.yaml`). The value of all open positions plus the new one (price × 100 oz × lots, using the entry price) may not exceed 20 times the balance. Without it, the 1% risk rule allows a very large position whenever the stop is very tight. A gap through such a stop costs far more than planned. Trades without a recorded stop still count, at their full value. 20 is a starting value chosen by Claude, not a broker margin rule, and the owner may change it. At 10,000 USD it allows about 1.00 lot at 2,000 USD gold. Reaching the limit exactly is allowed.
3. **Job times in `config/schedule.yaml`.** It sets the research cycle (default every 30 minutes), the opportunity scan (every minute), the alert check (every 2 minutes) and the backup (02:30 UTC). Each accepts only a listed set of values. The timer files in `deploy/` are now templates with one `OnCalendar=@SCHEDULE@` line. The deploy script renders them (`python -m marketlab render-timers`), validates each with `systemd-analyze calendar` and installs them. All times name UTC explicitly because the server clock is Europe/Berlin. The old backup time, 03:30 server time, was 02:30 UTC in winter only; it is now 02:30 UTC all year. Settings shows the current times.
4. **Phone alerts through ntfy.sh** (free, no account; the owner chose ntfy).
   - `marketlab-alerts.timer` runs `alerts-check`, which works out what needs attention exactly as the home page does.
   - The problems alerted are: feed stopped while the market is open, an opportunity in its entry window, an open trade without a stop, an approved ticket not recorded, and research jobs failed.
   - Each problem has a stable key. It is alerted once, again only after it has cleared, and at most 5 a run. A failed send is recorded and retried at the next check.
   - Alert texts carry no prices, balances, lots or counts. A test checks this.
   - The channel name is 22 random characters after `marketlab-`. It is created on Settings, stored at mode 0600 in the live folder, and shown only on that page, so it never passes through Claude or the logs.
   - Every sent, failed and cleared alert is kept in an append-only `alerts` table and shown on Activity.
   - The service may use the internet (it must, to reach ntfy) but has a read-only system and cannot trade.

**Reason:** `docs/PRODUCT_VISION.md` sections 10 to 12: risk management as its own area, protection against oversized positions, scheduled jobs the owner can understand and change, and notification of problems and opportunities while away from the screen.

**Alternatives considered:**
- Email alerts: these would need an SMTP account and password on the server, which is a credential to manage.
- Telegram: this would need a bot token.
- A self-hosted ntfy server: there is no benefit while the alerts carry no private details.
- Making the job times editable on the Settings page: not done. A change must go through a commit and a redeploy, so it is reviewed, recorded and checked by `systemd-analyze` before systemd sees it.

**Impact:**
- New files: `marketlab/alerts.py`, `marketlab/scheduling.py`, `marketlab/ui/views_risk.py`, `config/schedule.yaml`, `deploy/marketlab-alerts.{service,timer}`.
- The home page's attention logic moved into `marketlab/ui/home.py`, so the page and the alerts share one implementation.
- 33 new tests, 706 in all.
- A mutation check made 21 deliberate breaks across the exposure limit, alert sending and the timer times; all 21 were caught (counted by command).

