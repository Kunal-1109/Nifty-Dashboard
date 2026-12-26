"""SECTION 18 - Alert engine: Setup Forming, Retest, Confirmation, Trade Active, TP, SL."""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Callable

ALERT_TYPES = ("SETUP_FORMING", "RETEST", "CONFIRMATION", "TRADE_ACTIVE", "TP", "SL", "EOD_EXIT")


@dataclass
class Alert:
    type: str
    ts: str
    direction: str
    message: str
    key: str = ""


class AlertEngine:
    """Fan-out to sinks (console, JSONL file, any callable e.g. Telegram). Same (type,key) is sent once."""

    def __init__(self, sinks: list[Callable[[Alert], None]] | None = None):
        self.sinks = sinks if sinks is not None else []
        self.sent: list[Alert] = []
        self._seen: set = set()

    def emit(self, type_: str, ts, direction: str, message: str, key: str = "") -> Alert | None:
        assert type_ in ALERT_TYPES, type_
        k = (type_, key or message)
        if k in self._seen:
            return None
        self._seen.add(k)
        a = Alert(type_, str(ts), direction, message, key)
        self.sent.append(a)
        for s in self.sinks:
            try:
                s(a)
            except Exception as e:          # one broken sink must never stop the scanner
                print(f"[alert sink error] {e}")
        return a


def console_sink(a: Alert):
    print(f"[ALERT {a.ts}] {a.type} {a.direction}: {a.message}")


def file_sink(path):
    p = Path(path)

    def _w(a: Alert):
        with p.open("a") as f:
            f.write(json.dumps(asdict(a)) + "\n")
    return _w
