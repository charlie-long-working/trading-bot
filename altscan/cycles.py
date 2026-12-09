"""
Multi-cycle study (2021 → now, every USDT-M coin perp incl. long-dead ones) on 1h price/volume/funding:
market regimes, historical analogs of today's state, the anatomy of pumps (what preceded +50%/7d moves)
and pump-catching long strategies backtested per regime, plus a regime-switching portfolio.

    PYTHONPATH=. .venv/bin/python -m altscan.cycles [--rebuild] [--out docs/ALTSCAN_CYCLES.md]

Needs `python -m altscan.history_vision` first. No OI here (no multi-year OI source); the 6-month study
showed the OI terms did not add edge. Point-in-time: tier = top 300 by trailing 24h quote volume at
that hour (≥ $2M); RS ranked among that hour's main tier; closed bars only.
"""

from __future__ import annotations

import argparse
import gc
import pickle
from pathlib import Path
from typing import Dict, List

import numpy as np
import pandas as pd

from altscan.backtest import Costs, ExitRule, bootstrap_ci, simulate_trade
from altscan.calibrate import _md
from altscan.config import CFG, DATA_DIR
from altscan.features import add_btc_context, hourly_features
from altscan.history_vision import VDIR
from altscan.score import ramp, score_frame

FEAT = DATA_DIR / "cycles_feat"
MAT = DATA_DIR / "cycles_matrices.pkl"
F32 = ["close", "chg_4h", "chg_24h", "chg_168h", "chg_720h", "vol_x", "vol24_ratio", "qv24", "dist_hi72",
       "close_pos", "range7d", "ema20_4h", "ema50_4h", "rsi_4h", "atr_4h", "bbw_pct", "bbw_min24", "funding",
       "rs_24h", "rs_72h", "rs_168h", "rs_720h", "btc_chg_4h", "fwd_max168", "fwd_min168"]
BOOL = ["brk72", "brk168", "brk90d"]
COSTS = Costs()
EXITS = {
    "TP20/SL10 72h": ExitRule("TP20/SL10 72h", sl_pct=10, tp_pct=20, max_hold_h=72),
    "Trail 15/10 7d": ExitRule("Trail +15%/10% SL10 7d", sl_pct=10, trail_act=15, trail_pct=10, max_hold_h=168),
    "TP50/SL15 7d": ExitRule("TP50/SL15 7d", sl_pct=15, tp_pct=50, max_hold_h=168),
}
FADE = ExitRule("TP10/SL5 24h", sl_pct=5, tp_pct=10, max_hold_h=24)
ROT = ExitRule("Giữ 7 ngày, SL20", sl_pct=20, max_hold_h=168)


def _load(sym: str) -> dict:
    return pickle.loads((VDIR / f"{sym}.pkl").read_bytes())


# --------------------------------------------------------------------------- pass 1: per-symbol features

def pass1(end: pd.Timestamp) -> Dict[str, pd.DataFrame]:
    FEAT.mkdir(parents=True, exist_ok=True)
    btc = _load("BTCUSDT")["kl"]
    bf = hourly_features(btc, now=end)
    bc = btc.set_index("open_time")["close"]
    bf["chg_720h"] = (bc / bc.shift(720) - 1) * 100
    series = {k: {} for k in ("qv24", "rs_24h", "rs_72h", "rs_168h", "rs_720h", "chg_168h", "chg_720h", "above50")}
    for f in sorted(VDIR.glob("*USDT.pkl")):
        sym = f.stem
        if sym == "BTCUSDT":
            continue
        d = pickle.loads(f.read_bytes())
        kl = d["kl"]
        if len(kl) < 900 or kl["quote_volume"].sum() == 0:
            continue
        x = add_btc_context(hourly_features(kl, None, d["fu"], now=end), bf)
        k = kl.sort_values("open_time").drop_duplicates("open_time").set_index("open_time")
        c, hi, lo = k["close"], k["high"], k["low"]
        x["chg_720h"] = (c / c.shift(720) - 1) * 100
        x["rs_720h"] = x["chg_720h"] - bf["chg_720h"].reindex(x.index)
        x["brk90d"] = c > hi.shift(1).rolling(2160, min_periods=1500).max()
        x["bbw_min24"] = x["bbw_pct"].rolling(24, min_periods=1).min()
        # forward 7-day extremes from this close (labels for pump anatomy only, never used as features)
        x["fwd_max168"] = (hi[::-1].rolling(168, min_periods=168).max()[::-1].shift(-1) / c - 1) * 100
        x["fwd_min168"] = (lo[::-1].rolling(168, min_periods=168).min()[::-1].shift(-1) / c - 1) * 100
        x = x[x["closed"]]
        out = x[[col for col in F32 if col in x]].astype("float32")
        for b in BOOL:
            out[b] = x[b].fillna(False).astype(bool)
        out.to_pickle(FEAT / f"{sym}.pkl")
        for key in ("qv24", "rs_24h", "rs_72h", "rs_168h", "rs_720h", "chg_168h", "chg_720h"):
            series[key][sym] = out[key]
        series["above50"][sym] = (out["close"] > out["ema50_4h"]).astype("float32")
        del d, kl, x, out
    mats = {k: pd.DataFrame(v).sort_index() for k, v in series.items()}
    return mats, bf


# --------------------------------------------------------------------------- pass 2: cross-section + regimes

def _rank_vs_main(m: pd.DataFrame, main: pd.DataFrame) -> pd.DataFrame:
    """Percentile per row: main coins among main; others placed on the main distribution."""
    arr, mk = m.to_numpy(np.float32), main.to_numpy(bool)
    res = np.full(arr.shape, np.nan, np.float32)
    for i in range(arr.shape[0]):
        ref = arr[i][mk[i] & ~np.isnan(arr[i])]
        if len(ref) < 10:
            continue
        ref = np.sort(ref)
        ok = ~np.isnan(arr[i])
        res[i, ok] = np.searchsorted(ref, arr[i, ok], side="right") / len(ref)
    return pd.DataFrame(res, index=m.index, columns=m.columns)


def pass2(mats: Dict[str, pd.DataFrame], bf: pd.DataFrame) -> dict:
    qv = mats["qv24"]
    rank = qv.rank(axis=1, ascending=False, method="first")
    main = (rank <= CFG.top_n) & (qv >= CFG.min_quote_vol)
    w = {"rs_24h": 0.3, "rs_72h": 0.3, "rs_168h": 0.4}
    rs_rank = sum(_rank_vs_main(mats[k], main).fillna(0) * v for k, v in w.items())
    rs30 = _rank_vs_main(mats["rs_720h"], main)
    mm = main.astype(bool)
    reg = pd.DataFrame(index=qv.index)
    reg["n_main"] = mm.sum(axis=1)
    reg["alt7d"] = mats["chg_168h"].where(mm).median(axis=1)
    reg["alt30d"] = mats["chg_720h"].where(mm).median(axis=1)
    reg["breadth"] = mats["above50"].where(mm).mean(axis=1)
    reg["asi30"] = (mats["rs_720h"] > 0).where(mm).mean(axis=1)          # share of alts beating BTC over 30d
    d1 = bf["close"].resample("1D").last().dropna()
    e50, e200 = d1.ewm(span=50, adjust=False).mean(), d1.ewm(span=200, adjust=False).mean()
    btc = pd.DataFrame({"btc": d1, "btc_e50": e50, "btc_e200": e200}).shift(1)   # yesterday's closed daily bar
    btc = btc.reindex(reg.index, method="ffill")
    reg = reg.join(btc)
    reg["btc_up"] = (reg["btc"] > reg["btc_e50"]) & (reg["btc_e50"] > reg["btc_e200"])
    reg["btc_bear"] = reg["btc"] < reg["btc_e200"]
    reg["regime"] = np.select(
        [reg["btc_up"] & (reg["alt30d"] > 0) & (reg["breadth"] > 0.55),
         reg["btc_bear"] & (reg["alt30d"] < 0)],
        ["Alt tăng", "Gấu"], default="Đi ngang / chuyển tiếp")
    reg["like_now"] = (reg["alt7d"] <= -10) & (reg["breadth"] <= 0.25) & (reg["btc"] < reg["btc_e50"])
    return {"main": main, "rs_rank": rs_rank.astype("float32"), "rs30": rs30, "reg": reg,
            "alt_index": mats["chg_168h"].where(mm).median(axis=1)}


# --------------------------------------------------------------------------- pass 3: events per symbol

def strategy_masks(x: pd.DataFrame) -> Dict[str, tuple]:
    """x: one symbol's main-tier rows with scores + regime columns. name → (mask, side)."""
    bull = x["regime"] == "Alt tăng"
    weak = x["alt7d"] < 0
    hot = ((x["B"] >= 85) & (x["chg_24h"] < 30)) | (x["X"] >= 70)
    brk = x["brk168"] & (x["vol_x"] >= 3) & (x["chg_24h"] < 30)
    squeeze = (x["bbw_min24"] <= 0.10) & x["brk72"] & (x["vol_x"] >= 2) & (x["chg_24h"] < 20)
    base90 = x["brk90d"] & (x["vol_x"] >= 2) & (x["chg_24h"] < 30)
    pullback = (x["rs_rank"] >= 0.8) & (x["ema20_4h"] > x["ema50_4h"]) & (x["close"] <= x["ema20_4h"] * 1.01) \
        & (x["close"] >= x["ema50_4h"]) & x["rsi_4h"].between(40, 55)
    early = (x["A"] >= 60) & (x["rs_rank"] >= 0.6)
    return {
        "HOT long (không OI)": (hot, 1),
        "HOT long chỉ khi alt tăng": (hot & bull, 1),
        "Breakout đỉnh 7d + vol×3": (brk, 1),
        "Breakout đỉnh 7d + vol×3 chỉ khi alt tăng": (brk & bull, 1),
        "Nén biến động rồi phá đỉnh 72h": (squeeze, 1),
        "Nén biến động rồi phá đỉnh, alt tăng": (squeeze & bull, 1),
        "Phá đỉnh 90 ngày + vol×2": (base90, 1),
        "Phá đỉnh 90 ngày, alt tăng": (base90 & bull, 1),
        "Pullback về EMA20 trong xu hướng (RS top 20%)": (pullback, 1),
        "Pullback, alt tăng": (pullback & bull, 1),
        "Gom hàng sớm (A≥60, RS≥0.6)": (early, 1),
        "R: short HOT khi alt 7d < 0": (hot & weak, -1),
    }


def cooldown(times: pd.DatetimeIndex, hours: float) -> List[int]:
    keep, last = [], None
    for i, t in enumerate(times):
        if last is None or (t - last) >= pd.Timedelta(hours=hours):
            keep.append(i)
            last = t
    return keep


def trades_for(sym: str, ev: pd.DataFrame, kl: pd.DataFrame, fu: pd.DataFrame, rules: Dict[str, ExitRule]) -> List[dict]:
    k = kl.sort_values("open_time").drop_duplicates("open_time").set_index("open_time")
    ot = k.index.values
    rows = []
    for _, e in ev.iterrows():
        t0 = e["open_time"] + pd.Timedelta(hours=1)
        i0 = np.searchsorted(ot, t0.to_datetime64())
        for rname, rule in rules.items():
            if e["side"] < 0 and rname != FADE.name or (e["side"] > 0 and rname == FADE.name):
                continue
            after = k.iloc[i0: i0 + rule.max_hold_h]
            if len(after) < rule.max_hold_h:
                continue
            r = simulate_trade(float(e["close"]), float(e["atr_4h"] or 0), after, fu, rule, COSTS, COSTS.slip_main,
                               side=int(e["side"]))
            rows.append({"symbol": sym, "strategy": e["strategy"], "rule": rname, "entry_time": after.index[0],
                         "regime": e["regime"], "like_now": bool(e["like_now"]), "net": r["net"],
                         "hold_h": r["hold_h"], "side": int(e["side"])})
    return rows


def pass3(P: dict) -> pd.DataFrame:
    reg = P["reg"]
    rules = {**EXITS, FADE.name: FADE}
    all_trades, pump_rows = [], []
    for f in sorted(FEAT.glob("*USDT.pkl")):
        sym = f.stem
        x = pd.read_pickle(f)
        if sym not in P["main"].columns:
            continue
        mm = P["main"][sym].reindex(x.index).fillna(False).astype(bool)
        x = x[mm.to_numpy()]
        if len(x) < 200:
            continue
        x = x.join(reg[["alt7d", "alt30d", "breadth", "regime", "like_now"]])
        x["rs_rank"] = P["rs_rank"][sym].reindex(x.index)
        x["oi_chg_1h"] = x["oi_chg_4h"] = x["oi_chg_24h"] = np.nan
        x = score_frame(x, tags=False)
        # pump anatomy sample: every 6th hour to keep it light
        pump_rows.append(x.iloc[::6][["fwd_max168", "fwd_min168", "vol_x", "vol24_ratio", "bbw_pct", "bbw_min24",
                                      "range7d", "rs_rank", "funding", "rsi_4h", "chg_24h", "chg_168h", "dist_hi72",
                                      "A", "B", "C", "X", "regime", "alt7d"]].assign(symbol=sym))
        evs = []
        for name, (mask, side) in strategy_masks(x).items():
            m = x[mask.fillna(False).to_numpy()]
            if m.empty:
                continue
            m = m.iloc[cooldown(m.index, CFG.cooldown_h)]
            evs.append(pd.DataFrame({"open_time": m.index, "close": m["close"].to_numpy(), "atr_4h": m["atr_4h"].to_numpy(),
                                     "regime": m["regime"].to_numpy(), "like_now": m["like_now"].to_numpy(),
                                     "strategy": name, "side": side}))
        if not evs:
            continue
        d = _load(sym)
        all_trades += trades_for(sym, pd.concat(evs, ignore_index=True), d["kl"], d["fu"], rules)
        del d, x
        gc.collect()
    trades = pd.DataFrame(all_trades)
    pumps = pd.concat(pump_rows)
    return trades, pumps


def rotation_trades(P: dict) -> pd.DataFrame:
    """Weekly cross-sectional momentum: every Monday 00:00 UTC buy the 10 main coins with the best 30d RS
    vs BTC (trend up: EMA20>EMA50 4h), hold 7 days with a 20% stop."""
    rs30, main = P["rs30"], P["main"]
    mondays = [t for t in rs30.index if t.dayofweek == 0 and t.hour == 0]
    picks = []
    for t in mondays:
        row = rs30.loc[t].where(main.loc[t])
        top = row.dropna().sort_values(ascending=False).head(10)
        for sym in top.index:
            picks.append((sym, t))
    rows = []
    by_sym: Dict[str, List[pd.Timestamp]] = {}
    for sym, t in picks:
        by_sym.setdefault(sym, []).append(t)
    reg = P["reg"]
    for sym, times in by_sym.items():
        d = _load(sym)
        k = d["kl"].sort_values("open_time").drop_duplicates("open_time").set_index("open_time")
        ot = k.index.values
        for t in times:
            i0 = np.searchsorted(ot, (t + pd.Timedelta(hours=1)).to_datetime64())
            after = k.iloc[i0: i0 + ROT.max_hold_h]
            if len(after) < ROT.max_hold_h or i0 == 0:
                continue
            r = simulate_trade(float(k["close"].iloc[i0 - 1]), 0, after, d["fu"], ROT, COSTS, COSTS.slip_main)
            rg = reg.loc[t] if t in reg.index else None
            rows.append({"symbol": sym, "strategy": "Xoay vòng momentum 30d (top 10, tuần)", "rule": ROT.name,
                         "entry_time": after.index[0], "regime": rg["regime"] if rg is not None else "?",
                         "like_now": bool(rg["like_now"]) if rg is not None else False, "net": r["net"],
                         "hold_h": r["hold_h"], "side": 1})
    return pd.DataFrame(rows)


# --------------------------------------------------------------------------- report helpers

def stats(t: pd.DataFrame) -> dict:
    if t.empty:
        return {"n": 0}
    w, l = t.loc[t["net"] > 0, "net"], t.loc[t["net"] <= 0, "net"]
    pf = w.sum() / -l.sum() if l.sum() < 0 else np.inf
    return {"n": len(t), "win%": round(len(w) / len(t) * 100, 1), "TB/lệnh%": round(t["net"].mean() * 100, 2),
            "PF": round(pf, 2) if np.isfinite(pf) else "∞"}


def episodes(mask: pd.Series, min_gap_days: int = 10) -> List[tuple]:
    t = mask[mask].index
    if len(t) == 0:
        return []
    out, start, prev = [], t[0], t[0]
    for x in t[1:]:
        if x - prev > pd.Timedelta(days=min_gap_days):
            out.append((start, prev))
            start = x
        prev = x
    out.append((start, prev))
    return out


def plot_regimes(reg: pd.DataFrame, path: Path) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    r = reg.resample("1D").last().dropna(subset=["btc"])
    fig, (a1, a2) = plt.subplots(2, 1, figsize=(10, 5.6), dpi=120, sharex=True, gridspec_kw={"height_ratios": [2, 1]})
    a1.plot(r.index, r["btc"], color="#333", linewidth=1.2, label="BTC")
    a1.set_yscale("log")
    colors = {"Alt tăng": "#2ca02c", "Gấu": "#d62728", "Đi ngang / chuyển tiếp": "#bbbbbb"}
    for name, col in colors.items():
        m = (r["regime"] == name).to_numpy()
        a1.fill_between(r.index, r["btc"].min(), r["btc"].max(), where=m, color=col, alpha=0.18, label=name, step="mid")
    a1.legend(fontsize=7, frameon=False, ncol=4, loc="upper left")
    a1.set_title("Giai đoạn thị trường 2021→nay (nền màu) và BTC")
    a2.plot(r.index, r["breadth"] * 100, color="#1f77b4", linewidth=1, label="% alt trên EMA50 4h")
    a2.plot(r.index, r["asi30"] * 100, color="#ff7f0e", linewidth=1, label="% alt thắng BTC 30d")
    a2.axhline(25, color="#d62728", linewidth=0.7, linestyle="--")
    a2.legend(fontsize=7, frameon=False, loc="upper left")
    a2.set_ylim(0, 100)
    for a in (a1, a2):
        a.grid(alpha=0.2)
    fig.tight_layout()
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path)
    plt.close(fig)


def plot_equity(curves: Dict[str, pd.Series], path: Path, title: str) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(figsize=(10, 4.2), dpi=120)
    for name, s in curves.items():
        ax.plot(s.index, s.values, label=name, linewidth=1.3)
    ax.set_yscale("log")
    ax.set_title(title)
    ax.legend(fontsize=7, frameon=False)
    ax.grid(alpha=0.2)
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)


def portfolio_by_week(t: pd.DataFrame, risk_frac: float = 0.05, max_per_week: int = 20) -> pd.Series:
    """Simple compounding curve: each trade gets `risk_frac` of equity as notional (no overlap model),
    weekly batches capped at `max_per_week` trades. Good enough to compare strategies over years."""
    eq, out = 1.0, {}
    for wk, g in t.sort_values("entry_time").groupby(t["entry_time"].dt.to_period("W")):
        g = g.head(max_per_week)
        eq *= 1 + risk_frac * g["net"].sum()
        out[wk.start_time.tz_localize("UTC")] = eq
    return pd.Series(out)


def robustness_section(T: pd.DataFrame) -> List[str]:
    """Bootstrap CI per strategy × subset, then a per-year check of every subset whose CI is above 0."""
    rows = []
    subsets = (("tất cả", lambda g: g), ("giống hiện tại", lambda g: g[g["like_now"]]),
               ("Gấu", lambda g: g[g["regime"] == "Gấu"]), ("Alt tăng", lambda g: g[g["regime"] == "Alt tăng"]))
    for (s, r), g in T.groupby(["strategy", "rule"]):
        for lab, f in subsets:
            sub = f(g)
            if len(sub) < 40:
                continue
            lo, hi = bootstrap_ci(sub["net"].to_numpy(), n=2000)
            yrs = sub.groupby(sub["entry_time"].dt.year)["net"].agg(["count", "mean"])
            yrs = yrs[yrs["count"] >= 10]
            rows.append({"chiến lược": s, "thoát": r, "tập": lab, "n": len(sub),
                         "TB%": round(sub["net"].mean() * 100, 2), "CI90%": f"{lo * 100:+.2f} → {hi * 100:+.2f}",
                         "_lo": lo, "năm dương (≥10 lệnh)": f"{int((yrs['mean'] > 0).sum())}/{len(yrs)}",
                         "năm lớn nhất chiếm": f"{yrs['count'].max() / len(sub) * 100:.0f}%" if len(yrs) else "—"})
    d = pd.DataFrame(rows)
    sig = d[d["_lo"] > 0].sort_values("_lo", ascending=False).drop(columns="_lo")
    now = d[d["tập"] == "giống hiện tại"].sort_values("TB%", ascending=False).head(10).drop(columns="_lo")
    n_tests = len(d)
    return ["## 6. Độ tin cậy và kiểm tra theo năm", "",
            f"Đã kiểm {n_tests} tổ hợp (chiến lược × thoát × tập). Với CI90, chỉ do may cũng có khoảng "
            f"{n_tests * 0.05:.0f} tổ hợp có cận dưới > 0 — nên chỉ tin khi kết quả đúng ở **nhiều năm** và không dồn vào một năm.", "",
            "Các tổ hợp có cận dưới CI90 > 0:", "", _md(sig) if len(sig) else "Không có.", "",
            "Trong những đợt giống hiện tại (top 10 theo TB):", "", _md(now), ""]


# --------------------------------------------------------------------------- main

def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--rebuild", action="store_true")
    ap.add_argument("--out", default="docs/ALTSCAN_CYCLES.md")
    a = ap.parse_args(argv)
    end = pd.Timestamp.now(tz="UTC").floor("h")
    cache = DATA_DIR / "cycles_result.pkl"
    if cache.exists() and not a.rebuild:
        R = pd.read_pickle(cache)
    else:
        mats, bf = pass1(end)
        P = pass2(mats, bf)
        del mats
        gc.collect()
        trades, pumps = pass3(P)
        rot = rotation_trades(P)
        R = {"reg": P["reg"], "trades": pd.concat([trades, rot], ignore_index=True), "pumps": pumps,
             "alt_index": P["alt_index"]}
        pd.to_pickle(R, cache)
    reg, T, pumps = R["reg"], R["trades"], R["pumps"]
    img = Path("docs/img")
    plot_regimes(reg, img / "altscan_cycles_regimes.png")
    span = f"{reg.index.min():%Y-%m-%d} → {reg.index.max():%Y-%m-%d}"
    out = ["# Altscan — nghiên cứu nhiều chu kỳ (2021 → nay)", "",
           f"Mọi hợp đồng perp USDT của coin từng giao dịch trên Binance ({span}), kể cả coin đã chết; nến 1h, volume, "
           "funding thật. Nhóm chính theo thời điểm (top 300 volume 24h, ≥ $2M). Không có OI nhiều năm (nghiên cứu 6 "
           "tháng cho thấy OI không thêm lợi thế). Chi phí: phí 0.05%/chiều, trượt 0.05%/chiều, funding. "
           "Tạo bởi `python -m altscan.cycles`.", "",
           "![Giai đoạn thị trường](img/altscan_cycles_regimes.png)", ""]

    # 1. regimes by quarter
    q = reg.groupby(reg.index.to_period("Q")).agg(
        alt30d=("alt30d", "mean"), breadth=("breadth", "mean"), asi30=("asi30", "mean"),
        alt_tang=("regime", lambda s: (s == "Alt tăng").mean()), gau=("regime", lambda s: (s == "Gấu").mean()),
        n_main=("n_main", "mean")).astype(float).round(2)
    q.index = q.index.astype(str)
    q.index.name = "quý"
    out += ["## 1. Giai đoạn thị trường theo quý", "",
            "alt30d = trung vị % 30 ngày của nhóm chính · breadth = tỉ lệ trên EMA50 4h · asi30 = tỉ lệ alt thắng BTC 30 ngày · "
            "alt_tang / gau = tỉ lệ thời gian ở giai đoạn 'Alt tăng' (BTC trên EMA50>EMA200 ngày, alt30d > 0, breadth > 55%) / "
            "'Gấu' (BTC dưới EMA200 ngày, alt30d < 0).", "", _md(q.reset_index()), ""]

    # 2. analogs of today
    now_row = reg.dropna(subset=["alt7d"]).iloc[-1]
    eps = episodes(reg["like_now"].fillna(False))
    ai = R["alt_index"]
    alt_px = (1 + reg["alt7d"].fillna(0) / 100)  # not used for returns; forward alt returns computed from alt30d shifts
    rows = []
    for s, e in eps:
        if s > reg.index.max() - pd.Timedelta(days=7):
            continue
        r0 = reg.loc[s]

        def fwd(days):
            t = s + pd.Timedelta(days=days)
            return round(float(reg["alt7d"].get(t, np.nan)), 1) if days == 7 else \
                round(float(reg["alt30d"].get(t, np.nan)), 1) if days == 30 else np.nan
        btc_f = lambda days: round(float((reg["btc"].asof(s + pd.Timedelta(days=days)) / r0["btc"] - 1) * 100), 1) \
            if s + pd.Timedelta(days=days) <= reg.index.max() else None
        rows.append({"bắt đầu": f"{s:%Y-%m-%d}", "kéo dài ngày": (e - s).days + 1,
                     "alt 7d lúc đó%": round(float(r0["alt7d"]), 1), "breadth": round(float(r0["breadth"]), 2),
                     "alt 7 ngày sau%": fwd(7), "alt 30 ngày sau%": fwd(30),
                     "BTC +30d%": btc_f(30), "BTC +90d%": btc_f(90)})
    an = pd.DataFrame(rows)
    out += ["## 2. Những lần thị trường giống hiện tại", "",
            f"Hiện tại ({reg.dropna(subset=['alt7d']).index[-1]:%Y-%m-%d %H:%M} UTC): alt 7d {now_row['alt7d']:.1f}%, "
            f"breadth {now_row['breadth'] * 100:.0f}%, alt 30d {now_row['alt30d']:.1f}%, BTC {'dưới' if now_row['btc'] < now_row['btc_e50'] else 'trên'} "
            f"EMA50 ngày, {'dưới' if now_row['btc'] < now_row['btc_e200'] else 'trên'} EMA200 ngày → giai đoạn **{now_row['regime']}**.", "",
            "Tiêu chí giống: alt 7d ≤ −10%, breadth ≤ 25%, BTC dưới EMA50 ngày. Mỗi đợt cách nhau ≥ 10 ngày. "
            "'alt 7/30 ngày sau' = trung vị % thay đổi 7/30 ngày của nhóm chính tính tại mốc +7/+30 ngày.", "",
            _md(an) if len(an) else "Không có đợt nào.", ""]
    if len(an):
        out += [f"Trung vị các đợt: alt 7 ngày sau {an['alt 7 ngày sau%'].median():+.1f}%, alt 30 ngày sau "
                f"{an['alt 30 ngày sau%'].median():+.1f}%, BTC +30d {pd.to_numeric(an['BTC +30d%'], errors='coerce').median():+.1f}%, "
                f"BTC +90d {pd.to_numeric(an['BTC +90d%'], errors='coerce').median():+.1f}%.", ""]

    # 3. pump anatomy
    pm = pumps.dropna(subset=["fwd_max168"])
    pm = pm.assign(pump=(pm["fwd_max168"] >= 50))
    base = pm["pump"].mean()
    lift_rows = []
    for col, lab, bins in (("vol_x", "volume 1h × TB 24h", [0, 1, 2, 3, 5, 1e9]),
                           ("vol24_ratio", "volume 24h × TB 7 ngày", [0, 1, 1.5, 2, 3, 1e9]),
                           ("bbw_min24", "độ nén BB 4h (percentile thấp nhất 24h)", [0, 0.1, 0.25, 0.5, 1.01]),
                           ("range7d", "biên độ 7 ngày %", [0, 15, 30, 60, 1e9]),
                           ("rs_rank", "hạng RS vs BTC", [0, 0.5, 0.8, 0.95, 1.01]),
                           ("funding", "funding", [-1, -0.0005, 0, 0.0001, 0.0005, 1]),
                           ("chg_24h", "giá 24h %", [-100, -5, 5, 15, 30, 1e9]),
                           ("dist_hi72", "cách đỉnh 72h %", [-100, -15, -5, 0, 1e9]),
                           ("X", "điểm X", [0, 30, 50, 70, 101])):
        cut = pd.cut(pm[col], bins, right=False)
        g = pm.groupby(cut, observed=True)["pump"]
        for k, v in g:
            lift_rows.append({"chỉ số": lab, "khoảng": str(k), "n": len(v), "tỉ lệ pump%": round(v.mean() * 100, 2),
                              "lift": round(v.mean() / base, 2) if base else None})
    out += ["## 3. Giải phẫu cú pump (tăng ≥ +50% trong 7 ngày kế tiếp)", "",
            f"Mẫu 1/6 số coin-giờ nhóm chính; tỉ lệ nền: **{base * 100:.2f}%** coin-giờ có pump ≥50% trong 7 ngày. "
            "lift = tỉ lệ pump của nhóm / tỉ lệ nền (lift 2 = gấp đôi bình thường).", "", _md(pd.DataFrame(lift_rows)), "",
            "Lưu ý: lift cao chưa phải lợi nhuận — cùng nhóm đó có thể cũng hay sập (xem fwd_min). Phần 4 mới là kiểm tra bằng lệnh.", ""]
    by_reg_pump = pm.groupby("regime")["pump"].mean().mul(100).round(2).to_dict()
    out += [f"Tỉ lệ pump theo giai đoạn: {by_reg_pump}.", ""]

    # 4. strategies by regime
    rows = []
    for (s, r), g in T.groupby(["strategy", "rule"]):
        row = {"chiến lược": s, "thoát": r, **stats(g)}
        for rg in ("Alt tăng", "Đi ngang / chuyển tiếp", "Gấu"):
            gg = g[g["regime"] == rg]
            row[f"TB% {rg}"] = round(gg["net"].mean() * 100, 2) if len(gg) >= 30 else None
        ln = g[g["like_now"]]
        row["TB% lúc giống hiện tại"] = round(ln["net"].mean() * 100, 2) if len(ln) >= 30 else None
        yrs = g.groupby(g["entry_time"].dt.year)["net"].mean()
        row["năm dương"] = f"{int((yrs > 0).sum())}/{len(yrs)}"
        rows.append(row)
    st = pd.DataFrame(rows).sort_values("TB/lệnh%", ascending=False)
    out += ["## 4. Chiến lược mua coin sắp bay — theo giai đoạn (sau phí, trượt, funding)", "",
            "TB% theo giai đoạn chỉ hiện khi ≥ 30 lệnh. 'năm dương' = số năm có TB/lệnh > 0.", "", _md(st), ""]

    # by year for the most relevant strategies
    focus = st[st["n"] >= 200].head(6)
    yr_rows = []
    for _, f in focus.iterrows():
        g = T[(T["strategy"] == f["chiến lược"]) & (T["rule"] == f["thoát"])]
        yrs = g.groupby(g["entry_time"].dt.year)["net"].agg(["count", "mean"])
        yr_rows.append({"chiến lược": f"{f['chiến lược']} · {f['thoát']}",
                        **{str(y): f"{m * 100:+.2f}% ({int(c)})" for y, (c, m) in yrs.iterrows()}})
    out += ["Theo năm (TB/lệnh, số lệnh) — 6 dòng tốt nhất có ≥ 200 lệnh:", "", _md(pd.DataFrame(yr_rows)), ""]

    # 5. regime-switching portfolio vs single strategies
    curves = {}
    longs = st[~st["chiến lược"].str.startswith("R:")]
    best_bull = longs[longs["TB% Alt tăng"].notna()].sort_values("TB% Alt tăng", ascending=False).head(1)
    if len(best_bull):
        b = best_bull.iloc[0]
        g_bull = T[(T["strategy"] == b["chiến lược"]) & (T["rule"] == b["thoát"]) & (T["regime"] == "Alt tăng")]
        g_fade = T[(T["strategy"] == "R: short HOT khi alt 7d < 0") & (T["regime"] != "Alt tăng")]
        combo = pd.concat([g_bull, g_fade])
        curves[f"Theo giai đoạn: {b['chiến lược']} ({b['thoát']}) khi alt tăng + R khi không"] = portfolio_by_week(combo)
        curves[f"Chỉ {b['chiến lược']} (khi alt tăng)"] = portfolio_by_week(g_bull)
    g_hot = T[(T["strategy"] == "HOT long (không OI)") & (T["rule"] == "TP20/SL10 72h")]
    curves["HOT long luôn bật (TP20/SL10)"] = portfolio_by_week(g_hot)
    g_rot = T[T["strategy"].str.startswith("Xoay vòng")]
    curves["Xoay vòng momentum 30d"] = portfolio_by_week(g_rot)
    plot_equity(curves, img / "altscan_cycles_equity.png",
                "Đường vốn minh hoạ (mỗi lệnh 5% vốn danh nghĩa, ≤20 lệnh/tuần, lãi kép)")
    fin = [{"danh mục": k, "cuối kỳ ×": round(float(v.iloc[-1]), 2), "đáy sâu nhất %": round(float((v / v.cummax() - 1).min() * 100), 1)}
           for k, v in curves.items() if len(v)]
    out += ["## 5. Danh mục đổi chiến lược theo giai đoạn", "", _md(pd.DataFrame(fin)), "",
            "![Đường vốn nhiều chu kỳ](img/altscan_cycles_equity.png)", "",
            "Mô hình danh mục đơn giản (không mô phỏng chồng vị thế/đòn bẩy) — chỉ để so sánh tương đối giữa các cách chơi.", ""]
    out += robustness_section(T)
    Path(a.out).write_text("\n".join(out), encoding="utf-8")
    print("\n".join(out))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
