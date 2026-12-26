"""SECTION 05 - Pipeline orchestrator.

Raw Data -> Structure -> Trend -> MTF -> Bias -> Setup -> Confirmation -> Trade Quality
-> State -> (Signal -> Trade -> Risk) -> Dashboard -> Journal -> Alerts

`V4Engine.on_bar(df5)` is fed the 5m history up to and including the latest *closed* candle.
The same object powers the backtest, the live scanner and the API, so behaviour is identical everywhere.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

import pandas as pd

from .alerts import AlertEngine
from .bias import BiasResult, compute_bias
from .config import DEFAULT, Config
from .confirmation import ConfirmationResult, detect_confirmation
from .journal import Journal
from .mtf import MTFResult, mtf_analysis
from .quality import trade_quality
from .reason import build_reasons
from .risk import RiskManager
from .setup import SetupResult, detect_setup
from .signal import SignalEngine
from .state import Evidence, State, StateMachine
from .trade import ActiveTrade, TradePlan, build_plan

LOCAL_BARS = 220      # bars handed to the 5m engines (setup lookback x3 + ATR warm-up)


@dataclass
class Snapshot:
    ts: pd.Timestamp
    price: float
    state: State
    mtf: MTFResult
    bias: BiasResult
    direction: str
    setup: Optional[SetupResult]
    confirmation: Optional[ConfirmationResult]
    quality: float
    reasons: dict
    plan: Optional[TradePlan]
    active: Optional[ActiveTrade]
    risk_note: str = ""

    def to_dict(self) -> dict:
        a = self.active
        return {
            "ts": str(self.ts), "price": self.price, "state": self.state.value, "direction": self.direction,
            "alignment": self.mtf.alignment,
            "scores": {"daily": self.mtf.daily.score, "hourly": self.mtf.hourly.score, "m15": self.mtf.m15.score,
                       "bias": self.bias.score, "setup": self.setup.score if self.setup else 0,
                       "confirmation": self.confirmation.score if self.confirmation else 0, "quality": self.quality},
            "trends": {"daily": self.mtf.daily.trend, "hourly": self.mtf.hourly.trend, "m15": self.mtf.m15.trend},
            "reasons": self.reasons, "risk_note": self.risk_note,
            "plan": None if not self.plan else {"direction": self.plan.direction, "entry": self.plan.entry,
                                                "sl": self.plan.sl, "tp": self.plan.tp, "rr": self.plan.rr},
            "active_trade": None if not a else {
                "direction": a.plan.direction, "entry": a.plan.entry, "sl": a.plan.sl, "tp": a.plan.tp, "rr": a.plan.rr,
                "qty": a.qty, "opened_at": str(a.opened_at), "unrealized_points": a.unrealized(self.price),
                "status": a.status, "mfe": a.mfe, "mae": a.mae},
        }


class V4Engine:
    def __init__(self, cfg: Config = DEFAULT, journal: Journal | None = None, alerts: AlertEngine | None = None):
        self.cfg = cfg
        self.journal = journal or Journal()
        self.alerts = alerts or AlertEngine()
        self.state = StateMachine(cfg)
        self.signals = SignalEngine(cfg)
        self.risk = RiskManager(cfg.risk)
        self.active: Optional[ActiveTrade] = None
        self.active_journal_id: Optional[int] = None
        self.snapshot: Optional[Snapshot] = None
        self.n = 0
        self._mtf: Optional[MTFResult] = None
        self._bias: Optional[BiasResult] = None
        self._mtf_n = -10**9

    # ------------------------------------------------------------------ helpers
    def _htf(self, df5):
        if self._mtf is None or self.n - self._mtf_n >= self.cfg.bias_recompute_bars:
            self._mtf = mtf_analysis(df5, self.cfg)
            self._bias = compute_bias(self._mtf, self.cfg)
            self._mtf_n = self.n
        return self._mtf, self._bias

    def _finish_trade(self, ts, df5):
        t = self.active
        money = t.pnl_points * t.qty
        self.risk.on_trade_closed(ts, money)
        self.journal.close_trade(self.active_journal_id, result=t.status, exit_price=t.exit_price, exit_time=ts,
                                 pnl_points=t.pnl_points, pnl_money=round(money, 2), r_multiple=t.r_multiple)
        if t.status == "TP":
            self.state.close_trade(True, ts)
            self.alerts.emit("TP", ts, t.plan.direction, f"Target hit @ {t.exit_price} ({t.r_multiple:+.2f}R)", t.meta["signal_id"])
        elif t.status == "SL":
            self.state.close_trade(False, ts)
            self.alerts.emit("SL", ts, t.plan.direction, f"Stop hit @ {t.exit_price} ({t.r_multiple:+.2f}R)", t.meta["signal_id"])
        else:
            self.state.close_trade(False, ts, flat=True)
            self.alerts.emit("EOD_EXIT", ts, t.plan.direction, f"End-of-day exit @ {t.exit_price} ({t.r_multiple:+.2f}R)", t.meta["signal_id"])
        sig = next((s for s in self.signals.signals if s.id == t.meta["signal_id"]), None)
        if sig:
            self.signals.deactivate(sig, "trade finished")
        self.closed_last = t
        self.active, self.active_journal_id = None, None

    # ------------------------------------------------------------------ main step
    def on_bar(self, df5: pd.DataFrame) -> Snapshot:
        self.n += 1
        ts = df5.index[-1]
        bar = df5.iloc[-1]
        price = float(bar["close"])
        hhmm = ts.strftime("%H:%M")
        mtf, bias = self._htf(df5)
        local = df5.iloc[-LOCAL_BARS:]

        # 1) manage an open trade first
        if self.active is not None:
            closed = self.active.update(ts, float(bar["high"]), float(bar["low"]), price, float(bar["open"]))
            if not closed and hhmm >= self.cfg.eod_exit:
                self.active.force_close(ts, price, "EOD")
                closed = True
            if closed:
                self._finish_trade(ts, df5)
            snap = Snapshot(ts, price, self.state.state, mtf, bias, bias.direction, getattr(self, "_last_setup", None),
                            getattr(self, "_last_conf", None), getattr(self, "_last_quality", 0.0),
                            getattr(self, "_last_reasons", {}), getattr(self, "_last_plan", None), self.active)
            self.snapshot = snap
            return snap

        # 2) look for a setup in the direction of the bias
        direction = bias.direction
        setup = conf = plan = None
        quality = 0.0
        reasons: dict = {}
        risk_note = ""
        if direction != "NEUTRAL":
            setup = detect_setup(local, direction, self.cfg)
            conf = detect_confirmation(local, direction, setup, self.cfg) if setup.stage == "retest" else ConfirmationResult(direction)
            quality = trade_quality(bias.aligned(direction), setup.score, conf.score, self.cfg)
            reasons = build_reasons(mtf, setup, conf)

        # 3) can we act on it?
        risk_ok = True
        if setup is not None and setup.stage == "retest":
            ok, why = self.risk.can_trade(ts)
            plan = build_plan(local, setup, self.cfg)
            if not ok:
                risk_ok, risk_note = False, why
            elif hhmm > self.cfg.no_new_trades_after:
                risk_ok, risk_note = False, "after entry cut-off time"
            elif plan is None:
                risk_ok, risk_note = False, "no valid stop/RR plan"
            elif self.signals.is_duplicate(direction, setup.key, self.n):
                risk_ok, risk_note = False, "duplicate / cooling-down signal"

        prev_state = self.state.state
        ev = Evidence(direction, setup.stage if setup else "none", setup.score if setup else 0.0,
                      conf.score if conf else 0.0, quality, risk_ok)
        new_state = self.state.update(ev, ts)

        # 4) alerts on progress
        if setup is not None:
            k = str(setup.key)
            if new_state == State.FORMING and prev_state != State.FORMING:
                self.alerts.emit("SETUP_FORMING", ts, direction, f"{direction} setup forming: {setup.components['liquidity_sweep']['detail']}", k)
            if setup.stage == "retest":
                self.alerts.emit("RETEST", ts, direction, f"Retest of FVG {setup.zone_bottom:.1f}-{setup.zone_top:.1f}", k)
            if conf is not None and conf.score >= self.cfg.min_confirmation and setup.stage == "retest":
                self.alerts.emit("CONFIRMATION", ts, direction, f"Confirmation {conf.score:.0f}/100, quality {quality:.0f}", k)

        # 5) signal -> trade
        if new_state == State.READY and plan is not None:
            sig = self.signals.create(direction, ts, plan, quality, setup.key, self.n)
            if sig is not None:
                qty = self.risk.size(plan.entry, plan.sl)
                if qty <= 0:
                    self.signals.deactivate(sig, "position size 0 (stop too wide for risk budget)")
                    risk_note = "position size 0"
                else:
                    slip = self.cfg.slippage_points * (1 if direction == "BUY" else -1)
                    fill = TradePlan(direction, round(plan.entry + slip, 2), plan.sl, plan.tp)
                    self.active = ActiveTrade(fill, ts, qty, sig.id, meta={"signal_id": sig.id})
                    self.state.open_trade(ts)
                    self.risk.on_trade_opened(ts)
                    self.active_journal_id = self.journal.open_trade(
                        signal_id=sig.id, ts=ts, direction=direction, entry=fill.entry, sl=fill.sl, tp=fill.tp, qty=qty,
                        bias=bias.aligned(direction), setup=setup.score, confirmation=conf.score, quality=quality, reasons=reasons)
                    self.alerts.emit("TRADE_ACTIVE", ts, direction,
                                     f"{direction} {qty} @ {fill.entry} SL {fill.sl} TP {fill.tp} RR {fill.rr}", sig.id)

        self._last_setup, self._last_conf, self._last_quality = setup, conf, quality
        self._last_reasons, self._last_plan = reasons, plan
        self.snapshot = Snapshot(ts, price, self.state.state, mtf, bias, direction, setup, conf, quality, reasons, plan,
                                 self.active, risk_note)
        return self.snapshot
