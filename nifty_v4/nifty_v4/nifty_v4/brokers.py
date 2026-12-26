"""SECTION 27 - Broker / data API integrations (FUTURE).

Only the interface and a CSV/replay source are implemented. Upstox / Zerodha / Groww / NSE are
deliberately stubs: wiring them needs your credentials and the vendor's current API docs.
Implement `fetch_candles` to return a DataFrame with columns open/high/low/close/volume indexed by
datetime (IST, naive) containing only CLOSED 5-minute candles.
"""
from __future__ import annotations

from abc import ABC, abstractmethod

import pandas as pd

from .data import load_csv, validate_ohlcv


class DataSource(ABC):
    name = "base"

    @abstractmethod
    def fetch(self) -> pd.DataFrame:
        """Return the latest 5m history (closed candles only)."""


class CSVSource(DataSource):
    """Re-reads a CSV each poll - point it at a file another process keeps appending to."""
    name = "csv"

    def __init__(self, path: str):
        self.path = path

    def fetch(self) -> pd.DataFrame:
        return load_csv(self.path)[0]


class ReplaySource(DataSource):
    """Simulated live feed: reveals one more candle on every fetch(). Used for demos and tests."""
    name = "replay"

    def __init__(self, df: pd.DataFrame, start: int):
        self.df, self.i = validate_ohlcv(df)[0], start

    def fetch(self) -> pd.DataFrame:
        self.i = min(self.i + 1, len(self.df))
        return self.df.iloc[: self.i]

    @property
    def exhausted(self) -> bool:
        return self.i >= len(self.df)


class _Stub(DataSource):
    def __init__(self, **creds):
        self.creds = creds

    def fetch(self):
        raise NotImplementedError(f"{self.name} integration is not implemented yet (PRD section 27: future work)")


class UpstoxSource(_Stub):
    name = "upstox"      # TODO: v2 historical/intraday candle endpoints, instrument 'NSE_INDEX|Nifty 50'


class ZerodhaSource(_Stub):
    name = "zerodha"     # TODO: Kite Connect historical_data(instrument_token, from, to, '5minute')


class GrowwSource(_Stub):
    name = "groww"       # TODO


class NSESource(_Stub):
    name = "nse"         # TODO: NSE index data (check licensing/terms before automated use)
