"""
Check that altscan.fund_b (the live bot's signal code) reproduces the lab's portfolio B.

    PYTHONPATH=. .venv/bin/python -m altscan.fund_b_check

Feeds the lab panel (data/altscan/lab_panel.pkl) through fund_b's pure functions and compares:
  1. trend weights vs the mean of altscan.lab_strats.ts_trend BTC/ETH variants
  2. momentum weights vs the mean of altscan.lab_strats.xs_momentum_okx variants
  3. sleeve / portfolio Sharpe after costs+funding (altscan.lab_engine.run) vs docs/QUANT_LAB.md
  4. fund_b.targets() on single days == the full-history series on those days (the live code path)
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from altscan import fund_b as fb
from altscan.lab_engine import Lab, metrics, okx_listed, vol_target
from altscan.lab_strats import ts_trend, xs_momentum_okx

START, HOLD = pd.Timestamp("2021-06-01", tz="UTC"), pd.Timestamp("2025-01-01", tz="UTC")


def main() -> int:
    lab = Lab.open()
    dc = lab.daily_close
    qv = lab.M["qv"].resample("1D").sum()
    qv.index = qv.index + pd.Timedelta(days=1)                    # day D volume known at D+1 00:00
    adv30 = qv.reindex(dc.index).fillna(0).rolling(30, min_periods=7).sum() / 30.0
    since = okx_listed("swap")

    # 1. trend
    T = ts_trend(lab)
    for sym in ("BTC", "ETH"):
        lab_w = pd.concat([w[f"{sym}USDT"] for k, w in T.items() if k.startswith(sym + " ")], axis=1).mean(1)
        mine = fb.trend_weight(dc[f"{sym}USDT"])
        print(f"trend {sym}: max |Δw| = {float((lab_w - mine).abs().max()):.2e}")

    # 2. momentum
    M = xs_momentum_okx(lab)
    lab_m = sum(w.reindex(dc.index).ffill().fillna(0) for w in M.values()) / len(M)
    U = fb.mom_universe(dc, adv30, since)
    mine_m = fb.mom_weight(dc, U)
    cols = lab_m.columns.union(mine_m.columns)
    a, b = lab_m.reindex(columns=cols).fillna(0), mine_m.reindex(columns=cols).fillna(0)
    reb = ((dc.index - fb.EPOCH).days % 7) == 0
    same = ((a - b).abs().sum(1) < 1e-9)[reb]
    overlap = (np.minimum(a.abs(), b.abs()) * (np.sign(a) == np.sign(b))).sum(1) / a.abs().sum(1).replace(0, np.nan)
    print(f"momentum: rebalance days identical {same.mean():.0%}, weight overlap median {overlap[reb].median():.0%} "
          f"(min {overlap[reb].min():.0%}) — differences come from the daily vs hourly 30d volume rank")

    # 3. returns after costs + funding (lab engine)
    sleeves = {"Trend BTC": fb.trend_weight(dc["BTCUSDT"]).to_frame("BTCUSDT"),
               "Trend ETH": fb.trend_weight(dc["ETHUSDT"]).to_frame("ETHUSDT"),
               "Momentum": mine_m.iloc[::7]}
    R = {k: lab.run(w)["ret"] for k, w in sleeves.items()}
    R = {k: v[(v.index >= pd.Timestamp("2021-03-01", tz="UTC")) & (v.index < pd.Timestamp("2026-12-06", tz="UTC"))] for k, v in R.items()}
    B = pd.DataFrame({k: vol_target(v, fb.SLEEVE_VOL) for k, v in R.items()}).mean(1)
    rows = {}
    for k, r in {**R, "Danh mục B (bot)": B}.items():
        r = r[r.index >= START]
        m, mh = metrics(r), metrics(r[r.index >= HOLD])
        rows[k] = {"SR": m["sharpe"], "%/năm": m["ann%"], "DD%": m["maxdd%"], "SR 25–26": mh["sharpe"], "%/năm 25–26": mh["ann%"]}
    print(pd.DataFrame(rows).T.to_string())
    print("lab (docs/QUANT_LAB.md): B SR 1.04 · 16.7%/năm · DD −19.0 · SR 25–26 1.61 · 25.8%/năm")

    # 4. live code path on single days
    adv_for_targets = adv30
    worst = 0.0
    for day in (pd.Timestamp("2023-03-03", tz="UTC"), pd.Timestamp("2025-06-06", tz="UTC"), dc.index[-2]):
        tg = fb.targets(dc, adv_for_targets, since, day=day)
        k = {n: float(fb.vt_scale(fb.sleeve_returns(w.loc[:day], dc.loc[:day]).iloc[:-1]
                                   .pipe(lambda r: pd.concat([r, pd.Series([np.nan], index=[day])]))).iloc[-1])
             for n, w in sleeves.items() if n != "Momentum"}
        exp = fb.trend_weight(dc["BTCUSDT"].loc[:day]).iloc[-1] * k["Trend BTC"] / 3
        got = float(tg.weights.get("BTCUSDT", 0.0)) - float(tg.sleeves["Momentum"].get("BTCUSDT", 0.0)) * tg.scale["Momentum"] / 3
        worst = max(worst, abs(exp - got))
        print(f"targets {day:%Y-%m-%d}: {len(tg.weights)} coins, gross {tg.weights.abs().sum():.2f}, "
              f"net {tg.weights.sum():+.2f}, k={ {n: round(v, 2) for n, v in tg.scale.items()} }")
    print(f"targets() BTC weight vs series: max |Δ| = {worst:.2e}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
