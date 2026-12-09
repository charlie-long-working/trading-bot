import pickle, warnings, itertools; warnings.filterwarnings("ignore")
import numpy as np, pandas as pd
from altscan.backtest import Costs, ExitRule, simulate_trade
from altscan.config import DATA_DIR
import os; SP = os.environ.get("LAB_DIR", "data/altscan/lab")
B = pd.read_pickle(f"{SP}/both.pkl"); weak = (B.alt7d < 0) | (B.usdtd_30d > 0)
D = B[weak & (B.ls_acc >= 1.5) & (B.oi_usd >= 2e6)]
C = Costs()
G = list(itertools.product((8, 10, 12, 15, 18, 20, 25, 30), (7, 10, 12, 15, 20), (24, 48, 72)))
net = {g: {} for g in G}; t1 = {g: {} for g in G}
for sym, g in D.groupby("sym"):
    d = pickle.loads((DATA_DIR / "hist_vision" / f"{sym}.pkl").read_bytes())
    f = pd.read_pickle(DATA_DIR / "cycles_feat" / f"{sym}.pkl")
    k = d["kl"].sort_values("open_time").drop_duplicates("open_time").set_index("open_time"); ot = k.index.values
    for ix, e in g.iterrows():
        i0 = np.searchsorted(ot, (e.t + pd.Timedelta(hours=1)).to_datetime64()); px = float(f.loc[e.t, "close"])
        bars = k.iloc[i0:i0 + 72]
        for (tp, sl, hh) in G:
            r = simulate_trade(px, 0, bars, d["fu"], ExitRule("g", sl_pct=sl, tp_pct=tp, max_hold_h=hh), C, C.slip_main, side=-1)
            net[(tp, sl, hh)][ix] = r["net"]; t1[(tp, sl, hh)][ix] = e.t0 + pd.Timedelta(hours=r["hold_h"])
pd.to_pickle({"D": D[["t0", "sym"]], "net": net, "t1": t1}, f"{SP}/grid.pkl")
print("done", len(D), len(G))
