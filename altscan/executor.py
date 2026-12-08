"""
Auto-trading of altscan alerts on Binance USD-M futures (off by default).

    ALTSCAN_TRADE=demo  BINANCE_DEMO_API_KEY=…  BINANCE_DEMO_API_SECRET=…   # Demo Trading (fake money)
    ALTSCAN_TRADE=live  BINANCE_API_KEY=…       BINANCE_API_SECRET=…        # real money
    ALTSCAN_TRADE=okx-demo  OKX_DEMO_API_KEY=… OKX_DEMO_API_SECRET=… OKX_DEMO_PASSPHRASE=…
    ALTSCAN_TRADE=okx-live  OKX_API_KEY=…      OKX_API_SECRET=…      OKX_PASSPHRASE=…
Signals always come from Binance data; on OKX only coins listed there are traded (others: alert only).

Per alert (long kinds that passed the screener gate, short "R"):
  size     notional = equity × risk_pct / SL distance           (lose ≈ risk_pct of equity at the stop)
           capped by max_vol_frac × 24h quote volume (thin coins get smaller orders), by equity × max_leverage
           / max_positions, and by available margin; skipped below the exchange min notional.
  entry    MARKET order, then SL (STOP_MARKET) and TP (TAKE_PROFIT_MARKET) as close-position algo orders on the
           exchange, at the alert's % distances re-anchored to the actual fill. If the SL cannot be placed the
           position is closed at market straight away.
  exits    TP/SL on the exchange; time exit at hold_h by a reduce-only MARKET; leftover TP/SL of a closed
           position are cancelled each cycle.
Guards: one-way mode only, max_positions, no second position on the same coin, no new entries after
daily_loss_pct equity drawdown in the VN day, isolated margin, leverage max_leverage.
"""

from __future__ import annotations

import logging
import math
import os
from dataclasses import dataclass
from typing import Dict, List, Optional

import pandas as pd

from altscan.screener import Levels
from altscan.store import Store, _iso
from exchange.binance_um import BinanceUM, BinanceUMError, round_price

log = logging.getLogger("altscan")

TRADES_SCHEMA = """
CREATE TABLE IF NOT EXISTS trades (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    signal_id INTEGER, mode TEXT NOT NULL, symbol TEXT NOT NULL, kind TEXT, side INTEGER NOT NULL,
    qty REAL NOT NULL, entry REAL NOT NULL, tp REAL, sl REAL, notional REAL, risk_usdt REAL,
    opened TEXT NOT NULL, hold_h INTEGER, status TEXT NOT NULL DEFAULT 'open',   -- open | closed | error
    closed TEXT, exit_reason TEXT, note TEXT,
    pnl REAL, exit_px REAL, settled INTEGER NOT NULL DEFAULT 0   -- settled: PnL reported to Telegram
);
"""


@dataclass(frozen=True)
class TradeCfg:
    risk_pct: float = 1.0            # % equity lost if the SL is hit
    max_positions: int = 3
    max_leverage: int = 5
    max_vol_frac: float = 0.0005     # notional ≤ this × 24h quote volume
    daily_loss_pct: float = 3.0      # no new entries after this equity drawdown in the VN day
    min_notional_usdt: float = 6.0


def from_env() -> Optional[BinanceUM]:
    """Reads ALTSCAN_TRADE + keys from the environment or the repo .env (chmod 600 on the VPS)."""
    import notify.telegram  # noqa: F401 — loads <repo>/.env into os.environ without overriding
    mode = os.environ.get("ALTSCAN_TRADE", "off").lower()
    if mode in ("okx-demo", "okx-live"):
        from exchange.okx_swap import OKXSwap
        pre = "OKX_DEMO_" if mode == "okx-demo" else "OKX_"
        return OKXSwap(os.environ.get(pre + "API_KEY", ""), os.environ.get(pre + "API_SECRET", ""),
                       os.environ.get(pre + "PASSPHRASE", ""), demo=mode == "okx-demo")
    if mode == "demo":
        return BinanceUM(os.environ.get("BINANCE_DEMO_API_KEY", ""), os.environ.get("BINANCE_DEMO_API_SECRET", ""), demo=True)
    if mode == "live":
        return BinanceUM(os.environ.get("BINANCE_API_KEY", ""), os.environ.get("BINANCE_API_SECRET", ""), demo=False)
    return None


class Executor:
    def __init__(self, client: BinanceUM, store: Store, tc: TradeCfg = TradeCfg()):
        self.c, self.store, self.tc = client, store, tc
        venue = getattr(client, "venue", "binance")
        self.mode = ("demo" if client.demo else "live") if venue == "binance" else f"{venue}-{'demo' if client.demo else 'live'}"
        store.db.executescript(TRADES_SCHEMA)
        cols = {r[1] for r in store.db.execute("PRAGMA table_info(trades)")}
        for col, typ in (("pnl", "REAL"), ("exit_px", "REAL"), ("settled", "INTEGER NOT NULL DEFAULT 0")):
            if col not in cols:                                   # DBs created before PnL reporting
                store.db.execute(f"ALTER TABLE trades ADD COLUMN {col} {typ}")
                if col == "settled":
                    store.db.execute("UPDATE trades SET settled=1 WHERE status!='open'")
        store.db.commit()

    # ------------------------------------------------------------------ helpers
    def open_trades(self) -> List[dict]:
        rows = self.store.db.execute("SELECT * FROM trades WHERE status='open' AND mode=?", (self.mode,)).fetchall()
        return [dict(r) for r in rows]

    def _day_guard(self, equity: float, now: pd.Timestamp) -> bool:
        """True = new entries allowed. Day start equity stored per VN day."""
        day = (now.tz_convert("Asia/Ho_Chi_Minh")).strftime("%Y-%m-%d")
        key = f"trade_day_start_{self.mode}_{day}"
        start = self.store.get(key)
        if start is None:
            self.store.set(key, str(equity))
            return True
        return equity >= float(start) * (1 - self.tc.daily_loss_pct / 100)

    def size(self, equity: float, available: float, entry: float, sl_dist: float, qv24: float,
             n_open: int) -> float:
        """Notional in USDT (0 = skip)."""
        if sl_dist <= 0 or equity <= 0:
            return 0.0
        notional = equity * self.tc.risk_pct / 100 / sl_dist
        caps = [equity * self.tc.max_leverage / self.tc.max_positions,
                available * self.tc.max_leverage * 0.9]
        if qv24 and not math.isnan(qv24):
            caps.append(qv24 * self.tc.max_vol_frac)
        notional = min([notional] + caps)
        return notional if notional >= self.tc.min_notional_usdt else 0.0

    # ------------------------------------------------------------------ entry
    def open(self, signal_id: int, symbol: str, kind: str, lv: Levels, qv24: float, now: pd.Timestamp) -> str:
        """Place one trade. Returns a short Vietnamese status line for Telegram/log."""
        try:
            if hasattr(self.c, "supports") and not self.c.supports(symbol):
                return f"⏭ {symbol}: không có trên {getattr(self.c, 'venue', 'sàn').upper()}, chỉ báo tin"
            if self.c.hedge_mode():
                return "⛔ tài khoản đang ở Hedge Mode, bot chỉ chạy One-way"
            pos = self.c.positions()
            if symbol in pos:
                return f"⏭ {symbol}: đã có vị thế"
            n_open = len(pos)
            if n_open >= self.tc.max_positions:
                return f"⏭ {symbol}: đủ {self.tc.max_positions} lệnh mở"
            equity, avail = self.c.equity_usdt(), self.c.available_usdt()
            if not self._day_guard(equity, now):
                return f"⏸ {symbol}: đã lỗ ≥ {self.tc.daily_loss_pct:g}% trong ngày, tạm dừng vào lệnh"
            sl_dist = abs(lv.sl / lv.entry - 1)
            tp_dist = abs(lv.tp / lv.entry - 1)
            notional = self.size(equity, avail, lv.entry, sl_dist, qv24, n_open)
            f = self.c.filters(symbol)
            qty = math.floor(notional / lv.entry / f["step"] + 1e-9) * f["step"]
            qty = min(qty, f["max_qty"])
            if notional <= 0 or qty < f["min_qty"] or qty * lv.entry < max(f["min_notional"], self.tc.min_notional_usdt):
                return f"⏭ {symbol}: khối lượng quá nhỏ (vốn/thanh khoản)"
            lev = max(1, min(self.tc.max_leverage, math.ceil(notional / max(avail, 1e-9) * 1.1)))
            self.c.set_isolated(symbol)
            self.c.set_leverage(symbol, lev)
            side, close_side = ("BUY", "SELL") if lv.side > 0 else ("SELL", "BUY")
            cid = f"as{signal_id}"
            o = self.c.market(symbol, side, qty, client_id=cid)
            fill = float(o.get("avgPrice") or 0) or lv.entry
            filled = float(o.get("executedQty") or qty)
            if lv.side > 0:
                sl, tp = fill * (1 - sl_dist), fill * (1 + tp_dist)
                sl, tp = round_price(sl, f["tick"], up=True), round_price(tp, f["tick"])
            else:
                sl, tp = fill * (1 + sl_dist), fill * (1 - tp_dist)
                sl, tp = round_price(sl, f["tick"]), round_price(tp, f["tick"], up=True)
            try:
                self.c.close_order(symbol, "SL", close_side, sl, client_id=f"{cid}sl")
            except BinanceUMError as e:
                log.error("SL failed %s: %s → closing at market", symbol, e)
                self.c.market(symbol, close_side, filled, reduce_only=True, client_id=f"{cid}x")
                self._record(signal_id, symbol, kind, lv, filled, fill, tp, sl, notional, equity, now,
                             status="error", note=f"SL lỗi: {e.msg}")
                return f"⚠️ {symbol}: đặt SL lỗi ({e.msg}), đã đóng lệnh ngay"
            note = ""
            try:
                self.c.close_order(symbol, "TP", close_side, tp, client_id=f"{cid}tp")
            except BinanceUMError as e:
                note = f"TP lỗi: {e.msg}"
                log.error("TP failed %s: %s (SL is in place)", symbol, e)
            self._record(signal_id, symbol, kind, lv, filled, fill, tp, sl, filled * fill, equity, now, note=note)
            side_vn = "LONG" if lv.side > 0 else "SHORT"
            return (f"✅ {'DEMO ' if self.c.demo else ''}{side_vn} {symbol} {filled:g} @ {fill:g} "
                    f"(${filled * fill:,.0f}, x{lev}) · TP {tp:g} · SL {sl:g}"
                    + (f" · ⚠️ {note}" if note else ""))
        except BinanceUMError as e:
            log.error("trade %s: %s", symbol, e)
            return f"⚠️ {symbol}: lỗi sàn {e.code} {e.msg}"

    def _record(self, signal_id, symbol, kind, lv, qty, entry, tp, sl, notional, equity, now,
                status="open", note=""):
        self.store.db.execute(
            "INSERT INTO trades(signal_id, mode, symbol, kind, side, qty, entry, tp, sl, notional, risk_usdt, opened,"
            " hold_h, status, note) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (signal_id, self.mode, symbol, kind, lv.side, qty, entry, tp, sl, notional,
             equity * self.tc.risk_pct / 100, _iso(now), lv.hold_h, status, note))
        self.store.db.commit()

    # ------------------------------------------------------------------ every cycle
    def manage(self, now: pd.Timestamp) -> List[str]:
        """Time exits, mark trades closed by TP/SL, cancel leftover TP/SL. Returns Telegram lines."""
        out: List[str] = []
        try:
            pos = self.c.positions()
        except BinanceUMError as e:
            log.error("positions: %s", e)
            return out
        for t in self.open_trades():
            sym = t["symbol"]
            p = pos.get(sym)
            if p is None or (p["amt"] > 0) != (t["side"] > 0):
                self._close_row(t["id"], now, "tp/sl")
                self._cancel(sym)
                continue
            if now - pd.Timestamp(t["opened"]) >= pd.Timedelta(hours=int(t["hold_h"] or 72)):
                try:
                    self.c.market(sym, "SELL" if p["amt"] > 0 else "BUY", abs(p["amt"]), reduce_only=True,
                                  client_id=f"as{t['signal_id']}t")
                    self._cancel(sym)
                    self._close_row(t["id"], now, "time")
                except BinanceUMError as e:
                    out.append(f"⚠️ {sym}: đóng lệnh hết giờ lỗi {e.msg}")
        # TP/SL left behind on coins with no position
        try:
            for o in self.c.open_close_orders():
                if o.get("symbol") not in pos and str(o.get("clientAlgoId", "")).startswith("as"):
                    self._cancel(o["symbol"])
        except BinanceUMError as e:
            log.warning("open algo orders: %s", e)
        return out + self.settle(now)

    # ------------------------------------------------------------------ PnL
    SETTLE_WAIT = pd.Timedelta(hours=2)   # give up waiting for the exchange's PnL record after this

    def settle(self, now: pd.Timestamp) -> List[str]:
        """One Telegram line per closed trade, with realized PnL (fees + funding) once the exchange books it."""
        out: List[str] = []
        rows = self.store.db.execute("SELECT * FROM trades WHERE status='closed' AND settled=0 AND mode=? ORDER BY id",
                                     (self.mode,)).fetchall()
        for t in map(dict, rows):
            res = None
            if hasattr(self.c, "closed_pnl"):
                try:
                    res = self.c.closed_pnl(t["symbol"], int(pd.Timestamp(t["opened"]).timestamp() * 1000))
                except BinanceUMError as e:
                    log.warning("closed pnl %s: %s", t["symbol"], e)
                if res is None and now - pd.Timestamp(t["closed"]) < self.SETTLE_WAIT:
                    continue                                      # not booked yet: retry next cycle
            pnl = None if res is None else res["pnl"]
            self.store.db.execute("UPDATE trades SET pnl=?, exit_px=?, settled=1 WHERE id=?",
                                  (pnl, None if res is None else res.get("exit"), t["id"]))
            self.store.db.commit()
            out.append(self._close_line(t, pnl, None if res is None else res.get("exit")))
        return out

    def _close_line(self, t: dict, pnl: Optional[float], exit_px: Optional[float]) -> str:
        side = "LONG" if t["side"] > 0 else "SHORT"
        if t["exit_reason"] == "time":
            why = f"hết {t['hold_h']}h"
        elif pnl is None:
            why = "đóng trên sàn (TP/SL)"
        else:
            why = "chốt lời" if pnl >= 0 else "cắt lỗ"
        if pnl is None:
            return f"🏁 {t['symbol']} {side}: {why} · PnL: xem trên sàn"
        r = f" ({pnl / t['risk_usdt']:+.1f}R)" if t.get("risk_usdt") else ""
        px = f" · {t['entry']:g} → {exit_px:g}" if exit_px else ""
        total, n = self.store.db.execute("SELECT COALESCE(SUM(pnl),0), COUNT(pnl) FROM trades WHERE mode=?",
                                         (self.mode,)).fetchone()
        return (f"{'🟢' if pnl >= 0 else '🔴'} {t['symbol']} {side} {why}: {pnl:+.2f} USDT{r}{px}"
                f" · lũy kế {total:+.2f} USDT / {n} lệnh")

    def daily_report(self, now: pd.Timestamp, hours: int = 24) -> Optional[str]:
        """Plain-text PnL summary (None when the bot has never traded in this mode)."""
        db = self.store.db
        if db.execute("SELECT COUNT(*) FROM trades WHERE mode=?", (self.mode,)).fetchone()[0] == 0:
            return None
        since = _iso(now - pd.Timedelta(hours=hours))
        day = [dict(r) for r in db.execute("SELECT * FROM trades WHERE mode=? AND status='closed' AND closed>=?",
                                            (self.mode, since))]
        got = [t["pnl"] for t in day if t["pnl"] is not None]
        wins = sum(1 for x in got if x > 0)
        lines = [f"📊 PnL bot ({self.mode}) {hours}h qua"]
        if day:
            lines.append(f"Đã đóng: {len(day)} lệnh · thắng {wins}/{len(got)} · {sum(got):+.2f} USDT"
                         + (f" (thiếu PnL {len(day) - len(got)} lệnh)" if len(got) < len(day) else ""))
            best = sorted((t for t in day if t["pnl"] is not None), key=lambda t: t["pnl"])
            if best:
                lines.append(f"Tốt nhất {best[-1]['symbol']} {best[-1]['pnl']:+.2f} · tệ nhất {best[0]['symbol']} {best[0]['pnl']:+.2f}")
        else:
            lines.append("Đã đóng: 0 lệnh")
        try:
            pos = self.c.positions()
            opened = [t for t in self.open_trades() if t["symbol"] in pos]
            if opened:
                upnl = sum(pos[t["symbol"]]["upnl"] for t in opened)
                lines.append(f"Đang mở: {len(opened)} lệnh ({', '.join(t['symbol'] for t in opened)}) · chưa chốt {upnl:+.2f} USDT")
            else:
                lines.append("Đang mở: 0 lệnh")
            lines.append(f"Vốn: {self.c.equity_usdt():,.2f} USDT")
        except BinanceUMError as e:
            lines.append(f"⚠️ không đọc được tài khoản: {e.msg}")
        total, n, w = db.execute("SELECT COALESCE(SUM(pnl),0), COUNT(pnl), COALESCE(SUM(pnl>0),0) FROM trades WHERE mode=?",
                                 (self.mode,)).fetchone()
        if n:
            lines.append(f"Lũy kế: {n} lệnh · thắng {w / n:.0%} · {total:+.2f} USDT")
        return "\n".join(lines)

    def _cancel(self, symbol: str) -> None:
        try:
            self.c.cancel_close_orders(symbol)
        except BinanceUMError as e:
            log.warning("cancel algo %s: %s", symbol, e)

    def _close_row(self, tid: int, now: pd.Timestamp, reason: str) -> None:
        self.store.db.execute("UPDATE trades SET status='closed', closed=?, exit_reason=? WHERE id=?",
                              (_iso(now), reason, tid))
        self.store.db.commit()


def main(argv=None) -> int:
    """`python -m altscan.executor --check`: verify keys and account setup without placing any order."""
    import argparse
    ap = argparse.ArgumentParser(description="altscan auto-trading: read-only account check")
    ap.add_argument("--check", action="store_true")
    ap.parse_args(argv)
    c = from_env()
    if c is None:
        print("ALTSCAN_TRADE chưa bật (off)")
        return 1
    venue = getattr(c, "venue", "binance")
    print(f"sàn: {venue} · {'DEMO' if c.demo else 'TIỀN THẬT'}")
    try:
        print(f"chế độ vị thế: {'HEDGE (cần đổi sang one-way/net)' if c.hedge_mode() else 'one-way OK'}")
        print(f"vốn USDT: {c.equity_usdt():.2f} · khả dụng {c.available_usdt():.2f}")
        print(f"vị thế đang mở: {list(c.positions()) or 'không'}")
    except BinanceUMError as e:
        print(f"LỖI: {e}")
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
