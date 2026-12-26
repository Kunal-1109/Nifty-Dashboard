"""SECTION 16 - Trade engine: entry, stop loss, target, RR, active-trade tracking."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

import pandas as pd

from .config import DEFAULT, Config
from .data import atr
from .setup import SetupResult
from .structure import detect_swings


@dataclass
class TradePlan:
    direction: str
    entry: float
    sl: float
    tp: float

    @property
    def risk(self) -> float:
        return abs(self.entry - self.sl)

    @property
    def rr(self) -> float:
        return round(abs(self.tp - self.entry) / self.risk, 2) if self.risk else 0.0


def build_plan(df5: pd.DataFrame, setup: SetupResult, cfg: Config = DEFAULT) -> Optional[TradePlan]:
    """Entry = close of confirmation candle. SL = beyond the sweep extreme (+ATR buffer).
    Target = nearest opposing swing liquidity if it offers >= min_rr, else default_rr."""
    if setup.sweep_extreme is None:
        return None
    s = 1 if setup.direction == "BUY" else -1
    entry = float(df5["close"].iloc[-1])
    a = float(atr(df5).iloc[-1])
    sl = setup.sweep_extreme - s * cfg.sl_buffer_atr * a
    risk = s * (entry - sl)
    if risk <= 0 or risk > cfg.max_risk_atr * a:
        return None
    tp = entry + s * cfg.default_rr * risk
    kind = "high" if s > 0 else "low"
    liq = [w.price for w in detect_swings(df5.iloc[-cfg.setup_lookback * 3:], cfg.swing_n)
           if w.kind == kind and s * (w.price - entry) > cfg.min_rr * risk]
    if liq:
        tp = min(liq) if s > 0 else max(liq)
        if abs(tp - entry) < cfg.default_rr * risk:     # never settle for less than default RR
            tp = entry + s * cfg.default_rr * risk
    plan = TradePlan(setup.direction, round(entry, 2), round(sl, 2), round(tp, 2))
    return plan if plan.rr >= cfg.min_rr else None


@dataclass
class ActiveTrade:
    plan: TradePlan
    opened_at: pd.Timestamp
    qty: int = 0
    signal_id: str = ""
    status: str = "OPEN"          # OPEN | TP | SL | EOD
    exit_price: float | None = None
    closed_at: pd.Timestamp | None = None
    mfe: float = 0.0              # max favourable excursion (points)
    mae: float = 0.0              # max adverse excursion (points)
    meta: dict = field(default_factory=dict)

    @property
    def s(self):
        return 1 if self.plan.direction == "BUY" else -1

    def update(self, ts, high: float, low: float, close: float, open_: float | None = None) -> bool:
        """Feed one completed candle. Returns True if the trade just closed.
        If SL and TP are both inside one candle the SL is assumed hit first (conservative)."""
        if self.status != "OPEN":
            return False
        p = self.plan
        fav = (high if self.s > 0 else low) - p.entry
        adv = (low if self.s > 0 else high) - p.entry
        self.mfe = max(self.mfe, self.s * fav)
        self.mae = min(self.mae, self.s * adv)
        sl_hit = low <= p.sl if self.s > 0 else high >= p.sl
        tp_hit = high >= p.tp if self.s > 0 else low <= p.tp
        if sl_hit:
            fill = p.sl
            if open_ is not None and self.s * (open_ - p.sl) < 0:   # gapped through the stop -> fill at the open
                fill = open_
            return self._close("SL", fill, ts)
        if tp_hit:
            return self._close("TP", p.tp, ts)
        return False

    def force_close(self, ts, price: float, reason: str = "EOD") -> bool:
        return self._close(reason, price, ts) if self.status == "OPEN" else False

    def _close(self, status, price, ts):
        self.status, self.exit_price, self.closed_at = status, float(price), ts
        return True

    @property
    def pnl_points(self) -> float:
        if self.exit_price is None:
            return 0.0
        return round(self.s * (self.exit_price - self.plan.entry), 2)

    @property
    def r_multiple(self) -> float:
        return round(self.pnl_points / self.plan.risk, 2) if self.plan.risk else 0.0

    def unrealized(self, price: float) -> float:
        return round(self.s * (price - self.plan.entry), 2)
