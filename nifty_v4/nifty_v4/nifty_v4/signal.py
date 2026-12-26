"""SECTION 15 - Signal engine: creation, deactivation and de-duplication rules."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

import pandas as pd

from .config import DEFAULT, Config
from .trade import TradePlan


@dataclass
class Signal:
    id: str
    direction: str                   # BUY | SELL
    created_at: pd.Timestamp
    plan: TradePlan
    quality: float
    setup_key: tuple
    bar_created: int
    active: bool = True
    deactivated_reason: str = ""


class SignalEngine:
    """
    Creation   : state READY, quality >= min_quality, plan RR >= min_rr, risk manager allows, before cut-off time.
    Deactivate : (a) price closes beyond SL before the trade is taken, (b) bias flips against it,
                 (c) expires after `signal_expiry_bars`, (d) trade finished, (e) opposite signal created.
    Dedupe     : one signal per setup_key (same sweep event); cooldown bars after any signal in the same direction;
                 only one active signal at a time.
    """

    def __init__(self, cfg: Config = DEFAULT):
        self.cfg = cfg
        self.signals: list[Signal] = []
        self._seen: set = set()
        self._last_bar: dict[str, int] = {}
        self._n = 0

    @property
    def active(self) -> Optional[Signal]:
        for s in reversed(self.signals):
            if s.active:
                return s
        return None

    def is_duplicate(self, direction: str, setup_key: tuple, bar: int) -> bool:
        if setup_key in self._seen:
            return True
        last = self._last_bar.get(direction)
        if last is not None and bar - last < self.cfg.signal_cooldown_bars:
            return True
        return self.active is not None

    def create(self, direction, ts, plan: TradePlan, quality, setup_key, bar) -> Optional[Signal]:
        if quality < self.cfg.min_quality or plan.rr < self.cfg.min_rr:
            return None
        if ts.strftime("%H:%M") > self.cfg.no_new_trades_after:
            return None
        if self.is_duplicate(direction, setup_key, bar):
            return None
        self._n += 1
        sig = Signal(f"S{self._n:04d}", direction, ts, plan, quality, setup_key, bar)
        self.signals.append(sig)
        self._seen.add(setup_key)
        self._last_bar[direction] = bar
        return sig

    def deactivate(self, sig: Signal, reason: str):
        if sig.active:
            sig.active, sig.deactivated_reason = False, reason

    def review(self, sig: Signal, bar: int, last_close: float, bias_direction: str, trade_taken: bool) -> Optional[str]:
        """Apply deactivation rules to a pending signal; returns the reason if it was deactivated."""
        if not sig.active or trade_taken:
            return None
        s = 1 if sig.direction == "BUY" else -1
        reason = None
        if s * (last_close - sig.plan.sl) <= 0:
            reason = "price closed beyond SL"
        elif bias_direction not in (sig.direction, "NEUTRAL"):
            reason = "bias flipped"
        elif bar - sig.bar_created > self.cfg.signal_expiry_bars:
            reason = "expired"
        if reason:
            self.deactivate(sig, reason)
        return reason
