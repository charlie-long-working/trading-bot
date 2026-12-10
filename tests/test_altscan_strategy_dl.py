"""Short D + long ép short (Q), 2026-12-10: masks, levels, tracker params, USDT.D proxy, /chienluoc."""

import sqlite3
import unittest

import numpy as np
import pandas as pd

from altscan.config import CFG


def table():
    return pd.DataFrame({
        "close": [1.0, 2.0, 3.0, 4.0, 5.0], "atr_4h": [0.05] * 5,
        "ls_acc": [2.0, 1.4, 0.7, 0.9, np.nan], "oi_usd": [5e6, 5e6, 5e6, 5e6, 5e6],
        "chg_24h": [10.0] * 5, "chg_168h": [20.0] * 5, "funding": [0.0001] * 5, "rsi_4h": [70.0] * 5,
        "tags": [""] * 5, "qv24": [1e7] * 5,
    }, index=["AUSDT", "BUSDT", "CUSDT", "DUSDT", "EUSDT"])


class MaskTests(unittest.TestCase):
    def test_short_d_weak_by_alt7d_or_usdtd(self):
        from altscan.screener import fade_mask
        t, hot = table(), pd.Series(True, index=table().index)
        self.assertEqual(fade_mask(t, hot, -1.0, CFG).tolist(), [True, False, False, False, False])  # L/S ≥ 1.5
        self.assertFalse(fade_mask(t, hot, 2.0, CFG, usdtd_30d=-1.0).any())      # alt strong, USDT.D falling
        self.assertTrue(fade_mask(t, hot, 2.0, CFG, usdtd_30d=0.5)["AUSDT"])     # alt strong but USDT.D rising
        self.assertFalse(fade_mask(t, hot, 2.0, CFG, usdtd_30d=None).any())       # USDT.D unknown → alt7d only

    def test_long_q_needs_strong_alts_btc_above_sma50_crowd_short(self):
        from altscan.screener import squeeze_mask
        t, hot = table(), pd.Series(True, index=table().index)
        self.assertEqual(squeeze_mask(t, hot, 1.0, True, CFG).tolist(), [False, False, True, False, False])
        self.assertFalse(squeeze_mask(t, hot, 1.0, False, CFG).any())             # BTC under SMA50
        self.assertFalse(squeeze_mask(t, hot, 1.0, None, CFG).any())              # BTC state unknown
        self.assertFalse(squeeze_mask(t, hot, -1.0, True, CFG).any())             # alts weak
        t.loc["CUSDT", "oi_usd"] = 1e6
        self.assertFalse(squeeze_mask(t, hot, 1.0, True, CFG).any())              # OI < $2M

    def test_levels_and_tracker_params(self):
        from altscan.screener import levels
        from altscan.tracker import kind_params
        r = table().loc["AUSDT"]
        d, q = levels(r, "D", CFG), levels(r, "Q", CFG)
        self.assertEqual((d.side, round(d.tp, 4), round(d.sl, 4), d.hold_h), (-1, 0.82, 1.1, 72))
        self.assertEqual((q.side, round(q.tp, 4), round(q.sl, 4), q.hold_h), (1, 1.4, 0.9, 72))
        self.assertEqual(kind_params("D", CFG), (-1, 18.0, 10.0, 72))
        self.assertEqual(kind_params("Q", CFG), (1, 40.0, 10.0, 72))

    def test_alert_html(self):
        from altscan.alerts import format_fade
        from altscan.screener import levels
        r = table().loc["CUSDT"]
        msg = format_fade("C<&>USDT", r, levels(r, "Q", CFG), 3.0, kind="Q", usdtd_30d=-1.2, btc_sma50=4.0)
        self.assertIn("LONG ép short", msg)
        self.assertIn("USDT.D 30d", msg)
        self.assertNotIn("<&>", msg)


class MacroTests(unittest.TestCase):
    def test_usdtd_change_rises_when_btc_falls(self):
        from altscan.macro import usdtd_change
        days = pd.date_range("2026-11-01", periods=40, freq="D", tz="UTC")
        usdt = pd.Series(180e9, index=days.tz_localize(None))
        btc = pd.Series(np.linspace(90_000, 60_000, 40), index=days)
        eth = pd.Series(3000.0, index=days)
        ch = usdtd_change(usdt, btc, eth)
        self.assertGreater(ch, 0)
        self.assertIsNone(usdtd_change(usdt, btc.iloc[-10:], eth.iloc[-10:]))      # not 30 days of data


class StrategyCmdTests(unittest.TestCase):
    def test_chienluoc(self):
        from altscan.account import fmt_strategy
        db = sqlite3.connect(":memory:")
        db.execute("CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT)")
        db.execute("INSERT INTO meta VALUES('strategy_state', '{\"ts\": \"10/12 12:00\", \"alt7d\": -3.1, "
                   "\"usdtd_30d\": 2.5, \"btc_vs50\": -26.0}')")
        out = fmt_strategy(db)
        self.assertIn("Short D</b> ✅", out)
        self.assertIn("Long ép short</b> ⏸", out)
        self.assertIn("25% vốn/lệnh", out)


if __name__ == "__main__":
    unittest.main()


class BacktestEventTests(unittest.TestCase):
    """D/Q only on the first backtest-style HOT (closed bar, no OI) per coin per 6h, each bar once."""

    def setUp(self):
        import tempfile
        from pathlib import Path
        from altscan.store import Store
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.tmp.name) / "t.db")

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def _t(self, bar, b=(90, 60, 90), x=(50, 75, 50), tier=("main", "main", "small")):
        return pd.DataFrame({"B_bt": b, "X_bt": x, "chg24_bt": [10.0] * 3, "tier": list(tier),
                             "bt_bar": [pd.Timestamp(bar, tz="UTC")] * 3}, index=["AUSDT", "BUSDT", "CUSDT"])

    def test_first_hot_per_6h_and_each_bar_once(self):
        from altscan.screener import bt_hot_events
        ev = lambda bar, **k: bt_hot_events(self._t(bar, **k), self.store, CFG).tolist()
        self.assertEqual(ev("2026-12-10 03:00"), [True, True, False])       # B≥85 / X≥70, small tier never
        self.assertEqual(ev("2026-12-10 03:00"), [False, False, False])     # same closed bar seen again (next 15m scan)
        self.assertEqual(ev("2026-12-10 05:00"), [False, False, False])     # still HOT 2h later: cooldown
        self.assertEqual(ev("2026-12-10 09:00"), [True, True, False])       # 6h after the last event
        self.assertEqual(ev("2026-12-10 16:00", b=(70, 60, 0), x=(50, 60, 0)), [False, False, False])

    def test_hot_with_oi_only_is_not_an_event(self):
        from altscan.screener import bt_hot_events
        t = self._t("2026-12-10 03:00", b=(66, 60, 0), x=(69, 60, 0))      # e.g. LA 10/12: B 86 only with OI points
        self.assertFalse(bt_hot_events(t, self.store, CFG).any())
        self.assertTrue(bt_hot_events(self._t("2026-12-10 04:00", b=(84, 60, 0), x=(70, 60, 0)), self.store, CFG)["AUSDT"])
        t = self._t("2026-12-10 11:00", b=(90, 60, 0), x=(50, 60, 0))
        t["chg24_bt"] = 35.0                                                 # breakout already up >30% in 24h
        self.assertFalse(bt_hot_events(t, self.store, CFG)["AUSDT"])


class CompareTests(unittest.TestCase):
    def test_compare_report_splits_new_and_old(self):
        import tempfile
        from pathlib import Path
        from altscan.account import fmt_compare
        from altscan.executor import TRADES_SCHEMA
        from altscan.store import Store
        with tempfile.TemporaryDirectory() as d:
            st = Store(Path(d) / "t.db")
            st.db.executescript(TRADES_SCHEMA)
            now = pd.Timestamp("2026-12-11 01:00", tz="UTC")
            for k, sym in (("D", "AUSDT"), ("DO", "BUSDT"), ("DO", "CUSDT")):
                st.add_signal(ts=now, symbol=sym, kind=k, a=0, b=90, c=0, x=70, price=1.0, stop=1.1, sent=0)
            st.db.execute("UPDATE signals SET outcome='win' WHERE symbol='AUSDT'")
            st.db.execute("UPDATE signals SET outcome='loss' WHERE symbol='BUSDT'")
            st.db.execute("INSERT INTO trades(mode, symbol, kind, side, qty, entry, notional, opened, status, pnl) "
                          "VALUES('okx-demo','BUSDT','DO',-1,1,1,500,'2026-12-11T01:00:00Z','closed',-50)")
            st.db.commit()
            out = fmt_compare(st.db)
            st.close()
        self.assertIn("Mới: 1 tín hiệu · xong 1 (chốt lời 1, cắt lỗ 0, hết giờ 0) · TB +18.00%/lệnh", out)
        self.assertIn("Cũ: 2 tín hiệu · xong 1 (chốt lời 0, cắt lỗ 1, hết giờ 0) · TB -10.00%/lệnh", out)
        self.assertIn("Cũ · OKX demo: 1 lệnh · đang mở 0 · đã chốt 1 · thắng 0 · -50.00 USDT · TB -10.00%/lệnh", out)

    def test_demo_executor_ignores_pause(self):
        import tempfile
        from pathlib import Path
        from altscan import account
        from altscan.executor import Executor
        from altscan.store import Store
        from tests.test_altscan_executor import FakeUM, NOW, lv_short
        with tempfile.TemporaryDirectory() as d:
            st = Store(Path(d) / "t.db")
            account.pause(st.db, "test")
            self.assertIn("tạm dừng", Executor(FakeUM(), st).open(1, "AUSDT", "D", lv_short(), 1e9, NOW))
            self.assertIn("✅", Executor(FakeUM(), st, pause_guard=False).open(2, "BUSDT", "DO", lv_short(), 1e9, NOW))
            st.close()


class SmartMoneyLogTests(unittest.TestCase):
    def test_smart_ok(self):
        from altscan.screener import smart_ok
        self.assertTrue(smart_ok(pd.Series({"top_acc": 2.0, "taker_1h": 1.1}), CFG))
        self.assertFalse(smart_ok(pd.Series({"top_acc": 1.5, "taker_1h": 1.1}), CFG))   # top traders not long enough
        self.assertFalse(smart_ok(pd.Series({"top_acc": 2.0, "taker_1h": 1.5}), CFG))   # buying still hot
        self.assertIsNone(smart_ok(pd.Series({"top_acc": 2.0, "taker_1h": float("nan")}), CFG))

    def test_positioning_adds_taker(self):
        from altscan.screener import add_positioning

        class C:
            def ls_ratios(self, s):
                return {"ls_acc": 1.8, "top_acc": 2.1, "top_pos": 1.2}

            def taker_ratio(self, s):
                if s == "BUSDT":
                    raise RuntimeError("boom")
                return 1.05
        t = add_positioning(C(), pd.DataFrame(index=["AUSDT", "BUSDT", "CUSDT"]), ["AUSDT", "BUSDT"])
        self.assertEqual(t.loc["AUSDT", "taker_1h"], 1.05)
        self.assertEqual(t.loc["BUSDT", "ls_acc"], 1.8)                                 # taker error keeps L/S
        self.assertTrue(pd.isna(t.loc["BUSDT", "taker_1h"]) and pd.isna(t.loc["CUSDT", "ls_acc"]))
