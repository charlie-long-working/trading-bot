"""
Follow every alert for `horizon_h` hours on closed 1h bars after the alert hour:
max_up / max_dn, ret_24h / ret_72h and outcome = win (+win_pct first), loss (−loss_pct
first or both in the same bar), flat (neither by the horizon), open (still running).
Same definition as calibrate.outcomes, so live numbers compare with the backtest.
"""

from __future__ import annotations

import logging
from typing import Callable, Dict, Optional

import numpy as np
import pandas as pd

from altscan.store import Store

log = logging.getLogger("altscan")


def evaluate(entry: float, bars: pd.DataFrame, horizon: int, win: float, loss: float) -> dict:
    """bars: closed 1h bars strictly after the alert hour, oldest first (high/low/close)."""
    b = bars.head(horizon)
    n = len(b)
    out = {"bars": n, "max_up": None, "max_dn": None, "ret_24h": None, "ret_72h": None,
           "outcome": "open", "hit_ts": None, "done": 0}
    if n == 0:
        return out
    up = b["high"].to_numpy(float) / entry - 1
    dn = b["low"].to_numpy(float) / entry - 1
    out["max_up"] = round(float(up.max() * 100), 2)
    out["max_dn"] = round(float(dn.min() * 100), 2)
    if n >= 24:
        out["ret_24h"] = round(float((b["close"].iloc[23] / entry - 1) * 100), 2)
    if n >= 72:
        out["ret_72h"] = round(float((b["close"].iloc[71] / entry - 1) * 100), 2)
    hu = np.flatnonzero(up >= win / 100)
    hd = np.flatnonzero(dn <= -loss / 100)
    fu = hu[0] if len(hu) else None
    fd = hd[0] if len(hd) else None
    if fu is not None and (fd is None or fu < fd):
        out["outcome"], idx = "win", fu
    elif fd is not None:
        out["outcome"], idx = "loss", fd
    else:
        idx = None
    if idx is not None:
        out["hit_ts"] = pd.Timestamp(b.index[idx]).strftime("%Y-%m-%dT%H:%M:%SZ")
    if n >= horizon:
        out["done"] = 1
        if out["outcome"] == "open":
            out["outcome"] = "flat"
    return out


def update_all(store: Store, klines: Dict[str, pd.DataFrame], cfg,
               fetch: Optional[Callable[[str], pd.DataFrame]] = None,
               now: Optional[pd.Timestamp] = None) -> int:
    """Update every open signal. Uses this cycle's klines; `fetch(symbol)` for coins that left the universe."""
    now = now or pd.Timestamp.now(tz="UTC")
    n = 0
    for s in store.open_signals():
        kl = klines.get(s["symbol"])
        if kl is None and fetch is not None:
            try:
                kl = fetch(s["symbol"])
            except Exception as e:  # noqa: BLE001
                log.warning("tracker fetch %s: %s", s["symbol"], e)
                continue
        if kl is None or kl.empty:
            continue
        alert_hour = pd.Timestamp(s["ts"]).floor("h")
        k = kl.set_index("open_time").sort_index()
        bars = k[(k.index > alert_hour) & (k["close_time"] <= now)]
        res = evaluate(float(s["price"]), bars, cfg.horizon_h, cfg.win_pct, cfg.loss_pct)
        store.update_outcome(s["id"], **res)
        n += 1
    return n
