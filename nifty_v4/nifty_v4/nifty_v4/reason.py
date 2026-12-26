"""SECTION 20 - Reason panel: every signal explains itself."""
from __future__ import annotations

REASON_FIELDS = ("Daily Trend", "Hourly Trend", "15M Trend", "Liquidity", "FVG", "Retest", "Confirmation")


def build_reasons(mtf, setup, conf) -> dict:
    def comp(name):
        c = setup.components.get(name, {})
        return ("✔ " if c.get("found") else "✘ ") + c.get("detail", "")

    cc = [f"{k.replace('_', ' ')}: {v['points']:.0f}/{v['max']:.0f}" for k, v in conf.components.items()]
    return {
        "Daily Trend": f"{mtf.daily.trend} ({mtf.daily.score:.0f}) - {mtf.daily.structure}, last {mtf.daily.last_event}",
        "Hourly Trend": f"{mtf.hourly.trend} ({mtf.hourly.score:.0f}) - {mtf.hourly.structure}, last {mtf.hourly.last_event}",
        "15M Trend": f"{mtf.m15.trend} ({mtf.m15.score:.0f}) - {mtf.m15.structure}, last {mtf.m15.last_event}",
        "Liquidity": comp("liquidity_sweep") + "; " + comp("displacement"),
        "FVG": comp("fvg"),
        "Retest": comp("retest"),
        "Confirmation": f"{conf.score:.0f}/100 (" + ", ".join(cc) + ")",
    }
