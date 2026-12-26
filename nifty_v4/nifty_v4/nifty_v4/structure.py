"""SECTION 07 - Structure engine: swings, latest structure, BOS, CHoCH."""
from __future__ import annotations

from dataclasses import dataclass

import pandas as pd


@dataclass(frozen=True)
class Swing:
    idx: int          # integer position of the swing candle
    ts: pd.Timestamp
    price: float
    kind: str         # "high" | "low"


@dataclass(frozen=True)
class StructureEvent:
    idx: int          # bar at which the break was confirmed (close beyond level)
    ts: pd.Timestamp
    kind: str         # "BOS" | "CHOCH"
    direction: int    # +1 bullish, -1 bearish
    level: float
    swing_idx: int


def detect_swings(df: pd.DataFrame, n: int = 2) -> list[Swing]:
    """Fractal swings: a high/low strictly beyond the n candles either side.
    A swing at i is only known once candle i+n has closed (no look-ahead)."""
    h, l, idx = df["high"].values, df["low"].values, df.index
    out: list[Swing] = []
    for i in range(n, len(df) - n):
        if h[i] > h[i - n:i].max() and h[i] > h[i + 1:i + n + 1].max():
            out.append(Swing(i, idx[i], float(h[i]), "high"))
        if l[i] < l[i - n:i].min() and l[i] < l[i + 1:i + n + 1].min():
            out.append(Swing(i, idx[i], float(l[i]), "low"))
    return out


def structure_events(df: pd.DataFrame, swings: list[Swing], n: int = 2) -> list[StructureEvent]:
    """Scan candles chronologically. A close beyond the latest unbroken swing is
    BOS if it continues the prevailing direction, CHOCH if it reverses it."""
    events: list[StructureEvent] = []
    closes, idx = df["close"].values, df.index
    by_conf = sorted(swings, key=lambda s: s.idx)
    hi: Swing | None = None
    lo: Swing | None = None
    trend, k = 0, 0
    for i in range(len(df)):
        while k < len(by_conf) and by_conf[k].idx + n <= i:      # swing confirmed
            s = by_conf[k]
            if s.kind == "high":
                hi = s
            else:
                lo = s
            k += 1
        c = closes[i]
        if hi is not None and c > hi.price:
            events.append(StructureEvent(i, idx[i], "CHOCH" if trend < 0 else "BOS", 1, hi.price, hi.idx))
            trend, hi = 1, None
        elif lo is not None and c < lo.price:
            events.append(StructureEvent(i, idx[i], "CHOCH" if trend > 0 else "BOS", -1, lo.price, lo.idx))
            trend, lo = -1, None
    return events


def bos(df, swings=None, n: int = 2):
    """Latest Break of Structure (or None)."""
    swings = swings if swings is not None else detect_swings(df, n)
    ev = [e for e in structure_events(df, swings, n) if e.kind == "BOS"]
    return ev[-1] if ev else None


def choch(df, swings=None, n: int = 2):
    """Latest Change of Character (or None)."""
    swings = swings if swings is not None else detect_swings(df, n)
    ev = [e for e in structure_events(df, swings, n) if e.kind == "CHOCH"]
    return ev[-1] if ev else None


@dataclass
class Structure:
    swing_highs: list
    swing_lows: list
    label: str                    # "bullish" | "bearish" | "consolidation"
    seq_score: float              # -1..+1 from HH/HL vs LH/LL sequence
    last_high: Swing | None
    last_low: Swing | None
    events: list
    last_event: StructureEvent | None


def latest_structure(df: pd.DataFrame, n: int = 2, lookback_swings: int = 4) -> Structure:
    swings = detect_swings(df, n)
    highs = [s for s in swings if s.kind == "high"]
    lows = [s for s in swings if s.kind == "low"]

    def seq(pts):
        pts = pts[-(lookback_swings + 1):]
        moves = [1 if b.price > a.price else -1 for a, b in zip(pts, pts[1:])]
        return sum(moves) / len(moves) if moves else 0.0

    s = (seq(highs) + seq(lows)) / 2
    label = "bullish" if s >= 0.5 else "bearish" if s <= -0.5 else "consolidation"
    events = structure_events(df, swings, n)
    return Structure(highs, lows, label, s, highs[-1] if highs else None,
                     lows[-1] if lows else None, events, events[-1] if events else None)
