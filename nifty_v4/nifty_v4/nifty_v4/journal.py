"""SECTION 21 - Journal system (SQLite)."""
from __future__ import annotations

import json
import sqlite3
import threading

SCHEMA = """
CREATE TABLE IF NOT EXISTS trades (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  signal_id TEXT, datetime TEXT, direction TEXT,
  entry REAL, sl REAL, tp REAL, qty INTEGER,
  result TEXT DEFAULT 'OPEN', exit_price REAL, exit_time TEXT,
  pnl_points REAL, pnl_money REAL, r_multiple REAL,
  bias REAL, setup REAL, confirmation REAL, trade_quality REAL,
  reasons TEXT, notes TEXT DEFAULT ''
);
"""


class Journal:
    def __init__(self, path: str = ":memory:"):
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        with self._lock:
            self._db.executescript(SCHEMA)

    def open_trade(self, *, signal_id, ts, direction, entry, sl, tp, qty, bias, setup, confirmation, quality, reasons) -> int:
        with self._lock:
            cur = self._db.execute(
                "INSERT INTO trades(signal_id,datetime,direction,entry,sl,tp,qty,bias,setup,confirmation,trade_quality,reasons)"
                " VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                (signal_id, str(ts), direction, entry, sl, tp, qty, bias, setup, confirmation, quality, json.dumps(reasons)))
            self._db.commit()
            return cur.lastrowid

    def close_trade(self, trade_id: int, *, result, exit_price, exit_time, pnl_points, pnl_money, r_multiple):
        with self._lock:
            self._db.execute("UPDATE trades SET result=?,exit_price=?,exit_time=?,pnl_points=?,pnl_money=?,r_multiple=? WHERE id=?",
                             (result, exit_price, str(exit_time), pnl_points, pnl_money, r_multiple, trade_id))
            self._db.commit()

    def add_note(self, trade_id: int, note: str):
        with self._lock:
            self._db.execute("UPDATE trades SET notes = notes || ? WHERE id=?", (note + "\n", trade_id))
            self._db.commit()

    def all(self, closed_only: bool = False) -> list[dict]:
        q = "SELECT * FROM trades" + (" WHERE result!='OPEN'" if closed_only else "") + " ORDER BY id"
        with self._lock:
            rows = [dict(r) for r in self._db.execute(q)]
        for r in rows:
            r["reasons"] = json.loads(r["reasons"]) if r["reasons"] else {}
        return rows
