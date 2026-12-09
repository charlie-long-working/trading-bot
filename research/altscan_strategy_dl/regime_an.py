import warnings; warnings.filterwarnings("ignore")
import numpy as np, pandas as pd
import os; SP = os.environ.get("LAB_DIR", "data/altscan/lab")
P = pd.read_pickle(f"{SP}/panel.pkl")
e = pd.read_pickle(f"{SP}/rr15_ev.pkl")
e["day"] = e.t.dt.floor("D") - pd.Timedelta(days=1)          # yesterday's close: known at entry
E = e.join(P, on="day").dropna(subset=["btc_sma200", "usdtd_30d"])
E["L"] = E["L 20/10"] * 100; E["S"] = E["S 15/10 48h"] * 100
E["half"] = np.where(E.t < pd.Timestamp("2025-01-01", tz="UTC"), "21-24", "25-26")
E.to_pickle(f"{SP}/events_regime.pkl")
print("tín hiệu", len(E), "| TB long", E.L.mean().round(2), "% | TB short", E.S.mean().round(2), "%/lệnh (đã trừ phí)")
def tab(col, bins, labels):
    E["b"] = pd.cut(E[col], bins, labels=labels)
    g = E.groupby(["b"]).agg(n=("L", "size"), long=("L", "mean"), short=("S", "mean"),
                             longWR=("L", lambda x: (x > 0).mean() * 100), shortWR=("S", lambda x: (x > 0).mean() * 100))
    h = E.groupby(["b", "half"])[["L", "S"]].mean().unstack().round(2)
    h.columns = [f"{a}_{b}" for a, b in h.columns]
    print(f"\n== {col}"); print(pd.concat([g.round(1), h], axis=1).to_string())
E["btc_trend"] = np.select([(E.btc > E.btc_sma50) & (E.btc_sma50 > E.btc_sma200), (E.btc < E.btc_sma50) & (E.btc_sma50 < E.btc_sma200)], [1, -1], 0)
tab("btc_trend", [-2, -0.5, 0.5, 2], ["BTC giảm", "lưng chừng", "BTC tăng"])
tab("btc_30d", [-99, -10, 0, 10, 999], ["<-10", "-10..0", "0..10", ">10"])
tab("usdtd_30d", [-99, -8, 0, 8, 999], ["<-8 (tiền vào)", "-8..0", "0..8", ">8 (tiền rút)"])
tab("usdtd_sma50", [-9, -0.05, 0, 0.05, 9], ["dưới SMA50 >5%", "dưới", "trên", "trên >5%"])
tab("altbtc_30d", [-99, -10, 0, 10, 999], ["alt/BTC <-10", "-10..0", "0..10", ">10 (altseason)"])
tab("altbtc_sma50", [-9, -0.05, 0, 0.05, 9], ["alt/BTC dưới SMA50 >5%", "dưới", "trên", "trên >5%"])
tab("alt_30d", [-99, -20, 0, 20, 999], ["alt <-20", "-20..0", "0..20", ">20"])
tab("alt7d", [-99, -10, 0, 10, 999], ["alt7d<-10", "-10..0", "0..10", ">10"])
print(E.groupby("regime")[["L", "S"]].agg(["size", "mean"]).round(2))
