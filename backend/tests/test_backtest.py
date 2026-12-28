"""Unit tests for no-look-ahead causality, fill logic, costs, and portfolio rules."""

import math
import random
import unittest

from backtest.data import FundingSchedule
from backtest.engine import (
    TradeRecord,
    simulate_portfolio,
    simulate_scanner_on_symbol,
)
from backtest.scanners import SCANNERS, Signal


def _make_synthetic_candles(n: int = 350, seed: int = 42):
    rng = random.Random(seed)
    ts0 = 1700000000000
    step = 3600_000
    px = 100.0
    candles = []
    for i in range(n):
        drift = 0.002 * math.sin(i / 18.0)
        ret = drift + rng.uniform(-0.018, 0.018)
        o = px
        c = max(1.0, o * (1.0 + ret))
        h = max(o, c) * (1.0 + rng.uniform(0.001, 0.012))
        l = min(o, c) * (1.0 - rng.uniform(0.001, 0.012))
        v = 1000.0 * (1.0 + rng.uniform(0.0, 2.5))
        candles.append({"ts": ts0 + i * step, "o": o, "h": h, "l": l, "c": c, "v": v})
        px = c
    return candles


class TestBacktestCausalityAndFills(unittest.TestCase):
    def test_no_lookahead_shuffling_future_candles(self):
        """Mutating/shuffling candles strictly after bar T must NOT change any signal <= T."""
        base = _make_synthetic_candles(360, seed=7)
        cutoff = 290
        mutated = [dict(c) for c in base]
        rng = random.Random(999)
        future = mutated[cutoff + 1 :]
        rng.shuffle(future)
        for k, row in enumerate(future):
            row["ts"] = base[cutoff + 1 + k]["ts"]
            row["o"] *= 2.5
            row["h"] *= 3.0
            row["l"] *= 0.4
            row["c"] *= 2.0
            row["v"] *= 10.0
        mutated[cutoff + 1 :] = future

        fsched = FundingSchedule([{"ts": base[0]["ts"], "rate": 0.0001}])
        for name, fn in SCANNERS.items():
            s1 = [(s.idx, s.side, round(s.atr, 8)) for s in fn(base, fsched) if s.idx <= cutoff]
            s2 = [(s.idx, s.side, round(s.atr, 8)) for s in fn(mutated, fsched) if s.idx <= cutoff]
            self.assertEqual(s1, s2, f"Look-ahead detected in scanner {name}!")

    def test_entry_at_next_bar_open_and_same_candle_sl_wins(self):
        candles = [
            {"ts": 0, "o": 100.0, "h": 101.0, "l": 99.0, "c": 100.5, "v": 100.0},
            {"ts": 3600_000, "o": 102.0, "h": 110.0, "l": 95.0, "c": 108.0, "v": 100.0},
            {"ts": 7200_000, "o": 108.0, "h": 112.0, "l": 107.0, "c": 111.0, "v": 100.0},
        ]
        sig = Signal(idx=0, ts=0, side="LONG", atr=1.0, sl_mode="atr", sl_mult=2.0, tp1_r=1.5, tp2_r=3.0)
        trades = simulate_scanner_on_symbol(
            "test", "BTC", "1H", candles, [sig], None, split_ts=0,
            exit_style="all_tp1", taker_fee=0.0, slippage=0.0, max_hold_bars=10,
        )
        self.assertEqual(len(trades), 1)
        self.assertAlmostEqual(trades[0].entry_price, 102.0)
        self.assertEqual(trades[0].outcome, "SL")
        self.assertAlmostEqual(trades[0].net_r, -1.0, places=6)

    def test_half_tp1_breakeven_tp2_math(self):
        candles = [
            {"ts": 0, "o": 99.0, "h": 100.0, "l": 98.5, "c": 99.5, "v": 100.0},
            {"ts": 3600_000, "o": 100.0, "h": 103.5, "l": 99.0, "c": 103.0, "v": 100.0},
            {"ts": 7200_000, "o": 103.0, "h": 107.0, "l": 99.5, "c": 106.5, "v": 100.0},
        ]
        sig = Signal(idx=0, ts=0, side="LONG", atr=1.0, sl_mode="atr", sl_mult=2.0, tp1_r=1.5, tp2_r=3.0)
        trades = simulate_scanner_on_symbol(
            "test", "ETH", "1H", candles, [sig], None, split_ts=0,
            exit_style="half_tp1_be_tp2", taker_fee=0.0, slippage=0.0, max_hold_bars=10,
        )
        self.assertEqual(len(trades), 1)
        self.assertEqual(trades[0].outcome, "TP1_BE")
        self.assertAlmostEqual(trades[0].net_r, 0.75, places=6)

    def test_no_overlapping_trades_per_symbol(self):
        candles = [
            {"ts": i * 3600_000, "o": 100.0, "h": 100.5, "l": 99.5, "c": 100.0, "v": 100.0}
            for i in range(10)
        ]
        sigs = [
            Signal(idx=i, ts=i * 3600_000, side="LONG", atr=2.0, sl_mode="atr", sl_mult=2.0, tp1_r=1.5, tp2_r=3.0)
            for i in (0, 1, 2, 4)
        ]
        trades = simulate_scanner_on_symbol(
            "test", "SOL", "1H", candles, sigs, None, split_ts=0,
            exit_style="all_tp1", taker_fee=0.0, slippage=0.0, max_hold_bars=4,
        )
        self.assertEqual(len(trades), 2)
        self.assertGreater(trades[1].entry_ts, trades[0].exit_ts)

    def test_portfolio_one_position_at_a_time_across_symbols(self):
        def _tr(sym, entry_ts, exit_ts, net_r):
            return TradeRecord(
                scanner="s", symbol=sym, timeframe="1H", exit_style="all_tp1", split="OOS",
                side="LONG", signal_ts=entry_ts - 1, entry_ts=entry_ts, exit_ts=exit_ts,
                entry_price=100, sl_price=98, tp1_price=103, tp2_price=106, exit_price=103,
                outcome="TP1", bars_held=2, gross_r=net_r, fee_r=0, funding_r=0, net_r=net_r,
                funding_real_events=0, funding_fallback_events=0,
            )
        p = simulate_portfolio([_tr("BTC", 10, 30, 1.0), _tr("ETH", 20, 40, -1.0), _tr("SOL", 35, 50, -1.0)], 30.0, 0.75)
        self.assertEqual(p["trades_taken"], 2)
        self.assertEqual(p["trades_skipped_overlap"], 1)
        self.assertAlmostEqual(p["final_equity_usd"], 30.0, places=4)


if __name__ == "__main__":
    unittest.main()
