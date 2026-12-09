import warnings; warnings.filterwarnings("ignore")
import numpy as np, pandas as pd
from altscan.config import DATA_DIR
import os; SP = os.environ.get("LAB_DIR", "data/altscan/lab")
Z = pd.read_pickle(f"{SP}/lgrid.pkl"); L = Z["L"].copy()
L["r"] = pd.Series(Z["net"]["TP40/SL10/72h"]) * 100
L["r20"] = pd.Series(Z["net"]["TP20/SL10/72h"]) * 100
feat = []
for sym, g in L.groupby("sym"):
    f = pd.read_pickle(DATA_DIR / "cycles_feat" / f"{sym}.pkl")
    feat.append(f.loc[g.t, ["chg_4h", "chg_24h", "chg_168h", "vol_x", "funding", "rsi_4h", "rs_168h", "dist_hi72", "brk168", "brk90d", "btc_chg_4h"]].set_index(g.index))
L = L.join(pd.concat(feat))
L["h1"] = L.t0 < pd.Timestamp("2024-01-01", tz="UTC"); L["btc_up"] = L.btc > L.btc_sma50
L.to_pickle(f"{SP}/lfac.pkl")
def tab(col, bins, labels):
    L["b"] = pd.cut(L[col], bins, labels=labels)
    g = L.groupby("b").agg(n=("r", "size"), TB=("r", "mean"), thắng=("r", lambda x: 100 * (x > 0).mean()))
    g["21-23"] = L[L.h1].groupby("b").r.mean(); g["24-26"] = L[~L.h1].groupby("b").r.mean()
    print(f"\n== {col}"); print(g.round(2).to_string())
print("base (alt7d>0, L/S≤1.2, OI≥2M), TP40/SL10/72h:", len(L), round(L.r.mean(), 2))
tab("ls_acc", [0, 0.7, 0.8, 0.9, 1.0, 1.2], ["≤0.7", "0.7-0.8", "0.8-0.9", "0.9-1.0", "1.0-1.2"])
tab("top_acc", [0, 0.8, 1.0, 1.3, 99], ["≤0.8", "0.8-1", "1-1.3", ">1.3"])
tab("funding", [-1, -0.0003, -0.0001, 0.00005, 1], ["≤-0.03%", "-0.03..-0.01%", "-0.01..0.005%", ">0.005%"])
tab("chg_24h", [-99, 5, 10, 20, 30, 999], ["<5", "5-10", "10-20", "20-30", ">30"])
tab("chg_168h", [-99, 0, 20, 50, 999], ["<0", "0-20", "20-50", ">50"])
tab("vol_x", [0, 2, 3, 5, 999], ["<2", "2-3", "3-5", ">5"])
tab("rsi_4h", [0, 60, 70, 80, 100], ["<60", "60-70", "70-80", ">80"])
tab("brk90d", [-1, 0.5, 2], ["chưa đỉnh 90 ngày", "phá đỉnh 90 ngày"])
tab("usdtd_30d", [-99, -8, -3, 0, 99], ["<-8", "-8..-3", "-3..0", ">0"])
tab("alt7d", [0, 3, 8, 99], ["0-3", "3-8", ">8"])
tab("oi_usd", [0, 5e6, 2e7, 1e12], ["2-5M", "5-20M", ">20M"])
L["btcu"] = L.btc_up.astype(int); tab("btcu", [-1, 0.5, 2], ["BTC < SMA50", "BTC > SMA50"])
