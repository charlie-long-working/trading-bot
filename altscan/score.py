"""
Scores 0–100 on feature rows (see features.py):

  A  Gom hàng sớm  — giá nén, OI tăng khi giá đi ngang, volume tăng dần, funding ≤ 0
  B  Breakout      — phá đỉnh 72h/7d, volume đột biến, OI tăng, nến đóng gần đỉnh
  C  Mạnh vs BTC   — top RS vs BTC (24h/3d/7d), EMA20>EMA50 4h, RSI 4h 55–75
  X  Tổng hợp      — 0.5·max(A,B) + 0.2·min(A,B) + 0.3·C − phạt

Penalties (on X) and tags: funding nóng, đã chạy (+30%/24h), quá mua (RSI 4h > 80).
Each component is a linear ramp so scores move smoothly; weights sum to 100 per score.
"""

from __future__ import annotations

import numpy as np
import pandas as pd


def ramp(x, lo: float, hi: float) -> np.ndarray:
    """0 at lo, 1 at hi (works for lo > hi too), NaN → 0."""
    x = np.asarray(x, dtype=float)
    r = (x - lo) / (hi - lo)
    return np.nan_to_num(np.clip(r, 0.0, 1.0), nan=0.0)


def _col(df: pd.DataFrame, name: str) -> np.ndarray:
    return df[name].to_numpy(float) if name in df else np.full(len(df), np.nan)


def score_accum(df: pd.DataFrame) -> np.ndarray:
    chg24 = np.abs(_col(df, "chg_24h"))
    s = (25 * ramp(_col(df, "bbw_pct"), 0.45, 0.10)        # BB 4h width in bottom of its range
         + 30 * ramp(_col(df, "oi_chg_24h"), 5, 25)          # OI building
         + 20 * ramp(_col(df, "vol24_ratio"), 1.1, 2.0)      # volume waking up
         + 15 * ramp(_col(df, "funding"), 0.0001, -0.0003)   # funding ≤ 0.01% → shorts paying
         + 10 * ramp(_col(df, "range7d"), 30, 10))           # tight 7-day range
    flat = 0.3 + 0.7 * ramp(chg24, 12, 5)                    # already moving → not "early"
    flat = np.where(np.isnan(chg24), 0.3, flat)
    return np.round(s * flat, 1)


def score_breakout(df: pd.DataFrame) -> np.ndarray:
    brk168 = _col(df, "brk168") > 0
    brk72 = _col(df, "brk72") > 0
    near = 10 * ramp(_col(df, "dist_hi72"), -5, 0)
    level = np.where(brk168, 40, np.where(brk72, 30, near))
    s = (level
         + 30 * ramp(_col(df, "vol_x"), 1.5, 4.0)
         + 20 * ramp(_col(df, "oi_chg_4h"), 0, 8)
         + 10 * ramp(_col(df, "close_pos"), 0.4, 0.9))
    return np.round(s, 1)


def score_rs(df: pd.DataFrame) -> np.ndarray:
    e20, e50 = _col(df, "ema20_4h"), _col(df, "ema50_4h")
    close = _col(df, "close")
    rsi = _col(df, "rsi_4h")
    trend = 10 * (e20 > e50) + 10 * (close > e20)
    rsi_pts = np.where((rsi >= 55) & (rsi <= 75), 20, np.where((rsi >= 50) & (rsi <= 80), 10, 0))
    pos = sum((_col(df, k) > 0).astype(float) for k in ("rs_24h", "rs_72h", "rs_168h")) * (10 / 3)
    s = 50 * ramp(_col(df, "rs_rank"), 0.5, 0.95) + trend + rsi_pts + pos
    return np.round(s, 1)


def score_frame(df: pd.DataFrame, tags: bool = True) -> pd.DataFrame:
    """Return df with A, B, C, X and a `tags` column (comma-separated, Vietnamese)."""
    out = df.copy()
    a, b, c = score_accum(df), score_breakout(df), score_rs(df)
    x = 0.5 * np.maximum(a, b) + 0.2 * np.minimum(a, b) + 0.3 * c

    funding = _col(df, "funding")
    chg24 = _col(df, "chg_24h")
    rsi = _col(df, "rsi_4h")
    hot_fund = funding > 0.0005
    ran = chg24 > 30
    overbought = rsi > 80
    x = x - 10 * hot_fund - 15 * ran - 10 * overbought

    out["A"], out["B"], out["C"] = a, b, c
    out["X"] = np.round(np.clip(x, 0, 100), 1)
    if not tags:                     # research on millions of rows: skip the per-row label strings
        out["tags"] = ""
        return out
    tags = []
    for i in range(len(df)):
        t = []
        if hot_fund[i]:
            t.append("funding nóng")
        if ran[i]:
            t.append("đã chạy, đừng đuổi")
        if overbought[i]:
            t.append("quá mua 4h")
        if funding[i] < -0.0003:
            t.append("funding âm sâu (short đông)")
        tags.append(", ".join(t))
    out["A"], out["B"], out["C"] = a, b, c
    out["X"] = np.round(np.clip(x, 0, 100), 1)
    out["tags"] = tags
    return out


def score_fast(df: pd.DataFrame) -> np.ndarray:
    """F (15m breakout): 15m close above the 72h/24h high, 15m volume spike, OI 1h up, strong close."""
    brk72 = _col(df, "brk15_72h") > 0
    brk24 = _col(df, "brk15_24h") > 0
    near = 10 * ramp(_col(df, "dist15_hi72"), -3, 0)
    level = np.where(brk72, 40, np.where(brk24, 25, near))
    s = (level
         + 30 * ramp(_col(df, "vol_x15"), 2.0, 6.0)
         + 20 * ramp(_col(df, "oi15_chg_1h"), 0, 5)
         + 10 * ramp(_col(df, "close_pos15"), 0.5, 0.9))
    return np.round(s, 1)


def fast_mask(df: pd.DataFrame, cfg) -> pd.Series:
    """15m HOT rule: F high, 1h context (closed bar X or C) supportive, not already run."""
    if cfg.hot_fast is None or "F" not in df:
        return pd.Series(False, index=df.index)
    chg24 = df["chg_24h"].fillna(0) if "chg_24h" in df else pd.Series(0.0, index=df.index)
    ctx = pd.Series(False, index=df.index)
    if cfg.fast_ctx_x is None and cfg.fast_ctx_c is None:
        ctx[:] = True
    if cfg.fast_ctx_x is not None and "ctx_X" in df:
        ctx |= df["ctx_X"].fillna(0) >= cfg.fast_ctx_x
    if cfg.fast_ctx_c is not None and "ctx_C" in df:
        ctx |= df["ctx_C"].fillna(0) >= cfg.fast_ctx_c
    return (df["F"].fillna(0) >= cfg.hot_fast) & (chg24 < cfg.hot_breakout_max_chg24) & ctx


def hot_kind(df: pd.DataFrame, cfg) -> pd.Series:
    """
    Which instant-alert rule fires per row ("" = none). Priority B → F → X → A → C.
    Single source of truth for live alerts and calibrate.py / calibrate_fast.py.
    Rows with tier == "small" use the small-tier thresholds (B and X only, no 15m trigger).
    """
    if "tier" in df and (df["tier"] == "small").any():
        from dataclasses import replace
        small = (df["tier"] == "small").to_numpy()
        out = pd.Series("", index=df.index, dtype=object)
        if (~small).any():
            out[~small] = _hot_kind(df[~small], cfg).to_numpy()
        scfg = replace(cfg, hot_breakout=cfg.small_hot_breakout, hot_combo=cfg.small_hot_combo,
                       hot_fast=None, hot_accum=None, hot_rs=None)
        out[small] = _hot_kind(df[small], scfg).to_numpy()
        return out
    return _hot_kind(df, cfg)


def _hot_kind(df: pd.DataFrame, cfg) -> pd.Series:
    out = pd.Series("", index=df.index, dtype=object)
    chg24 = df["chg_24h"].fillna(0) if "chg_24h" in df else pd.Series(0.0, index=df.index)

    def ge(col, th):
        return df[col] >= th if col in df else pd.Series(False, index=df.index)

    rules = [
        ("C", cfg.hot_rs, ge("C", cfg.hot_rs or 0)),
        ("A", cfg.hot_accum, ge("A", cfg.hot_accum or 0)),
        ("X", cfg.hot_combo, ge("X", cfg.hot_combo or 0)),
        ("F", cfg.hot_fast, fast_mask(df, cfg)),
        ("B", cfg.hot_breakout, ge("B", cfg.hot_breakout or 0) & (chg24 < cfg.hot_breakout_max_chg24)),
    ]
    for kind, th, mask in rules:  # later rules overwrite → B has top priority
        if th is not None:
            out[mask.to_numpy()] = kind
    return out


KIND_LABEL = {
    "F": "Breakout nến 15m",
    "R": "SHORT: coin vừa bơm, đám đông long, alt yếu",
    "D": "SHORT D: coin vừa bơm, đám đông long, alt yếu hoặc USDT.D tăng",
    "Q": "LONG ép short: alt mạnh, BTC trên TB50, đám đông short",
    "DO": "Short D bản cũ (HOT có OI, OKX demo)",
    "QO": "Long ép short bản cũ (HOT có OI, OKX demo)",
    "L": "Long HOT bị bộ lọc loại",
    "SL": "Long HOT ngược mùa (bị chặn)",
    "SR": "Short R ngược mùa (bị chặn)",
    "B": "Breakout có volume",
    "X": "Điểm tổng cao",
    "A": "Gom hàng sớm",
    "C": "Mạnh hơn BTC",
}
