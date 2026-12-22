"""Strategy signal generators. Only owner-approved strategy versions live here (docs/STRATEGY_RULES.md).

APPROVED_STRATEGIES maps a strategy name to its module. Each module provides NAME, VERSION,
TIMEFRAME, APPROVAL, SENSITIVITY_GRID and strategy_under_test().
"""

from marketlab.strategies import mlh1

APPROVED_STRATEGIES = {mlh1.NAME: mlh1}
