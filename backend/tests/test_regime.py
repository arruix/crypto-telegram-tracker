"""Tests that the regime filters are causal (no look-ahead) and use only completed HTF candles."""

import random
import unittest

from backtest.data import FundingSchedule
from backtest.regime import (
    BEAR,
    BULL,
    DAY_MS,
    FILTERS,
    FOUR_H_MS,
    HOUR_MS,
    NONE,
    RegimeFilters,
    completed_htf_candles,
    htf_regime_at_1h,
)
from backtest.scanners import SCANNERS
from tests.test_backtest import _make_synthetic_candles


def _aligned_candles(n: int, seed: int):
    """Synthetic 1H candles starting at 2025-12-28 21:00 UTC (same alignment as the OKX cache)."""
    candles = _make_synthetic_candles(n, seed=seed)
    ts0 = 1766955600000
    for i, c in enumerate(candles):
        c["ts"] = ts0 + i * HOUR_MS
    return candles


def _mutate_after(candles, cutoff, seed=999):
    mutated = [dict(c) for c in candles]
    rng = random.Random(seed)
    future = mutated[cutoff + 1 :]
    rng.shuffle(future)
    for k, row in enumerate(future):
        row["ts"] = candles[cutoff + 1 + k]["ts"]
        row["o"] *= 2.5
        row["h"] *= 3.0
        row["l"] *= 0.4
        row["c"] *= 2.0
        row["v"] *= 10.0
    mutated[cutoff + 1 :] = future
    return mutated


class TestRegimeCausality(unittest.TestCase):
    def test_completed_buckets_only(self):
        candles = _aligned_candles(24 * 30, seed=3)
        for bucket in (FOUR_H_MS, DAY_MS):
            htf = completed_htf_candles(candles, bucket)
            self.assertGreater(len(htf), 5)
            for end, close in htf:
                self.assertEqual(end % bucket, 0)
                # close must be the close of the 1H bar that ends the bucket
                idx = [i for i, c in enumerate(candles) if int(c["ts"]) + HOUR_MS == end]
                self.assertEqual(len(idx), 1)
                self.assertEqual(close, candles[idx[0]]["c"])
            # first bucket is partial (data starts 21:00 UTC) and must be excluded
            first_bucket_end = ((int(candles[0]["ts"]) // bucket) + 1) * bucket
            self.assertNotIn(first_bucket_end, [e for e, _ in htf])

    def test_regime_uses_last_completed_htf_only(self):
        candles = _aligned_candles(24 * 60, seed=5)
        for bucket, period in ((FOUR_H_MS, 20), (DAY_MS, 10)):
            regs = htf_regime_at_1h(candles, bucket, period)
            htf = completed_htf_candles(candles, bucket)
            # Between two HTF completions the regime cannot change.
            ends = {e for e, _ in htf}
            for i in range(1, len(candles)):
                close_time = int(candles[i]["ts"]) + HOUR_MS
                if close_time not in ends:
                    self.assertEqual(regs[i], regs[i - 1])

    def test_filter_is_causal_mutating_future_candles(self):
        n = 24 * 260  # long enough for EMA200 daily to exist
        base = {"BTC": _aligned_candles(n, seed=11), "ETH": _aligned_candles(n, seed=12)}
        cutoff = n - 24 * 20
        mutated = {s: _mutate_after(c, cutoff) for s, c in base.items()}
        rf1 = RegimeFilters(base)
        rf2 = RegimeFilters(mutated)
        fsched = FundingSchedule([{"ts": base["BTC"][0]["ts"], "rate": 0.0001}])
        checked = 0
        for name in ("viability_1h", "ema_cross_1h"):
            fn = SCANNERS[name]
            for sym in base:
                s1 = fn(base[sym], fsched)
                s2 = fn(mutated[sym], fsched)
                for variant in FILTERS:
                    k1 = [(s.idx, s.side) for s in rf1.apply(variant, sym, s1) if s.idx <= cutoff]
                    k2 = [(s.idx, s.side) for s in rf2.apply(variant, sym, s2) if s.idx <= cutoff]
                    self.assertEqual(k1, k2, f"Look-ahead in {name}/{sym}/{variant}")
                    checked += len(k1)
        self.assertGreater(checked, 0)
        # Regime series themselves identical up to cutoff
        for sym in base:
            for attr in ("sym_4h_200", "sym_1d_200", "sym_1d_50"):
                a = getattr(rf1, attr)[sym]
                b = getattr(rf2, attr)[sym]
                for c in base[sym][: cutoff + 1]:
                    self.assertEqual(a[int(c["ts"])], b[int(c["ts"])])

    def test_filter_direction_rules(self):
        n = 24 * 260
        data = {"BTC": _aligned_candles(n, seed=21), "ETH": _aligned_candles(n, seed=22)}
        rf = RegimeFilters(data)
        for sym, candles in data.items():
            for c in candles:
                ts = int(c["ts"])
                r_sym = rf.sym_4h_200[sym][ts]
                self.assertEqual(rf.keep("F1_sym_4h_ema200", sym, ts, "LONG"), r_sym == BULL)
                self.assertEqual(rf.keep("F1_sym_4h_ema200", sym, ts, "SHORT"), r_sym == BEAR)
                r_btc = rf.btc_4h_200[ts]
                self.assertEqual(
                    rf.keep("F4_F1_and_F3", sym, ts, "LONG"), r_sym == BULL and r_btc == BULL
                )
                if rf.sym_1d_200[sym][ts] == NONE:
                    self.assertFalse(rf.keep("F2_sym_1d_ema200", sym, ts, "LONG"))
                    self.assertFalse(rf.keep("F2_sym_1d_ema200", sym, ts, "SHORT"))


if __name__ == "__main__":
    unittest.main()
