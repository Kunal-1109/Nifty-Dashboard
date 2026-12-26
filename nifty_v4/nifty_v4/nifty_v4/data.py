"""SECTION 06 - Data engine: loading, validation, resampling."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

OHLCV = ["open", "high", "low", "close", "volume"]
SESSION_START, SESSION_END = "09:15", "15:30"   # NSE cash/index session (IST)


@dataclass
class ValidationReport:
    rows_in: int = 0
    rows_out: int = 0
    duplicates_removed: int = 0
    invalid_removed: int = 0
    nan_removed: int = 0
    missing_bars: int = 0
    gaps: list = field(default_factory=list)   # [(day, n_missing)]

    @property
    def ok(self) -> bool:
        return not (self.duplicates_removed or self.invalid_removed or self.nan_removed or self.missing_bars)

    def summary(self) -> str:
        return (f"rows {self.rows_in}->{self.rows_out}, dup={self.duplicates_removed}, "
                f"invalid={self.invalid_removed}, nan={self.nan_removed}, missing_bars={self.missing_bars}")


def _normalise(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    df.columns = [str(c).strip().lower() for c in df.columns]
    ren = {"date": "datetime", "timestamp": "datetime", "time": "datetime", "o": "open",
           "h": "high", "l": "low", "c": "close", "v": "volume", "vol": "volume"}
    df = df.rename(columns=ren)
    if "datetime" in df.columns:
        df["datetime"] = pd.to_datetime(df["datetime"])
        df = df.set_index("datetime")
    elif not isinstance(df.index, pd.DatetimeIndex):
        raise ValueError("data needs a 'datetime' column or DatetimeIndex")
    for c in ("open", "high", "low", "close"):
        if c not in df.columns:
            raise ValueError(f"missing column: {c}")
    if "volume" not in df.columns:
        df["volume"] = 0.0          # index data has no volume
    if df.index.tz is not None:
        df.index = df.index.tz_convert("Asia/Kolkata").tz_localize(None)
    df.index.name = "datetime"
    return df[OHLCV]


def validate_ohlcv(df: pd.DataFrame, freq_minutes: int = 5):
    """Drop duplicates / NaN / invalid candles, report missing bars. Returns (clean_df, report)."""
    rep = ValidationReport(rows_in=len(df))
    df = _normalise(df)
    n = len(df)
    df = df.dropna(subset=["open", "high", "low", "close"])
    rep.nan_removed = n - len(df)

    n = len(df)
    df = df[~df.index.duplicated(keep="last")].sort_index()
    rep.duplicates_removed = n - len(df)

    n = len(df)
    bad = (
        (df["high"] < df[["open", "close", "low"]].max(axis=1))
        | (df["low"] > df[["open", "close", "high"]].min(axis=1))
        | (df[["open", "high", "low", "close"]] <= 0).any(axis=1)
        | (df["volume"] < 0)
    )
    df = df[~bad]
    rep.invalid_removed = n - len(df)

    # Missing bars: compare each day's count with the expected session grid.
    per_day = (pd.Timestamp("2000-01-01 " + SESSION_END) - pd.Timestamp("2000-01-01 " + SESSION_START)).seconds // 60 // freq_minutes
    if len(df):
        for day, g in df.groupby(df.index.normalize()):
            exp = pd.date_range(f"{day.date()} {SESSION_START}", periods=per_day, freq=f"{freq_minutes}min")
            miss = len(exp.difference(g.index))
            if miss:
                rep.gaps.append((str(day.date()), miss))
                rep.missing_bars += miss
    rep.rows_out = len(df)
    return df, rep


def load_csv(path, max_rows: int = 500_000, freq_minutes: int = 5):
    p = Path(path)
    raw = pd.read_csv(p)
    if len(raw) > max_rows:
        raise ValueError(f"dataset too large: {len(raw)} rows > {max_rows}")
    return validate_ohlcv(raw, freq_minutes)


def resample_ohlc(df: pd.DataFrame, rule: str) -> pd.DataFrame:
    """Resample 5m -> 15m / 1h / 1D, aligned to the 09:15 NSE open."""
    kw = {"offset": "15min"} if rule.lower() in ("1h", "60min") else {}
    agg = {"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"}
    out = df.resample(rule, **kw).agg(agg).dropna(subset=["open", "close"])
    return out


def atr(df: pd.DataFrame, n: int = 14) -> pd.Series:
    pc = df["close"].shift(1)
    tr = pd.concat([df["high"] - df["low"], (df["high"] - pc).abs(), (df["low"] - pc).abs()], axis=1).max(axis=1)
    return tr.rolling(n, min_periods=1).mean()


def synthetic_nifty(days: int = 60, seed: int = 7, start_price: float = 24000.0, start: str = "2026-01-01") -> pd.DataFrame:
    """Regime-switching synthetic 5m NIFTY data for demos/tests. NOT real market data."""
    rng = np.random.default_rng(seed)
    bdays = pd.bdate_range(start, periods=days)
    rows, price, drift = [], start_price, 0.0
    for d in bdays:
        if rng.random() < 0.3:
            drift = rng.choice([-1, 0, 1]) * rng.uniform(0.4, 1.2)       # points per bar
        times = pd.date_range(f"{d.date()} {SESSION_START}", periods=75, freq="5min")
        price *= 1 + rng.normal(0, 0.002)                                # overnight gap
        for t in times:
            vol = price * 0.0005 * (1.8 if t.hour == 9 else 1.0)
            o = price
            c = o + drift + rng.normal(0, vol)
            if rng.random() < 0.04:                                      # impulse candle
                c += rng.choice([-1, 1]) * vol * 3
            wick_u, wick_d = abs(rng.normal(0, vol * 0.6)), abs(rng.normal(0, vol * 0.6))
            if rng.random() < 0.03:
                wick_d *= 4                                              # stop-run style wick
            if rng.random() < 0.03:
                wick_u *= 4
            rows.append((t, o, max(o, c) + wick_u, min(o, c) - wick_d, c, int(rng.integers(1e5, 1e6))))
            price = c
    return pd.DataFrame(rows, columns=["datetime"] + OHLCV).set_index("datetime").round(2)
