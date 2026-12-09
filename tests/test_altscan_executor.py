"""Offline tests for the altscan auto-trader (fake exchange, no network, no keys)."""

import hashlib
import hmac
import tempfile
import unittest
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pandas as pd

from altscan.executor import Executor, TradeCfg

TC1 = TradeCfg(risk_pct=1.0, max_positions=3, daily_loss_pct=3.0, notional_pct=None, fixed_notional_usdt=None,
               margin_mode="isolated")   # numbers below were worked out at 1% risk; the live default is checked separately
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
        ex = Executor(FakeUM(), self.store, TC1)
        self.assertAlmostEqual(ex.size(1000, 1000, 1.0, 0.10, 1e9, 0), 100.0)      # 1% / 10% SL
        self.assertAlmostEqual(ex.size(1000, 1000, 1.0, 0.02, 1e9, 0), 500.0)      # 1% / 2% SL
        self.assertAlmostEqual(ex.size(1000, 1000, 1.0, 0.005, 1e9, 0), 1000 * 5 / 3)  # equity × lev / slots
        self.assertAlmostEqual(ex.size(1000, 1000, 1.0, 0.10, 100_000, 0), 50.0)   # 0.05% of $100k volume
        self.assertEqual(ex.size(1000, 1000, 1.0, 0.10, 5_000, 0), 0.0)            # below min notional → skip

    def test_long_entry_places_market_then_sl_tp_anchored_to_fill(self):
        um = FakeUM(fill=1.02)
        ex = Executor(um, self.store, TC1)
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
        ex = Executor(um, self.store, TC1)
        ex.open(8, "BUSDT", "R", lv_short(1.0), 1e9, NOW)
        self.assertEqual([c for c in um.calls if c[0] == "market"][0][2], "SELL")
        sl = next(a for a in um.algo if a["kind"] == "SL")
        tp = next(a for a in um.algo if a["kind"] == "TP")
        self.assertEqual((sl["side"], tp["side"]), ("BUY", "BUY"))
        self.assertGreater(sl["trigger"], 1.0)
        self.assertLess(tp["trigger"], 1.0)

    def test_failed_stop_closes_position_immediately(self):
        um = FakeUM(fail_sl=True)
        ex = Executor(um, self.store, TC1)
        msg = ex.open(9, "CUSDT", "B", lv_long(), 1e9, NOW)
        self.assertIn("đóng lệnh ngay", msg)
        self.assertEqual(um.pos, {})
        self.assertTrue(any(c[0] == "market" and c[4] for c in um.calls))         # reduce-only close
        self.assertEqual(ex.open_trades(), [])

    def test_guards(self):
        self.assertIn("Hedge", Executor(FakeUM(hedge=True), self.store, TC1).open(1, "AUSDT", "B", lv_long(), 1e9, NOW))
        um = FakeUM()
        um.pos = {s: {"amt": 1, "entry": 1, "upnl": 0, "mark": 1} for s in ("XUSDT", "YUSDT", "ZUSDT")}
        ex = Executor(um, self.store, TC1)
        self.assertIn("✅", ex.open(2, "AUSDT", "B", lv_long(), 1e9, NOW))       # manual positions don't count
        for i, sym in enumerate(("BUSDT", "CUSDT"), 10):
            ex.open(i, sym, "D", lv_short(), 1e9, NOW)
        self.assertEqual(len(ex.open_trades()), 3)
        self.assertIn("bot đã đủ 3", ex.open(20, "DUSDT", "Q", lv_long(), 1e9, NOW))
        um.pos = {"AUSDT": {"amt": 1, "entry": 1, "upnl": 0, "mark": 1}}
        self.assertIn("đã có vị thế", Executor(um, self.store, TC1).open(3, "AUSDT", "B", lv_long(), 1e9, NOW))

    def test_daily_loss_stops_new_entries(self):
        um = FakeUM(equity=1000)
        ex = Executor(um, self.store, TC1)
        ex.open(1, "AUSDT", "B", lv_long(), 1e9, NOW)
        um.pos.clear()
        um.eq = 960                                                               # −4% on the VN day
        self.assertIn("tạm dừng", ex.open(2, "BUSDT", "B", lv_long(), 1e9, NOW + pd.Timedelta(hours=1)))

    def test_manage_closed_by_exchange_and_time_exit(self):
        um = FakeUM()
        ex = Executor(um, self.store, TC1)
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


class PnLTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.tmp.name) / "p.db")

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def test_close_reports_realized_pnl_when_booked(self):
        um = FakeUM()
        um.booked = {}
        um.closed_pnl = lambda sym, since: um.booked.get(sym)
        ex = Executor(um, self.store, TC1)
        ex.open(1, "AUSDT", "B", lv_long(), 1e9, NOW)
        um.pos.pop("AUSDT")                                                       # TP hit on the exchange
        self.assertEqual(ex.manage(NOW + pd.Timedelta(minutes=15)), [])          # not booked yet → wait
        um.booked["AUSDT"] = {"pnl": 20.0, "exit": 1.2}
        lines = ex.manage(NOW + pd.Timedelta(minutes=30))
        self.assertEqual(len(lines), 1)
        self.assertIn("AUSDT LONG chốt lời: +20.00 USDT (+2.0R)", lines[0])
        self.assertIn("1 → 1.2", lines[0])
        self.assertEqual(ex.manage(NOW + pd.Timedelta(minutes=45)), [])          # reported once
        rep = ex.daily_report(NOW + pd.Timedelta(days=1))                         # report of the previous VN day
        self.assertIn("đóng 1 · thắng 1 / thua 0 · <b>+20.00 USDT</b>", rep)
        self.assertIn("Lũy kế 1 lệnh · thắng 100% · <b>+20.00 USDT</b>", rep)

    def test_loss_and_give_up_after_wait(self):
        um = FakeUM()
        um.closed_pnl = lambda sym, since: None
        ex = Executor(um, self.store, TC1)
        ex.open(1, "BUSDT", "R", lv_short(), 1e9, NOW)
        um.pos.pop("BUSDT")
        self.assertEqual(ex.manage(NOW + pd.Timedelta(minutes=15)), [])
        lines = ex.manage(NOW + pd.Timedelta(hours=3))
        self.assertIn("xem trên sàn", lines[0])
        um.closed_pnl = lambda sym, since: {"pnl": -10.2, "exit": 1.05}
        ex.open(2, "CUSDT", "R", lv_short(), 1e9, NOW + pd.Timedelta(hours=3))
        um.pos.pop("CUSDT")
        line = ex.manage(NOW + pd.Timedelta(hours=4))[0]
        self.assertIn("🔴 CUSDT SHORT cắt lỗ: -10.20 USDT", line)

    def test_daily_report_none_without_trades_and_shows_open(self):
        um = FakeUM()
        ex = Executor(um, self.store, TC1)
        self.assertIsNone(ex.daily_report(NOW))
        ex.open(1, "AUSDT", "B", lv_long(), 1e9, NOW)
        um.pos["AUSDT"]["upnl"] = -3.0
        rep = ex.daily_report(NOW + pd.Timedelta(days=1))
        self.assertIn("Đang mở 1: A · chưa chốt -3.00 USDT", rep)
        self.assertIn("Vốn hiện tại <b>1,000.00</b> USDT", rep)
        self.assertIn("Vào 1 lệnh", rep)

    def test_old_trades_table_is_migrated(self):
        self.store.db.executescript("""CREATE TABLE trades (id INTEGER PRIMARY KEY AUTOINCREMENT, signal_id INTEGER,
            mode TEXT NOT NULL, symbol TEXT NOT NULL, kind TEXT, side INTEGER NOT NULL, qty REAL NOT NULL,
            entry REAL NOT NULL, tp REAL, sl REAL, notional REAL, risk_usdt REAL, opened TEXT NOT NULL, hold_h INTEGER,
            status TEXT NOT NULL DEFAULT 'open', closed TEXT, exit_reason TEXT, note TEXT);
            INSERT INTO trades(mode, symbol, side, qty, entry, opened, status, closed)
            VALUES('demo', 'XUSDT', 1, 1, 1, '2026-12-01T00:00:00+00:00', 'closed', '2026-12-01T01:00:00+00:00');""")
        ex = Executor(FakeUM(), self.store, TradeCfg())
        self.assertEqual(ex.manage(NOW), [])                                      # old closed rows not re-reported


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


class OKXTests(unittest.TestCase):
    INST = [{"instId": "PEPE-USDT-SWAP", "settleCcy": "USDT", "state": "live", "ctVal": "10000000",
             "lotSz": "0.1", "minSz": "0.1", "tickSz": "0.0000001", "maxMktSz": "1000000"},
            {"instId": "ONE-USDT-SWAP", "settleCcy": "USDT", "state": "live", "ctVal": "100",
             "lotSz": "1", "minSz": "1", "tickSz": "0.000001", "maxMktSz": "100000"}]

    def _client(self, routes):
        import json as _json
        from exchange.okx_swap import OKXSwap
        sent = []

        class Resp:
            def __init__(self, data, status=200):
                self.status_code, self._d = status, data

            def json(self):
                return self._d

        class Sess:
            trust_env = True

            def request(self, method, url, data=None, headers=None, timeout=None):
                sent.append({"method": method, "url": url, "body": _json.loads(data) if data else None, "headers": headers})
                for (m, frag), payload in routes.items():
                    if m == method and frag in url:
                        return Resp({"code": "0", "data": payload})
                return Resp({"code": "0", "data": []})

            def get(self, url, timeout=None):
                return Resp({"symbols": [{"symbol": "1000PEPEUSDT", "quoteAsset": "USDT", "contractType": "PERPETUAL"},
                                         {"symbol": "ONEUSDT", "quoteAsset": "USDT", "contractType": "PERPETUAL"}]})

        c = OKXSwap("k", "s", "p", demo=True, session=Sess())
        return c, sent

    def test_symbol_mapping_and_units(self):
        from exchange.okx_swap import binance_to_okx
        self.assertEqual(binance_to_okx("1000PEPEUSDT"), ("PEPE-USDT-SWAP", 1000.0))
        self.assertEqual(binance_to_okx("ONEUSDT"), ("ONE-USDT-SWAP", 1.0))
        c, _ = self._client({("GET", "instruments"): self.INST})
        self.assertTrue(c.supports("1000PEPEUSDT"))
        self.assertFalse(c.supports("BLESSUSDT"))
        f = c.filters("1000PEPEUSDT")                          # 0.1 contract × 1e7 PEPE / 1000 = 1000 units
        self.assertAlmostEqual(f["step"], 1000.0)
        self.assertAlmostEqual(f["tick"], 0.0001)

    def test_market_order_and_fill_in_binance_units(self):
        c, sent = self._client({("GET", "instruments"): self.INST,
                                ("POST", "/trade/order"): [{"ordId": "1", "sCode": "0"}],
                                ("GET", "/trade/order"): [{"avgPx": "0.00001", "accFillSz": "2"}]})
        r = c.market("1000PEPEUSDT", "BUY", 2000.0, client_id="as7")
        body = next(x for x in sent if x["method"] == "POST")["body"]
        self.assertEqual(body, {"instId": "PEPE-USDT-SWAP", "tdMode": "isolated", "side": "buy",
                                "ordType": "market", "sz": "0.2", "clOrdId": "as7"})
        self.assertAlmostEqual(float(r["avgPrice"]), 0.01)       # per 1000 PEPE
        self.assertAlmostEqual(float(r["executedQty"]), 20000.0)  # 2 contracts × 1e7 / 1000
        h = sent[-1]["headers"]
        self.assertEqual(h["x-simulated-trading"], "1")
        self.assertIn("OK-ACCESS-SIGN", h)

    def test_stop_order_body_and_positions(self):
        c, sent = self._client({("GET", "instruments"): self.INST,
                                ("GET", "/account/positions"): [{"instId": "ONE-USDT-SWAP", "pos": "-5", "avgPx": "0.01",
                                                                 "upl": "-1", "markPx": "0.011", "posSide": "net"}],
                                ("POST", "order-algo"): [{"algoId": "9", "sCode": "0"}]})
        self.assertEqual(c.positions()["ONEUSDT"]["amt"], -500.0)
        c.close_order("ONEUSDT", "SL", "BUY", 0.0105, client_id="as7sl")
        body = next(x for x in sent if x["method"] == "POST")["body"]
        self.assertEqual(body["slTriggerPx"], "0.0105")
        self.assertEqual(body["sz"], "5")
        self.assertTrue(body["reduceOnly"])
        self.assertEqual(body["slTriggerPxType"], "mark")

    def test_executor_skips_coin_missing_on_okx(self):
        c, _ = self._client({("GET", "instruments"): self.INST})
        with tempfile.TemporaryDirectory() as d:
            st = Store(Path(d) / "o.db")
            ex = Executor(c, st)
            self.assertEqual(ex.mode, "okx-demo")
            self.assertIn("không có trên OKX", ex.open(1, "BLESSUSDT", "B", lv_long(), 1e9, NOW))
            st.close()

    def test_positions_history_sum_since_open(self):
        c, sent = self._client({("GET", "instruments"): self.INST,
                                ("GET", "positions-history"): [
                                    {"instId": "PEPE-USDT-SWAP", "uTime": "2000", "realizedPnl": "-1.5", "closeAvgPx": "0.0000121"},
                                    {"instId": "PEPE-USDT-SWAP", "uTime": "500", "realizedPnl": "9", "closeAvgPx": "0.00001"}]})
        r = c.closed_pnl("1000PEPEUSDT", 1000)
        self.assertEqual(r["pnl"], -1.5)
        self.assertAlmostEqual(r["exit"], 0.0121)
        self.assertIn("instId=PEPE-USDT-SWAP", next(x for x in sent if "positions-history" in x["url"])["url"])
        self.assertIsNone(c.closed_pnl("1000PEPEUSDT", 5000))


class TradeCfgDefaultsTest(unittest.TestCase):
    def test_live_defaults(self):
        tc = TradeCfg()
        self.assertEqual((tc.risk_pct, tc.max_positions, tc.max_leverage, tc.daily_loss_pct), (2.0, 6, 5, 10.0))
        self.assertEqual((tc.notional_pct, tc.fixed_notional_usdt, tc.margin_mode), (25.0, None, "cross"))


class CrossFake(FakeUM):
    def set_cross(self, s):
        self.calls.append(("cross", s))


class FixedSizeCrossTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.tmp.name) / "t.db")

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def test_25pct_of_equity_regardless_of_stop_and_capped_by_volume(self):
        ex = Executor(FakeUM(), self.store, TradeCfg())
        self.assertAlmostEqual(ex.size(1000, 1000, 1.0, 0.10, 1e9, 0), 250.0)
        self.assertAlmostEqual(ex.size(2000, 2000, 1.0, 0.02, 1e9, 0), 500.0)          # compounding
        self.assertAlmostEqual(ex.size(1000, 1000, 1.0, 0.10, 400_000, 0), 200.0)   # 0.05% of $400k volume

    def test_fixed_500_when_pct_off(self):
        ex = Executor(FakeUM(), self.store, TradeCfg(notional_pct=None, fixed_notional_usdt=500.0))
        self.assertAlmostEqual(ex.size(1000, 1000, 1.0, 0.02, 1e9, 0), 500.0)
        self.assertAlmostEqual(ex.size(500, 500, 1.0, 0.10, 1e9, 0), 500 * 5 / 6)   # equity × lev / 6 slots

    def test_cross_margin_on_binance_like_client(self):
        um = CrossFake()
        Executor(um, self.store, TradeCfg()).open(1, "AUSDT", "B", lv_long(1.0), 1e9, NOW)
        self.assertIn(("cross", "AUSDT"), um.calls)
        self.assertNotIn(("isolated", "AUSDT"), um.calls)
        self.assertEqual([c for c in um.calls if c[0] == "market"][0][3], 250.0)

    def test_client_without_cross_stays_isolated(self):
        um = FakeUM()
        Executor(um, self.store, TradeCfg()).open(1, "AUSDT", "B", lv_long(1.0), 1e9, NOW)
        self.assertIn(("isolated", "AUSDT"), um.calls)

    def test_binance_set_cross_request_and_no_change_is_ok(self):
        seen = []

        class Resp:
            def __init__(self, code):
                self.status_code = 200 if code is None else 400
                self.code = code

            def json(self):
                return {} if self.code is None else {"code": self.code, "msg": "No need to change margin type."}

        class Sess:
            codes = [None, -4046]

            def request(self, method, url, headers=None, timeout=None):
                seen.append((method, url))
                return Resp(self.codes.pop(0))

        c = BinanceUM("k", "s", demo=True, session=Sess())
        c.set_cross("AUSDT")
        c.set_cross("AUSDT")                       # -4046 swallowed
        q = parse_qs(urlparse(seen[0][1]).query)
        self.assertEqual((seen[0][0], q["marginType"], q["symbol"]), ("POST", ["CROSSED"], ["AUSDT"]))
