import sys, pathlib, json, threading, urllib.request
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import dataclasses
import pandas as pd
import pytest

from nifty_v4.alerts import AlertEngine, file_sink
from nifty_v4.analytics import compute_stats, max_drawdown
from nifty_v4.backtest import run_backtest, walk_forward
from nifty_v4.brokers import ReplaySource, UpstoxSource
from nifty_v4.config import DEFAULT, RiskConfig
from nifty_v4.data import synthetic_nifty
from nifty_v4.engine import V4Engine
from nifty_v4.journal import Journal
from nifty_v4.risk import RiskManager, position_size
from nifty_v4.scanner import LiveScanner
from nifty_v4.server import make_handler
from nifty_v4.setup import detect_setup
from nifty_v4.signal import SignalEngine
from nifty_v4.state import ALLOWED, Evidence, InvalidTransition, State, StateMachine, target_state
from nifty_v4.trade import ActiveTrade, TradePlan, build_plan
from helpers import bullish_setup_df, make_df, mirror

T0 = pd.Timestamp("2026-03-02 10:00")


# ------------------------------------------------------------- SECTION 14 state machine
def test_all_nine_states_defined():
    assert [s.value for s in State] == ["NO TRADE", "MARKET BIAS FOUND", "SETUP FORMING", "WAITING FOR RETEST",
                                        "WAITING FOR CONFIRMATION", "READY TO TRADE", "TRADE ACTIVE", "TARGET HIT", "SL HIT"]


@pytest.mark.parametrize("ev,expected", [
    (Evidence("NEUTRAL"), State.NO_TRADE),
    (Evidence("BUY", "none"), State.BIAS),
    (Evidence("BUY", "sweep"), State.FORMING),
    (Evidence("BUY", "displaced"), State.FORMING),
    (Evidence("BUY", "fvg"), State.WAIT_RETEST),
    (Evidence("SELL", "retest", 100, 30, 60), State.WAIT_CONFIRM),
    (Evidence("SELL", "retest", 100, 90, 85), State.READY),
    (Evidence("SELL", "retest", 100, 90, 85, risk_ok=False), State.WAIT_CONFIRM),
])
def test_target_state(ev, expected):
    assert target_state(ev) == expected


def test_happy_path_and_reset():
    sm = StateMachine()
    for ev in (Evidence("BUY"), Evidence("BUY", "sweep"), Evidence("BUY", "fvg"), Evidence("BUY", "retest", 100, 40, 60),
               Evidence("BUY", "retest", 100, 90, 85)):
        sm.update(ev, T0)
    assert sm.state == State.READY
    sm.open_trade(T0)
    assert sm.update(Evidence("NEUTRAL"), T0) == State.ACTIVE       # evidence ignored while trade active
    sm.close_trade(True, T0)
    assert sm.state == State.TARGET
    sm.update(Evidence("NEUTRAL"), T0)
    assert sm.state == State.NO_TRADE


def test_invalid_transitions_rejected():
    sm = StateMachine()
    with pytest.raises(InvalidTransition):
        sm._go(State.ACTIVE)                      # cannot jump from NO TRADE to TRADE ACTIVE
    assert State.ACTIVE not in ALLOWED[State.BIAS]
    assert ALLOWED[State.ACTIVE] == {State.TARGET, State.SL, State.NO_TRADE}


# ------------------------------------------------------------- SECTION 16 trade engine
def test_plan_buy_and_sell():
    df = bullish_setup_df()
    p = build_plan(df, detect_setup(df, "BUY"))
    assert p.direction == "BUY" and p.sl < 97.0 < p.entry == 102.2 and p.tp > p.entry and p.rr >= DEFAULT.min_rr
    m = mirror(df)
    q = build_plan(m, detect_setup(m, "SELL"))
    assert q.direction == "SELL" and q.sl > 103.0 and q.tp < q.entry and q.rr == p.rr


def test_plan_rejected_when_stop_too_wide():
    df = bullish_setup_df()
    s = detect_setup(df, "BUY")
    s.sweep_extreme = 60.0
    assert build_plan(df, s) is None


def test_trade_tp_sl_and_same_candle_rule():
    plan = TradePlan("BUY", 100, 98, 104)
    t = ActiveTrade(plan, T0, 65)
    assert not t.update(T0, 101, 99, 100.5)
    assert t.update(T0, 104.5, 100, 104) and t.status == "TP" and t.r_multiple == 2.0
    t = ActiveTrade(plan, T0, 65)                                  # both inside one candle -> SL first
    assert t.update(T0, 105, 97, 100) and t.status == "SL" and t.r_multiple == -1.0


def test_trade_gap_through_stop_fills_at_open():
    t = ActiveTrade(TradePlan("SELL", 100, 102, 96), T0, 65)
    t.update(T0, 105, 103, 104, open_=104)
    assert t.exit_price == 104 and t.r_multiple == -2.0
    assert t.mae <= -3


def test_sell_trade_pnl():
    t = ActiveTrade(TradePlan("SELL", 100, 102, 96), T0, 65)
    t.update(T0, 100.5, 95.5, 96)
    assert t.status == "TP" and t.pnl_points == 4 and t.unrealized(99) == 1


# ------------------------------------------------------------- SECTION 15 signals
def test_signal_creation_and_dedupe():
    se, plan = SignalEngine(), TradePlan("BUY", 100, 98, 104)
    assert se.create("BUY", T0, plan, 60, ("k1",), 100) is None                       # quality too low
    assert se.create("BUY", T0, TradePlan("BUY", 100, 98, 101), 90, ("k1",), 100) is None  # RR too low
    assert se.create("BUY", pd.Timestamp("2026-03-02 15:00"), plan, 90, ("k1",), 100) is None  # after cut-off
    s = se.create("BUY", T0, plan, 90, ("k1",), 100)
    assert s and s.active and se.active is s
    assert se.create("BUY", T0, plan, 90, ("k1",), 101) is None                       # same setup / still active
    se.deactivate(s, "trade finished")
    assert se.create("BUY", T0, plan, 90, ("k1",), 500) is None                       # same setup never re-fires
    assert se.create("BUY", T0, plan, 90, ("k2",), 105) is None                       # cooldown
    assert se.create("BUY", T0, plan, 90, ("k2",), 120) is not None


def test_signal_deactivation_rules():
    se = SignalEngine()
    s = se.create("BUY", T0, TradePlan("BUY", 100, 98, 104), 90, ("a",), 10)
    assert se.review(s, 11, 101, "BUY", False) is None
    assert se.review(s, 12, 97.9, "BUY", False) == "price closed beyond SL"
    mk = lambda: (lambda e: (e, e.create("SELL", T0, TradePlan("SELL", 100, 102, 96), 90, ("b",), 10)))(SignalEngine())
    e, s2 = mk()
    assert e.review(s2, 11, 100, "BUY", False) == "bias flipped"
    e, s2 = mk()
    assert e.review(s2, 99, 100, "SELL", False) == "expired"
    e, s2 = mk()
    assert e.review(s2, 11, 100, "SELL", True) is None            # trade already taken -> signal not reviewed


# ------------------------------------------------------------- SECTION 17 risk
def test_position_sizing():
    r = RiskConfig(capital=1_000_000, risk_pct=1, lot_size=65)
    assert position_size(24000, 23950, r) == 3 * 65          # 10,000 / (50*65)=3.07 -> 3 lots
    assert position_size(24000, 23000, r) == 0               # stop too wide for the budget
    assert position_size(24000, 24000, r) == 0
    assert position_size(100, 99.9999, RiskConfig(max_lots=5)) == 5 * 65


def test_trade_and_loss_limits():
    rm = RiskManager(RiskConfig(max_trades_per_day=2, daily_loss_limit_pct=3, max_consecutive_losses=3))
    assert rm.can_trade(T0)[0]
    rm.on_trade_opened(T0); rm.on_trade_closed(T0, -10_000)
    rm.on_trade_opened(T0)
    ok, why = rm.can_trade(T0)
    assert not ok and "trades/day" in why
    nxt = T0 + pd.Timedelta(days=1)
    assert rm.can_trade(nxt)[0]                                # counters reset next day
    rm2 = RiskManager(RiskConfig(daily_loss_limit_pct=3))
    rm2.on_trade_closed(T0, -31_000)
    assert rm2.can_trade(T0) == (False, "daily loss limit hit")
    rm3 = RiskManager(RiskConfig(max_consecutive_losses=2))
    rm3.on_trade_closed(T0, -1); rm3.on_trade_closed(T0 + pd.Timedelta(days=1), -1)
    assert not rm3.can_trade(T0 + pd.Timedelta(days=2))[0]
    rm3.on_trade_closed(T0 + pd.Timedelta(days=2), 5)
    assert rm3.consec_losses == 0


# ------------------------------------------------------------- SECTION 18 alerts
def test_alert_dedupe_and_sinks(tmp_path):
    got = []
    ae = AlertEngine([got.append, file_sink(tmp_path / "a.jsonl"), lambda a: 1 / 0])      # broken sink tolerated
    assert ae.emit("TP", T0, "BUY", "hit", "S1")
    assert ae.emit("TP", T0, "BUY", "hit", "S1") is None
    assert ae.emit("SL", T0, "BUY", "hit", "S1")
    assert len(got) == 2 and len((tmp_path / "a.jsonl").read_text().splitlines()) == 2
    with pytest.raises(AssertionError):
        ae.emit("BOGUS", T0, "BUY", "x")


# ------------------------------------------------------------- SECTION 21/22 journal + analytics
def _rows():
    mk = lambda r, p, q: dict(result="TP" if p > 0 else "SL", pnl_points=p, pnl_money=p * 65, r_multiple=r, trade_quality=q)
    return [mk(2, 40, 85), mk(-1, -20, 72), mk(-1, -20, 75), mk(2, 40, 91)]


def test_stats():
    st = compute_stats(_rows(), 1000)
    assert st["trades"] == 4 and st["win_rate"] == 50.0 and st["expectancy_r"] == 0.5
    assert st["profit_factor"] == 2.0 and st["total_r"] == 2 and st["max_drawdown_r"] == 2
    assert st["equity_curve"][0] == 1000 and len(st["equity_curve"]) == 5
    assert {r["bin"]: r["trades"] for r in st["score_distribution"]}["70-80"] == 2


def test_drawdown_and_empty():
    assert max_drawdown([0, 5, 2, 8, 1, 9]) == 7
    assert compute_stats([])["trades"] == 0


def test_journal_roundtrip():
    j = Journal()
    i = j.open_trade(signal_id="S1", ts=T0, direction="BUY", entry=100, sl=98, tp=104, qty=65, bias=80, setup=90,
                     confirmation=70, quality=82, reasons={"Daily Trend": "x"})
    assert j.all(closed_only=True) == []
    j.close_trade(i, result="TP", exit_price=104, exit_time=T0, pnl_points=4, pnl_money=260, r_multiple=2)
    j.add_note(i, "good patience")
    row = j.all(True)[0]
    assert row["result"] == "TP" and row["reasons"]["Daily Trend"] == "x" and "good" in row["notes"]
    assert row["trade_quality"] == 82


# ------------------------------------------------------------- integration: engine on a hand-built day
def _intraday_scenario():
    """Warm-up days of synthetic data + the hand-built buy setup, forced bullish via a stub bias."""
    return bullish_setup_df()


def test_engine_end_to_end_on_handbuilt_setup(monkeypatch):
    import nifty_v4.engine as E
    from nifty_v4.bias import bias_from_scores
    from nifty_v4.mtf import MTFResult
    from nifty_v4.trend import TrendResult
    tr = TrendResult("Bullish", 100.0, "bullish", "BOS up")
    monkeypatch.setattr(E, "mtf_analysis", lambda df, cfg: MTFResult(tr, tr, tr, "All Bullish"))
    cfg = dataclasses.replace(DEFAULT, setup_lookback=60)
    eng = V4Engine(cfg)
    df = bullish_setup_df()
    snaps = [eng.on_bar(df.iloc[: i + 1]) for i in range(len(df))]
    assert snaps[-1].active is not None, [s.state.value for s in snaps][-6:]
    assert snaps[-1].state == State.ACTIVE and snaps[-1].direction == "BUY"
    assert set(snaps[-1].reasons) == {"Daily Trend", "Hourly Trend", "15M Trend", "Liquidity", "FVG", "Retest", "Confirmation"}
    kinds = [a.type for a in eng.alerts.sent]
    assert kinds[:3] == ["SETUP_FORMING", "RETEST", "CONFIRMATION"] and "TRADE_ACTIVE" in kinds
    assert len(eng.journal.all()) == 1 and eng.journal.all()[0]["result"] == "OPEN"
    # price runs to target -> TP, journal closed, state TARGET HIT, setup not re-used
    t = eng.active.plan
    nxt = make_df([(102.2, t.tp + 1, 102.0, t.tp)], start=str(df.index[-1] + pd.Timedelta(minutes=5)))
    s = eng.on_bar(pd.concat([df, nxt]))
    assert s.state == State.TARGET and eng.journal.all(True)[0]["result"] == "TP"
    assert eng.alerts.sent[-1].type == "TP"
    assert eng.risk.trades_today == 1 and eng.risk.equity > DEFAULT.risk.capital
    assert [x.id for x in eng.signals.signals if x.active] == []


def test_eod_exit_flattens(monkeypatch):
    import nifty_v4.engine as E
    from nifty_v4.mtf import MTFResult
    from nifty_v4.trend import TrendResult
    tr = TrendResult("Bullish", 100.0, "bullish", "BOS up")
    monkeypatch.setattr(E, "mtf_analysis", lambda df, cfg: MTFResult(tr, tr, tr, "All Bullish"))
    eng = V4Engine()
    df = bullish_setup_df()
    for i in range(len(df)):
        eng.on_bar(df.iloc[: i + 1])
    assert eng.active
    late = make_df([(102.2, 102.4, 102.0, 102.3)], start="2026-03-02 15:15")
    late.index = pd.DatetimeIndex(["2026-03-02 15:15"])
    eng.on_bar(pd.concat([df, late]))
    assert eng.active is None and eng.journal.all(True)[0]["result"] == "EOD"


# ------------------------------------------------------------- SECTION 23/24 backtest, historical, walk-forward
@pytest.fixture(scope="module")
def data():
    return synthetic_nifty(40, seed=11)


@pytest.fixture(scope="module")
def bt(data):
    return run_backtest(data)


def test_backtest_runs_and_is_consistent(bt):
    st = bt.stats
    assert bt.bars > 1000 and st["trades"] == len(bt.trades)
    for t in bt.trades:
        assert t["result"] in ("TP", "SL", "EOD") and t["qty"] % DEFAULT.risk.lot_size == 0 and t["qty"] > 0
        assert t["r_multiple"] <= (t["tp"] - t["entry"]) / abs(t["entry"] - t["sl"]) * (1 if t["direction"] == "BUY" else -1) + 1e-6
        assert t["trade_quality"] >= DEFAULT.min_quality


def test_backtest_trade_limits_and_state_log(bt):
    per_day = {}
    for t in bt.trades:
        per_day[t["datetime"][:10]] = per_day.get(t["datetime"][:10], 0) + 1
    assert all(v <= DEFAULT.risk.max_trades_per_day for v in per_day.values())
    for _, a, b in bt.engine.state.history:                      # every logged transition was legal
        assert b in ALLOWED[a]
    for t in bt.trades:
        assert t["datetime"][11:16] <= DEFAULT.no_new_trades_after


def test_no_lookahead(data):
    """Trades found on a shorter history must be identical to the same trades on a longer history."""
    short = data.iloc[:75 * 30]
    a = run_backtest(short).trades
    b = run_backtest(data.iloc[:75 * 38]).trades
    cut = str(short.index[-75 * 2])                                # ignore the tail trades that may still be open
    key = lambda ts: [(t["datetime"], t["direction"], t["entry"], t["sl"], t["tp"]) for t in ts if t["datetime"] < cut]
    assert key(a) == key(b)


def test_backtest_needs_warmup():
    with pytest.raises(ValueError):
        run_backtest(synthetic_nifty(5))


def test_walk_forward_windows(data):
    r = walk_forward(data, train_days=20, test_days=8, grid=(70.0, 80.0))
    assert len(r) >= 1 and all(w["chosen_min_quality"] in (70.0, 80.0) for w in r)


# ------------------------------------------------------------- SECTION 25 scanner / 27 brokers / 28 performance
def test_scanner_replay_runs_bar_by_bar(data):
    df = data.iloc[:75 * 20]
    start = 75 * 12
    sc = LiveScanner(ReplaySource(df, start=start), V4Engine())
    for _ in range(len(df) - start):
        sc.scan_once()
    bt = run_backtest(df)
    assert bt.bars > 0 and sc.last_ts == df.index[-1] and sc.engine.snapshot is not None


def test_scanner_catches_up_after_gap_and_is_fast(data):
    df = data.iloc[:75 * 14]
    sc = LiveScanner(ReplaySource(df, start=75 * 13), V4Engine())
    sc.scan_once()
    sc.source.i += 5                                              # feed jumped 6 candles ahead
    snaps = sc.scan_once()
    assert len(snaps) == 6
    assert max(sc.scan_times) < DEFAULT.perf.max_scan_seconds * 6 and not [w for w in sc.warnings if "slow" in w]


def test_broker_stubs_raise():
    with pytest.raises(NotImplementedError):
        UpstoxSource(token="x").fetch()


def test_backtest_speed(bt):
    assert bt.seconds / bt.bars < 0.01                            # <10 ms per bar


# ------------------------------------------------------------- SECTION 19/26 dashboard + API
def test_api_endpoints(bt):
    from http.server import ThreadingHTTPServer
    srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(bt.engine))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        get = lambda p: urllib.request.urlopen(base + p).read()
        assert b"NIFTY FRAMEWORK V4" in get("/")
        st = json.loads(get("/api/state"))
        assert st["state"] in [s.value for s in State] and set(st["scores"]) >= {"bias", "setup", "confirmation", "quality"}
        assert isinstance(json.loads(get("/api/journal")), list)
        an = json.loads(get("/api/analytics"))
        assert an["trades"] == bt.stats["trades"] and "equity_curve" in an
        assert "active_trade" in json.loads(get("/api/trade")) and isinstance(json.loads(get("/api/alerts")), list)
    finally:
        srv.shutdown()


def test_text_dashboard(bt):
    from nifty_v4.dashboard import render_text
    out = render_text(bt.engine.snapshot, bt.stats)
    for part in ("STATE", "SCORES", "REASON PANEL", "TRADE PANEL", "JOURNAL"):
        assert part in out
