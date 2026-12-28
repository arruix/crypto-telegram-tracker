"""Causal market-regime filters for the OKX scanner backtest.

A higher-timeframe (HTF) candle (4H or 1D UTC) is only used once it is COMPLETED,
i.e. at the close of the 1H bar that ends it. At 1H bar t (signal evaluated on the
close of bar t) the regime uses the last HTF candle whose end time is
<= close_time(t) = ts[t] + 1h. Incomplete buckets (e.g. the first partial bucket
of the dataset, or buckets with missing 1H bars) are never used.

Regime of a reference series at bar t:
  BULL  if HTF close > EMA(period) of HTF closes
  BEAR  if HTF close < EMA(period)
  NONE  if the EMA is not yet available (warm-up) or close == EMA
LONG signals pass only in BULL, SHORT signals pass only in BEAR.
"""

from bisect import bisect_right
from typing import Dict, List, Optional, Tuple

from backtest.indicators import ema_series

HOUR_MS = 3600_000
FOUR_H_MS = 4 * HOUR_MS
DAY_MS = 24 * HOUR_MS

BULL = "BULL"
BEAR = "BEAR"
NONE = "NONE"


def completed_htf_candles(
    candles_1h: List[Dict[str, float]], bucket_ms: int
) -> List[Tuple[int, float]]:
    """Return [(end_time_ms, close)] of COMPLETED HTF buckets built from 1H candles.

    A bucket [b, b + bucket_ms) is completed at the 1H bar whose close time equals
    b + bucket_ms, and only if all bucket_ms/1h hourly bars of the bucket exist.
    """
    per_bucket = bucket_ms // HOUR_MS
    present: Dict[int, int] = {}
    for c in candles_1h:
        b = (int(c["ts"]) // bucket_ms) * bucket_ms
        present[b] = present.get(b, 0) + 1

    out: List[Tuple[int, float]] = []
    for c in candles_1h:
        ts = int(c["ts"])
        close_time = ts + HOUR_MS
        if close_time % bucket_ms != 0:
            continue
        b = close_time - bucket_ms
        if present.get(b, 0) != per_bucket:
            continue  # partial bucket (dataset start or gap)
        out.append((close_time, float(c["c"])))
    return out


def htf_regime_at_1h(
    candles_1h: List[Dict[str, float]], bucket_ms: int, ema_period: int
) -> List[str]:
    """Regime (BULL/BEAR/NONE) known at the close of each 1H bar, using only completed HTF candles."""
    htf = completed_htf_candles(candles_1h, bucket_ms)
    ends = [e for e, _ in htf]
    closes = [c for _, c in htf]
    emas = ema_series(closes, ema_period)

    out: List[str] = []
    for c in candles_1h:
        close_time = int(c["ts"]) + HOUR_MS
        k = bisect_right(ends, close_time) - 1  # last HTF candle completed at or before close of this bar
        if k < 0 or emas[k] is None:
            out.append(NONE)
            continue
        if closes[k] > emas[k]:
            out.append(BULL)
        elif closes[k] < emas[k]:
            out.append(BEAR)
        else:
            out.append(NONE)
    return out


def regime_by_ts(candles_1h: List[Dict[str, float]], bucket_ms: int, ema_period: int) -> Dict[int, str]:
    regs = htf_regime_at_1h(candles_1h, bucket_ms, ema_period)
    return {int(c["ts"]): r for c, r in zip(candles_1h, regs)}


def side_allowed(side: str, regime: str) -> bool:
    if side == "LONG":
        return regime == BULL
    if side == "SHORT":
        return regime == BEAR
    return False


# Predefined filter variants (fixed before looking at any result; nothing tuned on OOS).
FILTERS: Dict[str, str] = {
    "none": "Sin filtro (referencia)",
    "long_only": "Solo LONG, sin filtro (referencia)",
    "short_only": "Solo SHORT, sin filtro (referencia)",
    "F1_sym_4h_ema200": "F1: tendencia propia, cierre 4H completado vs EMA200 4H",
    "F2_sym_1d_ema200": "F2: tendencia propia, cierre diario UTC completado vs EMA200 diaria (sin EMA = no operar)",
    "F2b_sym_1d_ema50": "F2b: alternativa declarada, cierre diario UTC completado vs EMA50 diaria",
    "F3_btc_4h_ema200": "F3: regimen de BTC, cierre 4H completado de BTC vs EMA200 4H",
    "F4_F1_and_F3": "F4: F1 y F3 de acuerdo",
}


class RegimeFilters:
    """Precomputes regime series for all symbols and applies a named filter to signals."""

    def __init__(self, candles_1h_by_sym: Dict[str, List[Dict[str, float]]], btc_symbol: str = "BTC"):
        self.sym_4h_200 = {s: regime_by_ts(c, FOUR_H_MS, 200) for s, c in candles_1h_by_sym.items()}
        self.sym_1d_200 = {s: regime_by_ts(c, DAY_MS, 200) for s, c in candles_1h_by_sym.items()}
        self.sym_1d_50 = {s: regime_by_ts(c, DAY_MS, 50) for s, c in candles_1h_by_sym.items()}
        btc = candles_1h_by_sym[btc_symbol]
        self.btc_4h_200 = regime_by_ts(btc, FOUR_H_MS, 200)

    def keep(self, variant: str, symbol: str, sig_ts: int, side: str) -> bool:
        if variant == "none":
            return True
        if variant == "long_only":
            return side == "LONG"
        if variant == "short_only":
            return side == "SHORT"
        if variant == "F1_sym_4h_ema200":
            return side_allowed(side, self.sym_4h_200[symbol].get(sig_ts, NONE))
        if variant == "F2_sym_1d_ema200":
            return side_allowed(side, self.sym_1d_200[symbol].get(sig_ts, NONE))
        if variant == "F2b_sym_1d_ema50":
            return side_allowed(side, self.sym_1d_50[symbol].get(sig_ts, NONE))
        if variant == "F3_btc_4h_ema200":
            return side_allowed(side, self.btc_4h_200.get(sig_ts, NONE))
        if variant == "F4_F1_and_F3":
            return (
                side_allowed(side, self.sym_4h_200[symbol].get(sig_ts, NONE))
                and side_allowed(side, self.btc_4h_200.get(sig_ts, NONE))
            )
        raise ValueError(f"Unknown filter variant: {variant}")

    def apply(self, variant: str, symbol: str, signals: list) -> list:
        return [s for s in signals if self.keep(variant, symbol, int(s.ts), s.side)]

    def coverage(self, candles_1h_by_sym: Dict[str, List[Dict[str, float]]]) -> Dict[str, Dict[str, Optional[str]]]:
        """First 1H bar (ISO) at which each regime series becomes available, per symbol."""
        from backtest.data import ts_to_iso

        def first_known(m: Dict[int, str]) -> Optional[str]:
            for ts in sorted(m):
                if m[ts] != NONE:
                    return ts_to_iso(ts)
            return None

        return {
            s: {
                "4h_ema200_first_known_bar": first_known(self.sym_4h_200[s]),
                "1d_ema200_first_known_bar": first_known(self.sym_1d_200[s]),
                "1d_ema50_first_known_bar": first_known(self.sym_1d_50[s]),
            }
            for s in candles_1h_by_sym
        }
