"""Losing-day pause, Telegram account commands and the daily report (fake exchange, no network)."""

import tempfile
import unittest
from pathlib import Path

import pandas as pd

from altscan import account as A
from altscan.chatcmd import ChatLoop
from altscan.executor import Executor, TradeCfg
from altscan.store import Store
from tests.test_altscan_executor import FakeUM, lv_long

NOW = pd.Timestamp("2026-12-12 03:00", tz="UTC")   # 10:00 VN on 12/12


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "t.db"
        self.store = Store(self.path)
        self.um = FakeUM()
        self.ex = Executor(self.um, self.store, TradeCfg())

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def closed(self, sym, day_utc, pnl, side=1):
        """Insert one closed bot trade that closed at 05:00 UTC (12:00 VN) on day_utc."""
        t1 = f"{day_utc}T05:00:00+00:00"
        self.store.db.execute(
            "INSERT INTO trades(signal_id, mode, symbol, kind, side, qty, entry, tp, sl, notional, risk_usdt, opened,"
            " hold_h, status, closed, exit_reason, pnl, exit_px, settled) VALUES(1,?,?,?,?,1,1,1.2,0.9,500,50,?,72,"
            "'closed',?,'tp/sl',?,1.1,1)", (self.ex.mode, sym, "B", side, f"{day_utc}T01:00:00+00:00", t1, pnl))
        self.store.db.commit()


class PauseTests(Base):
    def test_three_losing_days_pause_new_entries_until_resume(self):
        for d, p in [("2026-12-08", 30.0), ("2026-12-09", -50.0), ("2026-12-10", -20.0), ("2026-12-11", -50.0)]:
            self.closed(f"X{d[-2:]}USDT", d, p)
        lines = self.ex.manage(NOW)
        self.assertTrue(any("TẠM DỪNG" in x and "thua 3 ngày liền" in x for x in lines))
        self.assertIn("tạm dừng", self.ex.open(9, "AUSDT", "B", lv_long(), 1e9, NOW))
        self.assertFalse(any(c[0] == "market" for c in self.um.calls))
        self.assertFalse(any("TẠM DỪNG" in x for x in self.ex.manage(NOW)))          # alerted once
        A.resume(self.store.db, NOW)
        self.assertIsNone(A.check_pause(self.store.db, self.ex.mode, NOW + pd.Timedelta(days=1)))
        self.assertIn("LONG", self.ex.open(10, "AUSDT", "B", lv_long(), 1e9, NOW))

    def test_win_day_breaks_streak_and_empty_days_are_skipped(self):
        for d, p in [("2026-12-05", -10.0), ("2026-12-06", -10.0), ("2026-12-08", 5.0), ("2026-12-09", -10.0),
                     ("2026-12-11", -10.0)]:                                         # 07 and 10: no trades
            self.closed(f"Y{d[-2:]}USDT", d, p)
        self.assertEqual(len(A.losing_streak(A.trades(self.store.db, self.ex.mode), NOW)), 2)
        self.assertEqual(self.ex.manage(NOW), [])

    def test_today_does_not_count_yet(self):
        for d in ("2026-12-10", "2026-12-11", "2026-12-12"):
            self.closed(f"Z{d[-2:]}USDT", d, -10.0)
        self.assertEqual(len(A.losing_streak(A.trades(self.store.db, self.ex.mode), NOW)), 2)


class ChatAccountTests(Base):
    def loop(self):
        lp = ChatLoop("tok", "42", self.path, client=object(), send=lambda c, t: None)
        lp.trade_client = self.um
        return lp

    def test_account_shows_bot_and_manual_positions(self):
        self.ex.open(1, "AUSDT", "B", lv_long(), 1e9, NOW)
        self.um.pos["QUSDT"] = {"amt": -10.0, "entry": 2.0, "upnl": 1.5, "mark": 1.9}
        out = self.loop().account_cmd("taikhoan", "", NOW)
        self.assertIn("Vốn <b>1,000.00</b>", out)
        self.assertIn("A (bot)", out)
        self.assertIn("Q (tay)", out)
        self.assertIn("25% vốn/lệnh · cross · tối đa 6 lệnh bot", out)
        self.assertIn("chuỗi ngày thua: 0/3", out)

    def test_history_wins_losses_and_report(self):
        self.closed("WINUSDT", "2026-12-11", 40.0)
        self.closed("LOSEUSDT", "2026-12-11", -50.0, side=-1)
        lp = self.loop()
        self.assertIn("WIN LONG", lp.account_cmd("lenh", "5", NOW))
        self.assertIn("LOSE SHORT", lp.account_cmd("lenh", "", NOW))
        w = lp.account_cmd("thang", "", NOW)
        self.assertIn("WIN", w)
        self.assertNotIn("LOSE", w)
        self.assertIn("LOSE", lp.account_cmd("thua", "", NOW))
        rep = lp.account_cmd("baocao", "homqua", NOW)
        self.assertIn("Báo cáo bot 11/12", rep)
        self.assertIn("thắng 1 / thua 1 · <b>-10.00 USDT</b>", rep)
        self.assertIn("Chưa đủ 10 lệnh", lp.account_cmd("danhgia", "", NOW))

    def test_pause_and_resume_commands(self):
        lp = self.loop()
        self.assertIn("Đã tạm dừng", lp.account_cmd("dung", "", NOW))
        self.assertIn("ĐANG TẠM DỪNG", lp.account_cmd("taikhoan", "", NOW))
        self.assertIn("tạm dừng", self.ex.open(1, "AUSDT", "B", lv_long(), 1e9, NOW))
        self.assertIn("chạy lại", lp.account_cmd("chaytiep", "", NOW))
        self.assertIn("LONG", self.ex.open(2, "AUSDT", "B", lv_long(), 1e9, NOW))

    def test_handle_routes_commands_and_escapes(self):
        sent = []
        lp = ChatLoop("tok", "42", self.path, client=object(), send=lambda c, t: sent.append(t))
        lp.trade_client = self.um
        import time
        lp.handle({"message": {"chat": {"id": 42}, "text": "/taikhoan", "date": time.time()}})
        self.assertIn("Tài khoản bot", sent[-1])
        lp.handle({"message": {"chat": {"id": 42}, "text": "/help", "date": time.time()}})
        self.assertIn("/taikhoan", sent[-1])

    def test_trading_off(self):
        lp = ChatLoop("tok", "42", self.path, client=object(), send=lambda c, t: None)
        import os
        old = os.environ.get("ALTSCAN_TRADE")
        os.environ["ALTSCAN_TRADE"] = "off"
        try:
            self.assertIn("đang tắt", lp.account_cmd("taikhoan", "", NOW))
        finally:
            if old is None:
                os.environ.pop("ALTSCAN_TRADE")
            else:
                os.environ["ALTSCAN_TRADE"] = old


if __name__ == "__main__":
    unittest.main()
