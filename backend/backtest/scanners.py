"""Price/volume/funding-only causal implementations of crypto-telegram-tracker scanners.

Every scanner evaluates bar t using ONLY candles[0..t] and funding <= candles[t]['ts'].
Components with no free historical archive (live OI, long/short account ratio,
taker buy/sell ratio, news sentiment, liquidation clusters, clock-time liquidity window)
are omitted and documented in SCANNER_META.
"""

from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional

from backtest.data import FundingSchedule
from backtest.indicators import (
    atr_series,
    bollinger_series,
    causal_4h_trend_from_1h,
    ema_series,
    parabolic_sar_series,
    rsi_series,
)


@dataclass
class Signal:
    idx: int                 # Bar index t where signal fires on close
    ts: int                  # Timestamp (ms) of bar t
    side: str                # "LONG" or "SHORT"
    atr: float               # ATR(14) at bar t
    sl_mode: str             # "atr" | "majors" | "scalp"
    sl_mult: float           # ATR multiplier for SL
    tp1_r: float             # TP1 in R
    tp2_r: float             # TP2 in R
    ema21: float = 0.0       # Used by scalp SL rule
    score: float = 0.0
    note: str = ""


SCANNER_META: Dict[str, Dict[str, Any]] = {
    "vol_breakout_15m": {
        "endpoint": "/api/vol-breakout-scan",
        "timeframe": "15m",
        "sl_tp_rule": "Fallback viability: SL 1.75 ATR(14), TP1 1.5R, TP2 3.0R",
        "approximations": "Sin taker buy/sell ratio ni OI 1h histórico; solo precio + volumen >= 1.8x + cuerpo limpio",
    },
    "vol_breakout_1h": {
        "endpoint": "/api/vol-breakout-scan (en 1H)",
        "timeframe": "1H",
        "sl_tp_rule": "Fallback viability: SL 1.75 ATR(14), TP1 1.5R, TP2 3.0R",
        "approximations": "Misma regla en 1H (rango 32h); sin taker flow ni OI histórico",
    },
    "scalp_15m": {
        "endpoint": "/api/scalp-scan (adaptado a 15m)",
        "timeframe": "15m",
        "sl_tp_rule": "Regla propia: SL min/max(EMA21, 1.15 ATR), TP1 1.0R, TP2 2.0R",
        "approximations": "Nativo 5m evaluado en 15m; sin taker flow ni ventana horaria de liquidez",
    },
    "ema_cross_1h": {
        "endpoint": "/api/ema-cross-scan",
        "timeframe": "1H",
        "sl_tp_rule": "Fallback viability: SL 1.75 ATR(14), TP1 1.5R, TP2 3.0R",
        "approximations": "Fiel al scanner original (100% precio: cruce EMA10 sobre/bajo 20/50/200)",
    },
    "ema_ribbon_1h": {
        "endpoint": "/api/ema-ribbon-scan",
        "timeframe": "1H",
        "sl_tp_rule": "Fallback viability: SL 1.75 ATR(14), TP1 1.5R, TP2 3.0R",
        "approximations": "Fiel al scanner original (100% precio, solo LONG en estado IGNICION)",
    },
    "squeeze_1h": {
        "endpoint": "/api/squeeze-scan (aprox 1H)",
        "timeframe": "1H",
        "sl_tp_rule": "Regla propia fallback: SL 1.5 ATR(14), TP1 1.5R, TP2 3.0R",
        "approximations": "Nativo 5m aproximado en 1H; sin OI, sin L/S ratio ni taker ratio; usa funding histórico OKX + coiling + SAR + vol",
    },
    "majors_1h": {
        "endpoint": "/api/majors-scan (cripto perps)",
        "timeframe": "1H",
        "sl_tp_rule": "Regla propia: SL max(1.35 ATR, 0.7%), TP1 1.2R, TP2 2.2R",
        "approximations": "Usa 1H + 4H resampleado causal; sin OI ni taker flow ni acciones tokenizadas",
    },
    "viability_1h": {
        "endpoint": "compute_viability (regla mecánica)",
        "timeframe": "1H",
        "sl_tp_rule": "Regla propia: SL 1.75 ATR(14), TP1 1.0R, TP2 2.0R",
        "approximations": "Regla mecánica de tendencia (EMA20/50/200 + RSI + cercanía EMA20 + vol) con SL/TP exactos de viability; sin noticias ni clusters de liquidación",
    },
}

SKIPPED_SCANNERS = [
    ("/api/alpha-scan", "Depende de listados Binance Alpha en vivo (tokens recién listados sin historial de perpetuos OKX)."),
    ("/api/spot-scan", "Solo mercado spot; Armando opera futuros perpetuos."),
    ("/api/square-scan", "Depende de publicaciones en vivo de Binance Square (sin archivo histórico)."),
    ("/api/scan y componentes live de /api/viability", "Dependen de sentimiento de noticias y clusters de liquidación en vivo (sin feed histórico gratuito)."),
    ("/api/majors-scan (acciones tokenizadas)", "Usa cotizaciones de acciones CNBC/Yahoo, no perpetuos de OKX (sí se probó la parte de cripto majors)."),
]


def scan_vol_breakout(
    candles: List[Dict[str, float]],
    funding: Optional[FundingSchedule] = None,
    range_bars: int = 32,
) -> List[Signal]:
    """Causal /api/vol-breakout-scan (price + volume + candle body pillars)."""
    n = len(candles)
    if n < range_bars + 25:
        return []
    atrs = atr_series(candles, 14)
    signals: List[Signal] = []

    for i in range(max(range_bars, 20), n - 1):
        atr = atrs[i]
        if not atr or atr <= 0:
            continue
        r0 = i - range_bars
        rng_hi = max(candles[j]["h"] for j in range(r0, i))
        rng_lo = min(candles[j]["l"] for j in range(r0, i))

        c_now = candles[i]["c"]
        c_prev = candles[i - 1]["c"]
        side = None
        level = 0.0
        if c_now > rng_hi and c_prev <= rng_hi:
            side, level = "LONG", rng_hi
        elif c_now < rng_lo and c_prev >= rng_lo:
            side, level = "SHORT", rng_lo
        if not side:
            continue

        avg_v = sum(candles[j]["v"] for j in range(i - 20, i)) / 20.0
        vol_ratio = (candles[i]["v"] / avg_v) if avg_v > 0 else 1.0
        if vol_ratio < 1.8:
            continue

        h_i = candles[i]["h"]
        l_i = candles[i]["l"]
        o_i = candles[i]["o"]
        bar_rng = h_i - l_i
        if bar_rng <= 0:
            continue
        body = abs(c_now - o_i) / bar_rng
        wick = ((h_i - max(o_i, c_now)) / bar_rng) if side == "LONG" else ((min(o_i, c_now) - l_i) / bar_rng)
        if body < 0.5 or wick > 0.35:
            continue

        beyond = ((c_now - level) / atr) if side == "LONG" else ((level - c_now) / atr)
        if beyond > 2.0:
            continue

        signals.append(Signal(
            idx=i, ts=int(candles[i]["ts"]), side=side, atr=atr,
            sl_mode="atr", sl_mult=1.75, tp1_r=1.5, tp2_r=3.0,
            score=min(100.0, 50.0 + vol_ratio * 10.0),
            note=f"vol={vol_ratio:.2f}x body={body:.2f}",
        ))
    return signals


def scan_ema_cross(
    candles: List[Dict[str, float]],
    funding: Optional[FundingSchedule] = None,
) -> List[Signal]:
    """Causal /api/ema-cross-scan: fresh EMA10 cross above/below EMA20, 50, and 200."""
    n = len(candles)
    if n < 210:
        return []
    closes = [c["c"] for c in candles]
    s10 = ema_series(closes, 10)
    s20 = ema_series(closes, 20)
    s50 = ema_series(closes, 50)
    s200 = ema_series(closes, 200)
    atrs = atr_series(candles, 14)

    def _pos(e10, e20, e50, e200):
        if None in (e10, e20, e50, e200):
            return None
        if e10 > e20 and e10 > e50 and e10 > e200:
            return "ABOVE"
        if e10 < e20 and e10 < e50 and e10 < e200:
            return "BELOW"
        return "MIXED"

    signals: List[Signal] = []
    for i in range(201, n - 1):
        atr = atrs[i]
        if not atr or atr <= 0:
            continue
        before = _pos(s10[i - 1], s20[i - 1], s50[i - 1], s200[i - 1])
        after = _pos(s10[i], s20[i], s50[i], s200[i])
        if before is None or after is None:
            continue
        e10 = s10[i]
        price = closes[i]
        vs10 = ((price - e10) / e10) * 100.0 if e10 else 0.0

        if before != "ABOVE" and after == "ABOVE":
            if price >= e10 and vs10 <= 3.5:
                signals.append(Signal(
                    idx=i, ts=int(candles[i]["ts"]), side="LONG", atr=atr,
                    sl_mode="atr", sl_mult=1.75, tp1_r=1.5, tp2_r=3.0,
                    score=85.0, note="GOLDEN",
                ))
        elif before != "BELOW" and after == "BELOW":
            if price <= e10 and vs10 >= -3.5:
                signals.append(Signal(
                    idx=i, ts=int(candles[i]["ts"]), side="SHORT", atr=atr,
                    sl_mode="atr", sl_mult=1.75, tp1_r=1.5, tp2_r=3.0,
                    score=85.0, note="DEATH",
                ))
    return signals


def scan_ema_ribbon(
    candles: List[Dict[str, float]],
    funding: Optional[FundingSchedule] = None,
) -> List[Signal]:
    """Causal /api/ema-ribbon-scan: LONG-only IGNICION state with score >= 50."""
    n = len(candles)
    if n < 220:
        return []
    closes = [c["c"] for c in candles]
    s10 = ema_series(closes, 10)
    s20 = ema_series(closes, 20)
    s50 = ema_series(closes, 50)
    s200 = ema_series(closes, 200)
    atrs = atr_series(candles, 14)

    widths: List[Optional[float]] = [None] * n
    mids: List[Optional[float]] = [None] * n
    his: List[Optional[float]] = [None] * n
    los: List[Optional[float]] = [None] * n
    spans: List[Optional[float]] = [None] * n

    for i in range(199, n):
        e10, e20, e50, e200 = s10[i], s20[i], s50[i], s200[i]
        if None in (e10, e20, e50, e200):
            continue
        hi = max(e10, e20, e50, e200)
        lo = min(e10, e20, e50, e200)
        span = hi - lo
        px = closes[i]
        if px <= 0:
            continue
        widths[i] = (span / px) * 100.0
        mids[i] = (hi + lo) / 2.0
        his[i] = hi
        los[i] = lo
        spans[i] = span

    signals: List[Signal] = []
    for i in range(212, n - 1):
        w = widths[i]
        wp = widths[i - 12]
        atr = atrs[i]
        if w is None or wp is None or not atr or atr <= 0:
            continue
        e10, e20, e50, e200 = s10[i], s20[i], s50[i], s200[i]
        price = closes[i]
        shrinking = w < wp * 0.82
        expanding = w > wp * 1.22
        was_tight = wp <= 1.35
        span_atr = spans[i] / atr
        tight = w <= 1.2 or span_atr <= 0.9
        very_tight = w <= 0.7 or span_atr <= 0.55
        micro_up = e10 > e20
        stacked_up = e10 >= e20 >= e50 and e50 >= e200 * 0.997
        above_mid = price >= mids[i]
        above_all = price >= his[i] * 0.999
        below_all = price <= los[i] * 1.001

        if tight and not (expanding and micro_up and above_mid and w <= 1.75):
            state = "COMPRIMIDO"
        elif (was_tight or shrinking) and expanding and micro_up and above_mid and w <= 1.75:
            state = "IGNICION"
        elif stacked_up and w >= 1.8 and above_mid:
            state = "EXPANDIDO"
        else:
            state = "NEUTRO"

        if state != "IGNICION":
            continue

        score = 0
        if tight:
            score += 36
        if very_tight:
            score += 18
        if shrinking:
            score += 14
        if above_mid:
            score += 12
        if micro_up:
            score += 12
        if stacked_up:
            score += 8
        score += 18  # IGNICION
        if above_all and tight:
            score += 8
        if below_all:
            score -= 18
        if e10 < e20 and price < e20:
            score -= 10
        score = max(0, min(100, score))

        if score >= 50:
            signals.append(Signal(
                idx=i, ts=int(candles[i]["ts"]), side="LONG", atr=atr,
                sl_mode="atr", sl_mult=1.75, tp1_r=1.5, tp2_r=3.0,
                score=float(score), note=f"IGNICION w={w:.2f}%",
            ))
    return signals


def scan_squeeze(
    candles: List[Dict[str, float]],
    funding: Optional[FundingSchedule] = None,
) -> List[Signal]:
    """Causal price/volume/funding approximation of /api/squeeze-scan on 1H bars."""
    n = len(candles)
    if n < 30:
        return []
    closes = [c["c"] for c in candles]
    e9 = ema_series(closes, 9)
    e21 = ema_series(closes, 21)
    rsis = rsi_series(closes, 14)
    atrs = atr_series(candles, 14)
    sars = parabolic_sar_series(candles)

    signals: List[Signal] = []
    for i in range(25, n - 1):
        atr = atrs[i]
        ema9 = e9[i]
        ema21 = e21[i]
        rsi = rsis[i]
        sar = sars[i]
        if None in (atr, ema9, ema21, rsi, sar) or atr <= 0:
            continue

        px = closes[i]
        c_24 = candles[i - 24]["c"]
        chg_24h = ((px - c_24) / c_24) * 100.0 if c_24 > 0 else 0.0
        abs_chg = abs(chg_24h)
        if abs_chg < 0.25 or abs_chg > 12.0:
            continue

        avg_v = sum(candles[j]["v"] for j in range(i - 12, i)) / 12.0
        vol_r = (candles[i]["v"] / avg_v) if avg_v > 0 else 1.0
        chg1 = ((px - candles[i - 1]["c"]) / candles[i - 1]["c"]) * 100.0 if candles[i - 1]["c"] > 0 else 0.0

        fr = funding.latest_rate_at(int(candles[i]["ts"])) if funding else 0.0

        if ema9 > ema21 and (fr < 0 or chg_24h >= 0):
            side = "LONG"
        elif ema9 < ema21 and (fr > 0 or chg_24h < 0):
            side = "SHORT"
        else:
            side = "SHORT" if chg_24h < 0 else "LONG"

        # Prior compression (coiling over bars i-15..i-3)
        hi_p = max(candles[j]["h"] for j in range(i - 15, i - 2))
        lo_p = min(candles[j]["l"] for j in range(i - 15, i - 2))
        coiled = (hi_p - lo_p) <= 2.4 * atr

        if side == "LONG":
            dist_21 = (px - ema21) / atr
            dist_9 = (px - ema9) / atr
            already_spiked = chg1 >= 3.6 or rsi >= 71 or dist_21 >= 1.45
            needs_pullback = (not already_spiked) and (dist_21 > 0.82 or dist_9 > 0.55 or rsi >= 65)
            funding_sq = fr <= -0.00015
        else:
            dist_21 = (ema21 - px) / atr
            dist_9 = (ema9 - px) / atr
            already_spiked = chg1 <= -3.6 or rsi <= 29 or dist_21 >= 1.45
            needs_pullback = (not already_spiked) and (dist_21 > 0.82 or dist_9 > 0.55 or rsi <= 35)
            funding_sq = fr >= 0.00015

        sar_side = sar["side"]
        sar_bars = int(sar["bars_since_flip"])
        sar_fresh = (sar_side == side) and (sar_bars <= 6) and (not already_spiked)

        if already_spiked or abs_chg > 9.5 or (sar_side == side and sar_bars >= 12):
            stage = "TARDE"
        elif needs_pullback:
            stage = "PULLBACK"
        else:
            stage = "TEMPRANO"

        # Trigger on SQUEEZE_ARRANQUE or VOLUMEN_ARRANQUE
        if stage == "TEMPRANO" and vol_r >= 1.25 and (coiled or sar_fresh or funding_sq):
            signals.append(Signal(
                idx=i, ts=int(candles[i]["ts"]), side=side, atr=atr,
                sl_mode="atr", sl_mult=1.5, tp1_r=1.5, tp2_r=3.0,
                score=70.0, note=f"coiled={coiled} sar={sar_fresh} vol={vol_r:.2f}x",
            ))
    return signals


def scan_majors(
    candles: List[Dict[str, float]],
    funding: Optional[FundingSchedule] = None,
) -> List[Signal]:
    """Causal /api/majors-scan on 1H + resampled 4H candles (crypto perps)."""
    n = len(candles)
    if n < 220:
        return []
    closes = [c["c"] for c in candles]
    e10 = ema_series(closes, 10)
    e20 = ema_series(closes, 20)
    e50 = ema_series(closes, 50)
    e200 = ema_series(closes, 200)
    rsis = rsi_series(closes, 14)
    atrs = atr_series(candles, 14)
    bbs = bollinger_series(closes, 20, 2.0)
    sars = parabolic_sar_series(candles)
    tf4h = causal_4h_trend_from_1h(candles)

    signals: List[Signal] = []
    for i in range(212, n - 1):
        atr = atrs[i]
        ema20, ema50, ema200 = e20[i], e50[i], e200[i]
        rsi = rsis[i]
        bb = bbs[i]
        sar = sars[i]
        if None in (atr, ema20, ema50, ema200, rsi, bb, sar) or atr <= 0:
            continue

        px = closes[i]
        bull_pts = 50.0
        bear_pts = 50.0

        # 1. 1H EMA structure
        if px > ema50 and ema50 >= ema200:
            bull_pts += 14
            bear_pts -= 10
        elif px < ema50 and ema50 <= ema200:
            bear_pts += 14
            bull_pts -= 10
        elif px > ema50:
            bull_pts += 7
        elif px < ema50:
            bear_pts += 7

        # 2. 4H trend
        if tf4h[i] == "BULLISH":
            bull_pts += 8
        elif tf4h[i] == "BEARISH":
            bear_pts += 8

        # 3. Parabolic SAR + Volume confluence (OI omitted)
        avg_v = sum(candles[j]["v"] for j in range(i - 12, i)) / 12.0
        vol_ok = (candles[i]["v"] / avg_v) >= 1.2 if avg_v > 0 else False
        sar_side = sar["side"]
        fresh_flip = int(sar["bars_since_flip"]) <= 4
        if sar_side == "LONG":
            bull_pts += (12 if fresh_flip else 8) if vol_ok else 4
            if vol_ok and fresh_flip:
                bear_pts -= 6
        elif sar_side == "SHORT":
            bear_pts += (12 if fresh_flip else 8) if vol_ok else 4
            if vol_ok and fresh_flip:
                bull_pts -= 6

        # 4. Oversold / Overbought BB bounce
        bb_lo, _, bb_hi = bb
        if rsi < 34 and px <= bb_lo * 1.008:
            bull_pts += 9
            bear_pts -= 8
        elif rsi > 72 and px >= bb_hi * 0.992:
            bear_pts += 7
            bull_pts -= 6

        direction = "LONG" if bull_pts >= bear_pts else "SHORT"
        raw_score = bull_pts if direction == "LONG" else bear_pts

        dist_ema_atr = ((px - ema20) / atr) if direction == "LONG" else ((ema20 - px) / atr)
        is_stretched = (
            dist_ema_atr > 0.92
            or (direction == "LONG" and rsi >= 69)
            or (direction == "SHORT" and rsi <= 31)
        )
        if dist_ema_atr > 1.6:
            raw_score -= 8
        score = max(38.0, min(96.0, raw_score))

        # Top pick READY_MARKET threshold from get_majors_scan
        if score >= 65.0 and not is_stretched:
            signals.append(Signal(
                idx=i, ts=int(candles[i]["ts"]), side=direction, atr=atr,
                sl_mode="majors", sl_mult=1.35, tp1_r=1.2, tp2_r=2.2,
                score=score, note=f"score={score:.1f} 4h={tf4h[i]}",
            ))
    return signals


def scan_scalp(
    candles: List[Dict[str, float]],
    funding: Optional[FundingSchedule] = None,
) -> List[Signal]:
    """Causal /api/scalp-scan adapted to 15m bars (without live taker flow or clock window)."""
    n = len(candles)
    if n < 30:
        return []
    closes = [c["c"] for c in candles]
    e9 = ema_series(closes, 9)
    e21 = ema_series(closes, 21)
    rsis = rsi_series(closes, 14)
    atrs = atr_series(candles, 14)

    signals: List[Signal] = []
    for i in range(24, n - 1):
        atr = atrs[i]
        ema9 = e9[i]
        ema21 = e21[i]
        rsi = rsis[i]
        if None in (atr, ema9, ema21, rsi) or atr <= 0:
            continue

        px = closes[i]
        avg_v = sum(candles[j]["v"] for j in range(i - 12, i)) / 12.0
        vol_ratio = (candles[i]["v"] / avg_v) if avg_v > 0 else 1.0
        dist_9 = (px - ema9) / atr
        last3_green = sum(1 for j in range(i - 2, i + 1) if candles[j]["c"] >= candles[j]["o"])
        last3_red = 3 - last3_green

        # 12-bar rolling VWAP
        pv = sum(((candles[j]["h"] + candles[j]["l"] + candles[j]["c"]) / 3.0) * candles[j]["v"] for j in range(i - 11, i + 1))
        vv = sum(candles[j]["v"] for j in range(i - 11, i + 1))
        vwap = (pv / vv) if vv > 0 else px
        vwap_atr = (px - vwap) / atr

        fr = funding.latest_rate_at(int(candles[i]["ts"])) if funding else 0.0

        slong = 0
        sshort = 0
        if ema9 > ema21:
            slong += 22
        elif ema9 < ema21:
            sshort += 22
        if px >= ema9:
            slong += 10
        if px <= ema9:
            sshort += 10
        if abs(dist_9) <= 0.4:
            if px >= ema21:
                slong += 16
            if px <= ema21:
                sshort += 16
        elif abs(dist_9) >= 0.9:
            if dist_9 > 0:
                slong -= 18
            else:
                sshort -= 18
        if 45 <= rsi <= 68:
            slong += 10
        elif rsi > 74:
            slong -= 16
        if 32 <= rsi <= 55:
            sshort += 10
        elif rsi < 26:
            sshort -= 16
        if last3_green >= 2:
            slong += 10
        if last3_red >= 2:
            sshort += 10
        if vol_ratio >= 1.25:
            slong += 8
            sshort += 8
        if abs(vwap_atr) >= 1.15:
            if vwap_atr > 0:
                slong -= 12
            else:
                sshort -= 12
        if fr >= 0.001:
            slong -= 6
        elif fr <= -0.001:
            sshort -= 6

        side = "LONG" if slong >= sshort else "SHORT"
        score = slong if side == "LONG" else sshort

        # GO threshold from classify_scalp_setup
        if score >= 62 and abs(dist_9) <= 0.45:
            signals.append(Signal(
                idx=i, ts=int(candles[i]["ts"]), side=side, atr=atr,
                sl_mode="scalp", sl_mult=1.15, tp1_r=1.0, tp2_r=2.0,
                ema21=ema21, score=float(score), note=f"score={score} rsi={rsi:.0f}",
            ))
    return signals


def scan_viability(
    candles: List[Dict[str, float]],
    funding: Optional[FundingSchedule] = None,
) -> List[Signal]:
    """Mechanical compute_viability baseline: aligned EMA20/50/200 pullback + SL 1.75 ATR, TP1 1R, TP2 2R."""
    n = len(candles)
    if n < 210:
        return []
    closes = [c["c"] for c in candles]
    e20 = ema_series(closes, 20)
    e50 = ema_series(closes, 50)
    e200 = ema_series(closes, 200)
    rsis = rsi_series(closes, 14)
    atrs = atr_series(candles, 14)

    signals: List[Signal] = []
    for i in range(205, n - 1):
        atr = atrs[i]
        ema20, ema50, ema200, rsi = e20[i], e50[i], e200[i], rsis[i]
        if None in (atr, ema20, ema50, ema200, rsi) or atr <= 0:
            continue
        px = closes[i]
        avg_v = sum(candles[j]["v"] for j in range(i - 12, i)) / 12.0
        vol_r = (candles[i]["v"] / avg_v) if avg_v > 0 else 1.0
        if vol_r < 1.1:
            continue

        # LONG: bullish stack, price pulled back near EMA20 and closed above it
        if ema20 > ema50 > ema200 and 45 <= rsi <= 65:
            dist = (px - ema20) / atr
            if 0.0 <= dist <= 0.75 and candles[i]["l"] <= ema20 + 0.25 * atr and px > candles[i]["o"]:
                signals.append(Signal(
                    idx=i, ts=int(candles[i]["ts"]), side="LONG", atr=atr,
                    sl_mode="atr", sl_mult=1.75, tp1_r=1.0, tp2_r=2.0,
                    score=75.0, note="LONG_PULLBACK",
                ))
        elif ema20 < ema50 < ema200 and 35 <= rsi <= 55:
            dist = (ema20 - px) / atr
            if 0.0 <= dist <= 0.75 and candles[i]["h"] >= ema20 - 0.25 * atr and px < candles[i]["o"]:
                signals.append(Signal(
                    idx=i, ts=int(candles[i]["ts"]), side="SHORT", atr=atr,
                    sl_mode="atr", sl_mult=1.75, tp1_r=1.0, tp2_r=2.0,
                    score=75.0, note="SHORT_PULLBACK",
                ))
    return signals


SCANNERS: Dict[str, Callable[[List[Dict[str, float]], Optional[FundingSchedule]], List[Signal]]] = {
    "vol_breakout_15m": lambda c, f: scan_vol_breakout(c, f, range_bars=32),
    "vol_breakout_1h": lambda c, f: scan_vol_breakout(c, f, range_bars=32),
    "scalp_15m": scan_scalp,
    "ema_cross_1h": scan_ema_cross,
    "ema_ribbon_1h": scan_ema_ribbon,
    "squeeze_1h": scan_squeeze,
    "majors_1h": scan_majors,
    "viability_1h": scan_viability,
}
