# NIFTY Framework V4

Decision-support engine for NIFTY intraday trading (SMC: liquidity sweep → displacement → FVG → retest → candle confirmation).
Pure Python (pandas + numpy; stdlib for the DB, web server and CLI). Not an order-execution system.

```
python -m nifty_v4 demo                       # synthetic data, backtest, dashboard print-out
python -m nifty_v4 demo --serve               # ... then web dashboard at http://127.0.0.1:8765
python -m nifty_v4 validate --csv nifty5m.csv
python -m nifty_v4 backtest --csv nifty5m.csv
python -m nifty_v4 walkforward --csv nifty5m.csv
python -m nifty_v4 scan --csv nifty5m.csv --replay      # simulated live scan
python -m nifty_v4 serve --csv nifty5m.csv              # live scanner + dashboard/API
python -m pytest tests -q
```
CSV columns: `datetime,open,high,low,close[,volume]` — 5-minute candles, IST.

| PRD section | Code |
|---|---|
| 05 Architecture | `engine.py` (`V4Engine.on_bar`) |
| 06 Data | `data.py` |
| 07 Structure | `structure.py` |
| 08 Trend | `trend.py` |
| 09 MTF | `mtf.py` |
| 10 Bias (60/25/15) | `bias.py` |
| 11 Setup (35/25/20/20) | `setup.py` |
| 12 Confirmation (35/35/30) | `confirmation.py` |
| 13 Trade quality (40/35/25) | `quality.py` |
| 14 State machine | `state.py` |
| 15 Signals | `signal.py` |
| 16 Trade | `trade.py` |
| 17 Risk | `risk.py` |
| 18 Alerts | `alerts.py` |
| 19/20 Dashboard + Reason panel | `dashboard.py`, `reason.py`, `server.py` |
| 21 Journal | `journal.py` (SQLite) |
| 22 Analytics | `analytics.py` |
| 23 Backtest | `backtest.py` |
| 24 Validation | `tests/` + `backtest.walk_forward` |
| 25 Scanner | `scanner.py` |
| 26 Mobile app | JSON API + responsive 4-tab UI in `server.py` (native app not built) |
| 27 Brokers | `brokers.py` (interfaces + stubs) |
| 28 Performance | `config.PerfLimits`, enforced in `scanner.py`, `data.load_csv` |

Conventions: trend/bias scores are 0-100 with 50 neutral (100 = fully bullish). A BUY uses the bias as is, a SELL uses `100 - bias`.
All thresholds live in `config.py`. Verify `RiskConfig.lot_size` against the current NSE contract specification.
