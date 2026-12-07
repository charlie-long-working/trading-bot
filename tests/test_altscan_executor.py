"""Offline tests for the altscan auto-trader (fake exchange, no network, no keys)."""

import hashlib
import hmac
import tempfile
import unittest
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pandas as pd

from altscan.executor import Executor, TradeCfg
from altscan.screener import Levels
from altscan.store import Store
from exchange.binance_um import BinanceUM, BinanceUMError, _fmt, round_price

NOW = pd.Timestamp("2026-12-08 03:00", tz="UTC")


class FakeUM:
    demo = True

    def __init__(self, equity=1000.0, hedge=False, fail_sl=False, fill=None):
        self.eq, self.hedge, self.fail_sl, self.fill = equity, hedge, fail_sl, fill
        self.pos, self.calls, self.algo = {}, [], []

    def hedge_mode(self):
        return self.hedge

    def positions(self):
        return dict(self.pos)

    def equity_usdt(self):
        return self.eq

    def available_usdt(self):
        return self.eq

    def filters(self, symbol):
        return {"step": 1.0, "min_qty": 1.0, "max_qty": 1e9, "tick": 0.0001, "min_notional": 5.0}

    def set_isolated(self, s):
        self.calls.append(("isolated", s))

    def set_leverage(self, s, lev):
        self.calls.append(("lev", s, lev))

    def market(self, symbol, side, qty, reduce_only=False, client_id=None):
        self.calls.append(("market", symbol, side, qty, reduce_only))
        px = self.fill or 1.0
        if not reduce_only:
            self.pos[symbol] = {"amt": qty if side == "BUY" else -qty, "entry": px, "upnl": 0.0, "mark": px}
        else:
            self.pos.pop(symbol, None)
        return {"avgPrice": str(px), "executedQty": str(qty)}

    def close_order(self, symbol, kind, side, trigger, client_id=None):
        if kind == "SL" and self.fail_sl:
            raise BinanceUMError(400, -2021, "Order would immediately trigger.", "/fapi/v1/algoOrder")
        self.algo.append({"symbol": symbol, "kind": kind, "side": side, "trigger": trigger, "clientAlgoId": client_id})
        return {"algoId": len(self.algo)}

    def cancel_close_orders(self, symbol):
        self.calls.append(("cancel", symbol))
        self.algo = [a for a in self.algo if a["symbol"] != symbol]

    def open_close_orders(self, symbol=None):
        return list(self.algo)


def lv_long(entry=1.0):
    return Levels(1, entry, entry * 1.2, entry * 0.9, 72, "TP +20% / SL −10%")


def lv_short(entry=1.0):
    return Levels(-1, entry, entry * 0.9, entry * 1.05, 48, "ATR")


class ExecutorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.tmp.name) / "t.db")

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def test_size_risk_volume_and_slots(self):
        ex = Executor(FakeUM(), self.store)
        self.assertAlmostEqual(ex.size(1000, 1000, 1.0, 0.10, 1e9, 0), 100.0)      # 1% / 10% SL
        self.assertAlmostEqual(ex.size(1000, 1000, 1.0, 0.02, 1e9, 0), 500.0)      # 1% / 2% SL
        self.assertAlmostEqual(ex.size(1000, 1000, 1.0, 0.005, 1e9, 0), 1000 * 5 / 3)  # equity × lev / slots
        self.assertAlmostEqual(ex.size(1000, 1000, 1.0, 0.10, 100_000, 0), 50.0)   # 0.05% of $100k volume
        self.assertEqual(ex.size(1000, 1000, 1.0, 0.10, 5_000, 0), 0.0)            # below min notional → skip

    def test_long_entry_places_market_then_sl_tp_anchored_to_fill(self):
        um = FakeUM(fill=1.02)
        ex = Executor(um, self.store)
        msg = ex.open(7, "AUSDT", "B", lv_long(1.0), 1e9, NOW)
        self.assertIn("LONG", msg)
        m = [c for c in um.calls if c[0] == "market"][0]
        self.assertEqual(m[2], "BUY")
        self.assertEqual(m[3], 100.0)                                              # $100 / $1.00 entry
        sl = next(a for a in um.algo if a["kind"] == "SL")
        tp = next(a for a in um.algo if a["kind"] == "TP")
        self.assertEqual((sl["side"], tp["side"]), ("SELL", "SELL"))
        self.assertAlmostEqual(sl["trigger"], round_price(1.02 * 0.9, 0.0001, up=True))
        self.assertAlmostEqual(tp["trigger"], round_price(1.02 * 1.2, 0.0001))
        t = ex.open_trades()
        self.assertEqual(len(t), 1)
        self.assertEqual(t[0]["side"], 1)

    def test_short_entry_sides(self):
        um = FakeUM()
        ex = Executor(um, self.store)
        ex.open(8, "BUSDT", "R", lv_short(1.0), 1e9, NOW)
        self.assertEqual([c for c in um.calls if c[0] == "market"][0][2], "SELL")
        sl = next(a for a in um.algo if a["kind"] == "SL")
        tp = next(a for a in um.algo if a["kind"] == "TP")
        self.assertEqual((sl["side"], tp["side"]), ("BUY", "BUY"))
        self.assertGreater(sl["trigger"], 1.0)
        self.assertLess(tp["trigger"], 1.0)

    def test_failed_stop_closes_position_immediately(self):
        um = FakeUM(fail_sl=True)
        ex = Executor(um, self.store)
        msg = ex.open(9, "CUSDT", "B", lv_long(), 1e9, NOW)
        self.assertIn("đóng lệnh ngay", msg)
        self.assertEqual(um.pos, {})
        self.assertTrue(any(c[0] == "market" and c[4] for c in um.calls))         # reduce-only close
        self.assertEqual(ex.open_trades(), [])

    def test_guards(self):
        self.assertIn("Hedge", Executor(FakeUM(hedge=True), self.store).open(1, "AUSDT", "B", lv_long(), 1e9, NOW))
        um = FakeUM()
        um.pos = {s: {"amt": 1, "entry": 1, "upnl": 0, "mark": 1} for s in ("XUSDT", "YUSDT", "ZUSDT")}
        self.assertIn("đủ 3", Executor(um, self.store).open(2, "AUSDT", "B", lv_long(), 1e9, NOW))
        um.pos = {"AUSDT": {"amt": 1, "entry": 1, "upnl": 0, "mark": 1}}
        self.assertIn("đã có vị thế", Executor(um, self.store).open(3, "AUSDT", "B", lv_long(), 1e9, NOW))

    def test_daily_loss_stops_new_entries(self):
        um = FakeUM(equity=1000)
        ex = Executor(um, self.store)
        ex.open(1, "AUSDT", "B", lv_long(), 1e9, NOW)
        um.pos.clear()
        um.eq = 960                                                               # −4% on the VN day
        self.assertIn("tạm dừng", ex.open(2, "BUSDT", "B", lv_long(), 1e9, NOW + pd.Timedelta(hours=1)))

    def test_manage_closed_by_exchange_and_time_exit(self):
        um = FakeUM()
        ex = Executor(um, self.store, TradeCfg())
        ex.open(1, "AUSDT", "B", lv_long(), 1e9, NOW)
        ex.open(2, "BUSDT", "R", lv_short(), 1e9, NOW)
        um.pos.pop("AUSDT")                                                       # TP/SL hit on the exchange
        lines = ex.manage(NOW + pd.Timedelta(hours=2))
        self.assertTrue(any("AUSDT" in x for x in lines))
        self.assertIn(("cancel", "AUSDT"), um.calls)
        self.assertEqual([t["symbol"] for t in ex.open_trades()], ["BUSDT"])
        lines = ex.manage(NOW + pd.Timedelta(hours=48))                           # short hold 48h → time exit
        self.assertTrue(any("hết 48h" in x for x in lines))
        self.assertEqual(ex.open_trades(), [])
        self.assertNotIn("BUSDT", um.pos)


class ClientTests(unittest.TestCase):
    def test_fmt_and_rounding(self):
        self.assertEqual(_fmt(123.456789, 0.001), "123.456")
        self.assertEqual(_fmt(5, 1), "5")
        self.assertEqual(round_price(0.123456, 0.0001), 0.1234)
        self.assertEqual(round_price(0.123401, 0.0001, up=True), 0.1235)

    def test_signed_request_and_demo_base(self):
        seen = {}

        class Resp:
            status_code = 200

            def json(self):
                return {"dualSidePosition": False}

        class Sess:
            trust_env = True

            def request(self, method, url, headers=None, timeout=None):
                seen.update(method=method, url=url, headers=headers)
                return Resp()

        c = BinanceUM("k", "s3cret", demo=True, session=Sess())
        self.assertFalse(c.hedge_mode())
        u = urlparse(seen["url"])
        self.assertEqual(u.netloc, "demo-fapi.binance.com")
        q = u.query
        payload, sig = q.rsplit("&signature=", 1)
        self.assertEqual(sig, hmac.new(b"s3cret", payload.encode(), hashlib.sha256).hexdigest())
        self.assertIn("timestamp", parse_qs(payload))
        self.assertEqual(seen["headers"]["X-MBX-APIKEY"], "k")

    def test_error_code_raises(self):
        class Resp:
            status_code = 400

            def json(self):
                return {"code": -2019, "msg": "Margin is insufficient."}

        class Sess:
            def request(self, *a, **k):
                return Resp()

        c = BinanceUM("k", "s", demo=True, session=Sess())
        with self.assertRaises(BinanceUMError) as cm:
            c.hedge_mode()
        self.assertEqual(cm.exception.code, -2019)

    def test_missing_keys(self):
        with self.assertRaises(ValueError):
            BinanceUM("", "", demo=True)


if __name__ == "__main__":
    unittest.main()
