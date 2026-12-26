"""SECTION 17 - Risk management: risk %, position sizing, daily loss limit, trade limits."""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from .config import DEFAULT, RiskConfig


def position_size(entry: float, sl: float, risk: RiskConfig = DEFAULT.risk, equity: float | None = None) -> int:
    """Quantity (in contracts/units, multiple of lot size) such that loss at SL <= risk_pct of capital."""
    per_point = abs(entry - sl)
    if per_point <= 0:
        return 0
    cap = equity if equity is not None else risk.capital
    max_loss = cap * risk.risk_pct / 100.0
    lots = math.floor(max_loss / (per_point * risk.lot_size))
    return max(0, min(lots, risk.max_lots)) * risk.lot_size


@dataclass
class RiskManager:
    cfg: RiskConfig = field(default_factory=lambda: DEFAULT.risk)
    equity: float = 0.0
    day: str = ""
    day_pnl: float = 0.0
    trades_today: int = 0
    consec_losses: int = 0

    def __post_init__(self):
        if not self.equity:
            self.equity = self.cfg.capital

    def _roll(self, ts):
        d = str(ts.date())
        if d != self.day:
            self.day, self.day_pnl, self.trades_today = d, 0.0, 0     # new session; loss streak carries over

    def can_trade(self, ts) -> tuple[bool, str]:
        self._roll(ts)
        c = self.cfg
        if self.trades_today >= c.max_trades_per_day:
            return False, f"max {c.max_trades_per_day} trades/day reached"
        if self.day_pnl <= -c.capital * c.daily_loss_limit_pct / 100.0:
            return False, "daily loss limit hit"
        if self.consec_losses >= c.max_consecutive_losses:
            return False, f"{self.consec_losses} consecutive losses - stand down"
        return True, "ok"

    def size(self, entry: float, sl: float) -> int:
        return position_size(entry, sl, self.cfg, self.equity)

    def on_trade_opened(self, ts):
        self._roll(ts)
        self.trades_today += 1

    def on_trade_closed(self, ts, pnl_money: float):
        self._roll(ts)
        self.day_pnl += pnl_money
        self.equity += pnl_money
        self.consec_losses = self.consec_losses + 1 if pnl_money < 0 else 0
