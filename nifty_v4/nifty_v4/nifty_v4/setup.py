"""SECTION 11 - Setup engine: Liquidity sweep (35) + Displacement (25) + FVG (20) + Retest (20) = 100.

Sell setups are detected by mirroring prices (negating and swapping high/low) and
running the buy logic, so there is exactly one implementation to test.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from .config import DEFAULT, Config
from .data import atr

STAGES = ("none", "sweep", "displaced", "fvg", "retest")


@dataclass
class SetupResult:
    direction: str                      # "BUY" | "SELL"
    score: float = 0.0
    stage: str = "none"
    components: dict = field(default_factory=dict)   # name -> {"points","max","found","detail"}
    sweep_level: float | None = None
    sweep_extreme: float | None = None
    sweep_ts: pd.Timestamp | None = None
    zone_top: float | None = None       # FVG zone, ordered top>bottom in real price terms
    zone_bottom: float | None = None

    @property
    def key(self):
        """Identity of this setup (used for signal de-duplication)."""
        return (self.direction, self.sweep_ts, None if self.sweep_level is None else round(self.sweep_level, 1))


def _swing_lows(l: np.ndarray, n: int):
    return [i for i in range(n, len(l) - n) if l[i] < l[i - n:i].min() and l[i] < l[i + 1:i + n + 1].min()]


def _find_buy(o, h, l, c, a, n: int, cfg: Config):
    """Core buy-side logic on arrays. Returns dict of findings (coordinates in buy space)."""
    N = len(c)
    res = {"sweep": None, "disp": None, "fvg": None, "retest": None}
    # --- liquidity sweep: wick below a confirmed swing low, close back above it
    cands = []
    for s in _swing_lows(l, n):
        lvl = l[s]
        for j in range(s + n + 1, N):
            if l[j] < lvl:
                if c[j] > lvl:
                    cands.append((j, s, lvl))
                break                      # first violation of the level decides
    # drop sweeps invalidated by a later close back beneath the level
    cands = [(j, s, lvl) for j, s, lvl in cands if not (c[j + 1:] < lvl).any()]
    if not cands:
        return res
    j, s, lvl = max(cands, key=lambda t: t[0])
    res["sweep"] = {"idx": j, "level": lvl, "extreme": float(l[j:].min())}

    # --- displacement: strongest bullish body after the sweep
    body = c - o
    best, bq = None, 0.0
    for k in range(j + 1, N):
        if body[k] > 0 and body[k] >= 0.8 * a[k]:
            q = min(1.0, body[k] / (1.5 * a[k]))
            if q > bq:
                best, bq = k, q
    if best is None:
        return res
    res["disp"] = {"idx": best, "quality": bq}

    # --- FVG: bullish gap low[k+1] > high[k-1], most recent unfilled one after the sweep
    for k in range(N - 2, j, -1):
        if l[k + 1] > h[k - 1] and (l[k + 1] - h[k - 1]) >= 0.1 * a[k]:
            bottom, top = float(h[k - 1]), float(l[k + 1])
            if (c[k + 2:] < bottom).any():
                continue                   # filled through -> void
            res["fvg"] = {"idx": k, "bottom": bottom, "top": top}
            # --- retest: price trades back into the gap and holds (close not below bottom)
            for m in range(k + 2, N):
                if l[m] <= top and c[m] >= bottom:
                    res["retest"] = {"idx": m}
                    break
            break
    return res


def detect_setup(df5: pd.DataFrame, direction: str, cfg: Config = DEFAULT) -> SetupResult:
    w = df5.iloc[-cfg.setup_lookback:]
    w = w[w.index.normalize() == w.index[-1].normalize()]      # intraday framework: setups never span sessions
    out = SetupResult(direction)
    sw = cfg.setup_weights
    mx = {"liquidity_sweep": sw.liquidity, "displacement": sw.displacement, "fvg": sw.fvg, "retest": sw.retest}
    out.components = {k: {"points": 0.0, "max": v, "found": False, "detail": "not found"} for k, v in mx.items()}
    if len(w) < 8:
        return out
    a = atr(df5).reindex(w.index).values
    o, h, l, c = (w[x].values.astype(float) for x in ("open", "high", "low", "close"))
    sign = 1.0
    if direction == "SELL":
        o, c, h, l, sign = -o, -c, -l, -h, -1.0
    f = _find_buy(o, h, l, c, a, cfg.swing_n, cfg)
    idx = w.index

    def back(x):
        return float(sign * x)

    if f["sweep"]:
        s = f["sweep"]
        out.sweep_level, out.sweep_extreme, out.sweep_ts = back(s["level"]), back(s["extreme"]), idx[s["idx"]]
        out.components["liquidity_sweep"] = {"points": sw.liquidity, "max": sw.liquidity, "found": True,
                                             "detail": f"swept {out.sweep_level:.1f} at {idx[s['idx']]:%H:%M}"}
        out.stage = "sweep"
    if f["disp"]:
        q = f["disp"]["quality"]
        out.components["displacement"] = {"points": round(sw.displacement * q, 1), "max": sw.displacement, "found": True,
                                          "detail": f"strength {q:.0%} at {idx[f['disp']['idx']]:%H:%M}"}
        out.stage = "displaced"
    if f["fvg"]:
        g = f["fvg"]
        top, bot = (back(g["top"]), back(g["bottom"]))
        out.zone_top, out.zone_bottom = max(top, bot), min(top, bot)
        out.components["fvg"] = {"points": sw.fvg, "max": sw.fvg, "found": True,
                                 "detail": f"gap {out.zone_bottom:.1f}-{out.zone_top:.1f}"}
        out.stage = "fvg"
    if f["retest"]:
        out.components["retest"] = {"points": sw.retest, "max": sw.retest, "found": True,
                                    "detail": f"retested at {idx[f['retest']['idx']]:%H:%M}"}
        out.stage = "retest"
    out.score = round(sum(v["points"] for v in out.components.values()), 1)
    return out
