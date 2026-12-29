"""Unit tests for the LONG viability rules (long_rules.py, viability_log.py, main.py wiring)."""

import json
import os
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Use a throwaway SQLite DB so importing main/database never touches backend/signals.db.
_TMP_DB = os.path.join(tempfile.mkdtemp(prefix="viability_test_"), "test.db")
os.environ["DATABASE_URL"] = "sqlite:///" + _TMP_DB

import long_rules as lr  # noqa: E402


class TestWeights(unittest.TestCase):
    def test_shared_defaults(self):
        self.assertEqual(lr.DEFAULT_VIABILITY_WEIGHTS, {
            "sentiment": 0.10, "momentum": 0.10, "technical": 0.18, "volume": 0.11,
            "futures": 0.13, "history": 0.15, "btc": 0.13, "alignment": 0.10,
        })
        self.assertAlmostEqual(sum(lr.DEFAULT_VIABILITY_WEIGHTS.values()), 1.0)

    def test_score_includes_alignment(self):
        bd = {"sentiment": 50, "momentum": 50, "technical": 50, "volume": 50,
              "futures": 50, "history": 50, "btc": 50, "alignment": 100}
        self.assertEqual(lr.weighted_viability_score(bd), 55.0)

    def test_merge_fills_missing_from_defaults(self):
        w = lr.merge_weights({"technical": 0.5, "sentiment": None})
        self.assertEqual(w["technical"], 0.5)
        self.assertEqual(w["sentiment"], 0.10)
        self.assertEqual(w["alignment"], 0.10)

    def test_levels(self):
        self.assertEqual(lr.verdict_level_from_score(80), "EXCELENTE")
        self.assertEqual(lr.verdict_level_from_score(60), "VIABLE")
        self.assertEqual(lr.verdict_level_from_score(40), "PRECAUCION")
        self.assertEqual(lr.verdict_level_from_score(39.9), "EVITAR")


class TestLongDowngrade(unittest.TestCase):
    def test_downgrade_at_least_one_and_cap_precaucion(self):
        self.assertEqual(lr.downgrade_extended_long("EXCELENTE"), "PRECAUCION")
        self.assertEqual(lr.downgrade_extended_long("VIABLE"), "PRECAUCION")
        self.assertEqual(lr.downgrade_extended_long("PRECAUCION"), "EVITAR")
        self.assertEqual(lr.downgrade_extended_long("EVITAR"), "EVITAR")

    def test_distance_uses_1h_atr(self):
        self.assertAlmostEqual(lr.long_ema50_distance_atr(110, 100, 5), 2.0)
        self.assertIsNone(lr.long_ema50_distance_atr(110, 100, 0))


class TestMomentumAlignment(unittest.TestCase):
    def test_long_momentum_peaks_at_3pct_then_decreases(self):
        self.assertEqual(lr.long_momentum_score(2.0), 70.0)
        self.assertEqual(lr.long_momentum_score(3.0), 80.0)
        self.assertLess(lr.long_momentum_score(4.0), lr.long_momentum_score(3.0))
        self.assertLess(lr.long_momentum_score(6.0), lr.long_momentum_score(4.0))
        self.assertEqual(lr.long_momentum_score(-2.0), 30.0)

    def test_long_alignment_does_not_reward_gain(self):
        self.assertEqual(lr.long_alignment_base(1.0), 50.0)
        self.assertEqual(lr.long_alignment_base(8.0), 50.0)
        self.assertEqual(lr.long_alignment_base(-1.0), 50.0)
        self.assertEqual(lr.long_alignment_base(-3.0), 25.0)


class TestWaitEntry(unittest.TestCase):
    def test_long_exhaustion_without_support_waits(self):
        self.assertTrue(lr.long_wait_for_pullback("LONG", True, False))
        self.assertFalse(lr.long_wait_for_pullback("LONG", True, True))
        self.assertFalse(lr.long_wait_for_pullback("LONG", False, False))
        self.assertFalse(lr.long_wait_for_pullback("SHORT", True, False))


def _to_klines(cands):
    return [[c["ts"], c["o"], c["h"], c["l"], c["c"], c["v"], c["ts"] + 3600_000 - 1] for c in cands]


class TestShadowL1L9(unittest.TestCase):
    def test_matches_research_definitions(self):
        from backtest.long_research import generate_variant_signals
        from backtest.regime import RegimeFilters
        from backtest.data import FundingSchedule
        from tests.test_long_research import _make_synthetic_1h

        import glob
        path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "backtest_cache", "candles_ETH-USDT-SWAP_1H_8760.json")
        if not os.path.exists(path):
            self.skipTest("cached OKX candles not available")
        with open(path) as fh:
            raw = json.load(fh)
        candles = raw if isinstance(raw, list) else raw.get("candles")
        candles = [{"ts": int(c["ts"]), "o": float(c["o"]), "h": float(c["h"]), "l": float(c["l"]),
                    "c": float(c["c"]), "v": float(c["v"])} for c in candles][:3000]
        rf = None
        funding = None
        kl = _to_klines(candles)
        checked = 0
        hits = 0
        for n in range(220, len(candles) - 1):
            sub = candles[:n]
            btc_pct = 0.0
            shadow = lr.shadow_l1_l9(lr.klines_to_candles(_to_klines(sub)), btc_pct)
            last_ts = int(sub[-1]["ts"])
            for variant, key in (("L1_no_chase_fresh", "L1"), ("L9_combo_limit_no_chase", "L9")):
                _, sigs = generate_variant_signals(variant, "TEST", sub + [candles[n]], funding, {int(c["ts"]): 0.0 for c in sub}, rf)
                trig = any(int((s.sig if hasattr(s, "sig") else s).ts) == last_ts for s in sigs)
                self.assertEqual(bool(shadow[key]["triggered"]), trig, (variant, n))
                if trig:
                    hits += 1
            checked += 1
        self.assertGreater(checked, 100)
        print(f"shadow comparison: {checked} bars, {hits} triggered")
        self.assertGreater(hits, 0)

    def test_insufficient_history(self):
        res = lr.shadow_l1_l9([], 0.0)
        self.assertFalse(res["L1"]["triggered"])
        self.assertIn("note", res)

    def test_closed_only_drops_forming_candle(self):
        now = 10_000_000
        c = [{"ts": 0, "close_ts": 5}, {"ts": 1, "close_ts": now + 5}]
        self.assertEqual(len(lr.closed_only(c, now)), 1)


class TestVerdictLog(unittest.TestCase):
    def setUp(self):
        from database import SessionLocal
        import viability_log as vl
        self.vl = vl
        vl.ensure_viability_verdicts_table()
        vl.ensure_viability_verdicts_table()  # idempotent
        self.db = SessionLocal()
        self.db.query(vl.ViabilityVerdict).delete()
        self.db.commit()

    def tearDown(self):
        self.db.close()

    def _result(self, coin="ETH", direction="LONG", order_type="MARKET"):
        return {
            "coin": coin, "direction": direction, "viability_score": 66.0,
            "verdict": "SOLO OBSERVAR · VIABLE", "verdict_level": "VIABLE", "base_verdict_level": "VIABLE",
            "long_mode": "observe_only" if direction == "LONG" else None,
            "market_data": {"last_price": 100.0},
            "prediction": {"direction": direction, "sl": 95.0, "tp1": 105.0, "tp2": 110.0},
            "smart_entry_advisor": {"order_type": order_type, "planned_entry": None if order_type == "WAIT" else 100.0},
            "long_features": {"dist_ema50_atr_1h": 1.4, "change_24h": 4.0, "btc_change_24h": 0.5},
            "shadow_long_signals": {"L1": {"triggered": True, "entry_ref": 100.0, "sl": 95.0, "tp1": 105.0, "tp2": 110.0},
                                    "L9": {"triggered": False}},
        }

    def test_log_and_dedupe(self):
        rid = self.vl.log_viability_verdict(self.db, self._result())
        self.assertIsNotNone(rid)
        self.assertIsNone(self.vl.log_viability_verdict(self.db, self._result()))
        self.assertIsNotNone(self.vl.log_viability_verdict(self.db, self._result(direction="SHORT")))
        rows = self.vl.list_verdicts(self.db)
        self.assertEqual(len(rows), 2)
        lng = [r for r in rows if r["side"] == "LONG"][0]
        self.assertEqual(lng["long_mode"], "observe_only")
        self.assertEqual(lng["dist_ema50_atr_1h"], 1.4)
        self.assertTrue(lng["shadow_l1"]["triggered"])
        self.assertIsNone(lng["result"])

    def test_grade_market_long_win(self):
        self.vl.log_viability_verdict(self.db, self._result())
        row = self.db.query(self.vl.ViabilityVerdict).first()
        row.created_at = datetime.utcnow() - timedelta(days=8)
        self.db.commit()
        t0 = int(row.created_at.timestamp())

        def fake_fetch(symbol, interval, start_ms, end_ms=None, limit=1000):
            base = start_ms
            return [[base, "100", "101", "99", "100", "1"],
                    [base + 900_000, "100", "106", "99.5", "105.5", "1"]]

        from evaluation import evaluate_candles_tp_sl
        out = self.vl.grade_verdicts(self.db, fetch=fake_fetch, evaluate=evaluate_candles_tp_sl)
        self.assertEqual(out["graded"], 1)
        row = self.db.query(self.vl.ViabilityVerdict).first()
        self.assertEqual(row.result, "WIN")
        self.assertEqual(row.shadow_l1_result, "WIN")
        self.assertIsNone(row.shadow_l9_result)
        del t0

    def test_grade_wait_is_no_entry(self):
        self.vl.log_viability_verdict(self.db, self._result(order_type="WAIT"))
        row = self.db.query(self.vl.ViabilityVerdict).first()
        self.assertIsNone(row.entry)
        row.created_at = datetime.utcnow() - timedelta(days=8)
        self.db.commit()

        def fake_fetch(symbol, interval, start_ms, end_ms=None, limit=1000):
            return [[start_ms, "100", "101", "99", "100", "1"]]

        self.vl.grade_verdicts(self.db, fetch=fake_fetch)
        row = self.db.query(self.vl.ViabilityVerdict).first()
        self.assertEqual(row.result, "NO_ENTRY")


class TestMainWiring(unittest.TestCase):
    def test_main_imports_and_routes(self):
        import main
        paths = {r.path for r in main.app.routes}
        self.assertIn("/api/viability-verdicts", paths)
        self.assertIn("/api/viability-verdicts/grade", paths)
        self.assertIn("/api/viability-weights", paths)
        with open(main.__file__, encoding="utf-8") as fh:
            src = fh.read()
        self.assertIn("long_momentum_score(price_change_pct)", src)
        self.assertIn("long_alignment_base(price_change_pct)", src)
        self.assertIn('order_type = "WAIT"', src)
        self.assertNotIn("weights.get(\"sentiment\", 0.12)", src)


if __name__ == "__main__":
    unittest.main()
