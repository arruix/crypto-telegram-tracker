"""Live viability verdict log (SQLite table viability_verdicts) and later grading.

Every fresh live viability computation (LONG and SHORT) is logged once per
symbol/side/direction per 5-minute window (the viability cache window), so the
scanner loops do not flood the table with identical rows. L1/L9 shadow signals
are stored alongside and never influence the verdict.

Grading reuses evaluation.evaluate_candles_tp_sl (same-candle SL+TP = SL, fees).
"""

import calendar
import json
import threading
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

from sqlalchemy import Column, Integer, String, Float, DateTime, Boolean, inspect, text

from database import Base, engine

_LOCK = threading.Lock()
DEDUPE_MINUTES = 5
LIMIT_FILL_BARS_15M = 16  # 4 hours, mirrors L9 expiry_bars=4 on 1H


class ViabilityVerdict(Base):
    __tablename__ = "viability_verdicts"

    id = Column(Integer, primary_key=True, autoincrement=True)
    created_at = Column(DateTime, default=datetime.utcnow, index=True)
    symbol = Column(String, index=True)
    side = Column(String, index=True)          # LONG / SHORT (trade side of the plan)
    requested_direction = Column(String)       # LONG / SHORT / NEUTRAL
    price = Column(Float)
    score = Column(Float)
    verdict = Column(String)
    verdict_level = Column(String)
    base_verdict_level = Column(String)
    long_mode = Column(String, nullable=True)
    order_type = Column(String, nullable=True)
    entry = Column(Float, nullable=True)
    sl = Column(Float, nullable=True)
    tp1 = Column(Float, nullable=True)
    tp2 = Column(Float, nullable=True)
    dist_ema50_atr_1h = Column(Float, nullable=True)
    change_24h = Column(Float, nullable=True)
    btc_change_24h = Column(Float, nullable=True)
    long_adjustments = Column(String, nullable=True)  # JSON list
    shadow_l1_triggered = Column(Boolean, nullable=True)
    shadow_l1_json = Column(String, nullable=True)
    shadow_l9_triggered = Column(Boolean, nullable=True)
    shadow_l9_json = Column(String, nullable=True)
    # graded later
    result = Column(String, nullable=True)     # WIN / LOSS / EXPIRED / NOT_FILLED / NO_ENTRY / PENDING / NO_DATA
    result_r = Column(Float, nullable=True)
    result_tp2 = Column(String, nullable=True)
    result_tp2_r = Column(Float, nullable=True)
    graded_at = Column(DateTime, nullable=True)
    shadow_l1_result = Column(String, nullable=True)
    shadow_l1_r = Column(Float, nullable=True)
    shadow_l9_result = Column(String, nullable=True)
    shadow_l9_r = Column(Float, nullable=True)


def ensure_viability_verdicts_table() -> None:
    """Idempotent: creates the table if missing and adds any missing columns."""
    Base.metadata.create_all(bind=engine, tables=[ViabilityVerdict.__table__])
    existing = {c["name"] for c in inspect(engine).get_columns("viability_verdicts")}
    missing = [c for c in ViabilityVerdict.__table__.columns if c.name not in existing]
    if missing:
        with engine.begin() as conn:
            for col in missing:
                conn.execute(text(f"ALTER TABLE viability_verdicts ADD COLUMN {col.name} {col.type.compile(engine.dialect)}"))


def _f(v) -> Optional[float]:
    try:
        if v is None:
            return None
        return float(v)
    except (TypeError, ValueError):
        return None


def log_viability_verdict(db, result: Dict[str, Any]) -> Optional[int]:
    """Insert one row for a live verdict. Returns row id, or None if deduped/failed."""
    try:
        ensure_viability_verdicts_table()
        pred = result.get("prediction") or {}
        adv = result.get("smart_entry_advisor") or {}
        side = pred.get("direction") or result.get("direction") or "NEUTRAL"
        symbol = result.get("coin")
        req_dir = result.get("direction") or "NEUTRAL"
        now = datetime.utcnow()
        order_type = adv.get("order_type")
        entry = _f(adv.get("planned_entry"))
        if order_type == "WAIT":
            entry = None
        shadow = result.get("shadow_long_signals") or {}
        l1 = shadow.get("L1") or {}
        l9 = shadow.get("L9") or {}
        feats = result.get("long_features") or {}
        with _LOCK:
            cutoff = now - timedelta(minutes=DEDUPE_MINUTES)
            dup = (
                db.query(ViabilityVerdict.id)
                .filter(
                    ViabilityVerdict.symbol == symbol,
                    ViabilityVerdict.side == side,
                    ViabilityVerdict.requested_direction == req_dir,
                    ViabilityVerdict.created_at >= cutoff,
                )
                .first()
            )
            if dup:
                return None
            row = ViabilityVerdict(
                created_at=now,
                symbol=symbol,
                side=side,
                requested_direction=req_dir,
                price=_f((result.get("market_data") or {}).get("last_price")),
                score=_f(result.get("viability_score")),
                verdict=result.get("verdict"),
                verdict_level=result.get("verdict_level"),
                base_verdict_level=result.get("base_verdict_level"),
                long_mode=result.get("long_mode"),
                order_type=order_type,
                entry=entry,
                sl=_f(pred.get("sl")),
                tp1=_f(pred.get("tp1")),
                tp2=_f(pred.get("tp2")),
                dist_ema50_atr_1h=_f(feats.get("dist_ema50_atr_1h")),
                change_24h=_f(feats.get("change_24h")),
                btc_change_24h=_f(feats.get("btc_change_24h")),
                long_adjustments=json.dumps(result.get("long_adjustments") or []),
                shadow_l1_triggered=bool(l1.get("triggered")) if shadow else None,
                shadow_l1_json=json.dumps(l1) if shadow else None,
                shadow_l9_triggered=bool(l9.get("triggered")) if shadow else None,
                shadow_l9_json=json.dumps(l9) if shadow else None,
            )
            db.add(row)
            db.commit()
            return row.id
    except Exception as e:  # never break the analysis because of logging
        try:
            db.rollback()
        except Exception:
            pass
        print(f"viability verdict log failed: {e}")
        return None


def row_to_dict(r: ViabilityVerdict) -> Dict[str, Any]:
    def js(s):
        try:
            return json.loads(s) if s else None
        except Exception:
            return None
    return {
        "id": r.id,
        "created_at": r.created_at.isoformat() + "Z" if r.created_at else None,
        "symbol": r.symbol,
        "side": r.side,
        "requested_direction": r.requested_direction,
        "price": r.price,
        "score": r.score,
        "verdict": r.verdict,
        "verdict_level": r.verdict_level,
        "base_verdict_level": r.base_verdict_level,
        "long_mode": r.long_mode,
        "order_type": r.order_type,
        "entry": r.entry,
        "sl": r.sl,
        "tp1": r.tp1,
        "tp2": r.tp2,
        "dist_ema50_atr_1h": r.dist_ema50_atr_1h,
        "change_24h": r.change_24h,
        "btc_change_24h": r.btc_change_24h,
        "long_adjustments": js(r.long_adjustments) or [],
        "shadow_l1": js(r.shadow_l1_json),
        "shadow_l9": js(r.shadow_l9_json),
        "result": r.result,
        "result_r": r.result_r,
        "result_tp2": r.result_tp2,
        "result_tp2_r": r.result_tp2_r,
        "graded_at": r.graded_at.isoformat() + "Z" if r.graded_at else None,
        "shadow_l1_result": r.shadow_l1_result,
        "shadow_l1_r": r.shadow_l1_r,
        "shadow_l9_result": r.shadow_l9_result,
        "shadow_l9_r": r.shadow_l9_r,
    }


def list_verdicts(db, symbol: Optional[str] = None, side: Optional[str] = None, limit: int = 100) -> List[Dict[str, Any]]:
    ensure_viability_verdicts_table()
    q = db.query(ViabilityVerdict)
    if symbol:
        q = q.filter(ViabilityVerdict.symbol == symbol.upper())
    if side:
        q = q.filter(ViabilityVerdict.side == side.upper())
    rows = q.order_by(ViabilityVerdict.created_at.desc()).limit(max(1, min(limit, 1000))).all()
    return [row_to_dict(r) for r in rows]


def _grade_plan(side, entry, sl, tp1, tp2, candles, order_type, evaluate):
    """Grade one plan on 15m candles. LIMIT plans must fill first."""
    if not entry or not sl or not tp1 or entry <= 0:
        return {"outcome": "NO_ENTRY", "real_r": None}, {"outcome": "NO_ENTRY", "real_r": None}
    start = 0
    if order_type == "LIMIT":
        fill = None
        for j, k in enumerate(candles[:LIMIT_FILL_BARS_15M]):
            lo, hi = float(k[3]), float(k[2])
            if (side == "LONG" and lo <= entry) or (side == "SHORT" and hi >= entry):
                fill = j
                break
        if fill is None:
            if len(candles) < LIMIT_FILL_BARS_15M:
                return {"outcome": "PENDING", "real_r": None}, {"outcome": "PENDING", "real_r": None}
            return {"outcome": "NOT_FILLED", "real_r": None}, {"outcome": "NOT_FILLED", "real_r": None}
        start = fill
    window = candles[start:]
    r1 = evaluate(side, entry, tp1, sl, window)
    r2 = evaluate(side, entry, tp2, sl, window) if tp2 else {"outcome": None, "real_r": None}
    return r1, r2


def grade_verdicts(db, limit: int = 200, expire_days: int = 7, force: bool = False, fetch=None, evaluate=None) -> Dict[str, Any]:
    """Grade ungraded rows older than expire_days (or all rows with enough candles if force)."""
    from evaluation import evaluate_candles_tp_sl, fetch_binance_futures_klines, normalize_binance_symbol
    fetch = fetch or fetch_binance_futures_klines
    evaluate = evaluate or evaluate_candles_tp_sl
    ensure_viability_verdicts_table()
    now = datetime.utcnow()
    q = db.query(ViabilityVerdict)
    if not force:
        q = q.filter(ViabilityVerdict.graded_at.is_(None))
    rows = q.order_by(ViabilityVerdict.created_at.asc()).limit(max(1, min(limit, 1000))).all()
    graded = pending = 0
    for r in rows:
        if r.side not in ("LONG", "SHORT") or not r.created_at:
            r.result = "NO_DATA"
            r.graded_at = now
            graded += 1
            continue
        mature = now >= r.created_at + timedelta(days=expire_days)
        start_ms = int(calendar.timegm(r.created_at.timetuple()) * 1000)  # created_at is naive UTC
        end_ms = start_ms + expire_days * 86400 * 1000
        symbol = normalize_binance_symbol(r.symbol)
        candles = fetch(symbol, "15m", start_ms, end_ms=end_ms, limit=1000) or []
        candles = [k for k in candles if int(k[0]) >= start_ms - 15 * 60 * 1000]
        if not candles:
            if mature:
                r.result = "NO_DATA"
                r.graded_at = now
                graded += 1
            else:
                pending += 1
            continue
        if r.order_type == "WAIT" or not r.entry:
            res1, res2 = {"outcome": "NO_ENTRY", "real_r": None}, {"outcome": "NO_ENTRY", "real_r": None}
        else:
            res1, res2 = _grade_plan(r.side, r.entry, r.sl, r.tp1, r.tp2, candles, r.order_type, evaluate)
        # shadow L1: market at next open ~ price at verdict time; shadow L9: limit at EMA20
        s1 = json.loads(r.shadow_l1_json) if r.shadow_l1_json else {}
        s9 = json.loads(r.shadow_l9_json) if r.shadow_l9_json else {}
        sh1 = sh9 = None
        if s1.get("triggered"):
            sh1, _ = _grade_plan("LONG", s1.get("entry_ref") or r.price, s1.get("sl"), s1.get("tp1"), s1.get("tp2"), candles, "MARKET", evaluate)
        if s9.get("triggered"):
            sh9, _ = _grade_plan("LONG", s9.get("entry"), s9.get("sl"), s9.get("tp1"), s9.get("tp2"), candles, "LIMIT", evaluate)
        # Not yet resolved and horizon not over: keep pending.
        if not mature and res1["outcome"] in ("PENDING", "EXPIRED"):
            pending += 1
            continue
        if res1["outcome"] == "PENDING":
            res1 = {"outcome": "NOT_FILLED", "real_r": None}
        r.result = res1["outcome"]
        r.result_r = res1.get("real_r")
        r.result_tp2 = res2.get("outcome")
        r.result_tp2_r = res2.get("real_r")
        if sh1:
            r.shadow_l1_result, r.shadow_l1_r = sh1["outcome"], sh1.get("real_r")
        if sh9:
            r.shadow_l9_result, r.shadow_l9_r = sh9["outcome"], sh9.get("real_r")
        r.graded_at = now
        graded += 1
    db.commit()
    return {"checked": len(rows), "graded": graded, "pending": pending, "expire_days": expire_days}
