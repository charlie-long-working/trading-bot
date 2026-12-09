"""Simulate every HOT event both ways (long TP20/SL10/72h, short TP15/SL10/48h) with exit times."""
import pickle, warnings; warnings.filterwarnings("ignore")
import numpy as np, pandas as pd
from altscan.backtest import Costs, ExitRule, simulate_trade
from altscan.config import DATA_DIR
import os; SP = os.environ.get("LAB_DIR", "data/altscan/lab")
E = pd.read_pickle(f"{SP}/events_regime.pkl")
C = Costs(); RL = ExitRule("L", sl_pct=10, tp_pct=20, max_hold_h=72); RS = ExitRule("S", sl_pct=10, tp_pct=15, max_hold_h=48)
rows = []
for sym, g in E.groupby("symbol"):
    d = pickle.loads((DATA_DIR / "hist_vision" / f"{sym}.pkl").read_bytes())
    f = pd.read_pickle(DATA_DIR / "cycles_feat" / f"{sym}.pkl")
    k = d["kl"].sort_values("open_time").drop_duplicates("open_time").set_index("open_time"); ot = k.index.values
    for ix, e in g.iterrows():
        if e.t not in f.index: continue
        i0 = np.searchsorted(ot, (e.t + pd.Timedelta(hours=1)).to_datetime64())
        px = float(f.loc[e.t, "close"]); out = {"ix": ix, "sym": sym}
        for nm, rule, side in (("L", RL, 1), ("S", RS, -1)):
            after = k.iloc[i0:i0 + rule.max_hold_h]
            if len(after) < rule.max_hold_h: break
            r = simulate_trade(px, 0, after, d["fu"], rule, C, C.slip_main, side=side)
            out[f"t0"] = after.index[0]; out[f"t1{nm}"] = after.index[0] + pd.Timedelta(hours=r["hold_h"]); out[f"net{nm}"] = r["net"]
        else:
            rows.append(out)
B = pd.DataFrame(rows).set_index("ix").join(E.drop(columns=["symbol"]))
B.to_pickle(f"{SP}/both.pkl"); print(len(B), B[["netL", "netS"]].mean().round(4).to_dict())
