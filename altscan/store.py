"""SQLite store: alerts sent, their outcomes, scan snapshots, small key/value meta."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Dict, List, Optional

import pandas as pd

SCHEMA = """
CREATE TABLE IF NOT EXISTS signals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,            -- alert time, UTC ISO
    symbol TEXT NOT NULL,
    kind TEXT NOT NULL,          -- B | X | A | C
    a REAL, b REAL, c REAL, x REAL,
    price REAL NOT NULL,
    stop REAL,
    chg_24h REAL, vol_x REAL, oi_chg_4h REAL, oi_chg_24h REAL, funding REAL,
    tags TEXT, sectors TEXT,
    sent INTEGER NOT NULL DEFAULT 0,
    max_up REAL, max_dn REAL, ret_24h REAL, ret_72h REAL,
    outcome TEXT NOT NULL DEFAULT 'open',   -- open | win | loss | flat
    hit_ts TEXT,
    bars INTEGER NOT NULL DEFAULT 0,
    done INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS ix_signals_symbol_ts ON signals(symbol, ts);
CREATE INDEX IF NOT EXISTS ix_signals_done ON signals(done);
CREATE TABLE IF NOT EXISTS scans (
    ts TEXT NOT NULL, symbol TEXT NOT NULL,
    a REAL, b REAL, c REAL, x REAL, close REAL, chg_24h REAL, oi_chg_24h REAL, funding REAL
);
CREATE INDEX IF NOT EXISTS ix_scans_ts ON scans(ts);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
"""

SIGNAL_FIELDS = ["ts", "symbol", "kind", "a", "b", "c", "x", "price", "stop", "chg_24h", "vol_x",
                 "oi_chg_4h", "oi_chg_24h", "funding", "tags", "sectors", "sent", "target", "hold_h",
                 "oi_mcap", "ls_acc", "top_acc", "taker_1h"]
# columns added after the first deploy (ALTER TABLE on open)
MIGRATIONS = {"target": "REAL", "hold_h": "INTEGER", "oi_mcap": "REAL", "ls_acc": "REAL", "top_acc": "REAL", "taker_1h": "REAL"}


def _iso(t: pd.Timestamp) -> str:
    return pd.Timestamp(t).tz_convert("UTC").strftime("%Y-%m-%dT%H:%M:%SZ")


class Store:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.path)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        have = {r[1] for r in self.db.execute("PRAGMA table_info(signals)")}
        for col, typ in MIGRATIONS.items():
            if col not in have:
                self.db.execute(f"ALTER TABLE signals ADD COLUMN {col} {typ}")
        self.db.commit()

    def close(self) -> None:
        self.db.close()

    # ------------------------------------------------------------------ meta
    def get(self, key: str) -> Optional[str]:
        r = self.db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return r[0] if r else None

    def set(self, key: str, value: str) -> None:
        self.db.execute("INSERT INTO meta(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                        (key, value))
        self.db.commit()

    # ------------------------------------------------------------------ signals
    def last_alert(self, symbol: str, kinds: Optional[tuple] = None,
                   exclude: Optional[tuple] = None) -> Optional[pd.Timestamp]:
        q, args = "SELECT MAX(ts) FROM signals WHERE symbol=?", [symbol]
        if kinds:
            q += f" AND kind IN ({','.join('?' * len(kinds))})"
            args += list(kinds)
        if exclude:
            q += f" AND kind NOT IN ({','.join('?' * len(exclude))})"
            args += list(exclude)
        r = self.db.execute(q, args).fetchone()
        return pd.Timestamp(r[0]) if r and r[0] else None

    def add_signal(self, **kw) -> int:
        kw = dict(kw)
        kw["ts"] = _iso(kw["ts"])
        vals = [kw.get(f) for f in SIGNAL_FIELDS]
        cur = self.db.execute(
            f"INSERT INTO signals({','.join(SIGNAL_FIELDS)}) VALUES({','.join('?' * len(SIGNAL_FIELDS))})", vals)
        self.db.commit()
        return int(cur.lastrowid)

    def mark_sent(self, ids: List[int]) -> None:
        self.db.executemany("UPDATE signals SET sent=1 WHERE id=?", [(i,) for i in ids])
        self.db.commit()

    def open_signals(self) -> List[sqlite3.Row]:
        return self.db.execute("SELECT * FROM signals WHERE done=0").fetchall()

    def update_outcome(self, sid: int, **kw) -> None:
        cols = ", ".join(f"{k}=?" for k in kw)
        self.db.execute(f"UPDATE signals SET {cols} WHERE id=?", [*kw.values(), sid])
        self.db.commit()

    def signals_df(self, since: Optional[pd.Timestamp] = None) -> pd.DataFrame:
        q, args = "SELECT * FROM signals", ()
        if since is not None:
            q, args = q + " WHERE ts >= ?", (_iso(since),)
        df = pd.read_sql_query(q, self.db, params=args)
        if len(df):
            df["ts"] = pd.to_datetime(df["ts"], utc=True)
        return df

    # ------------------------------------------------------------------ scans
    def save_scan(self, ts: pd.Timestamp, table: pd.DataFrame, min_score: float = 40.0) -> int:
        """Keep rows where any score ≥ min_score (enough to recalibrate later, small DB)."""
        t = table[(table[["A", "B", "C", "X"]].max(axis=1) >= min_score)]
        rows = [(_iso(ts), s, r.A, r.B, r.C, r.X, r.close, _f(r.chg_24h), _f(r.oi_chg_24h), _f(r.funding))
                for s, r in t.iterrows()]
        self.db.executemany("INSERT INTO scans VALUES(?,?,?,?,?,?,?,?,?,?)", rows)
        self.db.commit()
        return len(rows)


def _f(x) -> Optional[float]:
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    return None if x != x else x


def stats(df: pd.DataFrame) -> Dict[str, float]:
    """Win/loss stats on decided-or-finished signals."""
    d = df[df["outcome"] != "open"]
    n = len(d)
    if n == 0:
        return {"n": 0}
    return {
        "n": n,
        "win": (d["outcome"] == "win").mean() * 100,
        "loss": (d["outcome"] == "loss").mean() * 100,
        "max_up_med": float(d["max_up"].median()),
    }
