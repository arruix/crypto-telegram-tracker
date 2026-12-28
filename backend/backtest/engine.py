"""Honest no-look-ahead backtest simulator, metrics, IS/OOS split & portfolio simulation."""

from dataclasses import dataclass, asdict
from typing import Any, Dict, List, Optional, Tuple

from backtest.data import FundingSchedule, ts_to_iso
from backtest.scanners import Signal

DEFAULT_TAKER_FEE = 0.0005    # 0.05% per side
DEFAULT_SLIPPAGE = 0.0002     # 0.02% per side
DEFAULT_MAX_HOLD_BARS = 72    # 72 bars (72h on 1H, 18h on 15m)

EXIT_STYLES = ("all_tp1", "all_tp2", "half_tp1_be_tp2")


@dataclass
class TradeRecord:
    scanner: str
    symbol: str
    timeframe: str
    exit_style: str
    split: str                # "IS" or "OOS"
    side: str                 # "LONG" or "SHORT"
    signal_ts: int
    entry_ts: int
    exit_ts: int
    entry_price: float
    sl_price: float
    tp1_price: float
    tp2_price: float
    exit_price: float
    outcome: str              # "TP1" | "TP2" | "SL" | "TP1_BE" | "TP1_TIMEOUT" | "TIMEOUT"
    bars_held: int
    gross_r: float            # Before fees & funding (includes slippage)
    fee_r: float
    funding_r: float
    net_r: float
    funding_real_events: int
    funding_fallback_events: int


def compute_levels(sig: Signal, entry_price: float) -> Tuple[float, float, float]:
    """Compute (sl, tp1, tp2) anchored to entry_price using only bar-t indicators."""
    atr = sig.atr
    if sig.sl_mode == "majors":
        risk = max(atr * sig.sl_mult, entry_price * 0.007)
        sl = (entry_price - risk) if sig.side == "LONG" else (entry_price + risk)
    elif sig.sl_mode == "scalp":
        if sig.side == "LONG":
            sl = min(sig.ema21, entry_price - sig.sl_mult * atr) if sig.ema21 > 0 else (entry_price - sig.sl_mult * atr)
            if sl >= entry_price:
                sl = entry_price - sig.sl_mult * atr
        else:
            sl = max(sig.ema21, entry_price + sig.sl_mult * atr) if sig.ema21 > 0 else (entry_price + sig.sl_mult * atr)
            if sl <= entry_price:
                sl = entry_price + sig.sl_mult * atr
        risk = abs(entry_price - sl)
    else:
        risk = atr * sig.sl_mult
        sl = (entry_price - risk) if sig.side == "LONG" else (entry_price + risk)

    if sig.side == "LONG":
        tp1 = entry_price + sig.tp1_r * risk
        tp2 = entry_price + sig.tp2_r * risk
    else:
        tp1 = entry_price - sig.tp1_r * risk
        tp2 = entry_price - sig.tp2_r * risk
    return sl, tp1, tp2


def _leg_pnl_r(
    side: str,
    entry_px: float,
    raw_exit_px: float,
    risk: float,
    entry_ts: int,
    exit_ts: int,
    funding: Optional[FundingSchedule],
    taker_fee: float,
    slippage: float,
) -> Tuple[float, float, float, float, float, int, int]:
    """Return (actual_exit_px, gross_r, fee_r, funding_r, net_r, real_ev, fb_ev)."""
    if side == "LONG":
        exit_px = raw_exit_px * (1.0 - slippage)
        gross_r = (exit_px - entry_px) / risk
    else:
        exit_px = raw_exit_px * (1.0 + slippage)
        gross_r = (entry_px - exit_px) / risk

    fee_r = (taker_fee * (entry_px + exit_px)) / risk

    if funding is not None:
        sum_rate, real_ev, fb_ev = funding.sum_funding_between(entry_ts, exit_ts)
    else:
        sum_rate, real_ev, fb_ev = 0.0, 0, 0

    if side == "LONG":
        funding_r = (sum_rate * entry_px) / risk
    else:
        funding_r = -(sum_rate * entry_px) / risk

    net_r = gross_r - fee_r - funding_r
    return exit_px, gross_r, fee_r, funding_r, net_r, real_ev, fb_ev


def simulate_scanner_on_symbol(
    scanner_name: str,
    symbol: str,
    timeframe: str,
    candles: List[Dict[str, float]],
    signals: List[Signal],
    funding: Optional[FundingSchedule],
    split_ts: int,
    exit_style: str = "all_tp1",
    taker_fee: float = DEFAULT_TAKER_FEE,
    slippage: float = DEFAULT_SLIPPAGE,
    max_hold_bars: int = DEFAULT_MAX_HOLD_BARS,
) -> List[TradeRecord]:
    """Simulate one position at a time per symbol with strict no-look-ahead fills."""
    n = len(candles)
    trades: List[TradeRecord] = []
    next_allowed_signal_idx = 0

    for sig in signals:
        if sig.idx < next_allowed_signal_idx:
            continue
        entry_idx = sig.idx + 1
        if entry_idx >= n:
            break

        raw_entry = candles[entry_idx]["o"]
        if raw_entry <= 0:
            continue
        entry_px = raw_entry * (1.0 + slippage) if sig.side == "LONG" else raw_entry * (1.0 - slippage)
        sl_px, tp1_px, tp2_px = compute_levels(sig, entry_px)
        risk = abs(entry_px - sl_px)
        if risk <= 0:
            continue

        entry_ts = int(candles[entry_idx]["ts"])
        last_bar = min(n - 1, entry_idx + max_hold_bars - 1)

        if exit_style in ("all_tp1", "all_tp2"):
            target_px = tp1_px if exit_style == "all_tp1" else tp2_px
            target_label = "TP1" if exit_style == "all_tp1" else "TP2"
            exit_idx = last_bar
            raw_exit = candles[last_bar]["c"]
            outcome = "TIMEOUT"

            for j in range(entry_idx, last_bar + 1):
                h = candles[j]["h"]
                l = candles[j]["l"]
                if sig.side == "LONG":
                    hit_sl = l <= sl_px
                    hit_tp = h >= target_px
                else:
                    hit_sl = h >= sl_px
                    hit_tp = l <= target_px
                # Same-candle SL + TP => SL wins (conservative)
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
                exit_price=exit_px, outcome=outcome, bars_held=exit_idx - entry_idx + 1,
                gross_r=gross_r, fee_r=fee_r, funding_r=funding_r, net_r=net_r,
                funding_real_events=real_ev, funding_fallback_events=fb_ev,
            ))
            next_allowed_signal_idx = exit_idx

        elif exit_style == "half_tp1_be_tp2":
            tp1_hit_idx: Optional[int] = None
            exit_idx = last_bar
            raw_exit_leg2 = candles[last_bar]["c"]
            outcome = "TIMEOUT"

            for j in range(entry_idx, last_bar + 1):
                h = candles[j]["h"]
                l = candles[j]["l"]
                if tp1_hit_idx is None:
                    if sig.side == "LONG":
                        hit_sl = l <= sl_px
                        hit_tp1 = h >= tp1_px
                        hit_tp2 = h >= tp2_px
                    else:
                        hit_sl = h >= sl_px
                        hit_tp1 = l <= tp1_px
                        hit_tp2 = l <= tp2_px

                    if hit_sl:
                        exit_idx = j
                        raw_exit_leg2 = sl_px
                        outcome = "SL"
                        break
                    if hit_tp1:
                        tp1_hit_idx = j
                        if hit_tp2:
                            # Same bar reached TP2 without touching SL
                            exit_idx = j
                            raw_exit_leg2 = tp2_px
                            outcome = "TP2"
                            break
                else:
                    # Remaining 50% has stop moved to breakeven (raw_entry)
                    be_px = raw_entry
                    if sig.side == "LONG":
                        hit_be = l <= be_px
                        hit_tp2 = h >= tp2_px
                    else:
                        hit_be = h >= be_px
                        hit_tp2 = l <= tp2_px
                    # Conservative: same-bar BE + TP2 => BE wins
                    if hit_be:
                        exit_idx = j
                        raw_exit_leg2 = be_px
                        outcome = "TP1_BE"
                        break
                    if hit_tp2:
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
                if outcome == "TIMEOUT":
                    outcome = "TP1_TIMEOUT"
                _, g1, f1, fn1, n1, r1, fb1 = _leg_pnl_r(
                    sig.side, entry_px, tp1_px, risk, entry_ts, tp1_ts, funding, taker_fee, slippage
                )
                exit_px, g2, f2, fn2, n2, r2, fb2 = _leg_pnl_r(
                    sig.side, entry_px, raw_exit_leg2, risk, entry_ts, exit_ts, funding, taker_fee, slippage
                )
                gross_r = 0.5 * g1 + 0.5 * g2
                fee_r = 0.5 * f1 + 0.5 * f2
                funding_r = 0.5 * fn1 + 0.5 * fn2
                net_r = 0.5 * n1 + 0.5 * n2
                real_ev = max(r1, r2)
                fb_ev = max(fb1, fb2)

            trades.append(TradeRecord(
                scanner=scanner_name, symbol=symbol, timeframe=timeframe, exit_style=exit_style,
                split="IS" if entry_ts < split_ts else "OOS",
                side=sig.side, signal_ts=sig.ts, entry_ts=entry_ts, exit_ts=exit_ts,
                entry_price=entry_px, sl_price=sl_px, tp1_price=tp1_px, tp2_price=tp2_px,
                exit_price=exit_px, outcome=outcome, bars_held=exit_idx - entry_idx + 1,
                gross_r=gross_r, fee_r=fee_r, funding_r=funding_r, net_r=net_r,
                funding_real_events=real_ev, funding_fallback_events=fb_ev,
            ))
            next_allowed_signal_idx = exit_idx
        else:
            raise ValueError(f"Unknown exit_style: {exit_style}")

    return trades


def compute_metrics(trades: List[TradeRecord]) -> Dict[str, Any]:
    """Compute standard trading performance metrics in R."""
    ordered = sorted(trades, key=lambda t: t.entry_ts)
    n = len(ordered)
    if n == 0:
        return {
            "trades": 0, "win_rate_pct": 0.0, "avg_r_gross": 0.0,
            "expectancy_r": 0.0, "total_r": 0.0, "profit_factor": 0.0,
            "max_dd_r": 0.0, "max_losing_streak": 0, "avg_fee_r": 0.0,
            "avg_funding_r": 0.0,
        }

    wins = sum(1 for t in ordered if t.net_r > 0)
    gross_profit = sum(t.net_r for t in ordered if t.net_r > 0)
    gross_loss = sum(-t.net_r for t in ordered if t.net_r < 0)
    pf = (gross_profit / gross_loss) if gross_loss > 0 else (99.0 if gross_profit > 0 else 0.0)

    eq = 0.0
    peak = 0.0
    max_dd = 0.0
    streak = 0
    max_streak = 0
    for t in ordered:
        eq += t.net_r
        if eq > peak:
            peak = eq
        dd = peak - eq
        if dd > max_dd:
            max_dd = dd
        if t.net_r <= 0:
            streak += 1
            if streak > max_streak:
                max_streak = streak
        else:
            streak = 0

    return {
        "trades": n,
        "win_rate_pct": round((wins / n) * 100.0, 2),
        "avg_r_gross": round(sum(t.gross_r for t in ordered) / n, 4),
        "expectancy_r": round(sum(t.net_r for t in ordered) / n, 4),
        "total_r": round(sum(t.net_r for t in ordered), 2),
        "profit_factor": round(pf, 3),
        "max_dd_r": round(max_dd, 2),
        "max_losing_streak": max_streak,
        "avg_fee_r": round(sum(t.fee_r for t in ordered) / n, 4),
        "avg_funding_r": round(sum(t.funding_r for t in ordered) / n, 4),
    }


def compute_detailed_metrics(trades: List[TradeRecord]) -> Dict[str, Any]:
    """Metrics + LONG/SHORT split + best/worst symbols."""
    base = compute_metrics(trades)
    longs = [t for t in trades if t.side == "LONG"]
    shorts = [t for t in trades if t.side == "SHORT"]
    by_sym: Dict[str, List[TradeRecord]] = {}
    for t in trades:
        by_sym.setdefault(t.symbol, []).append(t)

    sym_rows = []
    for sym, s_trades in by_sym.items():
        m = compute_metrics(s_trades)
        sym_rows.append({"symbol": sym, **m})
    sym_rows.sort(key=lambda x: x["total_r"], reverse=True)

    return {
        **base,
        "long": compute_metrics(longs),
        "short": compute_metrics(shorts),
        "best_symbols": sym_rows[:3],
        "worst_symbols": list(reversed(sym_rows[-3:])) if sym_rows else [],
        "by_symbol": sym_rows,
    }


def simulate_portfolio(
    trades: List[TradeRecord],
    initial_equity_usd: float = 30.0,
    risk_per_trade_usd: float = 0.75,
) -> Dict[str, Any]:
    """Simulate Armando's rule: 1 position at a time across ALL symbols, fixed USD risk per trade."""
    ordered = sorted(trades, key=lambda t: (t.entry_ts, t.symbol))
    taken: List[TradeRecord] = []
    current_exit_ts = -1

    for t in ordered:
        if t.entry_ts > current_exit_ts:
            taken.append(t)
            current_exit_ts = t.exit_ts

    eq = initial_equity_usd
    peak = initial_equity_usd
    max_dd_usd = 0.0
    max_dd_pct = 0.0
    streak = 0
    max_streak = 0
    wins = 0

    for t in taken:
        pnl = t.net_r * risk_per_trade_usd
        eq += pnl
        if eq > peak:
            peak = eq
        dd = peak - eq
        if dd > max_dd_usd:
            max_dd_usd = dd
            max_dd_pct = (dd / peak) * 100.0 if peak > 0 else 0.0
        if pnl > 0:
            wins += 1
            streak = 0
        else:
            streak += 1
            if streak > max_streak:
                max_streak = streak

    n = len(taken)
    return {
        "initial_equity_usd": initial_equity_usd,
        "risk_per_trade_usd": risk_per_trade_usd,
        "trades_taken": n,
        "trades_skipped_overlap": len(ordered) - n,
        "win_rate_pct": round((wins / n) * 100.0, 2) if n else 0.0,
        "expectancy_r": round(sum(t.net_r for t in taken) / n, 4) if n else 0.0,
        "total_r": round(sum(t.net_r for t in taken), 2),
        "final_equity_usd": round(eq, 2),
        "net_pnl_usd": round(eq - initial_equity_usd, 2),
        "net_return_pct": round(((eq - initial_equity_usd) / initial_equity_usd) * 100.0, 2),
        "max_dd_usd": round(max_dd_usd, 2),
        "max_dd_pct": round(max_dd_pct, 2),
        "max_losing_streak": max_streak,
    }
