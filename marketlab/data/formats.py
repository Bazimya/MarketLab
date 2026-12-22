"""Import-format definitions (config/data_formats.yaml) and the supported timeframes."""

from __future__ import annotations

from pathlib import Path
from typing import Literal, Optional

import pandas as pd
from pydantic import Field, ValidationError, model_validator

from marketlab.config import DEFAULT_CONFIG_DIR, ConfigError, StrictModel, read_yaml

# Timeframe name -> length in minutes. Only fixed-length timeframes are supported;
# weekly and monthly candles have variable length and aren't needed yet.
TIMEFRAME_MINUTES: dict[str, int] = {"M1": 1, "M5": 5, "M15": 15, "M30": 30, "H1": 60, "H4": 240, "D1": 1440}


def timeframe_delta(timeframe: str) -> pd.Timedelta:
    if timeframe not in TIMEFRAME_MINUTES:
        raise ValueError(f"unknown timeframe '{timeframe}'; supported: {', '.join(TIMEFRAME_MINUTES)}")
    return pd.Timedelta(minutes=TIMEFRAME_MINUTES[timeframe])


class BarColumns(StrictModel):
    open: str
    high: str
    low: str
    close: str
    tick_volume: Optional[str] = None
    volume: Optional[str] = None
    spread: Optional[str] = None


class CsvFormat(StrictModel):
    description: str = ""
    verified: bool = False
    delimiter: str
    decimal: Literal[".", ","] = "."
    datetime_column: Optional[str] = None
    date_column: Optional[str] = None
    time_column: Optional[str] = None
    datetime_format: str
    columns: BarColumns

    @model_validator(mode="after")
    def _one_timestamp_layout(self) -> "CsvFormat":
        if self.datetime_column is None and self.date_column is None:
            raise ValueError("set either datetime_column, or date_column (with optional time_column)")
        if self.datetime_column is not None and (self.date_column or self.time_column):
            raise ValueError("use datetime_column OR date_column/time_column, not both")
        if self.decimal == "," and self.delimiter == ",":
            raise ValueError("a comma can't be both the delimiter and the decimal mark")
        return self


class ValidationSettings(StrictModel):
    outlier_threshold: float = Field(default=10.0, gt=0)


class DataFormatsConfig(StrictModel):
    formats: dict[str, CsvFormat]
    validation: ValidationSettings = Field(default_factory=ValidationSettings)

    def get(self, name: str) -> CsvFormat:
        if name not in self.formats:
            raise ConfigError(f"unknown data format '{name}'; defined: {', '.join(self.formats)}")
        return self.formats[name]


def load_data_formats(config_dir: Path = DEFAULT_CONFIG_DIR) -> DataFormatsConfig:
    path = Path(config_dir) / "data_formats.yaml"
    try:
        return DataFormatsConfig.model_validate(read_yaml(path))
    except ValidationError as exc:
        raise ConfigError(f"{path.name} has invalid values:\n{exc}") from exc
