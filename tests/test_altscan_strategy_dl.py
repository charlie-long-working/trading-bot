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
