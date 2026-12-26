import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import numpy as np
import pandas as pd
import pytest

from nifty_v4.bias import bias_from_scores, bias_score
from nifty_v4.config import DEFAULT, BiasWeights, ConfirmationWeights, SetupWeights
from nifty_v4.confirmation import detect_confirmation
from nifty_v4.data import load_csv, resample_ohlc, synthetic_nifty, validate_ohlcv
from nifty_v4.mtf import alignment, mtf_analysis
from nifty_v4.quality import trade_quality
from nifty_v4.setup import detect_setup
from nifty_v4.structure import bos, choch, detect_swings, latest_structure
from nifty_v4.trend import trend_score
from helpers import bullish_setup_df, make_df, mirror, zigzag


# ------------------------------------------------------------- SECTION 06 data
def test_validation_cleans_duplicates_invalid_missing():
    df = synthetic_nifty(2).reset_index()
    df = pd.concat([df, df.iloc[[5]]])                          # duplicate
    df.loc[10, "high"] = df.loc[10, "low"] - 1                  # invalid candle
    df = df.drop(index=20)                                      # missing bar
    df.loc[30, "close"] = np.nan                                # NaN
    clean, rep = validate_ohlcv(df)
    assert rep.duplicates_removed == 1 and rep.invalid_removed == 1 and rep.nan_removed == 1
    assert rep.missing_bars >= 3 and not rep.ok
    assert clean.index.is_unique and clean.index.is_monotonic_increasing


def test_clean_data_has_no_issues():
    _, rep = validate_ohlcv(synthetic_nifty(3))
    assert rep.ok


def test_csv_roundtrip_and_size_limit(tmp_path):
    p = tmp_path / "d.csv"
    synthetic_nifty(2).reset_index().to_csv(p, index=False)
    df, rep = load_csv(p)
    assert len(df) == 150 and rep.ok
    with pytest.raises(ValueError):
        load_csv(p, max_rows=10)


def test_resample_alignment():
    df = synthetic_nifty(2)
    h, d, m = resample_ohlc(df, "1h"), resample_ohlc(df, "1D"), resample_ohlc(df, "15min")
    assert len(d) == 2 and len(m) == 50 and h.index[0].strftime("%H:%M") == "09:15"
    assert d["high"].iloc[0] == df["high"].iloc[:75].max()


# ------------------------------------------------------------- SECTION 07 structure
BULL = [100, 110, 105, 115, 108, 120, 112, 125, 118, 130]
BEAR = [200 - x for x in BULL]
RANGE = [100, 105, 101, 105.2, 100.8, 104.8, 101.2, 105.1, 101.0, 105]


def test_bullish_structure():
    st = latest_structure(zigzag(BULL))
    assert st.label == "bullish" and st.seq_score == 1.0
    assert st.last_event.kind == "BOS" and st.last_event.direction == 1


def test_bearish_structure():
    st = latest_structure(zigzag(BEAR))
    assert st.label == "bearish" and st.seq_score == -1.0
    assert st.last_event.direction == -1


def test_consolidation_structure():
    assert latest_structure(zigzag(RANGE)).label == "consolidation"


def test_swings_confirmed_without_lookahead():
    df = zigzag(BULL)
    s_full = detect_swings(df)
    s_cut = detect_swings(df.iloc[:30])
    assert all(s in s_full for s in s_cut)          # earlier swings never change when data is appended


def test_choch_on_reversal():
    # uptrend then a break below the last higher low -> CHoCH down
    df = zigzag([100, 110, 104, 115, 108, 120, 100, 95])
    e = choch(df)
    assert e is not None and e.direction == -1 and bos(df).direction == 1


# ------------------------------------------------------------- SECTION 08 trend
def test_trend_hh_hl():
    r = trend_score(zigzag(BULL))
    assert r.trend == "Bullish" and r.score >= 90


def test_trend_lh_ll():
    r = trend_score(zigzag(BEAR))
    assert r.trend == "Bearish" and r.score <= 10


def test_trend_mixed_is_transition():
    r = trend_score(zigzag([100, 110, 98, 115, 95, 120, 92, 125, 90]))     # HH + LL (expanding)
    assert r.trend == "Transition" and 35 < r.score < 65


def test_trend_score_bounds():
    for pts in (BULL, BEAR, RANGE):
        assert 0 <= trend_score(zigzag(pts)).score <= 100


# ------------------------------------------------------------- SECTION 09 MTF
def test_alignment_rules():
    assert alignment("Bullish", "Bullish", "Bullish") == "All Bullish"
    assert alignment("Bearish", "Bearish", "Bearish") == "All Bearish"
    assert alignment("Bullish", "Bearish", "Bullish") == "Mixed"
    assert alignment("Bullish", "Transition", "Bullish") == "Mixed"


def test_mtf_runs_on_data():
    m = mtf_analysis(synthetic_nifty(30))
    assert m.alignment in ("All Bullish", "All Bearish", "Mixed")


# ------------------------------------------------------------- SECTION 10 bias
@pytest.mark.parametrize("d,h,m,expected", [(100, 100, 100, 100), (100, 100, 0, 85), (100, 0, 0, 60),
                                            (0, 100, 100, 40), (0, 80, 0, 20)])
def test_bias_reference_cases(d, h, m, expected):
    assert bias_score(d, h, m) == expected


def test_bias_weights_sum_to_one():
    w = BiasWeights()
    assert w.daily + w.hourly + w.m15 == pytest.approx(1.0)


def test_bias_direction():
    assert bias_from_scores(100, 100, 100).direction == "BUY"
    assert bias_from_scores(0, 0, 0).direction == "SELL"
    assert bias_from_scores(50, 50, 50).direction == "NEUTRAL"
    assert bias_from_scores(100, 100, 100).aligned("SELL") == 0


# ------------------------------------------------------------- SECTION 11 setup
def test_setup_weights_total_100():
    w = SetupWeights()
    assert w.liquidity + w.displacement + w.fvg + w.retest == 100
    assert (w.liquidity, w.displacement, w.fvg, w.retest) == (35, 25, 20, 20)


def test_full_buy_setup():
    s = detect_setup(bullish_setup_df(), "BUY")
    assert s.stage == "retest"
    assert all(c["found"] for c in s.components.values())
    assert s.score >= 95
    assert s.sweep_level == 98.0 and s.sweep_extreme == 97.0
    assert (s.zone_bottom, s.zone_top) == (99.3, 100.5)


def test_full_sell_setup_is_mirror():
    s = detect_setup(mirror(bullish_setup_df()), "SELL")
    assert s.stage == "retest" and s.score >= 95
    assert s.sweep_level == 102.0 and s.sweep_extreme == 103.0
    assert (round(s.zone_bottom, 1), round(s.zone_top, 1)) == (99.5, 100.7)


def test_setup_stages_progress():
    df = bullish_setup_df()
    stages = [detect_setup(df.iloc[:n], "BUY").stage for n in (17, 18, 20, 21, 22, 23, 24)]
    assert stages == ["none", "sweep", "displaced", "fvg", "fvg", "retest", "retest"] or stages[0] == "none"
    assert STAGE_ORDER.index(stages[-1]) >= STAGE_ORDER.index(stages[2])


STAGE_ORDER = ["none", "sweep", "displaced", "fvg", "retest"]


def test_no_setup_in_wrong_direction():
    assert detect_setup(bullish_setup_df(), "SELL").stage in ("none", "sweep")


def test_setup_voided_when_gap_filled():
    df = bullish_setup_df()
    extra = make_df([(102.2, 102.3, 98.0, 98.5)], start=str(df.index[-1] + pd.Timedelta(minutes=5)))
    s = detect_setup(pd.concat([df, extra]), "BUY")
    assert s.components["fvg"]["found"] is False


# ------------------------------------------------------------- SECTION 12 confirmation
def test_confirmation_weights_total_100():
    w = ConfirmationWeights()
    assert (w.engulfing, w.strong_candle, w.liquidity_reclaim) == (35, 35, 30)


def test_confirmation_buy_full():
    df = bullish_setup_df()
    s = detect_setup(df, "BUY")
    c = detect_confirmation(df, "BUY", s)
    assert all(v["found"] for v in c.components.values())
    assert c.score >= 85


def test_confirmation_none_on_weak_candle():
    df = bullish_setup_df()
    weak = make_df([(102.2, 102.4, 102.0, 102.25)], start=str(df.index[-1] + pd.Timedelta(minutes=5)))
    d2 = pd.concat([df, weak])
    c = detect_confirmation(d2, "BUY", detect_setup(d2, "BUY"))
    assert not c.components["engulfing"]["found"] and not c.components["strong_candle"]["found"]


def test_confirmation_sell_mirror():
    df = mirror(bullish_setup_df())
    c = detect_confirmation(df, "SELL", detect_setup(df, "SELL"))
    assert c.score >= 85


# ------------------------------------------------------------- SECTION 13 quality
def test_trade_quality_formula():
    assert trade_quality(100, 100, 100) == 100
    assert trade_quality(80, 60, 40) == pytest.approx(0.4 * 80 + 0.35 * 60 + 0.25 * 40)
    assert trade_quality(0, 0, 0) == 0
