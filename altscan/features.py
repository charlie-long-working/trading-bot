"""
Vectorised features on 1h futures klines (+ 1h OI, funding). One row per 1h bar, so the
same code serves the live scan (last row) and the calibration replay (every row).

No look-ahead: 4h indicators come from *completed* 4h bars only, OI is taken as-of the
bar's close (or `now` for the forming bar).
"""

from __future__ import annotations

from typing import Dict, Optional, Union

import numpy as np
import pandas as pd

from botdown.engine_macd_rsi_bt import _atr, _ema, _rsi_wilder

def _ns(x) -> np.ndarray:
    """tz-aware datetimes (Series or Index) → naive UTC datetime64[ns] array."""
    s = pd.Series(x) if not isinstance(x, pd.Series) else x
    return s.dt.tz_convert("UTC").dt.tz_localize(None).to_numpy("datetime64[ns]")


def _pct_change(now: np.ndarray, past: np.ndarray) -> np.ndarray:
    """% change, NaN where the base is missing or ≤ 0 (zero OI right after listing → no inf)."""
    with np.errstate(divide="ignore", invalid="ignore"):
        out = (now / past - 1) * 100
    out[~np.isfinite(out) | ~(past > 0)] = np.nan
    return out


def _asof(ts: np.ndarray, vals: np.ndarray, t: np.ndarray, max_age: pd.Timedelta) -> np.ndarray:
    """Value of the series (ts sorted) at times t, NaN if none or older than max_age."""
    if len(ts) == 0:
        return np.full(len(t), np.nan)
    idx = np.searchsorted(ts, t, side="right") - 1
    out = np.where(idx >= 0, vals[np.clip(idx, 0, None)], np.nan)
    age = t - ts[np.clip(idx, 0, None)]
    out[(idx < 0) | (age > max_age.to_timedelta64())] = np.nan
    return out


def four_hour(d: pd.DataFrame, now: pd.Timestamp) -> pd.DataFrame:
    """Completed 4h bars (UTC 00/04/08…) with EMA20/50, RSI14, ATR14, BB width + percentile."""
    g = d.resample("4h", origin="epoch", label="left")
    b = pd.DataFrame({
        "open": g["open"].first(), "high": g["high"].max(), "low": g["low"].min(),
        "close": g["close"].last(), "n": g["close"].count(), "last_close_time": g["close_time"].max(),
    }).dropna(subset=["close"])
    b = b[(b["n"] == 4) & (b["last_close_time"] <= now)]
    out = pd.DataFrame(index=b.index)
    if len(b) < 2:
        return out.assign(ema20_4h=np.nan, ema50_4h=np.nan, rsi_4h=np.nan, atr_4h=np.nan,
                          bbw_4h=np.nan, bbw_pct=np.nan, avail=b.index + pd.Timedelta(hours=4))
    c, hi, lo = (b[k].to_numpy(float) for k in ("close", "high", "low"))
    out["ema20_4h"] = _ema(c, 20)
    out["ema50_4h"] = _ema(c, 50)
    out["rsi_4h"] = _rsi_wilder(c, 14) if len(c) > 15 else np.nan
    out["atr_4h"] = _atr(hi, lo, c, 14) if len(c) >= 14 else np.nan
    sma = b["close"].rolling(20).mean()
    out["bbw_4h"] = 4 * b["close"].rolling(20).std() / sma * 100
    out["bbw_pct"] = out["bbw_4h"].rolling(120, min_periods=40).rank(pct=True)
    out["avail"] = b.index + pd.Timedelta(hours=4)
    # first ~50 bars of EMA50 are warm-up noise
    out.loc[out.index[: min(len(out), 50)], "ema50_4h"] = np.nan
    return out


def hourly_features(kl: pd.DataFrame, oi: Optional[pd.DataFrame] = None,
                    funding: Union[None, float, pd.DataFrame] = None,
                    now: Optional[pd.Timestamp] = None) -> pd.DataFrame:
    """
    kl: klines_to_df frame (open_time, open, high, low, close, volume, quote_volume, close_time).
    oi: oi_to_df frame (ts, oi). funding: current rate (float) or history frame (ts, funding).
    Returns a frame indexed by open_time; last row may be the forming bar.
    """
    now = now or pd.Timestamp.now(tz="UTC")
    d = kl.sort_values("open_time").drop_duplicates("open_time").set_index("open_time")
    c, hi, lo, qv = d["close"], d["high"], d["low"], d["quote_volume"]
    f = pd.DataFrame(index=d.index)
    f["close"] = c
    f["closed"] = d["close_time"] <= now
    f["avail"] = d["close_time"].where(f["closed"], now)
    for k in (1, 4, 24, 72, 168):
        f[f"chg_{k}h"] = (c / c.shift(k) - 1) * 100
    f["vol_x"] = qv / qv.shift(1).rolling(24, min_periods=12).mean()
    f["vol24_ratio"] = qv.rolling(24).sum() / (qv.shift(24).rolling(168, min_periods=96).sum() / 7)
    f["qv24"] = qv.rolling(24, min_periods=1).sum()
    hi72 = hi.shift(1).rolling(72, min_periods=48).max()
    hi168 = hi.shift(1).rolling(168, min_periods=120).max()
    f["brk72"] = c > hi72
    f["brk168"] = c > hi168
    f["dist_hi72"] = (c / hi72 - 1) * 100
    rng = hi - lo
    f["close_pos"] = ((c - lo) / rng).where(rng > 0, 0.5)
    f["range7d"] = (hi.rolling(168, min_periods=120).max() / lo.rolling(168, min_periods=120).min() - 1) * 100

    # 4h context from completed bars, joined on availability time
    b4 = four_hour(d, now)
    cols4 = ["ema20_4h", "ema50_4h", "rsi_4h", "atr_4h", "bbw_4h", "bbw_pct"]
    t = _ns(f["avail"])
    if len(b4):
        av = _ns(b4["avail"])
        for col in cols4:
            f[col] = _asof(av, b4[col].to_numpy(float), t, pd.Timedelta(hours=8))
    else:
        for col in cols4:
            f[col] = np.nan

    # open interest (contracts, so price moves don't fake OI growth)
    if oi is not None and len(oi):
        o = oi.sort_values("ts")
        ts = _ns(o["ts"])
        v = o["oi"].to_numpy(float)
        now_oi = _asof(ts, v, t, pd.Timedelta(hours=2))
        for k in (1, 4, 24):
            past = _asof(ts, v, t - np.timedelta64(k, "h"), pd.Timedelta(hours=2))
            f[f"oi_chg_{k}h"] = _pct_change(now_oi, past)
        if "oi_value" in o:
            f["oi_usd"] = _asof(ts, o["oi_value"].to_numpy(float), t, pd.Timedelta(hours=2))
        else:
            f["oi_usd"] = now_oi * c.to_numpy(float)
    else:
        for k in (1, 4, 24):
            f[f"oi_chg_{k}h"] = np.nan
        f["oi_usd"] = np.nan

    if isinstance(funding, pd.DataFrame) and len(funding):
        fu = funding.sort_values("ts")
        f["funding"] = _asof(_ns(fu["ts"]), fu["funding"].to_numpy(float), t, pd.Timedelta(hours=9))
    elif isinstance(funding, (int, float)):
        f["funding"] = float(funding)
    else:
        f["funding"] = np.nan
    return f


def fast_features(kl15: pd.DataFrame, oi15: Optional[pd.DataFrame] = None,
                  now: Optional[pd.Timestamp] = None) -> pd.DataFrame:
    """
    15m trigger features (one row per 15m bar). Live uses the last *closed* row, right after
    the bar closes. OI comes from 15m openInterestHist snapshots, as-of the bar close.
    """
    now = now or pd.Timestamp.now(tz="UTC")
    d = kl15.sort_values("open_time").drop_duplicates("open_time").set_index("open_time")
    c, hi, lo, qv = d["close"], d["high"], d["low"], d["quote_volume"]
    f = pd.DataFrame(index=d.index)
    f["close15"] = c
    f["closed"] = d["close_time"] <= now
    f["avail"] = d["close_time"].where(f["closed"], now)
    f["chg_15m"] = (c / c.shift(1) - 1) * 100
    f["chg_1h_15"] = (c / c.shift(4) - 1) * 100
    f["chg_24h_15"] = (c / c.shift(96) - 1) * 100
    f["vol_x15"] = qv / qv.shift(1).rolling(96, min_periods=48).mean()
    hi72 = hi.shift(1).rolling(288, min_periods=192).max()
    hi24 = hi.shift(1).rolling(96, min_periods=64).max()
    f["brk15_72h"] = c > hi72
    f["brk15_24h"] = c > hi24
    f["dist15_hi72"] = (c / hi72 - 1) * 100
    rng = hi - lo
    f["close_pos15"] = ((c - lo) / rng).where(rng > 0, 0.5)
    t = _ns(f["avail"])
    if oi15 is not None and len(oi15):
        o = oi15.sort_values("ts")
        ts, v = _ns(o["ts"]), o["oi"].to_numpy(float)
        now_oi = _asof(ts, v, t, pd.Timedelta(minutes=30))
        for name, mins in (("oi15_chg_15m", 15), ("oi15_chg_1h", 60)):
            past = _asof(ts, v, t - np.timedelta64(mins, "m"), pd.Timedelta(minutes=30))
            f[name] = _pct_change(now_oi, past)
    else:
        f["oi15_chg_15m"] = np.nan
        f["oi15_chg_1h"] = np.nan
    return f


RS_WEIGHTS = {"rs_24h": 0.3, "rs_72h": 0.3, "rs_168h": 0.4}


def add_btc_context(f: pd.DataFrame, btc: pd.DataFrame) -> pd.DataFrame:
    """Coin return minus BTC return (24h/72h/168h) + BTC 4h change, aligned by bar."""
    b = btc.reindex(f.index)
    f = f.copy()
    for k in (24, 72, 168):
        f[f"rs_{k}h"] = f[f"chg_{k}h"] - b[f"chg_{k}h"]
    f["btc_chg_4h"] = b["chg_4h"]
    return f


def rs_rank(rs: Dict[str, pd.DataFrame]) -> pd.DataFrame:
    """
    Cross-sectional percentile (0..1) of relative strength vs BTC, per timestamp.
    rs: {"rs_24h": time×symbol frame, ...} → weighted mean of the three ranks.
    """
    total = None
    for k, w in RS_WEIGHTS.items():
        r = rs[k].rank(axis=1, pct=True) * w
        total = r if total is None else total.add(r, fill_value=0)
    return total


def _pct_vs(ref: np.ndarray, x: np.ndarray) -> np.ndarray:
    """Percentile of each x within the reference sample (NaN-aware)."""
    ref = np.sort(ref[~np.isnan(ref)])
    if len(ref) == 0:
        return np.zeros(len(x))
    out = np.searchsorted(ref, x, side="right") / len(ref)
    return np.where(np.isnan(x), 0.0, out)


def snapshot_rs_rank(rows: pd.DataFrame, main: Optional[pd.Series] = None) -> pd.Series:
    """
    Live: rows = one row per symbol (index symbol) → rs_rank Series.
    `main` (bool mask): rank main-tier coins among themselves (as calibrated) and place
    other coins on the main-tier distribution, so adding small coins never shifts main scores.
    """
    total = pd.Series(0.0, index=rows.index)
    if main is None:
        main = pd.Series(True, index=rows.index)
    for k, w in RS_WEIGHTS.items():
        r = pd.Series(0.0, index=rows.index)
        r[main] = rows.loc[main, k].rank(pct=True).fillna(0)
        if (~main).any():
            r[~main] = _pct_vs(rows.loc[main, k].to_numpy(float), rows.loc[~main, k].to_numpy(float))
        total += r * w
    return total


def rs_rank_tiered(rs: Dict[str, pd.DataFrame], main_cols) -> pd.DataFrame:
    """Panel version of snapshot_rs_rank: main columns ranked per row, others vs main per row."""
    main_cols = [c for c in rs["rs_24h"].columns if c in set(main_cols)]
    other = [c for c in rs["rs_24h"].columns if c not in set(main_cols)]
    total = rs_rank({k: v[main_cols] for k, v in rs.items()})
    if other:
        extra = pd.DataFrame(0.0, index=total.index, columns=other)
        for k, w in RS_WEIGHTS.items():
            m = rs[k][main_cols].reindex(total.index).to_numpy(float)
            valid = (~np.isnan(m)).sum(axis=1)
            for col in other:
                x = rs[k][col].reindex(total.index).to_numpy(float)
                cnt = (m <= x[:, None]).sum(axis=1)
                pct = np.where(valid > 0, cnt / np.maximum(valid, 1), 0.0)
                extra[col] += np.where(np.isnan(x), 0.0, pct) * w
        total = total.join(extra)
    return total
