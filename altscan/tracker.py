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


def kind_params(kind: str, cfg) -> tuple:
    """(side, win %, loss %, horizon h) used to score a signal kind."""
    if kind in ("R", "SR", "D", "DO"):
        return -1, cfg.fade_tp_pct, cfg.fade_sl_pct, cfg.fade_hold_h
    if kind in ("Q", "QO"):
        return 1, cfg.sq_tp_pct, cfg.sq_sl_pct, cfg.sq_hold_h
    return 1, cfg.win_pct, cfg.loss_pct, cfg.horizon_h


def evaluate(entry: float, bars: pd.DataFrame, horizon: int, win: float, loss: float, side: int = 1) -> dict:
    """bars: closed 1h bars strictly after the alert hour, oldest first (high/low/close).
    side −1 (short): "up"/max_up = favourable fall, "dn"/max_dn = adverse rise; returns signed for the trade."""
    b = bars.head(horizon)
    n = len(b)
    out = {"bars": n, "max_up": None, "max_dn": None, "ret_24h": None, "ret_72h": None,
           "outcome": "open", "hit_ts": None, "done": 0}
    if n == 0:
        return out
    if side > 0:
        up = b["high"].to_numpy(float) / entry - 1
        dn = b["low"].to_numpy(float) / entry - 1
    else:
        up = 1 - b["low"].to_numpy(float) / entry
        dn = 1 - b["high"].to_numpy(float) / entry
    out["max_up"] = round(float(up.max() * 100), 2)
    out["max_dn"] = round(float(dn.min() * 100), 2)
    if n >= 24:
        out["ret_24h"] = round(float(side * (b["close"].iloc[23] / entry - 1) * 100), 2)
    if n >= 72:
        out["ret_72h"] = round(float(side * (b["close"].iloc[71] / entry - 1) * 100), 2)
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
        side, win, loss, horizon = kind_params(s["kind"], cfg)
        keys = s.keys()
        if "target" in keys and s["target"] and s["stop"] and s["price"]:
            # levels stored with the alert (screener.levels): exactly what the alert told the user
            entry = float(s["price"])
            win = abs(float(s["target"]) / entry - 1) * 100
            loss = abs(float(s["stop"]) / entry - 1) * 100
            horizon = int(s["hold_h"] or horizon)
        res = evaluate(float(s["price"]), bars, horizon, win, loss, side=side)
        store.update_outcome(s["id"], **res)
        n += 1
    return n
