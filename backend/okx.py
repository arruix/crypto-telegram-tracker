import json
import time
import urllib.request
import urllib.parse
import urllib.error
from typing import Any, Dict, List, Optional

OKX_BASE = 'https://www.okx.com/api/v5'
OKX_HEADERS = {'User-Agent': 'Mozilla/5.0', 'Accept': 'application/json'}
_SNAPSHOT_CACHE: Dict[str, Dict[str, Any]] = {}
_CACHE_TTL_S = 30.0


def to_okx_inst_id(coin: str) -> str:
    cleaned = (coin or '').upper().replace('#', '').replace(' ', '').strip()
    if cleaned.endswith('-USDT-SWAP'):
        return cleaned
    if '/' in cleaned:
        base = cleaned.split('/', 1)[0]
    elif cleaned.endswith('USDT') and len(cleaned) > 4:
        base = cleaned[:-4]
    else:
        base = cleaned
    return f'{base}-USDT-SWAP'


def _okx_get(path: str, params: Dict[str, str], timeout: int = 8) -> Optional[List[dict]]:
    url = f'{OKX_BASE}{path}?{urllib.parse.urlencode(params)}'
    req = urllib.request.Request(url, headers=OKX_HEADERS)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            payload = json.loads(resp.read().decode('utf-8'))
            if str(payload.get('code')) == '0' and isinstance(payload.get('data'), list):
                return payload['data']
    except (urllib.error.HTTPError, urllib.error.URLError, Exception):
        return None
    return None


def fetch_okx_ticker(coin: str) -> Optional[dict]:
    data = _okx_get('/market/ticker', {'instId': to_okx_inst_id(coin)})
    return data[0] if data else None


def fetch_okx_funding_rate(coin: str) -> Optional[dict]:
    data = _okx_get('/public/funding-rate', {'instId': to_okx_inst_id(coin)})
    return data[0] if data else None


def fetch_okx_open_interest(coin: str) -> Optional[dict]:
    data = _okx_get('/public/open-interest', {'instId': to_okx_inst_id(coin)})
    return data[0] if data else None


def fetch_okx_candles(coin: str, bar: str = '1H', limit: int = 24) -> List[list]:
    data = _okx_get('/market/candles', {'instId': to_okx_inst_id(coin), 'bar': bar, 'limit': str(limit)})
    return data or []


def fetch_okx_snapshot(coin: str) -> Optional[Dict[str, Any]]:
    inst_id = to_okx_inst_id(coin)
    now = time.time()
    cached = _SNAPSHOT_CACHE.get(inst_id)
    if cached and (now - cached['ts']) < _CACHE_TTL_S:
        return cached['data']

    ticker = fetch_okx_ticker(inst_id)
    if not ticker:
        _SNAPSHOT_CACHE[inst_id] = {'ts': now, 'data': None}
        return None

    funding = fetch_okx_funding_rate(inst_id)
    oi = fetch_okx_open_interest(inst_id)

    last_px = float(ticker.get('last') or 0.0)
    open_24h = float(ticker.get('open24h') or 0.0)
    chg_24h = round(((last_px - open_24h) / open_24h) * 100.0, 2) if open_24h > 0 else 0.0
    funding_rate = float(funding.get('fundingRate')) if (funding and funding.get('fundingRate') not in (None, '')) else None
    oi_ccy = float(oi.get('oiCcy')) if (oi and oi.get('oiCcy') not in (None, '')) else None
    oi_usd = round(oi_ccy * last_px, 2) if (oi_ccy is not None and last_px > 0) else None

    snap = {
        'source': 'OKX',
        'inst_id': inst_id,
        'last_price': last_px,
        'change_24h_pct': chg_24h,
        'funding_rate': funding_rate,
        'funding_rate_pct': round(funding_rate * 100.0, 4) if funding_rate is not None else None,
        'open_interest_ccy': oi_ccy,
        'open_interest_usd': oi_usd,
    }
    _SNAPSHOT_CACHE[inst_id] = {'ts': now, 'data': snap}
    return snap
