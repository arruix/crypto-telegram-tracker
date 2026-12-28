"""LONG-side viability research: venv/bin/python -m backtest.long_research

Strict anti-overfitting protocol:
1. Diagnose why baseline viability_1h LONGs lose using IS trades ONLY (entry_ts < split_ts).
2. Evaluate a small predefined set of 10 causal LONG rule variants (L0 baseline + L1..L9)
   strictly on IS across all 3 exit styles, picking each variant's best exit style by IS
   expectancy and selecting at most 2 finalists with IS n >= 100.
3. Run the finalists (plus L0 baseline as reference) ONCE on OOS without iterating.
4. Qualification rule: IS expectancy > 0 AND OOS expectancy > 0 AND IS n >= 100 AND OOS n >= 100.
5. Simulate Armando's 30 USD / 0.75 USD risk / 1-position portfolio combining the best
   finalist LONG with existing viability_1h SHORT (all_tp2), plus SHORT-only and baseline.
"""

import json
import os
import statistics
import time
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from backtest.data import (
    DEFAULT_SYMBOLS,
    FundingSchedule,
    fetch_funding_history,
    fetch_history_candles,
    ts_to_iso,
)
from backtest.engine import (
    DEFAULT_MAX_HOLD_BARS,
    DEFAULT_SLIPPAGE,
    DEFAULT_TAKER_FEE,
    EXIT_STYLES,
    TradeRecord,
    _leg_pnl_r,
    compute_levels,
    compute_metrics,
    simulate_portfolio,
    simulate_scanner_on_symbol,
)
from backtest.indicators import atr_series, bollinger_series, ema_series, rsi_series
from backtest.regime import BULL, RegimeFilters
from backtest.scanners import Signal, scan_viability

RESULTS_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "backtest_results")
MIN_TRADES = 100


@dataclass
class LimitSignal:
    sig: Signal
    limit_px: float
    expiry_bars: int = 4


def simulate_limit_scanner_on_symbol(
    scanner_name: str,
    symbol: str,
    timeframe: str,
    candles: List[Dict[str, float]],
    limit_signals: List[LimitSignal],
    funding: Optional[FundingSchedule],
    split_ts: int,
    exit_style: str = "all_tp1",
    taker_fee: float = DEFAULT_TAKER_FEE,
    slippage: float = DEFAULT_SLIPPAGE,
    max_hold_bars: int = DEFAULT_MAX_HOLD_BARS,
) -> List[TradeRecord]:
    """Causal resting limit-order simulator (LONG only, same costs & tie-breaks as engine.py)."""
    n = len(candles)
    trades: List[TradeRecord] = []
    next_allowed_signal_idx = 0

    for lsig in limit_signals:
        sig = lsig.sig
        if sig.idx < next_allowed_signal_idx:
            continue
        start_idx = sig.idx + 1
        if start_idx >= n:
            break
        end_fill_idx = min(n - 1, sig.idx + lsig.expiry_bars)

        fill_idx: Optional[int] = None
        raw_entry: float = 0.0
        for j in range(start_idx, end_fill_idx + 1):
            c = candles[j]
            if c["o"] <= lsig.limit_px:
                fill_idx = j
                raw_entry = c["o"]
                break
            if c["l"] <= lsig.limit_px:
                fill_idx = j
                raw_entry = lsig.limit_px
                break

        if fill_idx is None or raw_entry <= 0:
            continue

        # Conservative: apply slippage even on limit fill so results are never flattered.
        entry_px = raw_entry * (1.0 + slippage)
        sl_px, tp1_px, tp2_px = compute_levels(sig, entry_px)
        risk = abs(entry_px - sl_px)
        if risk <= 0:
            continue

        entry_ts = int(candles[fill_idx]["ts"])
        last_bar = min(n - 1, fill_idx + max_hold_bars - 1)

        if exit_style in ("all_tp1", "all_tp2"):
            target_px = tp1_px if exit_style == "all_tp1" else tp2_px
            target_label = "TP1" if exit_style == "all_tp1" else "TP2"
            exit_idx = last_bar
            raw_exit = candles[last_bar]["c"]
            outcome = "TIMEOUT"

            for j in range(fill_idx, last_bar + 1):
                h = candles[j]["h"]
                l = candles[j]["l"]
                hit_sl = l <= sl_px
                # Conservative intraday ordering on fill bar: allow SL on fill bar,
                # allow TP on fill bar only if filled at open.
                hit_tp = (h >= target_px) if (j > fill_idx or candles[j]["o"] <= lsig.limit_px) else False
                if hit_sl:
                    exit_idx = j
                    raw_exit = sl_px
                    outcome = "SL"
                    break
                if hit_tp:
                    exit_idx = j
                    raw_exit = target_px
                    outcome = target_label
                    break

            exit_ts = int(candles[exit_idx]["ts"])
            exit_px, gross_r, fee_r, funding_r, net_r, real_ev, fb_ev = _leg_pnl_r(
                sig.side, entry_px, raw_exit, risk, entry_ts, exit_ts, funding, taker_fee, slippage
            )
            trades.append(TradeRecord(
                scanner=scanner_name, symbol=symbol, timeframe=timeframe, exit_style=exit_style,
                split="IS" if entry_ts < split_ts else "OOS",
                side=sig.side, signal_ts=sig.ts, entry_ts=entry_ts, exit_ts=exit_ts,
                entry_price=entry_px, sl_price=sl_px, tp1_price=tp1_px, tp2_price=tp2_px,
                exit_price=exit_px, outcome=outcome, bars_held=exit_idx - fill_idx + 1,
                gross_r=gross_r, fee_r=fee_r, funding_r=funding_r, net_r=net_r,
                funding_real_events=real_ev, funding_fallback_events=fb_ev,
            ))
            next_allowed_signal_idx = exit_idx

        elif exit_style == "half_tp1_be_tp2":
            tp1_hit_idx: Optional[int] = None
            exit_idx = last_bar
            raw_exit_leg2 = candles[last_bar]["c"]
            outcome = "TIMEOUT"

            for j in range(fill_idx, last_bar + 1):
                h = candles[j]["h"]
                l = candles[j]["l"]
                if tp1_hit_idx is None:
                    hit_sl = l <= sl_px
                    can_tp = (j > fill_idx or candles[j]["o"] <= lsig.limit_px)
                    hit_tp1 = can_tp and (h >= tp1_px)
                    hit_tp2 = can_tp and (h >= tp2_px)
                    if hit_sl:
                        exit_idx = j
                        raw_exit_leg2 = sl_px
                        outcome = "SL"
                        break
                    if hit_tp1:
                        tp1_hit_idx = j
                        if hit_tp2:
                            exit_idx = j
                            raw_exit_leg2 = tp2_px
                            outcome = "TP2"
                            break
                else:
                    be_px = raw_entry
                    if l <= be_px:
                        exit_idx = j
                        raw_exit_leg2 = be_px
                        outcome = "TP1_BE"
                        break
                    if h >= tp2_px:
                        exit_idx = j
                        raw_exit_leg2 = tp2_px
                        outcome = "TP2"
                        break

            exit_ts = int(candles[exit_idx]["ts"])
            if tp1_hit_idx is None:
                exit_px, gross_r, fee_r, funding_r, net_r, real_ev, fb_ev = _leg_pnl_r(
                    sig.side, entry_px, raw_exit_leg2, risk, entry_ts, exit_ts, funding, taker_fee, slippage
                )
            else:
                tp1_ts = int(candles[tp1_hit_idx]["ts"])
                px1, g1, f1, fu1, n1, re1, fe1 = _leg_pnl_r(
                    sig.side, entry_px, tp1_px, risk, entry_ts, tp1_ts, funding, taker_fee, slippage
                )
                px2, g2, f2, fu2, n2, re2, fe2 = _leg_pnl_r(
                    sig.side, entry_px, raw_exit_leg2, risk, entry_ts, exit_ts, funding, taker_fee, slippage
                )
                exit_px = 0.5 * (px1 + px2)
                gross_r = 0.5 * (g1 + g2)
                fee_r = 0.5 * (f1 + f2)
                funding_r = 0.5 * (fu1 + fu2)
                net_r = 0.5 * (n1 + n2)
                real_ev = max(re1, re2)
                fb_ev = max(fe1, fe2)
                if outcome == "TIMEOUT":
                    outcome = "TP1_TIMEOUT"

            trades.append(TradeRecord(
                scanner=scanner_name, symbol=symbol, timeframe=timeframe, exit_style=exit_style,
                split="IS" if entry_ts < split_ts else "OOS",
                side=sig.side, signal_ts=sig.ts, entry_ts=entry_ts, exit_ts=exit_ts,
                entry_price=entry_px, sl_price=sl_px, tp1_price=tp1_px, tp2_price=tp2_px,
                exit_price=exit_px, outcome=outcome, bars_held=exit_idx - fill_idx + 1,
                gross_r=gross_r, fee_r=fee_r, funding_r=funding_r, net_r=net_r,
                funding_real_events=real_ev, funding_fallback_events=fb_ev,
            ))
            next_allowed_signal_idx = exit_idx

    return trades


# --- Predefined causal LONG variants (fixed before looking at OOS) ---

VARIANT_DESC: Dict[str, str] = {
    "L0_baseline": "Baseline viability_1h LONG (EMA20>50>200, RSI 45-65, pullback EMA20, SL 1.75 ATR, TP 1R/2R)",
    "L1_no_chase_fresh": "Sin perseguir: dist_EMA50<=1.0 ATR, dist_EMA200<=2.5 ATR, BTC 24h<+1.5%, coin 24h<+3%, RSI<=58",
    "L2_pullback_limit": "Orden limite causal en EMA20 (vigencia 4 velas) tras senal baseline; SL 1.75 ATR",
    "L3_wider_sl_closer_tp": "Senal baseline con stop mas amplio (2.5 ATR) y objetivos mas cercanos (0.8R / 1.5R)",
    "L4_ema50_deep_pullback": "Pullback profundo a EMA50 con EMA50>EMA200, RSI 38-55, vela verde, vol>=1.1x, BTC 24h<+1.5%, SL 2.0 ATR",
    "L5_htf_trend_reclaim": "4H EMA200 propia y BTC en BULL + reclaim fresco de EMA20 1H (cierre previo<=EMA20, actual>EMA20), RSI 42-60",
    "L6_oversold_bb_reclaim": "Reversion sobreventa: reclaim banda inferior Bollinger(20,2), vela verde, RSI<=42, vol>=1.2x, SL 2.0 ATR",
    "L7_rsi_oversold_reclaim": "Flush sobreventa: min RSI(14) ultimas 4 velas<=32 + vela verde cierra sobre high previo + vol>=1.2x, SL 2.0 ATR",
    "L8_vol_conviction_no_chase": "Absorcion/conviccion: stack alcista, vol>=1.6x, cuerpo verde>=0.5 ATR, dist_EMA50<=1.2 ATR, BTC 24h<+1.5%, SL 2.0 ATR",
    "L9_combo_limit_no_chase": "Combo L1 (sin perseguir) + entrada limite en EMA20 (4 velas) + SL 2.0 ATR",
}


def _btc_24h_map(btc_candles: List[Dict[str, float]]) -> Dict[int, float]:
    out: Dict[int, float] = {}
    for i, c in enumerate(btc_candles):
        out[int(c["ts"])] = ((c["c"] / btc_candles[i - 24]["c"]) - 1.0) if i >= 24 else 0.0
    return out


def generate_variant_signals(
    variant: str,
    symbol: str,
    candles: List[Dict[str, float]],
    funding: FundingSchedule,
    btc_24h: Dict[int, float],
    rf: RegimeFilters,
) -> Tuple[bool, List[Any]]:
    """Return (is_limit, signals) for a single symbol. Strictly causal."""
    n = len(candles)
    if n < 210:
        return (variant in ("L2_pullback_limit", "L9_combo_limit_no_chase")), []

    closes = [c["c"] for c in candles]
    e20 = ema_series(closes, 20)
    e50 = ema_series(closes, 50)
    e200 = ema_series(closes, 200)
    rsis = rsi_series(closes, 14)
    atrs = atr_series(candles, 14)
    bbs = bollinger_series(closes, 20, 2.0)

    if variant == "L0_baseline":
        return False, [s for s in scan_viability(candles, funding) if s.side == "LONG"]

    if variant == "L3_wider_sl_closer_tp":
        base = [s for s in scan_viability(candles, funding) if s.side == "LONG"]
        out = [
            Signal(
                idx=s.idx, ts=s.ts, side="LONG", atr=s.atr,
                sl_mode="atr", sl_mult=2.5, tp1_r=0.8, tp2_r=1.5,
                score=s.score, note="L3",
            )
            for s in base
        ]
        return False, out

    if variant == "L2_pullback_limit":
        base = [s for s in scan_viability(candles, funding) if s.side == "LONG"]
        out_l = []
        for s in base:
            lim = e20[s.idx]
            if lim is not None and lim > 0:
                out_l.append(LimitSignal(sig=s, limit_px=lim, expiry_bars=4))
        return True, out_l

    sigs: List[Signal] = []
    lsigs: List[LimitSignal] = []

    for i in range(205, n - 1):
        atr = atrs[i]
        ema20, ema50, ema200, rsi = e20[i], e50[i], e200[i], rsis[i]
        if None in (atr, ema20, ema50, ema200, rsi) or atr <= 0:
            continue
        c = candles[i]
        px = closes[i]
        ts = int(c["ts"])
        avg_v = sum(candles[j]["v"] for j in range(i - 12, i)) / 12.0
        vol_r = (c["v"] / avg_v) if avg_v > 0 else 1.0
        b24 = btc_24h.get(ts, 0.0)
        c24 = (px / candles[i - 24]["c"] - 1.0) if i >= 24 else 0.0

        if variant in ("L1_no_chase_fresh", "L9_combo_limit_no_chase"):
            if vol_r < 1.1:
                continue
            if not (ema20 > ema50 > ema200 and 45 <= rsi <= 58):
                continue
            dist20 = (px - ema20) / atr
            dist50 = (px - ema50) / atr
            dist200 = (px - ema200) / atr
            if not (0.0 <= dist20 <= 0.75 and c["l"] <= ema20 + 0.25 * atr and px > c["o"]):
                continue
            if dist50 <= 1.0 and dist200 <= 2.5 and b24 < 0.015 and c24 < 0.03:
                if variant == "L1_no_chase_fresh":
                    sigs.append(Signal(
                        idx=i, ts=ts, side="LONG", atr=atr,
                        sl_mode="atr", sl_mult=1.75, tp1_r=1.0, tp2_r=2.0,
                        score=75.0, note="L1",
                    ))
                else:
                    s = Signal(
                        idx=i, ts=ts, side="LONG", atr=atr,
                        sl_mode="atr", sl_mult=2.0, tp1_r=1.0, tp2_r=2.0,
                        score=75.0, note="L9",
                    )
                    lsigs.append(LimitSignal(sig=s, limit_px=ema20, expiry_bars=4))

        elif variant == "L4_ema50_deep_pullback":
            if vol_r < 1.1 or b24 >= 0.015:
                continue
            if ema50 > ema200 and 38 <= rsi <= 55:
                if c["l"] <= ema50 + 0.25 * atr and px > ema50 and px > c["o"]:
                    sigs.append(Signal(
                        idx=i, ts=ts, side="LONG", atr=atr,
                        sl_mode="atr", sl_mult=2.0, tp1_r=1.0, tp2_r=2.0,
                        score=75.0, note="L4",
                    ))

        elif variant == "L5_htf_trend_reclaim":
            if vol_r < 1.1:
                continue
            if rf.sym_4h_200[symbol].get(ts) != BULL or rf.btc_4h_200.get(ts) != BULL:
                continue
            prev_e20 = e20[i - 1]
            if prev_e20 is None:
                continue
            if 42 <= rsi <= 60 and closes[i - 1] <= prev_e20 and px > ema20 and px > c["o"]:
                sigs.append(Signal(
                    idx=i, ts=ts, side="LONG", atr=atr,
                    sl_mode="atr", sl_mult=1.75, tp1_r=1.0, tp2_r=2.0,
                    score=75.0, note="L5",
                ))

        elif variant == "L6_oversold_bb_reclaim":
            if vol_r < 1.2 or rsi > 42:
                continue
            bb_cur = bbs[i]
            bb_prev = bbs[i - 1]
            if bb_cur is None or bb_prev is None:
                continue
            if closes[i - 1] < bb_prev[0] and px > bb_cur[0] and px > c["o"]:
                sigs.append(Signal(
                    idx=i, ts=ts, side="LONG", atr=atr,
                    sl_mode="atr", sl_mult=2.0, tp1_r=1.0, tp2_r=2.0,
                    score=75.0, note="L6",
                ))

        elif variant == "L7_rsi_oversold_reclaim":
            if vol_r < 1.2:
                continue
            recent_rsis = [rsis[j] for j in range(i - 3, i + 1) if rsis[j] is not None]
            if not recent_rsis or min(recent_rsis) > 32:
                continue
            if px > c["o"] and px > candles[i - 1]["h"]:
                sigs.append(Signal(
                    idx=i, ts=ts, side="LONG", atr=atr,
                    sl_mode="atr", sl_mult=2.0, tp1_r=1.0, tp2_r=2.0,
                    score=75.0, note="L7",
                ))

        elif variant == "L8_vol_conviction_no_chase":
            if vol_r < 1.6 or b24 >= 0.015:
                continue
            if not (ema20 > ema50 > ema200 and 45 <= rsi <= 65):
                continue
            body_atr = (px - c["o"]) / atr
            dist50 = (px - ema50) / atr
            if body_atr >= 0.5 and dist50 <= 1.2 and c["l"] <= ema20 + 0.35 * atr:
                sigs.append(Signal(
                    idx=i, ts=ts, side="LONG", atr=atr,
                    sl_mode="atr", sl_mult=2.0, tp1_r=1.0, tp2_r=2.0,
                    score=75.0, note="L8",
                ))

    if variant == "L9_combo_limit_no_chase":
        return True, lsigs
    return False, sigs


def run_is_diagnosis(
    symbols: List[str],
    c1h: Dict[str, List[Dict[str, float]]],
    funding: Dict[str, FundingSchedule],
    btc_24h: Dict[int, float],
    split_ts: int,
) -> Dict[str, Any]:
    """Compute IS-only diagnostic metrics for baseline viability_1h LONGs."""
    base_by_style: Dict[str, Any] = {}
    for style in EXIT_STYLES:
        tr: List[TradeRecord] = []
        for s in symbols:
            sigs = [sg for sg in scan_viability(c1h[s], funding[s]) if sg.side == "LONG"]
            tr.extend(simulate_scanner_on_symbol("viability_1h", s, "1H", c1h[s], sigs, funding[s], split_ts, style))
        is_tr = [t for t in tr if t.split == "IS"]
        m = compute_metrics(is_tr)
        outcomes = defaultdict(int)
        for t in is_tr:
            outcomes[t.outcome] += 1
        base_by_style[style] = {**m, "outcomes": dict(outcomes)}

    rows = []
    for s in symbols:
        candles = c1h[s]
        closes = [c["c"] for c in candles]
        e50 = ema_series(closes, 50)
        e200 = ema_series(closes, 200)
        atrs = atr_series(candles, 14)
        ts_to_idx = {int(c["ts"]): idx for idx, c in enumerate(candles)}
        sigs = [sg for sg in scan_viability(candles, funding[s]) if sg.side == "LONG"]
        tr2 = simulate_scanner_on_symbol("viability_1h", s, "1H", candles, sigs, funding[s], split_ts, "all_tp2")
        for t in tr2:
            if t.split != "IS":
                continue
            i = ts_to_idx[t.signal_ts]
            e_idx = ts_to_idx[t.entry_ts]
            x_idx = ts_to_idx[t.exit_ts]
            atr = atrs[i]
            risk = abs(t.entry_price - t.sl_price)
            min_low = min(candles[j]["l"] for j in range(e_idx, x_idx + 1))
            max_high = max(candles[j]["h"] for j in range(e_idx, x_idx + 1))
            dip3 = min(candles[j]["l"] for j in range(e_idx, min(len(candles), e_idx + 3)))
            rows.append({
                "sym": s,
                "net_r": t.net_r,
                "fee_r": t.fee_r,
                "funding_r": t.funding_r,
                "outcome": t.outcome,
                "bars": t.bars_held,
                "mae_r": (t.entry_price - min_low) / risk,
                "mfe_r": (max_high - t.entry_price) / risk,
                "dip_atr_3": (t.entry_price - dip3) / atr,
                "dist50": (candles[i]["c"] - e50[i]) / atr,
                "dist200": (candles[i]["c"] - e200[i]) / atr,
                "btc_24h": btc_24h.get(t.signal_ts, 0.0),
                "coin_24h": (candles[i]["c"] / candles[i - 24]["c"] - 1.0) if i >= 24 else 0.0,
            })

    sl_rows = [r for r in rows if r["outcome"] == "SL"]
    tp_rows = [r for r in rows if r["outcome"] == "TP2"]
    by_sym = defaultdict(list)
    for r in rows:
        by_sym[r["sym"]].append(r["net_r"])
    neg_syms = sum(1 for v in by_sym.values() if statistics.mean(v) < 0)

    def _sub(pred):
        g = [r for r in rows if pred(r)]
        if not g:
            return {"n": 0, "wr_pct": 0.0, "exp_r": 0.0}
        return {
            "n": len(g),
            "wr_pct": round(100.0 * sum(1 for x in g if x["net_r"] > 0) / len(g), 1),
            "exp_r": round(statistics.mean(x["net_r"] for x in g), 4),
        }

    return {
        "baseline_is": base_by_style,
        "all_tp2_n": len(rows),
        "avg_fee_r": round(statistics.mean(r["fee_r"] for r in rows), 4),
        "avg_funding_r": round(statistics.mean(r["funding_r"] for r in rows), 4),
        "avg_bars_held": round(statistics.mean(r["bars"] for r in rows), 1),
        "dip_ge_05_atr_in_3_bars_pct": round(100.0 * sum(1 for r in rows if r["dip_atr_3"] >= 0.5) / len(rows), 1),
        "sl_median_mfe_r": round(statistics.median(r["mfe_r"] for r in sl_rows), 2),
        "sl_reached_05r_pct": round(100.0 * sum(1 for r in sl_rows if r["mfe_r"] >= 0.5) / len(sl_rows), 1),
        "sl_reached_10r_pct": round(100.0 * sum(1 for r in sl_rows if r["mfe_r"] >= 1.0) / len(sl_rows), 1),
        "tp2_median_mae_r": round(statistics.median(r["mae_r"] for r in tp_rows), 2),
        "negative_symbols_count": neg_syms,
        "total_symbols": len(by_sym),
        "slices": {
            "btc_24h_ge_1_5pct": _sub(lambda r: r["btc_24h"] >= 0.015),
            "btc_24h_lt_1_5pct": _sub(lambda r: r["btc_24h"] < 0.015),
            "dist50_lt_1_atr": _sub(lambda r: r["dist50"] < 1.0),
            "dist50_ge_1_atr": _sub(lambda r: r["dist50"] >= 1.0),
            "coin_24h_lt_0": _sub(lambda r: r["coin_24h"] < 0.0),
            "coin_24h_ge_3pct": _sub(lambda r: r["coin_24h"] >= 0.03),
        },
    }


def _simulate_variant(
    variant: str,
    symbols: List[str],
    c1h: Dict[str, List[Dict[str, float]]],
    funding: Dict[str, FundingSchedule],
    btc_24h: Dict[int, float],
    rf: RegimeFilters,
    split_ts: int,
    style: str,
) -> List[TradeRecord]:
    trades: List[TradeRecord] = []
    for s in symbols:
        is_limit, sigs = generate_variant_signals(variant, s, c1h[s], funding[s], btc_24h, rf)
        if is_limit:
            trades.extend(simulate_limit_scanner_on_symbol(
                variant, s, "1H", c1h[s], sigs, funding[s], split_ts, style
            ))
        else:
            trades.extend(simulate_scanner_on_symbol(
                variant, s, "1H", c1h[s], sigs, funding[s], split_ts, style
            ))
    return trades


def main() -> None:
    t0 = time.time()
    symbols = list(DEFAULT_SYMBOLS)
    c1h = {s: fetch_history_candles(s, "1H", target_bars=8760, use_cache=True) for s in symbols}
    funding = {s: FundingSchedule(fetch_funding_history(s, max_calls=12, use_cache=True)) for s in symbols}

    starts = [c[0]["ts"] for c in c1h.values()]
    ends = [c[-1]["ts"] for c in c1h.values()]
    min_ts, max_ts = min(starts), max(ends)
    split_ts = int(min_ts + 0.70 * (max_ts - min_ts))

    rf = RegimeFilters(c1h)
    btc_24h = _btc_24h_map(c1h["BTC"])

    diagnosis = run_is_diagnosis(symbols, c1h, funding, btc_24h, split_ts)

    is_results: Dict[str, Dict[str, Any]] = {}
    cached_trades: Dict[Tuple[str, str], List[TradeRecord]] = {}

    for v in VARIANT_DESC:
        by_style: Dict[str, Any] = {}
        for style in EXIT_STYLES:
            tr = _simulate_variant(v, symbols, c1h, funding, btc_24h, rf, split_ts, style)
            cached_trades[(v, style)] = tr
            is_tr = [t for t in tr if t.split == "IS"]
            by_style[style] = compute_metrics(is_tr)
        best_style = max(EXIT_STYLES, key=lambda st: by_style[st]["expectancy_r"])
        is_results[v] = {
            "description": VARIANT_DESC[v],
            "best_exit_is": best_style,
            "is_best": by_style[best_style],
            "is_by_style": by_style,
        }

    eligible = [
        v for v in VARIANT_DESC
        if v != "L0_baseline" and is_results[v]["is_best"]["trades"] >= MIN_TRADES
    ]
    eligible.sort(key=lambda v: is_results[v]["is_best"]["expectancy_r"], reverse=True)
    finalists = eligible[:2]

    oos_results: Dict[str, Dict[str, Any]] = {}
    for v in ["L0_baseline"] + finalists:
        st = is_results[v]["best_exit_is"]
        tr = cached_trades[(v, st)]
        oos_tr = [t for t in tr if t.split == "OOS"]
        full_tr = tr
        m_is = is_results[v]["is_best"]
        m_oos = compute_metrics(oos_tr)
        m_full = compute_metrics(full_tr)
        qualifies = (
            m_is["expectancy_r"] > 0
            and m_oos["expectancy_r"] > 0
            and m_is["trades"] >= MIN_TRADES
            and m_oos["trades"] >= MIN_TRADES
        )
        inconclusive = (
            m_is["expectancy_r"] > 0
            and m_oos["expectancy_r"] > 0
            and m_is["trades"] >= MIN_TRADES
            and m_oos["trades"] < MIN_TRADES
        )
        oos_results[v] = {
            "exit_style": st,
            "IS": m_is,
            "OOS": m_oos,
            "FULL": m_full,
            "qualifies": qualifies,
            "inconclusive_oos_sample": inconclusive,
            "portfolio_long_full": simulate_portfolio(full_tr, 30.0, 0.75),
            "portfolio_long_oos": simulate_portfolio(oos_tr, 30.0, 0.75),
        }

    short_tr: List[TradeRecord] = []
    for s in symbols:
        sigs = [sg for sg in scan_viability(c1h[s], funding[s]) if sg.side == "SHORT"]
        short_tr.extend(simulate_scanner_on_symbol(
            "viability_1h", s, "1H", c1h[s], sigs, funding[s], split_ts, "all_tp2"
        ))

    portfolios: Dict[str, Any] = {
        "short_only_all_tp2": {
            "full": simulate_portfolio(short_tr, 30.0, 0.75),
            "oos": simulate_portfolio([t for t in short_tr if t.split == "OOS"], 30.0, 0.75),
        }
    }
    for v in ["L0_baseline"] + finalists:
        st = is_results[v]["best_exit_is"]
        long_tr = cached_trades[(v, st)]
        comb = long_tr + short_tr
        portfolios[f"{v}_plus_short_tp2"] = {
            "long_exit": st,
            "full": simulate_portfolio(comb, 30.0, 0.75),
            "oos": simulate_portfolio([t for t in comb if t.split == "OOS"], 30.0, 0.75),
        }

    qualifying = [v for v in finalists if oos_results[v]["qualifies"]]

    payload = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "elapsed_sec": round(time.time() - t0, 2),
        "dataset": {
            "symbols": symbols,
            "timeframe": "1H",
            "start_utc": ts_to_iso(min_ts),
            "end_utc": ts_to_iso(max_ts),
            "split_utc": ts_to_iso(split_ts),
        },
        "diagnosis_is": diagnosis,
        "is_results": is_results,
        "finalists": finalists,
        "oos_results": oos_results,
        "qualifying_variants": qualifying,
        "portfolios": portfolios,
    }

    os.makedirs(RESULTS_DIR, exist_ok=True)
    json_path = os.path.join(RESULTS_DIR, "long_research.json")
    with open(json_path, "w") as f:
        json.dump(payload, f, indent=2)

    lines: List[str] = [
        "# Investigacion de LONGs en Viability (1H, 12 perpetuos OKX)",
        "",
        f"- **Periodo**: {ts_to_iso(min_ts)} a {ts_to_iso(max_ts)} (corte IS/OOS 70/30 en {ts_to_iso(split_ts)})",
        f"- **Regla anti-overfitting**: diagnostico y seleccion SOLO en IS (n >= {MIN_TRADES}); maximo 2 finalistas validados una sola vez en OOS.",
        f"- **Regla de aprobacion**: Expectancy > 0 en IS y OOS, con n >= {MIN_TRADES} en ambos.",
        "",
        "## 1. Diagnostico en IS (solo entrenamiento)",
        "",
        f"- Baseline LONG `all_tp2`: n={diagnosis['baseline_is']['all_tp2']['trades']}, WR={diagnosis['baseline_is']['all_tp2']['win_rate_pct']}%, Exp={diagnosis['baseline_is']['all_tp2']['expectancy_r']:+.4f}R, PF={diagnosis['baseline_is']['all_tp2']['profit_factor']:.2f}.",
        f"- Baseline LONG `all_tp1`: n={diagnosis['baseline_is']['all_tp1']['trades']}, WR={diagnosis['baseline_is']['all_tp1']['win_rate_pct']}%, Exp={diagnosis['baseline_is']['all_tp1']['expectancy_r']:+.4f}R, PF={diagnosis['baseline_is']['all_tp1']['profit_factor']:.2f}.",
        f"- Costos promedio: comisiones {diagnosis['avg_fee_r']:.4f}R + funding {diagnosis['avg_funding_r']:.4f}R (~{diagnosis['avg_fee_r'] + diagnosis['avg_funding_r']:.2f}R). El edge bruto ya es negativo.",
        f"- El {diagnosis['dip_ge_05_atr_in_3_bars_pct']}% de las entradas cae >= 0.5 ATR dentro de las primeras 3 velas.",
        f"- En trades que tocan SL, la MFE mediana antes del SL es {diagnosis['sl_median_mfe_r']}R ({diagnosis['sl_reached_05r_pct']}% llega a +0.5R, {diagnosis['sl_reached_10r_pct']}% llega a +1.0R).",
        f"- Perseguir rallies hunde el resultado: con BTC 24h >= +1.5% (n={diagnosis['slices']['btc_24h_ge_1_5pct']['n']}), WR={diagnosis['slices']['btc_24h_ge_1_5pct']['wr_pct']}%, Exp={diagnosis['slices']['btc_24h_ge_1_5pct']['exp_r']:+.4f}R; con dist_EMA50 >= 1 ATR (n={diagnosis['slices']['dist50_ge_1_atr']['n']}), Exp={diagnosis['slices']['dist50_ge_1_atr']['exp_r']:+.4f}R vs {diagnosis['slices']['dist50_lt_1_atr']['exp_r']:+.4f}R cuando < 1 ATR.",
        f"- {diagnosis['negative_symbols_count']} de {diagnosis['total_symbols']} simbolos son negativos en IS.",
        "",
        "## 2. Evaluacion de variantes (IS todas; OOS solo finalistas y referencia)",
        "",
        "| Variante | Salida (IS) | IS n | IS Exp | IS PF | OOS n | OOS Exp | OOS PF | Veredicto |",
        "|---|---|---:|---:|---:|---:|---:|---:|---|",
    ]

    for v in VARIANT_DESC:
        r = is_results[v]
        ib = r["is_best"]
        st = r["best_exit_is"]
        if v in oos_results:
            ob = oos_results[v]["OOS"]
            if v == "L0_baseline":
                verd = "Referencia"
            elif oos_results[v]["qualifies"]:
                verd = "APROBADA"
            elif oos_results[v]["inconclusive_oos_sample"]:
                verd = "NO CONCLUYENTE (OOS n<100)"
            else:
                verd = "RECHAZADA"
            lines.append(
                f"| {v} | {st} | {ib['trades']} | {ib['expectancy_r']:+.4f}R | {ib['profit_factor']:.2f} | "
                f"{ob['trades']} | {ob['expectancy_r']:+.4f}R | {ob['profit_factor']:.2f} | {verd} |"
            )
        else:
            tag = "No elegible (IS n<100)" if ib["trades"] < MIN_TRADES else "No finalista"
            lines.append(
                f"| {v} | {st} | {ib['trades']} | {ib['expectancy_r']:+.4f}R | {ib['profit_factor']:.2f} | — | — | — | {tag} |"
            )

    lines.extend([
        "",
        "## 3. Simulacion de portafolio (30 USD, 0.75 USD riesgo/trade, 1 posicion a la vez)",
        "",
        "| Combinacion | 12m Equity final | 12m Max DD | 12m Racha perdedora | OOS Equity final | OOS Max DD |",
        "|---|---:|---:|---:|---:|---:|",
    ])
    for name, p in portfolios.items():
        pf = p["full"]
        po = p["oos"]
        lines.append(
            f"| {name} | {pf['final_equity_usd']:.2f} USD | {pf['max_dd_usd']:.2f} USD ({pf['max_dd_pct']:.1f}%) | "
            f"{pf['max_losing_streak']} | {po['final_equity_usd']:.2f} USD | {po['max_dd_usd']:.2f} USD ({po['max_dd_pct']:.1f}%) |"
        )

    lines.extend([
        "",
        "## 4. Veredicto",
        "",
        f"- **Finalistas elegidos en IS**: {', '.join(finalists) if finalists else 'Ninguno'}",
        f"- **Variantes aprobadas (IS>0, OOS>0, n>=100 en ambos)**: {', '.join(qualifying) if qualifying else 'NINGUNA'}",
        "",
        "Comando para reproducir: `cd backend && venv/bin/python -m backtest.long_research`",
    ])

    md_path = os.path.join(RESULTS_DIR, "long_research.md")
    with open(md_path, "w") as f:
        f.write("\n".join(lines) + "\n")

    print("\n".join(lines))
    print(f"\nSaved: {json_path} and {md_path} in {payload['elapsed_sec']}s")


if __name__ == "__main__":
    main()
