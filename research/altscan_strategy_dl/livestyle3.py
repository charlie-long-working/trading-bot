"""Three ways to pick short D / long Q signals, 12/2021 → 12/2026, same exits and portfolio rules:
  V1 backtest   HOT scored WITHOUT OI (what the 5-year study used), first HOT hour per coin per 6h
  V2 bot now    HOT scored WITH OI (live scoring), D/Q checked every hot hour, own 6h cooldown
  V3 bot fixed  HOT scored WITH OI, D/Q only on the first HOT hour per coin per 6h
"""
import pickle, sys, warnings; warnings.filterwarnings("ignore")
import numpy as np, pandas as pd
sys.path.insert(0, "."); sys.path.insert(0, "research/altscan_strategy_dl")
from altscan.backtest import Costs, ExitRule, simulate_trade
from altscan.config import DATA_DIR
from altscan.cycles import cooldown
from altscan.score import score_frame
from replay import replay

import os; SP = os.environ.get("LAB_DIR", "data/altscan/lab")
H = pd.read_pickle(f"{SP}/cand_hours.pkl"); H = H[H.t >= "2021-11-25"].reset_index(drop=True)
M = pd.read_pickle(f"{SP}/cand_metrics.pkl")
n = len(H)
ls, oi, o4, o24 = (np.full(n, np.nan) for _ in range(4))
cache = {}
for i, (s, t) in enumerate(zip(H.sym, H.t)):
    key = (s, f"{t:%Y-%m-%d}")
    if key not in cache:
        parts = [M.get((s, f"{t - pd.Timedelta(days=1):%Y-%m-%d}")), M.get(key)]
        parts = [p for p in parts if p is not None]
        cache[key] = pd.concat(parts).drop_duplicates("ts").sort_values("ts") if parts else None
        if len(cache) > 3000:
            cache = {key: cache[key]}
    m = cache[key]
    if m is None:
        continue
    ts = m.ts.values; v = m.sum_open_interest_value.to_numpy(float)
    te = (t + pd.Timedelta(hours=1)).to_datetime64()
    j = np.searchsorted(ts, te, side="right") - 1
    if j < 0:
        continue
    ls[i], oi[i] = m.count_long_short_ratio.iloc[j], v[j]
    for arr, hh in ((o4, 4), (o24, 24)):
        k = np.searchsorted(ts, te - np.timedelta64(hh, "h"), side="right") - 1
        if k >= 0 and v[k] > 0 and (ts[j] - ts[k]) >= np.timedelta64(hh * 60 - 10, "m"):
            arr[i] = (v[j] / v[k] - 1) * 100
H["ls"], H["oi"], H["oi_chg_4h"], H["oi_chg_24h"] = ls, oi, o4, o24
S = score_frame(H, tags=False)
H["B_oi"], H["X_oi"] = S["B"], S["X"]
H["hot_bt"] = ((H.B >= 85) & (H.chg_24h < 30)) | (H.X >= 70)
H["hot_live"] = ((H.B_oi >= 85) & (H.chg_24h < 30)) | (H.X_oi >= 70)
P = pd.read_pickle(f"{SP}/panel.pkl")
day = H.t.dt.floor("D") - pd.Timedelta(days=1)
for c in ("usdtd_30d", "btc", "btc_sma50"):
    H[c] = P[c].reindex(day).to_numpy()
H["D"] = ((H.alt7d < 0) | (H.usdtd_30d > 0)) & (H.ls >= 1.5) & (H.oi >= 2e6)
H["Q"] = (H.alt7d > 0) & (H.btc > H.btc_sma50) & (H.ls <= 0.8) & (H.oi >= 2e6)
H.to_pickle(f"{SP}/cand_scored.pkl")
yrs = (H.t.max() - H.t.min()).days / 365
print(f"giờ HOT/năm: backtest {H.hot_bt.sum()/yrs:.0f} · bot thật {H.hot_live.sum()/yrs:.0f} · OI có dữ liệu {np.isfinite(H.oi_chg_4h).mean():.0%}")

def pick(hot, mode):
    out = []
    for s, g in H[H[hot]].sort_values("t").groupby("sym"):
        if mode == "first":
            f = g.iloc[cooldown(pd.DatetimeIndex(g.t), 6)]
            out.append(f[f.D | f.Q])
        else:
            tr = g[g.D | g.Q]
            if len(tr):
                out.append(tr.iloc[cooldown(pd.DatetimeIndex(tr.t), 6)])
    return pd.concat(out)
V = {"V1 backtest (không OI)": pick("hot_bt", "first"), "V2 bot đang chạy": pick("hot_live", "every"),
     "V3 bot sửa (HOT đầu/6h)": pick("hot_live", "first")}
C = Costs(); RD, RQ = ExitRule("D", sl_pct=10, tp_pct=18, max_hold_h=72), ExitRule("Q", sl_pct=10, tp_pct=40, max_hold_h=72)
need = pd.concat(V.values()).drop_duplicates(["sym", "t"])
res = {}
for s, g in need.groupby("sym"):
    d = pickle.loads((DATA_DIR / "hist_vision" / f"{s}.pkl").read_bytes())
    k = d["kl"].sort_values("open_time").drop_duplicates("open_time").set_index("open_time"); ot = k.index.values
    for e in g.itertuples():
        i0 = np.searchsorted(ot, (e.t + pd.Timedelta(hours=1)).to_datetime64())
        bars = k.iloc[i0:i0 + 72]
        if len(bars) < 72:
            continue
        side, rule = (-1, RD) if e.D else (1, RQ)
        r = simulate_trade(float(e.close), 0, bars, d["fu"], rule, C, C.slip_main, side=side)
        res[(s, e.t)] = (bars.index[0], bars.index[0] + pd.Timedelta(hours=r["hold_h"]), side, r["net"])
T = {}
for nm, X in V.items():
    rows = [dict(t0=v[0], t1=v[1], sym=s, side=v[2], net=v[3], res="x") for s, t in zip(X.sym, X.t) if (v := res.get((s, t)))]
    T[nm] = pd.DataFrame(rows).sort_values("t0")
pd.to_pickle(T, f"{SP}/variants.pkl")
for nm, X in T.items():
    for side, lab in ((-1, "short D"), (1, "long Q ")):
        x = X[X.side == side]
        print(f"{nm:26s} {lab}: {len(x)/yrs:5.0f} lệnh/năm · thắng {100*(x.net>0).mean():.0f}% · TB {100*x.net.mean():+.2f}%/lệnh"
              f" · 12 tháng TB {100*x[x.t0>='2025-12-03'].net.mean():+.2f}% ({len(x[x.t0>='2025-12-03'])} lệnh)")
wins = (("2021-01-01", None, "12/2021→12/2026"), ("2025-12-03", None, "12 tháng"), ("2026-06-03", None, "6 tháng"),
        ("2026-09-03", None, "3 tháng"), ("2023-01-01", "2024-01-01", "2023"), ("2022-01-01", "2023-01-01", "2022"),
        ("2024-01-01", "2025-01-01", "2024"), ("2025-01-01", "2026-01-01", "2025"))
for a, b, wn in wins:
    out = []
    for nm, X in T.items():
        x = X[(X.t0 >= pd.Timestamp(a, tz="UTC")) & ((X.t0 < pd.Timestamp(b, tz="UTC")) if b else True)]
        R, eq, mdd, skip = replay(x)
        out.append(f"{len(R)} lệnh ${eq:,.0f} ({eq/2000-1:+.0%}) DD {100*mdd:.0f}% bỏ {skip}")
    print(f"{wn:16s} | " + " | ".join(out))
# rolling 3/6/9-month windows (start every 2 weeks)
for months in (3, 6, 9):
    line = []
    for nm, X in T.items():
        r = []
        for st in pd.date_range("2022-01-01", pd.Timestamp("2026-12-03") - pd.DateOffset(months=months), freq="14D", tz="UTC"):
            x = X[(X.t0 >= st) & (X.t0 < st + pd.DateOffset(months=months))]
            _, eq, _, _ = replay(x)
            r.append(eq / 2000 - 1)
        r = np.array(r)
        line.append(f"TV {100*np.median(r):+.0f}% · dương {100*(r>0).mean():.0f}% · tệ nhất {100*r.min():+.0f}%")
    print(f"cuốn chiếu {months} tháng | " + " | ".join(line))
