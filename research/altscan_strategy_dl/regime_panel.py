"""Daily market-state panel 2021-2026, known at day close (applied to signals the NEXT day: no look-ahead)."""
import pickle, glob, os
import numpy as np, pandas as pd
import os; SP = os.environ.get("LAB_DIR", "data/altscan/lab")
def daily(sym):
    d = pickle.loads(open(f"data/altscan/hist_vision/{sym}.pkl", "rb").read())
    k = d["kl"].drop_duplicates("open_time").set_index("open_time")
    if not isinstance(k.index, pd.DatetimeIndex) or len(k) == 0:
        k.index = pd.to_datetime(k.index, utc=True)
    return k.close.resample("1D").last(), k.quote_volume.resample("1D").sum()
btc, _ = daily("BTCUSDT"); eth, _ = daily("ETHUSDT")
# alt index: equal-weight daily log returns of alts with >$5M/day volume (ex BTC/ETH/stables)
rets = []
for f in glob.glob("data/altscan/hist_vision/*.pkl"):
    s = os.path.basename(f)[:-4]
    if s in ("BTCUSDT", "ETHUSDT") or "USDC" in s: continue
    c, v = daily(s)
    r = np.log(c).diff().where(v.rolling(7).mean() > 5e6)
    rets.append(r.rename(s).clip(-0.5, 0.5))
R = pd.concat(rets, axis=1)
alt_idx = np.exp(R.mean(axis=1).fillna(0).cumsum())
# USDT.D proxy: USDT mcap / (USDT + BTC mcap + ETH mcap), supply approx
u = pd.read_pickle(f"{SP}/usdt.pkl").set_index("date").iloc[:, 0]
u.index = pd.to_datetime(u.index).tz_localize("UTC")
idx = btc.index
btc_sup = 18.6e6 + (idx - pd.Timestamp("2021-01-01", tz="UTC")).days * 900 * (0.5 if True else 1)
eth_sup = 120e6
usdt = u.reindex(idx).ffill()
usdtd = 100 * usdt / (usdt + btc * btc_sup + eth * eth_sup)
# BTC.D proxy (vs ETH + alts): BTC relative to alt index
P = pd.DataFrame({"btc": btc, "alt": alt_idx, "usdtd": usdtd})
P["btc_sma50"] = P.btc.rolling(50).mean(); P["btc_sma200"] = P.btc.rolling(200).mean()
P["btc_7d"] = P.btc.pct_change(7) * 100; P["btc_30d"] = P.btc.pct_change(30) * 100
P["alt_7d"] = P.alt.pct_change(7) * 100; P["alt_30d"] = P.alt.pct_change(30) * 100
P["altbtc"] = P.alt / P.btc
P["altbtc_7d"] = P.altbtc.pct_change(7) * 100; P["altbtc_30d"] = P.altbtc.pct_change(30) * 100
P["altbtc_sma50"] = P.altbtc / P.altbtc.rolling(50).mean() - 1
P["usdtd_7d"] = P.usdtd.pct_change(7) * 100; P["usdtd_30d"] = P.usdtd.pct_change(30) * 100
P["usdtd_sma50"] = P.usdtd / P.usdtd.rolling(50).mean() - 1
P["alt_sma50"] = P.alt / P.alt.rolling(50).mean() - 1
P.to_pickle(f"{SP}/panel.pkl")
print(P.dropna().iloc[::200][["btc", "btc_30d", "alt_30d", "altbtc_30d", "usdtd", "usdtd_30d"]].round(2))
# check proxy vs CMC real USDT.D on overlap
real = pd.read_csv("data/macro/usdt_d_daily.csv", parse_dates=["date"]).query("usdt_d_source=='cmc'").set_index("date").usdt_d
real.index = real.index.tz_localize("UTC")
j = pd.concat([P.usdtd, real], axis=1, keys=["proxy", "real"]).dropna()
print("corr level", j.corr().iloc[0, 1].round(3), "corr 7d change", j.pct_change(7).corr().iloc[0, 1].round(3), len(j))
