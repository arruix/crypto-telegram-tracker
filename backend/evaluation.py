import json
import math
import time
import urllib.request
import urllib.parse
import urllib.error
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session
from database import Signal, SignalEvaluation, init_db, SessionLocal

BINANCE_FAPI_KLINES = 'https://fapi.binance.com/fapi/v1/klines'
DEFAULT_FEE_PER_SIDE = 0.0005  # 0.05% taker per side (0.10% round-trip)
_KLINE_CACHE: Dict[Tuple[str, str, int, int], List[list]] = {}
_LAST_HTTP_TS = 0.0


def normalize_binance_symbol(coin: str) -> str:
    cleaned = (coin or '').upper().replace('#', '').replace(' ', '').strip()
    if '/' in cleaned:
        base, quote = cleaned.split('/', 1)
        return f'{base}{quote}'
    if cleaned.endswith('USDT'):
        return cleaned
    return f'{cleaned}USDT'


def fetch_binance_futures_klines(
    symbol: str,
    interval: str,
    start_ms: int,
    end_ms: Optional[int] = None,
    limit: int = 1000,
    sleep_s: float = 0.06,
) -> List[list]:
    global _LAST_HTTP_TS
    # Bucket start_ms to 15-min boundaries for better cache reuse
    bucket_ms = 15 * 60 * 1000
    cache_key = (symbol, interval, start_ms // bucket_ms, (end_ms // bucket_ms) if end_ms else limit)
    if cache_key in _KLINE_CACHE:
        return _KLINE_CACHE[cache_key]

    elapsed = time.time() - _LAST_HTTP_TS
    if elapsed < sleep_s:
        time.sleep(sleep_s - elapsed)

    params = {'symbol': symbol, 'interval': interval, 'startTime': str(start_ms), 'limit': str(limit)}
    if end_ms is not None:
        params['endTime'] = str(end_ms)
    url = f'{BINANCE_FAPI_KLINES}?{urllib.parse.urlencode(params)}'
    req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0', 'Accept': 'application/json'})
    _LAST_HTTP_TS = time.time()
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read().decode('utf-8'))
            if isinstance(data, list):
                _KLINE_CACHE[cache_key] = data
                return data
    except urllib.error.HTTPError as e:
        if e.code in (400, 404):
            _KLINE_CACHE[cache_key] = []
            return []
        if e.code == 429:
            time.sleep(1.5)
    except Exception:
        pass
    return []


def compute_atr_14(klines_1h: List[list]) -> Optional[float]:
    """Compute ATR(14) from Binance klines [open_time, open, high, low, close, ...]."""
    if not klines_1h or len(klines_1h) < 3:
        return None
    trs: List[float] = []
    prev_close: Optional[float] = None
    for k in klines_1h:
        try:
            h = float(k[2])
            l = float(k[3])
            c = float(k[4])
        except (ValueError, IndexError, TypeError):
            continue
        if prev_close is None:
            tr = h - l
        else:
            tr = max(h - l, abs(h - prev_close), abs(l - prev_close))
        trs.append(tr)
        prev_close = c
    if not trs:
        return None
    window = trs[-14:] if len(trs) >= 14 else trs
    atr = sum(window) / len(window)
    return atr if atr > 0 else None


def evaluate_candles_tp_sl(
    direction: str,
    entry: float,
    tp1: float,
    sl: float,
    candles: List[list],
    fee_per_side: float = DEFAULT_FEE_PER_SIDE,
) -> Dict[str, Any]:
    """
    Evaluate TP1 vs SL hit order on chronological OHLC candles.
    - Same-candle TP + SL hit conservatively counts as LOSS (SL).
    - Round-trip taker fees (fee_per_side * 2) are subtracted in R units.
    - If neither TP1 nor SL is hit, outcome is EXPIRED with mark-to-market R at last close.
    """
    dir_up = (direction or '').upper()
    if dir_up not in ('LONG', 'SHORT') or entry <= 0 or tp1 <= 0 or sl <= 0:
        return {'outcome': 'NO_DATA', 'real_r': None, 'fee_r': None, 'candles_checked': 0, 'hit_time_ms': None}

    if dir_up == 'LONG':
        if sl >= entry or tp1 <= entry:
            return {'outcome': 'NO_DATA', 'real_r': None, 'fee_r': None, 'candles_checked': 0, 'hit_time_ms': None}
        risk = entry - sl
    else:
        if sl <= entry or tp1 >= entry:
            return {'outcome': 'NO_DATA', 'real_r': None, 'fee_r': None, 'candles_checked': 0, 'hit_time_ms': None}
        risk = sl - entry

    if risk <= 0 or not candles:
        return {'outcome': 'NO_DATA', 'real_r': None, 'fee_r': None, 'candles_checked': 0, 'hit_time_ms': None}

    checked = 0
    last_close = entry
    for k in candles:
        checked += 1
        open_time_ms = int(k[0])
        high = float(k[2])
        low = float(k[3])
        last_close = float(k[4])

        if dir_up == 'LONG':
            sl_hit = low <= sl
            tp_hit = high >= tp1
        else:
            sl_hit = high >= sl
            tp_hit = low <= tp1

        # Same-candle TP + SL conservatively counts as SL
        if sl_hit:
            fee_r = ((entry + sl) * fee_per_side) / risk
            real_r = -1.0 - fee_r
            return {
                'outcome': 'LOSS',
                'real_r': round(real_r, 4),
                'fee_r': round(fee_r, 4),
                'candles_checked': checked,
                'hit_time_ms': open_time_ms,
            }
        if tp_hit:
            gross_r = ((tp1 - entry) / risk) if dir_up == 'LONG' else ((entry - tp1) / risk)
            fee_r = ((entry + tp1) * fee_per_side) / risk
            real_r = gross_r - fee_r
            return {
                'outcome': 'WIN',
                'real_r': round(real_r, 4),
                'fee_r': round(fee_r, 4),
                'candles_checked': checked,
                'hit_time_ms': open_time_ms,
            }

    # Expired without hitting TP1 or SL -> mark-to-market at final close minus fees
    gross_r = ((last_close - entry) / risk) if dir_up == 'LONG' else ((entry - last_close) / risk)
    fee_r = ((entry + last_close) * fee_per_side) / risk
    real_r = gross_r - fee_r
    return {
        'outcome': 'EXPIRED',
        'real_r': round(real_r, 4),
        'fee_r': round(fee_r, 4),
        'candles_checked': checked,
        'hit_time_ms': None,
    }


def evaluate_signal_row(
    sig: Signal,
    sl_atr_mult: float = 1.5,
    fallback_sl_pct: float = 2.5,
    expire_days: int = 7,
    fee_per_side: float = DEFAULT_FEE_PER_SIDE,
) -> SignalEvaluation:
    now = datetime.utcnow()
    targets = sig.targets or []
    tp1 = float(targets[0]) if targets else 0.0
    entry = float(sig.entry_price or 0.0)
    dir_up = (sig.direction or '').upper()

    if not sig.date or entry <= 0 or tp1 <= 0 or dir_up not in ('LONG', 'SHORT'):
        return SignalEvaluation(
            signal_id=sig.id, real_outcome='NO_DATA', real_r=None, sl_price=None,
            tp1_price=tp1 or None, sl_method='NONE', fee_r=None, candles_checked=0,
            hit_time=None, evaluated_at=now,
        )

    symbol = normalize_binance_symbol(sig.coin)
    start_ms = int(sig.date.timestamp() * 1000)
    end_ms = int((sig.date + timedelta(days=expire_days)).timestamp() * 1000)

    # Determine SL: use signal's own SL if valid, else 1.5x ATR(14) on 1H prior to entry, else fallback fixed %
    sl_price: Optional[float] = None
    sl_method = 'FIXED_PCT'
    if sig.stop_loss and sig.stop_loss > 0:
        if (dir_up == 'LONG' and sig.stop_loss < entry) or (dir_up == 'SHORT' and sig.stop_loss > entry):
            sl_price = float(sig.stop_loss)
            sl_method = 'SIGNAL_SL'

    if sl_price is None:
        atr_start_ms = start_ms - (24 * 3600 * 1000)
        klines_1h = fetch_binance_futures_klines(symbol, '1h', atr_start_ms, end_ms=start_ms, limit=24)
        atr = compute_atr_14(klines_1h)
        if atr and atr > 0:
            sl_dist = atr * sl_atr_mult
            sl_price = (entry - sl_dist) if dir_up == 'LONG' else (entry + sl_dist)
            if sl_price > 0:
                sl_method = f'ATR_{sl_atr_mult}X'
            else:
                sl_price = None
        if sl_price is None:
            pct = fallback_sl_pct / 100.0
            sl_price = (entry * (1.0 - pct)) if dir_up == 'LONG' else (entry * (1.0 + pct))
            sl_method = f'FIXED_{fallback_sl_pct}PCT'

    # Fetch 15m candles over the forward window (7d = 672 candles -> 1 request)
    candles_15m = fetch_binance_futures_klines(symbol, '15m', start_ms, end_ms=end_ms, limit=1000)
    if not candles_15m:
        return SignalEvaluation(
            signal_id=sig.id, real_outcome='NO_DATA', real_r=None, sl_price=round(sl_price, 8),
            tp1_price=tp1, sl_method=sl_method, fee_r=None, candles_checked=0,
            hit_time=None, evaluated_at=now,
        )

    res = evaluate_candles_tp_sl(dir_up, entry, tp1, sl_price, candles_15m, fee_per_side=fee_per_side)
    hit_dt = datetime.utcfromtimestamp(res['hit_time_ms'] / 1000.0) if res.get('hit_time_ms') else None
    return SignalEvaluation(
        signal_id=sig.id,
        real_outcome=res['outcome'],
        real_r=res['real_r'],
        sl_price=round(sl_price, 8),
        tp1_price=tp1,
        sl_method=sl_method,
        fee_r=res['fee_r'],
        candles_checked=res['candles_checked'],
        hit_time=hit_dt,
        evaluated_at=now,
    )


def run_historical_evaluation(
    db: Session,
    limit: int = 100,
    sl_atr_mult: float = 1.5,
    fallback_sl_pct: float = 2.5,
    expire_days: int = 7,
    fee_per_side: float = DEFAULT_FEE_PER_SIDE,
    force: bool = False,
) -> Dict[str, Any]:
    existing_ids = set()
    if not force:
        existing_ids = {r[0] for r in db.query(SignalEvaluation.signal_id).all()}

    all_signals = db.query(Signal).order_by(Signal.date.desc()).all()
    candidates = [s for s in all_signals if force or s.id not in existing_ids][:limit]

    evaluated = 0
    for sig in candidates:
        ev = evaluate_signal_row(
            sig,
            sl_atr_mult=sl_atr_mult,
            fallback_sl_pct=fallback_sl_pct,
            expire_days=expire_days,
            fee_per_side=fee_per_side,
        )
        db.merge(ev)
        evaluated += 1
        if evaluated % 20 == 0:
            db.commit()
    db.commit()
    stats = compute_evaluation_stats(db)
    stats['newly_evaluated'] = evaluated
    return stats


def _summarize_group(rows: List[Tuple[Signal, SignalEvaluation]]) -> Dict[str, Any]:
    wins = [ev for _, ev in rows if ev.real_outcome == 'WIN']
    losses = [ev for _, ev in rows if ev.real_outcome == 'LOSS']
    expired = [ev for _, ev in rows if ev.real_outcome == 'EXPIRED']
    no_data = [ev for _, ev in rows if ev.real_outcome == 'NO_DATA']
    decided = len(wins) + len(losses)
    valid_r = [ev.real_r for _, ev in rows if ev.real_r is not None]
    decided_r = [ev.real_r for _, ev in rows if ev.real_outcome in ('WIN', 'LOSS') and ev.real_r is not None]
    win_rate = round((len(wins) / decided) * 100.0, 2) if decided > 0 else 0.0
    avg_r = round(sum(valid_r) / len(valid_r), 3) if valid_r else 0.0
    expectancy_r = round(sum(decided_r) / len(decided_r), 3) if decided_r else 0.0
    avg_win_r = round(sum(e.real_r for e in wins if e.real_r is not None) / len(wins), 3) if wins else 0.0
    avg_loss_r = round(sum(e.real_r for e in losses if e.real_r is not None) / len(losses), 3) if losses else 0.0
    return {
        'evaluated': len(rows) - len(no_data),
        'decided': decided,
        'wins': len(wins),
        'losses': len(losses),
        'expired': len(expired),
        'no_data': len(no_data),
        'win_rate_pct': win_rate,
        'avg_r': avg_r,
        'expectancy_r': expectancy_r,
        'avg_win_r': avg_win_r,
        'avg_loss_r': avg_loss_r,
    }


def compute_evaluation_stats(db: Session) -> Dict[str, Any]:
    total_signals = db.query(Signal).count()
    ch_profit = db.query(Signal).filter(Signal.status == 'CLOSED_PROFIT').count()
    ch_loss = db.query(Signal).filter(Signal.status == 'CLOSED_LOSS').count()
    ch_active = db.query(Signal).filter(Signal.status == 'ACTIVE').count()
    ch_closed = ch_profit + ch_loss
    ch_wr = round((ch_profit / ch_closed) * 100.0, 2) if ch_closed > 0 else 0.0

    joined: List[Tuple[Signal, SignalEvaluation]] = (
        db.query(Signal, SignalEvaluation)
        .join(SignalEvaluation, Signal.id == SignalEvaluation.signal_id)
        .order_by(Signal.date.desc())
        .all()
    )
    overall = _summarize_group(joined)
    by_direction = {
        'LONG': _summarize_group([(s, e) for s, e in joined if (s.direction or '').upper() == 'LONG']),
        'SHORT': _summarize_group([(s, e) for s, e in joined if (s.direction or '').upper() == 'SHORT']),
    }

    coin_buckets: Dict[str, List[Tuple[Signal, SignalEvaluation]]] = {}
    for s, e in joined:
        coin_buckets.setdefault(s.coin, []).append((s, e))
    by_coin = []
    for coin, items in coin_buckets.items():
        summary = _summarize_group(items)
        summary['coin'] = coin
        by_coin.append(summary)
    by_coin.sort(key=lambda x: (x['decided'], x['evaluated']), reverse=True)

    recent = []
    for s, e in joined[:30]:
        recent.append({
            'signal_id': s.id,
            'date': s.date.isoformat() if s.date else None,
            'coin': s.coin,
            'direction': s.direction,
            'entry_price': s.entry_price,
            'tp1_price': e.tp1_price,
            'sl_price': e.sl_price,
            'sl_method': e.sl_method,
            'channel_status': s.status,
            'real_outcome': e.real_outcome,
            'real_r': e.real_r,
            'fee_r': e.fee_r,
            'evaluated_at': e.evaluated_at.isoformat() if e.evaluated_at else None,
        })

    return {
        'total_signals_in_db': total_signals,
        'channel_reported': {
            'closed_profit': ch_profit,
            'closed_loss': ch_loss,
            'active': ch_active,
            'win_rate_pct': ch_wr,
        },
        'real_evaluation': overall,
        'by_direction': by_direction,
        'by_coin': by_coin[:25],
        'recent_evaluations': recent,
    }


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description='Evaluate historical signals against real Binance Futures klines')
    parser.add_argument('--limit', type=int, default=100)
    parser.add_argument('--sl-atr-mult', type=float, default=1.5)
    parser.add_argument('--fallback-sl-pct', type=float, default=2.5)
    parser.add_argument('--expire-days', type=int, default=7)
    parser.add_argument('--force', action='store_true')
    args = parser.parse_args()
    init_db()
    db = SessionLocal()
    try:
        stats = run_historical_evaluation(
            db,
            limit=args.limit,
            sl_atr_mult=args.sl_atr_mult,
            fallback_sl_pct=args.fallback_sl_pct,
            expire_days=args.expire_days,
            force=args.force,
        )
        print(json.dumps({
            'newly_evaluated': stats['newly_evaluated'],
            'channel_reported': stats['channel_reported'],
            'real_evaluation': stats['real_evaluation'],
            'by_direction': stats['by_direction'],
            'top_coins': stats['by_coin'][:8],
        }, indent=2))
    finally:
        db.close()
