# Test fixtures

All files here are **synthetic**, written by hand for tests. They are not real market data
and must never be used for research.

## mt5_bars_M1_SYNTHETIC.csv

An M1 bar file in the *expected* MT5 "Export Bars" layout (tab-separated, `<DATE>` `<TIME>` ... headers).
That layout is not yet verified against a real export from the owner's terminal.
Problems planted on purpose (file line numbers; line 1 is the header):

| Line | Server time | Planted problem | Expected flag(s) |
|---|---|---|---|
| 2–4 | Fri 2024-01-12 21:57–21:59 | none (clean) | — |
| 5 | Sat 2024-01-13 10:00 | Saturday bar | `saturday_record` |
| 6 | Mon 2024-01-15 01:00 | first bar after the weekend | (weekend gap, info only) |
| 7, 8 | 01:01 twice, identical values | identical duplicate | `duplicate_identical` (both rows) |
| 9 | 01:02 | high 2041.10 below low 2041.30 | `invalid_ohlc` |
| 10 | 01:03 | close is the text `abc` | `unparseable_number`, `missing_price` |
| 11 | 01:10 | 6 missing minutes before it (01:04–01:09) | `after_gap`, one `gap` |
| 12 | 01:11:30 | not on a minute boundary | `misaligned_timestamp` |
| 13 | 01:12 | tick volume 0, spread -1 | `zero_tick_volume`, `negative_spread` |
| 14 | 01:11 | earlier than the row before | `unsorted` |

Rows with error-severity flags: lines 9, 10, 12, 13, 14 (5 rows). Weekend gaps: 2. Other gaps: 1.
