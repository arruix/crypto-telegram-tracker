"""Strictly causal (no look-ahead) technical indicators matching backend/main.py."""

import math
from typing import Dict, List, Optional, Tuple


def ema_series(values: List[float], period: int) -> List[Optional[float]]:
    """Causal EMA series: out[i] depends only on values[0..i]."""
    n = len(values)
    out: List[Optional[float]] = [None] * n
    if n < period or period <= 0:
        return out
    k = 2.0 / (period + 1)
    ema = sum(values[:period]) / period
    out[period - 1] = ema
    for i in range(period, n):
        ema = values[i] * k + ema * (1.0 - k)
        out[i] = ema
    return out


def atr_series(candles: List[Dict[str, float]], period: int = 14) -> List[Optional[float]]:
    """Causal Wilder ATR series: out[i] depends only on candles[0..i]."""
    n = len(candles)
    out: List[Optional[float]] = [None] * n
    if n < period + 1:
        return out
    trs: List[float] = [0.0] * n
    for i in range(1, n):
        h = candles[i]["h"]
        l = candles[i]["l"]
        pc = candles[i - 1]["c"]
        trs[i] = max(h - l, abs(h - pc), abs(l - pc))
    atr = sum(trs[1 : period + 1]) / period
    out[period] = atr
    for i in range(period + 1, n):
        atr = (atr * (period - 1) + trs[i]) / period
        out[i] = atr
    return out


def rsi_series(closes: List[float], period: int = 14) -> List[Optional[float]]:
    """Causal Wilder RSI series: out[i] depends only on closes[0..i]."""
    n = len(closes)
    out: List[Optional[float]] = [None] * n
    if n < period + 1:
        return out
    gains = 0.0
    losses = 0.0
    for i in range(1, period + 1):
        diff = closes[i] - closes[i - 1]
        if diff >= 0:
            gains += diff
        else:
            losses -= diff
    avg_g = gains / period
    avg_l = losses / period
    out[period] = 100.0 if avg_l == 0 else 100.0 - (100.0 / (1.0 + avg_g / avg_l))
    for i in range(period + 1, n):
        diff = closes[i] - closes[i - 1]
        g = diff if diff > 0 else 0.0
        l = -diff if diff < 0 else 0.0
        avg_g = (avg_g * (period - 1) + g) / period
        avg_l = (avg_l * (period - 1) + l) / period
        out[i] = 100.0 if avg_l == 0 else 100.0 - (100.0 / (1.0 + avg_g / avg_l))
    return out


def bollinger_series(
    closes: List[float], period: int = 20, num_std: float = 2.0
) -> List[Optional[Tuple[float, float, float]]]:
    """Causal Bollinger Bands (lower, mid, upper) at each bar i."""
    n = len(closes)
    out: List[Optional[Tuple[float, float, float]]] = [None] * n
    if n < period:
        return out
    for i in range(period - 1, n):
        window = closes[i - period + 1 : i + 1]
        mid = sum(window) / period
        var = sum((x - mid) ** 2 for x in window) / period
        sd = math.sqrt(var)
        out[i] = (mid - num_std * sd, mid, mid + num_std * sd)
    return out


def parabolic_sar_series(
    candles: List[Dict[str, float]], af_step: float = 0.02, af_max: float = 0.2
) -> List[Optional[Dict[str, object]]]:
    """Causal Parabolic SAR series returning {'side': 'LONG'|'SHORT', 'sar': float, 'bars_since_flip': int}."""
    n = len(candles)
    out: List[Optional[Dict[str, object]]] = [None] * n
    if n < 5:
        return out

    bull = candles[1]["c"] >= candles[0]["c"]
    ep = candles[1]["h"] if bull else candles[1]["l"]
    sar = candles[0]["l"] if bull else candles[0]["h"]
    af = af_step
    bars_since_flip = 0

    for i in range(2, n):
        h = candles[i]["h"]
        l = candles[i]["l"]
        prev_h = candles[i - 1]["h"]
        prev_l = candles[i - 1]["l"]
        prev2_h = candles[i - 2]["h"]
        prev2_l = candles[i - 2]["l"]

        sar = sar + af * (ep - sar)
        flipped = False
        if bull:
            sar = min(sar, prev_l, prev2_l)
            if l < sar:
                bull = False
                flipped = True
                sar = ep
                ep = l
                af = af_step
            else:
                if h > ep:
                    ep = h
                    af = min(af_max, af + af_step)
        else:
            sar = max(sar, prev_h, prev2_h)
            if h > sar:
                bull = True
                flipped = True
                sar = ep
                ep = h
                af = af_step
            else:
                if l < ep:
                    ep = l
                    af = min(af_max, af + af_step)

        bars_since_flip = 0 if flipped else (bars_since_flip + 1)
        out[i] = {
            "side": "LONG" if bull else "SHORT",
            "sar": sar,
            "bars_since_flip": bars_since_flip,
        }
    return out


def causal_4h_trend_from_1h(candles_1h: List[Dict[str, float]]) -> List[str]:
    """Causal 4H trend ('BULLISH'|'BEARISH'|'NEUTRAL') computed at each 1H bar i using only completed 4H buckets <= i."""
    n = len(candles_1h)
    out = ["NEUTRAL"] * n
    closes_4h: List[float] = []
    FOUR_H_MS = 4 * 60 * 60 * 1000
    k20 = 2.0 / 21.0
    k50 = 2.0 / 51.0
    ema20: Optional[float] = None
    ema50: Optional[float] = None
    current_trend = "NEUTRAL"

    for i in range(n):
        ts = int(candles_1h[i]["ts"])
        next_ts = ts + 3600_000
        if next_ts % FOUR_H_MS == 0:
            c = candles_1h[i]["c"]
            closes_4h.append(c)
            m = len(closes_4h)
            if m == 20:
                ema20 = sum(closes_4h[:20]) / 20.0
            elif m > 20 and ema20 is not None:
                ema20 = c * k20 + ema20 * (1.0 - k20)
            if m == 50:
                ema50 = sum(closes_4h[:50]) / 50.0
            elif m > 50 and ema50 is not None:
                ema50 = c * k50 + ema50 * (1.0 - k50)
            if ema20 is not None and ema50 is not None:
                if c > ema20 and ema20 > ema50:
                    current_trend = "BULLISH"
                elif c < ema20 and ema20 < ema50:
                    current_trend = "BEARISH"
                else:
                    current_trend = "NEUTRAL"
        out[i] = current_trend
    return out
