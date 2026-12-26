import numpy as np
import pandas as pd


def make_df(rows, start="2026-03-02 09:15", freq="5min"):
    """rows: iterable of (open, high, low, close)."""
    idx = pd.date_range(start, periods=len(rows), freq=freq)
    return pd.DataFrame(rows, columns=["open", "high", "low", "close"], index=idx).assign(volume=1000)


def zigzag(points, leg=6, wick=0.2, start="2026-03-02 09:15", freq="5min"):
    """Piece-wise linear close path through `points` -> clean candles with predictable swings."""
    closes = [points[0]]
    for a, b in zip(points, points[1:]):
        closes += list(np.linspace(a, b, leg + 1)[1:])
    rows, prev = [], closes[0]
    for c in closes:
        rows.append((prev, max(prev, c) + (wick if c >= prev else 0), min(prev, c) - (wick if c < prev else 0), c))
        prev = c
    return make_df(rows, start, freq)


def mirror(df):
    """Flip prices around a level -> sell-side twin of a buy scenario."""
    m = df.copy()
    m["open"], m["close"] = 200 - df["open"], 200 - df["close"]
    m["high"], m["low"] = 200 - df["low"], 200 - df["high"]
    return m


def bullish_setup_df():
    """Hand-built: down-drift, swing low 98, sweep to 97 (closes back 98.8), displacement, FVG, retest, engulfing confirm."""
    r = []
    for i in range(10):                        # drift down 105 -> ~100 (bars 0-9)
        o = 105 - i * 0.5
        r.append((o, o + 0.5, o - 0.9, o - 0.4))
    r.append((100.0, 100.2, 98.0, 99.2))       # 10 swing low 98.0
    r.append((99.2, 100.2, 98.9, 99.9))        # 11
    r.append((99.9, 100.6, 99.2, 100.2))       # 12
    for _ in range(4):                         # 13-16 range
        r.append((100.0, 100.8, 99.3, 100.1))
    r.append((100.0, 100.1, 97.0, 98.8))       # 17 SWEEP: wick below 98, close back above
    r.append((98.8, 99.3, 98.6, 99.0))         # 18  (high 99.3 -> FVG bottom)
    r.append((99.0, 101.4, 98.9, 101.2))       # 19 DISPLACEMENT
    r.append((101.2, 101.9, 100.5, 101.6))     # 20 low 100.5 -> FVG top  (gap 99.3-100.5)
    r.append((101.6, 101.8, 101.0, 101.3))     # 21
    r.append((101.3, 101.4, 100.3, 100.9))     # 22 RETEST into gap
    r.append((100.8, 102.3, 100.6, 102.2))     # 23 bullish engulfing + strong close
    return make_df(r)
