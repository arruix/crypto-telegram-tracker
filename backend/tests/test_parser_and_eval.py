import os
import sys
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from parser import parse_signal_text, parse_update_text, is_stop_loss_update
from evaluation import evaluate_candles_tp_sl


class TestParserFixes(unittest.TestCase):
    def test_decimal_leverage_12_5x(self):
        txt = (
            '🟢 Long\n'
            'Name: BTC/USDT\n'
            'Margin mode: Cross (12.5X)\n'
            'Entry price(USDT):\n'
            '50000\n'
            '1) 51000\n'
        )
        parsed = parse_signal_text(txt)
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed['leverage'], '12.5X')
        self.assertEqual(parsed['direction'], 'LONG')
        self.assertEqual(parsed['coin'], 'BTC/USDT')

    def test_1000xec_not_parsed_as_leverage(self):
        txt = (
            '🔴 Short\n'
            'Name: 1000XEC/USDT\n'
            'Entry price(USDT):\n'
            '0.032\n'
            '1) 0.031\n'
        )
        parsed = parse_signal_text(txt)
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed['coin'], '1000XEC/USDT')
        self.assertEqual(parsed['leverage'], '20X')  # default, NOT 1000X

    def test_slx_coin_not_detected_as_stop_loss(self):
        msg = '💸 SLX/USDT Target #1 Done! Current profit: 25.0%'
        self.assertFalse(is_stop_loss_update(msg))
        upd = parse_update_text(msg)
        self.assertIsNotNone(upd)
        self.assertEqual(upd['coin'], 'SLX/USDT')
        self.assertEqual(upd['target_hit'], 1)
        self.assertEqual(upd['profit_percent'], 25.0)

    def test_stop_loss_hit_detected(self):
        self.assertTrue(is_stop_loss_update('SOL/USDT Stop Loss Hit'))
        self.assertTrue(is_stop_loss_update('ETH/USDT SL Hit'))
        self.assertTrue(is_stop_loss_update('❌ BTC/USDT closed'))


class TestEvaluationTpSlOrder(unittest.TestCase):
    def test_long_tp_before_sl(self):
        # Entry 100, TP1 102 (+2R), SL 99 (-1R)
        candles = [
            [1000, 100.0, 101.0, 99.5, 100.8],
            [2000, 100.8, 102.5, 100.2, 102.1],  # hits TP1
            [3000, 102.1, 102.2, 98.0, 98.5],    # later SL ignored
        ]
        res = evaluate_candles_tp_sl('LONG', 100.0, 102.0, 99.0, candles, fee_per_side=0.0005)
        self.assertEqual(res['outcome'], 'WIN')
        self.assertAlmostEqual(res['real_r'], 2.0 - (202.0 * 0.0005 / 1.0), places=4)
        self.assertEqual(res['candles_checked'], 2)

    def test_long_sl_before_tp(self):
        candles = [
            [1000, 100.0, 100.5, 98.8, 99.1],  # hits SL
            [2000, 99.1, 103.0, 99.0, 102.5],
        ]
        res = evaluate_candles_tp_sl('LONG', 100.0, 102.0, 99.0, candles, fee_per_side=0.0005)
        self.assertEqual(res['outcome'], 'LOSS')
        self.assertLess(res['real_r'], -1.0)
        self.assertEqual(res['candles_checked'], 1)

    def test_short_tp_before_sl(self):
        # Entry 100, TP1 98 (+2R), SL 101 (-1R)
        candles = [
            [1000, 100.0, 100.5, 99.0, 99.2],
            [2000, 99.2, 99.5, 97.5, 97.8],  # hits TP1
        ]
        res = evaluate_candles_tp_sl('SHORT', 100.0, 98.0, 101.0, candles, fee_per_side=0.0005)
        self.assertEqual(res['outcome'], 'WIN')
        self.assertGreater(res['real_r'], 1.8)

    def test_short_sl_before_tp(self):
        candles = [
            [1000, 100.0, 101.2, 99.5, 100.9],  # hits SL
            [2000, 100.9, 101.0, 97.0, 97.5],
        ]
        res = evaluate_candles_tp_sl('SHORT', 100.0, 98.0, 101.0, candles, fee_per_side=0.0005)
        self.assertEqual(res['outcome'], 'LOSS')
        self.assertLess(res['real_r'], -1.0)

    def test_same_candle_tp_and_sl_counts_as_loss(self):
        # Both LONG and SHORT must count same-candle TP+SL as LOSS
        long_candle = [[1000, 100.0, 103.0, 98.0, 101.0]]
        res_l = evaluate_candles_tp_sl('LONG', 100.0, 102.0, 99.0, long_candle)
        self.assertEqual(res_l['outcome'], 'LOSS')

        short_candle = [[1000, 100.0, 102.0, 97.0, 99.0]]
        res_s = evaluate_candles_tp_sl('SHORT', 100.0, 98.0, 101.0, short_candle)
        self.assertEqual(res_s['outcome'], 'LOSS')

    def test_expired_signal_mark_to_market(self):
        candles = [
            [1000, 100.0, 101.0, 99.5, 100.5],
            [2000, 100.5, 101.2, 99.8, 100.6],
        ]
        res = evaluate_candles_tp_sl('LONG', 100.0, 102.0, 99.0, candles, fee_per_side=0.0005)
        self.assertEqual(res['outcome'], 'EXPIRED')
        self.assertAlmostEqual(res['real_r'], 0.6 - (200.6 * 0.0005 / 1.0), places=4)


if __name__ == '__main__':
    unittest.main()
