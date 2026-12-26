"""SECTION 14 - State machine.

Transition diagram (pre-trade states may move to any other pre-trade state as evidence
changes bar by bar; any invalidation resets to NO TRADE):

    NO TRADE ──► MARKET BIAS FOUND ──► SETUP FORMING ──► WAITING FOR RETEST
        ▲                                                       │
        │                                                       ▼
        │                                           WAITING FOR CONFIRMATION
        │                                                       │
        │                                                       ▼
        │                                                READY TO TRADE
        │                                                       │ (signal + risk OK)
        │                                                       ▼
        │                                                 TRADE ACTIVE
        │                                              ┌────────┴────────┐
        │                                              ▼                 ▼
        └──────────────── (next bar) ────────────── TARGET HIT        SL HIT
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

import pandas as pd

from .config import DEFAULT, Config


class State(str, Enum):
    NO_TRADE = "NO TRADE"
    BIAS = "MARKET BIAS FOUND"
    FORMING = "SETUP FORMING"
    WAIT_RETEST = "WAITING FOR RETEST"
    WAIT_CONFIRM = "WAITING FOR CONFIRMATION"
    READY = "READY TO TRADE"
    ACTIVE = "TRADE ACTIVE"
    TARGET = "TARGET HIT"
    SL = "SL HIT"


PRE_TRADE = {State.NO_TRADE, State.BIAS, State.FORMING, State.WAIT_RETEST, State.WAIT_CONFIRM, State.READY}

ALLOWED: dict[State, set[State]] = {
    **{s: (PRE_TRADE - {s}) for s in PRE_TRADE},
    State.READY: (PRE_TRADE - {State.READY}) | {State.ACTIVE},
    State.ACTIVE: {State.TARGET, State.SL, State.NO_TRADE},      # NO_TRADE = flat at end-of-day / manual exit
    State.TARGET: {State.NO_TRADE, State.BIAS},
    State.SL: {State.NO_TRADE, State.BIAS},
}


class InvalidTransition(Exception):
    pass


@dataclass
class Evidence:
    """Facts the state machine decides from (all computed by the engines)."""
    bias_direction: str = "NEUTRAL"      # BUY / SELL / NEUTRAL
    setup_stage: str = "none"            # none|sweep|displaced|fvg|retest
    setup_score: float = 0.0
    confirmation: float = 0.0
    quality: float = 0.0
    risk_ok: bool = True


def target_state(ev: Evidence, cfg: Config = DEFAULT) -> State:
    """Pure function: which pre-trade state do the facts describe?"""
    if ev.bias_direction == "NEUTRAL":
        return State.NO_TRADE
    st = ev.setup_stage
    if st == "none":
        return State.BIAS
    if st in ("sweep", "displaced"):
        return State.FORMING
    if st == "fvg":
        return State.WAIT_RETEST
    # retest reached
    if (ev.confirmation >= cfg.min_confirmation and ev.setup_score >= cfg.min_setup_score
            and ev.quality >= cfg.min_quality and ev.risk_ok):
        return State.READY
    return State.WAIT_CONFIRM


class StateMachine:
    def __init__(self, cfg: Config = DEFAULT):
        self.cfg = cfg
        self.state = State.NO_TRADE
        self.history: list[tuple[pd.Timestamp | None, State, State]] = []

    def _go(self, new: State, ts=None):
        if new == self.state:
            return False
        if new not in ALLOWED[self.state]:
            raise InvalidTransition(f"{self.state.value} -> {new.value}")
        self.history.append((ts, self.state, new))
        self.state = new
        return True

    def update(self, ev: Evidence, ts=None) -> State:
        """Advance on new evidence. Ignored while a trade is active / just closed."""
        if self.state in (State.ACTIVE,):
            return self.state
        if self.state in (State.TARGET, State.SL):
            self._go(State.NO_TRADE, ts)           # one bar showing the result, then reset
        self._go(target_state(ev, self.cfg), ts)
        return self.state

    def open_trade(self, ts=None):
        self._go(State.ACTIVE, ts)

    def close_trade(self, hit_target: bool, ts=None, flat: bool = False):
        if flat:
            self._go(State.NO_TRADE, ts)
        else:
            self._go(State.TARGET if hit_target else State.SL, ts)

    def force_reset(self, ts=None):
        """Administrative reset (e.g. new session). Logged but not validated."""
        if self.state != State.NO_TRADE:
            self.history.append((ts, self.state, State.NO_TRADE))
            self.state = State.NO_TRADE
