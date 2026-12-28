"""OKX historical candle & funding rate fetcher with disk cache."""

import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from bisect import bisect_right
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

OKX_BASE = "https://www.okx.com/api/v5"
OKX_HEADERS = {"User-Agent": "Mozilla/5.0", "Accept": "application/json"}

DEFAULT_SYMBOLS = [
    "BTC", "ETH", "SOL", "GALA",
    "XRP", "DOGE", "BNB", "ADA", "AVAX", "LINK", "SUI", "LTC",
]

CACHE_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "backtest_cache")

_LAST_REQ_TS = 0.0
MIN_REQ_INTERVAL_S = 0.16


def _okx_get(path: str, params: Dict[str, str], timeout: int = 12, retries: int = 4) -> Optional[List[Any]]:
    global _LAST_REQ_TS
    url = f"{OKX_BASE}{path}?{urllib.parse.urlencode(params)}"
    for attempt in range(retries):
        now = time.monotonic()
        wait = MIN_REQ_INTERVAL_S - (now - _LAST_REQ_TS)
        if wait > 0:
            time.sleep(wait)
        _LAST_REQ_TS = time.monotonic()
        req = urllib.request.Request(url, headers=OKX_HEADERS)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
                if str(payload.get("code")) == "0" and isinstance(payload.get("data"), list):
                    return payload["data"]
                time.sleep(0.5 * (attempt + 1))
        except urllib.error.HTTPError as e:
            if e.code == 429:
                time.sleep(1.2 * (attempt + 1))
            elif e.code >= 500:
                time.sleep(0.8 * (attempt + 1))
            else:
                return None
        except Exception:
            time.sleep(0.6 * (attempt + 1))
    return None


def fetch_history_candles(
    symbol: str,
    bar: str = "1H",
    target_bars: int = 8760,
    use_cache: bool = True,
    verbose: bool = False,
) -> List[Dict[str, Any]]:
    """Fetch confirmed historical OKX SWAP candles, sorted ascending by timestamp (ms)."""
    inst_id = symbol if symbol.endswith("-USDT-SWAP") else f"{symbol.upper()}-USDT-SWAP"
    os.makedirs(CACHE_DIR, exist_ok=True)
    cache_path = os.path.join(CACHE_DIR, f"candles_{inst_id}_{bar}_{target_bars}.json")

    if use_cache and os.path.exists(cache_path):
        with open(cache_path, "r", encoding="utf-8") as f:
            cached = json.load(f)
        if isinstance(cached, list) and len(cached) >= min(target_bars, 500):
            return cached

    by_ts: Dict[int, Dict[str, Any]] = {}
    after: Optional[str] = None
    max_calls = (target_bars // 100) + 12

    for call_idx in range(max_calls):
        params = {"instId": inst_id, "bar": bar, "limit": "100"}
        if after is not None:
            params["after"] = after
        rows = _okx_get("/market/history-candles", params)
        if not rows:
            break

        oldest_ts: Optional[int] = None
        added = 0
        for r in rows:
            try:
                ts = int(r[0])
                confirm = str(r[8]) if len(r) > 8 else "1"
                if confirm != "1":
                    continue
                candle = {
                    "ts": ts,
                    "o": float(r[1]),
                    "h": float(r[2]),
                    "l": float(r[3]),
                    "c": float(r[4]),
                    "v": float(r[7]) if len(r) > 7 and float(r[7]) > 0 else float(r[5]),
                }
            except (TypeError, ValueError, IndexError):
                continue
            if ts not in by_ts:
                by_ts[ts] = candle
                added += 1
            if oldest_ts is None or ts < oldest_ts:
                oldest_ts = ts

        if oldest_ts is None or added == 0:
            break
        after = str(oldest_ts)
        if len(by_ts) >= target_bars:
            break
        if verbose and (call_idx + 1) % 25 == 0:
            print(f"  [{inst_id} {bar}] {len(by_ts)}/{target_bars} bars...", flush=True)

    candles = [by_ts[t] for t in sorted(by_ts.keys())]
    if len(candles) > target_bars:
        candles = candles[-target_bars:]

    if use_cache and candles:
        with open(cache_path, "w", encoding="utf-8") as f:
            json.dump(candles, f)

    return candles


def fetch_funding_history(
    symbol: str,
    max_calls: int = 15,
    use_cache: bool = True,
) -> List[Dict[str, Any]]:
    """Fetch OKX historical funding rates, sorted ascending by fundingTime (ms)."""
    inst_id = symbol if symbol.endswith("-USDT-SWAP") else f"{symbol.upper()}-USDT-SWAP"
    os.makedirs(CACHE_DIR, exist_ok=True)
    cache_path = os.path.join(CACHE_DIR, f"funding_{inst_id}.json")

    if use_cache and os.path.exists(cache_path):
        with open(cache_path, "r", encoding="utf-8") as f:
            cached = json.load(f)
        if isinstance(cached, list) and len(cached) > 0:
            return cached

    by_ts: Dict[int, float] = {}
    after: Optional[str] = None

    for _ in range(max_calls):
        params = {"instId": inst_id, "limit": "100"}
        if after is not None:
            params["after"] = after
        rows = _okx_get("/public/funding-rate-history", params)
        if not rows:
            break
        oldest_ts: Optional[int] = None
        added = 0
        for r in rows:
            try:
                ts = int(r["fundingTime"])
                rate = float(r["fundingRate"])
            except (KeyError, TypeError, ValueError):
                continue
            if ts not in by_ts:
                by_ts[ts] = rate
                added += 1
            if oldest_ts is None or ts < oldest_ts:
                oldest_ts = ts
        if oldest_ts is None or added == 0:
            break
        after = str(oldest_ts)

    history = [{"ts": t, "rate": by_ts[t]} for t in sorted(by_ts.keys())]
    if use_cache and history:
        with open(cache_path, "w", encoding="utf-8") as f:
            json.dump(history, f)
    return history


class FundingSchedule:
    """Lookup real OKX funding settlements with average-rate fallback for earlier periods."""

    EIGHT_HOURS_MS = 8 * 60 * 60 * 1000

    def __init__(self, history: List[Dict[str, Any]]):
        self.history = sorted(history, key=lambda x: x["ts"])
        self.ts_list = [x["ts"] for x in self.history]
        self.rates = [x["rate"] for x in self.history]
        self.avg_rate = (sum(self.rates) / len(self.rates)) if self.rates else 0.0001
        self.earliest_ts = self.ts_list[0] if self.ts_list else None
        self.latest_ts = self.ts_list[-1] if self.ts_list else None

    def latest_rate_at(self, ts_ms: int) -> float:
        """Causal funding rate known at or before ts_ms (no look-ahead)."""
        if not self.ts_list:
            return self.avg_rate
        idx = bisect_right(self.ts_list, ts_ms) - 1
        if idx >= 0:
            return self.rates[idx]
        return self.avg_rate

    def sum_funding_between(self, entry_ts_ms: int, exit_ts_ms: int) -> Tuple[float, int, int]:
        """Sum funding rates for all 8h settlements in (entry_ts_ms, exit_ts_ms].

        Returns (total_rate, real_events_count, fallback_events_count).
        Positive rate means LONGS pay SHORTS.
        """
        if exit_ts_ms <= entry_ts_ms:
            return 0.0, 0, 0

        total = 0.0
        real_cnt = 0
        fallback_cnt = 0

        start_idx = bisect_right(self.ts_list, entry_ts_ms)
        end_idx = bisect_right(self.ts_list, exit_ts_ms)
        for i in range(start_idx, end_idx):
            total += self.rates[i]
            real_cnt += 1

        if self.earliest_ts is None or entry_ts_ms < self.earliest_ts:
            cutoff = min(exit_ts_ms, (self.earliest_ts - 1) if self.earliest_ts is not None else exit_ts_ms)
            if cutoff > entry_ts_ms:
                step = self.EIGHT_HOURS_MS
                first_boundary = ((entry_ts_ms // step) + 1) * step
                t = first_boundary
                while t <= cutoff:
                    total += self.avg_rate
                    fallback_cnt += 1
                    t += step

        return total, real_cnt, fallback_cnt


def ts_to_iso(ts_ms: int) -> str:
    return datetime.fromtimestamp(ts_ms / 1000.0, tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
