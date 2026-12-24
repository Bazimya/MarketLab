"""Strategy signal generators. Only owner-approved strategy versions live here (docs/STRATEGY_RULES.md, docs/STRATEGY_RULES_MLH2.md, docs/STRATEGY_RULES_MLH3.md).

APPROVED_STRATEGIES maps a strategy name to its module. Each module provides NAME, VERSION,
TIMEFRAME, APPROVAL, SENSITIVITY_GRID and strategy_under_test().
"""

from marketlab.strategies import mlh1, mlh2, mlh3

APPROVED_STRATEGIES = {mlh1.NAME: mlh1, mlh2.NAME: mlh2, mlh3.NAME: mlh3}
