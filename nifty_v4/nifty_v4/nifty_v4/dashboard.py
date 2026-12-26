"""SECTION 19 - Dashboard (terminal layout): Header / State / Scores / Reason panel / Trade panel / Journal button."""
from __future__ import annotations

from .engine import Snapshot

W = 78


def _bar(v: float, width: int = 20) -> str:
    n = int(round(max(0, min(100, v)) / 100 * width))
    return "█" * n + "░" * (width - n)


def render_text(snap: Snapshot, stats: dict | None = None) -> str:
    L = ["═" * W, f" NIFTY FRAMEWORK V4   {snap.ts:%Y-%m-%d %H:%M}   price {snap.price:,.2f}".ljust(W - 1), "═" * W,
         f" STATE : {snap.state.value}    BIAS: {snap.direction}    MTF: {snap.mtf.alignment}", "─" * W, " SCORES"]
    sc = snap.to_dict()["scores"]
    for k in ("daily", "hourly", "m15", "bias", "setup", "confirmation", "quality"):
        L.append(f"   {k:<13}{_bar(sc[k])} {sc[k]:5.1f}")
    L += ["─" * W, " REASON PANEL"]
    L += [f"   {k:<13}{v}" for k, v in snap.reasons.items()] or ["   (no directional bias - no reasons to show)"]
    L += ["─" * W, " TRADE PANEL"]
    t, p = snap.active, snap.plan
    if t:
        L.append(f"   ACTIVE {t.plan.direction} x{t.qty} entry {t.plan.entry} SL {t.plan.sl} TP {t.plan.tp} "
                 f"RR {t.plan.rr} | P&L {t.unrealized(snap.price):+.1f} pts")
    elif p:
        L.append(f"   PLAN   {p.direction} entry {p.entry} SL {p.sl} TP {p.tp} RR {p.rr}")
    else:
        L.append("   no trade")
    if snap.risk_note:
        L.append(f"   risk: {snap.risk_note}")
    if stats:
        L += ["─" * W, f" [J] JOURNAL  trades {stats['trades']}  win {stats['win_rate']}%  exp {stats['expectancy_r']}R  "
                       f"total {stats['total_r']}R  maxDD {stats['max_drawdown_r']}R"]
    L.append("═" * W)
    return "\n".join(L)
