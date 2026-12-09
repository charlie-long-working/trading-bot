"""
Quỹ B — paper / OKX demo bot for the lab's portfolio B (docs/QUANT_LAB.md, docs/FUND_B.md):
    1/3 trend EMA BTC + 1/3 trend EMA ETH + 1/3 cross-sectional momentum (OKX coins), each sleeve
    vol-targeted to 20%/year from its own trailing 60-day returns.

    PYTHONPATH=. .venv/bin/python -m altscan.fund_b                         # paper, print only (no state change)
    PYTHONPATH=. .venv/bin/python -m altscan.fund_b --commit --send         # paper: book the day + Telegram
    PYTHONPATH=. .venv/bin/python -m altscan.fund_b --mode okx-demo --commit --send   # + orders on OKX Demo
    PYTHONPATH=. .venv/bin/python -m altscan.fund_b --status                # NAV history

Runs once a day after the 00:00 UTC daily close (systemd fund-b.timer, 07:15 VN). Signals use Binance daily
closes, exactly as the lab (verified by altscan.fund_b_check). The paper book is always kept (model reference);
okx-demo also sends market orders on OKX Demo Trading (keys FUND_B_OKX_DEMO_API_KEY/API_SECRET/PASSPHRASE in .env, own sub-account,
entered by the user). There is no live-money mode.

Weights (same as altscan.lab_strats / lab_report):
  trend   mean over EMA n ∈ {20,50,100,200} × {long-short, long-flat} of sign(close − EMA)·0.5/vol30 (vol ≥ 20%), |w| ≤ 1.5
  momentum mean over L ∈ {7,14,30,60}, k ∈ {10,20}: long top-k / short bottom-k 1/(2k) each, among the top 100 by
          30-day $ volume with ≥ 30 days of history and an OKX USDT swap; rebalanced every 7 days from 2021-01-01
  sleeve scale k = 0.20 / (60-day stdev of the sleeve's daily return × √365), ≤ 3;  W = mean of k·W over the 3 sleeves
"""

from __future__ import annotations

import argparse
import html
import itertools
import json
import logging
import os
import re
import sqlite3
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
import requests

from altscan.config import DATA_DIR, STABLE_BASES

log = logging.getLogger("fund_b")

EPOCH = pd.Timestamp("2021-01-01", tz="UTC")          # momentum rebalance days: (date − EPOCH) % 7 == 0
EMAS = (20, 50, 100, 200)
MOM = tuple(itertools.product((7, 14, 30, 60), (10, 20)))
SLEEVE_VOL, VT_LOOKBACK, VT_CAP = 0.20, 60, 3.0
FEE = 0.0005
SLIP_TIERS = ((500e6, 0.0002), (50e6, 0.0005), (0.0, 0.0015))
DROP = STABLE_BASES | {"XAUT", "PAXG", "WBTC", "BTCST", "BTCDOM", "DEFI", "BLUEBIRD", "FOOTBALL"}
FUND_DIR = Path(os.environ.get("FUND_B_DATA_DIR", DATA_DIR.parent / "fund_b"))
BACKTEST = "backtest 2021–26: SR ≈ 1.0, ≈ +16%/năm, lỗ sâu nhất ≈ −19%; holdout 2025–26 SR 1.67"


# ============================================================================ signals (pure, lab-identical)
def okx_base(sym: str) -> str:
    return re.sub(r"^(1000000|10000|1000|1M)", "", sym[:-4])


def trend_weight(close: pd.Series) -> pd.Series:
    """Ensemble trend weight of one asset per day (index = day whose 00:00 close is known)."""
    rv = (np.log(close).diff().rolling(30).std() * np.sqrt(365)).clip(lower=0.2)
    ws = []
    for n in EMAS:
        ema = close.ewm(span=n, adjust=False, min_periods=n).mean()
        sg = np.sign(close - ema)
        for mode in ("ls", "lf"):
            s = sg.clip(lower=0) if mode == "lf" else sg
            ws.append((s * (0.5 / rv)).clip(-1.5, 1.5).fillna(0.0))
    return pd.concat(ws, axis=1).mean(1)


def _xs_ls(sig: pd.DataFrame, univ: pd.DataFrame, k: int) -> pd.DataFrame:
    s = sig.where(univ)
    n = s.notna().sum(1)
    hi = s.rank(axis=1, ascending=False, method="first") <= k
    lo = s.rank(axis=1, ascending=True, method="first") <= k
    w = (hi.astype(float) - lo.astype(float)) * (1.0 / (2 * k))
    return w.mul((n >= 4 * k).astype(float), axis=0)


def mom_universe(close: pd.DataFrame, adv30: pd.DataFrame, okx_since: Dict[str, pd.Timestamp], n: int = 100) -> pd.DataFrame:
    """Top-n by 30-day average $ volume among coins with ≥ 30 days of closes, a price, and an OKX swap listed by then."""
    age = close.notna().cumsum()
    far = pd.Timestamp("2100-01-01", tz="UTC")
    since = pd.Series([okx_since.get(okx_base(c), far) for c in close.columns], index=close.columns)
    ok = (age >= 30) & close.notna() & (adv30 > 0)
    ok &= close.index.to_numpy()[:, None] >= since.to_numpy()[None, :]
    return adv30.where(ok).rank(axis=1, ascending=False) <= n


def mom_weight(close: pd.DataFrame, univ: pd.DataFrame) -> pd.DataFrame:
    """Ensemble momentum weights, set on rebalance days and held (ffill) in between."""
    W = sum(_xs_ls(close / close.shift(L) - 1, univ, k) for L, k in MOM) / len(MOM)
    reb = ((close.index - EPOCH).days % 7) == 0
    return W.where(pd.Series(reb, index=close.index), np.nan).ffill().fillna(0.0)


def sleeve_returns(W: pd.DataFrame, close: pd.DataFrame) -> pd.Series:
    """Gross daily return of holding W[t] from close t to close t+1, indexed by t (known at t+1)."""
    r = (close.shift(-1) / close - 1).clip(-0.9, 3.0)
    return (W.reindex(columns=close.columns).fillna(0) * r.fillna(0)).sum(1)


def vt_scale(r: pd.Series) -> pd.Series:
    """k[t] = target / trailing stdev of r up to t−1 (lab vol_target)."""
    v = r.rolling(VT_LOOKBACK, min_periods=20).std().shift(1) * np.sqrt(365)
    return (SLEEVE_VOL / v).clip(upper=VT_CAP).fillna(0.0)


@dataclass
class Targets:
    day: pd.Timestamp
    weights: pd.Series                 # symbol → signed fraction of equity (portfolio B)
    sleeves: Dict[str, pd.Series]      # sleeve → raw weights (before vol scaling)
    scale: Dict[str, float]            # sleeve → k
    model_ret: Dict[str, float]        # sleeve → yesterday's gross return (for tracking)


def targets(close: pd.DataFrame, adv30: pd.DataFrame, okx_since: Dict[str, pd.Timestamp],
            day: Optional[pd.Timestamp] = None) -> Targets:
    """Portfolio-B target weights for `day` (default: last row). close/adv30: index = day of the 00:00 close."""
    day = day or close.index[-1]
    close, adv30 = close.loc[:day], adv30.loc[:day]
    sl = {
        "Trend BTC": trend_weight(close["BTCUSDT"]).to_frame("BTCUSDT"),
        "Trend ETH": trend_weight(close["ETHUSDT"]).to_frame("ETHUSDT"),
        "Momentum": mom_weight(close, mom_universe(close, adv30, okx_since)),
    }
    W, k, mret = pd.Series(dtype=float), {}, {}
    for name, w in sl.items():
        r = sleeve_returns(w, close)
        r = r.iloc[:-1]                                   # last row has no next-day return yet
        kk = float(vt_scale(pd.concat([r, pd.Series([np.nan], index=[day])])).iloc[-1])
        k[name] = kk
        mret[name] = float(r.iloc[-1]) if len(r) else np.nan
        W = W.add(w.loc[day] * kk / 3.0, fill_value=0.0)
    W = W[W.abs() > 1e-9]
    return Targets(day, W.sort_values(), {n: w.loc[day][w.loc[day].abs() > 1e-9] for n, w in sl.items()}, k, mret)


def cost_side(adv: float) -> float:
    for thr, sl in SLIP_TIERS:
        if adv >= thr:
            return FEE + sl
    return FEE + SLIP_TIERS[-1][1]


# ============================================================================ live data
def okx_listings(session: Optional[requests.Session] = None) -> Dict[str, pd.Timestamp]:
    """{base: listing time} of live OKX USDT swaps (public endpoint)."""
    s = session or requests.Session()
    j = s.get("https://www.okx.com/api/v5/public/instruments", params={"instType": "SWAP"}, timeout=15).json()
    out = {}
    for i in j.get("data", []):
        if i.get("settleCcy") == "USDT" and i.get("state") == "live":
            out[i["instId"].split("-")[0]] = pd.Timestamp(int(i.get("listTime") or 0), unit="ms", tz="UTC")
    return out


def load_market(client, bars: int = 200, majors_bars: int = 1000) -> Tuple[pd.DataFrame, pd.DataFrame]:
    """Daily closes and 30-day average $ volume of every COIN USDT perp, indexed by close day (open + 1 day),
    closed candles only."""
    from data_loaders.binance_futures import fetch_many
    info = client.exchange_info()
    syms = [s["symbol"] for s in info["symbols"]
            if s.get("contractType") == "PERPETUAL" and s.get("status") == "TRADING" and s.get("quoteAsset") == "USDT"
            and s.get("underlyingType", "COIN") == "COIN" and s["symbol"][:-4] not in DROP]
    now = pd.Timestamp.now(tz="UTC")

    def one(sym):
        df = client.klines(sym, "1d", majors_bars if sym in ("BTCUSDT", "ETHUSDT") else bars)
        df = df[df["close_time"] <= now]
        idx = pd.DatetimeIndex(df["open_time"]) + pd.Timedelta(days=1)
        return pd.DataFrame({"c": df["close"].to_numpy(float), "qv": df["quote_volume"].to_numpy(float)}, index=idx)

    got = fetch_many(syms, one, workers=8, on_error=lambda s, e: log.warning("klines %s: %s", s, e))
    close = pd.DataFrame({s: d["c"] for s, d in got.items() if len(d)}).sort_index()
    qv = pd.DataFrame({s: d["qv"] for s, d in got.items() if len(d)}).reindex(close.index)
    adv30 = qv.fillna(0).rolling(30, min_periods=7).sum() / 30.0
    return close, adv30


def funding_cost(client, qty_usd: Dict[str, float], start: pd.Timestamp, end: pd.Timestamp) -> float:
    """Funding paid (+) / received (−) by $ positions between start and end (Binance rates)."""
    total = 0.0
    for sym, usd in qty_usd.items():
        try:
            f = client.funding_hist(sym, int(start.value // 10**6))
        except Exception as e:  # noqa: BLE001
            log.warning("funding %s: %s", sym, e)
            continue
        f = f[(f["ts"] > start) & (f["ts"] <= end)]
        total += usd * float(f["funding"].sum())
    return total


# ============================================================================ book (paper ledger, SQLite)
SCHEMA = """
CREATE TABLE IF NOT EXISTS nav (book TEXT, day TEXT, equity REAL, pnl REAL, price REAL, fund REAL, cost REAL,
    gross REAL, net REAL, n_long INT, n_short INT, turnover REAL, PRIMARY KEY (book, day));
CREATE TABLE IF NOT EXISTS pos (book TEXT, day TEXT, symbol TEXT, qty REAL, price REAL, target_w REAL,
    PRIMARY KEY (book, day, symbol));
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
"""


class Book:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path)
        self.db.executescript(SCHEMA)

    def last(self, book: str) -> Optional[Tuple[str, float]]:
        r = self.db.execute("SELECT day, equity FROM nav WHERE book=? ORDER BY day DESC LIMIT 1", (book,)).fetchone()
        return (r[0], r[1]) if r else None

    def positions(self, book: str, day: str) -> Dict[str, Tuple[float, float]]:
        return {s: (q, p) for s, q, p in self.db.execute(
            "SELECT symbol, qty, price FROM pos WHERE book=? AND day=?", (book, day))}

    def save(self, book: str, day: str, row: dict, pos: Dict[str, Tuple[float, float, float]]) -> None:
        self.db.execute("INSERT OR REPLACE INTO nav VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                        (book, day, row["equity"], row["pnl"], row["price"], row["fund"], row["cost"], row["gross"],
                         row["net"], row["n_long"], row["n_short"], row["turnover"]))
        self.db.execute("DELETE FROM pos WHERE book=? AND day=?", (book, day))
        self.db.executemany("INSERT INTO pos VALUES (?,?,?,?,?,?)",
                            [(book, day, s, q, p, w) for s, (q, p, w) in pos.items()])
        self.db.commit()

    def nav(self, book: str) -> pd.DataFrame:
        return pd.read_sql_query("SELECT * FROM nav WHERE book=? ORDER BY day", self.db, params=(book,))

    def get(self, key: str) -> Optional[str]:
        r = self.db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return r[0] if r else None

    def set(self, key: str, value: str) -> None:
        self.db.execute("INSERT OR REPLACE INTO meta VALUES (?,?)", (key, value))
        self.db.commit()


@dataclass
class DayResult:
    book: str
    day: str
    equity: float
    pnl: float = 0.0
    price: float = 0.0
    fund: float = 0.0
    cost: float = 0.0
    trades: List[str] = field(default_factory=list)
    errors: List[str] = field(default_factory=list)
    gross: float = 0.0
    net: float = 0.0
    n_long: int = 0
    n_short: int = 0
    turnover: float = 0.0


def paper_step(book: Book, tg: Targets, close: pd.DataFrame, adv30: pd.DataFrame, capital: float, scale: float,
               band: float, fund_fn=None, name: str = "paper") -> Tuple[DayResult, Dict[str, Tuple[float, float, float]]]:
    """Mark yesterday's paper positions to today's close, charge funding, rebalance to target at today's close."""
    day = tg.day
    dkey = f"{day:%Y-%m-%d}"
    last = book.last(name)
    px = close.loc[day]
    if last is None:
        equity, held, price_pnl, fund = capital, {}, 0.0, 0.0
    else:
        held = book.positions(name, last[0])
        price_pnl = sum(q * (float(px.get(s, np.nan)) - p) for s, (q, p) in held.items() if np.isfinite(px.get(s, np.nan)))
        usd = {s: q * p for s, (q, p) in held.items()}
        fund = fund_fn(usd, pd.Timestamp(last[0], tz="UTC"), day) if fund_fn and usd else 0.0
        equity = last[1] + price_pnl - fund
    cur = {s: q for s, (q, _) in held.items()}
    tgt_usd = (tg.weights * equity * scale).to_dict()
    new: Dict[str, Tuple[float, float, float]] = {}
    cost, turn, trades = 0.0, 0.0, []
    for s in sorted(set(cur) | set(tgt_usd)):
        p = float(px.get(s, np.nan))
        if not np.isfinite(p) or p <= 0:
            if s in cur:   # no price (delisted): keep at last price, flag
                new[s] = (cur[s], held[s][1], 0.0)
            continue
        q0 = cur.get(s, 0.0)
        t = tgt_usd.get(s, 0.0)
        d_usd = t - q0 * p
        if abs(d_usd) < band * max(abs(t), 1.0) and t != 0 and q0 != 0 and np.sign(t) == np.sign(q0):
            q1 = q0                                           # inside the no-trade band
        else:
            q1 = t / p
        dq = q1 - q0
        if abs(dq * p) > 1e-6:
            c = abs(dq * p) * cost_side(float(adv30.loc[day].get(s, 0.0) or 0.0))
            cost += c
            turn += abs(dq * p)
            trades.append(f"{'MUA' if dq > 0 else 'BÁN'} {s.replace('USDT', '')} ${abs(dq * p):,.0f}")
        if abs(q1) > 0:
            new[s] = (q1, p, float(tg.weights.get(s, 0.0)))
    equity -= cost
    vals = {s: q * p for s, (q, p, _) in new.items()}
    res = DayResult(name, dkey, equity, pnl=price_pnl - fund - cost, price=price_pnl, fund=fund, cost=cost,
                    trades=trades, gross=sum(abs(v) for v in vals.values()) / equity if equity else 0.0,
                    net=sum(vals.values()) / equity if equity else 0.0,
                    n_long=sum(v > 0 for v in vals.values()), n_short=sum(v < 0 for v in vals.values()), turnover=turn)
    return res, new


# ============================================================================ OKX demo execution
def okx_demo_client():
    """Fund B needs its OWN OKX demo sub-account (FUND_B_OKX_DEMO_API_KEY/API_SECRET/PASSPHRASE).
    okx_rebalance closes every position outside its targets, so sharing altscan's account (OKX_DEMO_*)
    would close altscan's trades each morning: refuse missing or shared keys."""
    import notify.telegram  # noqa: F401 — loads <repo>/.env without overriding
    from exchange.okx_swap import OKXSwap
    key = os.environ.get("FUND_B_OKX_DEMO_API_KEY", "")
    if not key:
        raise RuntimeError("thiếu FUND_B_OKX_DEMO_API_KEY/API_SECRET/PASSPHRASE (sub-account demo riêng cho Quỹ B)")
    if key == os.environ.get("OKX_DEMO_API_KEY", ""):
        raise RuntimeError("key Quỹ B trùng key altscan — cần sub-account demo riêng, nếu không Quỹ B sẽ đóng lệnh altscan")
    return OKXSwap(key, os.environ.get("FUND_B_OKX_DEMO_API_SECRET", ""),
                   os.environ.get("FUND_B_OKX_DEMO_PASSPHRASE", ""), demo=True)


def okx_rebalance(c, tg: Targets, close: pd.DataFrame, scale: float, band: float, min_usd: float,
                  leverage: int, commit: bool) -> DayResult:
    """Bring OKX Demo positions to target notionals (cross margin, net mode). Prices for sizing: today's close."""
    day = f"{tg.day:%Y-%m-%d}"
    if c.hedge_mode():
        return DayResult("okx-demo", day, float("nan"), errors=["Tài khoản OKX đang ở chế độ long/short (hedge) — "
                                                               "đổi sang One-way (net) trong cài đặt."])
    eq = c.equity_usdt()
    pos = c.positions()
    px = close.loc[tg.day]
    tgt = (tg.weights * eq * scale).to_dict()
    res = DayResult("okx-demo", day, eq)
    for s in sorted(set(pos) | set(tgt)):
        if not c.supports(s):
            if s in tgt:
                res.errors.append(f"{s.replace('USDT', '')}: không có trên OKX demo")
            continue
        mark = pos.get(s, {}).get("mark") or float(px.get(s, np.nan))
        if not mark or not np.isfinite(mark):
            continue
        cur_usd = pos.get(s, {}).get("amt", 0.0) * mark
        t = tgt.get(s, 0.0)
        d = t - cur_usd
        if abs(d) < max(min_usd, band * abs(t)) and not (t == 0 and cur_usd != 0):
            continue
        qty = abs(d) / mark
        side = "buy" if d > 0 else "sell"
        reduce = t == 0 or (np.sign(t) == np.sign(cur_usd) and abs(t) < abs(cur_usd))
        line = f"{'MUA' if d > 0 else 'BÁN'} {s.replace('USDT', '')} ${abs(d):,.0f}"
        if not commit:
            res.trades.append(line + " (chưa gửi)")
            continue
        try:
            f = c.filters(s)
            if qty < f["min_qty"]:
                res.errors.append(f"{s.replace('USDT', '')}: ${abs(d):,.0f} nhỏ hơn lô tối thiểu")
                continue
            try:
                c.set_leverage(s, leverage, mgn_mode="cross")
            except Exception:  # noqa: BLE001 — already set / not needed
                pass
            o = c.market(s, side, qty, reduce_only=reduce, td_mode="cross", client_id=f"fb{day.replace('-', '')}{s[:12]}")
            res.trades.append(line + f" @ {float(o['avgPrice']):.6g}")
            res.turnover += abs(d)
        except Exception as e:  # noqa: BLE001 — one coin must not stop the rebalance
            res.errors.append(f"{s.replace('USDT', '')}: {str(e)[:120]}")
    try:
        res.equity = c.equity_usdt()
        vals = {s: p["amt"] * p["mark"] for s, p in c.positions().items()}
        res.gross = sum(abs(v) for v in vals.values()) / res.equity
        res.net = sum(vals.values()) / res.equity
        res.n_long, res.n_short = sum(v > 0 for v in vals.values()), sum(v < 0 for v in vals.values())
    except Exception as e:  # noqa: BLE001
        res.errors.append(f"đọc tài khoản: {str(e)[:120]}")
    return res


# ============================================================================ report
def _h(x) -> str:
    return html.escape(str(x), quote=False)


def nav_stats(nav: pd.DataFrame) -> dict:
    if nav.empty:
        return {}
    eq = nav["equity"].astype(float)
    r = eq.pct_change().dropna()
    out = {"days": len(nav), "total%": (eq.iloc[-1] / eq.iloc[0] - 1) * 100, "dd%": float((eq / eq.cummax() - 1).min() * 100)}
    if len(r) >= 20 and r.std() > 0:
        out["sr"] = float(r.mean() / r.std() * np.sqrt(365))
    return out


def format_report(tg: Targets, res: List[DayResult], books: Book, season: str = "", top: int = 5) -> str:
    lines = [f"📊 <b>Quỹ B</b> · ngày {tg.day:%d/%m/%Y} (sau nến ngày UTC)"]
    for r in res:
        st = nav_stats(books.nav(r.book))
        name = "Paper" if r.book == "paper" else "OKX demo"
        if not np.isfinite(r.equity):
            lines.append(f"<b>{name}</b>: lỗi")
        else:
            lines.append(f"<b>{name}</b>: vốn <code>{r.equity:,.0f}</code> USDT · hôm qua {r.pnl:+,.0f} "
                         f"(giá {r.price:+,.0f}, funding {-r.fund:+,.0f}, phí {-r.cost:+,.0f})"
                         if r.book == "paper" else f"<b>{name}</b>: vốn <code>{r.equity:,.0f}</code> USDT")
            if st:
                extra = f" · SR {st['sr']:.2f}" if "sr" in st else ""
                lines.append(f"  từ đầu {st['total%']:+.1f}% / {st['days']} ngày · lỗ sâu nhất {st['dd%']:.1f}%{extra}")
            lines.append(f"  đòn bẩy gross {r.gross:.2f}× · net {r.net:+.2f}× · {r.n_long} long / {r.n_short} short"
                         + (f" · giao dịch ${r.turnover:,.0f}" if r.turnover else ""))
        for e in r.errors[:8]:
            lines.append(f"  ⚠️ {_h(e)}")
    lines.append("")
    for name in ("Trend BTC", "Trend ETH", "Momentum"):
        w = tg.sleeves[name]
        k = tg.scale[name]
        if name.startswith("Trend"):
            v = float(w.iloc[0]) if len(w) else 0.0
            side = "LONG" if v > 0 else ("SHORT" if v < 0 else "đứng ngoài")
            lines.append(f"<b>{name}</b>: {side} {abs(v) * k / 3:.0%} vốn (tín hiệu {v:+.2f}, hệ số vol {k:.2f})")
        else:
            lw = w[w > 0].sort_values(ascending=False)
            sw = w[w < 0].sort_values()
            lines.append(f"<b>Momentum</b>: {len(lw)} long / {len(sw)} short, gross {w.abs().sum() * k / 3:.0%} vốn "
                         f"(hệ số vol {k:.2f}; đổi rổ thứ Sáu 07:00 VN)")
            if len(lw):
                lines.append("  Long: " + ", ".join(_h(s.replace("USDT", "")) for s in lw.index[:top]))
            if len(sw):
                lines.append("  Short: " + ", ".join(_h(s.replace("USDT", "")) for s in sw.index[:top]))
    trades = [t for r in res for t in r.trades]
    if trades:
        lines.append(f"\nLệnh hôm nay ({len(trades)}): " + _h("; ".join(trades[:12])) + (" …" if len(trades) > 12 else ""))
    if season:
        lines.append(f"\nMùa BTC: {_h(season)} (chỉ để tham khảo, bot không đổi hướng theo mùa)")
    lines.append(f"<i>Kỳ vọng {_h(BACKTEST)}. Tài khoản demo, không phải tiền thật.</i>")
    return "\n".join(lines)


# ============================================================================ CLI
def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--mode", choices=("paper", "okx-demo"), default="paper")
    ap.add_argument("--commit", action="store_true", help="book the day (paper) and send orders (okx-demo)")
    ap.add_argument("--send", action="store_true", help="send the report to Telegram")
    ap.add_argument("--capital", type=float, default=10_000.0, help="paper starting equity (USDT)")
    ap.add_argument("--scale", type=float, default=1.0, help="× target weights (1 = backtest sizing)")
    ap.add_argument("--band", type=float, default=0.10, help="skip a trade if |change| < band × |target|")
    ap.add_argument("--min-usd", type=float, default=10.0, help="OKX: skip orders below this notional")
    ap.add_argument("--leverage", type=int, default=3, help="OKX cross leverage per instrument")
    ap.add_argument("--force", action="store_true", help="run even if this day is already booked")
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--db", default=str(FUND_DIR / "fund_b.db"))
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", stream=sys.stdout)
    books = Book(Path(a.db))
    if a.status:
        for b in ("paper", "okx-demo"):
            n = books.nav(b)
            if len(n):
                print(b, nav_stats(n))
                print(n.tail(15).to_string(index=False))
        return 0

    from data_loaders.binance_futures import BinanceFutures
    client = BinanceFutures()
    close, adv30 = load_market(client)
    tg = targets(close, adv30, okx_listings())
    dkey = f"{tg.day:%Y-%m-%d}"
    last = books.last("paper")
    if a.commit and last and last[0] >= dkey and not a.force:
        log.info("day %s already booked", dkey)
        return 0
    res, new = paper_step(books, tg, close, adv30, a.capital, a.scale, a.band,
                          fund_fn=lambda usd, s, e: funding_cost(client, usd, s, e))
    out = [res]
    if a.commit:
        books.save("paper", dkey, res.__dict__, new)
    if a.mode == "okx-demo":
        try:
            r2 = okx_rebalance(okx_demo_client(), tg, close, a.scale, a.band, a.min_usd, a.leverage, a.commit)
        except Exception as e:  # noqa: BLE001
            r2 = DayResult("okx-demo", dkey, float("nan"), errors=[str(e)[:200]])
        out.append(r2)
        if a.commit and np.isfinite(r2.equity):
            books.save("okx-demo", dkey, r2.__dict__, {})
    from altscan.seasons import season_of
    s = season_of(close["BTCUSDT"].dropna()).dropna()
    msg = format_report(tg, out, books, season=s.iloc[-1] if len(s) else "")
    print(msg)
    if a.send:
        from notify.telegram import send_message
        ok = send_message(msg)
        log.info("telegram: %s", ok)
    return 0 if all(not r.errors or np.isfinite(r.equity) for r in out) else 1


if __name__ == "__main__":
    raise SystemExit(main())
