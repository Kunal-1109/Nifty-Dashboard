"""SECTION 13 - Trade quality engine: Bias x 40% + Setup x 35% + Confirmation x 25%."""
from __future__ import annotations

from .config import DEFAULT, Config


def trade_quality(bias_aligned: float, setup: float, confirmation: float, cfg: Config = DEFAULT) -> float:
    """All inputs 0-100 (bias from the trade direction's viewpoint). Output 0-100."""
    q = cfg.quality_weights
    return round(q.bias * bias_aligned + q.setup * setup + q.confirmation * confirmation, 1)
