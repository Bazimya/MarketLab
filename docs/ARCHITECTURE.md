# MarketLab Architecture

Last updated: 2026-12-22 (end of M4). The target structure is in CLAUDE.md §8. This file describes only what **exists now**, and how the pieces connect.

## What exists after M1

```text
config/*.yaml ──► marketlab/config.py ──► MarketLabConfig (checked Python objects)
                         │                         │
                         │ config_hash()           │ research.periods
                         ▼                         ▼
             marketlab/research/registry.py   marketlab/research/holdout.py
             (SQLite: db/marketlab.sqlite) ◄── open_final_holdout() logs access here
                         ▲
                         │
             marketlab/__main__.py  (python -m marketlab status | init-db)
                         │
             marketlab/logging_setup.py  (terminal + logs/marketlab.log, UTC)
```

### marketlab/config.py

- Reads the three YAML files and checks them with Pydantic models.
- Unknown keys, wrong types and impossible values stop the program with a message that names the file and the field.
- `find_missing()` lists every unknown (`null`) value. Some fields are skipped when another setting makes them irrelevant: `spread.fixed_points` isn't needed when spreads come from historical bid/ask data.
- `config_hash()` produces a SHA-256 fingerprint of all settings, stored with every experiment.

### marketlab/research/registry.py

- An append-only SQLite store. Its rules are enforced by **database triggers**, so they hold even against hand-written SQL:
  - no row is ever deleted;
  - finished experiments are frozen;
  - criteria changes and holdout events are frozen.
- `start_experiment()` runs *before* the work, so a crash still leaves a record. `finish_experiment()` sets the outcome once.

### marketlab/research/holdout.py

- `ensure_outside_holdout(start, end, periods)` is the gate every future research loader must call. It refuses:
  - an overlap with the holdout;
  - research while no holdout is defined;
  - datetimes without a timezone.
- `open_final_holdout()` is the only door. It needs an exact confirmation sentence, records the access, and refuses a holdout that was contaminated.

### Dependency direction

`config` depends on nothing in MarketLab. `research` depends on `config`. `__main__` depends on both. Future modules must keep these rules (CLAUDE.md §9):

- `risk` never imports `strategies`;
- `ui` holds no calculations;
- `data` generates no signals.

## What M2 added: the data engine

```text
MT5 export ──data import──► data/raw/XAUUSD/<file>        (copied, SHA-256 checked, read-only)
                                   │
                    data/reader.py │ read_bars(): every row kept, line numbers kept,
                                   │ encoding detected, bad cells flagged
                                   ▼
                 timeutils.py      server time ──► UTC (configured broker clock; DST-aware;
                                   │                impossible local times flagged, not guessed)
                                   ▼
                data/validation.py validate_bars(): duplicates, gaps, OHLC, prices, volumes,
                                   │ alignment, Saturdays, outliers -> per-row flags + report
                                   ▼
                  data/pipeline.py data/processed/<dataset_id>.csv   (all rows + flags column)
                                   data/manifests/<dataset_id>.json  (provenance)
                                   data/manifests/<dataset_id>.validation.json
                                   │
                  data/resample.py └─► higher timeframes, error rows skipped, gaps kept,
                                       candles carry source_bar_count / complete
```

- `data/formats.py`: import layouts from `config/data_formats.yaml`, and the timeframe list (M1–D1).
- `data/raw_store.py`: the only code that writes into `data/raw/`. It refuses to replace a file.
- `data/pipeline.py`: `validate_raw_file()` (no timezone needed) and `process_raw_file()` (full pipeline).
  The dataset id = instrument, timeframe, raw hash and settings hash, so outputs are write-once.
- The data module imports only `config` and `timeutils`. It generates no signals.

## What M4 added: the backtest engine

```text
strategy (none yet) ──► signals.TradeProposal (signal bar, direction, stop, target)
                                   │
  config/instruments.yaml ──► instruments/model.py  InstrumentModel (tick maths, lot rounding)
                          └─► instruments/costs.py  CostModel (spread, slippage, commission, swap;
                                   │                 refuses if anything is missing)
                                   ▼
            risk/sizing.py   size_position()  (never imports strategies)
                                   ▼
            backtest/engine.py run_backtest(): next-bar-open entries, bid/ask fills,
                                   │            gaps, conservative ambiguity, one position
                                   ▼
            backtest/metrics.py  compute_metrics() + plain-English descriptions
            backtest/report.py   text + HTML (SVG equity curve), assumptions, limitations
            backtest/runner.py   run_experiment(): holdout check -> registry start ->
                                 backtest -> reports -> registry finish (or 'failed')
```

- `analysis/sessions.py`: which configured sessions a moment falls in. Used for session
  restrictions and the by-session breakdown.
- Dependency rules hold: `risk` imports only `instruments`. `backtest` imports `risk`, `instruments`,
  `signals` and `research`, never `strategies`. A test checks that `risk` never imports `strategies`.

## What M5 added: validation and verdict

```text
research/validation.py
  readiness_problems(config)      -> what is missing before validation may run
  run_validation(strategy, ctx)   -> summary experiment started
     walk_forward_windows(dev)    -> run_experiment per fold          (base costs)
     development (full)           -> run_experiment                   (base costs)
     validation x spread 1.0/1.5/2.0 -> run_experiment                (headline = 1.0)
     validation zero-cost         -> run_experiment                   (comparison only)
     parameter grid (dev only)    -> run_experiment per value
     bootstrap_ci(headline R)     -> 95% interval, fixed seed
     check_criteria(...)          -> INVALID / INCONCLUSIVE / FAIL / PASS
  -> summary experiment finished with the verdict; reports/validation_<id>/
  run_final_holdout_evaluation()  -> open_final_holdout() -> HoldoutGrant -> run_experiment(holdout_grant=...)
```

- `slice_for_window()` gives each run the window's bars plus warm-up bars before it, never after.
- `research/holdout.py`: `HoldoutGrant` and `verify_grant()`. `backtest/runner.py` refuses a holdout
  date range without a verified grant.
- A strategy is passed in as `StrategyUnderTest(name, version, generate, params, warmup_bars, approved)`,
  so validation does not import `strategies/` (none exists yet).

## What M3 added: strategy MLH-1 v0.1

```text
analysis/indicators.py     true_range(), atr_sma()            (row i uses rows <= i only)
analysis/opening_range.py  opening_ranges(), local_to_utc()   (IANA local clock, DST-safe)
          │
strategies/mlh1.py   scan_days()  -> one row per London day: signal or skip reason
                     generate()   -> TradeProposal(stop, target, exit_at, explanation)
                     strategy_under_test() -> StrategyUnderTest for research/validation.py
          │
backtest/engine.py   optional time exit: proposal.exit_at -> closed at that bar's open
```

- `strategies` imports `analysis`, `signals` and `research.validation` (for the package type). Nothing
  in `risk` or `backtest` imports `strategies`.
- `tests/test_strategies/test_mlh1.py` pins the hash of `docs/STRATEGY_RULES.md`. Changing the
  approved rules fails the suite until the version is bumped.

## The `validate` command

```text
python -m marketlab validate DATASET
  readiness_problems(config)            -> stop (exit 2) if anything is missing
  research/datasets.py load_research_dataset()
        manifest exists, base dataset, file SHA-256 == manifest, error rows handled
  strategies.APPROVED_STRATEGIES[name]  -> timeframe check, strategy_under_test()
  research/validation.py run_validation()  (or run_final_holdout_evaluation() with --final-holdout)
  -> prints verdict, checks, summary experiment id, report paths
```

## The dashboard (`marketlab/ui/`)

```text
ui/auth.py         PBKDF2 password hash and verify; MARKETLAB_UI_PASSWORD_HASH (.env or environment)
ui/data_access.py  read-only: config status, manifests, SQLite (mode=ro), report files -> DataFrames
ui/app.py          Streamlit layout only: sign-in gate, then Overview / Validations / Experiments /
                   Datasets / Strategy rules / Holdout log
```

- No calculations in `ui/`. Numbers come from the stored metrics, criteria checks and the engine's
  `<experiment>.trades.csv`.
- Paths can be overridden with `MARKETLAB_CONFIG_DIR`, `MARKETLAB_DB_PATH`, `MARKETLAB_DATA_ROOT`,
  `MARKETLAB_REPORT_DIR` and `MARKETLAB_ENV_FILE` (used on the server and in tests).
- Tests drive the real app with Streamlit's `AppTest`: the password gate, and every page on empty
  and on real recorded data.

## Conventions

- **Time:** everything internal is UTC. Config dates are UTC calendar days, with both ends included. Timezones are IANA names (DST-aware), never fixed offsets.
- **Unknown values:** stay `null` and are reported, never defaulted to zero.
- **Tests:** never touch the real `config/`, `db/` or `logs/`. They work on temporary copies (`tests/conftest.py`).

## Planned next (not built)

Nothing is planned without owner approval. M5 can produce a real verdict for MLH-1 once real data and the owner's settings exist.
