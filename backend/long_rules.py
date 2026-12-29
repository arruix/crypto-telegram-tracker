"""Shared viability scoring rules and LONG-side guards.

Single source of truth for the viability weights and verdict thresholds used by
every backend path (fresh compute, 5-minute cache, /api/viability weight
overrides). The frontend mirrors DEFAULT_VIABILITY_WEIGHTS only for its slider
defaults and does not send weights unless the user changes them.

LONG guards come from backend/backtest_results/long_research.md:
- price >= 1 ATR above EMA50 (1H): IS expectancy -0.53R vs -0.20R below it.
- large 24h gains did worse.
- LONGs were negative overall, so every LONG verdict is flagged SOLO OBSERVAR.
L1 / L9 shadow definitions are copied from backtest/long_research.py
(generate_variant_signals) and never change a verdict.
"""

from typing import Any, Dict, List, Optional, Sequence

# Default viability weights (sum = 1.00).
DEFAULT_VIABILITY_WEIGHTS: Dict[str, float] = {
    "sentiment": 0.10,
    "momentum": 0.10,
    "technical": 0.18,
    "volume": 0.11,
    "futures": 0.13,
    "history": 0.15,
    "btc": 0.13,
    "alignment": 0.10,
}

VERDICT_LEVELS = ["EVITAR", "PRECAUCION", "VIABLE", "EXCELENTE"]  # ascending

LONG_EXTENDED_ATR = 1.0          # price > 1 ATR (1H) above EMA50 (1H)
LONG_MOMENTUM_PEAK_PCT = 3.0     # momentum stops rising above +3% 24h
LONG_OBSERVE_NOTE = (
    "SOLO OBSERVAR: en el backtest de 12 meses los LONG de viabilidad fueron negativos "
    "(expectancy aprox. -0.31R en entrenamiento). No abras un LONG solo por este veredicto; "
    "úsalo para observar y registrar el resultado."
)


def merge_weights(weights: Optional[Dict[str, Any]]) -> Dict[str, float]:
    """Fill missing weight keys from the shared defaults."""
    out = dict(DEFAULT_VIABILITY_WEIGHTS)
    if weights:
        for k, v in weights.items():
            if k in out and v is not None:
                out[k] = float(v)
    return out


def weighted_viability_score(breakdown: Dict[str, Any], weights: Optional[Dict[str, Any]] = None) -> float:
    """Weighted score from a breakdown dict, normalized by the weight sum, clamped to [10, 98]."""
    w = merge_weights(weights)
    total = sum(w.values()) or 1.0
    raw = sum(float(breakdown.get(k, 50.0) if breakdown.get(k) is not None else 50.0) * w[k] for k in w) / total
    return round(max(10.0, min(98.0, raw)), 1)


def verdict_level_from_score(score: float) -> str:
    if score >= 80.0:
        return "EXCELENTE"
    if score >= 60.0:
        return "VIABLE"
    if score >= 40.0:
        return "PRECAUCION"
    return "EVITAR"


def verdict_texts(level: str, score: float):
    """Return (verdict_text, sentiment_summary) exactly as the legacy code produced them."""
    if level == "EXCELENTE":
        return (
            f"EXCELENTE VIABILIDAD ({score}%). Indicadores técnicos, tendencia de volumen y sentimiento alcista alineados. Alta probabilidad para abrir posición.",
            "Altamente Alcista",
        )
    if level == "VIABLE":
        return (
            f"VIABLE / FAVORABLE ({score}%). Estructura técnica sana y tendencia favorable de mercado. Adecuado con gestión de riesgo normal.",
            "Favorable",
        )
    if level == "PRECAUCION":
        return (
            f"PRECAUCIÓN / NEUTRAL ({score}%). Señales técnicas cruzadas o volatilidad incierta. Reduzca el apalancamiento.",
            "Neutral",
        )
    return (
        f"RIESGO ELEVADO / EVITAR ({score}%). Contradicciones graves en la estructura de mercado (tendencia contraria o sobrecompra/sobreventa).",
        "Bajista / De Riesgo",
    )


def downgrade_extended_long(level: str) -> str:
    """At least one level down, and never better than PRECAUCION."""
    idx = VERDICT_LEVELS.index(level)
    new_idx = max(0, idx - 1)
    cap = VERDICT_LEVELS.index("PRECAUCION")
    return VERDICT_LEVELS[min(new_idx, cap)]


def long_ema50_distance_atr(price: float, ema50_1h: Optional[float], atr_1h: Optional[float]) -> Optional[float]:
    if not price or price <= 0 or not ema50_1h or ema50_1h <= 0 or not atr_1h or atr_1h <= 0:
        return None
    return (price - ema50_1h) / atr_1h


def long_momentum_score(change_24h: float) -> float:
    """LONG momentum: legacy 50 + 10*chg up to +3% 24h; above +3% it decreases 10 pts per extra %."""
    chg = float(change_24h or 0.0)
    if chg <= LONG_MOMENTUM_PEAK_PCT:
        return max(0.0, min(100.0, 50.0 + chg * 10.0))
    peak = 50.0 + LONG_MOMENTUM_PEAK_PCT * 10.0
    return max(0.0, min(100.0, peak - (chg - LONG_MOMENTUM_PEAK_PCT) * 10.0))


def long_alignment_base(change_24h: float) -> float:
    """LONG alignment no longer rewards a positive 24h gain (momentum already does)."""
    chg = float(change_24h or 0.0)
    if chg < -2.0:
        return 25.0
    return 50.0


def long_wait_for_pullback(trade_side: str, wait_for_structure: bool, has_support_below: bool) -> bool:
    """LONG with exhaustion (>=20) and no nearby support: no market entry, wait for a pullback."""
    return trade_side == "LONG" and bool(wait_for_structure) and not has_support_below


# ---------------------------------------------------------------------------
# Shadow L1 / L9 (definitions from backtest/long_research.py)
# ---------------------------------------------------------------------------

def _ema_series(values: Sequence[float], period: int) -> List[Optional[float]]:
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


def _atr_series(c: Sequence[Dict[str, float]], period: int = 14) -> List[Optional[float]]:
    n = len(c)
    out: List[Optional[float]] = [None] * n
    if n < period + 1:
        return out
    trs = [0.0] * n
    for i in range(1, n):
        trs[i] = max(c[i]["h"] - c[i]["l"], abs(c[i]["h"] - c[i - 1]["c"]), abs(c[i]["l"] - c[i - 1]["c"]))
    atr = sum(trs[1: period + 1]) / period
    out[period] = atr
    for i in range(period + 1, n):
        atr = (atr * (period - 1) + trs[i]) / period
        out[i] = atr
    return out


def _rsi_series(closes: Sequence[float], period: int = 14) -> List[Optional[float]]:
    n = len(closes)
    out: List[Optional[float]] = [None] * n
    if n < period + 1:
        return out
    gains = losses = 0.0
    for i in range(1, period + 1):
        d = closes[i] - closes[i - 1]
        gains += max(d, 0.0)
        losses += max(-d, 0.0)
    ag, al = gains / period, losses / period
    out[period] = 100.0 if al == 0 else 100.0 - 100.0 / (1.0 + ag / al)
    for i in range(period + 1, n):
        d = closes[i] - closes[i - 1]
        ag = (ag * (period - 1) + max(d, 0.0)) / period
        al = (al * (period - 1) + max(-d, 0.0)) / period
        out[i] = 100.0 if al == 0 else 100.0 - 100.0 / (1.0 + ag / al)
    return out


def klines_to_candles(klines: Sequence[Sequence[Any]]) -> List[Dict[str, float]]:
    """Binance-style kline arrays -> dict candles."""
    out = []
    for k in klines or []:
        try:
            out.append({
                "ts": int(k[0]), "o": float(k[1]), "h": float(k[2]), "l": float(k[3]),
                "c": float(k[4]), "v": float(k[5]),
                "close_ts": int(k[6]) if len(k) > 6 else int(k[0]) + 3600_000 - 1,
            })
        except (TypeError, ValueError, IndexError):
            continue
    return out


def closed_only(candles: List[Dict[str, float]], now_ms: int) -> List[Dict[str, float]]:
    if candles and candles[-1].get("close_ts", 0) >= now_ms:
        return candles[:-1]
    return candles


def shadow_l1_l9(
    candles_1h: List[Dict[str, float]],
    btc_24h_pct: Optional[float],
) -> Dict[str, Any]:
    """Evaluate L1 and L9 on the last CLOSED 1H candle. btc_24h_pct in percent."""
    res: Dict[str, Any] = {
        "bar_ts": None,
        "L1": {"triggered": False, "order_type": "MARKET_NEXT_OPEN"},
        "L9": {"triggered": False, "order_type": "LIMIT", "expiry_bars": 4},
    }
    n = len(candles_1h)
    if n < 210:
        res["note"] = f"historial insuficiente ({n} velas 1H cerradas, se requieren 210)"
        return res
    closes = [c["c"] for c in candles_1h]
    e20 = _ema_series(closes, 20)
    e50 = _ema_series(closes, 50)
    e200 = _ema_series(closes, 200)
    rsis = _rsi_series(closes, 14)
    atrs = _atr_series(candles_1h, 14)
    i = n - 1
    atr, ema20, ema50, ema200, rsi = atrs[i], e20[i], e50[i], e200[i], rsis[i]
    c = candles_1h[i]
    res["bar_ts"] = int(c["ts"])
    if None in (atr, ema20, ema50, ema200, rsi) or atr <= 0:
        res["note"] = "indicadores no disponibles"
        return res
    px = closes[i]
    avg_v = sum(candles_1h[j]["v"] for j in range(i - 12, i)) / 12.0
    vol_r = (c["v"] / avg_v) if avg_v > 0 else 1.0
    c24 = (px / candles_1h[i - 24]["c"] - 1.0) if i >= 24 else 0.0
    b24 = (btc_24h_pct / 100.0) if btc_24h_pct is not None else 0.0
    dist20 = (px - ema20) / atr
    dist50 = (px - ema50) / atr
    dist200 = (px - ema200) / atr
    checks = {
        "vol_r": round(vol_r, 3),
        "rsi": round(rsi, 2),
        "stack_bull": bool(ema20 > ema50 > ema200),
        "dist_ema20_atr": round(dist20, 3),
        "dist_ema50_atr": round(dist50, 3),
        "dist_ema200_atr": round(dist200, 3),
        "low_near_ema20": bool(c["l"] <= ema20 + 0.25 * atr),
        "bull_close": bool(px > c["o"]),
        "coin_24h_pct": round(c24 * 100.0, 3),
        "btc_24h_pct": round(b24 * 100.0, 3) if btc_24h_pct is not None else None,
    }
    res["features"] = checks
    ok = (
        vol_r >= 1.1
        and (ema20 > ema50 > ema200 and 45 <= rsi <= 58)
        and (0.0 <= dist20 <= 0.75 and c["l"] <= ema20 + 0.25 * atr and px > c["o"])
        and (dist50 <= 1.0 and dist200 <= 2.5 and b24 < 0.015 and c24 < 0.03)
    )
    if not ok:
        return res

    def levels(entry: float, sl_mult: float):
        risk = atr * sl_mult
        return round(entry - risk, 8), round(entry + 1.0 * risk, 8), round(entry + 2.0 * risk, 8)

    sl, tp1, tp2 = levels(px, 1.75)
    res["L1"] = {
        "triggered": True, "order_type": "MARKET_NEXT_OPEN",
        "entry_ref": px, "entry_note": "entrada real = apertura de la siguiente vela 1H; niveles calculados sobre el cierre de la señal",
        "sl": sl, "tp1": tp1, "tp2": tp2, "sl_atr_mult": 1.75, "atr": atr,
    }
    lim = ema20
    sl, tp1, tp2 = levels(lim, 2.0)
    res["L9"] = {
        "triggered": True, "order_type": "LIMIT", "expiry_bars": 4,
        "entry": round(lim, 8), "sl": sl, "tp1": tp1, "tp2": tp2, "sl_atr_mult": 2.0, "atr": atr,
    }
    return res
