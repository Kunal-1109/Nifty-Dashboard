"""SECTION 22 - Analytics: win rate, expectancy, drawdown, equity curve, score distribution."""
from __future__ import annotations

BINS = [(0, 50), (50, 60), (60, 70), (70, 80), (80, 90), (90, 101)]


def equity_curve(trades: list[dict], start: float = 0.0, key: str = "pnl_money") -> list[float]:
    eq, cur = [start], start
    for t in trades:
        cur += t.get(key) or 0.0
        eq.append(round(cur, 2))
    return eq


def max_drawdown(curve: list[float]) -> float:
    """Largest peak-to-trough fall (absolute, same unit as the curve)."""
    peak, dd = curve[0] if curve else 0.0, 0.0
    for v in curve:
        peak = max(peak, v)
        dd = max(dd, peak - v)
    return round(dd, 2)


def score_distribution(trades: list[dict]) -> list[dict]:
    out = []
    for lo, hi in BINS:
        g = [t for t in trades if lo <= (t.get("trade_quality") or 0) < hi]
        wins = sum(1 for t in g if (t.get("pnl_points") or 0) > 0)
        out.append({"bin": f"{lo}-{min(hi, 100)}", "trades": len(g), "win_rate": round(100 * wins / len(g), 1) if g else None})
    return out


def compute_stats(trades: list[dict], start_equity: float = 0.0) -> dict:
    """`trades` = closed journal rows (need pnl_points, pnl_money, r_multiple, trade_quality)."""
    closed = [t for t in trades if t.get("result") not in (None, "OPEN")]
    n = len(closed)
    base = {"trades": n, "wins": 0, "losses": 0, "win_rate": 0.0, "avg_win_r": 0.0, "avg_loss_r": 0.0,
            "expectancy_r": 0.0, "expectancy_money": 0.0, "profit_factor": 0.0, "total_r": 0.0,
            "total_pnl": 0.0, "max_drawdown": 0.0, "max_drawdown_r": 0.0,
            "equity_curve": [start_equity], "score_distribution": score_distribution([])}
    if not n:
        return base
    wins = [t for t in closed if (t["pnl_points"] or 0) > 0]
    losses = [t for t in closed if (t["pnl_points"] or 0) <= 0]
    wr = len(wins) / n
    avg_w = sum(t["r_multiple"] for t in wins) / len(wins) if wins else 0.0
    avg_l = sum(t["r_multiple"] for t in losses) / len(losses) if losses else 0.0   # negative
    gross_w = sum(t["pnl_money"] for t in wins)
    gross_l = -sum(t["pnl_money"] for t in losses)
    curve = equity_curve(closed, start_equity)
    r_curve = equity_curve(closed, 0.0, "r_multiple")
    return {
        "trades": n, "wins": len(wins), "losses": len(losses), "win_rate": round(100 * wr, 1),
        "avg_win_r": round(avg_w, 2), "avg_loss_r": round(avg_l, 2),
        "expectancy_r": round(wr * avg_w + (1 - wr) * avg_l, 3),               # E = W*avgWin + L*avgLoss (R)
        "expectancy_money": round(sum(t["pnl_money"] for t in closed) / n, 2),
        "profit_factor": round(gross_w / gross_l, 2) if gross_l else float("inf") if gross_w else 0.0,
        "total_r": round(sum(t["r_multiple"] for t in closed), 2),
        "total_pnl": round(sum(t["pnl_money"] for t in closed), 2),
        "max_drawdown": max_drawdown(curve), "max_drawdown_r": max_drawdown(r_curve),
        "equity_curve": curve, "score_distribution": score_distribution(closed),
    }
