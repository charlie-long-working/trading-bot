"""Offline tests for altscan.seasons (synthetic daily closes, no network)."""

import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

import numpy as np
import pandas as pd

from altscan.config import CFG
from altscan.seasons import SeasonCtx, allowed, build_ctx, format_season, season_of, season_tag
from altscan.store import Store
from altscan.tracker import kind_params


def _series(vals):
    idx = pd.date_range("2025-01-01", periods=len(vals), freq="D", tz="UTC")
    return pd.Series(np.asarray(vals, float), index=idx)


def _ctx(season, fund=5.0):
    return SeasonCtx(asof="2026-12-07", season=season, season_fast=season, since="2026-12-01", days_in=7,
                     btc=50000, sma50=60000, sma200=62000, btc_vol30=40, trend={"BTC": -1.0, "ETH": -0.5},
                     breadth=30, alt_vs_btc30=0, fund_alt=fund, mom_long=[("AAAUSDT", 40.0)],
                     mom_short=[("ZZZUSDT", -30.0)])


class SeasonMath(unittest.TestCase):
    def test_four_seasons(self):
        up = np.linspace(100, 300, 260)
        self.assertEqual(season_of(_series(up)).iloc[-1], "Hạ")
        self.assertEqual(season_of(_series(up[::-1])).iloc[-1], "Đông")
        # long rise then sharp drop below SMA200 while SMA50 still above → Thu
        thu = np.r_[np.linspace(100, 300, 240), np.linspace(300, 150, 20)]
        self.assertEqual(season_of(_series(thu)).iloc[-1], "Thu")
        # long fall then sharp rebound above SMA200 while SMA50 still below → Xuân
        xuan = np.r_[np.linspace(300, 100, 240), np.linspace(100, 260, 20)]
        self.assertEqual(season_of(_series(xuan)).iloc[-1], "Xuân")
        self.assertTrue(season_of(_series(up[:150])).isna().all())   # no SMA200 yet

    def test_build_ctx(self):
        btc = _series(np.linspace(300, 100, 260))
        alts = {f"A{i}USDT": _series(np.linspace(10, 10 + i, 80)) for i in range(6)}
        alts["DOWNUSDT"] = _series(np.linspace(10, 5, 80))
        c = build_ctx(btc, btc * 0.05, alts, fund_alt_ann=-3.0, mom_k=2)
        self.assertEqual(c.season, "Đông")
        self.assertEqual(c.trend["BTC"], -1.0)
        self.assertEqual(c.mom_long[0][0], "A5USDT")
        self.assertEqual(c.mom_short[0][0], "DOWNUSDT")
        self.assertAlmostEqual(c.breadth, 500 / 7)   # flat A0 and DOWN are not above EMA50
        self.assertEqual(SeasonCtx.from_json(c.to_json()), c)


class SeasonFilter(unittest.TestCase):
    def test_block_policy(self):
        cfg = replace(CFG, season_filter="block")
        self.assertFalse(allowed(_ctx("Hạ"), 1, cfg))
        self.assertTrue(allowed(_ctx("Hạ"), -1, cfg))
        self.assertFalse(allowed(_ctx("Xuân"), -1, cfg))
        self.assertTrue(allowed(_ctx("Đông"), 1, cfg))
        self.assertFalse(allowed(_ctx("Thu"), -1, cfg))
        self.assertTrue(allowed(_ctx("Hạ", fund=-5), 1, cfg))      # crowded shorts → long allowed
        self.assertTrue(allowed(None, 1, cfg))                      # no data → never block

    def test_tag_and_off_never_block(self):
        for mode in ("tag", "off"):
            cfg = replace(CFG, season_filter=mode)
            self.assertTrue(allowed(_ctx("Hạ"), 1, cfg))
            self.assertTrue(allowed(_ctx("Xuân"), -1, cfg))

    def test_messages_escape_and_content(self):
        cfg = replace(CFG, season_filter="block")
        for s in ("Xuân", "Hạ", "Thu", "Đông"):
            m = format_season(_ctx(s), cfg)
            self.assertIn(s.upper(), m)
            self.assertIn("Nên làm", m)
            self.assertNotIn("<5", m)   # no raw '<' outside tags
        self.assertIn("⛔", format_season(_ctx("Hạ"), cfg))
        self.assertIn("long HOT", season_tag(_ctx("Đông"), 1))
        self.assertEqual(season_tag(None, 1), "")

    def test_tracker_sides(self):
        self.assertEqual(kind_params("SR", CFG)[0], -1)
        self.assertEqual(kind_params("SL", CFG)[0], 1)


class SeasonChat(unittest.TestCase):
    def test_chat_reads_season_msg(self):
        from altscan import chatcmd
        with tempfile.TemporaryDirectory() as d:
            db = Path(d) / "a.db"
            st = Store(db)
            st.set("season_msg", "❄️ MÙA ĐÔNG test")
            st.close()
            self.assertEqual(chatcmd._season_msg(db), "❄️ MÙA ĐÔNG test")
            self.assertTrue(chatcmd.SEASON_RE.match("mùa"))
            self.assertTrue(chatcmd.SEASON_RE.match("/mua"))
            self.assertFalse(chatcmd.SEASON_RE.match("MUAUSDT 1.2"))


if __name__ == "__main__":
    unittest.main()
