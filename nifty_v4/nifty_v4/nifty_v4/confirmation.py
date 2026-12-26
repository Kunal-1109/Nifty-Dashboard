"""SECTION 12 - Confirmation engine (candle based): Engulfing 35 + Strong candle 35 + Liquidity reclaim 30."""
from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd

from .config import DEFAULT, Config
from .data import atr
from .setup import SetupResult


@dataclass
class ConfirmationResult:
    direction: str
    score: float = 0.0
    components: dict = field(default_factory=dict)


def detect_confirmation(df5: pd.DataFrame, direction: str, setup: SetupResult | None = None,
                        cfg: Config = DEFAULT) -> ConfirmationResult:
    cw = cfg.conf_weights
    comp = {
        "engulfing": {"points": 0.0, "max": cw.engulfing, "found": False, "detail": "no"},
        "strong_candle": {"points": 0.0, "max": cw.strong_candle, "found": False, "detail": "no"},
        "liquidity_reclaim": {"points": 0.0, "max": cw.liquidity_reclaim, "found": False, "detail": "no"},
    }
    res = ConfirmationResult(direction, 0.0, comp)
    if len(df5) < 4:
        return res
    s = 1 if direction == "BUY" else -1
    last, prev = df5.iloc[-1], df5.iloc[-2]
    a = float(atr(df5).iloc[-1])
    lo, lc, po, pc = last["open"], last["close"], prev["open"], prev["close"]

    # Engulfing: last body fully covers the previous opposite-colour body
    if s * (lc - lo) > 0 and s * (pc - po) < 0 and s * lc >= s * po and s * lo <= s * pc:
        comp["engulfing"].update(points=cw.engulfing, found=True, detail="body engulfs previous candle")

    # Strong candle: body >= 60% of range and >= 0.8 ATR, in trade direction
    rng = last["high"] - last["low"]
    body = s * (lc - lo)
    if rng > 0 and body > 0 and body / rng >= 0.6 and body >= 0.8 * a:
        q = min(1.0, body / (1.2 * a))
        comp["strong_candle"].update(points=round(cw.strong_candle * q, 1), found=True,
                                     detail=f"body {body:.1f}pts ({body / rng:.0%} of range)")

    # Liquidity reclaim: a recent bar traded to/through the level and the close is back on the right side
    level = None
    if setup is not None:
        if setup.zone_top is not None:
            level = setup.zone_top if s > 0 else setup.zone_bottom
        elif setup.sweep_level is not None:
            level = setup.sweep_level
    if level is not None:
        recent = df5.iloc[-3:]
        touched = (recent["low"] <= level).any() if s > 0 else (recent["high"] >= level).any()
        if touched and s * (lc - level) > 0:
            comp["liquidity_reclaim"].update(points=cw.liquidity_reclaim, found=True,
                                             detail=f"closed back {'above' if s > 0 else 'below'} {level:.1f}")
    res.score = round(sum(v["points"] for v in comp.values()), 1)
    return res
