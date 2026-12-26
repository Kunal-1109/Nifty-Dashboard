"""SECTION 08 - Trend engine. Score 0-100: 100 = strongly bullish, 0 = strongly bearish, 50 = neutral."""
from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from .config import DEFAULT, Config
from .structure import latest_structure


@dataclass
class TrendResult:
    trend: str          # "Bullish" | "Bearish" | "Transition"
    score: float        # 0-100
    structure: str
    last_event: str     # e.g. "BOS up" / "CHOCH down" / "none"


def classify(score: float, cfg: Config = DEFAULT) -> str:
    if score >= cfg.bullish_threshold:
        return "Bullish"
    if score <= 100 - cfg.bullish_threshold:
        return "Bearish"
    return "Transition"


def trend_score(df: pd.DataFrame, cfg: Config = DEFAULT) -> TrendResult:
    if len(df) < 2 * cfg.swing_n + 3:
        return TrendResult("Transition", 50.0, "consolidation", "none")
    st = latest_structure(df, cfg.swing_n)
    e = 0.0
    desc = "none"
    if st.last_event is not None:
        ev = st.last_event
        # BOS confirms the trend; a CHOCH is a warning, so it counts only half.
        e = ev.direction * (1.0 if ev.kind == "BOS" else 0.5)
        desc = f"{ev.kind} {'up' if ev.direction > 0 else 'down'}"
    raw = 0.75 * st.seq_score + 0.25 * e
    score = max(0.0, min(100.0, 50 + 50 * raw))
    return TrendResult(classify(score, cfg), round(score, 1), st.label, desc)
