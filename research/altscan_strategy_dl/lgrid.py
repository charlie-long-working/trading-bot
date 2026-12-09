import pickle, warnings, itertools; warnings.filterwarnings("ignore")
import numpy as np, pandas as pd
from altscan.backtest import Costs, ExitRule, simulate_trade
from altscan.config import DATA_DIR
import os; SP = os.environ.get("LAB_DIR", "data/altscan/lab")
B = pd.read_pickle(f"{SP}/both.pkl")
L = B[(B.alt7d > 0) & (B.ls_acc <= 1.2) & (B.oi_usd >= 2e6)].copy()       # broad base for exit choice
C = Costs()
G = {}
for tp, sl, hh in itertools.product((10, 15, 20, 30, 40, None), (7, 10, 12, 15), (24, 72, 168)):
    G[f"TP{tp}/SL{sl}/{hh}h"] = ExitRule("x", sl_pct=sl, tp_pct=tp, max_hold_h=hh)
for ta, tr in ((10, 5), (10, 8), (15, 8), (15, 10), (20, 10)):
    for sl in (10,):
        for hh in (72, 168):
            G[f"trail {ta}/{tr} SL{sl}/{hh}h"] = ExitRule("t", sl_pct=sl, tp_pct=None, max_hold_h=hh, trail_pct=tr, trail_act=ta)
net = {k: {} for k in G}; hold = {k: {} for k in G}
for sym, g in L.groupby("sym"):
    d = pickle.loads((DATA_DIR / "hist_vision" / f"{sym}.pkl").read_bytes())
    f = pd.read_pickle(DATA_DIR / "cycles_feat" / f"{sym}.pkl")
    k = d["kl"].sort_values("open_time").drop_duplicates("open_time").set_index("open_time"); ot = k.index.values
    for ix, e in g.iterrows():
        i0 = np.searchsorted(ot, (e.t + pd.Timedelta(hours=1)).to_datetime64()); px = float(f.loc[e.t, "close"])
        bars = k.iloc[i0:i0 + 168]
        for nm, rule in G.items():
            r = simulate_trade(px, 0, bars, d["fu"], rule, C, C.slip_main, side=1)
            net[nm][ix] = r["net"]; hold[nm][ix] = r["hold_h"]
pd.to_pickle({"L": L, "net": net, "hold": hold}, f"{SP}/lgrid.pkl")
NET = pd.DataFrame(net); h1 = L.t0 < pd.Timestamp("2024-01-01", tz="UTC")
core = (L.usdtd_30d < 0) & (L.ls_acc <= 0.8)
rows = []
for nm in G:
    x = NET[nm]
    rows.append({"rule": nm, "base TB": 100 * x.mean(), "base 21-23": 100 * x[h1].mean(), "base 24-26": 100 * x[~h1].mean(),
                 "base thắng": 100 * (x > 0).mean(), "core TB": 100 * x[core].mean(), "core thắng": 100 * (x[core] > 0).mean(),
                 "giữ TB h": np.mean(list(hold[nm].values()))})
R = pd.DataFrame(rows).sort_values("base TB", ascending=False); R.to_pickle(f"{SP}/lgrid_res.pkl")
pd.set_option("display.width", 200); print(len(L), core.sum()); print(R.head(25).round(2).to_string(index=False))
print(R[R.rule.isin(["TP20/SL10/72h"])].round(2).to_string(index=False))
