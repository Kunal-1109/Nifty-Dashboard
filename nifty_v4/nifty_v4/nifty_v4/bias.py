"""SECTION 10 - Bias engine. Daily 60% / Hourly 25% / 15m 15%. Score 0-100 (50 neutral)."""
from __future__ import annotations

from dataclasses import dataclass

from .config import DEFAULT, Config
from .mtf import MTFResult


@dataclass
class BiasResult:
    score: float          # 0-100, >50 bullish
    direction: str        # "BUY" | "SELL" | "NEUTRAL"
    strength: float       # 0-100, distance from neutral

    def aligned(self, direction: str) -> float:
        """Bias score from the point of view of a trade direction (BUY: score, SELL: 100-score)."""
        return self.score if direction == "BUY" else 100 - self.score


def bias_score(daily: float, hourly: float, m15: float, cfg: Config = DEFAULT) -> float:
    w = cfg.bias_weights
    return round(w.daily * daily + w.hourly * hourly + w.m15 * m15, 1)


def bias_from_scores(daily, hourly, m15, cfg: Config = DEFAULT) -> BiasResult:
    s = bias_score(daily, hourly, m15, cfg)
    t = cfg.bias_threshold
    direction = "BUY" if s >= t else "SELL" if s <= 100 - t else "NEUTRAL"
    return BiasResult(s, direction, round(abs(s - 50) * 2, 1))


def compute_bias(mtf: MTFResult, cfg: Config = DEFAULT) -> BiasResult:
    return bias_from_scores(mtf.daily.score, mtf.hourly.score, mtf.m15.score, cfg)
