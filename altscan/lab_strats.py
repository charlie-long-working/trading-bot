"""
Quant lab strategy families. Each builder returns {param_label: W} with W = target weights on decision rows
(see altscan.lab_engine). Signals only use data up to the decision time (daily rows = 00:00 UTC, built from
the close of the previous hour).
"""

from __future__ import annotations

import itertools

import numpy as np
import pandas as pd

from altscan.lab_engine import Lab

ALT_EXCL = {"BTCUSDT", "ETHUSDT"}


# ---------------- helpers ----------------
def _xs_ls(sig: pd.DataFrame, univ: pd.DataFrame, k: int, gross: float = 1.0) -> pd.DataFrame:
    """Long the k highest signal, short the k lowest (within the universe), equal weight, dollar neutral."""
    s = sig.where(univ)
    n = s.notna().sum(1)
    hi = s.rank(axis=1, ascending=False, method="first") <= k
    lo = s.rank(axis=1, ascending=True, method="first") <= k
    w = (hi.astype(float) - lo.astype(float)) * (gross / (2 * k))
    return w.mul((n >= 4 * k).astype(float), axis=0)


def _every(W: pd.DataFrame, days: int) -> pd.DataFrame:
    return W.iloc[::days] if days > 1 else W


def _daily_fund(lab: Lab) -> pd.DataFrame:
    """Funding summed per UTC day, indexed at the NEXT day's 00:00 (known by then)."""
    f = lab.M["fund"].resample("1D").sum()
    f.index = f.index + pd.Timedelta(days=1)
    return f


def _hourly_univ(lab: Lab, n: int) -> pd.DataFrame:
    return lab.universe(n).reindex(lab.close.index, method="ffill").fillna(False)


def _events_to_w(trig: pd.DataFrame, hold_h: int, per: float, side: float, cap: float = 1.0) -> pd.DataFrame:
    """Each trigger opens a position of size `per` (sign = side) held hold_h hours; no re-entry while open."""
    T = trig.to_numpy(bool)
    act = np.zeros_like(T, dtype=bool)
    last = np.full(T.shape[1], -10**9)
    for t in range(T.shape[0]):
        row = T[t]
        if row.any():
            new = row & (t - last >= hold_h)
            last[new] = t
        act[t] = (t - last) < hold_h
    w = act.astype(np.float32) * per * side
    g = np.abs(w).sum(1, keepdims=True)
    scale = np.where(g > cap, cap / np.maximum(g, 1e-9), 1.0)
    return pd.DataFrame(w * scale, index=trig.index, columns=trig.columns)


def _btc_hedge(lab: Lab, W: pd.DataFrame, beta: float = 1.0) -> pd.DataFrame:
    """Add a BTC leg that offsets the net dollar exposure (×beta)."""
    W = W.copy()
    if "BTCUSDT" not in W.columns:
        W["BTCUSDT"] = 0.0
    W["BTCUSDT"] = W["BTCUSDT"] - beta * W.drop(columns="BTCUSDT").sum(1)
    return W


# ---------------- families ----------------
def xs_momentum(lab: Lab) -> dict:
    dc, U = lab.daily_close, lab.universe(100)
    out = {}
    for L, k, reb in itertools.product((7, 14, 30, 60), (10, 20), (7,)):
        sig = dc / dc.shift(L) - 1
        out[f"L{L} k{k}"] = _every(_xs_ls(sig, U, k), reb)
    return out


def xs_momentum_okx(lab: Lab) -> dict:
    """Momentum restricted to coins with an OKX USDT swap today."""
    dc, U = lab.daily_close, lab.universe(100, okx="swap")
    out = {}
    for L, k in itertools.product((7, 14, 30, 60), (10, 20)):
        out[f"L{L} k{k}"] = _every(_xs_ls(dc / dc.shift(L) - 1, U, k), 7)
    return out


def xs_reversal(lab: Lab) -> dict:
    dc, U = lab.daily_close, lab.universe(100)
    out = {}
    for L, k in itertools.product((1, 3, 5), (10, 20)):
        sig = -(dc / dc.shift(L) - 1)
        out[f"L{L} k{k}"] = _xs_ls(sig, U, k)
    return out


def funding_carry_ls(lab: Lab) -> dict:
    """Long most-negative funding, short most-positive (perp only, dollar neutral)."""
    U, fd = lab.universe(100), _daily_fund(lab)
    out = {}
    for L, k, reb in itertools.product((1, 3, 7), (10, 20), (1, 3)):
        sig = -fd.rolling(L).mean().reindex(U.index)
        out[f"L{L} k{k} reb{reb}"] = _every(_xs_ls(sig, U, k), reb)
    return out


def cash_and_carry(lab: Lab) -> dict:
    return _cash_and_carry(lab, lab.universe(50))


def cash_and_carry_okx(lab: Lab) -> dict:
    """Same, but only coins with both spot and swap on OKX today and ≥ 1 year of history (tradeable version)."""
    return _cash_and_carry(lab, lab.universe(50, min_age_days=365, okx="spot+swap"))


def _cash_and_carry(lab: Lab, U: pd.DataFrame) -> dict:
    """Short perp + long spot on the top-50 coins whose funding is high. Price legs cancel; P&L = funding
    received − costs of both legs (runner drops price P&L, cost ×3). Hysteresis: open when the trailing
    L-day mean funding > thr (per day), close when the 3-day mean < 0; at most k coins, 1/k each."""
    fd = _daily_fund(lab)
    out = {}
    for L, k, thr in itertools.product((3, 7), (3, 5), (0.0003, 0.0006)):
        f_in = fd.rolling(L).mean().reindex(U.index)
        f_out = fd.rolling(3).mean().reindex(U.index)
        A, B, Uv = f_in.to_numpy(), f_out.to_numpy(), U.to_numpy()
        held = np.zeros(A.shape[1], bool)
        W = np.zeros(A.shape)
        for t in range(A.shape[0]):
            held &= Uv[t] & (np.nan_to_num(B[t], nan=-1) > 0)
            room = k - held.sum()
            if room > 0:
                cand = np.where(~held & Uv[t] & (np.nan_to_num(A[t], nan=-1) > thr))[0]
                if len(cand):
                    held[cand[np.argsort(-A[t, cand])][:room]] = True
            W[t, held] = -1.0 / k
        out[f"L{L} k{k} thr{thr*1e4:.0f}bp/d"] = pd.DataFrame(W, index=U.index, columns=U.columns)
    return out


def ts_trend(lab: Lab) -> dict:
    """EMA trend on BTC, ETH and a top-20 basket; long/short or long/flat; inverse-vol per asset."""
    dc = lab.daily_close
    U20 = lab.universe(20)
    rv = (np.log(dc).diff().rolling(30).std() * np.sqrt(365)).clip(lower=0.2)
    out = {}
    for n, mode, which in itertools.product((20, 50, 100, 200), ("ls", "lf"), ("BTC", "ETH", "top20")):
        ema = dc.ewm(span=n, adjust=False, min_periods=n).mean()
        sgn = np.sign(dc - ema)
        if mode == "lf":
            sgn = sgn.clip(lower=0)
        w = sgn * (0.5 / rv)  # 50% vol target per asset
        if which in ("BTC", "ETH"):
            w = w[[f"{which}USDT"]].clip(-1.5, 1.5)
        else:
            w = (w.where(U20) / 20).clip(-0.1, 0.1).fillna(0)
        out[f"{which} ema{n} {mode}"] = w.fillna(0)
    return out


def pump_fade(lab: Lab) -> dict:
    """Short coins up > X% over 24h (top-200), hold H hours, 10% equity each (cap gross 1); optional BTC hedge."""
    c = lab.close
    U = _hourly_univ(lab, 200)
    r24 = c / c.shift(24) - 1
    out = {}
    for X, H, hedge in itertools.product((0.2, 0.3, 0.5), (24, 72), (False, True)):
        trig = (r24 > X) & U & ~c.columns.isin(list(ALT_EXCL))
        w = _events_to_w(trig, H, 0.1, -1.0)
        if hedge:
            w = _btc_hedge(lab, w)
        out[f"X{int(X*100)} H{H}{' hedged' if hedge else ''}"] = w
    return out


def funding_fade(lab: Lab) -> dict:
    """At a funding print: rate ≥ thr → short; ≤ −thr → long. Hold H hours, 10% each."""
    F = lab.M["fund"]
    U = _hourly_univ(lab, 200)
    out = {}
    for thr, H, side in itertools.product((0.0005, 0.001, 0.002), (24, 72), ("short", "long")):
        trig = ((F >= thr) if side == "short" else (F <= -thr)) & U
        w = _events_to_w(trig, H, 0.1, -1.0 if side == "short" else 1.0)
        out[f"{side} |f|≥{thr*100:.2f}% H{H}"] = w
    return out


def new_listing_short(lab: Lab) -> dict:
    """Short every new perp from day d0 to day d1 after its first bar, equal weight (cap gross 1)."""
    c = lab.close
    first = c.notna().idxmax()
    first = first[first > pd.Timestamp("2021-02-01", tz="UTC")]
    dc_idx = lab.daily_close.index
    out = {}
    for d0, d1, hedge in itertools.product((1, 3, 7), (14, 30, 60), (False, True)):
        w = pd.DataFrame(0.0, index=dc_idx, columns=c.columns)
        for s, t in first.items():
            a, b = t.ceil("D") + pd.Timedelta(days=d0), t.ceil("D") + pd.Timedelta(days=d1)
            w.loc[(w.index >= a) & (w.index < b), s] = -1.0
        n = (w != 0).sum(1).clip(lower=5)
        w = w.div(n, axis=0)
        if hedge:
            w = _btc_hedge(lab, w)
        out[f"d{d0}-{d1}{' hedged' if hedge else ''}"] = w
    return out


def alt_btc_switch(lab: Lab) -> dict:
    """Alt basket (top-50 ex BTC/ETH, equal weight) vs BTC: ratio above its MA → long alts/short BTC, else
    reverse (ls) or flat (lf)."""
    dc = lab.daily_close
    U = lab.universe(52)
    U[list(ALT_EXCL & set(U.columns))] = False
    r = dc.pct_change(fill_method=None)
    alt_r = r.where(U.shift(1, fill_value=False)).mean(1)
    ratio = (1 + alt_r.fillna(0)).cumprod() / (dc["BTCUSDT"] / dc["BTCUSDT"].dropna().iloc[0])
    out = {}
    for n, mode in itertools.product((10, 20, 50, 100), ("ls", "lf")):
        sig = np.sign(ratio - ratio.rolling(n).mean())
        if mode == "lf":
            sig = sig.clip(lower=0)
        nU = U.sum(1).replace(0, np.nan)
        w = U.astype(float).mul(0.5 * sig / nU, axis=0)
        w["BTCUSDT"] = -0.5 * sig
        out[f"ma{n} {mode}"] = w.fillna(0)
    return out


def low_vol(lab: Lab) -> dict:
    dc, U = lab.daily_close, lab.universe(100)
    lr = np.log(dc).diff()
    out = {}
    for L, k in itertools.product((14, 30, 60), (10, 20)):
        sig = -lr.rolling(L).std()
        out[f"L{L} k{k}"] = _every(_xs_ls(sig, U, k), 7)
    return out


MAJORS = ["BTCUSDT", "ETHUSDT", "BNBUSDT", "SOLUSDT", "XRPUSDT", "ADAUSDT", "DOGEUSDT", "LINKUSDT",
          "AVAXUSDT", "LTCUSDT", "DOTUSDT", "BCHUSDT", "TRXUSDT", "XLMUSDT", "ATOMUSDT", "ETCUSDT"]


def pairs_zscore(lab: Lab) -> dict:
    """Dollar-neutral mean reversion of the log price ratio. Pools: 16 fixed majors, or whatever is in the
    top 20 by volume that day (churns into pump coins). Enter |z| > zin, exit |z| < 0.5 or after 20 days;
    0.1 per leg, gross cap 1."""
    dc = lab.daily_close
    out = {}
    for pool, L, zin in itertools.product(("majors", "top20"), (20, 60), (2.0, 2.5)):
        if pool == "majors":
            syms = [s for s in MAJORS if s in dc.columns]
            Uv = dc[syms].notna().to_numpy()
        else:
            U = lab.universe(20)
            syms = [s for s in dc.columns if U[s].any()]
            Uv = U[syms].to_numpy()
        lp = np.log(dc[syms])
        W = np.zeros((len(dc), len(syms)))
        for i, j in itertools.combinations(range(len(syms)), 2):
            sp = lp.iloc[:, i] - lp.iloc[:, j]
            z = ((sp - sp.rolling(L).mean()) / sp.rolling(L).std()).to_numpy()
            both = Uv[:, i] & Uv[:, j]
            if both.sum() < L + 30:
                continue
            pos, age = 0, 0
            for t in range(len(z)):
                if not both[t] or not np.isfinite(z[t]):
                    pos = 0
                elif pos == 0:
                    if z[t] > zin:
                        pos, age = -1, 0
                    elif z[t] < -zin:
                        pos, age = 1, 0
                else:
                    age += 1
                    if abs(z[t]) < 0.5 or age >= 20:
                        pos = 0
                if pos:
                    W[t, i] += 0.1 * pos
                    W[t, j] -= 0.1 * pos
        g = np.abs(W).sum(1, keepdims=True)
        W = W * np.where(g > 1, 1 / np.maximum(g, 1e-9), 1)
        out[f"{pool} L{L} z{zin}"] = pd.DataFrame(W, index=dc.index, columns=syms)
    return out


def btc_hours(lab: Lab) -> dict:
    """Long BTC only in the hours-of-day (UTC) whose trailing-365d mean return has t > tmin; also day-of-week."""
    c = lab.close["BTCUSDT"]
    r = c.pct_change(fill_method=None).fillna(0)
    out = {}
    df = pd.DataFrame({"r": r, "h": r.index.hour, "d": r.index.dayofweek, "day": r.index.floor("D")})
    days = df["day"].unique()
    for key, tmin in itertools.product(("h", "d"), (1.0, 2.0)):
        on = pd.Series(0.0, index=r.index)
        for d0 in days[365:]:
            tr = df[(df["day"] >= d0 - pd.Timedelta(days=365)) & (df["day"] < d0)]
            g = tr.groupby(key)["r"]
            t = g.mean() / g.std() * np.sqrt(g.count())
            good = set(t[t > tmin].index)
            sel = (df["day"] == d0) & df[key].isin(good)
            on[sel.to_numpy()] = 1.0
        # weight held during hour h = decided at the previous row
        out[f"by {'hour' if key == 'h' else 'weekday'} t>{tmin}"] = on.shift(-1).fillna(0).to_frame("BTCUSDT")
    return out


FAMILIES = {
    "xs_momentum": ("Momentum chéo (long mạnh/short yếu, tuần)", xs_momentum),
    "xs_momentum_okx": ("Momentum chéo, chỉ coin có trên OKX", xs_momentum_okx),
    "cash_and_carry_okx": ("Cash & carry, chỉ coin có spot+swap OKX, ≥1 năm tuổi", cash_and_carry_okx),
    "xs_reversal": ("Đảo chiều ngắn hạn chéo (long giảm/short tăng, ngày)", xs_reversal),
    "funding_carry_ls": ("Carry funding chéo (long funding âm/short funding dương)", funding_carry_ls),
    "cash_and_carry": ("Cash & carry (short perp + mua spot, ăn funding)", cash_and_carry),
    "ts_trend": ("Trend theo EMA (BTC, ETH, rổ top 20)", ts_trend),
    "pump_fade": ("Short coin vừa pump 24h", pump_fade),
    "funding_fade": ("Fade funding cực đoan", funding_fade),
    "new_listing_short": ("Short coin mới niêm yết", new_listing_short),
    "alt_btc_switch": ("Đổi alt/BTC theo xu hướng tỉ số", alt_btc_switch),
    "low_vol": ("Low-vol (long ít biến động/short biến động mạnh)", low_vol),
    "pairs_zscore": ("Cặp đôi z-score top 20", pairs_zscore),
    "btc_hours": ("Giữ BTC theo giờ/ngày trong tuần (chọn walk-forward)", btc_hours),
}
