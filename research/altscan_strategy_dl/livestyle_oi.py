"""Live-style signals: D/Q checked at EVERY hot hour (own 6h cooldown), vs backtest (first hot hour per 6h only)."""
import gc, io, pickle, sys, time, zipfile, warnings; warnings.filterwarnings("ignore")
from concurrent.futures import ThreadPoolExecutor
import numpy as np, pandas as pd, requests
sys.path.insert(0, ".")
from altscan.backtest import Costs, ExitRule, simulate_trade
from altscan.config import CFG, DATA_DIR
from altscan.cycles import FEAT, VDIR, cooldown, pass2
from altscan.score import score_frame

import os; SP = os.environ.get("LAB_DIR", "data/altscan/lab")
step = sys.argv[1] if len(sys.argv) > 1 else "all"

if step in ("hot", "all"):
    mats = {k: {} for k in ("qv24", "rs_24h", "rs_72h", "rs_168h", "rs_720h", "chg_168h", "chg_720h", "above50")}
    for f in sorted(FEAT.glob("*USDT.pkl")):
        x = pd.read_pickle(f)
        for k in mats:
            mats[k][f.stem] = (x["close"] > x["ema50_4h"]).astype("float32") if k == "above50" else x[k]
    mats = {k: pd.DataFrame(v).sort_index() for k, v in mats.items()}
    btc = pickle.loads((VDIR / "BTCUSDT.pkl").read_bytes())["kl"].drop_duplicates("open_time").set_index("open_time")
    P = pass2(mats, btc[["close"]])
    del mats; gc.collect()
    rows = []
    for f in sorted(FEAT.glob("*USDT.pkl")):
        sym = f.stem
        if sym not in P["main"].columns:
            continue
        x = pd.read_pickle(f)
        mm = P["main"][sym].reindex(x.index).fillna(False).astype(bool)
        x = x[mm.to_numpy()]
        if len(x) < 200:
            continue
        x = x.join(P["reg"][["alt7d", "alt30d", "breadth", "regime", "like_now"]])
        x["rs_rank"] = P["rs_rank"][sym].reindex(x.index)
        x["oi_chg_1h"] = x["oi_chg_4h"] = x["oi_chg_24h"] = np.nan
        x = score_frame(x, tags=False)
        cand = ((x["B"] >= 64) & (x["chg_24h"] < 30)) | (x["X"] >= 48)      # could reach B≥85 / X≥70 once OI is added
        h = x[cand.fillna(False).to_numpy()].copy()
        if len(h):
            h["sym"] = sym
            rows.append(h.reset_index().rename(columns={"open_time": "t"}))
    H = pd.concat(rows, ignore_index=True)
    H.to_pickle(f"{SP}/cand_hours.pkl"); print("candidate hours", len(H))

if step in ("met", "all"):
    H = pd.read_pickle(f"{SP}/cand_hours.pkl")
    H = H[H.t >= "2021-11-25"]
    days = set()
    for s_, t_ in zip(H.sym, H.t):            # this day + the previous one (OI 24h change)
        days.add((s_, f"{t_:%Y-%m-%d}")); days.add((s_, f"{t_ - pd.Timedelta(days=1):%Y-%m-%d}"))
    old = pd.read_pickle(f"{SP}/hot_metrics.pkl")
    keys = sorted(k for k in days if k not in old)
    print("coin-days", len(keys))
    VISION = "https://data.binance.vision/data/futures/um/daily/metrics/{s}/{s}-metrics-{d}.zip"
    S = requests.Session(); S.trust_env = False
    def get(k):
        s, d = k
        for _ in range(3):
            try:
                r = S.get(VISION.format(s=s, d=d), timeout=30)
                if r.status_code == 404:
                    return k, None
                if r.status_code == 200:
                    with zipfile.ZipFile(io.BytesIO(r.content)) as z:
                        m = pd.read_csv(z.open(z.namelist()[0]))
                    m["ts"] = pd.to_datetime(m["create_time"], utc=True)
                    return k, m[["ts", "count_long_short_ratio", "sum_open_interest_value"]].sort_values("ts")
            except Exception:
                time.sleep(2)
        return k, None
    with ThreadPoolExecutor(32) as p:
        got = dict(p.map(get, keys))
    old.update(got)
    pd.to_pickle(old, f"{SP}/cand_metrics.pkl"); print("got", sum(v is not None for v in got.values()), "total", len(old))
