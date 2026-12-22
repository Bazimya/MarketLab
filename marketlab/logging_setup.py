"""Logging: one place that decides how MarketLab writes its log messages.

Messages go to the terminal and to logs/marketlab.log, with UTC timestamps, so a
research run leaves a readable trail. Calling setup_logging() twice doesn't
duplicate lines.
"""

from __future__ import annotations

import logging
import time
from pathlib import Path
from typing import Optional

from marketlab.config import PROJECT_ROOT

DEFAULT_LOG_DIR = PROJECT_ROOT / "logs"
LOGGER_NAME = "marketlab"


def setup_logging(log_dir: Optional[Path] = DEFAULT_LOG_DIR, level: int = logging.INFO) -> logging.Logger:
    """Configure and return the 'marketlab' logger. Pass log_dir=None to skip the log file."""
    logger = logging.getLogger(LOGGER_NAME)
    logger.setLevel(level)
    logger.propagate = False

    for handler in list(logger.handlers):  # makes repeated calls safe
        logger.removeHandler(handler)
        handler.close()

    formatter = logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s", "%Y-%m-%dT%H:%M:%SZ")
    formatter.converter = time.gmtime  # timestamps in UTC

    console = logging.StreamHandler()
    console.setFormatter(formatter)
    logger.addHandler(console)

    if log_dir is not None:
        log_dir = Path(log_dir)
        log_dir.mkdir(parents=True, exist_ok=True)
        file_handler = logging.FileHandler(log_dir / "marketlab.log", encoding="utf-8")
        file_handler.setFormatter(formatter)
        logger.addHandler(file_handler)

    return logger
