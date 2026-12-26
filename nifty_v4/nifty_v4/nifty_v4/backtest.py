"""SECTION 23 - Backtest engine (+ walk-forward for SECTION 24).

Methodology
  * Bar-by-bar replay of the exact live engine (V4Engine). At bar i the engine only sees bars <= i.
  * Higher-timeframe trends are recomputed every `bias_recompute_bars` bars from data <= i.
Assumptions
  * Entry at the close of the confirmation candle (+ cfg.slippage_points against you). No commissions modelled.
  * Position size from RiskManager (risk % of running equity).
  * Intraday only: any open trade is flattened at cfg.eod_exit.
Trade evaluation
  * Candle high/low vs SL/TP from the bar after entry. R multiple = pnl_points / initial risk.
Edge cases
  * SL and TP inside the same candle -> SL assumed first (conservative).
  * Gap through the stop -> filled at that candle's open (worse than SL).
  * Missing bars are not interpolated (reported by the data validator).
  * Trades are counted by entry time, so walk-forward test windows do not leak.
"""
from __future__ import annotations

import dataclasses
import time
from dataclasses import dataclass, field

import pandas as pd

from .analytics import compute_stats
from .config import DEFAULT, Config
from .engine import V4Engine


@dataclass
class BacktestResult:
    trades: list
    stats: dict
    engine: V4Engine
    bars: int
    seconds: float
    transitions: int = 0


def run_backtest(df5: pd.DataFrame, cfg: Config = DEFAULT, warmup_days: int = 12, engine: V4Engine | None = None,
                 start_ts=None, progress=None) -> BacktestResult:
    eng = engine or V4Engine(cfg)
    t0 = time.time()
    days = df5.index.normalize()
    uniq = days.unique()
    if len(uniq) <= warmup_days:
        raise ValueError(f"need more than {warmup_days} trading days of data (have {len(uniq)})")
    first = int(days.searchsorted(uniq[warmup_days]))
    mx = cfg.perf.max_bars_5m
    for i in range(first, len(df5)):
        eng.on_bar(df5.iloc[max(0, i + 1 - mx): i + 1])
        if progress and i % 500 == 0:
            progress(i, len(df5))
    closed = eng.journal.all(closed_only=True)
    if start_ts is not None:
        closed = [t for t in closed if pd.Timestamp(t["datetime"]) >= pd.Timestamp(start_ts)]
    return BacktestResult(closed, compute_stats(closed, cfg.risk.capital), eng, len(df5) - first, time.time() - t0,
                          len(eng.state.history))


def walk_forward(df5: pd.DataFrame, cfg: Config = DEFAULT, train_days: int = 40, test_days: int = 20,
                 grid=(60.0, 70.0, 80.0), warmup_days: int = 12) -> list[dict]:
    """Rolling walk-forward: pick min_quality by in-sample expectancy (R), evaluate on the next unseen window."""
    uniq = df5.index.normalize().unique()
    out, s = [], 0
    while s + train_days + test_days <= len(uniq):
        tr_end, te_end = uniq[s + train_days], uniq[s + train_days + test_days - 1] + pd.Timedelta(days=1)
        train = df5[(df5.index >= uniq[s]) & (df5.index < tr_end)]
        best_q, best_e = grid[0], -1e9
        for q in grid:
            c = dataclasses.replace(cfg, min_quality=q)
            r = run_backtest(train, c, warmup_days)
            e = r.stats["expectancy_r"] if r.stats["trades"] >= 3 else -1e8
            if e > best_e:
                best_q, best_e = q, e
        c = dataclasses.replace(cfg, min_quality=best_q)
        both = df5[(df5.index >= uniq[s]) & (df5.index < te_end)]
        r = run_backtest(both, c, warmup_days, start_ts=tr_end)
        out.append({"train": (str(uniq[s].date()), str(tr_end.date())), "test_end": str(te_end.date()),
                    "chosen_min_quality": best_q, "in_sample_expectancy_r": round(best_e, 3) if best_e > -1e7 else None,
                    "oos_trades": r.stats["trades"], "oos_win_rate": r.stats["win_rate"],
                    "oos_expectancy_r": r.stats["expectancy_r"], "oos_total_r": r.stats["total_r"]})
        s += test_days
    return out
