"""Walk-forward check of smart-money filters + entry-timing variants for short D (backtest-faithful events)."""
import pickle, sys, warnings; warnings.filterwarnings("ignore")
import numpy as np, pandas as pd
sys.path.insert(0, "."); sys.path.insert(0, "research/altscan_strategy_dl")
from altscan.backtest import Costs, ExitRule, simulate_trade
from altscan.config import DATA_DIR
from replay import replay
import os; SP = os.environ.get("LAB_DIR", "data/altscan/lab")
F = pd.read_pickle(f"{SP}/smart_feat.pkl")
D, Q = F[F.side < 0].copy(), F[F.side > 0].copy()
h1 = D[D.h1]
cut = {"top_acc": h1.top_acc.quantile(0.25), "top_pos_chg4h": h1.top_pos_chg4h.quantile(0.75),
       "taker_1h": h1.taker_1h.quantile(0.75)}
print("ngưỡng chọn trên 2021-11→2024-05:", {k: round(v, 3) for k, v in cut.items()})
FILT = {
    "không lọc": pd.Series(True, index=D.index),
    "top trader TK > ngưỡng": D.top_acc > cut["top_acc"],
    "top trader vị thế giảm 4h": D.top_pos_chg4h < cut["top_pos_chg4h"],
    "taker mua 1h không quá mạnh": D.taker_1h <= cut["taker_1h"],
    "TK + taker": (D.top_acc > cut["top_acc"]) & (D.taker_1h <= cut["taker_1h"]),
    "cả 3": (D.top_acc > cut["top_acc"]) & (D.top_pos_chg4h < cut["top_pos_chg4h"]) & (D.taker_1h <= cut["taker_1h"]),
}
print(f"\n{'lọc short D':30s} | 21-24 (chọn ngưỡng)       | 24-26 (kiểm tra ngoài mẫu)  | 12 tháng")
for nm, m in FILT.items():
    out = []
    for sel in (D.h1, ~D.h1, D.t0 >= pd.Timestamp("2025-12-03", tz="UTC")):
        x = D[m.fillna(True) & sel]
        out.append(f"{len(x):4d} lệnh TB {100*x.net.mean():+.2f}% thắng {100*(x.net>0).mean():.0f}%")
    print(f"{nm:30s} | " + " | ".join(out))
print("\nDanh mục ($2,000, 25%, max 6, dừng ngày 10%) — short D lọc + long Q giữ nguyên:")
for nm, m in FILT.items():
    T = pd.concat([D[m.fillna(True)], Q]).sort_values("t0")
    row = []
    for a, b in (("2021-01-01", "2024-06-01"), ("2024-06-01", None), ("2025-12-03", None)):
        x = T[(T.t0 >= pd.Timestamp(a, tz="UTC")) & ((T.t0 < pd.Timestamp(b, tz="UTC")) if b else True)]
        R, eq, mdd, _ = replay(x)
        row.append(f"${eq:,.0f} DD {100*mdd:.0f}%")
    print(f"{nm:30s} | 21-24 {row[0]} | 24-26 {row[1]} | 12 tháng {row[2]}")

# ---------------------------------------------------------------- entry timing for short D
C = Costs(); RD = ExitRule("D", sl_pct=10, tp_pct=18, max_hold_h=72)
rows = []
for s, g in D.groupby("sym"):
    d = pickle.loads((DATA_DIR / "hist_vision" / f"{s}.pkl").read_bytes())
    k = d["kl"].sort_values("open_time").drop_duplicates("open_time").set_index("open_time"); ot = k.index.values
    for e in g.itertuples():
        i0 = np.searchsorted(ot, e.t0.to_datetime64())
        if i0 < 1 or i0 + 80 > len(k):
            continue
        px0 = float(k.close.iloc[i0 - 1])
        r = {"idx": e.Index}
        for lag in (1, 2):                                        # enter 1h / 2h later at that bar's close
            res = simulate_trade(float(k.close.iloc[i0 + lag - 1]), 0, k.iloc[i0 + lag:i0 + lag + 72], d["fu"], RD, C, C.slip_main, side=-1)
            r[f"lag{lag}"] = res["net"]
        for up in (2, 4):                                         # limit sell +up% above signal, valid 6h, else no trade
            lim = px0 * (1 + up / 100)
            hit = np.flatnonzero(k.high.iloc[i0:i0 + 6].to_numpy() >= lim)
            if len(hit):
                j = i0 + hit[0]
                res = simulate_trade(lim, 0, k.iloc[j + 1:j + 73], d["fu"], RD, C, 0.0, side=-1)
                r[f"lim{up}"] = res["net"]
            else:
                r[f"lim{up}"] = np.nan
        red = np.flatnonzero((k.close.iloc[i0:i0 + 6] < k.open.iloc[i0:i0 + 6]).to_numpy())   # first red 1h bar
        if len(red):
            j = i0 + red[0]
            r["red"] = simulate_trade(float(k.close.iloc[j]), 0, k.iloc[j + 1:j + 73], d["fu"], RD, C, C.slip_main, side=-1)["net"]
        else:
            r["red"] = np.nan
        rows.append(r)
E = pd.DataFrame(rows).set_index("idx").join(D[["net", "h1", "t0"]])
print("\nĐiểm vào short D (TB %/lệnh · số lệnh): 21-24 | 24-26 | 12 tháng")
for c, nm in (("net", "vào ngay (hiện tại)"), ("lag1", "chờ 1h"), ("lag2", "chờ 2h"), ("lim2", "lệnh chờ +2% (6h)"),
              ("lim4", "lệnh chờ +4% (6h)"), ("red", "chờ nến 1h đỏ đầu tiên")):
    out = []
    for sel in (E.h1, ~E.h1, E.t0 >= pd.Timestamp("2025-12-03", tz="UTC")):
        x = E.loc[sel, c].dropna()
        out.append(f"{100*x.mean():+.2f}% · {len(x)}")
    print(f"{nm:24s} | " + " | ".join(out))
