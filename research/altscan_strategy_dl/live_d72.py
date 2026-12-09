"""Live HOT signals on the VPS (06/12/2026 →) filtered to short D, simulated short TP −18% / SL +10% / 72h on Binance 1h bars. Run on the VPS."""
import sqlite3, json, urllib.request, time
db = sqlite3.connect("file:/opt/altscan/data/altscan/altscan.db?mode=ro", uri=True)
rows = db.execute("SELECT ts, symbol, kind, price, ls_acc FROM signals WHERE kind IN ('B','X','L','R') ORDER BY ts").fetchall()
def get(url):
    return json.load(urllib.request.urlopen(url, timeout=20))
out, seen = [], {}
for ts, s, k, p, ls in rows:
    t0 = int(time.mktime(time.strptime(ts[:19], "%Y-%m-%dT%H:%M:%S"))) * 1000 - time.timezone * 1000
    if s in seen and t0 - seen[s] < 72 * 3600 * 1000:     # one position per coin at a time
        continue
    if ls is None:
        try:
            r = get(f"https://fapi.binance.com/futures/data/globalLongShortAccountRatio?symbol={s}&period=1h&limit=1&endTime={t0}")
            ls = float(r[-1]["longShortRatio"]) if r else None
        except Exception:
            ls = None
    oi = get(f"https://fapi.binance.com/futures/data/openInterestHist?symbol={s}&period=1h&limit=1&endTime={t0}")
    oi_usd = float(oi[-1]["sumOpenInterestValue"]) if oi else 0
    ok = ls is not None and ls >= 1.5 and oi_usd >= 2e6
    kl = get(f"https://fapi.binance.com/fapi/v1/klines?symbol={s}&interval=1h&startTime={t0}&limit=73")
    entry = float(kl[0][1]) if kl else p
    if ok: seen[s] = t0
    row = {"ts": ts, "sym": s, "kind": k, "ls": ls, "oi": oi_usd, "D": ok, "entry": entry}
    for name, tpd in (("18", 0.18),):
        tp, sl, res, ex, t1 = entry * (1 - tpd), entry * 1.10, "open", float(kl[-1][4]), None
        for b in kl[:72]:
            hi, lo = float(b[2]), float(b[3])
            if hi >= sl: res, ex, t1 = "sl", sl, b[0]; break
            if lo <= tp: res, ex, t1 = "tp", tp, b[0]; break
        else:
            if len(kl) >= 73: res, t1 = "time", kl[72][0]
        row.update({f"res{name}": res, f"ret{name}": -(ex / entry - 1), f"t1_{name}": t1})
    out.append(row)
print(json.dumps(out))
