"""Central configuration for NIFTY Framework V4 (PRD sections 10-13, 17, 28)."""
from dataclasses import dataclass, field


@dataclass(frozen=True)
class BiasWeights:            # SECTION 10
    daily: float = 0.60
    hourly: float = 0.25
    m15: float = 0.15


@dataclass(frozen=True)
class SetupWeights:           # SECTION 11 (total 100)
    liquidity: float = 35
    displacement: float = 25
    fvg: float = 20
    retest: float = 20


@dataclass(frozen=True)
class ConfirmationWeights:    # SECTION 12 (total 100)
    engulfing: float = 35
    strong_candle: float = 35
    liquidity_reclaim: float = 30


@dataclass(frozen=True)
class QualityWeights:         # SECTION 13
    bias: float = 0.40
    setup: float = 0.35
    confirmation: float = 0.25


@dataclass(frozen=True)
class RiskConfig:             # SECTION 17
    capital: float = 1_000_000.0
    risk_pct: float = 1.0            # % of capital risked per trade
    lot_size: int = 65               # NIFTY lot size - VERIFY against current NSE circular
    max_lots: int = 50
    daily_loss_limit_pct: float = 3.0
    max_trades_per_day: int = 2
    max_consecutive_losses: int = 2


@dataclass(frozen=True)
class PerfLimits:             # SECTION 28
    max_scan_seconds: float = 2.0    # one scanner cycle
    max_bars_5m: int = 6000          # ~80 trading days kept in memory for analysis
    max_dataset_bars: int = 500_000  # refuse larger CSVs
    max_memory_mb: int = 512


@dataclass(frozen=True)
class Config:
    swing_n: int = 2
    bias_weights: BiasWeights = field(default_factory=BiasWeights)
    setup_weights: SetupWeights = field(default_factory=SetupWeights)
    conf_weights: ConfirmationWeights = field(default_factory=ConfirmationWeights)
    quality_weights: QualityWeights = field(default_factory=QualityWeights)
    risk: RiskConfig = field(default_factory=RiskConfig)
    perf: PerfLimits = field(default_factory=PerfLimits)

    bullish_threshold: float = 65.0   # trend score >= -> Bullish, <= 100-x -> Bearish
    bias_threshold: float = 60.0      # bias >= -> BUY bias, <= 100-x -> SELL bias
    setup_lookback: int = 60          # 5m bars scanned for a setup
    min_setup_score: float = 55.0
    min_confirmation: float = 65.0
    min_quality: float = 70.0
    min_rr: float = 1.5
    default_rr: float = 2.0
    sl_buffer_atr: float = 0.15
    max_risk_atr: float = 4.0         # reject trades with a stop wider than this many ATRs
    signal_expiry_bars: int = 24      # un-triggered signal expires after 2h of 5m bars
    signal_cooldown_bars: int = 12
    no_new_trades_after: str = "14:45"
    eod_exit: str = "15:15"
    bias_recompute_bars: int = 6      # recompute HTF bias every 30 min (backtest/scanner)
    slippage_points: float = 0.0


DEFAULT = Config()
