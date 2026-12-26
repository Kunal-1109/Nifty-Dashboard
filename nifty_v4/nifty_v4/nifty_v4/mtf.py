"""SECTION 09 - Multi-timeframe engine."""
from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from .config import DEFAULT, Config
from .data import resample_ohlc
from .trend import TrendResult, trend_score


@dataclass
class MTFResult:
    daily: TrendResult
    hourly: TrendResult
    m15: TrendResult
    alignment: str      # "All Bullish" | "All Bearish" | "Mixed"


def alignment(daily: str, hourly: str, m15: str) -> str:
    s = {daily, hourly, m15}
    if s == {"Bullish"}:
        return "All Bullish"
    if s == {"Bearish"}:
        return "All Bearish"
    return "Mixed"


def mtf_analysis(df5: pd.DataFrame, cfg: Config = DEFAULT) -> MTFResult:
    d = trend_score(resample_ohlc(df5, "1D"), cfg)
    h = trend_score(resample_ohlc(df5, "1h"), cfg)
    m = trend_score(resample_ohlc(df5, "15min"), cfg)
    return MTFResult(d, h, m, alignment(d.trend, h.trend, m.trend))
