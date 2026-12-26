"""CLI:  python -m nifty_v4 {demo,backtest,scan,serve,walkforward,validate} ..."""
from __future__ import annotations

import argparse
import threading
import time

from .analytics import compute_stats
from .alerts import AlertEngine, console_sink
from .backtest import run_backtest, walk_forward
from .brokers import CSVSource, ReplaySource
from .config import DEFAULT
from .dashboard import render_text
from .data import load_csv, synthetic_nifty, validate_ohlcv
from .engine import V4Engine
from .scanner import LiveScanner
from .server import serve


def _print_stats(st):
    print({k: v for k, v in st.items() if k not in ("equity_curve", "score_distribution")})
    for r in st["score_distribution"]:
        print("  quality", r)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="nifty_v4")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("backtest", "walkforward", "validate", "scan", "serve"):
        p = sub.add_parser(name)
        p.add_argument("--csv", help="5m OHLCV csv (datetime,open,high,low,close,volume)")
        if name in ("scan", "serve"):
            p.add_argument("--replay", action="store_true", help="simulate live by replaying the CSV")
            p.add_argument("--interval", type=float, default=30.0)
            p.add_argument("--port", type=int, default=8765)
    d = sub.add_parser("demo")
    d.add_argument("--days", type=int, default=45)
    d.add_argument("--serve", action="store_true")
    a = ap.parse_args(argv)

    if a.cmd == "demo":
        df = synthetic_nifty(a.days)
        print(f"Synthetic data: {len(df)} bars. Results below are NOT real market performance.")
        res = run_backtest(df)
        print(f"backtest: {res.bars} bars in {res.seconds:.1f}s, {res.transitions} state transitions")
        _print_stats(res.stats)
        print(render_text(res.engine.snapshot, res.stats))
        if a.serve:
            serve(res.engine)
        return
    if a.cmd == "validate":
        _, rep = load_csv(a.csv)
        print(rep.summary(), rep.gaps[:10])
        return
    df, rep = load_csv(a.csv)
    print("data:", rep.summary())
    if a.cmd == "backtest":
        res = run_backtest(df)
        _print_stats(res.stats)
    elif a.cmd == "walkforward":
        for r in walk_forward(df):
            print(r)
    else:
        eng = V4Engine(DEFAULT, alerts=AlertEngine([console_sink]))
        src = ReplaySource(df, start=len(df) // 2) if a.replay else CSVSource(a.csv)
        sc = LiveScanner(src, eng, interval_s=a.interval if not a.replay else 0.0)
        if a.cmd == "serve":
            threading.Thread(target=sc.run, daemon=True).start()
            serve(eng, port=a.port)
        else:
            sc.run(max_cycles=(len(df) - src.i) if a.replay else None)
            print(render_text(eng.snapshot, compute_stats(eng.journal.all(True))))


if __name__ == "__main__":
    main()
