"""Causality and fill-rule unit tests for backtest/long_research.py."""

import copy
import math
import unittest

from backtest.data import FundingSchedule
from backtest.long_research import (
    VARIANT_DESC,
    LimitSignal,
    _btc_24h_map,
    generate_variant_signals,
    simulate_limit_scanner_on_symbol,
)
from backtest.regime import RegimeFilters
from backtest.scanners import Signal

HOUR_MS = 3600_000


def _make_synthetic_1h(n: int = 1200, start_ts: int = 1767225600000):
    """Deterministic synthetic 1H candles with waves and pullbacks."""
    candles = []
    px = 100.0
    for i in range(n):
        ts = start_ts + i * HOUR_MS
        drift = 0.05 if (i // 120) % 2 == 0 else -0.04
        wave = 1.2 * math.sin(i / 6.0)
        o = px
        c = max(10.0, o + drift + 0.35 * wave)
        h = max(o, c) + 0.6
        l = max(1.0, min(o, c) - 0.6)
        v = 1000.0 * (1.8 if i % 5 == 0 else 1.0)
        candles.append({"ts": ts, "o": o, "h": h, "l": l, "c": c, "v": v})
        px = c
    return candles


class TestLongResearchCausality(unittest.TestCase):
    def test_all_variants_are_strictly_causal(self):
        c_orig = _make_synthetic_1h(1200)
        c_mut = copy.deepcopy(c_orig)
        cutoff_idx = 900
        cutoff_ts = c_orig[cutoff_idx]["ts"]
        # Heavily mutate all bars strictly after cutoff_idx
        for j in range(cutoff_idx + 1, len(c_mut)):
            c_mut[j]["o"] *= 3.0
            c_mut[j]["h"] *= 3.5
            c_mut[j]["l"] *= 0.2
            c_mut[j]["c"] *= 2.5
            c_mut[j]["v"] *= 10.0

        rf_orig = RegimeFilters({"BTC": c_orig})
        rf_mut = RegimeFilters({"BTC": c_mut})
        b24_orig = _btc_24h_map(c_orig)
        b24_mut = _btc_24h_map(c_mut)
        fs = FundingSchedule([])

        for variant in VARIANT_DESC:
            is_lim_o, sigs_o = generate_variant_signals(variant, "BTC", c_orig, fs, b24_orig, rf_orig)
            is_lim_m, sigs_m = generate_variant_signals(variant, "BTC", c_mut, fs, b24_mut, rf_mut)
            self.assertEqual(is_lim_o, is_lim_m)
            if is_lim_o:
                pre_o = [(x.sig.idx, x.sig.ts, round(x.limit_px, 6)) for x in sigs_o if x.sig.ts <= cutoff_ts]
                pre_m = [(x.sig.idx, x.sig.ts, round(x.limit_px, 6)) for x in sigs_m if x.sig.ts <= cutoff_ts]
            else:
                pre_o = [(x.idx, x.ts, round(x.atr, 6)) for x in sigs_o if x.ts <= cutoff_ts]
                pre_m = [(x.idx, x.ts, round(x.atr, 6)) for x in sigs_m if x.ts <= cutoff_ts]
            self.assertEqual(pre_o, pre_m, f"Look-ahead detected in variant {variant}")

    def test_limit_order_fill_expiry_and_sl_priority(self):
        start = 1767225600000
        candles = [
            {"ts": start + 0 * HOUR_MS, "o": 100.0, "h": 102.0, "l": 99.0, "c": 101.0, "v": 100.0},
            # Bar 1: does not touch limit 98.0
            {"ts": start + 1 * HOUR_MS, "o": 101.0, "h": 103.0, "l": 99.0, "c": 102.0, "v": 100.0},
            # Bar 2: touches limit 98.0 intraday, does not hit SL (98 - 2 = 96)
            {"ts": start + 2 * HOUR_MS, "o": 102.0, "h": 105.0, "l": 97.5, "c": 100.0, "v": 100.0},
            # Bar 3: hits BOTH SL (<=96) and TP1 (>=100) -> SL must win
            {"ts": start + 3 * HOUR_MS, "o": 100.0, "h": 106.0, "l": 95.0, "c": 104.0, "v": 100.0},
        ]
        sig = Signal(idx=0, ts=start, side="LONG", atr=1.0, sl_mode="atr", sl_mult=2.0, tp1_r=1.0, tp2_r=2.0)
        lsig = LimitSignal(sig=sig, limit_px=98.0, expiry_bars=4)
        trades = simulate_limit_scanner_on_symbol(
            "test_lim", "BTC", "1H", candles, [lsig], FundingSchedule([]), split_ts=start + 10 * HOUR_MS,
            exit_style="all_tp1", taker_fee=0.0, slippage=0.0,
        )
        self.assertEqual(len(trades), 1)
        self.assertEqual(trades[0].entry_ts, start + 2 * HOUR_MS)
        self.assertEqual(trades[0].entry_price, 98.0)
        self.assertEqual(trades[0].outcome, "SL")
        self.assertEqual(trades[0].exit_ts, start + 3 * HOUR_MS)

        # Expiry test: expiry_bars=1 -> bar 1 does not touch 98.0 -> no trade
        lsig_exp = LimitSignal(sig=sig, limit_px=98.0, expiry_bars=1)
        trades_exp = simulate_limit_scanner_on_symbol(
            "test_lim", "BTC", "1H", candles, [lsig_exp], FundingSchedule([]), split_ts=start + 10 * HOUR_MS,
            exit_style="all_tp1", taker_fee=0.0, slippage=0.0,
        )
        self.assertEqual(len(trades_exp), 0)


if __name__ == "__main__":
    unittest.main()
