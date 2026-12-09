"""
Run every quant-lab strategy family over its parameter grid and cache daily ledgers.

    PYTHONPATH=. .venv/bin/python -m altscan.lab_run [--only xs_momentum,pump_fade]

Output: data/altscan/lab_results.pkl = {family: {label: daily DataFrame(ret, gross, fund, cost, ...)}}
(merged into the existing file, so families can be re-run one at a time). Report: altscan.lab_report.
"""

from __future__ import annotations

import argparse
import pickle
import time

from altscan.config import DATA_DIR
from altscan.lab_engine import Lab
from altscan.lab_strats import FAMILIES

RES = DATA_DIR / "lab_results.pkl"
SPOT_COST_MULT = 3.0  # cash & carry: perp leg + spot leg (spot taker 0.1%) ≈ 3× the perp-only cost


def load_results() -> dict:
    if RES.exists():
        with open(RES, "rb") as fh:
            return pickle.load(fh)
    return {}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default="")
    a = ap.parse_args(argv)
    fams = [f for f in FAMILIES if not a.only or f in a.only.split(",")]
    lab = Lab.open()
    res = load_results()
    for fam in fams:
        t0 = time.time()
        Ws = FAMILIES[fam][1](lab)
        res[fam] = {}
        for label, W in Ws.items():
            if fam.startswith("cash_and_carry"):
                d = lab.run(W, cost_mult=SPOT_COST_MULT)
                d["gross"] = 0.0  # spot leg cancels price P&L
                d["ret"] = d["fund"] + d["cost"]
            else:
                d = lab.run(W)
            res[fam][label] = d
        print(f"{fam}: {len(Ws)} variants in {time.time() - t0:.0f}s", flush=True)
        with open(RES, "wb") as fh:
            pickle.dump(res, fh, protocol=pickle.HIGHEST_PROTOCOL)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
