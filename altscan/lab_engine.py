"""
Quant lab engine: vectorised target-weight backtest on the hourly perp panel (altscan.lab_panel).

A strategy returns target weights W (rows = decision hours, columns = symbols, value = signed fraction of
equity; Σ|w| = gross leverage). Weights are held until the next decision row. Hourly P&L:

    pnl[t] = Σ w[t-1]·ret[t]  −  Σ w[t-1]·funding[t]  −  Σ |w[t] − w[t-1]|·cost_side

cost_side = taker fee 0.05% + slippage by liquidity (30-day average daily $ volume):
≥ $500M → 0.02%, ≥ $50M → 0.05%, else 0.15%. Funding is the real Binance rate (long pays when > 0).
Weights are constant between decisions (no drift); a coin with no price has its weight dropped.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import cached_property

import numpy as np
import pandas as pd

import json
import re

from altscan.config import DATA_DIR
from altscan.lab_panel import load as load_panel

FEE = 0.0005
SLIP_TIERS = ((500e6, 0.0002), (50e6, 0.0005), (0.0, 0.0015))
H_YEAR = 24 * 365


def okx_base(sym: str) -> str:
    b = sym[:-4]
    return re.sub(r"^(1000000|10000|1000|1M)", "", b)


def okx_listed(kind: str) -> dict:
    """{base: listing time} of OKX USDT instruments live today (kind 'swap' or 'spot+swap' = later of both)."""
    d = json.loads((DATA_DIR / "okx_instruments.json").read_text())
    sw, sp = d["swap"], d["spot"]
    keys = set(sw) & set(sp) if kind == "spot+swap" else set(sw)
    return {k: pd.Timestamp(max(sw[k], sp.get(k, 0) if kind == "spot+swap" else 0), unit="ms", tz="UTC") for k in keys}


@dataclass
class Lab:
    M: dict

    @classmethod
    def open(cls) -> "Lab":
        return cls(load_panel())

    # ---------- base matrices ----------
    @cached_property
    def close(self) -> pd.DataFrame:
        return self.M["close"]

    @cached_property
    def ret(self) -> np.ndarray:
        c = self.close.to_numpy(np.float64)
        r = np.zeros_like(c)
        r[1:] = c[1:] / c[:-1] - 1.0
        r[~np.isfinite(r)] = 0.0
        return np.clip(r, -0.9, 3.0).astype(np.float32)

    @cached_property
    def alive(self) -> np.ndarray:
        """Price exists at t and t-1 (a position can be held through bar t)."""
        c = self.close.to_numpy()
        a = np.isfinite(c)
        a[1:] &= a[:-1]
        return a

    @cached_property
    def fund(self) -> np.ndarray:
        return self.M["fund"].to_numpy(np.float32)

    @cached_property
    def adv(self) -> pd.DataFrame:
        """30-day average daily $ volume, hourly."""
        return self.M["qv"].fillna(0).rolling(720, min_periods=24 * 7).sum() / 30.0

    @cached_property
    def age_h(self) -> pd.DataFrame:
        return self.close.notna().cumsum()

    @cached_property
    def cost_side(self) -> np.ndarray:
        a = self.adv.to_numpy()
        s = np.full(a.shape, SLIP_TIERS[-1][1], np.float32)
        for thr, sl in reversed(SLIP_TIERS[:-1]):
            s[a >= thr] = sl
        return s + FEE

    # ---------- daily helpers ----------
    @cached_property
    def daily_close(self) -> pd.DataFrame:
        """Close at 00:00 UTC (= last hourly close of the previous day)."""
        c = self.close.shift(1)
        return c[c.index.hour == 0]

    def universe(self, n: int, min_age_days: int = 30, hours: pd.DatetimeIndex | None = None,
                 okx: str | None = None) -> pd.DataFrame:
        """Top-n by 30d ADV among coins with ≥ min_age_days of history, at the given hours (default daily 00:00).
        okx='swap' / 'spot+swap' keeps only coins OKX lists today (data/altscan/okx_instruments.json), from their
        OKX listing time on. Survivorship remains: coins OKX has delisted are missing."""
        hours = hours if hours is not None else self.daily_close.index
        adv = self.adv.reindex(hours)
        age = self.age_h.reindex(hours)
        px = self.close.shift(1).reindex(hours)
        ok = (age >= min_age_days * 24) & px.notna() & (adv > 0)
        if okx:
            lt = okx_listed(okx)
            far = pd.Timestamp("2100-01-01", tz="UTC")
            since = pd.Series([lt.get(okx_base(c), far) for c in ok.columns], index=ok.columns)
            ok = ok & (ok.index.to_numpy()[:, None] >= since.to_numpy()[None, :])
        rk = adv.where(ok).rank(axis=1, ascending=False)
        return rk <= n

    # ---------- backtest ----------
    def run(self, W: pd.DataFrame, cost_mult: float = 1.0) -> pd.DataFrame:
        """Hourly ledger → daily frame: ret (net), gross, fund, cost, turnover, long/short gross exposure."""
        W = W.reindex(columns=self.close.columns).fillna(0.0)
        Wh = W.reindex(self.close.index, method="ffill").fillna(0.0).to_numpy(np.float32)
        Wh[~np.isfinite(self.close.to_numpy())] = 0.0
        prev = np.zeros_like(Wh)
        prev[1:] = Wh[:-1]
        prev[~self.alive] = 0.0
        gross_pnl = (prev * self.ret).sum(1)
        fund_pnl = -(prev * self.fund).sum(1)
        turn = np.abs(Wh - prev)
        cost = (turn * self.cost_side).sum(1) * cost_mult
        df = pd.DataFrame(
            {
                "gross": gross_pnl,
                "fund": fund_pnl,
                "cost": -cost,
                "turnover": turn.sum(1),
                "long": np.clip(Wh, 0, None).sum(1),
                "short": -np.clip(Wh, None, 0).sum(1),
            },
            index=self.close.index,
        )
        df["ret"] = df["gross"] + df["fund"] + df["cost"]
        agg = {"gross": "sum", "fund": "sum", "cost": "sum", "turnover": "sum", "ret": "sum", "long": "mean", "short": "mean"}
        return df.resample("1D").agg(agg)


# ---------- metrics ----------
def metrics(r: pd.Series) -> dict:
    """Daily simple returns (sum of hourly ≈ fine at these sizes)."""
    r = r.dropna()
    if len(r) < 20 or r.std() == 0:
        return {"days": len(r)}
    eq = (1 + r).cumprod()
    dd = (eq / eq.cummax() - 1).min()
    ann = r.mean() * 365
    vol = r.std() * np.sqrt(365)
    return {
        "days": len(r),
        "ann%": round(100 * ann, 1),
        "vol%": round(100 * vol, 1),
        "sharpe": round(ann / vol, 2),
        "maxdd%": round(100 * dd, 1),
        "hit%": round(100 * (r > 0).mean(), 1),
        "t": round(r.mean() / r.std() * np.sqrt(len(r)), 2),
    }


def sharpe(r: pd.Series) -> float:
    r = r.dropna()
    return float(r.mean() / r.std() * np.sqrt(365)) if len(r) > 20 and r.std() > 0 else np.nan


def walk_forward(rets: dict[str, pd.Series], train_days: int = 365, test_days: int = 91, start: str = "2022-01-01"):
    """Pick the param set with the best trailing-train Sharpe, hold it for the next test window. Returns the
    stitched OOS daily series and the list of (test_start, chosen)."""
    R = pd.DataFrame(rets).fillna(0.0)
    t0 = pd.Timestamp(start, tz="UTC")
    out, picks = [], []
    while t0 < R.index[-1]:
        tr = R[(R.index >= t0 - pd.Timedelta(days=train_days)) & (R.index < t0)]
        te = R[(R.index >= t0) & (R.index < t0 + pd.Timedelta(days=test_days))]
        if len(te) == 0:
            break
        s = tr.mean() / tr.std().replace(0, np.nan)
        best = s.idxmax() if s.notna().any() else R.columns[0]
        out.append(te[best])
        picks.append((t0.date().isoformat(), best))
        t0 += pd.Timedelta(days=test_days)
    return pd.concat(out), picks


def vol_target(r: pd.Series, target_ann: float = 0.20, lookback: int = 60, cap: float = 3.0) -> pd.Series:
    """Scale by trailing realised vol (known at the start of each day)."""
    v = r.rolling(lookback, min_periods=20).std().shift(1) * np.sqrt(365)
    k = (target_ann / v).clip(upper=cap).fillna(0)
    return r * k
