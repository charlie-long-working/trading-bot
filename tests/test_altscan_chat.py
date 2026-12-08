import time
import unittest

from altscan.chatcmd import ChatLoop, Query, flow, levels, parse, verdict

SNAP = {"px": 100.0, "chg24": 5.0, "atr": 2.0, "hi3d": 104.0, "lo3d": 95.0, "hi7d": 112.0, "lo7d": 90.0,
        "qv24": 5e7, "qv_chg": 10.0, "oi": 6e6, "oi1h": 0.5, "oi24": 20.0, "fund": -0.08,
        "ls": 0.9, "ls24": 1.1, "top": 1.5, "taker": 1.0}


class ParseTests(unittest.TestCase):
    def test_forms(self):
        self.assertEqual(parse("APE"), Query("APE"))
        self.assertEqual(parse("ape 0,0456"), Query("APE", 0.0456, 1))
        self.assertEqual(parse("/check APEUSDT 0.0456 short"), Query("APE", 0.0456, -1))
        self.assertEqual(parse("NMR 7.4 s"), Query("NMR", 7.4, -1))

    def test_not_a_query(self):
        for t in ("", "hôm nay thị trường sao", "APE abc", "APE -1", "x" * 100):
            self.assertIsNone(parse(t), t)


class ReadTests(unittest.TestCase):
    def test_levels_long_and_short_sides(self):
        sl, tp1, tp2 = levels(SNAP, 1)
        self.assertLess(sl, 100)
        self.assertGreater(tp1, 100)
        self.assertGreaterEqual(tp2, tp1)
        self.assertLessEqual(sl, 100 - 2.0)            # at least 1 ATR away
        sl, tp1, tp2 = levels(SNAP, -1)
        self.assertGreater(sl, 100)
        self.assertLess(tp1, 100)
        self.assertLessEqual(tp2, tp1)

    def test_flow_mirrors_by_side(self):
        pro, con = flow(SNAP, 1)
        pro_s, con_s = flow(SNAP, -1)
        self.assertEqual(len(pro), len(con_s))
        self.assertEqual(len(con), len(pro_s))
        self.assertGreater(len(pro), len(con))

    def test_crowded_long_is_against_long(self):
        s = dict(SNAP, ls=3.0, top=1.4, fund=0.0, oi24=-10.0)
        pro, con = flow(s, 1)
        self.assertTrue(any("đám đông long rất đông" in x for x in con))
        self.assertGreater(len(con), len(pro))

    def test_verdicts(self):
        lv = levels(SNAP, 1)
        pro, con = flow(SNAP, 1)
        self.assertIn("giữ", verdict(SNAP, Query("X", 100.0), lv, pro, con))
        weak = dict(SNAP, ls=3.0, top=1.4, fund=0.06, taker=0.7, oi24=0.0)
        p2, c2 = flow(weak, 1)
        self.assertIn("cắt", verdict(dict(weak, px=95.0), Query("X", 100.0), levels(dict(weak, px=95.0), 1), p2, c2))
        self.assertIn("chốt", verdict(dict(weak, px=103.0), Query("X", 100.0), (99.0, 110.0, 115.0), p2, c2))
        self.assertIn("chốt", verdict(SNAP, Query("X", 98.0), (97.0, 100.5, 108.0), pro, con))   # near TP1


class LoopTests(unittest.TestCase):
    def _loop(self):
        sent = []
        lp = ChatLoop("tok", "42", "/nonexistent.db", client=object(), send=lambda c, t: sent.append((c, t)))
        return lp, sent

    def test_ignores_other_chats_and_stale(self):
        lp, sent = self._loop()
        now = time.time()
        self.assertIsNone(lp.handle({"message": {"chat": {"id": 7}, "text": "/help", "date": now}}))
        self.assertIsNone(lp.handle({"message": {"chat": {"id": 42}, "text": "/help", "date": now - 3600}}))
        self.assertIsNone(lp.handle({"message": {"chat": {"id": 42}, "text": "chào bot", "date": now}}))
        self.assertEqual(sent, [])

    def test_poll_once_sends_long_poll_timeout(self):
        lp, sent = self._loop()
        calls = []

        class R:
            def __init__(self, res): self.res = res
            def json(self): return {"ok": True, "result": self.res}

        class S:
            def post(self, url, json, timeout):
                calls.append((url.rsplit("/", 1)[-1], json, timeout))
                return R([{"update_id": 5, "message": {"chat": {"id": 42}, "text": "/help", "date": time.time()}}])
        lp.s = S()
        self.assertEqual(lp.poll_once(timeout=30), 1)
        self.assertEqual(calls[0][0], "getUpdates")
        self.assertEqual(calls[0][1]["timeout"], 30)
        self.assertEqual(calls[0][2], 40)
        self.assertEqual(lp.offset, 6)
        self.assertEqual(len(sent), 1)

    def test_help(self):
        lp, sent = self._loop()
        out = lp.handle({"message": {"chat": {"id": 42}, "text": "/help", "date": time.time()}})
        self.assertIn("Tra coin", out)
        self.assertEqual(sent[0][0], "42")


if __name__ == "__main__":
    unittest.main()
