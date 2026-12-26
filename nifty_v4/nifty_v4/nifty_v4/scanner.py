"""SECTION 25 - Live scanner: market monitoring, signal tracking, state tracking."""
from __future__ import annotations

import threading
import time

import pandas as pd

from .brokers import DataSource
from .config import DEFAULT, Config
from .data import validate_ohlcv
from .engine import Snapshot, V4Engine


class LiveScanner:
    def __init__(self, source: DataSource, engine: V4Engine | None = None, cfg: Config = DEFAULT, interval_s: float = 30.0,
                 on_snapshot=None):
        self.source, self.cfg = source, cfg
        self.engine = engine or V4Engine(cfg)
        self.interval_s = interval_s
        self.on_snapshot = on_snapshot
        self.last_ts: pd.Timestamp | None = None
        self.warnings: list[str] = []
        self.scan_times: list[float] = []
        self._stop = threading.Event()

    def scan_once(self) -> list[Snapshot]:
        """Fetch, validate, and feed every new closed candle to the engine (catch-up safe)."""
        t0 = time.time()
        df, rep = validate_ohlcv(self.source.fetch())
        df = df.iloc[-self.cfg.perf.max_bars_5m:]                       # memory / dataset limit
        if rep.invalid_removed or rep.duplicates_removed:
            self.warnings.append(f"data cleaned: {rep.summary()}")
        new = df.index > self.last_ts if self.last_ts is not None else None
        positions = range(len(df) - 1, len(df)) if new is None else [i for i in range(len(df)) if new[i]]
        snaps = []
        for i in positions:
            snap = self.engine.on_bar(df.iloc[: i + 1])
            self.last_ts = df.index[i]
            snaps.append(snap)
            if self.on_snapshot:
                self.on_snapshot(snap)
        dt = time.time() - t0
        self.scan_times.append(dt)
        if dt > self.cfg.perf.max_scan_seconds * max(1, len(snaps)):
            self.warnings.append(f"slow scan {dt:.2f}s for {len(snaps)} bar(s)")
        return snaps

    def run(self, max_cycles: int | None = None):
        n = 0
        while not self._stop.is_set():
            try:
                self.scan_once()
            except Exception as e:                                       # keep monitoring through feed hiccups
                self.warnings.append(f"scan error: {e!r}")
            n += 1
            if max_cycles and n >= max_cycles:
                break
            self._stop.wait(self.interval_s)

    def stop(self):
        self._stop.set()
