import os
import re
import json
import asyncio
import uvicorn
import urllib.request
import urllib.parse
import xml.etree.ElementTree as ET
import email.utils
import threading
import time
import ssl
import socket
import struct
import base64
import hmac
from datetime import datetime
from contextlib import asynccontextmanager
from typing import List, Optional

from fastapi import FastAPI, Depends, HTTPException, Header
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session
from dotenv import load_dotenv

from database import init_db, SessionLocal, Signal, Update, SignalEvaluation
from evaluation import run_historical_evaluation, compute_evaluation_stats, fetch_binance_futures_klines, normalize_binance_symbol, compute_atr_14
from okx import fetch_okx_snapshot
from parser import parse_signal_text, parse_update_text, extract_square_mentions, is_stop_loss_update
from long_rules import (
    DEFAULT_VIABILITY_WEIGHTS,
    LONG_EXTENDED_ATR,
    LONG_OBSERVE_NOTE,
    closed_only,
    downgrade_extended_long,
    klines_to_candles,
    long_alignment_base,
    long_ema50_distance_atr,
    long_momentum_score,
    long_wait_for_pullback,
    merge_weights,
    shadow_l1_l9,
    verdict_level_from_score,
    verdict_texts,
    weighted_viability_score,
)
from viability_log import log_viability_verdict, list_verdicts, grade_verdicts, ensure_viability_verdicts_table

# Load environment configuration
load_dotenv()

API_ID_STR = os.getenv("TELEGRAM_API_ID")
API_HASH = os.getenv("TELEGRAM_API_HASH", "")
PHONE = os.getenv("TELEGRAM_PHONE", "")
CHANNEL_RAW = os.getenv("TELEGRAM_CHANNEL", "")
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "")
ADMIN_TOKEN = os.getenv("ADMIN_TOKEN", "").strip()

def require_admin_token(x_admin_token: Optional[str] = Header(default=None, alias="X-Admin-Token")):
    if not ADMIN_TOKEN:
        raise HTTPException(
            status_code=503,
            detail="Endpoint protegido: configura ADMIN_TOKEN en .env para habilitarlo."
        )
    if not x_admin_token or not hmac.compare_digest(x_admin_token.strip(), ADMIN_TOKEN):
        raise HTTPException(status_code=403, detail="Token de administrador inválido o faltante.")

# Normalize channel parameter and parse numeric Telegram ID if applicable
CHANNEL = CHANNEL_RAW
if CHANNEL_RAW:
    CHANNEL = CHANNEL_RAW.strip().strip("'\"")
    if (CHANNEL.startswith("-") and CHANNEL[1:].isdigit()) or CHANNEL.isdigit():
        CHANNEL = int(CHANNEL)

API_ID = int(API_ID_STR) if (API_ID_STR and API_ID_STR.isdigit()) else 0

TELEGRAM_ENABLED = os.getenv("TELEGRAM_ENABLED", "false").strip().lower() in ("1", "true", "yes", "on")

# Set up Telethon Client only when explicitly enabled and credentials are provided
telegram_client = None
if TELEGRAM_ENABLED and API_ID and API_HASH:
    from telethon import TelegramClient, events
    # Save session file in the backend directory
    session_path = os.path.join(os.path.dirname(__file__), "telegram_session")
    telegram_client = TelegramClient(session_path, API_ID, API_HASH)

VIABILITY_CACHE = {}
ALERTED_COINS = {}
FUNDING_BOARD_CACHE = {"timestamp": None, "result": None}
SQUEEZE_SCAN_CACHE = {"timestamp": None, "result": None}
EMA_RIBBON_SCAN_CACHE = {"timestamp": None, "result": None}
EMA_CROSS_SCAN_CACHE = {"timestamp": None, "result": None}
VOL_BREAKOUT_SCAN_CACHE = {"timestamp": None, "result": None}
ALPHA_SCAN_CACHE = {"timestamp": None, "result": None}
SPOT_SCAN_CACHE = {"timestamp": None, "result": None}
SPOT_PAIRS_CACHE = {"timestamp": 0.0, "pairs": set()}
BTC_MARKET_CACHE = {"timestamp": None, "result": None}
SCALP_SCAN_CACHE = {"timestamp": None, "result": None}
MAJORS_SCAN_CACHE = {"timestamp": None, "result": None}
MAJORS_ASSET_CACHE = {}
YAHOO_CHART_CACHE = {}
BINANCE_PERP_COINS_CACHE = {"timestamp": None, "coins": set()}
_HTTP_THREAD_LOCAL = threading.local()


def _http_json(url: str, headers: dict, timeout: int = 8):
    import http.client
    parsed = urllib.parse.urlsplit(url)
    host = parsed.netloc
    path = parsed.path or "/"
    if parsed.query:
        path = f"{path}?{parsed.query}"

    conns = getattr(_HTTP_THREAD_LOCAL, "conns", None)
    if conns is None:
        conns = {}
        _HTTP_THREAD_LOCAL.conns = conns

    req_headers = dict(headers or {})
    req_headers.setdefault("Connection", "keep-alive")
    req_headers.setdefault("Accept", "application/json")

    for attempt in range(2):
        conn = conns.get(host)
        try:
            if conn is None:
                ctx = ssl.create_default_context()
                conn = http.client.HTTPSConnection(host, timeout=max(6, timeout), context=ctx)
                conns[host] = conn
            conn.timeout = max(6, timeout)
            conn.request("GET", path, headers=req_headers)
            resp = conn.getresponse()
            body = resp.read()
            if resp.status >= 400:
                raise urllib.error.HTTPError(url, resp.status, resp.reason, resp.headers, None)
            return json.loads(body.decode("utf-8"))
        except urllib.error.HTTPError:
            raise
        except Exception as exc:
            try:
                if conn is not None:
                    conn.close()
            except Exception:
                pass
            conns.pop(host, None)
            if attempt == 1:
                req = urllib.request.Request(url, headers=headers)
                with urllib.request.urlopen(req, timeout=max(8, timeout)) as response:
                    return json.loads(response.read().decode("utf-8"))

# Dependency to get db session
def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

class EmergencyAlertRequest(BaseModel):
    message: str

class SquareScanRequest(BaseModel):
    text: str

# Pydantic schemas for requests/responses
class SignalUpdatePayload(BaseModel):
    status: str
    max_profit_percent: float
    max_target_hit: int
    notes: Optional[str] = ""

class SignalResponseSchema(BaseModel):
    id: str
    date: str
    coin: str
    direction: str
    leverage: str
    entry_price: float
    targets: List[float]
    stop_loss: Optional[float] = None
    status: str
    max_target_hit: int
    max_profit_percent: float
    reached_100_percent: bool
    source_message_id: Optional[int] = None
    success_probability: Optional[float] = None
    duration_str: Optional[str] = None
    latest_target_name: Optional[str] = None
    time_to_target_str: Optional[str] = None
    notes: Optional[str] = ""

    model_config = ConfigDict(from_attributes=True)

class PredictionResponseSchema(BaseModel):
    direction: str
    entry_min: float
    entry_max: float
    tp1: float
    tp2: float
    tp3: float
    sl: float
    volatility_multiplier: float
    explanation: str
    validity_mins: int
    validity_desc: str

    model_config = ConfigDict(from_attributes=True)

# Helper to format duration string
def format_duration(seconds: float) -> str:
    if seconds < 0:
        return "0m"
    mins = int(seconds // 60)
    if mins < 60:
        return f"{mins}m"
    hours = mins // 60
    mins = mins % 60
    if hours < 24:
        return f"{hours}h {mins}m"
    days = hours // 24
    hours = hours % 24
    return f"{days}d {hours}h"

# Success Probability Estimator Engine
def calculate_success_probability(coin: str, direction: str, leverage: str, db: Session) -> float:
    # 1. Base rate: Check history of this coin
    coin_base = coin.upper().replace("/USDT", "").replace("USDT", "").strip()
    closed_signals = db.query(Signal).filter(
        Signal.coin.in_([coin.upper(), coin_base, f"{coin_base}/USDT"]),
        Signal.status != "ACTIVE",
        Signal.status != "CANCELLED"
    ).all()
    
    if closed_signals:
        wins = sum(1 for s in closed_signals if s.status == "CLOSED_PROFIT")
        coin_win_rate = (wins / len(closed_signals)) * 100
        base_rate = coin_win_rate
    else:
        # If no history for this coin, look at global win rate
        all_closed = db.query(Signal).filter(
            Signal.status != "ACTIVE",
            Signal.status != "CANCELLED"
        ).all()
        if all_closed:
            global_wins = sum(1 for s in all_closed if s.status == "CLOSED_PROFIT")
            base_rate = (global_wins / len(all_closed)) * 100
        else:
            base_rate = 65.0 # default starter win rate
            
    # 2. Leverage modifier (high leverage = higher volatility = lower safety rate)
    lev_val = 20
    try:
        lev_val = float(re.sub(r"[^\d.]", "", leverage))
    except:
        pass
        
    lev_penalty = 0.0
    if lev_val >= 75:
        lev_penalty = -12.0
    elif lev_val >= 50:
        lev_penalty = -8.0
    elif lev_val >= 25:
        lev_penalty = -3.0
        
    # 3. Direction modifier
    dir_bonus = 0.0
    all_dir_closed = db.query(Signal).filter(
        Signal.direction == direction,
        Signal.status != "ACTIVE",
        Signal.status != "CANCELLED"
    ).all()
    if all_dir_closed:
        dir_wins = sum(1 for s in all_dir_closed if s.status == "CLOSED_PROFIT")
        dir_win_rate = (dir_wins / len(all_dir_closed)) * 100
        if dir_win_rate > 65.0:
            dir_bonus = 3.0
        elif dir_win_rate < 50.0:
            dir_bonus = -3.0
            
    # 4. Combine real historical inputs only (removed synthetic MD5 hash noise)
    prob = base_rate + lev_penalty + dir_bonus
    return round(max(35.0, min(95.0, prob)), 1)

# Async background listener helper
async def process_incoming_telegram_message(message, db_session: Session):
    raw_text = message.text or ""
    if not raw_text:
        return
    
    date_val = message.date
    msg_id = message.id

    # 1. Check if it's a new signal
    parsed_sig = parse_signal_text(raw_text)
    if parsed_sig:
        sig_id = f"imported-{msg_id}"
        existing = db_session.query(Signal).filter(Signal.id == sig_id).first()
        if not existing:
            prob = calculate_success_probability(
                parsed_sig["coin"],
                parsed_sig["direction"],
                parsed_sig["leverage"],
                db_session
            )
            new_sig = Signal(
                id=sig_id,
                date=date_val,
                coin=parsed_sig["coin"],
                direction=parsed_sig["direction"],
                leverage=parsed_sig["leverage"],
                entry_price=parsed_sig["entry_price"],
                stop_loss=parsed_sig["stop_loss"],
                status="ACTIVE",
                max_target_hit=0,
                max_profit_percent=0.0,
                reached_100_percent=False,
                source_message_id=msg_id,
                success_probability=prob,
                notes=f"Streamed from Telegram message ID {msg_id}"
            )
            new_sig.targets = parsed_sig["targets"]
            db_session.add(new_sig)
            db_session.commit()
            print(f"[STREAM] New Signal: {new_sig.coin} {new_sig.direction} (Price: {new_sig.entry_price}) [Success Prob: {prob}%]")
        return

    # 2. Check if it's an update
    parsed_upd = parse_update_text(raw_text)
    if parsed_upd:
        upd_id = f"update-{msg_id}"
        existing_upd = db_session.query(Update).filter(Update.id == upd_id).first()
        if not existing_upd:
            # Match latest active signal for this coin
            active_sig = db_session.query(Signal).filter(
                Signal.coin == parsed_upd["coin"],
                Signal.status == "ACTIVE"
            ).order_by(Signal.date.desc()).first()

            new_upd = Update(
                id=upd_id,
                coin=parsed_upd["coin"],
                target_hit=parsed_upd["target_hit"],
                profit_percent=parsed_upd["profit_percent"],
                raw_text=raw_text,
                date=date_val,
                message_id=msg_id,
                signal_id=active_sig.id if active_sig else None
            )
            db_session.add(new_upd)

            if active_sig:
                # Check for stop loss triggers
                is_sl = is_stop_loss_update(raw_text)
                if is_sl:
                    active_sig.status = "CLOSED_LOSS"
                    active_sig.max_profit_percent = parsed_upd["profit_percent"] if parsed_upd["profit_percent"] is not None else -100.0
                else:
                    if parsed_upd["target_hit"] is not None:
                        active_sig.max_target_hit = max(active_sig.max_target_hit, parsed_upd["target_hit"])
                    if parsed_upd["profit_percent"] is not None:
                        active_sig.max_profit_percent = max(active_sig.max_profit_percent, parsed_upd["profit_percent"])
                    if active_sig.max_profit_percent >= 100.0:
                        active_sig.reached_100_percent = True
                    active_sig.status = "CLOSED_PROFIT"
                
                db_session.add(active_sig)
                print(f"[STREAM] Update matched: {active_sig.coin} status -> {active_sig.status}")

            db_session.commit()
            print(f"[STREAM] New Update Saved: {parsed_upd['coin']}")

# Lifespan Management
@asynccontextmanager
async def lifespan(app: FastAPI):
    # Setup SQLite tables on startup
    init_db()
    ensure_force_order_listener()
    
    # Authenticate Telethon if configured
    if telegram_client:
        try:
            print("Connecting to Telegram...")
            # Starts client. If login credentials session is missing, Telethon will prompt in the terminal.
            await telegram_client.start(phone=PHONE)
            print("Telegram Telethon Client Connected!")

            # Event handler to capture live channel signals/updates
            @telegram_client.on(events.NewMessage(chats=CHANNEL))
            async def event_handler(event):
                # Request a thread-safe database session
                db = SessionLocal()
                try:
                    await process_incoming_telegram_message(event.message, db)
                except Exception as e:
                    print(f"Error handling live Telegram message: {e}")
                finally:
                    db.close()

            print(f"Real-time streaming active on channel: '{CHANNEL}'")
        except Exception as e:
            print(f"Telethon client fail to launch: {e}")
            print("Server starting in database-only mode.")
    elif not TELEGRAM_ENABLED:
        print("Telegram ingestion disabled (TELEGRAM_ENABLED=false). Running in database-only mode.")
    else:
        print("Telegram API credentials missing. Running in database-only mode. Populate .env file to enable streaming.")
    
    yield
    
    # Cleanup on shutdown
    if telegram_client and telegram_client.is_connected():
        await telegram_client.disconnect()
        print("Telegram Telethon client disconnected.")

# FastAPI Init
app = FastAPI(title="Telegram Crypto Signal Tracker API", lifespan=lifespan)

# Allow CORS for local frontend requests
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ],
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "X-Admin-Token"],
)

# API ENDPOINTS

@app.get("/api/signals", response_model=List[SignalResponseSchema])
def get_signals(db: Session = Depends(get_db)):
    signals = db.query(Signal).order_by(Signal.date.desc()).all()
    # Format and serialize signals property mapping
    result = []
    for s in signals:
        duration_str = None
        if s.status in ["CLOSED_PROFIT", "CLOSED_LOSS"]:
            updates = db.query(Update).filter(Update.signal_id == s.id).order_by(Update.date.desc()).all()
            if updates:
                delta = updates[0].date - s.date
                duration_str = format_duration(delta.total_seconds())
        elif s.status == "ACTIVE":
            delta = datetime.utcnow() - s.date
            duration_str = f"Hace {format_duration(delta.total_seconds())}"

        # Calculate time_to_target_str and latest_target_name
        latest_target_name = "Ninguno"
        time_to_target_str = None
        
        latest_update = db.query(Update).filter(Update.signal_id == s.id).order_by(Update.date.desc()).first()
        if s.status == "CLOSED_LOSS":
            latest_target_name = "Stop Loss"
            if latest_update:
                delta = latest_update.date - s.date
                time_to_target_str = format_duration(delta.total_seconds())
            else:
                time_to_target_str = "Desconocido"
        elif latest_update:
            delta = latest_update.date - s.date
            time_to_target_str = format_duration(delta.total_seconds())
            if latest_update.target_hit is not None:
                latest_target_name = f"Target #{latest_update.target_hit}"
            else:
                latest_target_name = "Actualización"

        result.append({
            "id": s.id,
            "date": s.date.isoformat(),
            "coin": s.coin,
            "direction": s.direction,
            "leverage": s.leverage,
            "entry_price": s.entry_price,
            "targets": s.targets,
            "stop_loss": s.stop_loss,
            "status": s.status,
            "max_target_hit": s.max_target_hit,
            "max_profit_percent": s.max_profit_percent,
            "reached_100_percent": s.reached_100_percent,
            "source_message_id": s.source_message_id,
            "success_probability": s.success_probability,
            "duration_str": duration_str,
            "latest_target_name": latest_target_name,
            "time_to_target_str": time_to_target_str,
            "notes": s.notes or ""
        })
    return result

@app.get("/api/updates")
def get_updates(db: Session = Depends(get_db)):
    updates = db.query(Update).order_by(Update.date.desc()).all()
    return [{
        "id": u.id,
        "signal_id": u.signal_id,
        "coin": u.coin,
        "target_hit": u.target_hit,
        "profit_percent": u.profit_percent,
        "raw_text": u.raw_text,
        "date": u.date.isoformat(),
        "message_id": u.message_id
    } for u in updates]

@app.put("/api/signals/{signal_id}")
def update_signal(signal_id: str, payload: SignalUpdatePayload, db: Session = Depends(get_db)):
    signal = db.query(Signal).filter(Signal.id == signal_id).first()
    if not signal:
        raise HTTPException(status_code=404, detail="Signal not found")
    
    signal.status = payload.status
    signal.max_profit_percent = payload.max_profit_percent
    signal.max_target_hit = payload.max_target_hit
    signal.reached_100_percent = payload.max_profit_percent >= 100.0
    signal.notes = payload.notes

    db.add(signal)
    db.commit()
    return {"status": "updated", "id": signal.id}

@app.delete("/api/signals/{signal_id}")
def delete_signal(signal_id: str, db: Session = Depends(get_db), _auth=Depends(require_admin_token)):
    signal = db.query(Signal).filter(Signal.id == signal_id).first()
    if not signal:
        raise HTTPException(status_code=404, detail="Signal not found")
    
    db.delete(signal)
    db.commit()
    return {"status": "deleted"}

@app.post("/api/sync")
async def sync_history(limit: int = 300, db: Session = Depends(get_db)):
    if not TELEGRAM_ENABLED:
        return {
            "status": "disabled",
            "message": "La sincronización con Telegram está desactivada (TELEGRAM_ENABLED=false). El historial local sigue disponible en modo lectura.",
            "signals_imported": 0,
            "updates_imported": 0,
        }
    if not telegram_client:
        raise HTTPException(
            status_code=400, 
            detail="Telegram API credentials are not set. Fill in your .env variables."
        )
    if not telegram_client.is_connected():
        raise HTTPException(
            status_code=503, 
            detail="Telegram client is not authenticated or connected. Restart server and check terminal."
        )

    try:
        # Pull messages from oldest to newest to link updates to active signals chronologically
        messages = []
        async for msg in telegram_client.iter_messages(CHANNEL, limit=limit):
            messages.append(msg)
        
        messages.reverse() # Sort oldest to newest

        signals_before = db.query(Signal).count()
        updates_before = db.query(Update).count()

        for msg in messages:
            await process_incoming_telegram_message(msg, db)

        signals_after = db.query(Signal).count()
        updates_after = db.query(Update).count()

        return {
            "status": "success",
            "signals_imported": signals_after - signals_before,
            "updates_imported": updates_after - updates_before,
            "total_signals": signals_after,
            "total_updates": updates_after
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to sync channel history: {str(e)}")

@app.post("/api/reset")
def clear_db(db: Session = Depends(get_db), _auth=Depends(require_admin_token)):
    db.query(Signal).delete()
    db.query(Update).delete()
    db.commit()
    return {"status": "database reset complete"}

@app.post("/api/send_telegram_emergency")
def send_telegram_emergency(req: EmergencyAlertRequest, _auth=Depends(require_admin_token)):
    if not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHAT_ID:
        return {"status": "skipped", "reason": "bot credentials missing"}
    
    try:
        import urllib.request
        import json
        
        url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
        payload = {
            "chat_id": TELEGRAM_CHAT_ID,
            "text": req.message,
            "parse_mode": "HTML"
        }
        
        req_data = json.dumps(payload).encode("utf-8")
        req_obj = urllib.request.Request(
            url, 
            data=req_data, 
            headers={"Content-Type": "application/json"}
        )
        
        with urllib.request.urlopen(req_obj) as response:
            response.read()
            
        return {"status": "success"}
    except Exception as e:
        print(f"Error sending emergency telegram message: {e}")
        return {"status": "error", "reason": str(e)}


@app.get("/api/evaluation-stats")
def get_evaluation_stats(db: Session = Depends(get_db)):
    return compute_evaluation_stats(db)

@app.post("/api/evaluate-signals")
def evaluate_signals_endpoint(
    limit: int = 50,
    sl_atr_mult: float = 1.5,
    fallback_sl_pct: float = 2.5,
    expire_days: int = 7,
    fee_per_side: float = 0.0005,
    force: bool = False,
    db: Session = Depends(get_db),
):
    safe_limit = max(1, min(limit, 300))
    return run_historical_evaluation(
        db,
        limit=safe_limit,
        sl_atr_mult=sl_atr_mult,
        fallback_sl_pct=fallback_sl_pct,
        expire_days=expire_days,
        fee_per_side=fee_per_side,
        force=force,
    )

def calculate_ema(prices: list, period: int) -> float:
    if len(prices) < period:
        return prices[-1] if prices else 0.0
    k = 2 / (period + 1)
    ema = sum(prices[:period]) / period
    for p in prices[period:]:
        ema = p * k + ema * (1 - k)
    return ema

def calculate_ema_series(prices: list, period: int) -> list:
    if len(prices) < period:
        return []
    k = 2 / (period + 1)
    ema = sum(prices[:period]) / period
    out = [None] * (period - 1)
    out.append(ema)
    for p in prices[period:]:
        ema = p * k + ema * (1 - k)
        out.append(ema)
    return out

def calculate_rsi(prices: list, period: int = 14) -> float:
    if len(prices) < period + 1:
        return 50.0
    gains = []
    losses = []
    for i in range(1, len(prices)):
        change = prices[i] - prices[i - 1]
        if change > 0:
            gains.append(change)
            losses.append(0.0)
        else:
            gains.append(0.0)
            losses.append(abs(change))
            
    avg_gain = sum(gains[:period]) / period
    avg_loss = sum(losses[:period]) / period
    
    for i in range(period, len(gains)):
        avg_gain = (avg_gain * (period - 1) + gains[i]) / period
        avg_loss = (avg_loss * (period - 1) + losses[i]) / period
        
    if avg_loss == 0:
        return 100.0
    rs = avg_gain / avg_loss
    return 100.0 - (100.0 / (1.0 + rs))

def calculate_bollinger_bands(closes: list, period: int = 20, num_std_dev: float = 2.0) -> Optional[dict]:
    import math
    if len(closes) < period:
        return None
        
    recent_closes = closes[-period:]
    sma = sum(recent_closes) / period
    variance = sum((x - sma) ** 2 for x in recent_closes) / period
    std_dev = math.sqrt(variance)
    upper_band = sma + (num_std_dev * std_dev)
    lower_band = sma - (num_std_dev * std_dev)
    bandwidth = (upper_band - lower_band) / sma if sma > 0 else 0.0
    
    # Calculate historical bandwidths to compute percentile rank (squeeze detection)
    is_squeeze = False
    percentile = 50.0
    if len(closes) >= period + 30:
        bandwidths = []
        for i in range(len(closes) - 30, len(closes)):
            sub_closes = closes[i - period + 1 : i + 1]
            if len(sub_closes) == period:
                sub_sma = sum(sub_closes) / period
                sub_var = sum((x - sub_sma) ** 2 for x in sub_closes) / period
                sub_sd = math.sqrt(sub_var)
                sub_upper = sub_sma + (num_std_dev * sub_sd)
                sub_lower = sub_sma - (num_std_dev * sub_sd)
                sub_bw = (sub_upper - sub_lower) / sub_sma if sub_sma > 0 else 0.0
                bandwidths.append(sub_bw)
        if bandwidths:
            current_bw = bandwidths[-1]
            min_bw = min(bandwidths)
            max_bw = max(bandwidths)
            bw_range = max_bw - min_bw
            percentile = ((current_bw - min_bw) / bw_range * 100) if bw_range > 0 else 50.0
            is_squeeze = percentile <= 15.0 # Bottom 15% width triggers Squeeze
            
    # Determine position
    current_price = closes[-1]
    position = "MIDDLE"
    if current_price >= upper_band:
        position = "UPPER_TOUCH"
        signal_desc = "Precio sobre la Banda Superior. Alerta de Sobrecompra (posible corrección)."
    elif current_price <= lower_band:
        position = "LOWER_TOUCH"
        signal_desc = "Precio sobre la Banda Inferior. Alerta de Sobreventa (posible rebote)."
    elif current_price > sma:
        position = "INSIDE_UPPER"
        signal_desc = "El precio está cotizando en el canal alcista (medio-superior) de las bandas."
    else:
        position = "INSIDE_LOWER"
        signal_desc = "El precio está cotizando en el canal bajista (medio-inferior) de las bandas."
        
    if is_squeeze:
        signal_desc = "⚠️ COMPRESIÓN ACTIVA (SQUEEZE): Volatilidad extremadamente baja. Se anticipa una violenta ruptura de precio."
        
    return {
        "middle": round(sma, 4),
        "upper": round(upper_band, 4),
        "lower": round(lower_band, 4),
        "bandwidth": round(bandwidth, 4),
        "percentile": round(percentile, 1),
        "is_squeeze": is_squeeze,
        "position": position,
        "signal_desc": signal_desc
    }

def calculate_atr(kline_json: list, period: int = 14) -> float:
    if not kline_json or len(kline_json) < 2:
        return 0.0
    trs = []
    prev_close = float(kline_json[0][4])
    for k in kline_json[1:]:
        high = float(k[2])
        low = float(k[3])
        close = float(k[4])
        tr = max(high - low, abs(high - prev_close), abs(low - prev_close))
        trs.append(tr)
        prev_close = close
    if not trs:
        return 0.0
    if len(trs) < period:
        return sum(trs) / len(trs)
    atr = sum(trs[:period]) / period
    for tr in trs[period:]:
        atr = (atr * (period - 1) + tr) / period
    return atr

def session_structure_from_klines(kline_json: list) -> dict:
    result = {"pdh": None, "pdl": None, "vwap": None}
    if not kline_json:
        return result
    completed = kline_json[:-1] if len(kline_json) > 1 else kline_json
    window = completed[-24:] if len(completed) >= 8 else completed
    if not window:
        return result
    result["pdh"] = max(float(k[2]) for k in window)
    result["pdl"] = min(float(k[3]) for k in window)
    num = 0.0
    den = 0.0
    for k in window:
        high, low, close, vol = float(k[2]), float(k[3]), float(k[4]), float(k[5])
        typical = (high + low + close) / 3.0
        num += typical * vol
        den += vol
    if den > 0:
        result["vwap"] = num / den
    return result

def taker_flow_from_klines(kline_json: list, last_n: int = 12, window_label: str = "3h") -> dict:
    empty = {
        "window": window_label,
        "buy_quote": 0.0,
        "sell_quote": 0.0,
        "delta_quote": 0.0,
        "delta_pct": 0.0,
        "taker_ratio": 1.0,
        "flow": "MIXTO",
        "last_bar_delta_pct": 0.0,
        "last_bar_flow": "MIXTO",
    }
    if not kline_json:
        return empty
    window = kline_json[-last_n:] if len(kline_json) >= 2 else kline_json
    buy_q = 0.0
    sell_q = 0.0
    last_delta_pct = 0.0
    for k in window:
        try:
            vol = float(k[5])
            quote = float(k[7]) if len(k) > 7 else 0.0
            taker_buy = float(k[9]) if len(k) > 9 else 0.0
        except (TypeError, ValueError, IndexError):
            continue
        if vol <= 0:
            continue
        buy_share = min(1.0, max(0.0, taker_buy / vol))
        bar_buy = quote * buy_share
        bar_sell = quote * (1.0 - buy_share)
        buy_q += bar_buy
        sell_q += bar_sell
        bar_total = bar_buy + bar_sell
        last_delta_pct = ((bar_buy - bar_sell) / bar_total) * 100 if bar_total > 0 else 0.0
    total = buy_q + sell_q
    delta = buy_q - sell_q
    delta_pct = (delta / total) * 100 if total > 0 else 0.0
    ratio = (buy_q / sell_q) if sell_q > 0 else (2.0 if buy_q > 0 else 1.0)

    def flow_label(pct: float) -> str:
        if pct >= 12:
            return "ENTRANDO"
        if pct <= -12:
            return "SALIENDO"
        return "MIXTO"

    return {
        "window": window_label,
        "buy_quote": round(buy_q, 2),
        "sell_quote": round(sell_q, 2),
        "delta_quote": round(delta, 2),
        "delta_pct": round(delta_pct, 2),
        "taker_ratio": round(ratio, 3),
        "flow": flow_label(delta_pct),
        "last_bar_delta_pct": round(last_delta_pct, 2),
        "last_bar_flow": flow_label(last_delta_pct),
    }

def _scalp_px(val: float, ref: float) -> float:
    if ref >= 100:
        return round(val, 2)
    if ref >= 1:
        return round(val, 4)
    return round(val, 6)

def _rejection_empty(label: str = "Sin barrido reciente.") -> dict:
    return {
        "state": "NONE",
        "bias": "NONE",
        "magnet": None,
        "extreme": 0.0,
        "excursion_atr": 0.0,
        "retrace": 0.0,
        "mins_ago": 0,
        "label": label,
    }

def classify_rejection(klines_1m: list, last_price: float, magnets: list = None, atr_ref: float = 0.0) -> dict:
    """Rejection in ATR space from 1m highs/lows. Not candle-shape, not a GO/WAIT filter."""
    empty = _rejection_empty()
    if not isinstance(klines_1m, list) or len(klines_1m) < 16 or last_price <= 0:
        return empty
    closed = klines_1m[:-1] if len(klines_1m) > 16 else klines_1m
    atr = float(atr_ref or 0.0)
    if atr <= 0:
        atr = calculate_atr(closed, 14)
    if atr <= 0:
        return empty

    highs = [float(k[2]) for k in klines_1m]
    lows = [float(k[3]) for k in klines_1m]
    n = 1
    w_high = highs[-1]
    w_low = lows[-1]
    max_n = min(45, len(klines_1m))
    for i in range(2, max_n + 1):
        n = i
        w_high = max(highs[-i:])
        w_low = min(lows[-i:])
        if n >= 8 and (w_high - w_low) >= 1.2 * atr:
            break
    if n < 8:
        n = min(8, len(klines_1m))
        w_high = max(highs[-n:])
        w_low = min(lows[-n:])
    rng = w_high - w_low
    if rng <= 0:
        return empty

    close = last_price
    upper = max(0.0, w_high - close)
    lower = max(0.0, close - w_low)
    upper_atr = upper / atr
    lower_atr = lower / atr
    retrace_high = upper / rng
    retrace_low = lower / rng

    win_highs = highs[-n:]
    win_lows = lows[-n:]
    high_idx = len(win_highs) - 1 - win_highs[::-1].index(w_high)
    low_idx = len(win_lows) - 1 - win_lows[::-1].index(w_low)
    high_ago = n - 1 - high_idx
    low_ago = n - 1 - low_idx

    def nearest_magnet(price):
        best_name = None
        best_d = None
        for item in magnets or []:
            if not item or len(item) < 2:
                continue
            name, lvl = item[0], item[1]
            try:
                lvl = float(lvl)
            except (TypeError, ValueError):
                continue
            if lvl <= 0:
                continue
            d = abs(price - lvl)
            if best_d is None or d < best_d:
                best_d = d
                best_name = name
        if best_name is not None and best_d is not None and best_d <= 0.2 * atr:
            return best_name
        return None

    mag_high = nearest_magnet(w_high)
    mag_low = nearest_magnet(w_low)

    def pack(state, bias, magnet, extreme, excursion, retrace, mins_ago, label):
        return {
            "state": state,
            "bias": bias,
            "magnet": magnet,
            "extreme": _scalp_px(extreme, last_price),
            "excursion_atr": round(excursion, 2),
            "retrace": round(retrace, 2),
            "mins_ago": int(mins_ago),
            "label": label,
        }

    mag_near = mag_high or mag_low
    if mag_high and upper_atr <= 0.2:
        where = mag_high
        return pack(
            "PINCHE",
            "SHORT",
            where,
            w_high,
            max(lower_atr, 0.2),
            retrace_high,
            high_ago,
            f"Pinchando {where} {_scalp_px(w_high, last_price)}. Aún no rechazó.",
        )
    if mag_low and lower_atr <= 0.2:
        where = mag_low
        return pack(
            "PINCHE",
            "LONG",
            where,
            w_low,
            max(upper_atr, 0.2),
            retrace_low,
            low_ago,
            f"Pinchando {where} {_scalp_px(w_low, last_price)}. Aún no rechazó.",
        )

    min_exc = 0.45
    max_exc = 1.8
    min_retrace = 0.50
    max_retrace = 0.85
    bull = (
        min_exc <= lower_atr <= max_exc
        and min_retrace <= retrace_low <= max_retrace
        and upper_atr >= 0.15
        and low_ago <= 20
    )
    bear = (
        min_exc <= upper_atr <= max_exc
        and min_retrace <= retrace_high <= max_retrace
        and lower_atr >= 0.15
        and high_ago <= 20
    )
    pick = None
    if bull and bear:
        if low_ago != high_ago:
            pick = "LONG" if low_ago < high_ago else "SHORT"
        else:
            pick = "LONG" if lower_atr >= upper_atr else "SHORT"
    elif bull:
        pick = "LONG"
    elif bear:
        pick = "SHORT"

    if pick == "LONG":
        mag = mag_low
        tagged = mag or "low"
        ago = f" hace {low_ago}m" if low_ago > 0 else ""
        return pack(
            "RECHAZO",
            "LONG",
            mag,
            w_low,
            lower_atr,
            retrace_low,
            low_ago,
            f"Barrió {tagged} −{lower_atr:.2f} ATR y rechazó{ago}.",
        )
    if pick == "SHORT":
        mag = mag_high
        tagged = mag or "high"
        ago = f" hace {high_ago}m" if high_ago > 0 else ""
        return pack(
            "RECHAZO",
            "SHORT",
            mag,
            w_high,
            upper_atr,
            retrace_high,
            high_ago,
            f"Barrió {tagged} +{upper_atr:.2f} ATR y rechazó{ago}.",
        )

    if max(retrace_high, retrace_low) >= 0.88 and max(upper_atr, lower_atr) >= min_exc:
        return _rejection_empty("Impulso de rango, no mecha.")
    if mag_near and max(upper_atr, lower_atr) >= 0.3:
        return _rejection_empty("Extensión contra imán, sin rechazo (no volvió 50%).")
    if max(upper_atr, lower_atr) >= min_exc:
        return _rejection_empty("Extensión sin rechazo (aún no volvió 50%).")
    return empty

def classify_liquidity_window(now=None) -> dict:
    dt = now or datetime.utcnow()
    wd = dt.weekday()
    h = dt.hour + dt.minute / 60.0
    weekend = wd >= 5 or (wd == 4 and h >= 20)
    if weekend:
        return {"window": "WEEKEND", "hunt": False, "label": "Fin de semana · thin book", "score_adj": -12}
    if 12 <= h < 15:
        return {"window": "OVERLAP", "hunt": True, "label": "Overlap NY+Londres", "score_adj": 10}
    if 11 <= h < 16:
        return {"window": "NY", "hunt": True, "label": "Mañana NY", "score_adj": 6}
    if 0 <= h < 3:
        return {"window": "ASIA", "hunt": True, "label": "Asia", "score_adj": 4}
    if 7 <= h < 8:
        return {"window": "JUDAS", "hunt": False, "label": "Judas Swing", "score_adj": -6}
    if 7 <= h < 11:
        return {"window": "LONDON", "hunt": True, "label": "Londres", "score_adj": 4}
    if 16 <= h < 18:
        return {"window": "REST", "hunt": False, "label": "Descanso post-NY", "score_adj": -8}
    if 20 <= h < 24:
        return {"window": "DEAD", "hunt": False, "label": "Horas muertas", "score_adj": -14}
    if 5 <= h < 7:
        return {"window": "THIN", "hunt": False, "label": "Pre-Londres flojo", "score_adj": -6}
    return {"window": "NEUTRO", "hunt": False, "label": "Sin pico de liquidez", "score_adj": 0}

def classify_vol_break_15m(klines: list) -> dict:
    empty = {"vol_break_15m": False, "vol_15m_ratio": 1.0}
    if not isinstance(klines, list) or len(klines) < 40:
        return empty
    closed = klines[:-1] if len(klines) > 12 else klines
    vols = [float(k[5]) for k in closed]
    if len(vols) < 36:
        return empty
    chunk = vols[-36:]
    buckets = [sum(chunk[i:i + 3]) for i in range(0, 36, 3)]
    last = buckets[-1]
    prior = buckets[:-1]
    avg = (sum(prior) / len(prior)) if prior else 0.0
    ratio = (last / avg) if avg > 0 else 1.0
    return {"vol_break_15m": ratio >= 1.8, "vol_15m_ratio": round(ratio, 2)}

def classify_vol_breakout(klines: list, range_bars: int = 32, lookback: int = 3) -> dict:
    """Ruptura volumétrica en 15m: cierre fuera del rango previo con volumen, cuerpo y flujo a favor."""
    empty = {
        "state": "NONE",
        "side": None,
        "level": None,
        "range_high": None,
        "range_low": None,
        "bars_ago": None,
        "vol_ratio": 1.0,
        "body_ratio": 0.0,
        "wick_ratio": 0.0,
        "taker_buy_pct": 50.0,
        "holding": False,
        "retest": False,
        "beyond_atr": 0.0,
        "pillars": {},
    }
    if not isinstance(klines, list) or len(klines) < range_bars + lookback + 22:
        return empty
    closed = klines[:-1]
    try:
        o = [float(k[1]) for k in closed]
        h = [float(k[2]) for k in closed]
        l = [float(k[3]) for k in closed]
        c = [float(k[4]) for k in closed]
        v = [float(k[5]) for k in closed]
        tb = [float(k[9]) for k in closed]
    except (TypeError, ValueError, IndexError):
        return empty
    n = len(closed)
    atr = calculate_atr(closed[-30:], 14) or 0.0
    if atr <= 0:
        return empty

    for ago in reversed(range(lookback)):
        i = n - 1 - ago
        r0 = i - range_bars
        if r0 < 20:
            continue
        rng_hi = max(h[r0:i])
        rng_lo = min(l[r0:i])
        side = None
        if c[i] > rng_hi and c[i - 1] <= rng_hi:
            side, level = "LONG", rng_hi
        elif c[i] < rng_lo and c[i - 1] >= rng_lo:
            side, level = "SHORT", rng_lo
        if not side:
            continue

        avg_v = sum(v[i - 20:i]) / 20.0
        vol_ratio = max(v[i], max(v[i + 1:n], default=0.0)) / avg_v if avg_v > 0 else 1.0
        bar_rng = h[i] - l[i]
        body = abs(c[i] - o[i]) / bar_rng if bar_rng > 0 else 0.0
        if side == "LONG":
            wick = (h[i] - max(o[i], c[i])) / bar_rng if bar_rng > 0 else 0.0
        else:
            wick = (min(o[i], c[i]) - l[i]) / bar_rng if bar_rng > 0 else 0.0
        buy_pct = (tb[i] / v[i]) * 100.0 if v[i] > 0 else 50.0
        after = range(i + 1, n)
        tol = 0.1 * atr
        if side == "LONG":
            holding = all(c[j] > level - tol for j in after)
            retest = any(l[j] <= level + 0.3 * atr and c[j] > level for j in after)
            beyond = (c[-1] - level) / atr
        else:
            holding = all(c[j] < level + tol for j in after)
            retest = any(h[j] >= level - 0.3 * atr and c[j] < level for j in after)
            beyond = (level - c[-1]) / atr
        flow_ok = buy_pct >= 55.0 if side == "LONG" else buy_pct <= 45.0
        return {
            "state": "BREAK",
            "side": side,
            "level": level,
            "range_high": rng_hi,
            "range_low": rng_lo,
            "bars_ago": ago,
            "vol_ratio": round(vol_ratio, 2),
            "body_ratio": round(body, 2),
            "wick_ratio": round(wick, 2),
            "taker_buy_pct": round(buy_pct, 1),
            "holding": holding,
            "retest": retest,
            "beyond_atr": round(beyond, 2),
            "pillars": {
                "close_beyond": True,
                "volume": vol_ratio >= 1.8,
                "body": body >= 0.5 and wick <= 0.35,
                "flow": flow_ok,
                "hold": holding and ago >= 1,
            },
        }

    # Absorción: perforó el rango con volumen pero cerró dentro.
    i = n - 1
    r0 = i - range_bars
    rng_hi = max(h[r0:i])
    rng_lo = min(l[r0:i])
    avg_v = sum(v[i - 20:i]) / 20.0
    vol_ratio = v[i] / avg_v if avg_v > 0 else 1.0
    if vol_ratio >= 1.8 and h[i] > rng_hi and c[i] <= rng_hi:
        out = dict(empty)
        out.update({"state": "ABSORCION", "side": "LONG", "level": rng_hi, "range_high": rng_hi,
                    "range_low": rng_lo, "bars_ago": 0, "vol_ratio": round(vol_ratio, 2)})
        return out
    if vol_ratio >= 1.8 and l[i] < rng_lo and c[i] >= rng_lo:
        out = dict(empty)
        out.update({"state": "ABSORCION", "side": "SHORT", "level": rng_lo, "range_high": rng_hi,
                    "range_low": rng_lo, "bars_ago": 0, "vol_ratio": round(vol_ratio, 2)})
        return out
    return empty

def score_vol_breakout(brk: dict, oi_change_1h: Optional[float]) -> dict:
    state = brk.get("state")
    side = brk.get("side")
    if state == "ABSORCION":
        where = "máximo" if side == "LONG" else "mínimo"
        return {
            "verdict_state": "ABSORCION",
            "score": 15,
            "pillars_met": 0,
            "verdict": f"Perforó el {where} del rango con volumen ×{brk.get('vol_ratio')} pero cerró adentro. "
                       "Alguien absorbió la ruptura: posible trampa, no la persigas.",
            "notes": ["mecha con volumen", "cierre dentro del rango"],
        }
    if state != "BREAK":
        return {"verdict_state": "NONE", "score": 0, "pillars_met": 0, "verdict": "", "notes": []}

    p = dict(brk.get("pillars") or {})
    oi_ok = oi_change_1h is not None and oi_change_1h >= 0.5
    p["oi"] = oi_ok
    met = sum(1 for k in ("close_beyond", "volume", "body", "flow", "oi", "hold") if p.get(k))
    notes = []
    score = 20
    vr = brk.get("vol_ratio") or 1.0
    if p.get("volume"):
        score += 22 if vr >= 2.5 else 16
        notes.append(f"vol ×{vr:.2f}")
    else:
        notes.append(f"vol ×{vr:.2f} flojo")
    if p.get("body"):
        score += 12
        notes.append("cuerpo limpio")
    else:
        score -= 6
        notes.append(f"mecha {int((brk.get('wick_ratio') or 0) * 100)}%")
    buy = brk.get("taker_buy_pct") or 50.0
    if p.get("flow"):
        score += 14
        notes.append(f"takers {buy:.0f}% compra" if side == "LONG" else f"takers {100 - buy:.0f}% venta")
    else:
        notes.append("flujo no acompaña")
    if oi_change_1h is not None:
        if oi_ok:
            score += 14
            notes.append(f"OI +{oi_change_1h:.2f}%")
        elif oi_change_1h < -0.5:
            score -= 8
            notes.append(f"OI cae {oi_change_1h:.2f}% (cierres)")
    if p.get("hold"):
        score += 12
        notes.append("se sostiene afuera")
    if brk.get("retest"):
        score += 8
        notes.append("retesteó el nivel")
    beyond = brk.get("beyond_atr") or 0.0
    if beyond > 2.0:
        score -= 14
        notes.append(f"ya {beyond:.1f} ATR lejos: chase")

    if not p.get("volume"):
        score = min(score, 50)
    failed = not brk.get("holding")
    word = "máximo" if side == "LONG" else "mínimo"
    if failed:
        vstate = "FALLIDA"
        score = min(score, 20)
        verdict = f"Rompió el {word} del rango pero el precio regresó adentro. Ruptura fallida."
    elif met >= 5 and p.get("volume"):
        vstate = "CONFIRMADA"
        verdict = (f"Ruptura volumétrica {side} confirmada: cerró fuera del {word} de 8h con volumen, "
                   "flujo y Open Interest a favor.")
    elif brk.get("bars_ago") == 0:
        vstate = "EN_CURSO"
        verdict = f"Acaba de cerrar fuera del {word} del rango. Falta ver si se sostiene en las próximas velas."
    else:
        vstate = "PARCIAL"
        if not p.get("volume"):
            verdict = f"Rompió el {word} del rango sin volumen (×{vr:.2f}). Sin volumen no es ruptura volumétrica; suele regresar."
        else:
            verdict = f"Ruptura {side} con {met}/6 pilares. Confirma con flujo y Open Interest antes de entrar."
    if brk.get("retest") and not failed:
        verdict += " Ya retesteó el nivel: entrada más limpia que perseguir."

    return {
        "verdict_state": vstate,
        "score": max(0, min(100, int(score))),
        "pillars_met": met,
        "pillars": p,
        "verdict": verdict,
        "notes": notes[:5],
    }

def classify_path(klines: list, last_price: float, side: str, atr: float) -> dict:
    empty = {"path": "NEUTRO", "invalidation": 0.0, "label": "Sin lectura de camino"}
    if not isinstance(klines, list) or len(klines) < 16 or last_price <= 0 or atr <= 0:
        return empty
    closed = klines[:-1] if len(klines) > 16 else klines
    look = closed[-24:] if len(closed) >= 24 else closed
    highs = [float(k[2]) for k in look]
    lows = [float(k[3]) for k in look]
    wick_hits = 0
    for k in look:
        o, h, l, c = float(k[1]), float(k[2]), float(k[3]), float(k[4])
        rng = h - l
        if rng <= 0:
            continue
        upper = h - max(o, c)
        lower = min(o, c) - l
        if (upper / rng) >= 0.45 or (lower / rng) >= 0.45:
            wick_hits += 1
    wick_frac = wick_hits / max(1, len(look))
    prior_high = max(highs[:-3]) if len(highs) > 4 else max(highs)
    prior_low = min(lows[:-3]) if len(lows) > 4 else min(lows)
    if (side or "LONG") == "SHORT":
        floor = last_price - 0.8 * atr
        cluster = sum(1 for lv in lows if floor <= lv < last_price)
        rally = False
        if len(highs) >= 12:
            rise = max(highs[-12:]) - min(lows[-12:-3])
            rally = rise >= 1.2 * atr and last_price < max(highs[-12:]) - 0.25 * atr
        broke = last_price <= prior_low * 1.001
        inv = max(highs[-6:])
        if broke and cluster <= 3:
            return {"path": "LIMPIO", "invalidation": inv, "label": "Camino despejado: mínimos recientes"}
        if rally and cluster <= 5:
            return {"path": "DUMP", "invalidation": inv, "label": "Camino despejado: relleno de subida vertical"}
        if cluster >= 7 or wick_frac >= 0.45:
            return {"path": "SUCIO", "invalidation": inv, "label": "Zona sucia: rango/mechas a la izquierda"}
        return {"path": "NEUTRO", "invalidation": inv, "label": "Camino mixto"}
    ceiling = last_price + 0.8 * atr
    cluster = sum(1 for hv in highs if last_price < hv <= ceiling)
    dump = False
    if len(highs) >= 12:
        drop = max(highs[-12:-3]) - min(lows[-12:])
        dump = drop >= 1.2 * atr and last_price > min(lows[-12:]) + 0.25 * atr
    broke = last_price >= prior_high * 0.999
    inv = min(lows[-6:])
    if broke and cluster <= 3:
        return {"path": "LIMPIO", "invalidation": inv, "label": "Camino despejado: máximos recientes"}
    if dump and cluster <= 5:
        return {"path": "DUMP", "invalidation": inv, "label": "Camino despejado: relleno de caída vertical"}
    if cluster >= 7 or wick_frac >= 0.45:
        return {"path": "SUCIO", "invalidation": inv, "label": "Zona sucia: rango/mechas a la izquierda"}
    return {"path": "NEUTRO", "invalidation": inv, "label": "Camino mixto"}

def classify_scalp_setup(klines: list, last_price: float, funding: float = 0.0) -> dict:
    empty = {
        "setup": "NO",
        "side": "NONE",
        "score": 0,
        "ema9": 0.0,
        "ema21": 0.0,
        "rsi": 50.0,
        "atr": 0.0,
        "dist_9_atr": 0.0,
        "vol_ratio": 1.0,
        "flow": "MIXTO",
        "entry": 0.0,
        "sl": 0.0,
        "tp": 0.0,
        "hold_mins": 12,
        "order_type": "LIMIT",
        "verdict": "Sin velas 5m suficientes.",
        "notes": [],
        "window": "NEUTRO",
        "hunt": False,
        "window_label": "",
        "path": "NEUTRO",
        "path_label": "",
        "invalidation": 0.0,
    }
    if not isinstance(klines, list) or len(klines) < 24 or last_price <= 0:
        return empty
    closed = klines[:-1] if len(klines) > 24 else klines
    closes = [float(k[4]) for k in closed]
    opens = [float(k[1]) for k in closed]
    vols = [float(k[5]) for k in closed]
    ema9 = calculate_ema(closes, 9)
    ema21 = calculate_ema(closes, 21)
    atr = calculate_atr(closed, 14)
    rsi = calculate_rsi(closes, 14)
    flow = taker_flow_from_klines(closed, 6, "30m (6×5m)")
    avg_vol = sum(vols[-13:-1]) / 12 if len(vols) >= 13 else (sum(vols[:-1]) / max(1, len(vols) - 1))
    vol_ratio = (vols[-1] / avg_vol) if avg_vol > 0 else 1.0
    dist_9 = ((last_price - ema9) / atr) if atr > 0 else 0.0
    last3_green = sum(1 for i in range(-3, 0) if closes[i] >= opens[i])
    last3_red = 3 - last3_green
    vwap = None
    sess = session_structure_from_klines(closed[-12:]) if len(closed) >= 12 else None
    if sess:
        vwap = sess.get("vwap")
    vwap_atr = ((last_price - vwap) / atr) if (vwap and atr > 0) else 0.0

    notes = [f"EMA9 { 'sobre' if ema9 > ema21 else 'bajo'} 21", f"RSI {rsi:.0f}", f"vol 5m ×{vol_ratio:.2f}"]
    score_long = 0
    score_short = 0
    if ema9 > ema21:
        score_long += 22
    elif ema9 < ema21:
        score_short += 22
    if last_price >= ema9:
        score_long += 10
    if last_price <= ema9:
        score_short += 10
    if abs(dist_9) <= 0.4:
        score_long += 16 if last_price >= ema21 else 0
        score_short += 16 if last_price <= ema21 else 0
        notes.append("pegado a EMA 9")
    elif abs(dist_9) >= 0.9:
        if dist_9 > 0:
            score_long -= 18
            notes.append("chase LONG")
        else:
            score_short -= 18
            notes.append("chase SHORT")
    if 45 <= rsi <= 68:
        score_long += 10
    elif rsi > 74:
        score_long -= 16
        notes.append("RSI caliente")
    if 32 <= rsi <= 55:
        score_short += 10
    elif rsi < 26:
        score_short -= 16
        notes.append("RSI frío")
    if last3_green >= 2:
        score_long += 10
    if last3_red >= 2:
        score_short += 10
    if vol_ratio >= 1.25:
        score_long += 8
        score_short += 8
        notes.append("volumen 5m")
    if flow.get("flow") == "ENTRANDO":
        score_long += 14
        score_short -= 10
    elif flow.get("flow") == "SALIENDO":
        score_short += 14
        score_long -= 10
    if abs(vwap_atr) >= 1.15:
        if vwap_atr > 0:
            score_long -= 12
        else:
            score_short -= 12
        notes.append(f"{vwap_atr:+.1f} ATR vs VWAP")
    if funding >= 0.001:
        score_long -= 6
    elif funding <= -0.001:
        score_short -= 6

    liq = classify_liquidity_window()
    path_long = classify_path(klines, last_price, "LONG", atr)
    path_short = classify_path(klines, last_price, "SHORT", atr)
    if path_long.get("path") in ("LIMPIO", "DUMP"):
        score_long += 10
    elif path_long.get("path") == "SUCIO":
        score_long -= 16
    if path_short.get("path") in ("LIMPIO", "DUMP"):
        score_short += 10
    elif path_short.get("path") == "SUCIO":
        score_short -= 16
    score_long += liq.get("score_adj") or 0
    score_short += liq.get("score_adj") or 0

    score_long = max(0, min(100, score_long))
    score_short = max(0, min(100, score_short))
    if score_long >= score_short and score_long >= 48:
        side = "LONG"
        score = score_long
    elif score_short > score_long and score_short >= 48:
        side = "SHORT"
        score = score_short
    else:
        return {
            **empty,
            "setup": "NO",
            "score": max(score_long, score_short),
            "ema9": round(ema9, 6),
            "ema21": round(ema21, 6),
            "rsi": round(rsi, 1),
            "atr": round(atr, 8),
            "dist_9_atr": round(dist_9, 2),
            "vol_ratio": round(vol_ratio, 2),
            "flow": flow.get("flow") or "MIXTO",
            "verdict": "5m sin microtendencia limpia. No scalpees este nombre ahora.",
            "notes": notes[:5],
            "window": liq.get("window"),
            "hunt": liq.get("hunt"),
            "window_label": liq.get("label"),
            "path": "NEUTRO",
            "path_label": "",
            "invalidation": 0.0,
        }

    path = path_long if side == "LONG" else path_short
    if path.get("path") in ("LIMPIO", "DUMP"):
        notes.append(path.get("label") or "camino limpio")
    elif path.get("path") == "SUCIO":
        notes.append("zona sucia")
    if not liq.get("hunt"):
        notes.append(liq.get("label") or "fuera de ventana")

    near = abs(dist_9) <= 0.45
    setup = "GO" if near and score >= 62 else "WAIT"
    if setup == "GO" and (path.get("path") == "SUCIO" or not liq.get("hunt")):
        setup = "WAIT"
        notes.append("GO degradado: sucio o fuera de ventana")
    if setup == "GO":
        entry = last_price
        order_type = "MARKET"
    else:
        entry = ema9
        order_type = "LIMIT"
        notes.append("espera EMA 9")

    inv = float(path.get("invalidation") or 0.0)
    if side == "LONG":
        sl = min(ema21, entry - 1.15 * atr) if atr > 0 else entry * 0.997
        if sl >= entry:
            sl = entry - (1.15 * atr if atr > 0 else entry * 0.003)
        if inv and atr > 0 and entry - 1.35 * atr <= inv <= entry - 0.55 * atr:
            sl = max(sl, inv)
            notes.append("SL en invalidez")
        risk = entry - sl
        tp = entry + risk
        verdict = (
            "Scalp LONG en 5m: microtendencia 9>21. 1R y fuera. No lo conviertas en swing."
            if setup == "GO"
            else "LONG válido, pero estás lejos de EMA 9. Limit en la 9; no persigas."
        )
    else:
        sl = max(ema21, entry + 1.15 * atr) if atr > 0 else entry * 1.003
        if sl <= entry:
            sl = entry + (1.15 * atr if atr > 0 else entry * 0.003)
        if inv and atr > 0 and entry + 0.55 * atr <= inv <= entry + 1.35 * atr:
            sl = min(sl, inv)
            notes.append("SL en invalidez")
        risk = sl - entry
        tp = entry - risk
        verdict = (
            "Scalp SHORT en 5m: microtendencia 9<21. 1R y fuera. No lo conviertas en swing."
            if setup == "GO"
            else "SHORT válido, pero estás lejos de EMA 9. Limit en la 9; no persigas."
        )

    return {
        "setup": setup,
        "side": side,
        "score": int(score),
        "ema9": round(ema9, 6),
        "ema21": round(ema21, 6),
        "rsi": round(rsi, 1),
        "atr": round(atr, 8),
        "dist_9_atr": round(dist_9, 2),
        "vol_ratio": round(vol_ratio, 2),
        "flow": flow.get("flow") or "MIXTO",
        "entry": _scalp_px(entry, last_price),
        "sl": _scalp_px(sl, last_price),
        "tp": _scalp_px(tp, last_price),
        "hold_mins": 12 if setup == "GO" else 18,
        "order_type": order_type,
        "verdict": verdict,
        "notes": notes[:6],
        "window": liq.get("window"),
        "hunt": bool(liq.get("hunt")),
        "window_label": liq.get("label"),
        "path": path.get("path") or "NEUTRO",
        "path_label": path.get("label") or "",
        "invalidation": _scalp_px(inv, last_price) if inv else 0.0,
    }

def classify_price_stretch(
    last_price: float,
    vwap: float = None,
    ema50: float = None,
    atr: float = 0.0,
    rsi: float = 50.0,
    bb: dict = None,
    premium_pct: float = 0.0,
    funding: float = 0.0,
    change_24h: float = 0.0,
) -> dict:
    score = 0
    notes = []
    vwap_pct = 0.0
    atr_stretch = 0.0
    ema50_pct = 0.0
    if last_price > 0 and vwap:
        vwap_pct = ((last_price - vwap) / vwap) * 100
        if atr and atr > 0:
            atr_stretch = (last_price - vwap) / atr
        if atr_stretch >= 2.0:
            score += 35
            notes.append(f"+{vwap_pct:.1f}% vs VWAP ({atr_stretch:.1f} ATR)")
        elif atr_stretch >= 1.2:
            score += 22
            notes.append(f"+{vwap_pct:.1f}% vs VWAP")
        elif atr_stretch <= -2.0:
            score -= 35
            notes.append(f"{vwap_pct:.1f}% vs VWAP ({atr_stretch:.1f} ATR)")
        elif atr_stretch <= -1.2:
            score -= 22
            notes.append(f"{vwap_pct:.1f}% vs VWAP")
        elif abs(vwap_pct) >= 1.5:
            score += 10 if vwap_pct > 0 else -10
            notes.append(f"{vwap_pct:+.1f}% vs VWAP")
    if last_price > 0 and ema50:
        ema50_pct = ((last_price - ema50) / ema50) * 100
        if ema50_pct >= 8:
            score += 12
        elif ema50_pct <= -8:
            score -= 12
    if rsi >= 75:
        score += 20
        notes.append(f"RSI {rsi:.0f} sobrecomprado")
    elif rsi >= 68:
        score += 12
        notes.append(f"RSI {rsi:.0f}")
    elif rsi <= 25:
        score -= 20
        notes.append(f"RSI {rsi:.0f} sobrevendido")
    elif rsi <= 32:
        score -= 12
        notes.append(f"RSI {rsi:.0f}")
    if bb:
        pctile = bb.get("percentile")
        if pctile is not None:
            if pctile >= 95:
                score += 15
                notes.append("toca banda superior")
            elif pctile <= 5:
                score -= 15
                notes.append("toca banda inferior")
    if premium_pct >= 0.12:
        score += 15
        notes.append(f"prima perp {premium_pct:+.2f}%")
    elif premium_pct <= -0.12:
        score -= 15
        notes.append(f"perp con descuento {premium_pct:.2f}%")
    if funding >= 0.0008:
        score += 12
        notes.append("funding alto (longs caros)")
    elif funding <= -0.0008:
        score -= 12
        notes.append("funding negativo (shorts caros)")
    if change_24h >= 12:
        score += 10
    elif change_24h <= -12:
        score -= 10
    score = max(-100, min(100, score))
    if score >= 55:
        status = "INFLADO"
        verdict = "Precio muy inflado respecto a VWAP/valor medio. Alto riesgo de perseguir el pump."
    elif score >= 30:
        status = "ESTIRADO"
        verdict = "Precio estirado al alza. Mejor esperar pullback que comprar a mercado."
    elif score <= -55:
        status = "DEPRIMIDO"
        verdict = "Precio muy deprimido respecto a VWAP. Alto riesgo de perseguir el dump."
    elif score <= -30:
        status = "DEBIL"
        verdict = "Precio débil / por debajo de valor. Cuidado con shorts a mercado."
    else:
        status = "JUSTO"
        verdict = "Precio cerca de VWAP y bandas. No hay inflación extrema."
    return {
        "status": status,
        "score": score,
        "vwap_pct": round(vwap_pct, 2),
        "atr_stretch": round(atr_stretch, 2),
        "ema50_pct": round(ema50_pct, 2),
        "premium_pct": round(premium_pct, 4),
        "notes": notes[:4],
        "verdict": verdict,
    }

def calculate_parabolic_sar(
    klines: list,
    af_start: float = 0.02,
    af_step: float = 0.02,
    af_max: float = 0.20,
) -> Optional[dict]:
    """Calcula Parabolic SAR de Wilder sobre velas de Binance."""
    if not isinstance(klines, list) or len(klines) < 5:
        return None
    try:
        highs = [float(k[2]) for k in klines]
        lows = [float(k[3]) for k in klines]
        closes = [float(k[4]) for k in klines]
        opens = [float(k[1]) for k in klines]
    except (TypeError, ValueError, IndexError):
        return None

    is_up = closes[1] >= closes[0]
    sar = lows[0] if is_up else highs[0]
    ep = highs[0] if is_up else lows[0]
    af = af_start
    bars_since_flip = 1

    for i in range(1, len(klines)):
        prev_sar = sar
        sar = prev_sar + af * (ep - prev_sar)
        if is_up:
            bound_low = lows[i - 1]
            if i >= 2:
                bound_low = min(bound_low, lows[i - 2])
            sar = min(sar, bound_low)
            if lows[i] < sar:
                is_up = False
                sar = ep
                ep = lows[i]
                af = af_start
                bars_since_flip = 1
            else:
                bars_since_flip += 1
                if highs[i] > ep:
                    ep = highs[i]
                    af = min(af_max, af + af_step)
        else:
            bound_high = highs[i - 1]
            if i >= 2:
                bound_high = max(bound_high, highs[i - 2])
            sar = max(sar, bound_high)
            if highs[i] > sar:
                is_up = True
                sar = ep
                ep = highs[i]
                af = af_start
                bars_since_flip = 1
            else:
                bars_since_flip += 1
                if lows[i] < ep:
                    ep = lows[i]
                    af = min(af_max, af + af_step)

    ref_idx = -2 if len(klines) >= 3 else -1
    last_close = closes[ref_idx]
    last_open = opens[ref_idx]
    last_high = highs[ref_idx]
    last_low = lows[ref_idx]
    rng = last_high - last_low
    body_ratio = (abs(last_close - last_open) / rng) if rng > 0 else 0.0
    upper_wick_ratio = ((last_high - max(last_open, last_close)) / rng) if rng > 0 else 0.0
    lower_wick_ratio = ((min(last_open, last_close) - last_low) / rng) if rng > 0 else 0.0

    return {
        "sar": sar,
        "side": "LONG" if is_up else "SHORT",
        "bars_since_flip": bars_since_flip,
        "af": round(af, 2),
        "ep": ep,
        "body_ratio": round(body_ratio, 2),
        "upper_wick_ratio": round(upper_wick_ratio, 2),
        "lower_wick_ratio": round(lower_wick_ratio, 2),
    }

def classify_sar_confluence(
    klines_1h: list,
    klines_15m: list = None,
    last_price: float = 0.0,
    atr: float = 0.0,
    oi_change_1h: float = 0.0,
    funding_rate: float = 0.0,
    volume_flow: dict = None,
) -> dict:
    """Evalúa la triple confluencia: Puntos Parabolic SAR + Δ Open Interest + Volumen/Flujo."""
    empty = {
        "state": "NEUTRAL",
        "sar_side": "NEUTRAL",
        "sar_value": 0.0,
        "sar_15m_side": None,
        "sar_15m_value": None,
        "bars_since_flip": 0,
        "bars_15m_since_flip": None,
        "fresh_flip": False,
        "sar_dist_pct": 0.0,
        "sar_dist_atr": 0.0,
        "af": 0.02,
        "oi_change_1h": 0.0,
        "oi_rising": False,
        "vol_ratio": 1.0,
        "vol_rising": False,
        "wick_warning": False,
        "funding_overheated": False,
        "pillars_met": 0,
        "score": 0,
        "verdict": "Sin datos suficientes para evaluar SAR + OI + Volumen.",
        "notes": [],
    }
    sar_1h = calculate_parabolic_sar(klines_1h)
    if not sar_1h:
        return empty

    sar_15m = calculate_parabolic_sar(klines_15m) if klines_15m else None
    price = last_price if last_price > 0 else float(klines_1h[-1][4])
    sar_val = sar_1h["sar"]
    sar_side = sar_1h["side"]
    bars_1h = sar_1h["bars_since_flip"]
    bars_15m = sar_15m["bars_since_flip"] if sar_15m else None
    sar_15m_side = sar_15m["side"] if sar_15m else None

    dist_pct = ((price - sar_val) / price) * 100.0 if price > 0 else 0.0
    dist_atr = (abs(price - sar_val) / atr) if atr and atr > 0 else 0.0

    # Calcular ratio de volumen sobre las últimas 20 velas cerradas
    vol_ratio = 1.0
    try:
        vols = [float(k[5]) for k in klines_1h if len(k) > 5]
        if len(vols) >= 22:
            curr_v = max(vols[-1], vols[-2])
            avg_v = sum(vols[-22:-2]) / 20.0
            if avg_v > 0:
                vol_ratio = round(curr_v / avg_v, 2)
    except Exception:
        pass

    flow_dir = (volume_flow or {}).get("flow", "MIXTO")
    vol_rising_long = vol_ratio >= 1.3 or (vol_ratio >= 1.05 and flow_dir == "ENTRANDO")
    vol_rising_short = vol_ratio >= 1.3 or (vol_ratio >= 1.05 and flow_dir == "SALIENDO")

    oi_rising = oi_change_1h >= 0.8
    fresh_1h = bars_1h <= 4
    fresh_15m = bool(sar_15m and sar_15m_side == sar_side and (bars_15m or 99) <= 4)
    fresh_flip = fresh_1h or fresh_15m
    extended = bars_1h >= 14 and sar_1h["af"] >= 0.16

    wick_warning = (
        (sar_side == "LONG" and sar_1h["upper_wick_ratio"] >= 0.58 and sar_1h.get("body_ratio", 1.0) <= 0.35)
        or (sar_side == "SHORT" and sar_1h["lower_wick_ratio"] >= 0.58 and sar_1h.get("body_ratio", 1.0) <= 0.35)
    )
    funding_overheated = (
        (sar_side == "LONG" and funding_rate >= 0.0006)
        or (sar_side == "SHORT" and funding_rate <= -0.0006)
    )

    notes = []
    pillars = 1  # El SAR define el lado base (LONG o SHORT)
    score = 35

    if sar_side == "LONG":
        notes.append(f"SAR 1h abajo ({bars_1h}v)")
        if sar_15m_side == "LONG":
            score += 10
            notes.append(f"SAR 15m abajo ({bars_15m}v)")
        else:
            score -= 8
            notes.append("SAR 15m aún arriba")

        if fresh_flip:
            score += 14
            notes.append("flip fresco")
        elif extended:
            score -= 16
            notes.append(f"SAR maduro ({bars_1h} velas)")

        if oi_rising:
            pillars += 1
            score += 22 if oi_change_1h >= 1.8 else 15
            notes.append(f"OI +{oi_change_1h:.2f}%")
        elif oi_change_1h < -0.5:
            score -= 10
            notes.append(f"OI cae ({oi_change_1h:.2f}%)")

        if vol_rising_long:
            pillars += 1
            score += 20 if vol_ratio >= 1.6 else 14
            notes.append(f"vol ×{vol_ratio:.2f}")
        else:
            notes.append(f"vol ×{vol_ratio:.2f} normal")

        if wick_warning:
            score -= 15
            notes.append("mecha superior (absorción)")
        if funding_overheated:
            score -= 12
            notes.append("funding cargado")

        vol_ok = vol_rising_long
    else:
        notes.append(f"SAR 1h arriba ({bars_1h}v)")
        if sar_15m_side == "SHORT":
            score += 10
            notes.append(f"SAR 15m arriba ({bars_15m}v)")
        else:
            score -= 8
            notes.append("SAR 15m aún abajo")

        if fresh_flip:
            score += 14
            notes.append("flip fresco")
        elif extended:
            score -= 16
            notes.append(f"SAR maduro ({bars_1h} velas)")

        if oi_rising:
            pillars += 1
            score += 20 if oi_change_1h >= 1.8 else 14
            notes.append(f"OI +{oi_change_1h:.2f}%")

        if vol_rising_short:
            pillars += 1
            score += 20 if vol_ratio >= 1.6 else 14
            notes.append(f"vol ×{vol_ratio:.2f}")
        else:
            notes.append(f"vol ×{vol_ratio:.2f} normal")

        if wick_warning:
            score -= 15
            notes.append("mecha inferior (absorción)")
        if funding_overheated:
            score -= 12
            notes.append("funding negativo extremo")

        vol_ok = vol_rising_short

    score = max(0, min(100, int(round(score))))

    if pillars == 3 and not extended:
        state = "TRIPLE_LONG" if sar_side == "LONG" else "TRIPLE_SHORT"
        if sar_side == "LONG":
            verdict = (
                f"Triple confluencia LONG activa: puntos SAR debajo del precio ({bars_1h} velas), "
                f"Open Interest subiendo ({oi_change_1h:+.2f}%) y volumen/flujo respaldando (×{vol_ratio:.2f})."
            )
            if wick_warning:
                verdict += " Ojo: última vela dejó mecha superior de absorción."
        else:
            verdict = (
                f"Triple confluencia SHORT activa: puntos SAR encima del precio ({bars_1h} velas), "
                f"Open Interest entrando ({oi_change_1h:+.2f}%) y volumen/flujo de venta (×{vol_ratio:.2f})."
            )
    elif extended:
        state = "EXTENDED_LONG" if sar_side == "LONG" else "EXTENDED_SHORT"
        verdict = (
            f"El SAR lleva {bars_1h} velas en {sar_side} (AF {sar_1h['af']:.2f}). "
            "La señal inicial ya maduró; entrar a mercado aquí tiene riesgo de agotamiento."
        )
    elif pillars >= 2:
        state = "PARTIAL_LONG" if sar_side == "LONG" else "PARTIAL_SHORT"
        missing = "Open Interest (+OI)" if not oi_rising else "expansión de volumen"
        verdict = (
            f"Confluencia parcial {sar_side} (2/3 pilares). Puntos SAR a favor, "
            f"pero falta {missing} para confirmar convicción institucional completa."
        )
    else:
        state = "NEUTRAL"
        verdict = (
            f"Solo el SAR apunta a {sar_side} ({bars_1h}v), sin incremento de Open Interest "
            f"({oi_change_1h:+.2f}%) ni pico de volumen (×{vol_ratio:.2f})."
        )

    return {
        "state": state,
        "sar_side": sar_side,
        "sar_value": round(sar_val, 6),
        "sar_15m_side": sar_15m_side,
        "sar_15m_value": round(sar_15m["sar"], 6) if sar_15m else None,
        "bars_since_flip": bars_1h,
        "bars_15m_since_flip": bars_15m,
        "fresh_flip": fresh_flip,
        "sar_dist_pct": round(dist_pct, 2),
        "sar_dist_atr": round(dist_atr, 2),
        "af": sar_1h["af"],
        "oi_change_1h": round(oi_change_1h, 2),
        "oi_rising": oi_rising,
        "vol_ratio": vol_ratio,
        "vol_rising": bool(vol_ok),
        "wick_warning": wick_warning,
        "funding_overheated": funding_overheated,
        "pillars_met": pillars,
        "score": score,
        "verdict": verdict,
        "notes": notes[:5],
    }

def classify_ema_structure(
    last_price: float,
    ema50: float,
    ema200: float,
    atr: float = 0.0,
    klines=None,
    closes=None,
    direction: str = None,
) -> dict:
    empty = {
        "setup": "NONE",
        "stack": "PLANO",
        "ema50_pct": 0.0,
        "ema200_pct": 0.0,
        "dist_50_atr": 0.0,
        "near_50": False,
        "near_200": False,
        "retest_50": False,
        "ema50_rising": False,
        "action": "CUIDADO",
        "verdict": "Sin EMAs suficientes para leer régimen.",
        "notes": [],
    }
    if not last_price or last_price <= 0 or not ema50 or ema50 <= 0:
        return empty

    ema50_pct = ((last_price - ema50) / ema50) * 100
    ema200_pct = ((last_price - ema200) / ema200) * 100 if ema200 and ema200 > 0 else 0.0
    dist_atr = ((last_price - ema50) / atr) if atr and atr > 0 else 0.0
    tol = atr * 0.4 if atr and atr > 0 else last_price * 0.004
    near_50 = abs(last_price - ema50) <= tol
    near_200 = bool(ema200 and ema200 > 0 and abs(last_price - ema200) <= tol)

    stack = "PLANO"
    if ema200 and ema200 > 0:
        if ema50 > ema200 * 1.001:
            stack = "ALCISTA"
        elif ema50 < ema200 * 0.999:
            stack = "BAJISTA"

    above_50 = last_price >= ema50
    above_200 = (last_price >= ema200) if ema200 and ema200 > 0 else above_50
    below_both = (not above_50) and (not above_200)
    above_both = above_50 and above_200
    between = (above_50 != above_200) if ema200 and ema200 > 0 else False

    retest_long = False
    retest_short = False
    if isinstance(klines, list) and ema50 > 0:
        for bar in klines[-8:]:
            try:
                high = float(bar[2])
                low = float(bar[3])
                close = float(bar[4])
            except (TypeError, ValueError, IndexError):
                continue
            if low <= ema50 + tol and close >= ema50 - tol * 0.2:
                retest_long = True
            if high >= ema50 - tol and close <= ema50 + tol * 0.2:
                retest_short = True
        if last_price < ema50 - tol:
            retest_long = False
        if last_price > ema50 + tol:
            retest_short = False

    ema50_rising = False
    if isinstance(closes, list) and len(closes) >= 56:
        prev = calculate_ema(closes[:-6], 50)
        ema50_rising = ema50 > prev > 0

    notes = []
    if stack == "ALCISTA":
        notes.append("EMA 50 sobre EMA 200")
    elif stack == "BAJISTA":
        notes.append("EMA 50 bajo EMA 200")
    else:
        notes.append("EMAs planas / sin 200")
    notes.append(f"{ema50_pct:+.2f}% vs EMA 50")
    if ema200 and ema200 > 0:
        notes.append(f"{ema200_pct:+.2f}% vs EMA 200")
    if atr and atr > 0:
        notes.append(f"{dist_atr:+.2f} ATR de la 50")
    if ema50_rising:
        notes.append("EMA 50 subiendo")

    setup = "HOLDING"
    if between:
        setup = "CHOP"
    elif below_both and stack == "BAJISTA":
        if retest_short or near_50:
            setup = "RETEST"
        elif dist_atr <= -1.15:
            setup = "CHASE"
        else:
            setup = "HOLDING"
    elif above_both and stack == "ALCISTA":
        if retest_long or near_50:
            setup = "RETEST"
        elif dist_atr >= 1.15:
            setup = "CHASE"
        else:
            setup = "HOLDING"
    elif below_both:
        setup = "CONTRA"
    elif above_both and stack == "BAJISTA":
        setup = "CONTRA"
    elif not (ema200 and ema200 > 0):
        if above_50 and (retest_long or near_50):
            setup = "RETEST"
        elif (not above_50) and (retest_short or near_50):
            setup = "RETEST"
        elif abs(dist_atr) >= 1.15:
            setup = "CHASE"
    elif not above_50 and above_200:
        setup = "CHOP"
    elif above_50 and not above_200:
        setup = "CHOP"

    side = (direction or "").upper()
    if setup == "RETEST":
        action = "LIMIT_RETEST"
        if stack == "ALCISTA":
            verdict = "Pullback a EMA 50 con stack alcista. Zona de entrada LONG en limit, no a mercado."
        elif stack == "BAJISTA":
            verdict = "Rechazo en EMA 50 con stack bajista. Zona de entrada SHORT en limit, no a mercado."
        else:
            verdict = "Precio en la EMA 50. Mejor limit de retest que chase."
    elif setup == "CHASE":
        action = "ESPERAR"
        if dist_atr >= 0:
            verdict = f"Precio lejos de la EMA 50 ({dist_atr:+.1f} ATR). Espera retest; a mercado persigues el movimiento."
        else:
            verdict = f"Precio lejos debajo de la EMA 50 ({dist_atr:+.1f} ATR). Espera retest; no persigas el dump."
    elif setup == "CHOP":
        action = "CUIDADO"
        verdict = "Precio entre EMA 50 y 200. Sin régimen claro; LONG/SHORT frágiles hasta que recupere un lado."
    elif setup == "CONTRA":
        action = "CONTRA"
        if below_both:
            verdict = "Debajo de EMA 50 y 200. Un LONG va a contracorriente del stack."
        else:
            verdict = "Encima de las EMAs pero el stack es bajista. Un SHORT va a contracorriente, o el LONG aún no tiene régimen."
    else:
        action = "OK"
        if stack == "ALCISTA":
            verdict = "Precio sostiene EMA 50 con stack alcista. LONG válido con limit cerca de la 50, no chase."
        elif stack == "BAJISTA":
            verdict = "Precio sostiene por debajo de EMA 50 con stack bajista. SHORT válido con limit cerca de la 50."
        else:
            verdict = "Precio cerca de las EMAs sin stack claro. Reduce tamaño."

    if side == "LONG" and setup == "CONTRA":
        verdict = "LONG a contracorriente de las EMAs. Solo tiene sentido con squeeze/flujo a favor, no como tendencia."
    elif side == "SHORT" and setup == "CONTRA":
        verdict = "SHORT a contracorriente de las EMAs. El régimen de precio no acompaña."
    elif side == "LONG" and setup == "RETEST" and stack == "BAJISTA":
        verdict = "Toca EMA 50 pero el stack es bajista. No es un retest LONG; es más rechazo a SHORT."
        action = "CUIDADO"
    elif side == "SHORT" and setup == "RETEST" and stack == "ALCISTA":
        verdict = "Toca EMA 50 pero el stack es alcista. No es un retest SHORT; es más zona de compra."
        action = "CUIDADO"

    return {
        "setup": setup,
        "stack": stack,
        "ema50_pct": round(ema50_pct, 2),
        "ema200_pct": round(ema200_pct, 2),
        "dist_50_atr": round(dist_atr, 2),
        "near_50": near_50,
        "near_200": near_200,
        "retest_50": bool(retest_long or retest_short),
        "ema50_rising": ema50_rising,
        "action": action,
        "verdict": verdict,
        "notes": notes[:5],
    }

def _ema_ribbon_at(closes: list, price: float = None):
    if not isinstance(closes, list) or len(closes) < 200:
        return None
    e10 = calculate_ema(closes, 10)
    e20 = calculate_ema(closes, 20)
    e50 = calculate_ema(closes, 50)
    e200 = calculate_ema(closes, 200)
    last = price if price and price > 0 else closes[-1]
    if last <= 0:
        return None
    vals = [e10, e20, e50, e200]
    span = max(vals) - min(vals)
    return {
        "ema10": e10,
        "ema20": e20,
        "ema50": e50,
        "ema200": e200,
        "span": span,
        "mid": sum(vals) / 4.0,
        "hi": max(vals),
        "lo": min(vals),
        "width_pct": (span / last) * 100.0,
    }

def classify_ema_ribbon(closes: list, last_price: float, atr: float = 0.0) -> dict:
    empty = {
        "state": "NONE",
        "width_pct": 0.0,
        "width_prev_pct": 0.0,
        "ema10": 0.0,
        "ema20": 0.0,
        "ema50": 0.0,
        "ema200": 0.0,
        "long_score": 0,
        "bias": "WATCH",
        "price_vs_ribbon": "INSIDE",
        "verdict": "Sin historial para EMA 10/20/50/200.",
        "notes": [],
    }
    now = _ema_ribbon_at(closes, last_price)
    if not now:
        return empty
    prev = _ema_ribbon_at(closes[:-12], closes[-13] if len(closes) >= 213 else None) if len(closes) >= 212 else None
    width = now["width_pct"]
    width_prev = prev["width_pct"] if prev else width
    shrinking = bool(prev and width < width_prev * 0.82)
    expanding = bool(prev and width > width_prev * 1.22)
    was_tight = bool(prev and width_prev <= 1.35)
    span_atr = (now["span"] / atr) if atr and atr > 0 else None
    tight = width <= 1.2 or (span_atr is not None and span_atr <= 0.9)
    very_tight = width <= 0.7 or (span_atr is not None and span_atr <= 0.55)

    e10, e20, e50, e200 = now["ema10"], now["ema20"], now["ema50"], now["ema200"]
    micro_up = e10 > e20
    stacked_up = e10 >= e20 >= e50 and e50 >= e200 * 0.997
    price = last_price if last_price > 0 else closes[-1]
    above_mid = price >= now["mid"]
    above_all = price >= now["hi"] * 0.999
    below_all = price <= now["lo"] * 1.001
    if above_all:
        pos = "ABOVE"
    elif below_all:
        pos = "BELOW"
    else:
        pos = "INSIDE"

    if tight and not (expanding and micro_up and above_mid and width <= 1.75):
        state = "COMPRIMIDO"
    elif (was_tight or shrinking) and expanding and micro_up and above_mid and width <= 1.75:
        state = "IGNICION"
    elif stacked_up and width >= 1.8 and above_mid:
        state = "EXPANDIDO"
    else:
        state = "NEUTRO"

    score = 0
    notes = [f"ovillo {width:.2f}%"]
    if tight:
        score += 36
        notes.append("EMAs juntas")
    if very_tight:
        score += 18
        notes.append("compresión fuerte")
    if shrinking:
        score += 14
        notes.append("se están juntando")
    if above_mid:
        score += 12
    if micro_up:
        score += 12
        notes.append("10 > 20")
    if stacked_up:
        score += 8
        notes.append("abanico alcista")
    if state == "IGNICION":
        score += 18
    if above_all and tight:
        score += 8
    if below_all:
        score -= 18
        notes.append("precio bajo el ovillo")
    if e10 < e20 and price < e20:
        score -= 10
    score = max(0, min(100, int(round(score))))

    if state == "IGNICION" and score >= 50:
        bias = "LONG"
        verdict = "El ovillo 10/20/50/200 se abre hacia arriba. Posible brinco LONG; confirma con volumen, no persigas si ya se fue 2 ATR."
    elif state == "COMPRIMIDO" and above_mid and score >= 45:
        bias = "WATCH_LONG"
        verdict = "EMAs casi alineadas sobre el precio medio. Energía comprimida: vigila ruptura LONG por encima del ovillo (limit), no el lado todavía."
    elif state == "COMPRIMIDO" and below_all:
        bias = "WATCH"
        verdict = "EMAs juntas pero el precio está debajo. La expansión puede ser SHORT; no asumas el brinco alcista."
    elif state == "EXPANDIDO":
        bias = "LATE"
        verdict = "El abanico ya se abrió. El brinco grande pudo haber pasado; mejor pullback a EMA 10/20 que chase."
    else:
        bias = "WATCH"
        verdict = "Las EMAs no están lo bastante juntas ni abriéndose al alza. Sin señal de brinco."

    return {
        "state": state,
        "width_pct": round(width, 3),
        "width_prev_pct": round(width_prev, 3),
        "ema10": round(e10, 6),
        "ema20": round(e20, 6),
        "ema50": round(e50, 6),
        "ema200": round(e200, 6),
        "long_score": score,
        "bias": bias,
        "price_vs_ribbon": pos,
        "verdict": verdict,
        "notes": notes[:5],
    }

def _ema_fast_vs_stack(e10, e20, e50, e200):
    if None in (e10, e20, e50, e200):
        return None
    if e10 > e20 and e10 > e50 and e10 > e200:
        return "ABOVE"
    if e10 < e20 and e10 < e50 and e10 < e200:
        return "BELOW"
    return "MIXED"

def _ema_last_hurdle(prev_fast, now_fast, prev_slow, now_slow, event: str):
    names = ("20", "50", "200")
    if event == "GOLDEN":
        cleared = [
            name for name in names
            if prev_slow[name] is not None and now_slow[name] is not None
            and prev_fast <= prev_slow[name] and now_fast > now_slow[name]
        ]
        for name in ("200", "50", "20"):
            if name in cleared:
                return name
    elif event == "DEATH":
        cleared = [
            name for name in names
            if prev_slow[name] is not None and now_slow[name] is not None
            and prev_fast >= prev_slow[name] and now_fast < now_slow[name]
        ]
        for name in ("200", "50", "20"):
            if name in cleared:
                return name
    return None

def classify_ema_cross(closes: list, last_price: float) -> dict:
    """EMA 10 acaba de quedar sobre (golden) o bajo (death) EMA 20, 50 y 200."""
    empty = {
        "event": "NONE",
        "bars_ago": None,
        "ema10": None,
        "ema20": None,
        "ema50": None,
        "ema200": None,
        "spread_pct": None,
        "price_vs_10_pct": None,
        "price_vs_50_pct": None,
        "last_hurdle": None,
        "stacked": False,
        "score": 0,
        "fresh": False,
        "side": None,
        "verdict": "Sin historial suficiente para EMA 10/20/50/200.",
        "notes": [],
    }
    if not closes or len(closes) < 210:
        return empty
    s10 = calculate_ema_series(closes, 10)
    s20 = calculate_ema_series(closes, 20)
    s50 = calculate_ema_series(closes, 50)
    s200 = calculate_ema_series(closes, 200)
    if min(len(s10), len(s20), len(s50), len(s200)) < 201:
        return empty

    last_idx = None
    last_event = "NONE"
    last_hurdle = None
    for i in range(201, len(closes)):
        prev = (s10[i - 1], s20[i - 1], s50[i - 1], s200[i - 1])
        now = (s10[i], s20[i], s50[i], s200[i])
        if None in prev or None in now:
            continue
        before = _ema_fast_vs_stack(*prev)
        after = _ema_fast_vs_stack(*now)
        if before != "ABOVE" and after == "ABOVE":
            last_idx = i
            last_event = "GOLDEN"
            last_hurdle = _ema_last_hurdle(
                prev[0], now[0],
                {"20": prev[1], "50": prev[2], "200": prev[3]},
                {"20": now[1], "50": now[2], "200": now[3]},
                "GOLDEN",
            )
        elif before != "BELOW" and after == "BELOW":
            last_idx = i
            last_event = "DEATH"
            last_hurdle = _ema_last_hurdle(
                prev[0], now[0],
                {"20": prev[1], "50": prev[2], "200": prev[3]},
                {"20": now[1], "50": now[2], "200": now[3]},
                "DEATH",
            )

    ema10, ema20, ema50, ema200 = s10[-1], s20[-1], s50[-1], s200[-1]
    price = float(last_price or closes[-1] or 0.0)
    if None in (ema10, ema20, ema50, ema200) or ema10 == 0:
        return empty

    hi = max(ema10, ema20, ema50, ema200)
    lo = min(ema10, ema20, ema50, ema200)
    mid = (hi + lo) / 2.0
    spread_pct = ((hi - lo) / mid) * 100.0 if mid else 0.0
    vs10 = ((price - ema10) / ema10) * 100.0
    stacked_up = ema10 >= ema20 >= ema50 and ema50 >= ema200 * 0.997
    stacked_down = ema10 <= ema20 <= ema50 and ema50 <= ema200 * 1.003
    stacked = stacked_up if last_event != "DEATH" else stacked_down
    bars_ago = (len(closes) - 1 - last_idx) if last_idx is not None else None
    fresh = last_event in ("GOLDEN", "DEATH") and bars_ago is not None and bars_ago <= 8
    pos = _ema_fast_vs_stack(ema10, ema20, ema50, ema200)
    notes = []
    score = 0
    side = None
    verdict = "EMA 10 no ha cruzado 20, 50 y 200 a la vez en el historial 1h cargado."

    if last_event == "GOLDEN" and bars_ago is not None:
        side = "LONG"
        score = max(0, 100 - bars_ago * 8)
        if stacked_up:
            score += 12
            notes.append("abanico 10>20>50>200")
        else:
            notes.append("10 sobre todas, stack aún sucio")
        if last_hurdle:
            score += 10 if last_hurdle == "200" else 6
            notes.append(f"último obstáculo: EMA {last_hurdle}")
        if price >= ema10:
            score += 8
            notes.append("precio sobre EMA 10")
        else:
            score -= 10
            notes.append("precio aún bajo EMA 10")
        if vs10 > 3.5:
            score -= 16
            notes.append("estirado vs 10: chase")
        elif 0 <= vs10 <= 1.2:
            score += 8
            notes.append("cerca de EMA 10")
        if spread_pct <= 1.6:
            score += 8
            notes.append("ovillo aún junto")
        if bars_ago == 0:
            notes.append("cruce en esta hora")
        elif bars_ago <= 8:
            notes.append(f"hace {bars_ago}h")
        else:
            notes.append(f"hace {bars_ago}h — ya no fresco")
            score -= 14
        if bars_ago <= 8:
            verdict = "EMA 10 acaba de quedar por encima de 20, 50 y 200 en 1h. El ovillo se alineó al alza; confirma con volumen, no persigas si ya se fue."
        else:
            verdict = "El cruce de EMA 10 sobre 20/50/200 ya no es fresco. El tramo pudo haber empezado; busca pullback a EMA 10/20, no chase."
    elif last_event == "DEATH" and bars_ago is not None:
        side = "SHORT"
        score = max(0, 100 - bars_ago * 8)
        if stacked_down:
            score += 12
            notes.append("abanico 10<20<50<200")
        else:
            notes.append("10 bajo todas, stack aún sucio")
        if last_hurdle:
            score += 10 if last_hurdle == "200" else 6
            notes.append(f"último obstáculo: EMA {last_hurdle}")
        if price <= ema10:
            score += 8
            notes.append("precio bajo EMA 10")
        else:
            score -= 10
            notes.append("precio aún sobre EMA 10")
        if vs10 < -3.5:
            score -= 16
            notes.append("estirado vs 10: chase")
        elif -1.2 <= vs10 <= 0:
            score += 8
            notes.append("cerca de EMA 10")
        if spread_pct <= 1.6:
            score += 8
            notes.append("ovillo aún junto")
        if bars_ago == 0:
            notes.append("cruce en esta hora")
        elif bars_ago <= 8:
            notes.append(f"hace {bars_ago}h")
        else:
            notes.append(f"hace {bars_ago}h — ya no fresco")
            score -= 14
        if bars_ago <= 8:
            verdict = "EMA 10 acaba de quedar por debajo de 20, 50 y 200 en 1h. El ovillo se alineó a la baja; confirma con volumen, no persigas si ya se fue."
        else:
            verdict = "El cruce de EMA 10 bajo 20/50/200 ya no es fresco. El tramo pudo haber empezado; busca pullback a EMA 10/20, no chase."
    elif pos == "ABOVE":
        notes.append("10 ya sobre 20/50/200")
        verdict = "EMA 10 ya está sobre 20, 50 y 200. El cruce no es reciente; el ovillo ya está alineado al alza."
    elif pos == "BELOW":
        notes.append("10 ya bajo 20/50/200")
        verdict = "EMA 10 ya está bajo 20, 50 y 200. El cruce no es reciente; el ovillo ya está alineado a la baja."
    else:
        notes.append("10 aún en medio del ovillo")
        verdict = "EMA 10 todavía no ha cruzado las tres (20, 50 y 200). Sin evento."

    return {
        "event": last_event,
        "bars_ago": bars_ago,
        "ema10": round(ema10, 6),
        "ema20": round(ema20, 6),
        "ema50": round(ema50, 6),
        "ema200": round(ema200, 6),
        "spread_pct": round(spread_pct, 3),
        "price_vs_10_pct": round(vs10, 3),
        "price_vs_50_pct": round(vs10, 3),
        "last_hurdle": last_hurdle,
        "stacked": bool(stacked),
        "score": max(0, min(100, int(score))),
        "fresh": fresh,
        "side": side,
        "verdict": verdict,
        "notes": notes[:5],
    }

def _empty_sr_levels(tf: str = "1h") -> dict:
    return {
        "tf": tf,
        "resistance": None,
        "support": None,
        "above": [],
        "below": [],
        "verdict": "Sin niveles claros cerca del precio",
    }

def _sr_level_payload(price: float, last_price: float, source: str, touches: int, role: str) -> dict:
    dist_pct = ((price - last_price) / last_price) * 100.0 if last_price > 0 else 0.0
    return {
        "price": _scalp_px(price, last_price) if last_price >= 0.01 else float(f"{price:.5g}"),
        "dist_pct": round(dist_pct, 3),
        "source": source,
        "touches": int(touches),
        "role": role,
    }

def classify_sr_levels(klines: list, last_price: float, tf: str = "1h") -> dict:
    """Soportes/resistencias: swings, rango reciente y EMAs donde el precio puede frenar o regresar."""
    empty = _empty_sr_levels(tf)
    if not isinstance(klines, list) or len(klines) < 24 or not last_price or last_price <= 0:
        return empty

    closed = klines[:-1] if len(klines) > 24 else klines
    look = closed[-96:] if len(closed) >= 96 else closed
    if len(look) < 20:
        return empty

    highs = [float(k[2]) for k in look]
    lows = [float(k[3]) for k in look]
    closes = [float(k[4]) for k in look]
    atr = calculate_atr(look, 14) or (last_price * 0.01)
    tol = max(atr * 0.35, last_price * 0.0025)

    raw = []  # (price, source, base_touches)

    strength = 2
    for i in range(strength, len(look) - strength):
        h = highs[i]
        l = lows[i]
        if h >= max(highs[i - strength:i + strength + 1]):
            raw.append((h, "swing", 1))
        if l <= min(lows[i - strength:i + strength + 1]):
            raw.append((l, "swing", 1))

    range_high = max(highs)
    range_low = min(lows)
    raw.append((range_high, f"rango_{tf}", 2))
    raw.append((range_low, f"rango_{tf}", 2))

    try:
        sess = session_structure_from_klines(closed)
        for key, src in (("pdh", "PDH 24h"), ("pdl", "PDL 24h"), ("vwap", "VWAP 24h")):
            val = sess.get(key)
            if val and float(val) > 0:
                raw.append((float(val), src, 2))
    except Exception:
        pass

    if len(closes) >= 20:
        raw.append((calculate_ema(closes, 20), "EMA 20", 2))
    if len(closes) >= 50:
        raw.append((calculate_ema(closes, 50), "EMA 50", 3))
    if len(closes) >= 200:
        raw.append((calculate_ema(closes, 200), "EMA 200", 3))
    elif len(closes) >= 100:
        raw.append((calculate_ema(closes, min(100, len(closes))), "EMA lenta", 2))

    # Cluster nearby prices; keep strongest source label and touch count.
    clusters = []
    for price, source, base_touches in sorted(raw, key=lambda x: x[0]):
        if price <= 0:
            continue
        merged = False
        for c in clusters:
            if abs(c["price"] - price) <= tol:
                n = c["n"] + 1
                c["price"] = (c["price"] * c["n"] + price) / n
                c["n"] = n
                c["touches"] = c["touches"] + base_touches
                # Prefer named levels over generic swing when clustering.
                if source != "swing" and (c["source"] == "swing" or base_touches >= 2):
                    c["source"] = source
                merged = True
                break
        if not merged:
            clusters.append({
                "price": float(price),
                "source": source,
                "touches": int(base_touches),
                "n": 1,
            })

    # Extra touches: how many bars wicked into the zone.
    for c in clusters:
        band_lo = c["price"] - tol
        band_hi = c["price"] + tol
        hits = 0
        for h, l in zip(highs, lows):
            if l <= band_hi and h >= band_lo:
                hits += 1
        c["touches"] = max(c["touches"], hits)

    above = []
    below = []
    max_dist = max(atr * 8.0, last_price * 0.08)
    for c in clusters:
        dist = c["price"] - last_price
        if abs(dist) < tol * 0.35:
            continue
        if abs(dist) > max_dist:
            continue
        if dist > 0:
            above.append(_sr_level_payload(c["price"], last_price, c["source"], c["touches"], "RESISTANCE"))
        else:
            below.append(_sr_level_payload(c["price"], last_price, c["source"], c["touches"], "SUPPORT"))

    above.sort(key=lambda lv: (abs(lv["dist_pct"]), -lv["touches"]))
    below.sort(key=lambda lv: (abs(lv["dist_pct"]), -lv["touches"]))

    resistance = above[0] if above else None
    support = below[0] if below else None

    bits = []
    if resistance:
        bits.append(
            f"Resistencia {resistance['price']} "
            f"(+{resistance['dist_pct']:.2f}% · {resistance['source']} · {resistance['touches']} toques)"
        )
    if support:
        bits.append(
            f"Soporte {support['price']} "
            f"({support['dist_pct']:.2f}% · {support['source']} · {support['touches']} toques)"
        )
    if resistance and abs(resistance["dist_pct"]) <= 1.2:
        bits.append("cerca de resistencia: posible frenada o rechazo al subir")
    if support and abs(support["dist_pct"]) <= 1.2:
        bits.append("cerca de soporte: posible frenada o rebote al bajar")

    return {
        "tf": tf,
        "resistance": resistance,
        "support": support,
        "above": above[:3],
        "below": below[:3],
        "verdict": " · ".join(bits) if bits else empty["verdict"],
    }

def _pct_returns(closes: list, n: int = 24) -> list:
    if not closes or len(closes) < 3:
        return []
    span = min(n, len(closes) - 1)
    out = []
    for i in range(len(closes) - span, len(closes)):
        prev = closes[i - 1]
        cur = closes[i]
        if prev:
            out.append((cur - prev) / prev)
    return out

def _corr(xs: list, ys: list):
    n = min(len(xs), len(ys))
    if n < 8:
        return None
    a = xs[-n:]
    b = ys[-n:]
    ma = sum(a) / n
    mb = sum(b) / n
    cov = sum((x - ma) * (y - mb) for x, y in zip(a, b))
    va = sum((x - ma) ** 2 for x in a)
    vb = sum((y - mb) ** 2 for y in b)
    if va <= 0 or vb <= 0:
        return 0.0
    return cov / ((va ** 0.5) * (vb ** 0.5))

def classify_btc_market(closes: list) -> dict:
    """Marea de BTC: si sube, las alts suelen subir; si baja, suelen caer."""
    empty = {
        "regime": "MIXED",
        "trend": "NEUTRAL",
        "impulse": "FLAT",
        "change_1h": 0.0,
        "change_4h": 0.0,
        "change_24h": 0.0,
        "ema50": None,
        "last_price": None,
        "verdict": "Sin datos de BTC.",
    }
    if not closes or len(closes) < 6:
        return empty

    def pct(a, b):
        return ((b - a) / a) * 100.0 if a else 0.0

    last = closes[-1]
    chg_1h = pct(closes[-2], last) if len(closes) >= 2 else 0.0
    chg_4h = pct(closes[-5], last) if len(closes) >= 5 else chg_1h
    chg_24h = pct(closes[-25], last) if len(closes) >= 25 else pct(closes[0], last)
    ema50 = calculate_ema(closes, 50) if len(closes) >= 50 else None
    if ema50:
        trend = "BULLISH" if last > ema50 else "BEARISH"
    elif chg_24h > 0.15:
        trend = "BULLISH"
    elif chg_24h < -0.15:
        trend = "BEARISH"
    else:
        trend = "NEUTRAL"

    mag_1h, mag_4h = abs(chg_1h), abs(chg_4h)
    if mag_1h >= 0.7 or mag_4h >= 1.5:
        impulse = "STRONG"
    elif mag_1h >= 0.25 or mag_4h >= 0.55:
        impulse = "MILD"
    else:
        impulse = "FLAT"

    if chg_4h >= 0.45 and chg_1h >= -0.12:
        regime = "RISK_ON"
    elif chg_4h <= -0.45 and chg_1h <= 0.12:
        regime = "RISK_OFF"
    elif chg_24h >= 1.8 and chg_1h >= 0:
        regime = "RISK_ON"
    elif chg_24h <= -1.8 and chg_1h <= 0:
        regime = "RISK_OFF"
    else:
        regime = "MIXED"

    if regime == "RISK_ON":
        verdict = (
            f"BTC sube ({chg_4h:+.2f}% 4h, {chg_1h:+.2f}% 1h). "
            "Las alts suelen seguir al alza."
        )
    elif regime == "RISK_OFF":
        verdict = (
            f"BTC baja ({chg_4h:+.2f}% 4h, {chg_1h:+.2f}% 1h). "
            "Las alts suelen caer con él."
        )
    else:
        verdict = (
            f"BTC mixto ({chg_4h:+.2f}% 4h, {chg_1h:+.2f}% 1h). "
            "La marea no empuja un lado claro."
        )

    return {
        "regime": regime,
        "trend": trend,
        "impulse": impulse,
        "change_1h": round(chg_1h, 3),
        "change_4h": round(chg_4h, 3),
        "change_24h": round(chg_24h, 3),
        "ema50": round(ema50, 2) if ema50 else None,
        "last_price": last,
        "verdict": verdict,
    }

def score_btc_tide(btc: dict, btc_closes: list, coin_closes: list, direction: str, is_btc: bool) -> dict:
    """0-100: qué tanto BTC favorece LONG o SHORT de esta moneda."""
    regime = (btc or {}).get("regime") or "MIXED"
    impulse = (btc or {}).get("impulse") or "FLAT"
    trend = (btc or {}).get("trend") or "NEUTRAL"
    direction_upper = (direction or "").upper()
    corr = None
    if btc_closes and coin_closes and not is_btc:
        corr = _corr(_pct_returns(btc_closes, 24), _pct_returns(coin_closes, 24))
    coupled = corr is None or corr >= 0.35
    notes = []
    if corr is not None:
        notes.append(f"corr 24×1h {corr:.2f}")

    score = 50.0
    aligned = True
    if is_btc:
        notes.append("es el líder")
        if direction_upper == "LONG" and regime == "RISK_ON":
            score = 80.0
        elif direction_upper == "SHORT" and regime == "RISK_OFF":
            score = 80.0
        elif direction_upper == "LONG" and regime == "RISK_OFF":
            score = 28.0
            aligned = False
        elif direction_upper == "SHORT" and regime == "RISK_ON":
            score = 28.0
            aligned = False
        elif direction_upper in ("LONG", "SHORT") and trend:
            with_trend = (direction_upper == "LONG" and trend == "BULLISH") or (
                direction_upper == "SHORT" and trend == "BEARISH"
            )
            score = 62.0 if with_trend else 42.0
            aligned = with_trend
        verdict = "Es BTC: marca la marea del resto, no la sigue."
    else:
        if direction_upper == "LONG":
            if regime == "RISK_ON":
                score = 78.0
                notes.append("BTC empuja alts al alza")
            elif regime == "RISK_OFF":
                score = 22.0
                aligned = False
                notes.append("BTC arrastra alts a la baja")
            else:
                notes.append("BTC sin marea clara")
            if impulse == "STRONG":
                score += 10.0 if aligned else -10.0
            if trend == "BULLISH":
                score += 6.0
            elif trend == "BEARISH":
                score -= 8.0
        elif direction_upper == "SHORT":
            if regime == "RISK_OFF":
                score = 78.0
                notes.append("BTC empuja alts a la baja")
            elif regime == "RISK_ON":
                score = 22.0
                aligned = False
                notes.append("BTC levanta alts: SHORT a contracorriente")
            else:
                notes.append("BTC sin marea clara")
            if impulse == "STRONG":
                score += 10.0 if aligned else -10.0
            if trend == "BEARISH":
                score += 6.0
            elif trend == "BULLISH":
                score -= 8.0
        else:
            score = 58.0 if regime == "RISK_ON" else 42.0 if regime == "RISK_OFF" else 50.0
            aligned = True

        if corr is not None and not coupled:
            score = 50.0 + (score - 50.0) * 0.35
            notes.append("alt desacoplada: BTC pesa menos")
            if abs(score - 50.0) < 10:
                aligned = True

        if aligned:
            verdict = (btc or {}).get("verdict") or "BTC no contradice este lado."
        else:
            verdict = (
                (btc or {}).get("verdict") or "BTC va en contra."
            ) + " Esta dirección va a contracorriente."

    return {
        "score": round(max(0.0, min(100.0, score)), 1),
        "aligned": bool(aligned),
        "corr": round(corr, 3) if corr is not None else None,
        "coupled": bool(coupled),
        "notes": notes[:4],
        "verdict": verdict,
        "regime": regime,
        "impulse": impulse,
        "trend": trend,
        "change_1h": (btc or {}).get("change_1h"),
        "change_4h": (btc or {}).get("change_4h"),
        "change_24h": (btc or {}).get("change_24h"),
    }

WHALE_RADAR_CACHE = {}
WHALE_RADAR_TTL_SEC = 40

def _percentile(vals: list, p: float) -> float:
    if not vals:
        return 0.0
    ordered = sorted(vals)
    idx = int(round((p / 100.0) * (len(ordered) - 1)))
    idx = max(0, min(len(ordered) - 1, idx))
    return ordered[idx]

def empty_whale_radar() -> dict:
    return {
        "bias": "MIXTO",
        "score": 0,
        "print_count": 0,
        "buy_usd": 0.0,
        "sell_usd": 0.0,
        "delta_usd": 0.0,
        "threshold_usd": 0.0,
        "largest": [],
        "bid_wall": None,
        "ask_wall": None,
        "verdict": "Sin huella clara de ballenas en los últimos prints.",
    }

def build_whale_radar(symbol: str, last_price: float, headers: dict) -> dict:
    now = time.time()
    cached = WHALE_RADAR_CACHE.get(symbol)
    if cached and now - cached["ts"] < WHALE_RADAR_TTL_SEC:
        return cached["result"]

    radar = empty_whale_radar()
    try:
        url = f"https://fapi.binance.com/fapi/v1/aggTrades?symbol={symbol}&limit=800"
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=5) as response:
            trades = json.loads(response.read().decode())
        parsed = []
        notionals = []
        if isinstance(trades, list):
            for trade in trades:
                try:
                    px = float(trade.get("p") or 0)
                    qty = float(trade.get("q") or 0)
                except (TypeError, ValueError):
                    continue
                if px <= 0 or qty <= 0:
                    continue
                usd = px * qty
                parsed.append({
                    "usd": usd,
                    "buy": not bool(trade.get("m")),
                    "price": px,
                })
                notionals.append(usd)
        if notionals:
            median = _percentile(notionals, 50)
            p95 = _percentile(notionals, 95)
            threshold = max(p95, median * 12.0, 1500.0)
            whales = [row for row in parsed if row["usd"] >= threshold]
            buy_usd = sum(row["usd"] for row in whales if row["buy"])
            sell_usd = sum(row["usd"] for row in whales if not row["buy"])
            radar["threshold_usd"] = round(threshold, 2)
            radar["buy_usd"] = round(buy_usd, 2)
            radar["sell_usd"] = round(sell_usd, 2)
            radar["delta_usd"] = round(buy_usd - sell_usd, 2)
            radar["print_count"] = len(whales)
            top = sorted(whales, key=lambda row: row["usd"], reverse=True)[:4]
            radar["largest"] = [
                {"side": "BUY" if row["buy"] else "SELL", "usd": round(row["usd"], 2), "price": row["price"]}
                for row in top
            ]
    except Exception as e_tr:
        print(f"Error fetching whale aggTrades for {symbol}: {e_tr}")

    try:
        url = f"https://fapi.binance.com/fapi/v1/depth?symbol={symbol}&limit=100"
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=5) as response:
            book = json.loads(response.read().decode())
        def nearby_walls(levels, is_bid: bool):
            parsed_lv = []
            for level in levels or []:
                try:
                    px = float(level[0])
                    qty = float(level[1])
                except (TypeError, ValueError, IndexError):
                    continue
                if last_price > 0 and abs(px - last_price) / last_price > 0.02:
                    continue
                parsed_lv.append((px, px * qty))
            if not parsed_lv:
                return None
            median_usd = _percentile([usd for _, usd in parsed_lv], 50)
            px, usd = max(parsed_lv, key=lambda row: row[1])
            if usd < max(median_usd * 8.0, 8000.0):
                return None
            return {"price": px, "usd": round(usd, 2), "side": "BID" if is_bid else "ASK"}
        if isinstance(book, dict):
            radar["bid_wall"] = nearby_walls(book.get("bids"), True)
            radar["ask_wall"] = nearby_walls(book.get("asks"), False)
    except Exception as e_dp:
        print(f"Error fetching whale depth for {symbol}: {e_dp}")

    total = radar["buy_usd"] + radar["sell_usd"]
    print_score = int(((radar["buy_usd"] - radar["sell_usd"]) / total) * 55) if total > 0 else 0
    wall_score = 0
    bid_usd = (radar["bid_wall"] or {}).get("usd", 0) if radar["bid_wall"] else 0
    ask_usd = (radar["ask_wall"] or {}).get("usd", 0) if radar["ask_wall"] else 0
    if bid_usd and not ask_usd:
        wall_score = 15
    elif ask_usd and not bid_usd:
        wall_score = -15
    elif bid_usd and ask_usd:
        if bid_usd > ask_usd * 1.4:
            wall_score = 10
        elif ask_usd > bid_usd * 1.4:
            wall_score = -10
    score = max(-100, min(100, print_score + wall_score))
    radar["score"] = score
    if score >= 28:
        radar["bias"] = "COMPRAN"
        radar["verdict"] = "Ballenas comprando a mercado (prints grandes). Posible acumulación."
    elif score <= -28:
        radar["bias"] = "VENDEN"
        radar["verdict"] = "Ballenas vendiendo a mercado. Posible distribución."
    else:
        radar["bias"] = "MIXTO"
        radar["verdict"] = "Prints grandes mezclados. No hay sesgo claro de ballena."
    if radar["bid_wall"]:
        radar["verdict"] += f" Muro de compra cerca en {radar['bid_wall']['price']}."
    if radar["ask_wall"]:
        radar["verdict"] += f" Muro de venta cerca en {radar['ask_wall']['price']}."

    WHALE_RADAR_CACHE[symbol] = {"ts": now, "result": radar}
    return radar

def cluster_force_orders(fo_json: list, last_price: float, atr: float = 0.0) -> list:
    if not fo_json or last_price <= 0:
        return []
    bucket = max((atr if atr > 0 else last_price * 0.01) * 0.3, last_price * 0.002)
    acc = {}
    for item in fo_json:
        try:
            price = float(item.get("averagePrice") or item.get("price") or 0)
            qty = float(item.get("executedQty") or item.get("origQty") or 0)
        except (TypeError, ValueError):
            continue
        if price <= 0 or qty <= 0:
            continue
        key = int(round(price / bucket))
        side = (item.get("side") or "").upper()
        slot = acc.setdefault(key, {
            "weighted": 0.0,
            "notional": 0.0,
            "count": 0,
            "buy": 0,
            "sell": 0,
        })
        notional = price * qty
        slot["weighted"] += price * notional
        slot["notional"] += notional
        slot["count"] += 1
        if side == "BUY":
            slot["buy"] += 1
        else:
            slot["sell"] += 1
    clusters = []
    for slot in acc.values():
        if slot["notional"] <= 0:
            continue
        avg = slot["weighted"] / slot["notional"]
        kind = "SHORT_LIQ" if slot["buy"] >= slot["sell"] else "LONG_LIQ"
        pct = ((avg - last_price) / last_price) * 100
        risk = "CRITICAL" if slot["count"] >= 8 else "HIGH" if slot["count"] >= 4 else "MEDIUM"
        clusters.append({
            "price": avg,
            "notional": round(slot["notional"], 2),
            "count": slot["count"],
            "kind": kind,
            "pct_change": round(pct, 2),
            "risk": risk,
            "leverage": f"{slot['count']}x",
        })
    clusters.sort(key=lambda c: c["notional"], reverse=True)
    return clusters[:8]


FORCE_ORDERS_BY_SYMBOL = {}
FORCE_ORDERS_LOCK = threading.Lock()
FORCE_ORDERS_LIMIT = 150
FORCE_ORDERS_MAX_AGE_MS = 8 * 60 * 60 * 1000
_force_order_thread_started = False


def _record_force_order(symbol: str, price: float, qty: float, side: str, ts_ms: int):
    if not symbol or price <= 0 or qty <= 0:
        return
    now_ms = int(time.time() * 1000)
    cutoff = now_ms - FORCE_ORDERS_MAX_AGE_MS
    item = {
        "averagePrice": str(price),
        "price": str(price),
        "executedQty": str(qty),
        "origQty": str(qty),
        "side": side,
        "time": ts_ms or now_ms,
    }
    with FORCE_ORDERS_LOCK:
        rows = FORCE_ORDERS_BY_SYMBOL.setdefault(symbol.upper(), [])
        rows.append(item)
        FORCE_ORDERS_BY_SYMBOL[symbol.upper()] = [
            r for r in rows if int(r.get("time") or 0) >= cutoff
        ][-FORCE_ORDERS_LIMIT:]


def snapshot_force_orders(symbol: str) -> list:
    with FORCE_ORDERS_LOCK:
        return list(FORCE_ORDERS_BY_SYMBOL.get(symbol.upper(), []))


def _ingest_force_order_payload(payload):
    events = payload if isinstance(payload, list) else [payload]
    for ev in events:
        order = ev.get("o") if isinstance(ev, dict) else None
        if not isinstance(order, dict):
            continue
        try:
            price = float(order.get("ap") or order.get("p") or 0)
            qty = float(order.get("z") or order.get("q") or 0)
            side = (order.get("S") or "").upper()
            ts_ms = int(order.get("T") or ev.get("E") or time.time() * 1000)
            _record_force_order(order.get("s") or "", price, qty, side, ts_ms)
        except (TypeError, ValueError):
            continue


def _ws_recv_frame(reader) -> tuple:
    header = reader.read(2)
    opcode = header[0] & 0x0F
    masked = header[1] & 0x80
    length = header[1] & 0x7F
    if length == 126:
        length = struct.unpack("!H", reader.read(2))[0]
    elif length == 127:
        length = struct.unpack("!Q", reader.read(8))[0]
    mask = reader.read(4) if masked else b""
    data = reader.read(length)
    if mask:
        data = bytes(b ^ mask[i % 4] for i, b in enumerate(data))
    return opcode, data


class _SockReader:
    def __init__(self, sock, leftover=b""):
        self.sock = sock
        self.buf = leftover

    def read(self, n: int) -> bytes:
        while len(self.buf) < n:
            chunk = self.sock.recv(max(4096, n - len(self.buf)))
            if not chunk:
                raise ConnectionError("forceOrder ws closed")
            self.buf += chunk
        out, self.buf = self.buf[:n], self.buf[n:]
        return out


def _ws_send_frame(sock, opcode: int, payload: bytes):
    mask = os.urandom(4)
    header = bytearray()
    header.append(0x80 | opcode)
    length = len(payload)
    if length < 126:
        header.append(0x80 | length)
    elif length < 65536:
        header.append(0x80 | 126)
        header.extend(struct.pack("!H", length))
    else:
        header.append(0x80 | 127)
        header.extend(struct.pack("!Q", length))
    header.extend(mask)
    masked = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
    sock.sendall(header + masked)


def _force_order_ws_run():
    host = "fstream.binance.com"
    path = "/ws/!forceOrder@arr"
    key = base64.b64encode(os.urandom(16)).decode()
    ctx = ssl.create_default_context()
    raw = socket.create_connection((host, 443), timeout=20)
    sock = ctx.wrap_socket(raw, server_hostname=host)
    sock.settimeout(90)
    handshake = (
        f"GET {path} HTTP/1.1\r\n"
        f"Host: {host}\r\n"
        "Upgrade: websocket\r\n"
        "Connection: Upgrade\r\n"
        f"Sec-WebSocket-Key: {key}\r\n"
        "Sec-WebSocket-Version: 13\r\n"
        "\r\n"
    )
    sock.sendall(handshake.encode())
    buf = b""
    while b"\r\n\r\n" not in buf:
        chunk = sock.recv(4096)
        if not chunk:
            raise ConnectionError("forceOrder handshake closed")
        buf += chunk
    if b"101" not in buf.split(b"\r\n", 1)[0]:
        raise ConnectionError("forceOrder handshake rejected")
    print("[LIQ] Binance forceOrder stream connected")
    leftover = buf.split(b"\r\n\r\n", 1)[1]
    reader = _SockReader(sock, leftover)
    try:
        while True:
            opcode, data = _ws_recv_frame(reader)
            if opcode == 8:
                break
            if opcode == 9:
                _ws_send_frame(sock, 10, data)
                continue
            if opcode != 1:
                continue
            try:
                payload = json.loads(data.decode())
            except Exception:
                continue
            _ingest_force_order_payload(payload)
    finally:
        try:
            sock.close()
        except Exception:
            pass


def _force_order_loop():
    while True:
        try:
            _force_order_ws_run()
        except Exception as e:
            print(f"[LIQ] forceOrder stream error: {e}")
        time.sleep(5)


def ensure_force_order_listener():
    global _force_order_thread_started
    if _force_order_thread_started:
        return
    _force_order_thread_started = True
    threading.Thread(target=_force_order_loop, name="binance-force-orders", daemon=True).start()

def detect_recent_fvg(kline_json: list) -> dict:
    if len(kline_json) < 3:
        return {"bullish_fvg": False, "bearish_fvg": False, "gaps": []}
    
    gaps = []
    bullish_fvg_active = False
    bearish_fvg_active = False
    
    end_idx = len(kline_json)
    # Check the last 10 candles
    start_idx = max(2, end_idx - 10)
    
    for i in range(start_idx, end_idx):
        candle_prev2 = kline_json[i-2]
        candle_curr = kline_json[i]
        
        # High is index 2, Low is index 3 in Binance Kline array
        high_prev2 = float(candle_prev2[2])
        low_prev2 = float(candle_prev2[3])
        
        high_curr = float(candle_curr[2])
        low_curr = float(candle_curr[3])
        
        # Bullish FVG (Low_current > High_prev2)
        if low_curr > high_prev2:
            gap_size = low_curr - high_prev2
            gaps.append({
                "type": "BULLISH",
                "size": gap_size,
                "bottom": high_prev2,
                "top": low_curr,
                "index_ago": end_idx - 1 - i
            })
            if (end_idx - 1 - i) <= 3:  # within last 3 hours
                bullish_fvg_active = True
                
        # Bearish FVG (High_current < Low_prev2)
        elif high_curr < low_prev2:
            gap_size = low_prev2 - high_curr
            gaps.append({
                "type": "BEARISH",
                "size": gap_size,
                "bottom": high_curr,
                "top": low_prev2,
                "index_ago": end_idx - 1 - i
            })
            if (end_idx - 1 - i) <= 3:  # within last 3 hours
                bearish_fvg_active = True
                
    return {
        "bullish_fvg": bullish_fvg_active,
        "bearish_fvg": bearish_fvg_active,
        "gaps": gaps
    }

CRYPTO_MAJORS_CATALOG = [
    {"coin": "BTC", "name": "Bitcoin", "category": "CRYPTO_MAJOR", "tier": "TOP_3", "sector": "Reserva Macro · Líder", "suggested_lev": "5x - 10x"},
    {"coin": "ETH", "name": "Ethereum", "category": "CRYPTO_MAJOR", "tier": "TOP_3", "sector": "L1 · DeFi & Institucional", "suggested_lev": "5x - 10x"},
    {"coin": "SOL", "name": "Solana", "category": "CRYPTO_MAJOR", "tier": "TOP_3", "sector": "L1 Alta Velocidad", "suggested_lev": "5x - 10x"},
    {"coin": "BNB", "name": "BNB", "category": "CRYPTO_MAJOR", "tier": "BLUE_CHIP", "sector": "Exchange & Ecosistema", "suggested_lev": "5x - 8x"},
    {"coin": "XRP", "name": "XRP", "category": "CRYPTO_MAJOR", "tier": "BLUE_CHIP", "sector": "Pagos & Liquidez Global", "suggested_lev": "5x - 8x"},
    {"coin": "SUI", "name": "Sui", "category": "CRYPTO_MAJOR", "tier": "BLUE_CHIP", "sector": "L1 Move · Alta Beta", "suggested_lev": "5x - 8x"},
    {"coin": "LINK", "name": "Chainlink", "category": "CRYPTO_MAJOR", "tier": "BLUE_CHIP", "sector": "Oráculos & Infraestructura RWA", "suggested_lev": "5x - 8x"},
    {"coin": "AVAX", "name": "Avalanche", "category": "CRYPTO_MAJOR", "tier": "BLUE_CHIP", "sector": "Subnets & RWA", "suggested_lev": "5x - 8x"},
    {"coin": "TAO", "name": "Bittensor", "category": "CRYPTO_MAJOR", "tier": "BLUE_CHIP", "sector": "Líder Inteligencia Artificial", "suggested_lev": "3x - 6x"},
    {"coin": "AAVE", "name": "Aave", "category": "CRYPTO_MAJOR", "tier": "BLUE_CHIP", "sector": "Líder DeFi Institucional", "suggested_lev": "5x - 8x"},
    {"coin": "DOGE", "name": "Dogecoin", "category": "CRYPTO_MAJOR", "tier": "BLUE_CHIP", "sector": "Liquidez Retail & Momentum", "suggested_lev": "5x - 8x"},
    {"coin": "PAXG", "name": "PAX Gold (Oro)", "category": "CRYPTO_MAJOR", "tier": "BLUE_CHIP", "sector": "Oro Tokenizado 1:1 · Refugio", "suggested_lev": "5x - 10x"},
]

TOKENIZED_STOCKS_CATALOG = {
    "NVDA": {"coin": "NVDA", "token_ticker": "NVDAx", "yahoo": "NVDA", "name": "NVIDIA Tokenizada", "category": "TOKENIZED_STOCK", "tier": "MAG_7", "sector": "IA & Semiconductores", "suggested_lev": "3x - 5x"},
    "TSLA": {"coin": "TSLA", "token_ticker": "TSLAx", "yahoo": "TSLA", "name": "Tesla Tokenizada", "category": "TOKENIZED_STOCK", "tier": "MAG_7", "sector": "EV, Robótica & Alta Beta", "suggested_lev": "3x - 5x"},
    "MSTR": {"coin": "MSTR", "token_ticker": "MSTRx", "yahoo": "MSTR", "name": "Strategy (MicroStrategy)", "category": "TOKENIZED_STOCK", "tier": "CRYPTO_EQUITY", "sector": "Tesorería BTC Apalancada", "suggested_lev": "2x - 4x"},
    "COIN": {"coin": "COIN", "token_ticker": "COINx", "yahoo": "COIN", "name": "Coinbase Tokenizada", "category": "TOKENIZED_STOCK", "tier": "CRYPTO_EQUITY", "sector": "Exchange Cripto EE.UU.", "suggested_lev": "2x - 4x"},
    "AAPL": {"coin": "AAPL", "token_ticker": "AAPLx", "yahoo": "AAPL", "name": "Apple Tokenizada", "category": "TOKENIZED_STOCK", "tier": "MAG_7", "sector": "Big Tech & Consumo", "suggested_lev": "3x - 5x"},
    "MSFT": {"coin": "MSFT", "token_ticker": "MSFTx", "yahoo": "MSFT", "name": "Microsoft Tokenizada", "category": "TOKENIZED_STOCK", "tier": "MAG_7", "sector": "Cloud Azure & IA", "suggested_lev": "3x - 5x"},
    "META": {"coin": "META", "token_ticker": "METAx", "yahoo": "META", "name": "Meta Platforms Tokenizada", "category": "TOKENIZED_STOCK", "tier": "MAG_7", "sector": "IA Abierta & Redes", "suggested_lev": "3x - 5x"},
    "AMZN": {"coin": "AMZN", "token_ticker": "AMZNx", "yahoo": "AMZN", "name": "Amazon Tokenizada", "category": "TOKENIZED_STOCK", "tier": "MAG_7", "sector": "AWS Cloud & E-Commerce", "suggested_lev": "3x - 5x"},
    "GOOGL": {"coin": "GOOGL", "token_ticker": "GOOGLx", "yahoo": "GOOGL", "name": "Alphabet (Google)", "category": "TOKENIZED_STOCK", "tier": "MAG_7", "sector": "Gemini IA, Search & Cloud", "suggested_lev": "3x - 5x"},
    "AMD": {"coin": "AMD", "token_ticker": "AMDx", "yahoo": "AMD", "name": "AMD Tokenizada", "category": "TOKENIZED_STOCK", "tier": "TECH_AI", "sector": "Chips IA & Data Centers", "suggested_lev": "3x - 5x"},
    "PLTR": {"coin": "PLTR", "token_ticker": "PLTRx", "yahoo": "PLTR", "name": "Palantir Tokenizada", "category": "TOKENIZED_STOCK", "tier": "TECH_AI", "sector": "Software IA & Defensa", "suggested_lev": "3x - 5x"},
    "SPY": {"coin": "SPY", "token_ticker": "SPYx", "yahoo": "SPY", "name": "S&P 500 ETF Tokenizado", "category": "TOKENIZED_STOCK", "tier": "INDEX_ETF", "sector": "Índice Macro EE.UU.", "suggested_lev": "5x - 10x"},
    "QQQ": {"coin": "QQQ", "token_ticker": "QQQx", "yahoo": "QQQ", "name": "Nasdaq 100 ETF Tokenizado", "category": "TOKENIZED_STOCK", "tier": "INDEX_ETF", "sector": "Índice Tech Wall Street", "suggested_lev": "5x - 10x"},
    "NFLX": {"coin": "NFLX", "token_ticker": "NFLXx", "yahoo": "NFLX", "name": "Netflix Tokenizada", "category": "TOKENIZED_STOCK", "tier": "TECH_AI", "sector": "Streaming & Media", "suggested_lev": "3x - 5x"},
    "MARA": {"coin": "MARA", "token_ticker": "MARAx", "yahoo": "MARA", "name": "MARA Holdings", "category": "TOKENIZED_STOCK", "tier": "CRYPTO_EQUITY", "sector": "Minería Bitcoin", "suggested_lev": "2x - 4x"},
    "HOOD": {"coin": "HOOD", "token_ticker": "HOODx", "yahoo": "HOOD", "name": "Robinhood Tokenizada", "category": "TOKENIZED_STOCK", "tier": "CRYPTO_EQUITY", "sector": "Broker Retail & Cripto", "suggested_lev": "3x - 5x"},
}


def _resolve_tokenized_stock(coin_clean: str) -> Optional[dict]:
    if not coin_clean:
        return None
    c = coin_clean.upper()
    if c == "GOOG":
        c = "GOOGL"
    if c in TOKENIZED_STOCKS_CATALOG:
        return TOKENIZED_STOCKS_CATALOG[c]
    if c.endswith("X") and len(c) > 2 and c[:-1] in TOKENIZED_STOCKS_CATALOG:
        return TOKENIZED_STOCKS_CATALOG[c[:-1]]
    return None


def _aggregate_klines(klines: list, group_size: int = 4) -> list:
    if not klines:
        return []
    out = []
    n = len(klines)
    rem = n % group_size
    idx = rem if rem > 0 else 0
    while idx + group_size <= n:
        chunk = klines[idx:idx + group_size]
        idx += group_size
        open_t = chunk[0][0]
        close_t = chunk[-1][6]
        o = float(chunk[0][1])
        h = max(float(x[2]) for x in chunk)
        l = min(float(x[3]) for x in chunk)
        c = float(chunk[-1][4])
        v = sum(float(x[5]) for x in chunk)
        qv = sum(float(x[7]) for x in chunk)
        tb_b = sum(float(x[9]) for x in chunk)
        tb_q = sum(float(x[10]) for x in chunk)
        out.append([open_t, str(o), str(h), str(l), str(c), str(v), close_t, str(qv), len(chunk), str(tb_b), str(tb_q), "0"])
    return out


def _fetch_yahoo_chart_raw(yahoo_symbol: str, interval: str, range_str: str, headers: dict) -> Optional[dict]:
    global YAHOO_CHART_CACHE
    cache_key = (yahoo_symbol, interval, range_str)
    now_ts = time.time()
    cached = YAHOO_CHART_CACHE.get(cache_key)
    if cached and (now_ts - cached["ts"]) < 180:
        return cached["data"]

    url = (
        f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(yahoo_symbol)}"
        f"?interval={interval}&range={range_str}&includePrePost=false"
    )
    try:
        data = _http_json(url, headers, 8)
        res_list = ((data or {}).get("chart") or {}).get("result")
        if isinstance(res_list, list) and res_list:
            YAHOO_CHART_CACHE[cache_key] = {"ts": now_ts, "data": res_list[0]}
            return res_list[0]
    except Exception as e:
        print(f"Yahoo chart fetch error ({yahoo_symbol} {interval}): {e}")
    if cached:
        return cached["data"]
    return None


def _yahoo_result_to_klines(chart_res: dict, interval_sec: int = 3600) -> list:
    if not chart_res:
        return []
    timestamps = chart_res.get("timestamp") or []
    quotes = ((chart_res.get("indicators") or {}).get("quote") or [{}])[0]
    opens = quotes.get("open") or []
    highs = quotes.get("high") or []
    lows = quotes.get("low") or []
    closes = quotes.get("close") or []
    volumes = quotes.get("volume") or []
    klines = []
    for i, ts in enumerate(timestamps):
        if i >= len(closes) or closes[i] is None:
            continue
        c = float(closes[i])
        if c <= 0:
            continue
        o = float(opens[i]) if (i < len(opens) and opens[i] is not None) else c
        h = float(highs[i]) if (i < len(highs) and highs[i] is not None) else max(o, c)
        l = float(lows[i]) if (i < len(lows) and lows[i] is not None) else min(o, c)
        v = float(volumes[i]) if (i < len(volumes) and volumes[i] is not None) else 0.0
        qv = v * c
        # Estimate buy vs sell volume from candle close position within range
        rng = h - l
        if rng > 0:
            buy_ratio = max(0.18, min(0.82, (c - l) / rng))
        else:
            buy_ratio = 0.58 if c >= o else 0.42
        tb_b = v * buy_ratio
        tb_q = qv * buy_ratio
        open_ms = int(ts) * 1000
        close_ms = open_ms + (interval_sec * 1000) - 1
        klines.append([
            open_ms,
            str(round(o, 6)),
            str(round(h, 6)),
            str(round(l, 6)),
            str(round(c, 6)),
            str(round(v, 2)),
            close_ms,
            str(round(qv, 2)),
            100,
            str(round(tb_b, 2)),
            str(round(tb_q, 2)),
            "0",
        ])
    return klines


def _fetch_cnbc_quotes_batch(symbols: list, headers: dict) -> dict:
    if not symbols:
        return {}
    joined = "|".join(symbols)
    url = (
        f"https://quote.cnbc.com/quote-html-webservice/restQuote/symbolType/symbol"
        f"?symbols={urllib.parse.quote(joined)}&requestMethod=itv&noform=1&partnerId=2&fund=1&exthrs=1&output=json"
    )
    out = {}
    try:
        data = _http_json(url, headers, 7)
        q_list = ((data or {}).get("FormattedQuoteResult") or {}).get("FormattedQuote") or []
        if isinstance(q_list, dict):
            q_list = [q_list]
        for q in q_list:
            sym = str(q.get("symbol") or "").upper()
            if not sym:
                continue
            def _num(v):
                if v is None:
                    return 0.0
                s = re.sub(r"[^0-9.\-]", "", str(v))
                try:
                    return float(s) if s else 0.0
                except ValueError:
                    return 0.0
            last = _num(q.get("last"))
            if last <= 0:
                continue
            prev = _num(q.get("previous_day_closing")) or last
            high = _num(q.get("high")) or max(last, prev)
            low = _num(q.get("low")) or min(last, prev)
            vol = _num(q.get("volume"))
            chg_pct = _num(q.get("change_pct"))
            if chg_pct == 0.0 and prev > 0:
                chg_pct = ((last - prev) / prev) * 100.0
            out[sym] = {
                "last_price": round(last, 4),
                "prev_close": round(prev, 4),
                "price_change_percent": round(chg_pct, 2),
                "high": round(max(high, last), 4),
                "low": round(min(low, last) if low > 0 else last * 0.985, 4),
                "volume": round(vol, 2),
                "quote_volume": round(vol * last, 2),
                "market_state": "REGULAR" if str(q.get("curmktstatus") or "").upper() == "REG_MKT" else "POST",
            }
    except Exception as e:
        print(f"CNBC batch quote fallback error: {e}")
    return out


def _synthesize_klines_from_quote(md: dict, count: int = 60) -> list:
    last = float(md.get("last_price") or 100.0)
    prev = float(md.get("prev_close") or last * 0.99)
    high = float(md.get("high") or max(last, prev) * 1.008)
    low = float(md.get("low") or min(last, prev) * 0.992)
    vol = max(1000.0, float(md.get("volume") or 100000.0) / 14.0)
    rng = max(high - low, last * 0.012)
    now_ms = int(time.time() * 1000)
    klines = []
    import math
    for i in range(count):
        frac = i / float(max(1, count - 1))
        # Smooth path from prev_close toward last_price with realistic intraday wave
        base = prev + (last - prev) * frac
        wave = math.sin(i * 0.45) * (rng * 0.18) * (1.0 - 0.5 * frac)
        c = last if i == count - 1 else round(base + wave, 4)
        o = prev if i == 0 else float(klines[-1][4])
        bar_h = round(max(o, c) + rng * 0.06, 4)
        bar_l = round(min(o, c) - rng * 0.06, 4)
        qv = vol * c
        buy_ratio = 0.62 if c >= o else 0.38
        t_open = now_ms - (count - i) * 3600_000
        klines.append([
            t_open,
            str(o),
            str(bar_h),
            str(bar_l),
            str(c),
            str(round(vol, 2)),
            t_open + 3599_999,
            str(round(qv, 2)),
            100,
            str(round(vol * buy_ratio, 2)),
            str(round(qv * buy_ratio, 2)),
            "0",
        ])
    return klines


def _fetch_yahoo_market_and_klines(yahoo_symbol: str, headers: dict, fast_mode: bool = False, cnbc_quote: Optional[dict] = None) -> Optional[dict]:
    range_1h = "1mo" if fast_mode else "2mo"
    res_1h = _fetch_yahoo_chart_raw(yahoo_symbol, "1h", range_1h, headers)
    klines_1h = _yahoo_result_to_klines(res_1h, 3600) if res_1h else []

    if not klines_1h:
        if not cnbc_quote:
            batch = _fetch_cnbc_quotes_batch([yahoo_symbol], headers)
            cnbc_quote = batch.get(yahoo_symbol.upper())
        if cnbc_quote:
            synth_1h = _synthesize_klines_from_quote(cnbc_quote, 64)
            return {
                "market_data": cnbc_quote,
                "klines_1h": synth_1h,
                "klines_15m": synth_1h[-40:],
                "klines_4h": _aggregate_klines(synth_1h, 4),
            }
        return None

    klines_15m = []
    if not fast_mode:
        res_15m = _fetch_yahoo_chart_raw(yahoo_symbol, "15m", "5d", headers)
        klines_15m = _yahoo_result_to_klines(res_15m, 900) if res_15m else []
    if not klines_15m:
        klines_15m = klines_1h[-55:]

    meta = res_1h.get("meta") or {}
    last_price = float(meta.get("regularMarketPrice") or klines_1h[-1][4] or 0.0)
    market_state = str(meta.get("marketState") or "REGULAR").upper()
    day_high = float(meta.get("regularMarketDayHigh") or 0.0)
    day_low = float(meta.get("regularMarketDayLow") or 0.0)
    day_vol = float(meta.get("regularMarketVolume") or 0.0)

    # Derive previous trading day's close directly from 1h candles to avoid extra HTTP requests
    prev_close = 0.0
    last_day = datetime.utcfromtimestamp(int(klines_1h[-1][0]) / 1000).date()
    for k in reversed(klines_1h[:-1]):
        k_day = datetime.utcfromtimestamp(int(k[0]) / 1000).date()
        if k_day < last_day:
            prev_close = float(k[4])
            break
    if prev_close <= 0:
        prev_close = float(meta.get("previousClose") or meta.get("chartPreviousClose") or 0.0)
    if prev_close <= 0 and len(klines_1h) >= 8:
        prev_close = float(klines_1h[-8][4])

    chg_pct = ((last_price - prev_close) / prev_close) * 100.0 if prev_close > 0 else 0.0
    recent_1h = klines_1h[-7:] if len(klines_1h) >= 7 else klines_1h
    if day_high <= 0:
        day_high = max(float(x[2]) for x in recent_1h)
    if day_low <= 0:
        day_low = min(float(x[3]) for x in recent_1h)
    if day_vol <= 0:
        day_vol = sum(float(x[5]) for x in recent_1h)

    klines_4h = _aggregate_klines(klines_1h, 4)

    return {
        "market_data": {
            "last_price": round(last_price, 4),
            "price_change_percent": round(chg_pct, 2),
            "volume": round(day_vol, 2),
            "quote_volume": round(day_vol * last_price, 2),
            "high": round(day_high, 4),
            "low": round(day_low, 4),
            "market_state": market_state,
        },
        "klines_1h": klines_1h[-250:],
        "klines_15m": klines_15m[-60:],
        "klines_4h": klines_4h[-60:],
    }


def compute_viability(
    coin: str, 
    direction: Optional[str] = None, 
    db: Session = None,
    weights: Optional[dict] = None,
    market: Optional[str] = "AUTO"
):
    # Dynamic database session management if not provided (important for thread safety)
    db_created = False
    if db is None:
        db = SessionLocal()
        db_created = True
        
    # Default viability weights (sum = 1.00):
    # technical 0.18 + history 0.15 + futures 0.13 + btc 0.13 + volume 0.11 + sentiment 0.10 + momentum 0.10 + alignment 0.10 = 1.00
    # Shared definition: long_rules.DEFAULT_VIABILITY_WEIGHTS
    weights = merge_weights(weights)
        
    try:
        coin_clean = re.sub(r"[^\w]", "", coin).upper()
        # Strip common quote suffixes if present
        if coin_clean.endswith("USDT"):
            coin_clean = coin_clean[:-4]
        elif coin_clean.endswith("BUSD"):
            coin_clean = coin_clean[:-4]
        elif coin_clean.endswith("BTC") and len(coin_clean) > 3:
            coin_clean = coin_clean[:-3]
            
        if not coin_clean:
            raise HTTPException(status_code=400, detail="Símbolo de moneda no válido")

        stock_meta = _resolve_tokenized_stock(coin_clean)
        if stock_meta:
            coin_clean = stock_meta["coin"]

        # Check memory cache (valid for 5 minutes)
        from datetime import datetime as dt_now, timedelta
        direction_upper = direction.upper() if direction else "NEUTRAL"
        market_upper = market.upper() if market else "AUTO"
        cache_key = (coin_clean, direction_upper, market_upper)
        global VIABILITY_CACHE
        if cache_key in VIABILITY_CACHE:
            cache_entry = VIABILITY_CACHE[cache_key]
            if dt_now.now() - cache_entry["timestamp"] < timedelta(minutes=5):
                cached_res = cache_entry["result"].copy()
                bd = cached_res["breakdown"]
                # Same shared weights and verdict rules as the fresh computation
                # (long_rules.DEFAULT_VIABILITY_WEIGHTS), including alignment.
                final_score = weighted_viability_score(bd, weights)
                cached_res["viability_score"] = final_score
                level = verdict_level_from_score(final_score)
                cached_res["base_verdict_level"] = level
                feats = cached_res.get("long_features") or {}
                adjustments = []
                if direction_upper == "LONG":
                    dist = feats.get("dist_ema50_atr_1h")
                    if dist is not None and dist > LONG_EXTENDED_ATR:
                        level = downgrade_extended_long(level)
                        adjustments.append(
                            f"Veredicto bajado a {level}: precio {dist:.2f} ATR (1H) sobre la EMA50 de 1H (> {LONG_EXTENDED_ATR:.0f} ATR)."
                        )
                verdict, sentiment_summary = verdict_texts(level, final_score)
                gem = cached_res.get("gemini_summary")
                if gem:
                    verdict += f" (Noticias: {gem})"
                if direction_upper == "LONG":
                    cached_res["long_mode"] = "observe_only"
                    cached_res["long_mode_label"] = "SOLO OBSERVAR"
                    cached_res["long_mode_note"] = LONG_OBSERVE_NOTE
                    verdict = f"SOLO OBSERVAR · {verdict}"
                cached_res["verdict_level"] = level
                cached_res["long_adjustments"] = adjustments
                cached_res["verdict"] = verdict
                cached_res["sentiment_summary"] = sentiment_summary
                return cached_res

        # 1. Fetch Google News RSS feed
        news_items = []
        avg_sentiment = 0.0
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
        }
        
        try:
            query = f"{stock_meta['name']} {coin_clean} stock news" if stock_meta else f"{coin_clean} crypto news"
            encoded_query = urllib.parse.quote(query)
            url = f"https://news.google.com/rss/search?q={encoded_query}&hl=en-US&gl=US&ceid=US:en"
            
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=8) as response:
                xml_data = response.read()
                
            root = ET.fromstring(xml_data)
            items = root.findall(".//item")
            
            pos_words = ["bullish", "surge", "rally", "gain", "up", "growth", "rise", "jump", "adopt", "skyrocket", "breakout", "buy", "strong", "support", "positive", "green", "secure", "win", "optimism", "bullishness", "profit", "high", "pump", "success"]
            neg_words = ["bearish", "crash", "drop", "down", "fall", "slip", "lose", "dip", "dump", "decline", "sink", "fear", "negative", "red", "hack", "scam", "risk", "pressure", "warning", "regulatory", "lawsuit", "sec", "ban", "crackdown", "sell", "loss"]
            
            total_score = 0.0
            scored_count = 0
            
            for item in items[:10]: # Limit to top 10 articles
                title = item.find("title").text if item.find("title") is not None else ""
                link = item.find("link").text if item.find("link") is not None else ""
                pub_date_str = item.find("pubDate").text if item.find("pubDate") is not None else ""
                source = item.find("source").text if item.find("source") is not None else ""
                
                # Parse publication date to ISO format
                try:
                    dt = email.utils.parsedate_to_datetime(pub_date_str)
                    iso_date = dt.isoformat()
                except:
                    iso_date = pub_date_str
                    
                title_lower = title.lower()
                pos_count = sum(1 for w in pos_words if w in title_lower)
                neg_count = sum(1 for w in neg_words if w in title_lower)
                
                score = 0.0
                if (pos_count + neg_count) > 0:
                    score = (pos_count - neg_count) / (pos_count + neg_count)
                    
                sentiment = "NEUTRAL"
                if score > 0.05:
                    sentiment = "BULLISH"
                elif score < -0.05:
                    sentiment = "BEARISH"
                    
                total_score += score
                scored_count += 1
                
                news_items.append({
                    "title": title,
                    "link": link,
                    "date": iso_date,
                    "source": source,
                    "sentiment": sentiment,
                    "score": round(score, 2)
                })
                
            avg_sentiment = total_score / scored_count if scored_count > 0 else 0.0
        except Exception as e:
            print(f"Error fetching news for {coin_clean}: {e}")

        # 1b. Refine sentiment using Gemini if API key is present
        gemini_key = os.getenv("GEMINI_API_KEY")
        gemini_summary = ""
        if gemini_key and len(news_items) > 0:
            try:
                headlines_text = "\n".join([f"- {item['title']}" for item in news_items])
                prompt = (
                    f"Analiza el sentimiento del mercado para la criptomoneda {coin_clean} en base a estos titulares:\n"
                    f"{headlines_text}\n\n"
                    f"Responde ÚNICAMENTE con un objeto JSON válido, con exactamente estas dos claves:\n"
                    f'- "sentiment_score": un número flotante entre -1.0 (muy bajista/bearish) y 1.0 (muy alcista/bullish)\n'
                    f'- "sentiment_summary": un resumen muy breve en español (máximo 15 palabras) del sentimiento.\n'
                    f"No incluyas formateo markdown ni bloques como ```json."
                )
                
                url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key={gemini_key}"
                data = json.dumps({
                    "contents": [{
                        "parts": [{
                            "text": prompt
                        }]
                    }]
                }).encode("utf-8")
                
                req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"}, method="POST")
                with urllib.request.urlopen(req, timeout=10) as response:
                    res_body = response.read().decode("utf-8")
                    res_json = json.loads(res_body)
                    text_resp = res_json["candidates"][0]["content"]["parts"][0]["text"].strip()
                    
                    if text_resp.startswith("```"):
                        lines = text_resp.split("\n")
                        if lines[0].startswith("```"):
                            lines = lines[1:]
                        if lines[-1].startswith("```"):
                            lines = lines[:-1]
                        text_resp = "\n".join(lines).strip()
                        
                    parsed_resp = json.loads(text_resp)
                    avg_sentiment = float(parsed_resp.get("sentiment_score", avg_sentiment))
                    gemini_summary = parsed_resp.get("sentiment_summary", "")
            except Exception as ex:
                print(f"Gemini API failed or key invalid: {ex}. Using default keyword analyzer.")

        # 2. Fetch Binance Ticker (with automatic Futures fallback or Yahoo Finance tokenized stock fallback)
        market_data = None
        is_futures_fallback = False
        is_tokenized_stock = False
        yahoo_bundle = None

        if stock_meta:
            yahoo_bundle = _fetch_yahoo_market_and_klines(stock_meta["yahoo"], headers)
            if yahoo_bundle:
                market_data = yahoo_bundle["market_data"]
                is_tokenized_stock = True

        if not market_data and market_upper == "FUTURES":
            is_futures_fallback = True
            try:
                symbol = f"{coin_clean}USDT"
                url = f"https://fapi.binance.com/fapi/v1/ticker/24hr?symbol={symbol}"
                req = urllib.request.Request(url, headers=headers)
                with urllib.request.urlopen(req, timeout=5) as response:
                    res_json = json.loads(response.read().decode())
                market_data = {
                    "last_price": float(res_json.get("lastPrice", 0)),
                    "price_change_percent": float(res_json.get("priceChangePercent", 0)),
                    "volume": float(res_json.get("volume", 0)),
                    "quote_volume": float(res_json.get("quoteVolume", 0)),
                    "high": float(res_json.get("highPrice", 0)),
                    "low": float(res_json.get("lowPrice", 0))
                }
            except Exception as ef:
                print(f"Error fetching Binance Futures Ticker for {coin_clean}: {ef}")
                from fastapi import HTTPException
                raise HTTPException(status_code=400, detail=f"El activo {coin_clean} no cotiza en el mercado de FUTUROS de Binance.")
        elif not market_data:
            # SPOT or AUTO mode
            try:
                symbol = f"{coin_clean}USDT"
                url = f"https://api.binance.com/api/v3/ticker/24hr?symbol={symbol}"
                req = urllib.request.Request(url, headers=headers)
                with urllib.request.urlopen(req, timeout=5) as response:
                    res_json = json.loads(response.read().decode())
                    
                market_data = {
                    "last_price": float(res_json.get("lastPrice", 0)),
                    "price_change_percent": float(res_json.get("priceChangePercent", 0)),
                    "volume": float(res_json.get("volume", 0)),
                    "quote_volume": float(res_json.get("quoteVolume", 0)),
                    "high": float(res_json.get("highPrice", 0)),
                    "low": float(res_json.get("lowPrice", 0))
                }
            except Exception as e:
                print(f"Error fetching Binance Spot Ticker for {coin_clean}: {e}")
                if market_upper == "SPOT":
                    from fastapi import HTTPException
                    raise HTTPException(status_code=400, detail=f"El activo {coin_clean} no cotiza en el mercado SPOT de Binance. Intente cambiar el mercado a FUTUROS.")
                
                # AUTO mode: try futures fallback
                print("Trying Futures fallback...")
                try:
                    symbol = f"{coin_clean}USDT"
                    url = f"https://fapi.binance.com/fapi/v1/ticker/24hr?symbol={symbol}"
                    req = urllib.request.Request(url, headers=headers)
                    with urllib.request.urlopen(req, timeout=5) as response:
                        res_json = json.loads(response.read().decode())
                    market_data = {
                        "last_price": float(res_json.get("lastPrice", 0)),
                        "price_change_percent": float(res_json.get("priceChangePercent", 0)),
                        "volume": float(res_json.get("volume", 0)),
                        "quote_volume": float(res_json.get("quoteVolume", 0)),
                        "high": float(res_json.get("highPrice", 0)),
                        "low": float(res_json.get("lowPrice", 0))
                    }
                    is_futures_fallback = True
                    print(f"Successfully fetched Futures Ticker fallback for {coin_clean}")
                except Exception as ef:
                    print(f"Error fetching Binance Futures Ticker for {coin_clean}: {ef}")
                    # Try Yahoo Finance fallback for any custom stock/ETF ticker
                    yahoo_bundle = _fetch_yahoo_market_and_klines(coin_clean, headers)
                    if yahoo_bundle:
                        market_data = yahoo_bundle["market_data"]
                        is_tokenized_stock = True

        # 2b. Fetch Binance Klines for Technical Indicators & Volume Spikes & Multi-Timeframe Checks
        technical_data = {
            "rsi": 50.0,
            "ema_50": 0.0,
            "ema_200": 0.0,
            "volume_spike": False,
            "current_volume": 0.0,
            "avg_volume_24h": 0.0,
            "trend": "NEUTRAL",
            "tf_15m_rsi": 50.0,
            "tf_15m_trend": "NEUTRAL",
            "tf_4h_rsi": 50.0,
            "tf_4h_trend": "NEUTRAL",
            "bollinger_bands": None,
            "atr": 0.0,
            "atr_1h": 0.0,
            "pdh": None,
            "pdl": None,
            "vwap": None,
            "volume_flow": None,
            "price_stretch": None,
            "ema_structure": None,
            "ema_ribbon": None,
            "sar_confluence": None,
            "sr_levels": _empty_sr_levels("1h"),
        }
        
        btc_trend = "NEUTRAL"
        btc_market = classify_btc_market([])
        btc_closes = []
        
        try:
            symbol = f"{coin_clean}USDT"
            base_kline_url = "https://fapi.binance.com/fapi/v1/klines" if is_futures_fallback else "https://api.binance.com/api/v3/klines"
            
            # Fetch 1h Klines (Main)
            if is_tokenized_stock and yahoo_bundle:
                kline_json = yahoo_bundle["klines_1h"]
            else:
                kline_url = f"{base_kline_url}?symbol={symbol}&interval=1h&limit=250"
                req = urllib.request.Request(kline_url, headers=headers)
                with urllib.request.urlopen(req, timeout=5) as response:
                    kline_json = json.loads(response.read().decode())
            closes = [float(k[4]) for k in kline_json]
            volumes = [float(k[5]) for k in kline_json]
            
            # Detect Fair Value Gaps (FVG)
            fvg_results = detect_recent_fvg(kline_json)
            
            num_candles = len(closes)
            rsi_period = 14
            ema_fast_period = 50
            ema_slow_period = 200
            
            # Adaptive periods logic based on available history
            if num_candles >= 50:
                pass
            elif num_candles >= 20:
                ema_fast_period = 9
                ema_slow_period = 20
            elif num_candles >= 8:
                rsi_period = 6
                ema_fast_period = 5
                ema_slow_period = 9
            else:
                rsi_period = 0
                ema_fast_period = 0
                ema_slow_period = 0
                
            # RSI 1h Calculation
            if rsi_period > 0 and num_candles >= rsi_period + 1:
                technical_data["rsi"] = round(calculate_rsi(closes, rsi_period), 2)
            else:
                technical_data["rsi"] = 50.0
                
            # EMA & Trend 1h Calculation
            if ema_slow_period > 0 and num_candles >= ema_slow_period:
                technical_data["ema_50"] = round(calculate_ema(closes, ema_fast_period), 4)
                technical_data["ema_200"] = round(calculate_ema(closes, ema_slow_period), 4)
                last_price = closes[-1]
                if last_price > technical_data["ema_50"] and last_price > technical_data["ema_200"]:
                    technical_data["trend"] = "BULLISH"
                elif last_price < technical_data["ema_50"] and last_price < technical_data["ema_200"]:
                    technical_data["trend"] = "BEARISH"
                else:
                    technical_data["trend"] = "NEUTRAL"
            elif ema_fast_period > 0 and num_candles >= ema_fast_period:
                technical_data["ema_50"] = round(calculate_ema(closes, ema_fast_period), 4)
                last_price = closes[-1]
                technical_data["trend"] = "BULLISH" if last_price > technical_data["ema_50"] else "BEARISH"
            else:
                technical_data["trend"] = "NEUTRAL"
                
            # Bollinger Bands Calculation (20 period, 2.0 std dev)
            technical_data["bollinger_bands"] = calculate_bollinger_bands(closes, 20, 2.0)
            technical_data["atr_1h"] = round(calculate_atr(kline_json, 14), 8)
            sess = session_structure_from_klines(kline_json)
            technical_data["pdh"] = sess["pdh"]
            technical_data["pdl"] = sess["pdl"]
            technical_data["vwap"] = sess["vwap"]
            technical_data["sr_levels"] = classify_sr_levels(kline_json, closes[-1] if closes else 0.0, "1h")
                
            # Volume Spike 1h Calculation
            if num_candles >= 25:
                current_vol = volumes[-1]
                avg_vol = sum(volumes[-25:-1]) / 24
                technical_data["current_volume"] = round(current_vol, 2)
                technical_data["avg_volume_24h"] = round(avg_vol, 2)
                if current_vol > 2.0 * avg_vol:
                    technical_data["volume_spike"] = True
            elif num_candles > 1:
                current_vol = volumes[-1]
                avg_vol = sum(volumes[:-1]) / (num_candles - 1)
                technical_data["current_volume"] = round(current_vol, 2)
                technical_data["avg_volume_24h"] = round(avg_vol, 2)
                if current_vol > 2.0 * avg_vol:
                    technical_data["volume_spike"] = True
            technical_data["volume_flow"] = taker_flow_from_klines(kline_json, 12, "12h (12×1h)")
                        
            # Fetch 15m Klines (with adaptive settings)
            try:
                if is_tokenized_stock and yahoo_bundle:
                    json_15m = yahoo_bundle["klines_15m"]
                else:
                    url_15m = f"{base_kline_url}?symbol={symbol}&interval=15m&limit=55"
                    req_15m = urllib.request.Request(url_15m, headers=headers)
                    with urllib.request.urlopen(req_15m, timeout=5) as response:
                        json_15m = json.loads(response.read().decode())
                closes_15m = [float(k[4]) for k in json_15m]
                
                num_15m = len(closes_15m)
                rsi_period_15m = 14
                ema_period_15m = 50
                if num_15m >= 50:
                    pass
                elif num_15m >= 20:
                    ema_period_15m = 20
                elif num_15m >= 8:
                    rsi_period_15m = 6
                    ema_period_15m = 9
                else:
                    rsi_period_15m = 0
                    ema_period_15m = 0
                    
                if rsi_period_15m > 0 and num_15m >= rsi_period_15m + 1:
                    technical_data["tf_15m_rsi"] = round(calculate_rsi(closes_15m, rsi_period_15m), 2)
                else:
                    technical_data["tf_15m_rsi"] = 50.0
                    
                if ema_period_15m > 0 and num_15m >= ema_period_15m:
                    ema_val_15m = calculate_ema(closes_15m, ema_period_15m)
                    technical_data["tf_15m_trend"] = "BULLISH" if closes_15m[-1] > ema_val_15m else "BEARISH"
                else:
                    technical_data["tf_15m_trend"] = "NEUTRAL"
                technical_data["atr"] = round(calculate_atr(json_15m, 14), 8)
                technical_data["volume_flow"] = taker_flow_from_klines(json_15m, 12, "3h (12×15m)")
            except Exception as e_15m:
                print(f"Error fetching 15m Klines for {coin_clean}: {e_15m}")
 
            # Fetch 4h Klines (with adaptive settings)
            try:
                if is_tokenized_stock and yahoo_bundle:
                    json_4h = yahoo_bundle["klines_4h"]
                else:
                    url_4h = f"{base_kline_url}?symbol={symbol}&interval=4h&limit=55"
                    req_4h = urllib.request.Request(url_4h, headers=headers)
                    with urllib.request.urlopen(req_4h, timeout=5) as response:
                        json_4h = json.loads(response.read().decode())
                closes_4h = [float(k[4]) for k in json_4h]
                
                num_4h = len(closes_4h)
                rsi_period_4h = 14
                ema_period_4h = 50
                if num_4h >= 50:
                    pass
                elif num_4h >= 20:
                    ema_period_4h = 20
                elif num_4h >= 8:
                    rsi_period_4h = 6
                    ema_period_4h = 9
                else:
                    rsi_period_4h = 0
                    ema_period_4h = 0
                    
                if rsi_period_4h > 0 and num_4h >= rsi_period_4h + 1:
                    technical_data["tf_4h_rsi"] = round(calculate_rsi(closes_4h, rsi_period_4h), 2)
                else:
                    technical_data["tf_4h_rsi"] = 50.0
                    
                if ema_period_4h > 0 and num_4h >= ema_period_4h:
                    ema_val_4h = calculate_ema(closes_4h, ema_period_4h)
                    technical_data["tf_4h_trend"] = "BULLISH" if closes_4h[-1] > ema_val_4h else "BEARISH"
                else:
                    technical_data["tf_4h_trend"] = "NEUTRAL"
            except Exception as e_4h:
                print(f"Error fetching 4h Klines for {coin_clean}: {e_4h}")
                
            try:
                now_btc = time.time()
                cached_btc = BTC_MARKET_CACHE.get("result")
                cached_btc_at = BTC_MARKET_CACHE.get("timestamp")
                if cached_btc and cached_btc_at and now_btc - cached_btc_at < 45:
                    btc_market = cached_btc["market"]
                    btc_closes = cached_btc["closes"]
                else:
                    if coin_clean == "BTC" and "closes" in locals() and closes:
                        btc_closes = list(closes)
                    else:
                        btc_kline_url = "https://fapi.binance.com/fapi/v1/klines" if is_futures_fallback else "https://api.binance.com/api/v3/klines"
                        btc_url = f"{btc_kline_url}?symbol=BTCUSDT&interval=1h&limit=50"
                        req_btc = urllib.request.Request(btc_url, headers=headers)
                        with urllib.request.urlopen(req_btc, timeout=5) as response:
                            btc_json = json.loads(response.read().decode())
                        btc_closes = [float(k[4]) for k in btc_json] if isinstance(btc_json, list) else []
                    btc_market = classify_btc_market(btc_closes)
                    BTC_MARKET_CACHE["timestamp"] = now_btc
                    BTC_MARKET_CACHE["result"] = {"market": btc_market, "closes": btc_closes}
                btc_trend = btc_market.get("trend") or "NEUTRAL"
            except Exception as e_btc:
                print(f"Error checking BTC market tide: {e_btc}")
                    
        except Exception as e:
            print(f"Error fetching Klines for {coin_clean}: {e}")

        # 2c. Fetch Binance Futures Funding, Long/Short Ratio & Open Interest
        futures_data = {
            "funding_rate": 0.0,
            "long_short_ratio": 1.0,
            "sentiment": "NEUTRAL",
            "open_interest_change_1h": 0.0,
            "whale_activity": "NORMAL",
            "taker_buy_sell_ratio": 1.0,
            "top_trader_ls_ratio": 1.0,
            "taker_bias": "NEUTRAL",
            "taker_buy_vol": 0.0,
            "taker_sell_vol": 0.0,
            "premium_pct": 0.0,
            "mark_price": 0.0,
            "index_price": 0.0,
            "liq_clusters": [],
            "recent_short_liquidations": 0,
            "recent_long_liquidations": 0,
            "whale_radar": None
        }
        is_futures_analyzed = False
        
        if market_upper != "SPOT" and not is_tokenized_stock:
            ensure_force_order_listener()
            try:
                symbol = f"{coin_clean}USDT"
                # Funding Rate
                funding_url = f"https://fapi.binance.com/fapi/v1/premiumIndex?symbol={symbol}"
                req_f = urllib.request.Request(funding_url, headers=headers)
                with urllib.request.urlopen(req_f, timeout=5) as response:
                    funding_json = json.loads(response.read().decode())
                    futures_data["funding_rate"] = float(funding_json.get("lastFundingRate", 0.0))
                    mark_px = float(funding_json.get("markPrice") or 0.0)
                    index_px = float(funding_json.get("indexPrice") or 0.0)
                    futures_data["mark_price"] = mark_px
                    futures_data["index_price"] = index_px
                    if index_px > 0:
                        futures_data["premium_pct"] = round(((mark_px - index_px) / index_px) * 100, 4)
                
                # Long/Short Ratio
                ls_url = f"https://fapi.binance.com/futures/data/globalLongShortAccountRatio?symbol={symbol}&period=1h&limit=1"
                req_ls = urllib.request.Request(ls_url, headers=headers)
                with urllib.request.urlopen(req_ls, timeout=5) as response:
                    ls_json = json.loads(response.read().decode())
                    if ls_json:
                        futures_data["long_short_ratio"] = float(ls_json[0].get("longShortRatio", 1.0))
                        
                if futures_data["long_short_ratio"] > 1.2:
                    futures_data["sentiment"] = "BULLISH"
                elif futures_data["long_short_ratio"] < 0.8:
                    futures_data["sentiment"] = "BEARISH"
                    
                # Open Interest 1h check
                try:
                    oi_url = f"https://fapi.binance.com/futures/data/openInterestHist?symbol={symbol}&period=5m&limit=12"
                    req_oi = urllib.request.Request(oi_url, headers=headers)
                    with urllib.request.urlopen(req_oi, timeout=5) as response:
                        oi_json = json.loads(response.read().decode())
                    if oi_json and len(oi_json) >= 2:
                        oi_start = float(oi_json[0].get("sumOpenInterest", 0.0))
                        oi_end = float(oi_json[-1].get("sumOpenInterest", 0.0))
                        if oi_start > 0:
                            futures_data["open_interest_change_1h"] = round(((oi_end - oi_start) / oi_start) * 100, 2)
                            
                        price_change = market_data.get("price_change_percent", 0.0) if market_data else 0.0
                        oi_chg = futures_data["open_interest_change_1h"]
                        if oi_chg > 1.5:
                            futures_data["whale_activity"] = "ACCUMULATION" if price_change >= 0 else "DISTRIBUTION"
                        elif oi_chg < -2.0:
                            futures_data["whale_activity"] = "LIQUIDATION_SQUEEZE"
                except Exception as e_oi:
                    pass

                try:
                    taker_url = f"https://fapi.binance.com/futures/data/takerlongshortRatio?symbol={symbol}&period=15m&limit=1"
                    req_tk = urllib.request.Request(taker_url, headers=headers)
                    with urllib.request.urlopen(req_tk, timeout=5) as response:
                        taker_json = json.loads(response.read().decode())
                    if isinstance(taker_json, list) and taker_json:
                        futures_data["taker_buy_sell_ratio"] = float(taker_json[0].get("buySellRatio", 1.0))
                        futures_data["taker_buy_vol"] = float(taker_json[0].get("buyVol", 0.0))
                        futures_data["taker_sell_vol"] = float(taker_json[0].get("sellVol", 0.0))
                    taker = futures_data["taker_buy_sell_ratio"]
                    if taker > 1.15:
                        futures_data["taker_bias"] = "BUYERS"
                    elif taker < 0.85:
                        futures_data["taker_bias"] = "SELLERS"
                except Exception as e_tk:
                    print(f"Error fetching taker ratio for {coin_clean}: {e_tk}")

                try:
                    top_url = f"https://fapi.binance.com/futures/data/topLongShortPositionRatio?symbol={symbol}&period=1h&limit=1"
                    req_top = urllib.request.Request(top_url, headers=headers)
                    with urllib.request.urlopen(req_top, timeout=5) as response:
                        top_json = json.loads(response.read().decode())
                    if isinstance(top_json, list) and top_json:
                        futures_data["top_trader_ls_ratio"] = float(top_json[0].get("longShortRatio", 1.0))
                except Exception as e_top:
                    print(f"Error fetching top trader L/S for {coin_clean}: {e_top}")

                fo_json = snapshot_force_orders(symbol)
                try:
                    fo_url = f"https://fapi.binance.com/fapi/v1/forceOrders?symbol={symbol}&limit=100"
                    req_fo = urllib.request.Request(fo_url, headers=headers)
                    with urllib.request.urlopen(req_fo, timeout=4) as response:
                        fo_rest = json.loads(response.read().decode())
                    if isinstance(fo_rest, list) and fo_rest:
                        fo_json = fo_rest
                except Exception:
                    pass
                if fo_json:
                    last_px = market_data["last_price"] if market_data else 0.0
                    atr_px = technical_data.get("atr") or technical_data.get("atr_1h") or 0.0
                    futures_data["recent_short_liquidations"] = len([x for x in fo_json if x.get("side") == "BUY"])
                    futures_data["recent_long_liquidations"] = len([x for x in fo_json if x.get("side") == "SELL"])
                    futures_data["liq_clusters"] = cluster_force_orders(fo_json, last_px, atr_px)
                    
                is_futures_analyzed = True
            except Exception as e:
                print(f"Error fetching Futures data for {coin_clean}: {e}")

        if not is_tokenized_stock:
            try:
                last_px = market_data["last_price"] if market_data else 0.0
                radar = build_whale_radar(f"{coin_clean}USDT", last_px, headers)
                futures_data["whale_radar"] = radar
                if futures_data.get("whale_activity") == "NORMAL":
                    if radar.get("bias") == "COMPRAN":
                        futures_data["whale_activity"] = "ACCUMULATION"
                    elif radar.get("bias") == "VENDEN":
                        futures_data["whale_activity"] = "DISTRIBUTION"
            except Exception as e_wh:
                print(f"Error building whale radar for {coin_clean}: {e_wh}")
                futures_data["whale_radar"] = empty_whale_radar()
        else:
            futures_data["whale_radar"] = empty_whale_radar()
            
        # 3. Calculate metrics & viability score
        raw_sentiment_pct = round((avg_sentiment + 1.0) * 50.0, 1) # Maps [-1, +1] to [0, 100]
        direction_upper = direction.upper() if direction else None
        # For SHORT, bearish sentiment is favorable so invert around 100
        sentiment_pct = round(100.0 - raw_sentiment_pct, 1) if direction_upper == "SHORT" else raw_sentiment_pct
        
        price_change_pct = market_data["price_change_percent"] if market_data else 0.0
        last_px = market_data["last_price"] if market_data else 0.0
        technical_data["price_stretch"] = classify_price_stretch(
            last_price=last_px,
            vwap=technical_data.get("vwap"),
            ema50=technical_data.get("ema_50") or None,
            atr=technical_data.get("atr") or technical_data.get("atr_1h") or 0.0,
            rsi=technical_data.get("rsi", 50.0),
            bb=technical_data.get("bollinger_bands"),
            premium_pct=futures_data.get("premium_pct", 0.0) or 0.0,
            funding=futures_data.get("funding_rate", 0.0) or 0.0,
            change_24h=price_change_pct,
        )
        technical_data["ema_structure"] = classify_ema_structure(
            last_price=last_px,
            ema50=technical_data.get("ema_50") or 0.0,
            ema200=technical_data.get("ema_200") or 0.0,
            atr=technical_data.get("atr") or technical_data.get("atr_1h") or 0.0,
            klines=kline_json if "kline_json" in locals() else None,
            closes=closes if "closes" in locals() else None,
            direction=direction,
        )
        technical_data["ema_ribbon"] = classify_ema_ribbon(
            closes=closes if "closes" in locals() else None,
            last_price=last_px,
            atr=technical_data.get("atr") or technical_data.get("atr_1h") or 0.0,
        )
        technical_data["sar_confluence"] = classify_sar_confluence(
            klines_1h=kline_json if "kline_json" in locals() else None,
            klines_15m=json_15m if "json_15m" in locals() else None,
            last_price=last_px,
            atr=technical_data.get("atr") or technical_data.get("atr_1h") or 0.0,
            oi_change_1h=futures_data.get("open_interest_change_1h", 0.0) or 0.0,
            funding_rate=futures_data.get("funding_rate", 0.0) or 0.0,
            volume_flow=technical_data.get("volume_flow"),
        )
        # Invert 24h momentum for SHORT so downward momentum scores high
        effective_change_pct = -price_change_pct if direction_upper == "SHORT" else price_change_pct
        momentum_score = max(0.0, min(100.0, 50.0 + (effective_change_pct * 10.0)))
        if direction_upper == "LONG":
            # LONG: momentum peaks at +3% 24h and decreases above it (no reward for chasing).
            momentum_score = long_momentum_score(price_change_pct)
            
        # Query database for local historical track record (normalize base vs PAIR/USDT;
        # prefer real candle-evaluated outcomes over channel-reported status when available)
        history_score = 50.0
        coin_variants = [coin_clean, f"{coin_clean}/USDT", f"{coin_clean}USDT"]
        real_evals = (
            db.query(SignalEvaluation)
            .join(Signal, Signal.id == SignalEvaluation.signal_id)
            .filter(
                Signal.coin.in_(coin_variants),
                SignalEvaluation.real_outcome.in_(["WIN", "LOSS"]),
            )
            .all()
        )
        if real_evals:
            wins = sum(1 for ev in real_evals if ev.real_outcome == "WIN")
            history_score = (wins / len(real_evals)) * 100.0
        else:
            closed_signals = db.query(Signal).filter(
                Signal.coin.in_(coin_variants),
                Signal.status != "ACTIVE",
                Signal.status != "CANCELLED"
            ).all()
            if closed_signals:
                wins = sum(1 for s in closed_signals if s.status == "CLOSED_PROFIT")
                history_score = (wins / len(closed_signals)) * 100.0
            
        # Alignment score calculation (Direction matching trend/news)
        align_score = 50.0
        direction_upper = direction.upper() if direction else None
        if direction_upper in ["LONG", "SHORT"] and market_data:
            # Check alignment with 24h trend
            if direction_upper == "LONG":
                # LONG: a positive 24h gain is already rewarded by momentum; do not reward it again.
                align_score = long_alignment_base(price_change_pct)
            elif direction_upper == "SHORT":
                if price_change_pct < 0:
                    align_score = 85.0
                elif price_change_pct > 2.0:
                    align_score = 25.0
                else:
                    align_score = 50.0
                    
            # Adjust alignment based on sentiment
            if direction_upper == "LONG" and avg_sentiment > 0.1:
                align_score = min(100.0, align_score + 10.0)
            elif direction_upper == "LONG" and avg_sentiment < -0.1:
                align_score = max(0.0, align_score - 10.0)
            elif direction_upper == "SHORT" and avg_sentiment < -0.1:
                align_score = min(100.0, align_score + 10.0)
            elif direction_upper == "SHORT" and avg_sentiment > 0.1:
                align_score = max(0.0, align_score - 10.0)
                
        # 3b. Technical Indicators Score calculation (0 to 100)
        tech_score = 50.0
        if direction_upper in ["LONG", "SHORT"]:
            if technical_data["trend"] == "BULLISH" and direction_upper == "LONG":
                tech_score = 80.0
            elif technical_data["trend"] == "BEARISH" and direction_upper == "SHORT":
                tech_score = 80.0
            elif technical_data["trend"] == "BULLISH" and direction_upper == "SHORT":
                tech_score = 25.0
            elif technical_data["trend"] == "BEARISH" and direction_upper == "LONG":
                tech_score = 25.0
                
            # RSI overbought/oversold limits check
            rsi = technical_data["rsi"]
            if direction_upper == "LONG" and rsi > 70:
                tech_score = max(10.0, tech_score - 20.0) # Squeeze/correction risk
            elif direction_upper == "SHORT" and rsi < 30:
                tech_score = max(10.0, tech_score - 20.0) # Squeeze/bounce risk
            elif direction_upper == "LONG" and rsi < 40:
                tech_score = min(100.0, tech_score + 10.0) # Bounce room
            elif direction_upper == "SHORT" and rsi > 60:
                tech_score = min(100.0, tech_score + 10.0) # Reject room
                
            # Multi-Timeframe alignments check (15m & 4h)
            if direction_upper == "LONG":
                if technical_data["tf_15m_trend"] == "BULLISH" and technical_data["tf_4h_trend"] == "BULLISH":
                    tech_score = min(100.0, tech_score + 15.0)
                elif technical_data["tf_4h_trend"] == "BEARISH":
                    tech_score = max(10.0, tech_score - 15.0)
            elif direction_upper == "SHORT":
                if technical_data["tf_15m_trend"] == "BEARISH" and technical_data["tf_4h_trend"] == "BEARISH":
                    tech_score = min(100.0, tech_score + 15.0)
                elif technical_data["tf_4h_trend"] == "BULLISH":
                    tech_score = max(10.0, tech_score - 15.0)

            ema_st = technical_data.get("ema_structure") or {}
            ema_setup = ema_st.get("setup")
            ema_stack = ema_st.get("stack")
            if ema_setup == "RETEST" and (
                (direction_upper == "LONG" and ema_stack == "ALCISTA")
                or (direction_upper == "SHORT" and ema_stack == "BAJISTA")
            ):
                tech_score = min(100.0, tech_score + 12.0)
            elif ema_setup == "CHASE":
                tech_score = max(10.0, tech_score - 12.0)
            elif ema_setup == "CHOP":
                tech_score = max(10.0, tech_score - 8.0)
            elif ema_setup == "CONTRA":
                tech_score = max(10.0, tech_score - 14.0)

            ribbon = technical_data.get("ema_ribbon") or {}
            if direction_upper == "LONG":
                if ribbon.get("state") == "IGNICION":
                    tech_score = min(100.0, tech_score + 14.0)
                elif ribbon.get("state") == "COMPRIMIDO" and ribbon.get("bias") in ("WATCH_LONG", "LONG"):
                    tech_score = min(100.0, tech_score + 8.0)
                elif ribbon.get("state") == "COMPRIMIDO" and ribbon.get("price_vs_ribbon") == "BELOW":
                    tech_score = max(10.0, tech_score - 8.0)

            sar_conf = technical_data.get("sar_confluence") or {}
            sar_state = sar_conf.get("state")
            if direction_upper == "LONG":
                if sar_state == "TRIPLE_LONG":
                    tech_score = min(100.0, tech_score + (16.0 if sar_conf.get("fresh_flip") else 12.0))
                elif sar_state == "PARTIAL_LONG":
                    tech_score = min(100.0, tech_score + 6.0)
                elif sar_state == "EXTENDED_LONG":
                    tech_score = max(10.0, tech_score - 10.0)
                elif sar_conf.get("sar_side") == "SHORT":
                    tech_score = max(10.0, tech_score - 8.0)
            elif direction_upper == "SHORT":
                if sar_state == "TRIPLE_SHORT":
                    tech_score = min(100.0, tech_score + (16.0 if sar_conf.get("fresh_flip") else 12.0))
                elif sar_state == "PARTIAL_SHORT":
                    tech_score = min(100.0, tech_score + 6.0)
                elif sar_state == "EXTENDED_SHORT":
                    tech_score = max(10.0, tech_score - 10.0)
                elif sar_conf.get("sar_side") == "LONG":
                    tech_score = max(10.0, tech_score - 8.0)

        # 3c. Volume Spike Score calculation
        vol_score = 50.0
        if direction_upper in ["LONG", "SHORT"]:
            if technical_data["volume_spike"]:
                # If momentum matches direction, volume spike validates the break
                if (direction_upper == "LONG" and price_change_pct > 0.5) or (direction_upper == "SHORT" and price_change_pct < -0.5):
                    vol_score = 85.0
                else:
                    # volume spike on counter trend is risky
                    vol_score = 30.0
            else:
                vol_score = 50.0
            flow = (technical_data.get("volume_flow") or {}).get("flow")
            if flow == "ENTRANDO":
                vol_score = min(100.0, vol_score + (15.0 if direction_upper == "LONG" else -12.0))
            elif flow == "SALIENDO":
                vol_score = min(100.0, vol_score + (15.0 if direction_upper == "SHORT" else -12.0))
            vol_score = max(0.0, min(100.0, vol_score))

        # 3d. Futures Score calculation (Funding & Long/Short & Open Interest Whale activity)
        futures_score = 50.0
        if direction_upper in ["LONG", "SHORT"]:
            ls = futures_data["long_short_ratio"]
            if direction_upper == "LONG" and ls > 1.2:
                futures_score += 15.0
            elif direction_upper == "SHORT" and ls < 0.8:
                futures_score += 15.0
            elif direction_upper == "LONG" and ls < 0.8:
                futures_score -= 15.0
            elif direction_upper == "SHORT" and ls > 1.2:
                futures_score -= 15.0
                
            fr = futures_data["funding_rate"]
            if direction_upper == "LONG" and fr > 0.0008:
                futures_score -= 15.0 # high longs funding cost
            elif direction_upper == "SHORT" and fr < -0.0008:
                futures_score -= 15.0 # high shorts funding cost
                
            # Whale Activity (Open Interest) adjustments
            whale_act = futures_data.get("whale_activity", "NORMAL")
            if whale_act == "ACCUMULATION":
                if direction_upper == "LONG":
                    futures_score += 15.0
                else:
                    futures_score -= 15.0
            elif whale_act == "DISTRIBUTION":
                if direction_upper == "SHORT":
                    futures_score += 15.0
                else:
                    futures_score -= 15.0
            elif whale_act == "LIQUIDATION_SQUEEZE":
                futures_score -= 10.0

            taker = futures_data.get("taker_buy_sell_ratio", 1.0)
            if direction_upper == "LONG":
                if taker > 1.15:
                    futures_score += 10.0
                elif taker < 0.85:
                    futures_score -= 12.0
                if ls > 1.2 and taker < 0.9:
                    futures_score -= 10.0
            elif direction_upper == "SHORT":
                if taker < 0.85:
                    futures_score += 10.0
                elif taker > 1.15:
                    futures_score -= 12.0
                if ls < 0.8 and taker > 1.1:
                    futures_score -= 10.0
                
            futures_score = max(0.0, min(100.0, futures_score))

        btc_tide = score_btc_tide(
            btc_market,
            btc_closes,
            closes if "closes" in locals() else [],
            direction_upper or "",
            coin_clean == "BTC",
        )
        btc_score = float(btc_tide.get("score") or 50.0)
        btc_trend = btc_tide.get("trend") or btc_trend

        # Combine all 8 components (including alignment) with normalized weights summing to 1.0
        eff_w = {
            "sentiment": float(weights.get("sentiment", 0.10)),
            "momentum": float(weights.get("momentum", 0.10)),
            "technical": float(weights.get("technical", 0.18)),
            "volume": float(weights.get("volume", 0.11)),
            "futures": float(weights.get("futures", 0.13)),
            "history": float(weights.get("history", 0.15)),
            "btc": float(weights.get("btc", 0.13)),
            "alignment": float(weights.get("alignment", 0.10)),
        }
        w_total = sum(eff_w.values()) or 1.0
        weighted_score = (
            (sentiment_pct * eff_w["sentiment"]) +
            (momentum_score * eff_w["momentum"]) +
            (tech_score * eff_w["technical"]) +
            (vol_score * eff_w["volume"]) +
            (futures_score * eff_w["futures"]) +
            (history_score * eff_w["history"]) +
            (btc_score * eff_w["btc"]) +
            (align_score * eff_w["alignment"])
        ) / w_total

        # Cap final score between 10.0% and 98.0%
        final_score = round(max(10.0, min(98.0, weighted_score)), 1)
        
        # Verdict text in Spanish
        if final_score >= 80.0:
            verdict = f"EXCELENTE VIABILIDAD ({final_score}%). Indicadores técnicos, tendencia de volumen y sentimiento alcista alineados. Alta probabilidad para abrir posición."
            sentiment_summary = "Altamente Alcista"
        elif final_score >= 60.0:
            verdict = f"VIABLE / FAVORABLE ({final_score}%). Estructura técnica sana y tendencia favorable de mercado. Adecuado con gestión de riesgo normal."
            sentiment_summary = "Favorable"
        elif final_score >= 40.0:
            verdict = f"PRECAUCIÓN / NEUTRAL ({final_score}%). Señales técnicas cruzadas o volatilidad incierta. Reduzca el apalancamiento."
            sentiment_summary = "Neutral"
        else:
            verdict = f"RIESGO ELEVADO / EVITAR ({final_score}%). Contradicciones graves en la estructura de mercado (tendencia contraria o sobrecompra/sobreventa)."
            sentiment_summary = "Bajista / De Riesgo"

        if gemini_summary:
            verdict += f" (Noticias: {gemini_summary})"

        # LONG guards (backtest: long_research.md). Numeric score is kept; only the verdict level changes.
        base_verdict_level = verdict_level_from_score(final_score)
        verdict_level = base_verdict_level
        long_adjustments = []
        dist_ema50_atr_1h = long_ema50_distance_atr(
            last_px,
            technical_data.get("ema_50"),
            technical_data.get("atr_1h"),
        )
        if direction_upper == "LONG":
            if dist_ema50_atr_1h is not None and dist_ema50_atr_1h > LONG_EXTENDED_ATR:
                # A recent EMA retest bonus in the technical score does not cancel this downgrade.
                verdict_level = downgrade_extended_long(base_verdict_level)
                long_adjustments.append(
                    f"Veredicto bajado de {base_verdict_level} a {verdict_level}: precio {dist_ema50_atr_1h:.2f} ATR (1H) "
                    f"sobre la EMA50 de 1H (> {LONG_EXTENDED_ATR:.0f} ATR)."
                )
                if verdict_level != base_verdict_level:
                    verdict, sentiment_summary = verdict_texts(verdict_level, final_score)
                    if gemini_summary:
                        verdict += f" (Noticias: {gemini_summary})"
            verdict = f"SOLO OBSERVAR · {verdict}"

        # Actionable suggestions in Spanish
        suggestions = []
        long_prefix_suggestions = []
        if direction_upper == "LONG":
            long_prefix_suggestions.append(LONG_OBSERVE_NOTE)
            long_prefix_suggestions.extend(long_adjustments)
        if final_score >= 80.0:
            suggestions = [
                "Ejecutar posición con apalancamiento estándar (ej. 10x-20x)",
                "Asegurar compras escalonadas cerca del precio de entrada sugerido",
                "Monitorear los targets 1 y 2 para asegurar ganancias parciales rápidas"
            ]
        elif final_score >= 60.0:
            suggestions = [
                "Configurar orden de entrada y colocar Stop Loss estricto",
                "Mantener leverage moderado (máximo 10x) para mitigar volatilidad",
                "Tomar beneficios parciales ante el primer indicio de resistencia"
            ]
        elif final_score >= 40.0:
            suggestions = [
                "Reducir capital asignado a esta operación a la mitad",
                "Apalancamiento muy bajo (ej. 3x-5x) o buscar entrada en SPOT únicamente",
                "Ajustar Stop Loss inmediatamente después de cruzar a break-even"
            ]
        else:
            suggestions = [
                "Evitar ingresar a esta señal; la tendencia y noticias son desfavorables",
                "Si decide operar, use un tamaño de posición mínimo (menos del 1% del capital)",
                "Establecer un Stop Loss extremadamente ajustado para salida inmediata"
            ]

        # Volume spike warning
        if technical_data["volume_spike"]:
            suggestions.append("ALERTA DE VOLUMEN: Se detecta un incremento drástico en el volumen de operaciones (Spike > 2x). El movimiento tendrá alta aceleración.")

        stretch = technical_data.get("price_stretch") or {}
        if stretch.get("status") == "INFLADO":
            suggestions.append(f"PRECIO INFLADO: {stretch.get('verdict')} " + (" · ".join(stretch.get("notes") or [])))
        elif stretch.get("status") == "DEPRIMIDO":
            suggestions.append(f"PRECIO DEPRIMIDO: {stretch.get('verdict')} " + (" · ".join(stretch.get("notes") or [])))

        ema_st = technical_data.get("ema_structure") or {}
        if ema_st.get("setup") and ema_st.get("setup") != "NONE":
            suggestions.append(f"EMA 50/200: {ema_st.get('verdict')}")

        ribbon = technical_data.get("ema_ribbon") or {}
        if ribbon.get("state") in ("COMPRIMIDO", "IGNICION", "EXPANDIDO"):
            suggestions.append(f"RIBBON 10/20/50/200: {ribbon.get('verdict')}")

        sar_conf = technical_data.get("sar_confluence") or {}
        if sar_conf.get("state") in ("TRIPLE_LONG", "TRIPLE_SHORT", "EXTENDED_LONG", "EXTENDED_SHORT", "PARTIAL_LONG", "PARTIAL_SHORT"):
            suggestions.append(f"SAR + OI + VOLUMEN: {sar_conf.get('verdict')}")

        if btc_tide.get("verdict"):
            if not btc_tide.get("aligned"):
                suggestions.append(f"MAREA BTC: {btc_tide.get('verdict')}")
            elif btc_tide.get("impulse") == "STRONG" or btc_tide.get("regime") in ("RISK_ON", "RISK_OFF"):
                suggestions.append(f"MAREA BTC: {btc_tide.get('verdict')}")

        flow_info = technical_data.get("volume_flow") or {}
        if flow_info.get("flow") == "ENTRANDO":
            suggestions.append(
                f"FLUJO ENTRANDO: takers comprando {flow_info.get('delta_pct', 0):+.1f}% neto en {flow_info.get('window')} "
                f"({flow_info.get('buy_quote', 0):,.0f} vs {flow_info.get('sell_quote', 0):,.0f} USDT)."
            )
        elif flow_info.get("flow") == "SALIENDO":
            suggestions.append(
                f"FLUJO SALIENDO: takers vendiendo {flow_info.get('delta_pct', 0):+.1f}% neto en {flow_info.get('window')} "
                f"({flow_info.get('buy_quote', 0):,.0f} vs {flow_info.get('sell_quote', 0):,.0f} USDT)."
            )

        radar = futures_data.get("whale_radar") or {}
        if radar.get("bias") == "COMPRAN":
            suggestions.append(
                f"BALLENAS COMPRAN: {radar.get('print_count', 0)} prints ≥ {radar.get('threshold_usd', 0):,.0f} USDT "
                f"(delta {radar.get('delta_usd', 0):+,.0f} USDT). {radar.get('verdict', '')}"
            )
        elif radar.get("bias") == "VENDEN":
            suggestions.append(
                f"BALLENAS VENDEN: {radar.get('print_count', 0)} prints ≥ {radar.get('threshold_usd', 0):,.0f} USDT "
                f"(delta {radar.get('delta_usd', 0):+,.0f} USDT). {radar.get('verdict', '')}"
            )
        elif radar.get("bid_wall") or radar.get("ask_wall"):
            suggestions.append(f"MUROS DE BALLENA: {radar.get('verdict', '')}")

        # Extreme volatility warning
        if market_data and abs(market_data["price_change_percent"]) > 8.0:
            suggestions.append(f"ALTA VOLATILIDAD: {coin_clean} se ha movido {price_change_pct}% en 24h. Aumente la distancia del Stop Loss o reduzca la exposición.")

        # Futures fallback warning
        if is_futures_fallback:
            suggestions.append("INFORMACIÓN: Este activo no cotiza en Spot. Los datos técnicos y de precios proceden del mercado de FUTUROS de Binance.")
        elif is_tokenized_stock:
            st_label = f"{stock_meta['name']} ({stock_meta['token_ticker']})" if stock_meta else f"{coin_clean} (RWA)"
            m_state = (market_data or {}).get("market_state", "REGULAR")
            suggestions.append(
                f"ACCIÓN TOKENIZADA (RWA 1:1): Datos en tiempo real del subyacente {st_label} (Estado Wall Street: {m_state}). "
                f"Mayor liquidez y estrechez de spread durante sesión americana (9:30–16:00 ET)."
            )

        # Fair Value Gaps (FVG) warning
        if "fvg_results" in locals() and fvg_results:
            if fvg_results.get("bullish_fvg"):
                suggestions.append("LIQUIDEZ (FVG): Se detectó un Fair Value Gap ALCISTA reciente en H1. El precio podría retroceder para rellenar este vacío de liquidez antes de continuar subiendo.")
            if fvg_results.get("bearish_fvg"):
                suggestions.append("LIQUIDEZ (FVG): Se detectó un Fair Value Gap BAJISTA reciente en H1. El precio podría subir para rellenar este vacío de liquidez antes de continuar cayendo.")

        # Young token warnings
        if "num_candles" in locals():
            if num_candles < 50 and num_candles >= 8:
                suggestions.append(f"INFORMACIÓN: Este token es muy nuevo en Binance (historial de {num_candles} horas). Los indicadores técnicos se adaptaron a períodos más cortos para este análisis.")
            elif num_candles < 8:
                suggestions.append(f"ADVERTENCIA: Historial técnico crítico ({num_candles} horas). Los indicadores (RSI/EMA) están desactivados y la viabilidad técnica podría no ser precisa.")

        # Dynamic pricing helper for crypto decimal precision
        def format_price_precision(val: float, ref_price: float) -> float:
            if ref_price < 0.001:
                return round(val, 8)
            elif ref_price < 0.1:
                return round(val, 6)
            elif ref_price < 10:
                return round(val, 4)
            else:
                return round(val, 2)

        # Placement plan: exhaustion → entry zone → TP/SL from the planned fill, not from spot
        prediction = None
        smart_entry_advisor = None
        if market_data and market_data["last_price"] > 0:
            last_price = market_data["last_price"]
            high = market_data["high"]
            low = market_data["low"]
            rsi = technical_data.get("rsi", 50.0)
            bb = technical_data.get("bollinger_bands")
            if bb:
                bb_lower = bb["lower"]
                bb_upper = bb["upper"]
                bb_middle = bb["middle"]
            else:
                bb_lower = last_price * 0.96
                bb_upper = last_price * 1.04
                bb_middle = last_price
            ema_50 = technical_data.get("ema_50", last_price) or last_price

            daily_range_pct = ((high - low) / last_price) * 100 if last_price > 0 else 4.0
            if daily_range_pct <= 0:
                daily_range_pct = 4.0
            vol_multiplier = max(0.5, min(2.5, daily_range_pct / 4.0))

            trade_side = direction_upper if direction_upper in ("LONG", "SHORT") else (
                "LONG" if (price_change_pct >= 0 or avg_sentiment >= 0) else "SHORT"
            )
            inferred_side = direction_upper not in ("LONG", "SHORT")

            exhaustion_score = 0
            if trade_side == "LONG":
                if last_price >= bb_upper:
                    exhaustion_score += 45
                elif last_price >= bb_middle + 0.5 * (bb_upper - bb_middle):
                    exhaustion_score += 25
                if rsi >= 70:
                    exhaustion_score += 35
                elif rsi >= 60:
                    exhaustion_score += 15
                if price_change_pct >= 5.0:
                    exhaustion_score += 20
                elif price_change_pct >= 2.0:
                    exhaustion_score += 10
            else:
                if last_price <= bb_lower:
                    exhaustion_score += 45
                elif last_price <= bb_middle - 0.5 * (bb_middle - bb_lower):
                    exhaustion_score += 25
                if rsi <= 30:
                    exhaustion_score += 35
                elif rsi <= 40:
                    exhaustion_score += 15
                if price_change_pct <= -5.0:
                    exhaustion_score += 20
                elif price_change_pct <= -2.0:
                    exhaustion_score += 10
            exhaustion_score = min(100, max(0, exhaustion_score))

            if exhaustion_score >= 70:
                exhaustion_level = "CRITICAL"
                status = "AVOID_EXHAUSTION"
            elif exhaustion_score >= 40:
                exhaustion_level = "HIGH"
                status = "PULLBACK_RECOMMENDED"
            elif exhaustion_score >= 20:
                exhaustion_level = "MEDIUM"
                status = "PULLBACK_RECOMMENDED"
            else:
                exhaustion_level = "LOW"
                status = "IMMEDIATE_ENTRY"

            atr = technical_data.get("atr") or technical_data.get("atr_1h") or 0.0
            if atr <= 0:
                atr = last_price * 0.008
            sl_atr_mult = 1.75
            risk = atr * sl_atr_mult

            pdh = technical_data.get("pdh")
            pdl = technical_data.get("pdl")
            vwap = technical_data.get("vwap")

            struct_low = min(bb_middle, ema_50)
            struct_high = max(bb_middle, ema_50)
            if abs(struct_high - struct_low) < last_price * 0.0015:
                pad = max(atr * 0.25, last_price * 0.002)
                struct_low = bb_middle - pad
                struct_high = bb_middle

            def magnets_below(price):
                items = [("EMA/BB", struct_high)]
                if vwap is not None:
                    items.append(("VWAP 24h", vwap))
                if pdl is not None:
                    items.append(("PDL 24h", pdl))
                return [
                    (name, val) for name, val in items
                    if val is not None and val < price - 0.12 * atr and price - val <= 2.5 * atr
                ]

            def magnets_above(price):
                items = [("EMA/BB", struct_low)]
                if vwap is not None:
                    items.append(("VWAP 24h", vwap))
                if pdh is not None:
                    items.append(("PDH 24h", pdh))
                return [
                    (name, val) for name, val in items
                    if val is not None and val > price + 0.12 * atr and val - price <= 2.5 * atr
                ]

            snap_to = "EMA/BB"
            wait_for_structure = status in ("PULLBACK_RECOMMENDED", "AVOID_EXHAUSTION")
            if trade_side == "LONG" and wait_for_structure:
                below = magnets_below(last_price)
                if below:
                    below.sort(key=lambda x: x[1], reverse=True)
                    snap_to, planned_entry = below[0]
                    entry_max = planned_entry
                    lower_vals = [v for _, v in below if v <= planned_entry]
                    entry_min = min(lower_vals) if len(lower_vals) > 1 else planned_entry - 0.35 * atr
                    order_type = "LIMIT"
                    wait_pct = ((last_price - planned_entry) / last_price) * 100
                elif long_wait_for_pullback(trade_side, wait_for_structure, bool(below)):
                    # Exhaustion with no nearby support: do not offer a market entry.
                    entry_min = None
                    entry_max = None
                    planned_entry = None
                    order_type = "WAIT"
                    wait_pct = 0.0
                    snap_to = "retroceso"
                else:
                    entry_min = last_price - 0.3 * atr
                    entry_max = last_price + 0.05 * atr
                    planned_entry = last_price
                    order_type = "MARKET"
                    wait_pct = 0.0
                    snap_to = "spot"
            elif trade_side == "SHORT" and wait_for_structure:
                above = magnets_above(last_price)
                if above:
                    above.sort(key=lambda x: x[1])
                    snap_to, planned_entry = above[0]
                    entry_min = planned_entry
                    upper_vals = [v for _, v in above if v >= planned_entry]
                    entry_max = max(upper_vals) if len(upper_vals) > 1 else planned_entry + 0.35 * atr
                    order_type = "LIMIT"
                    wait_pct = ((planned_entry - last_price) / last_price) * 100
                else:
                    entry_min = last_price - 0.05 * atr
                    entry_max = last_price + 0.3 * atr
                    planned_entry = last_price
                    order_type = "MARKET"
                    wait_pct = 0.0
                    snap_to = "spot"
            elif trade_side == "LONG":
                entry_min = last_price - 0.3 * atr
                entry_max = last_price + 0.05 * atr
                planned_entry = last_price
                order_type = "MARKET"
                wait_pct = 0.0
                snap_to = "spot"
            else:
                entry_min = last_price - 0.05 * atr
                entry_max = last_price + 0.3 * atr
                planned_entry = last_price
                order_type = "MARKET"
                wait_pct = 0.0
                snap_to = "spot"

            taker_bias = futures_data.get("taker_bias", "NEUTRAL")
            stretch_status = (technical_data.get("price_stretch") or {}).get("status")
            flow_status = (technical_data.get("volume_flow") or {}).get("flow")
            whale_bias = (futures_data.get("whale_radar") or {}).get("bias")
            chase_long = (
                taker_bias == "SELLERS"
                or stretch_status in ("INFLADO", "ESTIRADO")
                or flow_status == "SALIENDO"
                or whale_bias == "VENDEN"
            )
            chase_short = (
                taker_bias == "BUYERS"
                or stretch_status in ("DEPRIMIDO", "DEBIL")
                or flow_status == "ENTRANDO"
                or whale_bias == "COMPRAN"
            )
            if order_type == "MARKET" and trade_side == "LONG" and chase_long:
                below = magnets_below(last_price)
                if below:
                    below.sort(key=lambda x: x[1], reverse=True)
                    snap_to, planned_entry = below[0]
                    entry_max = planned_entry
                    lower_vals = [v for _, v in below if v <= planned_entry]
                    entry_min = min(lower_vals) if len(lower_vals) > 1 else planned_entry - 0.35 * atr
                    order_type = "LIMIT"
                    wait_pct = ((last_price - planned_entry) / last_price) * 100
            elif order_type == "MARKET" and trade_side == "SHORT" and chase_short:
                above = magnets_above(last_price)
                if above:
                    above.sort(key=lambda x: x[1])
                    snap_to, planned_entry = above[0]
                    entry_min = planned_entry
                    upper_vals = [v for _, v in above if v >= planned_entry]
                    entry_max = max(upper_vals) if len(upper_vals) > 1 else planned_entry + 0.35 * atr
                    order_type = "LIMIT"
                    wait_pct = ((planned_entry - last_price) / last_price) * 100

            liq_clusters = futures_data.get("liq_clusters") or []
            liq_notes = []
            dense_hit = None if planned_entry is None else next((c for c in liq_clusters if abs(c["price"] - planned_entry) <= 0.15 * atr), None)
            if dense_hit:
                if trade_side == "LONG":
                    alt = magnets_below(planned_entry)
                    if alt:
                        alt.sort(key=lambda x: x[1], reverse=True)
                        snap_to, planned_entry = alt[0]
                        order_type = "LIMIT"
                        wait_pct = ((last_price - planned_entry) / last_price) * 100
                        liq_notes.append(f"límite fuera del cluster de liq en {dense_hit['price']:.4f}")
                else:
                    alt = magnets_above(planned_entry)
                    if alt:
                        alt.sort(key=lambda x: x[1])
                        snap_to, planned_entry = alt[0]
                        order_type = "LIMIT"
                        wait_pct = ((planned_entry - last_price) / last_price) * 100
                        liq_notes.append(f"límite fuera del cluster de liq en {dense_hit['price']:.4f}")

            level_anchor = planned_entry if planned_entry is not None else last_price
            if trade_side == "LONG":
                sl = level_anchor - risk
                tp1 = level_anchor + risk
                tp2 = level_anchor + 2.0 * risk
                tp3 = level_anchor + 3.0 * risk
            else:
                sl = level_anchor + risk
                tp1 = level_anchor - risk
                tp2 = level_anchor - 2.0 * risk
                tp3 = level_anchor - 3.0 * risk

            if planned_entry is None:
                pass  # WAIT: no entry, keep reference SL/TP from the current price
            elif trade_side == "LONG":
                shorts_above = sorted(
                    [c for c in liq_clusters if c["kind"] == "SHORT_LIQ" and c["price"] > planned_entry],
                    key=lambda c: c["price"],
                )
                if shorts_above:
                    magnet = shorts_above[0]
                    if magnet["price"] - planned_entry <= 2.2 * risk and tp1 >= magnet["price"] * 0.999:
                        new_tp1 = magnet["price"] * 0.997
                        if new_tp1 > planned_entry + 0.35 * atr:
                            tp1 = new_tp1
                            liq_notes.append(f"TP1 antes de liq shorts {magnet['price']:.4f}")
                longs_below = sorted(
                    [c for c in liq_clusters if c["kind"] == "LONG_LIQ" and c["price"] < planned_entry],
                    key=lambda c: c["price"],
                    reverse=True,
                )
                if longs_below:
                    c0 = longs_below[0]
                    if planned_entry - c0["price"] <= 2.2 * atr and (c0["price"] < sl or abs(sl - c0["price"]) < 0.4 * atr):
                        sl = c0["price"] - 0.15 * atr
                        liq_notes.append(f"SL detrás de liq longs {c0['price']:.4f}")
            else:
                longs_below = sorted(
                    [c for c in liq_clusters if c["kind"] == "LONG_LIQ" and c["price"] < planned_entry],
                    key=lambda c: c["price"],
                    reverse=True,
                )
                if longs_below:
                    magnet = longs_below[0]
                    if planned_entry - magnet["price"] <= 2.2 * risk and tp1 <= magnet["price"] * 1.001:
                        new_tp1 = magnet["price"] * 1.003
                        if new_tp1 < planned_entry - 0.35 * atr:
                            tp1 = new_tp1
                            liq_notes.append(f"TP1 antes de liq longs {magnet['price']:.4f}")
                shorts_above = sorted(
                    [c for c in liq_clusters if c["kind"] == "SHORT_LIQ" and c["price"] > planned_entry],
                    key=lambda c: c["price"],
                )
                if shorts_above:
                    c0 = shorts_above[0]
                    if c0["price"] - planned_entry <= 2.2 * atr and (c0["price"] > sl or abs(sl - c0["price"]) < 0.4 * atr):
                        sl = c0["price"] + 0.15 * atr
                        liq_notes.append(f"SL detrás de liq shorts {c0['price']:.4f}")

            extra_flow = []
            if taker_bias == "SELLERS" and trade_side == "LONG":
                extra_flow.append("Taker vendiendo: no persigas LONG a mercado.")
            elif taker_bias == "BUYERS" and trade_side == "SHORT":
                extra_flow.append("Taker comprando: no persigas SHORT a mercado.")
            if stretch_status == "INFLADO" and trade_side == "LONG":
                extra_flow.append("Precio inflado vs VWAP: no persigas el pump.")
            elif stretch_status == "DEPRIMIDO" and trade_side == "SHORT":
                extra_flow.append("Precio deprimido vs VWAP: no persigas el dump.")
            if flow_status == "SALIENDO" and trade_side == "LONG":
                extra_flow.append("Volumen saliendo (takers venden).")
            elif flow_status == "ENTRANDO" and trade_side == "SHORT":
                extra_flow.append("Volumen entrando (takers compran).")
            if whale_bias == "VENDEN" and trade_side == "LONG":
                extra_flow.append("Ballenas vendiendo: no persigas LONG a mercado.")
            elif whale_bias == "COMPRAN" and trade_side == "SHORT":
                extra_flow.append("Ballenas comprando: no persigas SHORT a mercado.")
            extra_flow.extend(liq_notes)
            extra_txt = (" " + " ".join(extra_flow)) if extra_flow else ""

            side_note = f" Lado inferido {trade_side} (análisis NEUTRAL)." if inferred_side else ""
            atr_note = f" SL {sl_atr_mult:.2f}×ATR15m ({atr:.4f}) · TP 1R/2R/3R."
            snap_note = f" Ancla: {snap_to}." if snap_to != "spot" else ""
            if order_type == "WAIT":
                rationale = (
                    f"ESPERAR RETROCESO: sin entrada. Precio {last_price:.4f} está extendido (agotamiento {exhaustion_level}, "
                    f"RSI {rsi:.1f}) y no hay soporte cercano (EMA/BB, VWAP o PDL) para una orden límite. "
                    f"No entres a mercado; espera un retroceso hacia soporte.{atr_note}{side_note}"
                )
                explanation = (
                    f"LONG sin entrada: esperar retroceso. SL/TP de referencia calculados desde {last_price:.4f}."
                )
            elif order_type == "LIMIT" and trade_side == "LONG":
                if status == "AVOID_EXHAUSTION":
                    rationale = (
                        f"No compres a mercado. Precio {last_price:.4f} está extendido (RSI {rsi:.1f}). "
                        f"Coloca LÍMITE LONG en {planned_entry:.4f} ({snap_to}, zona {entry_min:.4f}–{entry_max:.4f}); "
                        f"falta {wait_pct:.1f}% de retroceso.{atr_note}{side_note}"
                    )
                else:
                    rationale = (
                        f"Espera el pullback a {snap_to}. Coloca LÍMITE LONG en {planned_entry:.4f} "
                        f"(zona {entry_min:.4f}–{entry_max:.4f}, {wait_pct:.1f}% bajo el precio).{atr_note}{side_note}"
                    )
                explanation = (
                    f"LONG límite en {planned_entry:.4f} ({snap_to}), no en {last_price:.4f}. "
                    f"TPs y SL en múltiplos de ATR 15m.{snap_note}"
                )
            elif order_type == "LIMIT":
                if status == "AVOID_EXHAUSTION":
                    rationale = (
                        f"No abras SHORT a mercado. Precio {last_price:.4f} está sobrevendido (RSI {rsi:.1f}). "
                        f"Coloca LÍMITE SHORT en {planned_entry:.4f} ({snap_to}, zona {entry_min:.4f}–{entry_max:.4f}); "
                        f"falta {wait_pct:.1f}% de rebote.{atr_note}{side_note}"
                    )
                else:
                    rationale = (
                        f"Espera el rebote a {snap_to}. Coloca LÍMITE SHORT en {planned_entry:.4f} "
                        f"(zona {entry_min:.4f}–{entry_max:.4f}, {wait_pct:.1f}% sobre el precio).{atr_note}{side_note}"
                    )
                explanation = (
                    f"SHORT límite en {planned_entry:.4f} ({snap_to}), no en {last_price:.4f}. "
                    f"TPs y SL en múltiplos de ATR 15m.{snap_note}"
                )
            elif trade_side == "LONG":
                rationale = (
                    f"Entrada a mercado viable cerca de {planned_entry:.4f} (RSI {rsi:.1f}). "
                    f"Escala en {entry_min:.4f}–{entry_max:.4f}.{atr_note}{side_note}"
                )
                explanation = (
                    f"LONG a mercado alrededor de {last_price:.4f}. SL {sl_atr_mult:.2f} ATR · TP 1R/2R/3R."
                )
            else:
                rationale = (
                    f"Entrada SHORT a mercado viable cerca de {planned_entry:.4f} (RSI {rsi:.1f}). "
                    f"Escala en {entry_min:.4f}–{entry_max:.4f}.{atr_note}{side_note}"
                )
                explanation = (
                    f"SHORT a mercado alrededor de {last_price:.4f}. SL {sl_atr_mult:.2f} ATR · TP 1R/2R/3R."
                )

            if extra_txt:
                rationale = rationale + extra_txt
                explanation = explanation + extra_txt

            if vol_multiplier >= 1.8:
                validity_mins = 30
                validity_desc = "Volatilidad extrema. Plan válido ~30 min."
            elif vol_multiplier >= 1.2:
                validity_mins = 60
                validity_desc = "Volatilidad alta. Plan válido ~60 min."
            elif vol_multiplier <= 0.6:
                validity_mins = 240
                validity_desc = "Baja volatilidad. Plan válido hasta ~4 h."
            else:
                validity_mins = 120
                validity_desc = "Volatilidad estándar. Plan válido ~2 h."

            fp = format_price_precision
            prediction = {
                "direction": trade_side,
                "entry_min": fp(entry_min, last_price) if entry_min is not None else None,
                "entry_max": fp(entry_max, last_price) if entry_max is not None else None,
                "tp1": fp(tp1, last_price),
                "tp2": fp(tp2, last_price),
                "tp3": fp(tp3, last_price),
                "sl": fp(sl, last_price),
                "volatility_multiplier": round(vol_multiplier, 2),
                "explanation": explanation,
                "validity_mins": validity_mins,
                "validity_desc": validity_desc,
                "atr": fp(atr, last_price),
                "sl_atr_mult": sl_atr_mult,
                "snap_to": snap_to,
                "pdh": fp(pdh, last_price) if pdh is not None else None,
                "pdl": fp(pdl, last_price) if pdl is not None else None,
                "vwap": fp(vwap, last_price) if vwap is not None else None
            }
            smart_entry_advisor = {
                "status": status,
                "exhaustion_score": exhaustion_score,
                "exhaustion_level": exhaustion_level,
                "suggested_entry_low": fp(entry_min, last_price) if entry_min is not None else None,
                "suggested_entry_high": fp(entry_max, last_price) if entry_max is not None else None,
                "planned_entry": fp(planned_entry, last_price) if planned_entry is not None else None,
                "no_entry": order_type == "WAIT",
                "wait_pct": round(wait_pct, 2),
                "order_type": order_type,
                "snap_to": snap_to,
                "rationale": rationale
            }
            if order_type == "WAIT":
                place_msg = (
                    f"ESPERAR RETROCESO: no hay entrada LONG ahora (agotamiento sin soporte cercano). "
                    f"SL de referencia {fp(sl, last_price)} · TP1 de referencia {fp(tp1, last_price)}."
                )
            else:
              place_msg = (
                f"COLOCA {trade_side} {'LÍMITE' if order_type == 'LIMIT' else 'MERCADO'} en {fp(planned_entry, last_price)} USDT"
                + (f" ({snap_to}, espera {wait_pct:.1f}%)" if order_type == "LIMIT" else "")
                + f". SL {fp(sl, last_price)} (1.75 ATR) · TP1 1R {fp(tp1, last_price)} · TP2 2R · TP3 3R."
            )
            if direction_upper == "LONG" and order_type != "WAIT":
                # LONG verdicts are observe-only: do not phrase the plan as an order to place.
                place_msg = "SOLO OBSERVAR · plan de referencia (no es una orden): " + place_msg
            suggestions.insert(0, place_msg)

        if long_prefix_suggestions:
            suggestions = long_prefix_suggestions + suggestions

        # 3f. Short Squeeze Analysis
        short_squeeze_analysis = None
        if is_futures_analyzed:
            recent_short_liquidations = futures_data.get("recent_short_liquidations", 0)

            # 1. Funding Rate (Max 30)
            fr = futures_data.get("funding_rate", 0.0)
            fr_score = 0
            if fr <= -0.0005: # -0.05%
                fr_score = 30
            elif fr <= -0.0002: # -0.02%
                fr_score = 20
            elif fr < 0.0:
                fr_score = 10

            # 2. Open Interest Change (Max 30)
            oi_chg = futures_data.get("open_interest_change_1h", 0.0)
            oi_score = 0
            if oi_chg >= 5.0:
                oi_score = 30
            elif oi_chg >= 2.0:
                oi_score = 20
            elif oi_chg >= 0.5:
                oi_score = 10

            # 3. Long/Short Ratio (Max 20)
            ls_ratio = futures_data.get("long_short_ratio", 1.0)
            ls_score = 0
            if ls_ratio <= 0.7:
                ls_score = 20
            elif ls_ratio <= 0.95:
                ls_score = 10

            # 4. Recent liquidations (Max 20)
            liq_score = 0
            if recent_short_liquidations >= 10:
                liq_score = 20
            elif recent_short_liquidations >= 3:
                liq_score = 10

            squeeze_score = fr_score + oi_score + ls_score + liq_score

            if squeeze_score >= 80:
                risk_lvl = "CRITICAL"
                squeeze_verdict = "¡ALERTA DE SHORT SQUEEZE CRÍTICO! La tasa de financiación es extremadamente negativa y el interés abierto está subiendo rápidamente con liquidaciones activas. Las posiciones en corto corren un peligro extremo de cascada de liquidez."
            elif squeeze_score >= 50:
                risk_lvl = "HIGH"
                squeeze_verdict = "Riesgo alto de Short Squeeze. Fuerte concentración de posiciones en corto con tasas de financiación negativas y acumulación de Open Interest. Un movimiento rápido al alza forzará compras masivas."
            elif squeeze_score >= 25:
                risk_lvl = "MEDIUM"
                squeeze_verdict = "Probabilidad moderada de Short Squeeze. Se observan desbalances ligeros a favor de los shorts, pero se requiere mayor volumen de compra para iniciar la cascada."
            else:
                risk_lvl = "LOW"
                squeeze_verdict = "Probabilidad baja de Short Squeeze. Las métricas de financiación e interés abierto se encuentran en niveles estables y balanceados."

            lp = market_data["last_price"] if market_data else 0.0
            liquidation_clusters = []
            for c in futures_data.get("liq_clusters") or []:
                price = format_price_precision(c["price"], lp) if lp else round(c["price"], 4)
                liquidation_clusters.append({
                    "leverage": f"{c['count']} liq",
                    "price": price,
                    "pct_change": c["pct_change"],
                    "risk": c["risk"],
                    "kind": c["kind"],
                    "count": c["count"],
                    "notional": c["notional"],
                })

            short_squeeze_analysis = {
                "probability_score": squeeze_score,
                "risk_level": risk_lvl,
                "factors": {
                    "funding_rate_status": f"Negativa ({(fr * 100):.4f}%)" if fr < 0 else f"Positiva ({(fr * 100):.4f}%)",
                    "oi_status": f"Incremento ({oi_chg:+.2f}%)" if oi_chg >= 0 else f"Disminución ({oi_chg:+.2f}%)",
                    "ls_ratio_status": f"Sesgo Short ({ls_ratio:.2f})" if ls_ratio < 1.0 else f"Sesgo Long ({ls_ratio:.2f})",
                    "recent_liquidations_count": recent_short_liquidations
                },
                "liquidation_clusters": liquidation_clusters,
                "verdict": squeeze_verdict
            }

        btc_change_24h = btc_tide.get("change_24h")
        shadow_long_signals = None
        if direction_upper == "LONG" and "kline_json" in locals() and kline_json:
            try:
                closed = closed_only(klines_to_candles(kline_json), int(time.time() * 1000))
                shadow_long_signals = shadow_l1_l9(closed, btc_change_24h)
            except Exception as e_shadow:
                print(f"Shadow L1/L9 failed for {coin_clean}: {e_shadow}")
                shadow_long_signals = None

        result = {
            "coin": coin_clean,
            "direction": direction_upper or "NEUTRAL",
            "viability_score": final_score,
            "verdict": verdict,
            "verdict_level": verdict_level,
            "base_verdict_level": base_verdict_level,
            "long_adjustments": long_adjustments,
            "long_mode": "observe_only" if direction_upper == "LONG" else None,
            "long_mode_label": "SOLO OBSERVAR" if direction_upper == "LONG" else None,
            "long_mode_note": LONG_OBSERVE_NOTE if direction_upper == "LONG" else None,
            "long_features": {
                "dist_ema50_atr_1h": round(dist_ema50_atr_1h, 3) if dist_ema50_atr_1h is not None else None,
                "change_24h": price_change_pct,
                "btc_change_24h": btc_change_24h,
            },
            "shadow_long_signals": shadow_long_signals,
            "weights_used": dict(weights),
            "gemini_summary": gemini_summary,
            "sentiment_summary": sentiment_summary,
            "news": news_items,
            "market_data": market_data,
            "technical_data": technical_data,
            "futures_data": futures_data,
            "btc_correlation": {
                "btc_trend": btc_trend,
                "regime": btc_tide.get("regime"),
                "impulse": btc_tide.get("impulse"),
                "change_1h": btc_tide.get("change_1h"),
                "change_4h": btc_tide.get("change_4h"),
                "change_24h": btc_tide.get("change_24h"),
                "corr": btc_tide.get("corr"),
                "coupled": btc_tide.get("coupled"),
                "aligned": bool(btc_tide.get("aligned")),
                "score": btc_score,
                "verdict": btc_tide.get("verdict"),
                "notes": btc_tide.get("notes") or [],
            },
            "breakdown": {
                "sentiment": round(sentiment_pct, 1),
                "momentum": round(momentum_score, 1),
                "technical": round(tech_score, 1),
                "volume": round(vol_score, 1),
                "futures": round(futures_score, 1),
                "history": round(history_score, 1),
                "btc": round(btc_score, 1),
                "alignment": round(align_score, 1)
            },
            "recommendations": suggestions,
            "prediction": prediction,
            "is_futures_only": is_futures_fallback,
            "is_futures_analyzed": is_futures_analyzed if "is_futures_analyzed" in locals() else False,
            "short_squeeze_analysis": short_squeeze_analysis,
            "fvg_analysis": fvg_results if "fvg_results" in locals() else None,
            "history_candles_count": num_candles if "num_candles" in locals() else 0,
            "smart_entry_advisor": smart_entry_advisor,
            "okx_data": fetch_okx_snapshot(coin_clean) if not is_tokenized_stock else None
        }
        VIABILITY_CACHE[cache_key] = {
            "timestamp": dt_now.now(),
            "result": result
        }
        try:
            log_viability_verdict(db, result)
        except Exception as e_log:
            print(f"viability verdict log error: {e_log}")
        return result
    finally:
        if db_created:
            db.close()

@app.get("/api/okx/snapshot")
def get_okx_snapshot(coin: str):
    snap = fetch_okx_snapshot(coin)
    if not snap:
        raise HTTPException(status_code=404, detail=f"No se encontraron datos en OKX para {coin}")
    return snap

@app.get("/api/viability")
def get_viability(
    coin: str, 
    direction: Optional[str] = None, 
    market: Optional[str] = "AUTO",
    w_sentiment: Optional[float] = None,
    w_momentum: Optional[float] = None,
    w_technical: Optional[float] = None,
    w_volume: Optional[float] = None,
    w_futures: Optional[float] = None,
    w_history: Optional[float] = None,
    w_btc: Optional[float] = None,
    db: Session = Depends(get_db)
):
    # Missing overrides fall back to the shared defaults (long_rules.DEFAULT_VIABILITY_WEIGHTS).
    weights = None
    if any(w is not None for w in [w_sentiment, w_momentum, w_technical, w_volume, w_futures, w_history, w_btc]):
        weights = merge_weights({
            "sentiment": w_sentiment,
            "momentum": w_momentum,
            "technical": w_technical,
            "volume": w_volume,
            "futures": w_futures,
            "history": w_history,
            "btc": w_btc,
        })
    return compute_viability(coin, direction, db, weights, market)


@app.get("/api/viability-weights")
def get_viability_weights():
    return {"weights": dict(DEFAULT_VIABILITY_WEIGHTS), "source": "backend/long_rules.py DEFAULT_VIABILITY_WEIGHTS"}


@app.get("/api/viability-verdicts")
def get_viability_verdicts(
    symbol: Optional[str] = None,
    side: Optional[str] = None,
    limit: int = 100,
    db: Session = Depends(get_db),
):
    rows = list_verdicts(db, symbol=symbol, side=side, limit=limit)
    return {"count": len(rows), "items": rows}


@app.post("/api/viability-verdicts/grade")
def grade_viability_verdicts(
    limit: int = 200,
    expire_days: int = 7,
    force: bool = False,
    db: Session = Depends(get_db),
):
    return grade_verdicts(db, limit=limit, expire_days=max(1, min(expire_days, 30)), force=force)

def _funding_eta_label(ms_left: int) -> str:
    sec = max(0, int(ms_left / 1000))
    hours, rem = divmod(sec, 3600)
    minutes, seconds = divmod(rem, 60)
    if hours > 0:
        return f"{hours}h {minutes:02d}m"
    if minutes > 0:
        return f"{minutes}m {seconds:02d}s"
    return f"{seconds}s"

@app.get("/api/funding-board")
def get_funding_board():
    global FUNDING_BOARD_CACHE
    from datetime import datetime as dt_now
    now = dt_now.utcnow()
    cached = FUNDING_BOARD_CACHE.get("result")
    cached_at = FUNDING_BOARD_CACHE.get("timestamp")
    if cached and cached_at and (now - cached_at).total_seconds() < 45:
        return cached

    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    }
    premium = []
    intervals = {}
    try:
        req_p = urllib.request.Request("https://fapi.binance.com/fapi/v1/premiumIndex", headers=headers)
        with urllib.request.urlopen(req_p, timeout=8) as response:
            premium = json.loads(response.read().decode())
    except Exception as e:
        print(f"Error fetching premiumIndex: {e}")
        raise HTTPException(status_code=502, detail="No se pudo leer premiumIndex de Binance")

    try:
        req_i = urllib.request.Request("https://fapi.binance.com/fapi/v1/fundingInfo", headers=headers)
        with urllib.request.urlopen(req_i, timeout=8) as response:
            info_json = json.loads(response.read().decode())
        if isinstance(info_json, list):
            for item in info_json:
                symbol = item.get("symbol")
                hours = item.get("fundingIntervalHours")
                if symbol and hours:
                    intervals[symbol] = int(hours)
    except Exception as e:
        print(f"Error fetching fundingInfo: {e}")

    if not isinstance(premium, list):
        raise HTTPException(status_code=502, detail="Respuesta inesperada de Binance")

    now_ms = int(time.time() * 1000)
    rows = []
    for item in premium:
        symbol = item.get("symbol") or ""
        if not symbol.endswith("USDT") or "_" in symbol:
            continue
        try:
            rate = float(item.get("lastFundingRate") or 0.0)
            next_ts = int(item.get("nextFundingTime") or 0)
            mark = float(item.get("markPrice") or 0.0)
        except (TypeError, ValueError):
            continue
        if next_ts <= 0:
            continue
        ms_left = next_ts - now_ms
        if rate > 1e-8:
            collect_side = "SHORT"
            payer_side = "LONG"
        elif rate < -1e-8:
            collect_side = "LONG"
            payer_side = "SHORT"
        else:
            collect_side = "NEUTRAL"
            payer_side = "NEUTRAL"
        coin = symbol[:-4]
        interval_h = intervals.get(symbol, 8)
        rows.append({
            "coin": coin,
            "symbol": symbol,
            "funding_rate": rate,
            "funding_rate_pct": round(rate * 100, 6),
            "next_funding_time": next_ts,
            "ms_left": ms_left,
            "eta": _funding_eta_label(ms_left),
            "interval_hours": interval_h,
            "collect_side": collect_side,
            "payer_side": payer_side,
            "mark_price": mark,
        })

    soonest = sorted(rows, key=lambda r: (r["ms_left"], -abs(r["funding_rate"])))[:20]
    latest = sorted(rows, key=lambda r: (-r["ms_left"], -abs(r["funding_rate"])))[:20]
    juiciest = sorted(rows, key=lambda r: abs(r["funding_rate"]), reverse=True)[:12]

    result = {
        "updated_at": now_ms,
        "count": len(rows),
        "soonest": soonest,
        "latest": latest,
        "highest_abs": juiciest,
    }
    FUNDING_BOARD_CACHE = {"timestamp": now, "result": result}
    return result

def _enrich_squeeze_row(row: dict, headers: dict) -> dict:
    symbol = row["symbol"]
    notes = list(row.get("notes") or [])
    klines = []
    closed = []
    closes = []
    vols = []
    try:
        # 5m bars: last closed hour vs average of the previous ~4 hours.
        # The forming candle is dropped so volume is not understated mid-bar.
        klines = _http_json(
            f"https://fapi.binance.com/fapi/v1/klines?symbol={symbol}&interval=5m&limit=61",
            headers,
            5,
        )
        if isinstance(klines, list) and len(klines) >= 26:
            closed = klines[:-1]
            vols = [float(k[5]) for k in closed]
            closes = [float(k[4]) for k in closed]
            last_h = sum(vols[-12:])
            prior = vols[:-12]
            if prior:
                avg_h = (sum(prior) / len(prior)) * 12
                row["vol_ratio_1h"] = round(last_h / avg_h, 2) if avg_h > 0 else 1.0
            if len(closes) >= 4 and closes[-4] > 0:
                row["change_15m_pct"] = round(((closes[-1] - closes[-4]) / closes[-4]) * 100, 2)
            if len(closes) >= 7 and closes[-7] > 0:
                row["change_30m_pct"] = round(((closes[-1] - closes[-7]) / closes[-7]) * 100, 2)
            if len(closes) >= 13 and closes[-13] > 0:
                row["change_1h_pct"] = round(((closes[-1] - closes[-13]) / closes[-13]) * 100, 2)
                row["last_hour_green"] = closes[-1] >= closes[-13]
            if len(closes) >= 37 and closes[-37] > 0:
                row["change_3h_pct"] = round(((closes[-1] - closes[-37]) / closes[-37]) * 100, 2)
    except Exception:
        pass
    try:
        taker = _http_json(
            f"https://fapi.binance.com/futures/data/takerlongshortRatio?symbol={symbol}&period=15m&limit=1",
            headers,
            5,
        )
        if isinstance(taker, list) and taker:
            row["taker_buy_sell_ratio"] = float(taker[0].get("buySellRatio", 1.0))
    except Exception:
        pass
    try:
        oi = _http_json(
            f"https://fapi.binance.com/futures/data/openInterestHist?symbol={symbol}&period=5m&limit=12",
            headers,
            5,
        )
        if isinstance(oi, list) and len(oi) >= 2:
            start = float(oi[0].get("sumOpenInterest", 0) or 0)
            end = float(oi[-1].get("sumOpenInterest", 0) or 0)
            if start > 0:
                row["oi_change_1h"] = round(((end - start) / start) * 100, 2)
            if len(oi) >= 4:
                s15 = float(oi[-4].get("sumOpenInterest", 0) or 0)
                if s15 > 0:
                    row["oi_change_15m"] = round(((end - s15) / s15) * 100, 2)
    except Exception:
        pass
    try:
        ls = _http_json(
            f"https://fapi.binance.com/futures/data/globalLongShortAccountRatio?symbol={symbol}&period=1h&limit=1",
            headers,
            5,
        )
        if isinstance(ls, list) and ls:
            row["long_short_ratio"] = float(ls[0].get("longShortRatio", 1.0))
    except Exception:
        pass

    last_px = float(row.get("last_price") or (closes[-1] if closes else 0.0))
    fr = float(row.get("funding_rate") or 0.0)
    oi_chg = float(row.get("oi_change_1h") or 0.0)
    oi_15m = float(row.get("oi_change_15m") or 0.0)
    ls_r = float(row.get("long_short_ratio") or 1.0)
    taker_r = float(row.get("taker_buy_sell_ratio") or 1.0)
    chg = float(row.get("price_change_percent") or 0.0)
    chg15 = float(row.get("change_15m_pct") or 0.0)
    chg30 = float(row.get("change_30m_pct") or 0.0)
    chg1h = float(row.get("change_1h_pct") or 0.0)
    chg3 = float(row.get("change_3h_pct") or 0.0)
    last_green = bool(row.get("last_hour_green"))
    vol_r = float(row.get("vol_ratio_1h") or 1.0)

    # Inferir lado por estructura reciente / funding / flujo, no solo cambio 24h
    if closes and len(closes) >= 21:
        ema9_5m = calculate_ema(closes, 9)
        ema21_5m = calculate_ema(closes, 21)
        rsi_5m = calculate_rsi(closes, 14)
        atr_5m = calculate_atr(closed, 14)
    else:
        ema9_5m = last_px
        ema21_5m = last_px
        rsi_5m = 50.0
        atr_5m = last_px * 0.004

    if ema9_5m > ema21_5m and (taker_r >= 1.0 or fr < 0 or chg >= 0):
        side = "LONG"
    elif ema9_5m < ema21_5m and (taker_r < 1.0 or fr > 0 or chg < 0):
        side = "SHORT"
    else:
        side = "SHORT" if chg < 0 else "LONG"

    score = float(row.get("base_score") or 0)
    abs_chg = abs(chg)

    # 1. Filtro 24h: premiar arranque temprano (0.5% - 4.5%), penalizar monedas que ya volaron
    if 0.5 <= abs_chg <= 3.8:
        score += 26
        notes.append("base 0.5-3.8%")
    elif 3.8 < abs_chg <= 6.0:
        score += 14
        notes.append("en marcha")
    elif 6.0 < abs_chg <= 9.0:
        score -= 8
        notes.append("avanzado 24h")
    elif abs_chg > 9.0:
        score -= 26
        notes.append("extendido 24h")

    # 2. Volumen: premiar despertar moderado (1.2x - 2.4x), cuidado con clímax (>3.5x tras gran vela)
    if 1.25 <= vol_r <= 2.5:
        score += 18
        notes.append(f"vol 1h ×{vol_r}")
    elif vol_r > 2.5:
        score += 10
        notes.append(f"vol alto ×{vol_r}")
    elif vol_r < 0.85:
        score -= 14
        notes.append("vol 1h flojo")

    # 3. Compresión previa (coiling en la hora previa antes de las últimas 3 velas de 5m)
    coiled = False
    if len(closed) >= 18 and atr_5m > 0:
        prior_slice = closed[-15:-3]
        hi_p = max(float(k[2]) for k in prior_slice)
        lo_p = min(float(k[3]) for k in prior_slice)
        if (hi_p - lo_p) <= 2.4 * atr_5m:
            coiled = True
            score += 14
            notes.append("compresión previa")

    if side == "LONG":
        if fr <= -0.0005:
            score += 24
            notes.append("funding muy negativo")
        elif fr <= -0.00015:
            score += 14
            notes.append("funding negativo")
        elif fr > 0.0006:
            score -= 14
            notes.append("longs caros")
        if oi_15m >= 0.35 and abs(chg15) <= 1.2:
            score += 18
            notes.append(f"OI 15m +{oi_15m:.2f}% (acumula)")
        elif oi_chg >= 1.5 and chg1h >= -0.3:
            score += 16
            notes.append("OI sube con precio")
        elif oi_chg >= 0.8:
            score += 10
        if ls_r <= 0.85:
            score += 16
            notes.append("crowding short")
        elif ls_r <= 0.95:
            score += 8
        if taker_r >= 1.15:
            score += 14
            notes.append("taker compra")
        elif taker_r <= 0.88:
            score -= 12
            notes.append("taker vende")
        squeeze = 0
        if fr < 0:
            squeeze += 25
        if ls_r < 1:
            squeeze += 20
        if (oi_chg > 0.8 or oi_15m >= 0.3) and chg1h >= -0.2:
            squeeze += 25
        if taker_r > 1.08:
            squeeze += 15
        if vol_r >= 1.25:
            squeeze += 15
    else:
        if fr >= 0.0005:
            score += 24
            notes.append("funding muy positivo")
        elif fr >= 0.00015:
            score += 14
            notes.append("funding positivo")
        elif fr < -0.0006:
            score -= 14
            notes.append("shorts caros")
        if oi_15m >= 0.35 and abs(chg15) <= 1.2:
            score += 18
            notes.append(f"OI 15m +{oi_15m:.2f}% (carga)")
        elif oi_chg >= 1.5 and chg1h <= 0.3:
            score += 16
            notes.append("OI sube contra precio")
        elif oi_chg >= 0.8:
            score += 10
        if ls_r >= 1.15:
            score += 16
            notes.append("crowding long")
        elif ls_r >= 1.05:
            score += 8
        if taker_r <= 0.88:
            score += 14
            notes.append("taker vende")
        elif taker_r >= 1.15:
            score -= 12
            notes.append("taker compra")
        squeeze = 0
        if fr > 0:
            squeeze += 25
        if ls_r > 1:
            squeeze += 20
        if (oi_chg > 0.8 or oi_15m >= 0.3) and chg1h <= 0.2:
            squeeze += 25
        if taker_r < 0.92:
            squeeze += 15
        if vol_r >= 1.25:
            squeeze += 15

    squeeze = min(100, squeeze)

    if squeeze >= 70:
        risk = "HIGH"
    elif squeeze >= 45:
        risk = "MEDIUM"
    elif squeeze >= 25:
        risk = "LOW"
    else:
        risk = "NONE"

    liq = classify_liquidity_window()
    volb = {"vol_break_15m": False, "vol_15m_ratio": 1.0}
    path = {"path": "NEUTRO", "invalidation": 0.0, "label": ""}
    sar_info = None
    try:
        if isinstance(klines, list) and len(klines) >= 16:
            volb = classify_vol_break_15m(klines)
            closed_klines = klines[:-1] if len(klines) > 16 else klines
            atr_px = calculate_atr(closed_klines, 14)
            if atr_px > 0:
                atr_5m = atr_px
            path = classify_path(klines, last_px, side, atr_5m)
            sar_info = calculate_parabolic_sar(closed_klines)
    except Exception:
        pass

    # 4. Evaluar estiramiento (dist_ema21_atr) y fase exacta del movimiento (TEMPRANO vs PULLBACK vs TARDE)
    if side == "LONG":
        dist_ema21_atr = ((last_px - ema21_5m) / atr_5m) if atr_5m > 0 else 0.0
        dist_ema9_atr = ((last_px - ema9_5m) / atr_5m) if atr_5m > 0 else 0.0
        already_spiked = chg30 >= 2.2 or chg15 >= 1.6 or chg1h >= 3.6 or rsi_5m >= 71 or dist_ema21_atr >= 1.45
        needs_pullback = (not already_spiked) and (dist_ema21_atr > 0.82 or dist_ema9_atr > 0.55 or chg30 >= 1.25 or rsi_5m >= 65)
    else:
        dist_ema21_atr = ((ema21_5m - last_px) / atr_5m) if atr_5m > 0 else 0.0
        dist_ema9_atr = ((ema9_5m - last_px) / atr_5m) if atr_5m > 0 else 0.0
        already_spiked = chg30 <= -2.2 or chg15 <= -1.6 or chg1h <= -3.6 or rsi_5m <= 29 or dist_ema21_atr >= 1.45
        needs_pullback = (not already_spiked) and (dist_ema21_atr > 0.82 or dist_ema9_atr > 0.55 or chg30 <= -1.25 or rsi_5m <= 35)

    sar_side = sar_info["side"] if sar_info else None
    sar_bars = sar_info["bars_since_flip"] if sar_info else None
    sar_triple = False
    if sar_info:
        vol_ok = vol_r >= 1.2 or bool(volb.get("vol_break_15m"))
        oi_ok = oi_chg >= 0.7 or oi_15m >= 0.25
        if sar_side == side and oi_ok and vol_ok and (sar_bars or 99) <= 6 and not already_spiked:
            sar_triple = True
            score += 20 if (sar_bars or 99) <= 3 else 12
            notes.insert(0, f"SAR+OI+Vol ({sar_bars}v)")
        elif sar_side == side and (sar_bars or 99) <= 3 and not already_spiked:
            score += 10
            notes.insert(0, f"SAR giro fresco ({sar_bars}v)")
        elif sar_side == side and (sar_bars or 0) >= 10:
            score -= 14
            notes.append(f"SAR viejo ({sar_bars}v)")

    # Determinar Stage (TEMPRANO, PULLBACK, TARDE) y precio de entrada sugerido
    if already_spiked or abs_chg > 9.5 or (sar_side == side and (sar_bars or 0) >= 12):
        stage = "TARDE"
        order_type = "LIMIT"
        planned_entry = _scalp_px(ema21_5m, last_px)
        score -= 36
        notes.insert(0, "⚠️ ya corrió / tarde")
    elif needs_pullback:
        stage = "PULLBACK"
        order_type = "LIMIT"
        anchor = (ema9_5m + ema21_5m) / 2.0 if abs(dist_ema21_atr) > 1.0 else ema9_5m
        planned_entry = _scalp_px(anchor, last_px)
        score -= 8
        notes.insert(0, f"espera pullback EMA9 ({planned_entry})")
    else:
        stage = "TEMPRANO"
        order_type = "MARKET"
        planned_entry = _scalp_px(last_px, last_px)
        score += 16
        notes.insert(0, "en base · a tiempo")

    if stage == "TEMPRANO" and (squeeze >= 45 or sar_triple or coiled) and vol_r >= 1.1:
        setup = "SQUEEZE_ARRANQUE"
    elif squeeze >= 45 and stage != "TARDE":
        setup = "SQUEEZE"
    elif stage == "TEMPRANO" and (vol_r >= 1.35 or oi_15m >= 0.3):
        setup = "VOLUMEN_ARRANQUE"
    else:
        setup = "WATCH"

    score += float(liq.get("score_adj") or 0)
    if volb.get("vol_break_15m") and not already_spiked:
        score += 10
        notes.append(f"despertar vol 15m ×{volb.get('vol_15m_ratio')}")
    if path.get("path") in ("LIMPIO", "DUMP"):
        score += 10
        notes.append(path.get("label") or "camino limpio")
    elif path.get("path") == "SUCIO":
        score -= 14
        notes.append("zona sucia")
        if setup == "SQUEEZE_ARRANQUE":
            setup = "SQUEEZE"
    if not liq.get("hunt"):
        notes.append(liq.get("label") or "fuera de ventana")

    inv_px = float(path.get("invalidation") or 0.0)
    if inv_px <= 0 and atr_5m > 0:
        inv_px = planned_entry - 1.5 * atr_5m if side == "LONG" else planned_entry + 1.5 * atr_5m

    row["side"] = side
    row["score"] = max(0, min(100, int(round(score))))
    row["squeeze_score"] = squeeze
    row["squeeze_risk"] = risk
    row["setup"] = setup
    row["notes"] = notes[:6]
    row["window"] = liq.get("window")
    row["hunt"] = bool(liq.get("hunt"))
    row["window_label"] = liq.get("label")
    row["path"] = path.get("path") or "NEUTRO"
    row["path_label"] = path.get("label") or ""
    row["invalidation"] = _scalp_px(inv_px, last_px) if inv_px > 0 else 0.0
    row["vol_break_15m"] = bool(volb.get("vol_break_15m"))
    row["vol_15m_ratio"] = float(volb.get("vol_15m_ratio") or 1.0)
    row["sar_side"] = sar_side
    row["sar_bars"] = sar_bars
    row["sar_triple"] = sar_triple
    row["stage"] = stage
    row["order_type"] = order_type
    row["planned_entry"] = planned_entry
    row["dist_ema21_atr"] = round(dist_ema21_atr, 2)
    row["rsi_5m"] = round(rsi_5m, 1)
    row["change_15m_pct"] = round(chg15, 2)
    row["change_30m_pct"] = round(chg30, 2)
    row["oi_change_15m"] = round(oi_15m, 2)
    try:
        if isinstance(klines, list) and len(klines) >= 24:
            row["sr_levels"] = classify_sr_levels(klines, last_px, "5m")
    except Exception:
        row["sr_levels"] = _empty_sr_levels("5m")
    return row

@app.get("/api/squeeze-scan")
def get_squeeze_scan():
    global SQUEEZE_SCAN_CACHE
    from concurrent.futures import ThreadPoolExecutor, as_completed

    now = datetime.utcnow()
    cached = SQUEEZE_SCAN_CACHE.get("result")
    cached_at = SQUEEZE_SCAN_CACHE.get("timestamp")
    if cached and cached_at and (now - cached_at).total_seconds() < 30:
        return cached

    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    }
    try:
        tickers = _http_json("https://fapi.binance.com/fapi/v1/ticker/24hr", headers, 10)
        premium = _http_json("https://fapi.binance.com/fapi/v1/premiumIndex", headers, 10)
    except Exception as e:
        print(f"Error fetching squeeze scan universe: {e}")
        raise HTTPException(status_code=502, detail="No se pudo leer el universo de Binance futures")

    funding_by_symbol = {}
    if isinstance(premium, list):
        for item in premium:
            symbol = item.get("symbol")
            if symbol:
                try:
                    funding_by_symbol[symbol] = float(item.get("lastFundingRate") or 0.0)
                except (TypeError, ValueError):
                    continue

    universe = []
    if isinstance(tickers, list):
        for item in tickers:
            symbol = item.get("symbol") or ""
            if not symbol.endswith("USDT") or "_" in symbol:
                continue
            try:
                chg = float(item.get("priceChangePercent") or 0.0)
                quote = float(item.get("quoteVolume") or 0.0)
                last = float(item.get("lastPrice") or 0.0)
            except (TypeError, ValueError):
                continue
            if last <= 0 or quote < 4_000_000 or abs(chg) < 0.25 or abs(chg) > 12:
                continue
            universe.append({
                "coin": symbol[:-4],
                "symbol": symbol,
                "last_price": last,
                "price_change_percent": round(chg, 2),
                "quote_volume": round(quote, 2),
                "funding_rate": funding_by_symbol.get(symbol, 0.0),
                "vol_ratio_1h": 1.0,
                "change_15m_pct": 0.0,
                "change_30m_pct": 0.0,
                "change_1h_pct": 0.0,
                "change_3h_pct": 0.0,
                "oi_change_1h": 0.0,
                "oi_change_15m": 0.0,
                "taker_buy_sell_ratio": 1.0,
                "long_short_ratio": 1.0,
                "last_hour_green": False,
                "side": "SHORT" if chg < 0 else "LONG",
                "notes": [],
            })

    if not universe:
        result = {"updated_at": int(time.time() * 1000), "count": 0, "items": []}
        SQUEEZE_SCAN_CACHE = {"timestamp": now, "result": result}
        return result

    quotes = sorted(r["quote_volume"] for r in universe)
    def vol_pct(q):
        if not quotes:
            return 50
        idx = sum(1 for v in quotes if v <= q)
        return int(round(100 * idx / len(quotes)))

    for row in universe:
        pct = vol_pct(row["quote_volume"])
        fr = row["funding_rate"]
        chg = row["price_change_percent"]
        abs_chg = abs(chg)
        # Priorizar activos que apenas empiezan a moverse (0.4% a 4.0%), no los que ya explotaron
        if 0.4 <= abs_chg <= 3.8:
            window = 22
        elif 3.8 < abs_chg <= 6.0:
            window = 12
        elif 0.25 <= abs_chg < 0.4:
            window = 10
        else:
            window = 0
        aligned_funding = (chg >= 0 and fr < 0) or (chg < 0 and fr > 0) or abs(fr) >= 0.0003
        fund = min(24, abs(fr) * 30000) if aligned_funding else 0
        row["base_score"] = pct * 0.2 + window + fund

    ranked = sorted(
        universe,
        key=lambda r: (r["base_score"], r["quote_volume"]),
        reverse=True,
    )[:30]

    enriched = []
    with ThreadPoolExecutor(max_workers=8) as pool:
        futs = {pool.submit(_enrich_squeeze_row, dict(row), headers): row["symbol"] for row in ranked}
        for fut in as_completed(futs):
            try:
                enriched.append(fut.result())
            except Exception as e:
                print(f"Squeeze enrich failed for {futs[fut]}: {e}")

    def _looks_unenriched(r: dict) -> bool:
        return (
            float(r.get("vol_ratio_1h") or 1.0) == 1.0
            and float(r.get("taker_buy_sell_ratio") or 1.0) == 1.0
            and float(r.get("oi_change_1h") or 0.0) == 0.0
            and float(r.get("long_short_ratio") or 1.0) == 1.0
            and float(r.get("change_3h_pct") or 0.0) == 0.0
        )

    enriched = [r for r in enriched if not _looks_unenriched(r)]
    hot = []
    for r in enriched:
        stage = r.get("stage") or "TEMPRANO"
        if stage == "TARDE":
            continue
        vol_r = float(r.get("vol_ratio_1h") or 0)
        squeeze = int(r.get("squeeze_score") or 0)
        oi_chg = float(r.get("oi_change_1h") or 0)
        oi_15m = float(r.get("oi_change_15m") or 0)
        taker_r = float(r.get("taker_buy_sell_ratio") or 0)
        sar_tr = bool(r.get("sar_triple"))
        if sar_tr or squeeze >= 40 or vol_r >= 1.15 or oi_15m >= 0.25 or oi_chg >= 0.8 or abs(taker_r - 1.0) >= 0.1:
            hot.append(r)

    pool_rows = hot if hot else [r for r in enriched if r.get("stage") != "TARDE"] or enriched
    stage_rank = {"TEMPRANO": 2, "PULLBACK": 1, "TARDE": 0}
    items = sorted(
        pool_rows,
        key=lambda r: (
            stage_rank.get(r.get("stage") or "TEMPRANO", 0),
            1 if r.get("sar_triple") else 0,
            r.get("score", 0),
            r.get("squeeze_score", 0),
        ),
        reverse=True,
    )[:18]
    liq = classify_liquidity_window()
    result = {
        "updated_at": int(time.time() * 1000),
        "count": len(universe),
        "scanned": len(enriched),
        "items": items,
        "window": liq.get("window"),
        "hunt": bool(liq.get("hunt")),
        "window_label": liq.get("label"),
    }
    SQUEEZE_SCAN_CACHE = {"timestamp": now, "result": result}
    return result

def _enrich_ribbon_row(row: dict, headers: dict) -> dict:
    symbol = row["symbol"]
    try:
        klines = _http_json(
            f"https://fapi.binance.com/fapi/v1/klines?symbol={symbol}&interval=1h&limit=250",
            headers,
            8,
        )
        if not isinstance(klines, list) or len(klines) < 200:
            row["ema_ribbon"] = classify_ema_ribbon(None, row.get("last_price") or 0.0)
            return row
        closes = [float(k[4]) for k in klines]
        atr = calculate_atr(klines, 14)
        ribbon = classify_ema_ribbon(closes, float(row.get("last_price") or closes[-1]), atr)
        row["ema_ribbon"] = ribbon
        row["long_score"] = ribbon.get("long_score", 0)
        row["ribbon_state"] = ribbon.get("state")
        row["ribbon_bias"] = ribbon.get("bias")
        row["width_pct"] = ribbon.get("width_pct")
        row["width_prev_pct"] = ribbon.get("width_prev_pct")
        row["price_vs_ribbon"] = ribbon.get("price_vs_ribbon")
        row["verdict"] = ribbon.get("verdict")
        row["notes"] = ribbon.get("notes") or []
        if len(closes) >= 4 and closes[-4] > 0:
            row["change_3h_pct"] = round(((closes[-1] - closes[-4]) / closes[-4]) * 100, 2)
        vols = [float(k[5]) for k in klines]
        if len(vols) >= 13:
            last_h = vols[-1]
            avg = sum(vols[-13:-1]) / 12
            row["vol_ratio_1h"] = round(last_h / avg, 2) if avg > 0 else 1.0
        row["sr_levels"] = classify_sr_levels(klines, float(row.get("last_price") or closes[-1]), "1h")
    except Exception as e:
        print(f"Ribbon enrich failed for {symbol}: {e}")
        row["ema_ribbon"] = classify_ema_ribbon(None, row.get("last_price") or 0.0)
        row["sr_levels"] = _empty_sr_levels("1h")
    return row

@app.get("/api/ema-ribbon-scan")
def get_ema_ribbon_scan():
    global EMA_RIBBON_SCAN_CACHE
    from concurrent.futures import ThreadPoolExecutor, as_completed

    now = datetime.utcnow()
    cached = EMA_RIBBON_SCAN_CACHE.get("result")
    cached_at = EMA_RIBBON_SCAN_CACHE.get("timestamp")
    if cached and cached_at and (now - cached_at).total_seconds() < 120:
        return cached

    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    }
    try:
        tickers = _http_json("https://fapi.binance.com/fapi/v1/ticker/24hr", headers, 10)
    except Exception as e:
        print(f"Error fetching ribbon scan universe: {e}")
        raise HTTPException(status_code=502, detail="No se pudo leer el universo de Binance futures")

    universe = []
    if isinstance(tickers, list):
        for item in tickers:
            symbol = item.get("symbol") or ""
            if not symbol.endswith("USDT") or "_" in symbol:
                continue
            try:
                chg = float(item.get("priceChangePercent") or 0.0)
                quote = float(item.get("quoteVolume") or 0.0)
                last = float(item.get("lastPrice") or 0.0)
                high = float(item.get("highPrice") or 0.0)
                low = float(item.get("lowPrice") or 0.0)
            except (TypeError, ValueError):
                continue
            if last <= 0 or quote < 8_000_000 or abs(chg) > 10:
                continue
            range_pct = ((high - low) / last) * 100 if last else 99
            if range_pct < 1.6 or range_pct > 12:
                continue
            universe.append({
                "coin": symbol[:-4],
                "symbol": symbol,
                "last_price": last,
                "price_change_percent": round(chg, 2),
                "quote_volume": round(quote, 2),
                "range_pct_24h": round(range_pct, 2),
                "vol_ratio_1h": 1.0,
                "change_3h_pct": 0.0,
                "long_score": 0,
                "ribbon_state": "NONE",
                "ribbon_bias": "WATCH",
                "width_pct": 0.0,
                "width_prev_pct": 0.0,
                "price_vs_ribbon": "INSIDE",
                "verdict": "",
                "notes": [],
            })

    if not universe:
        result = {"updated_at": int(time.time() * 1000), "count": 0, "scanned": 0, "items": []}
        EMA_RIBBON_SCAN_CACHE = {"timestamp": now, "result": result}
        return result

    ranked = sorted(universe, key=lambda r: -r["quote_volume"])[:32]
    enriched = []
    with ThreadPoolExecutor(max_workers=8) as pool:
        futs = {pool.submit(_enrich_ribbon_row, dict(row), headers): row["symbol"] for row in ranked}
        for fut in as_completed(futs):
            try:
                enriched.append(fut.result())
            except Exception as e:
                print(f"Ribbon scan failed for {futs[fut]}: {e}")

    hot = [
        r for r in enriched
        if r.get("ribbon_state") in ("COMPRIMIDO", "IGNICION")
        and int(r.get("long_score") or 0) >= 42
        and r.get("ribbon_bias") in ("LONG", "WATCH_LONG")
    ]
    items = sorted(
        hot if hot else [
            r for r in enriched
            if r.get("ribbon_state") in ("COMPRIMIDO", "IGNICION")
        ],
        key=lambda r: (1 if r.get("ribbon_state") == "IGNICION" else 0, r.get("long_score", 0)),
        reverse=True,
    )[:16]
    result = {
        "updated_at": int(time.time() * 1000),
        "count": len(universe),
        "scanned": len(enriched),
        "items": items,
    }
    EMA_RIBBON_SCAN_CACHE = {"timestamp": now, "result": result}
    return result

def _enrich_ema_cross_row(row: dict, headers: dict) -> dict:
    symbol = row["symbol"]
    try:
        klines = _http_json(
            f"https://fapi.binance.com/fapi/v1/klines?symbol={symbol}&interval=1h&limit=250",
            headers,
            8,
        )
        if not isinstance(klines, list) or len(klines) < 210:
            row["event"] = "NONE"
            return row
        closes = [float(k[4]) for k in klines]
        cross = classify_ema_cross(closes, float(row.get("last_price") or closes[-1]))
        row.update({
            "event": cross.get("event"),
            "bars_ago": cross.get("bars_ago"),
            "ema10": cross.get("ema10"),
            "ema20": cross.get("ema20"),
            "ema50": cross.get("ema50"),
            "ema200": cross.get("ema200"),
            "spread_pct": cross.get("spread_pct"),
            "price_vs_10_pct": cross.get("price_vs_10_pct"),
            "price_vs_50_pct": cross.get("price_vs_50_pct"),
            "last_hurdle": cross.get("last_hurdle"),
            "stacked": bool(cross.get("stacked")),
            "score": cross.get("score", 0),
            "fresh": bool(cross.get("fresh")),
            "side": cross.get("side"),
            "verdict": cross.get("verdict"),
            "notes": cross.get("notes") or [],
            "sr_levels": classify_sr_levels(klines, float(row.get("last_price") or closes[-1]), "1h"),
        })
    except Exception as e:
        print(f"EMA cross enrich failed for {symbol}: {e}")
        row["event"] = "NONE"
        row["sr_levels"] = _empty_sr_levels("1h")
    return row

@app.get("/api/ema-cross-scan")
def get_ema_cross_scan():
    global EMA_CROSS_SCAN_CACHE
    from concurrent.futures import ThreadPoolExecutor, as_completed

    now = datetime.utcnow()
    cached = EMA_CROSS_SCAN_CACHE.get("result")
    cached_at = EMA_CROSS_SCAN_CACHE.get("timestamp")
    if cached and cached_at and (now - cached_at).total_seconds() < 120:
        return cached

    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    }
    try:
        tickers = _http_json("https://fapi.binance.com/fapi/v1/ticker/24hr", headers, 10)
    except Exception as e:
        print(f"Error fetching EMA cross scan universe: {e}")
        raise HTTPException(status_code=502, detail="No se pudo leer el universo de Binance futures")

    universe = []
    if isinstance(tickers, list):
        for item in tickers:
            symbol = item.get("symbol") or ""
            if not symbol.endswith("USDT") or "_" in symbol:
                continue
            try:
                chg = float(item.get("priceChangePercent") or 0.0)
                quote = float(item.get("quoteVolume") or 0.0)
                last = float(item.get("lastPrice") or 0.0)
            except (TypeError, ValueError):
                continue
            if last <= 0 or quote < 8_000_000:
                continue
            universe.append({
                "coin": symbol[:-4],
                "symbol": symbol,
                "last_price": last,
                "price_change_percent": round(chg, 2),
                "quote_volume": round(quote, 2),
                "event": "NONE",
                "bars_ago": None,
                "ema10": None,
                "ema20": None,
                "ema50": None,
                "ema200": None,
                "spread_pct": None,
                "price_vs_10_pct": None,
                "price_vs_50_pct": None,
                "last_hurdle": None,
                "stacked": False,
                "score": 0,
                "fresh": False,
                "side": None,
                "verdict": "",
                "notes": [],
            })

    if not universe:
        result = {"updated_at": int(time.time() * 1000), "count": 0, "scanned": 0, "items": []}
        EMA_CROSS_SCAN_CACHE = {"timestamp": now, "result": result}
        return result

    ranked = sorted(universe, key=lambda r: -r["quote_volume"])[:80]
    enriched = []
    with ThreadPoolExecutor(max_workers=8) as pool:
        futs = {pool.submit(_enrich_ema_cross_row, dict(row), headers): row["symbol"] for row in ranked}
        for fut in as_completed(futs):
            try:
                enriched.append(fut.result())
            except Exception as e:
                print(f"EMA cross scan failed for {futs[fut]}: {e}")

    hits = [
        r for r in enriched
        if r.get("event") in ("GOLDEN", "DEATH")
        and r.get("bars_ago") is not None
        and int(r.get("bars_ago")) <= 36
    ]
    items = sorted(
        hits,
        key=lambda r: (
            0 if int(r.get("bars_ago") or 99) <= 8 else 1,
            int(r.get("bars_ago") or 99),
            -int(r.get("score") or 0),
        ),
    )[:24]
    result = {
        "updated_at": int(time.time() * 1000),
        "count": len(universe),
        "scanned": len(enriched),
        "items": items,
    }
    EMA_CROSS_SCAN_CACHE = {"timestamp": now, "result": result}
    return result

def _enrich_vol_breakout_row(row: dict, headers: dict) -> dict:
    symbol = row["symbol"]
    try:
        klines = _http_json(
            f"https://fapi.binance.com/fapi/v1/klines?symbol={symbol}&interval=15m&limit=80",
            headers,
            6,
        )
        brk = classify_vol_breakout(klines)
        last_for_sr = float(row.get("last_price") or 0.0)
        if brk.get("state") == "NONE":
            row["state"] = "NONE"
            row["sr_levels"] = classify_sr_levels(klines, last_for_sr, "15m") if isinstance(klines, list) else _empty_sr_levels("15m")
            return row
        oi_chg = None
        if brk.get("state") == "BREAK":
            try:
                oi = _http_json(
                    f"https://fapi.binance.com/futures/data/openInterestHist?symbol={symbol}&period=5m&limit=13",
                    headers,
                    5,
                )
                if isinstance(oi, list) and len(oi) >= 2:
                    a = float(oi[0].get("sumOpenInterest") or 0)
                    b = float(oi[-1].get("sumOpenInterest") or 0)
                    if a > 0:
                        oi_chg = round(((b - a) / a) * 100.0, 2)
            except Exception:
                oi_chg = None
        scored = score_vol_breakout(brk, oi_chg)
        last = float(row.get("last_price") or 0.0)
        level = brk.get("level")
        row.update({
            "state": scored["verdict_state"],
            "side": brk.get("side"),
            "level": _scalp_px(level, last) if level else None,
            "range_high": _scalp_px(brk.get("range_high"), last) if brk.get("range_high") else None,
            "range_low": _scalp_px(brk.get("range_low"), last) if brk.get("range_low") else None,
            "bars_ago": brk.get("bars_ago"),
            "vol_ratio": brk.get("vol_ratio"),
            "body_ratio": brk.get("body_ratio"),
            "taker_buy_pct": brk.get("taker_buy_pct"),
            "oi_change_1h": oi_chg,
            "holding": bool(brk.get("holding")),
            "retest": bool(brk.get("retest")),
            "beyond_atr": brk.get("beyond_atr"),
            "pillars": scored.get("pillars") or {},
            "pillars_met": scored.get("pillars_met", 0),
            "score": scored.get("score", 0),
            "verdict": scored.get("verdict"),
            "notes": scored.get("notes") or [],
            "sr_levels": classify_sr_levels(klines, last, "15m") if isinstance(klines, list) else _empty_sr_levels("15m"),
        })
    except Exception as e:
        print(f"Vol breakout enrich failed for {symbol}: {e}")
        row["state"] = "NONE"
        row["sr_levels"] = _empty_sr_levels("15m")
    return row

@app.get("/api/vol-breakout-scan")
def get_vol_breakout_scan():
    global VOL_BREAKOUT_SCAN_CACHE
    from concurrent.futures import ThreadPoolExecutor, as_completed

    now = datetime.utcnow()
    cached = VOL_BREAKOUT_SCAN_CACHE.get("result")
    cached_at = VOL_BREAKOUT_SCAN_CACHE.get("timestamp")
    if cached and cached_at and (now - cached_at).total_seconds() < 60:
        return cached

    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    }
    try:
        tickers = _http_json("https://fapi.binance.com/fapi/v1/ticker/24hr", headers, 10)
    except Exception as e:
        print(f"Error fetching vol breakout universe: {e}")
        raise HTTPException(status_code=502, detail="No se pudo leer el universo de Binance futures")

    universe = []
    if isinstance(tickers, list):
        for item in tickers:
            symbol = item.get("symbol") or ""
            if not symbol.endswith("USDT") or "_" in symbol:
                continue
            try:
                chg = float(item.get("priceChangePercent") or 0.0)
                quote = float(item.get("quoteVolume") or 0.0)
                last = float(item.get("lastPrice") or 0.0)
            except (TypeError, ValueError):
                continue
            if last <= 0 or quote < 8_000_000:
                continue
            universe.append({
                "coin": symbol[:-4],
                "symbol": symbol,
                "last_price": last,
                "price_change_percent": round(chg, 2),
                "quote_volume": round(quote, 2),
                "state": "NONE",
            })

    ranked = sorted(universe, key=lambda r: -r["quote_volume"])[:100]
    enriched = []
    with ThreadPoolExecutor(max_workers=8) as pool:
        futs = {pool.submit(_enrich_vol_breakout_row, dict(row), headers): row["symbol"] for row in ranked}
        for fut in as_completed(futs):
            try:
                enriched.append(fut.result())
            except Exception as e:
                print(f"Vol breakout scan failed for {futs[fut]}: {e}")

    order = {"CONFIRMADA": 0, "EN_CURSO": 1, "PARCIAL": 2, "ABSORCION": 3, "FALLIDA": 4}
    items = sorted(
        [r for r in enriched if r.get("state") in order],
        key=lambda r: (order[r["state"]], -int(r.get("score") or 0)),
    )[:30]
    result = {
        "updated_at": int(time.time() * 1000),
        "count": len(universe),
        "scanned": len(enriched),
        "items": items,
    }
    VOL_BREAKOUT_SCAN_CACHE = {"timestamp": now, "result": result}
    return result

ALPHA_LIST_URL = "https://www.binance.com/bapi/defi/v1/public/wallet-direct/buw/wallet/cex/alpha/all/token/list"
ALPHA_TRADE_URL = "https://www.binance.com/bapi/defi/v1/public/alpha-trade"

def _alpha_num(val) -> float:
    try:
        return float(val or 0.0)
    except (TypeError, ValueError):
        return 0.0

def _alpha_px(val: float) -> float:
    return float(f"{val:.6g}") if val else 0.0

def classify_alpha_setup(klines: list, last_price: float, meta: dict, btc_regime: str = "MIXED") -> Optional[dict]:
    """Lectura de compra en Binance Alpha (contado) sobre velas 1h."""
    if not isinstance(klines, list) or len(klines) < 60 or last_price <= 0:
        return None
    closed = klines[:-1]
    day = closed[-24:]
    book_vol = sum(_alpha_num(k[7]) for k in day)
    empty_bars = sum(1 for k in day if _alpha_num(k[5]) <= 0)
    # Sin actividad en el libro de Alpha las velas no sirven para leer estructura.
    if book_vol < 20_000 or empty_bars > 6:
        return None

    closes = [_alpha_num(k[4]) for k in klines]
    atr = calculate_atr(closed, 14) or last_price * 0.02
    ema10 = calculate_ema(closes, 10)
    ema20 = calculate_ema(closes, 20)
    ema50 = calculate_ema(closes, 50)
    ema200 = calculate_ema(closes, 200) if len(closes) >= 200 else None
    rsi = calculate_rsi(closes, 14)

    vols = [_alpha_num(k[7]) for k in closed]
    # Tres horas contra las 24 previas: una sola vela de Alpha es muy ruidosa.
    base_vols = vols[-27:-3]
    avg_vol = sum(base_vols) / len(base_vols) if base_vols else 0.0
    vol_ratio = (sum(vols[-3:]) / 3) / avg_vol if avg_vol > 0 else 1.0
    chg_4h = ((last_price - closes[-5]) / closes[-5]) * 100 if closes[-5] > 0 else 0.0
    chg_24h = _alpha_num(meta.get("price_change_percent"))
    dist_20 = (last_price - ema20) / atr if atr > 0 else 0.0

    prior = closed[-27:-3]
    prior_high = max(_alpha_num(k[2]) for k in prior)
    prior_low = min(_alpha_num(k[3]) for k in prior)
    last_close = _alpha_num(closed[-1][4])
    breakout = "UP" if last_close > prior_high and last_price > prior_high else (
        "DOWN" if last_close < prior_low and last_price < prior_low else "NONE"
    )

    chain_vol = _alpha_num(meta.get("quote_volume"))
    mcap = _alpha_num(meta.get("market_cap"))
    liquidity = _alpha_num(meta.get("liquidity"))
    range_pct = _alpha_num(meta.get("range_pct_24h"))
    inflated = (
        (chain_vol > 0 and book_vol > chain_vol * 5)
        or (mcap > 0 and chain_vol > mcap * 3 and range_pct < 5)
    )

    cross = classify_ema_cross(closes, last_price) if len(closes) >= 210 else {"event": "NONE", "bars_ago": None}
    cross_event = cross.get("event") if cross.get("bars_ago") is not None and cross["bars_ago"] <= 12 else "NONE"
    if ema200:
        if cross_event == "GOLDEN" and ema10 <= max(ema20, ema50, ema200):
            cross_event = "NONE"
        elif cross_event == "DEATH" and ema10 >= min(ema20, ema50, ema200):
            cross_event = "NONE"

    if last_price > ema20 > ema50:
        trend = "ALCISTA"
    elif last_price < ema20 < ema50:
        trend = "BAJISTA"
    else:
        trend = "MIXTA"

    score = 40.0
    notes = []
    if trend == "ALCISTA":
        score += 15
        notes.append("precio > EMA 20 > EMA 50")
    elif trend == "BAJISTA":
        score -= 15
        notes.append("precio < EMA 20 < EMA 50")
    if ema10 > ema20:
        score += 5
    if ema200:
        score += 5 if last_price > ema200 else -5

    if 1.0 <= chg_4h <= 10.0:
        score += 8
        notes.append(f"sube {chg_4h:.1f}% en 4h")
    elif chg_4h < -3.0:
        score -= 8
        notes.append(f"cae {abs(chg_4h):.1f}% en 4h")

    if 50 <= rsi <= 68:
        score += 8
    elif rsi < 35:
        score -= 8
        notes.append("RSI débil")

    if inflated:
        score -= 8
        notes.append("volumen inflado (posible farming)")
    elif vol_ratio >= 1.5 and chg_4h > 0 and trend != "BAJISTA":
        score += 10
        notes.append(f"volumen ×{vol_ratio:.1f}")
    elif vol_ratio < 0.5:
        score -= 5
        notes.append("volumen apagado")

    if breakout == "UP":
        score += 10
        notes.append("rompió máximo de 24h")
    elif breakout == "DOWN":
        score -= 10
        notes.append("perdió mínimo de 24h")

    if cross_event == "GOLDEN":
        score += 8
        notes.append("EMA 10 cruzó sobre todas")
    elif cross_event == "DEATH":
        score -= 8
        notes.append("EMA 10 cruzó bajo todas")

    if liquidity >= 1_000_000:
        score += 5
    elif liquidity < 400_000:
        score -= 5
        notes.append("liquidez baja")

    oi = meta.get("oi_change_1h")
    if oi is not None and oi >= 1.0 and chg_4h > 0:
        score += 5
        notes.append("OI de futuros subiendo")

    if btc_regime == "RISK_ON":
        score += 5
    elif btc_regime == "RISK_OFF":
        score -= 8
        notes.append("BTC en contra")

    stretched = rsi >= 75 or chg_24h >= 40 or chg_4h >= 15 or dist_20 >= 2.5
    if stretched and trend != "BAJISTA":
        score = min(score - 15, 60)
        state = "ESTIRADO"
        verdict = "Ya subió demasiado. Espera un retroceso hacia EMA 20 o el soporte antes de comprar."
    elif trend == "BAJISTA" or score < 35:
        state = "DEBIL"
        verdict = "Estructura débil. En Alpha solo se compra al contado, así que conviene quedarse fuera."
    elif (
        score >= 65
        and (trend == "ALCISTA" or (breakout == "UP" and vol_ratio >= 1.5))
        and chg_4h > 0
        and vol_ratio >= 0.8
        and not inflated
    ):
        state = "IMPULSO"
        verdict = (
            "Tendencia alcista con impulso y sin estiramiento excesivo. Vigila la resistencia como objetivo."
            if trend == "ALCISTA"
            else "Rompió el máximo de 24h con volumen. Vigila que se sostenga y la siguiente resistencia."
        )
    else:
        state = "VIGILAR"
        verdict = "Señales mixtas. Espera confirmación sobre EMA 20 con volumen."

    return {
        "state": state,
        "score": max(0, min(100, int(round(score)))),
        "verdict": verdict,
        "notes": notes[:5],
        "trend": trend,
        "rsi": round(rsi, 1),
        "ema10": _alpha_px(ema10),
        "ema20": _alpha_px(ema20),
        "ema50": _alpha_px(ema50),
        "ema200": _alpha_px(ema200) if ema200 else None,
        "dist_ema20_atr": round(dist_20, 2),
        "atr_pct": round(atr / last_price * 100, 2),
        "change_4h_pct": round(chg_4h, 2),
        "vol_ratio_3h": round(vol_ratio, 2),
        "book_volume_24h": round(book_vol, 2),
        "inflated_volume": inflated,
        "breakout": breakout,
        "cross_event": cross_event,
        "cross_bars_ago": cross.get("bars_ago") if cross_event != "NONE" else None,
        "sr_levels": classify_sr_levels(klines, last_price, "1h"),
    }

def _enrich_alpha_row(row: dict, headers: dict, btc_regime: str) -> Optional[dict]:
    symbol = row["symbol"]
    try:
        resp = _http_json(f"{ALPHA_TRADE_URL}/klines?symbol={symbol}&interval=1h&limit=250", headers, 8)
        klines = resp.get("data") if isinstance(resp, dict) else None
        if not isinstance(klines, list) or len(klines) < 60:
            return None
        perp = row.get("perp_symbol")
        if perp:
            try:
                oi = _http_json(
                    f"https://fapi.binance.com/futures/data/openInterestHist?symbol={perp}&period=5m&limit=13",
                    headers,
                    5,
                )
                if isinstance(oi, list) and len(oi) >= 2:
                    a = _alpha_num(oi[0].get("sumOpenInterest"))
                    b = _alpha_num(oi[-1].get("sumOpenInterest"))
                    if a > 0:
                        row["oi_change_1h"] = round(((b - a) / a) * 100.0, 2)
            except Exception:
                pass
        setup = classify_alpha_setup(klines, row["last_price"], row, btc_regime)
        if not setup:
            return None
        row.update(setup)
        return row
    except Exception as e:
        print(f"Alpha enrich failed for {symbol}: {e}")
        return None

@app.get("/api/alpha-scan")
def get_alpha_scan():
    global ALPHA_SCAN_CACHE
    from concurrent.futures import ThreadPoolExecutor, as_completed

    now = datetime.utcnow()
    cached = ALPHA_SCAN_CACHE.get("result")
    cached_at = ALPHA_SCAN_CACHE.get("timestamp")
    if cached and cached_at and (now - cached_at).total_seconds() < 120:
        return cached

    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    }
    try:
        tokens = (_http_json(ALPHA_LIST_URL, headers, 12) or {}).get("data")
        info = (_http_json(f"{ALPHA_TRADE_URL}/get-exchange-info", headers, 12) or {}).get("data") or {}
    except Exception as e:
        print(f"Error fetching Alpha universe: {e}")
        raise HTTPException(status_code=502, detail="No se pudo leer el universo de Binance Alpha")
    if not isinstance(tokens, list):
        raise HTTPException(status_code=502, detail="No se pudo leer el universo de Binance Alpha")

    pairs = {s.get("symbol") for s in info.get("symbols") or [] if s.get("status") == "TRADING"}

    perps = {}
    try:
        premium = _http_json("https://fapi.binance.com/fapi/v1/premiumIndex", headers, 10)
        if isinstance(premium, list):
            perps = {p.get("symbol"): p for p in premium if p.get("symbol")}
    except Exception as e:
        print(f"Alpha scan premium error: {e}")

    btc_market = classify_btc_market([])
    try:
        btc_k = _http_json("https://fapi.binance.com/fapi/v1/klines?symbol=BTCUSDT&interval=1h&limit=100", headers, 8)
        btc_market = classify_btc_market([float(k[4]) for k in btc_k])
    except Exception as e:
        print(f"Alpha scan BTC error: {e}")
    btc_regime = btc_market.get("regime") or "MIXED"

    universe = []
    for t in tokens:
        if t.get("offline") or t.get("offsell") or t.get("fullyDelisted") or t.get("stockState"):
            continue
        alpha_id = t.get("alphaId")
        symbol = next((f"{alpha_id}{q}" for q in ("USDT", "USDC") if f"{alpha_id}{q}" in pairs), None)
        if not alpha_id or not symbol:
            continue
        last = _alpha_num(t.get("price"))
        vol = _alpha_num(t.get("volume24h"))
        liq = _alpha_num(t.get("liquidity"))
        if last <= 0 or vol < 500_000 or liq < 200_000:
            continue
        high = _alpha_num(t.get("priceHigh24h"))
        low = _alpha_num(t.get("priceLow24h"))
        coin = str(t.get("symbol") or alpha_id)

        # Solo enlaza futuros si el precio coincide: evita confundir tickers iguales.
        perp_symbol, funding = None, None
        base = str(t.get("cexCoinName") or coin).upper()
        for cand, mult in ((f"{base}USDT", 1), (f"1000{base}USDT", 1000)):
            p = perps.get(cand)
            mark = _alpha_num(p.get("markPrice")) / mult if p else 0.0
            if mark > 0 and abs(mark - last) / last <= 0.08:
                perp_symbol, funding = cand, _alpha_num(p.get("lastFundingRate"))
                break

        universe.append({
            "coin": coin,
            "name": t.get("name") or coin,
            "symbol": symbol,
            "alpha_id": alpha_id,
            "chain": t.get("chainName") or "",
            "last_price": _alpha_px(last),
            "price_change_percent": round(_alpha_num(t.get("percentChange24h")), 2),
            "range_pct_24h": round((high - low) / last * 100, 2) if high > low > 0 else 0.0,
            "quote_volume": round(vol, 2),
            "liquidity": round(liq, 2),
            "market_cap": round(_alpha_num(t.get("marketCap")), 2),
            "holders": int(_alpha_num(t.get("holders"))),
            "listed_cex": bool(t.get("listingCex")),
            "points_multiplier": int(_alpha_num(t.get("mulPoint")) or 1),
            "perp_symbol": perp_symbol,
            "perp_coin": perp_symbol[:-4] if perp_symbol else None,
            "funding_rate": funding,
            "oi_change_1h": None,
        })

    ranked = sorted(universe, key=lambda r: -r["quote_volume"])[:60]
    items = []
    with ThreadPoolExecutor(max_workers=8) as pool:
        futs = {pool.submit(_enrich_alpha_row, dict(row), headers, btc_regime): row["symbol"] for row in ranked}
        for fut in as_completed(futs):
            res = fut.result()
            if res:
                items.append(res)

    order = {"IMPULSO": 0, "VIGILAR": 1, "ESTIRADO": 2, "DEBIL": 3}
    items.sort(key=lambda r: (order.get(r["state"], 9), -r["score"]))
    result = {
        "updated_at": int(time.time() * 1000),
        "count": len(universe),
        "scanned": len(ranked),
        "btc_regime": btc_regime,
        "items": items,
    }
    if items:
        ALPHA_SCAN_CACHE = {"timestamp": now, "result": result}
    return result

SPOT_EXCLUDED_BASES = {
    "USDC", "FDUSD", "TUSD", "USDP", "BUSD", "DAI", "USD1", "RLUSD", "RWUSD", "XUSD", "USDE", "USDS",
    "PYUSD", "USD0", "FRAX", "U", "BFUSD", "EUR", "EURI", "AEUR", "EURC", "GBP", "TRY", "BRL",
    "WBTC", "WBETH", "BNSOL",
}

def _spot_crypto_pairs(headers: dict) -> set:
    """Pares USDT activos en spot, sin stablecoins ni acciones tokenizadas (TRD_GRP_261)."""
    if SPOT_PAIRS_CACHE["pairs"] and time.time() - SPOT_PAIRS_CACHE["timestamp"] < 3600:
        return SPOT_PAIRS_CACHE["pairs"]
    info = _http_json(
        "https://api.binance.com/api/v3/exchangeInfo?permissions=SPOT&symbolStatus=TRADING",
        headers,
        15,
    )
    pairs = set()
    for s in (info or {}).get("symbols") or []:
        if s.get("quoteAsset") != "USDT" or s.get("status") != "TRADING":
            continue
        base = s.get("baseAsset") or ""
        if base in SPOT_EXCLUDED_BASES:
            continue
        if any("TRD_GRP_261" in group for group in s.get("permissionSets") or []):
            continue
        pairs.add(s["symbol"])
    if pairs:
        SPOT_PAIRS_CACHE.update(timestamp=time.time(), pairs=pairs)
    return pairs

def classify_spot_setup(klines: list, last_price: float, meta: dict, btc: dict, btc_closes: list) -> Optional[dict]:
    """Lectura de compra en Binance Spot sobre velas 1h."""
    if not isinstance(klines, list) or len(klines) < 60 or last_price <= 0:
        return None
    closed = klines[:-1]
    closes = [_alpha_num(k[4]) for k in klines]
    atr = calculate_atr(closed, 14) or last_price * 0.01
    ema10 = calculate_ema(closes, 10)
    ema20 = calculate_ema(closes, 20)
    ema50 = calculate_ema(closes, 50)
    ema200 = calculate_ema(closes, 200) if len(closes) >= 200 else None
    rsi = calculate_rsi(closes, 14)

    vols = [_alpha_num(k[7]) for k in closed]
    base_vols = vols[-26:-2]
    avg_vol = sum(base_vols) / len(base_vols) if base_vols else 0.0
    vol_ratio = (sum(vols[-2:]) / 2) / avg_vol if avg_vol > 0 else 1.0

    recent = closed[-3:]
    tot3 = sum(_alpha_num(k[7]) for k in recent)
    buy3 = sum(_alpha_num(k[10]) for k in recent)
    taker_buy = buy3 / tot3 * 100 if tot3 > 0 else 50.0

    chg_4h = ((last_price - closes[-5]) / closes[-5]) * 100 if closes[-5] > 0 else 0.0
    chg_24h = _alpha_num(meta.get("price_change_percent"))
    dist_20 = (last_price - ema20) / atr if atr > 0 else 0.0

    prior = closed[-27:-3]
    prior_high = max(_alpha_num(k[2]) for k in prior)
    prior_low = min(_alpha_num(k[3]) for k in prior)
    last_close = _alpha_num(closed[-1][4])
    breakout = "UP" if last_close > prior_high and last_price > prior_high else (
        "DOWN" if last_close < prior_low and last_price < prior_low else "NONE"
    )

    cross_event, cross_ago = "NONE", None
    if len(closes) >= 210 and ema200:
        cross = classify_ema_cross(closes, last_price)
        ev, ago = cross.get("event"), cross.get("bars_ago")
        if ago is not None and ago <= 12:
            if (ev == "GOLDEN" and ema10 > max(ema20, ema50, ema200)) or (ev == "DEATH" and ema10 < min(ema20, ema50, ema200)):
                cross_event, cross_ago = ev, ago

    if last_price > ema20 > ema50:
        trend = "ALCISTA"
    elif last_price < ema20 < ema50:
        trend = "BAJISTA"
    else:
        trend = "MIXTA"

    is_btc = meta.get("coin") == "BTC"
    tide = score_btc_tide(btc, btc_closes, closes, "LONG", is_btc)
    rel_btc = None
    if not is_btc and len(btc_closes) > 24 and btc_closes[-25] > 0 and closes[-25] > 0:
        rel_btc = round((closes[-1] / closes[-25] - btc_closes[-1] / btc_closes[-25]) * 100, 2)

    score = 40.0
    notes = []
    if trend == "ALCISTA":
        score += 15
        notes.append("precio > EMA 20 > EMA 50")
    elif trend == "BAJISTA":
        score -= 15
        notes.append("precio < EMA 20 < EMA 50")
    if ema10 > ema20:
        score += 5
    if ema200:
        score += 5 if last_price > ema200 else -5

    if chg_4h >= 0.5 and chg_4h < 8:
        score += 6
        notes.append(f"sube {chg_4h:.1f}% en 4h")
    elif chg_4h <= -2.0:
        score -= 8
        notes.append(f"cae {abs(chg_4h):.1f}% en 4h")

    if 50 <= rsi <= 68:
        score += 6
    elif rsi < 35:
        score -= 8
        notes.append("RSI débil")

    if taker_buy >= 53:
        score += 8
        notes.append(f"compradores {taker_buy:.0f}%")
    elif taker_buy <= 47:
        score -= 6
        notes.append(f"vendedores {100 - taker_buy:.0f}%")

    if vol_ratio >= 1.4 and chg_4h > 0 and trend != "BAJISTA":
        score += 8
        notes.append(f"volumen ×{vol_ratio:.1f}")
    elif vol_ratio < 0.5:
        score -= 4
        notes.append("volumen apagado")

    if breakout == "UP":
        score += 8
        notes.append("rompió máximo de 24h")
    elif breakout == "DOWN":
        score -= 8
        notes.append("perdió mínimo de 24h")

    if cross_event == "GOLDEN":
        score += 8
        notes.append("EMA 10 cruzó sobre todas")
    elif cross_event == "DEATH":
        score -= 8
        notes.append("EMA 10 cruzó bajo todas")

    if rel_btc is not None:
        if rel_btc >= 3:
            score += 5
            notes.append(f"{rel_btc:+.1f}% vs BTC")
        elif rel_btc <= -3:
            score -= 5
            notes.append(f"{rel_btc:+.1f}% vs BTC")

    tide_score = _alpha_num(tide.get("score")) if tide.get("score") is not None else 50.0
    score += (tide_score - 50) * 0.2
    if tide_score <= 35 and not is_btc:
        notes.append("BTC en contra")

    oi = meta.get("oi_change_1h")
    if oi is not None and oi >= 1.0 and chg_4h > 0:
        score += 4
        notes.append("OI de futuros subiendo")

    stretched = rsi >= 72 or chg_24h >= 20 or chg_4h >= 8 or dist_20 >= 2.2
    if stretched and trend != "BAJISTA":
        score = min(score - 12, 60)
        state = "ESTIRADO"
        verdict = "Ya está lejos de su media. Mejor esperar un retroceso hacia EMA 20 o el soporte."
    elif trend == "BAJISTA" or score < 35:
        state = "DEBIL"
        verdict = "Estructura débil para comprar en spot. Conviene esperar a que recupere EMA 50."
    elif score >= 65 and (trend == "ALCISTA" or (breakout == "UP" and vol_ratio >= 1.4)) and chg_4h > 0 and taker_buy > 47 and vol_ratio >= 0.8:
        state = "IMPULSO"
        verdict = (
            "Tendencia alcista con impulso y sin estiramiento excesivo. Vigila la resistencia como objetivo."
            if trend == "ALCISTA"
            else "Rompió el máximo de 24h con volumen. Vigila que se sostenga y la siguiente resistencia."
        )
    else:
        state = "VIGILAR"
        verdict = "Señales mixtas. Espera confirmación sobre EMA 20 con volumen y compradores."

    return {
        "state": state,
        "score": max(0, min(100, int(round(score)))),
        "verdict": verdict,
        "notes": notes[:6],
        "trend": trend,
        "rsi": round(rsi, 1),
        "ema10": _alpha_px(ema10),
        "ema20": _alpha_px(ema20),
        "ema50": _alpha_px(ema50),
        "ema200": _alpha_px(ema200) if ema200 else None,
        "dist_ema20_atr": round(dist_20, 2),
        "atr_pct": round(atr / last_price * 100, 2),
        "change_4h_pct": round(chg_4h, 2),
        "vol_ratio_2h": round(vol_ratio, 2),
        "taker_buy_pct": round(taker_buy, 1),
        "rel_btc_24h": rel_btc,
        "btc_corr": round(tide["corr"], 2) if tide.get("corr") is not None else None,
        "breakout": breakout,
        "cross_event": cross_event,
        "cross_bars_ago": cross_ago,
        "sr_levels": classify_sr_levels(klines, last_price, "1h"),
    }

def _enrich_spot_row(row: dict, headers: dict, btc: dict, btc_closes: list) -> Optional[dict]:
    symbol = row["symbol"]
    try:
        klines = _http_json(
            f"https://api.binance.com/api/v3/klines?symbol={urllib.parse.quote(symbol)}&interval=1h&limit=250",
            headers,
            8,
        )
        if not isinstance(klines, list) or len(klines) < 60:
            return None
        perp = row.get("perp_symbol")
        if perp:
            try:
                oi = _http_json(
                    f"https://fapi.binance.com/futures/data/openInterestHist?symbol={urllib.parse.quote(perp)}&period=5m&limit=13",
                    headers,
                    5,
                )
                if isinstance(oi, list) and len(oi) >= 2:
                    a = _alpha_num(oi[0].get("sumOpenInterest"))
                    b = _alpha_num(oi[-1].get("sumOpenInterest"))
                    if a > 0:
                        row["oi_change_1h"] = round(((b - a) / a) * 100.0, 2)
            except Exception:
                pass
        setup = classify_spot_setup(klines, row["last_price"], row, btc, btc_closes)
        if not setup:
            return None
        row.update(setup)
        return row
    except Exception as e:
        print(f"Spot enrich failed for {symbol}: {e}")
        return None

@app.get("/api/spot-scan")
def get_spot_scan():
    global SPOT_SCAN_CACHE
    from concurrent.futures import ThreadPoolExecutor, as_completed

    now = datetime.utcnow()
    cached = SPOT_SCAN_CACHE.get("result")
    cached_at = SPOT_SCAN_CACHE.get("timestamp")
    if cached and cached_at and (now - cached_at).total_seconds() < 120:
        return cached

    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    }
    try:
        tickers = _http_json("https://api.binance.com/api/v3/ticker/24hr", headers, 12)
        pairs = _spot_crypto_pairs(headers)
    except Exception as e:
        print(f"Error fetching Spot universe: {e}")
        raise HTTPException(status_code=502, detail="No se pudo leer el universo de Binance Spot")
    if not isinstance(tickers, list) or not pairs:
        raise HTTPException(status_code=502, detail="No se pudo leer el universo de Binance Spot")

    perps = {}
    try:
        premium = _http_json("https://fapi.binance.com/fapi/v1/premiumIndex", headers, 10)
        if isinstance(premium, list):
            perps = {p.get("symbol"): p for p in premium if p.get("symbol")}
    except Exception as e:
        print(f"Spot scan premium error: {e}")

    btc_closes = []
    try:
        btc_k = _http_json("https://api.binance.com/api/v3/klines?symbol=BTCUSDT&interval=1h&limit=100", headers, 8)
        btc_closes = [float(k[4]) for k in btc_k]
    except Exception as e:
        print(f"Spot scan BTC error: {e}")
    btc = classify_btc_market(btc_closes)

    universe = []
    for t in tickers:
        symbol = t.get("symbol")
        if symbol not in pairs:
            continue
        last = _alpha_num(t.get("lastPrice"))
        vol = _alpha_num(t.get("quoteVolume"))
        if last <= 0 or vol < 2_000_000:
            continue
        high, low = _alpha_num(t.get("highPrice")), _alpha_num(t.get("lowPrice"))
        range_pct = (high - low) / last * 100 if high > low > 0 else 0.0
        # Stablecoins nuevas que no estén en la lista.
        if 0.97 <= last <= 1.03 and range_pct < 0.8:
            continue
        coin = symbol[:-4]
        perp_symbol, funding = None, None
        for cand, mult in ((f"{coin}USDT", 1), (f"1000{coin}USDT", 1000)):
            p = perps.get(cand)
            mark = _alpha_num(p.get("markPrice")) / mult if p else 0.0
            if mark > 0 and abs(mark - last) / last <= 0.05:
                perp_symbol, funding = cand, _alpha_num(p.get("lastFundingRate"))
                break
        universe.append({
            "coin": coin,
            "symbol": symbol,
            "last_price": _alpha_px(last),
            "price_change_percent": round(_alpha_num(t.get("priceChangePercent")), 2),
            "range_pct_24h": round(range_pct, 2),
            "quote_volume": round(vol, 2),
            "perp_symbol": perp_symbol,
            "perp_coin": perp_symbol[:-4] if perp_symbol else None,
            "funding_rate": funding,
            "oi_change_1h": None,
        })

    ranked = sorted(universe, key=lambda r: -r["quote_volume"])[:80]
    items = []
    with ThreadPoolExecutor(max_workers=8) as pool:
        futs = [pool.submit(_enrich_spot_row, dict(row), headers, btc, btc_closes) for row in ranked]
        for fut in as_completed(futs):
            res = fut.result()
            if res:
                items.append(res)

    order = {"IMPULSO": 0, "VIGILAR": 1, "ESTIRADO": 2, "DEBIL": 3}
    items.sort(key=lambda r: (order.get(r["state"], 9), -r["score"]))
    result = {
        "updated_at": int(time.time() * 1000),
        "count": len(universe),
        "scanned": len(ranked),
        "btc_regime": btc.get("regime") or "MIXED",
        "items": items,
    }
    if items:
        SPOT_SCAN_CACHE = {"timestamp": now, "result": result}
    return result

def _enrich_scalp_row(row: dict, headers: dict) -> dict:
    symbol = row["symbol"]
    try:
        klines = _http_json(
            f"https://fapi.binance.com/fapi/v1/klines?symbol={symbol}&interval=5m&limit=48",
            headers,
            6,
        )
        scalp = classify_scalp_setup(klines, float(row.get("last_price") or 0.0), float(row.get("funding_rate") or 0.0))
        row.update({
            "setup": scalp.get("setup"),
            "side": scalp.get("side"),
            "score": scalp.get("score"),
            "ema9": scalp.get("ema9"),
            "ema21": scalp.get("ema21"),
            "rsi": scalp.get("rsi"),
            "atr": scalp.get("atr"),
            "dist_9_atr": scalp.get("dist_9_atr"),
            "vol_ratio": scalp.get("vol_ratio"),
            "flow": scalp.get("flow"),
            "entry": scalp.get("entry"),
            "sl": scalp.get("sl"),
            "tp": scalp.get("tp"),
            "hold_mins": scalp.get("hold_mins"),
            "order_type": scalp.get("order_type"),
            "verdict": scalp.get("verdict"),
            "notes": scalp.get("notes") or [],
            "window": scalp.get("window"),
            "hunt": scalp.get("hunt"),
            "window_label": scalp.get("window_label"),
            "path": scalp.get("path"),
            "path_label": scalp.get("path_label"),
            "invalidation": scalp.get("invalidation"),
            "sr_levels": classify_sr_levels(
                klines if isinstance(klines, list) else [],
                float(row.get("last_price") or 0.0),
                "5m",
            ),
        })
    except Exception as e:
        print(f"Scalp enrich failed for {symbol}: {e}")
        row["setup"] = "NO"
        row["side"] = "NONE"
        row["score"] = 0
        row["sr_levels"] = _empty_sr_levels("5m")
    return row

@app.get("/api/scalp-scan")
def get_scalp_scan():
    global SCALP_SCAN_CACHE
    from concurrent.futures import ThreadPoolExecutor, as_completed

    now = datetime.utcnow()
    cached = SCALP_SCAN_CACHE.get("result")
    cached_at = SCALP_SCAN_CACHE.get("timestamp")
    if cached and cached_at and (now - cached_at).total_seconds() < 25:
        return cached

    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    }
    try:
        tickers = _http_json("https://fapi.binance.com/fapi/v1/ticker/24hr", headers, 10)
        premium = _http_json("https://fapi.binance.com/fapi/v1/premiumIndex", headers, 10)
    except Exception as e:
        print(f"Error fetching scalp scan universe: {e}")
        raise HTTPException(status_code=502, detail="No se pudo leer el universo de Binance futures")

    funding_by_symbol = {}
    if isinstance(premium, list):
        for item in premium:
            symbol = item.get("symbol")
            if symbol:
                try:
                    funding_by_symbol[symbol] = float(item.get("lastFundingRate") or 0.0)
                except (TypeError, ValueError):
                    continue

    universe = []
    if isinstance(tickers, list):
        for item in tickers:
            symbol = item.get("symbol") or ""
            if not symbol.endswith("USDT") or "_" in symbol:
                continue
            try:
                chg = float(item.get("priceChangePercent") or 0.0)
                quote = float(item.get("quoteVolume") or 0.0)
                last = float(item.get("lastPrice") or 0.0)
            except (TypeError, ValueError):
                continue
            if last <= 0 or quote < 40_000_000 or abs(chg) > 12:
                continue
            universe.append({
                "coin": symbol[:-4],
                "symbol": symbol,
                "last_price": last,
                "price_change_percent": round(chg, 2),
                "quote_volume": round(quote, 2),
                "funding_rate": funding_by_symbol.get(symbol, 0.0),
                "setup": "NO",
                "side": "NONE",
                "score": 0,
            })

    ranked = sorted(universe, key=lambda r: -r["quote_volume"])[:20]
    enriched = []
    with ThreadPoolExecutor(max_workers=8) as pool:
        futs = {pool.submit(_enrich_scalp_row, dict(row), headers): row["symbol"] for row in ranked}
        for fut in as_completed(futs):
            try:
                enriched.append(fut.result())
            except Exception as e:
                print(f"Scalp scan failed for {futs[fut]}: {e}")

    playable = [r for r in enriched if r.get("setup") in ("GO", "WAIT") and r.get("side") in ("LONG", "SHORT")]
    items = sorted(
        playable,
        key=lambda r: (1 if r.get("setup") == "GO" else 0, r.get("score", 0)),
        reverse=True,
    )[:12]
    liq = classify_liquidity_window()
    result = {
        "updated_at": int(time.time() * 1000),
        "count": len(universe),
        "scanned": len(enriched),
        "items": items,
        "window": liq.get("window"),
        "hunt": bool(liq.get("hunt")),
        "window_label": liq.get("label"),
    }
    SCALP_SCAN_CACHE = {"timestamp": now, "result": result}
    return result

@app.get("/api/scalp-watch")
def get_scalp_watch(coin: str):
    coin_clean = re.sub(r"[^\w]", "", coin or "").upper()
    if coin_clean.endswith("USDT"):
        coin_clean = coin_clean[:-4]
    if not coin_clean:
        raise HTTPException(status_code=400, detail="Moneda no válida")
    symbol = f"{coin_clean}USDT"
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    }
    last = 0.0
    change = 0.0
    try:
        ticker = _http_json(f"https://fapi.binance.com/fapi/v1/ticker/24hr?symbol={symbol}", headers, 6)
        if isinstance(ticker, dict):
            last = float(ticker.get("lastPrice") or 0.0)
            change = float(ticker.get("priceChangePercent") or 0.0)
    except Exception as e:
        print(f"Scalp watch ticker failed for {symbol}: {e}")
        raise HTTPException(status_code=404, detail=f"No hay perpetuo {symbol} en Binance")
    if last <= 0:
        raise HTTPException(status_code=404, detail=f"No hay perpetuo {symbol} en Binance")
    funding = 0.0
    try:
        prem = _http_json(f"https://fapi.binance.com/fapi/v1/premiumIndex?symbol={symbol}", headers, 5)
        if isinstance(prem, dict):
            funding = float(prem.get("lastFundingRate") or 0.0)
    except Exception:
        pass
    klines = []
    klines_1m = []
    try:
        klines = _http_json(
            f"https://fapi.binance.com/fapi/v1/klines?symbol={symbol}&interval=5m&limit=48",
            headers,
            6,
        )
    except Exception as e:
        print(f"Scalp watch klines failed for {symbol}: {e}")
    try:
        klines_1m = _http_json(
            f"https://fapi.binance.com/fapi/v1/klines?symbol={symbol}&interval=1m&limit=60",
            headers,
            6,
        )
    except Exception as e:
        print(f"Scalp watch 1m klines failed for {symbol}: {e}")
    scalp = classify_scalp_setup(klines if isinstance(klines, list) else [], last, funding)
    sess = session_structure_from_klines(klines if isinstance(klines, list) else [])
    magnets = [
        ("PDH", sess.get("pdh")),
        ("PDL", sess.get("pdl")),
        ("VWAP", sess.get("vwap")),
    ]
    ema9 = scalp.get("ema9")
    if ema9:
        magnets.append(("EMA 9", ema9))
    rejection = classify_rejection(
        klines_1m if isinstance(klines_1m, list) else [],
        last,
        magnets,
        atr_ref=float(scalp.get("atr") or 0.0),
    )
    return {
        "coin": coin_clean,
        "symbol": symbol,
        "last_price": last,
        "price_change_percent": round(change, 2),
        "quote_volume": 0.0,
        "funding_rate": funding,
        **scalp,
        "rejection": rejection,
        "sr_levels": classify_sr_levels(klines if isinstance(klines, list) else [], last, "5m"),
    }

COIN_OVERVIEW_CACHE = {}

@app.get("/api/coin-overview")
def get_coin_overview(coin: str):
    from concurrent.futures import ThreadPoolExecutor

    coin_clean = re.sub(r"[^\w]", "", coin or "").upper()
    if coin_clean.endswith("USDT"):
        coin_clean = coin_clean[:-4]
    if not coin_clean:
        raise HTTPException(status_code=400, detail="Moneda no válida")

    cached = COIN_OVERVIEW_CACHE.get(coin_clean)
    if cached and time.time() - cached["ts"] < 20:
        return cached["result"]

    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    }
    ticker = None
    symbol = None
    for cand in (f"{coin_clean}USDT", f"1000{coin_clean}USDT"):
        try:
            t = _http_json(f"https://fapi.binance.com/fapi/v1/ticker/24hr?symbol={cand}", headers, 6)
            if isinstance(t, dict) and float(t.get("lastPrice") or 0) > 0:
                ticker, symbol = t, cand
                break
        except Exception:
            continue
    if not ticker:
        raise HTTPException(status_code=404, detail=f"No hay perpetuo {coin_clean}USDT en Binance")

    perp_coin = symbol[:-4]
    last = float(ticker.get("lastPrice") or 0.0)
    funding = 0.0
    try:
        prem = _http_json(f"https://fapi.binance.com/fapi/v1/premiumIndex?symbol={symbol}", headers, 5)
        if isinstance(prem, dict):
            funding = float(prem.get("lastFundingRate") or 0.0)
    except Exception:
        pass
    base = {
        "coin": perp_coin,
        "symbol": symbol,
        "last_price": last,
        "price_change_percent": round(float(ticker.get("priceChangePercent") or 0.0), 2),
        "quote_volume": round(float(ticker.get("quoteVolume") or 0.0), 2),
        "funding_rate": funding,
    }

    def squeeze_part():
        row = dict(base, base_score=0, vol_ratio_1h=1.0, change_3h_pct=0.0, oi_change_1h=0.0,
                   oi_change_15m=0.0, taker_buy_sell_ratio=1.0, long_short_ratio=1.0,
                   last_hour_green=False, notes=[])
        return _enrich_squeeze_row(row, headers)

    def ribbon_part():
        row = dict(base, vol_ratio_1h=1.0, change_3h_pct=0.0, long_score=0, ribbon_state="NONE",
                   ribbon_bias="WATCH", width_pct=0.0, width_prev_pct=0.0,
                   price_vs_ribbon="INSIDE", verdict="", notes=[])
        out = _enrich_ribbon_row(row, headers)
        out.pop("ema_ribbon", None)
        return out

    def scalp_part():
        return get_scalp_watch(perp_coin)

    jobs = {
        "squeeze": squeeze_part,
        "ribbon": ribbon_part,
        "cross": lambda: _enrich_ema_cross_row(dict(base, event="NONE"), headers),
        "breakout": lambda: _enrich_vol_breakout_row(dict(base, state="NONE"), headers),
        "scalp": scalp_part,
    }
    parts = {}
    with ThreadPoolExecutor(max_workers=5) as pool:
        futs = {name: pool.submit(fn) for name, fn in jobs.items()}
        for name, fut in futs.items():
            try:
                parts[name] = fut.result(timeout=20)
            except Exception as e:
                print(f"Coin overview {name} failed for {symbol}: {e}")
                parts[name] = None

    side = None
    for src in ("scalp", "squeeze"):
        s = (parts.get(src) or {}).get("side")
        if s in ("LONG", "SHORT"):
            side = s
            break
    side = side or ("SHORT" if base["price_change_percent"] < 0 else "LONG")

    viability = None
    try:
        v = compute_viability(perp_coin, side, None, None, "AUTO")
        viability = {
            "direction": side,
            "viability_score": v.get("viability_score"),
            "verdict": v.get("verdict"),
            "verdict_level": v.get("verdict_level"),
            "long_mode": v.get("long_mode"),
            "long_mode_label": v.get("long_mode_label"),
            "sentiment_summary": v.get("sentiment_summary"),
            "breakdown": v.get("breakdown"),
            "btc_correlation": v.get("btc_correlation"),
            "sar_confluence": (v.get("technical_data") or {}).get("sar_confluence"),
            "sr_levels": (v.get("technical_data") or {}).get("sr_levels"),
        }
    except Exception as e:
        print(f"Coin overview viability failed for {symbol}: {e}")

    sr_levels = None
    for src in ("cross", "ribbon", "breakout", "scalp", "squeeze"):
        part = parts.get(src) or {}
        if part.get("sr_levels") and (part["sr_levels"].get("resistance") or part["sr_levels"].get("support")):
            sr_levels = part["sr_levels"]
            break
    if not sr_levels and viability and viability.get("sr_levels"):
        sr_levels = viability["sr_levels"]
    if not sr_levels:
        sr_levels = _empty_sr_levels("1h")

    result = {
        "updated_at": int(time.time() * 1000),
        **base,
        "side": side,
        "squeeze": parts.get("squeeze"),
        "ribbon": parts.get("ribbon"),
        "cross": parts.get("cross"),
        "breakout": parts.get("breakout"),
        "scalp": parts.get("scalp"),
        "viability": viability,
        "sr_levels": sr_levels,
    }
    COIN_OVERVIEW_CACHE[coin_clean] = {"ts": time.time(), "result": result}
    return result

def _usdt_perp_coins() -> set:
    global BINANCE_PERP_COINS_CACHE
    cached = BINANCE_PERP_COINS_CACHE.get("coins")
    cached_at = BINANCE_PERP_COINS_CACHE.get("timestamp")
    now = datetime.utcnow()
    if cached and cached_at and (now - cached_at).total_seconds() < 600:
        return cached
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    }
    coins = set()
    try:
        tickers = _http_json("https://fapi.binance.com/fapi/v1/ticker/24hr", headers, 10)
        if isinstance(tickers, list):
            for item in tickers:
                symbol = item.get("symbol") or ""
                if symbol.endswith("USDT") and "_" not in symbol:
                    coins.add(symbol[:-4])
    except Exception as e:
        print(f"Error fetching USDT perp universe: {e}")
    if coins:
        BINANCE_PERP_COINS_CACHE = {"timestamp": now, "coins": coins}
    return coins

@app.post("/api/square-scan")
async def square_scan(payload: SquareScanRequest):
    text = (payload.text or "").strip()
    if len(text) < 8:
        raise HTTPException(status_code=400, detail="Pega el texto de tu Square (mínimo unas líneas).")

    valid = _usdt_perp_coins()
    extracted = extract_square_mentions(text, valid)
    if not extracted:
        return {
            "count": 0,
            "analyzed": 0,
            "extracted": [],
            "items": [],
            "message": "No encontré tickers de perpetuos USDT en ese texto. Copia posts con $BTC, #SOL o BTCUSDT.",
        }

    top = extracted[:8]
    tasks = [
        asyncio.to_thread(compute_viability, row["coin"], row["direction"], None)
        for row in top
    ]
    results = await asyncio.gather(*tasks, return_exceptions=True)

    items = []
    for row, res in zip(top, results):
        if isinstance(res, Exception) or not res or "viability_score" not in res:
            print(f"Square viability failed for {row['coin']}: {res}")
            continue
        items.append({
            "coin": res.get("coin") or row["coin"],
            "direction": row["direction"],
            "mentions": row["mentions"],
            "snippets": row["snippets"],
            "viability_score": res.get("viability_score"),
            "verdict": res.get("verdict"),
            "sentiment_summary": res.get("sentiment_summary"),
            "last_price": (res.get("market_data") or {}).get("last_price") or 0.0,
            "price_change_percent": (res.get("market_data") or {}).get("price_change_percent") or 0.0,
            "squeeze_risk": ((res.get("short_squeeze_analysis") or {}).get("risk_level")),
        })

    items.sort(key=lambda r: (r.get("viability_score") or 0), reverse=True)
    return {
        "count": len(extracted),
        "analyzed": len(items),
        "extracted": extracted,
        "items": items,
        "message": None,
    }

@app.get("/api/scan")
async def scan_market(db: Session = Depends(get_db)):
    # 1. Fetch unique coins from the 15 most recent signals in the database
    signal_coins = []
    try:
        recent_signals = db.query(Signal).order_by(Signal.date.desc()).limit(15).all()
        # Clean and uppercase signal coins (e.g. BTC, ETH...)
        signal_coins = list(set(s.coin.strip().upper() for s in recent_signals if s.coin))
    except Exception as e:
        print(f"Error fetching signal coins from DB: {e}")

    default_coins = ["BTC", "ETH", "SOL", "BNB", "XRP", "ADA", "AVAX", "DOGE"]
    
    # Merge, filter duplicates, and limit to max 12 unique coins to keep scan fast
    combined = []
    seen = set()
    for coin in default_coins + signal_coins:
        if coin not in seen:
            seen.add(coin)
            combined.append(coin)
            
    coins = combined[:12]
    
    # We want to run compute_viability in parallel threads.
    tasks = []
    for coin in coins:
        tasks.append(asyncio.to_thread(compute_viability, coin, "LONG", None))
        tasks.append(asyncio.to_thread(compute_viability, coin, "SHORT", None))
        
    results = await asyncio.gather(*tasks, return_exceptions=True)
    
    opportunities_list = []
    for res in results:
        if isinstance(res, Exception) or not res or "viability_score" not in res:
            continue
        opportunities_list.append(res)
                
    # Sort opportunities by viability score descending
    sorted_opps = sorted(opportunities_list, key=lambda x: x["viability_score"], reverse=True)
    
    # Send Telegram Bot alerts if viability_score >= 80 and Bot credentials are set
    global ALERTED_COINS
    from datetime import datetime as dt_now, timedelta
    
    if TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID:
        for opp in sorted_opps:
            score = opp["viability_score"]
            coin_name = opp["coin"]
            direction = opp["direction"]
            
            if score >= 80.0:
                cache_key = (coin_name, direction)
                now = dt_now.now()
                should_alert = True
                if cache_key in ALERTED_COINS:
                    last_alert_time = ALERTED_COINS[cache_key]
                    if now - last_alert_time < timedelta(hours=4):
                        should_alert = False
                        
                if should_alert:
                    ALERTED_COINS[cache_key] = now
                    
                    price = opp["market_data"]["last_price"] if opp["market_data"] else 0.0
                    change = opp["market_data"]["price_change_percent"] if opp["market_data"] else 0.0
                    pred = opp["prediction"] if opp.get("prediction") else {}
                    
                    emoji = "🟢 LONG" if direction == "LONG" else "🔴 SHORT"
                    
                    msg = (
                        f"🚨 *ALERTA DE SEÑAL CRYPTO DE ALTA VIABILIDAD* 🚨\n\n"
                        f"🪙 *Activo:* #{coin_name}USDT\n"
                        f"📈 *Sentido:* {emoji}\n"
                        f"🔥 *Viabilidad:* `{score}%` — {opp['verdict']}\n"
                        f"💵 *Precio Actual:* `{price:.4f} USDT` ({'+' if change >= 0 else ''}{change:.2f}% 24h)\n\n"
                    )
                    
                    if pred:
                        msg += (
                            f"📍 *Niveles de Operación:* \n"
                            f"   • *Entrada:* `{pred.get('entry_min', 0.0)}` - `{pred.get('entry_max', 0.0)}` USDT\n"
                            f"   • *TP1:* `{pred.get('tp1', 0.0)}` (Conservador)\n"
                            f"   • *TP2:* `{pred.get('tp2', 0.0)}` (Medio)\n"
                            f"   • *TP3:* `{pred.get('tp3', 0.0)}` (Extendido)\n"
                            f"   • *Stop Loss:* `{pred.get('sl', 0.0)}` USDT\n\n"
                        )
                    
                    msg += "⚠️ _Recuerde gestionar su riesgo adecuadamente y usar apalancamiento moderado._"
                    
                    try:
                        url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
                        post_data = json.dumps({
                            "chat_id": TELEGRAM_CHAT_ID,
                            "text": msg,
                            "parse_mode": "Markdown"
                        }).encode("utf-8")
                        
                        req_alert = urllib.request.Request(
                            url, 
                            data=post_data, 
                            headers={"Content-Type": "application/json"}
                        )
                        with urllib.request.urlopen(req_alert, timeout=5) as resp:
                            resp.read()
                        print(f"[BOT ALERT] Telegram alert sent for {coin_name} {direction} (Score: {score}%)")
                    except Exception as e_bot:
                        print(f"Error sending Telegram Bot Alert for {coin_name}: {e_bot}")
                        
    return [{
        "coin": opp["coin"],
        "direction": opp["direction"],
        "viability_score": opp["viability_score"],
        "sentiment_summary": opp["sentiment_summary"],
        "last_price": opp["market_data"]["last_price"] if opp["market_data"] else 0.0,
        "price_change_percent": opp["market_data"]["price_change_percent"] if opp["market_data"] else 0.0,
        "verdict": opp["verdict"],
        "validity_mins": opp["prediction"]["validity_mins"] if (opp.get("prediction") and opp["prediction"]) else 120
    } for opp in sorted_opps]

@app.get("/api/backtest-optimize")
async def backtest_optimize(db: Session = Depends(get_db)):
    """
    Look-ahead-free backtest & weight optimization:
    - Uses real candle-evaluated labels (SignalEvaluation WIN/LOSS), NOT channel-reported status.
    - Computes technical features strictly from historical 1H klines ending at each signal's timestamp.
    - Uses a chronological 70/30 train/test split so reported accuracy & expectancy are out-of-sample.
    """
    import random
    default_weights = {
        "momentum": 0.25,
        "trend": 0.30,
        "volume": 0.20,
        "volatility": 0.25,
    }
    rows = (
        db.query(Signal, SignalEvaluation)
        .join(SignalEvaluation, Signal.id == SignalEvaluation.signal_id)
        .filter(SignalEvaluation.real_outcome.in_(["WIN", "LOSS"]))
        .order_by(Signal.date.asc())
        .limit(60)
        .all()
    )
    if len(rows) < 10:
        return {
            "status": "error",
            "lookahead_free": True,
            "labels_source": "real_binance_futures_klines",
            "message": f"Se requieren al menos 10 señales con evaluación real en velas (tienes {len(rows)}). Ejecuta POST /api/evaluate-signals primero.",
            "optimal_weights": default_weights,
            "accuracy_percent": 0.0,
            "signals_evaluated": len(rows),
        }

    def _extract_point_in_time_features(sig: Signal, ev: SignalEvaluation):
        sym = normalize_binance_symbol(sig.coin)
        end_ms = int(sig.date.timestamp() * 1000)
        start_ms = end_ms - (24 * 3600 * 1000)
        klines = fetch_binance_futures_klines(sym, "1h", start_ms, end_ms=end_ms, limit=24)
        if not klines or len(klines) < 6:
            return None
        closes = [float(k[4]) for k in klines]
        vols = [float(k[5]) for k in klines]
        c_first, c_last = closes[0], closes[-1]
        if c_first <= 0 or c_last <= 0:
            return None
        ret_24h = ((c_last - c_first) / c_first) * 100.0
        dir_up = (sig.direction or "").upper()
        eff_ret = -ret_24h if dir_up == "SHORT" else ret_24h
        mom_score = max(0.0, min(100.0, 50.0 + eff_ret * 8.0))

        sma12 = sum(closes[-12:]) / min(12, len(closes))
        trend_diff = ((c_last - sma12) / sma12) * 100.0 if sma12 > 0 else 0.0
        eff_trend = -trend_diff if dir_up == "SHORT" else trend_diff
        trend_score = max(0.0, min(100.0, 50.0 + eff_trend * 12.0))

        avg_vol = sum(vols[:-1]) / max(1, len(vols) - 1)
        vol_ratio = (vols[-1] / avg_vol) if avg_vol > 0 else 1.0
        vol_score = max(0.0, min(100.0, 40.0 + vol_ratio * 25.0))

        atr = compute_atr_14(klines) or 0.0
        atr_pct = (atr / c_last) * 100.0 if c_last > 0 else 2.0
        # Moderate volatility (0.8%-2.5%) scores highest; extreme volatility penalized
        volat_score = max(0.0, min(100.0, 85.0 - abs(atr_pct - 1.5) * 20.0))

        return {
            "is_win": ev.real_outcome == "WIN",
            "real_r": float(ev.real_r or 0.0),
            "features": {
                "momentum": round(mom_score, 2),
                "trend": round(trend_score, 2),
                "volume": round(vol_score, 2),
                "volatility": round(volat_score, 2),
            },
        }

    data_points = []
    for sig, ev in rows:
        dp = await asyncio.to_thread(_extract_point_in_time_features, sig, ev)
        if dp is not None:
            data_points.append(dp)

    if len(data_points) < 10:
        return {
            "status": "error",
            "lookahead_free": True,
            "labels_source": "real_binance_futures_klines",
            "message": f"Solo se obtuvieron velas históricas válidas para {len(data_points)} señales (mínimo 10).",
            "optimal_weights": default_weights,
            "accuracy_percent": 0.0,
            "signals_evaluated": len(data_points),
        }

    # Chronological 70% train / 30% out-of-sample test split
    split_idx = max(6, int(len(data_points) * 0.7))
    train_set = data_points[:split_idx]
    test_set = data_points[split_idx:]

    keys = ["momentum", "trend", "volume", "volatility"]
    rng = random.Random(42)
    candidates = [[0.25, 0.30, 0.20, 0.25]]
    for _ in range(400):
        parts = [rng.randint(1, 100) for _ in range(4)]
        tot = sum(parts)
        w = [round(p / tot, 2) for p in parts]
        w[-1] = round(w[-1] + round(1.0 - sum(w), 2), 2)
        candidates.append(w)

    def _eval_split(dataset, w_dict):
        correct = 0
        taken_r = []
        for dp in dataset:
            s = sum(dp["features"][k] * w_dict[k] for k in keys)
            pred_win = s >= 55.0
            if pred_win == dp["is_win"]:
                correct += 1
            if pred_win:
                taken_r.append(dp["real_r"])
        acc = (correct / len(dataset)) if dataset else 0.0
        exp_r = (sum(taken_r) / len(taken_r)) if taken_r else 0.0
        return acc, exp_r, len(taken_r)

    best_weights = default_weights
    best_train_obj = -9999.0
    best_train_acc = 0.0
    best_train_exp = 0.0
    for w in candidates:
        w_dict = {keys[i]: w[i] for i in range(4)}
        tr_acc, tr_exp, tr_taken = _eval_split(train_set, w_dict)
        # Require at least some trades taken on train set
        obj = (tr_exp * 100.0 + tr_acc * 50.0) if tr_taken >= 3 else -999.0
        if obj > best_train_obj:
            best_train_obj = obj
            best_train_acc = tr_acc
            best_train_exp = tr_exp
            best_weights = w_dict

    test_acc, test_exp, test_taken = _eval_split(test_set, best_weights)

    return {
        "status": "success",
        "lookahead_free": True,
        "labels_source": "real_binance_futures_klines",
        "optimal_weights": best_weights,
        "accuracy_percent": round(test_acc * 100.0, 1),
        "train_accuracy_percent": round(best_train_acc * 100.0, 1),
        "test_accuracy_percent": round(test_acc * 100.0, 1),
        "train_expectancy_r": round(best_train_exp, 3),
        "test_expectancy_r": round(test_exp, 3),
        "train_size": len(train_set),
        "test_size": len(test_set),
        "test_trades_taken": test_taken,
        "signals_evaluated": len(data_points),
        "message": (
            f"Backtest sin look-ahead completado ({len(train_set)} train / {len(test_set)} test out-of-sample). "
            f"Precisión OOS: {round(test_acc * 100.0, 1)}%, Expectancy OOS: {round(test_exp, 3)}R."
        ),
    }

def _format_asset_price(val: float, ref_price: float) -> float:
    if ref_price <= 0:
        return round(val, 4)
    if ref_price < 0.01:
        return round(val, 6)
    if ref_price < 1.0:
        return round(val, 4)
    if ref_price < 20.0:
        return round(val, 3)
    return round(val, 2)


def _analyze_major_or_stock_asset(
    meta_item: dict,
    headers: dict,
    perp_tickers_by_sym: dict,
    funding_by_sym: dict,
    force: bool = False,
    cnbc_quotes_by_sym: Optional[dict] = None,
) -> Optional[dict]:
    global MAJORS_ASSET_CACHE
    coin = meta_item["coin"]
    category = meta_item["category"]
    name = meta_item.get("name") or coin
    token_ticker = meta_item.get("token_ticker") or f"{coin}USDT"
    sector = meta_item.get("sector") or ""
    tier = meta_item.get("tier") or "BLUE_CHIP"
    suggested_lev = meta_item.get("suggested_lev") or ("3x - 5x" if category == "TOKENIZED_STOCK" else "5x - 10x")

    now_ts = time.time()
    cached_asset = MAJORS_ASSET_CACHE.get(coin)
    if not force and cached_asset and (now_ts - cached_asset["ts"]) < 90:
        row_copy = dict(cached_asset["data"])
        if category == "CRYPTO_MAJOR":
            t_live = perp_tickers_by_sym.get(f"{coin}USDT")
            if isinstance(t_live, dict):
                try:
                    lp = float(t_live.get("lastPrice") or row_copy["last_price"])
                    row_copy["last_price"] = _format_asset_price(lp, lp)
                    row_copy["price_change_percent"] = round(float(t_live.get("priceChangePercent") or row_copy["price_change_percent"]), 2)
                except Exception:
                    pass
        return row_copy

    klines_1h = []
    klines_15m = []
    klines_4h = []
    last_price = 0.0
    chg_24h = 0.0
    quote_vol = 0.0
    high_24h = 0.0
    low_24h = 0.0
    market_state = "24/7"
    funding_rate = 0.0
    oi_change_1h = 0.0

    if category == "TOKENIZED_STOCK":
        yahoo_sym = meta_item.get("yahoo") or coin
        cnbc_q = (cnbc_quotes_by_sym or {}).get(yahoo_sym.upper())
        bundle = _fetch_yahoo_market_and_klines(yahoo_sym, headers, fast_mode=True, cnbc_quote=cnbc_q)
        if not bundle or not bundle.get("klines_1h"):
            return cached_asset["data"] if cached_asset else None
        md = bundle["market_data"]
        last_price = float(md.get("last_price") or 0.0)
        chg_24h = float(md.get("price_change_percent") or 0.0)
        quote_vol = float(md.get("quote_volume") or 0.0)
        high_24h = float(md.get("high") or last_price)
        low_24h = float(md.get("low") or last_price)
        market_state = str(md.get("market_state") or "REGULAR")
        klines_1h = bundle["klines_1h"]
        klines_15m = bundle["klines_15m"]
        klines_4h = bundle["klines_4h"]
    else:
        symbol = f"{coin}USDT"
        t_info = perp_tickers_by_sym.get(symbol)
        is_perp = t_info is not None
        if not t_info:
            try:
                t_info = _http_json(f"https://api.binance.com/api/v3/ticker/24hr?symbol={symbol}", headers, 6)
            except Exception:
                t_info = None
        if not isinstance(t_info, dict):
            return cached_asset["data"] if cached_asset else None
        try:
            last_price = float(t_info.get("lastPrice") or 0.0)
            chg_24h = float(t_info.get("priceChangePercent") or 0.0)
            quote_vol = float(t_info.get("quoteVolume") or 0.0)
            high_24h = float(t_info.get("highPrice") or last_price)
            low_24h = float(t_info.get("lowPrice") or last_price)
        except (TypeError, ValueError):
            return cached_asset["data"] if cached_asset else None
        if last_price <= 0:
            return cached_asset["data"] if cached_asset else None

        base_kline = "https://fapi.binance.com/fapi/v1/klines" if is_perp else "https://api.binance.com/api/v3/klines"
        try:
            k1h = _http_json(f"{base_kline}?symbol={symbol}&interval=1h&limit=150", headers, 8)
            if isinstance(k1h, list):
                klines_1h = k1h
        except Exception as e:
            print(f"Majors 1h klines error for {symbol}: {e}")
            if is_perp:
                try:
                    k1h_spot = _http_json(f"https://api.binance.com/api/v3/klines?symbol={symbol}&interval=1h&limit=150", headers, 8)
                    if isinstance(k1h_spot, list):
                        klines_1h = k1h_spot
                except Exception:
                    pass
        if not klines_1h:
            if cached_asset:
                return cached_asset["data"]
            prev_est = last_price / (1.0 + (chg_24h / 100.0)) if (1.0 + (chg_24h / 100.0)) > 0 else last_price
            klines_1h = _synthesize_klines_from_quote({
                "last_price": last_price,
                "prev_close": prev_est,
                "high": high_24h,
                "low": low_24h,
                "volume": quote_vol / last_price if last_price > 0 else 1000.0,
            }, 64)

        klines_15m = klines_1h[-45:]
        klines_4h = _aggregate_klines(klines_1h, 4)

        if is_perp:
            funding_rate = float(funding_by_sym.get(symbol, 0.0))
            # Estimate 1h OI / momentum pressure or fetch only for top 3 to keep scan ultra-fast
            if tier in ("TOP_3", "CUSTOM"):
                try:
                    oi_hist = _http_json(
                        f"https://fapi.binance.com/futures/data/openInterestHist?symbol={symbol}&period=5m&limit=12",
                        headers,
                        5,
                    )
                    if isinstance(oi_hist, list) and len(oi_hist) >= 2:
                        oi_0 = float(oi_hist[0].get("sumOpenInterest") or 0.0)
                        oi_1 = float(oi_hist[-1].get("sumOpenInterest") or 0.0)
                        if oi_0 > 0:
                            oi_change_1h = round(((oi_1 - oi_0) / oi_0) * 100.0, 2)
                except Exception:
                    pass

    closes_1h = [float(k[4]) for k in klines_1h]
    if len(closes_1h) < 20:
        return None
    closes_15m = [float(k[4]) for k in klines_15m] if klines_15m else closes_1h[-40:]
    closes_4h = [float(k[4]) for k in klines_4h] if klines_4h else closes_1h[-40:]

    rsi_1h = round(calculate_rsi(closes_1h, min(14, len(closes_1h) - 1)), 1)
    rsi_15m = round(calculate_rsi(closes_15m, min(14, max(6, len(closes_15m) - 1))), 1)
    ema20_1h = calculate_ema(closes_1h, min(20, len(closes_1h)))
    ema50_1h = calculate_ema(closes_1h, min(50, len(closes_1h)))
    ema200_1h = calculate_ema(closes_1h, min(200, len(closes_1h)))
    ema21_15m = calculate_ema(closes_15m, min(21, len(closes_15m)))
    ema9_15m = calculate_ema(closes_15m, min(9, len(closes_15m)))
    ema50_4h = calculate_ema(closes_4h, min(50, len(closes_4h)))

    atr_1h = calculate_atr(klines_1h, 14) or (last_price * 0.012)
    atr_15m = calculate_atr(klines_15m if len(klines_15m) >= 15 else klines_1h, 14) or (atr_1h * 0.5)
    sess = session_structure_from_klines(klines_1h)
    pdh = sess.get("pdh")
    pdl = sess.get("pdl")
    vwap = sess.get("vwap")
    bb = calculate_bollinger_bands(closes_1h, 20, 2.0)

    tf_1h_trend = "BULLISH" if (last_price > ema50_1h and ema20_1h >= ema50_1h) else (
        "BEARISH" if (last_price < ema50_1h and ema20_1h <= ema50_1h) else "NEUTRAL"
    )
    tf_15m_trend = "BULLISH" if last_price > ema21_15m else "BEARISH"
    tf_4h_trend = "BULLISH" if last_price > ema50_4h else "BEARISH"

    vol_flow = taker_flow_from_klines(klines_15m if len(klines_15m) >= 12 else klines_1h, 12, "3h")
    sar_conf = classify_sar_confluence(
        klines_1h=klines_1h,
        klines_15m=klines_15m if klines_15m else None,
        last_price=last_price,
        atr=atr_1h,
        oi_change_1h=oi_change_1h,
        funding_rate=funding_rate,
        volume_flow=vol_flow,
    )
    ema_struct = classify_ema_structure(
        last_price=last_price,
        ema50=ema50_1h,
        ema200=ema200_1h,
        atr=atr_1h,
        klines=klines_1h,
        closes=closes_1h,
        direction=None,
    )
    ribbon = classify_ema_ribbon(closes_1h, last_price, atr_1h)

    # Score LONG vs SHORT thesis
    bull_pts = 50.0
    bear_pts = 50.0

    # 1. Macro & 1h structure
    if last_price > ema50_1h and ema50_1h >= ema200_1h:
        bull_pts += 14
        bear_pts -= 10
    elif last_price < ema50_1h and ema50_1h <= ema200_1h:
        bear_pts += 14
        bull_pts -= 10
    elif last_price > ema50_1h:
        bull_pts += 7
    elif last_price < ema50_1h:
        bear_pts += 7

    # 2. Multi-timeframe 15m + 4h
    if tf_4h_trend == "BULLISH":
        bull_pts += 8
    elif tf_4h_trend == "BEARISH":
        bear_pts += 8

    if tf_15m_trend == "BULLISH" and ema9_15m >= ema21_15m:
        bull_pts += 7
    elif tf_15m_trend == "BEARISH" and ema9_15m <= ema21_15m:
        bear_pts += 7

    # 3. Parabolic SAR + OI + Volume confluence
    sar_state = sar_conf.get("state") or "NONE"
    if sar_state == "TRIPLE_LONG":
        bull_pts += 16 if sar_conf.get("fresh_flip") else 12
        bear_pts -= 10
    elif sar_state == "PARTIAL_LONG":
        bull_pts += 8
    elif sar_state == "TRIPLE_SHORT":
        bear_pts += 16 if sar_conf.get("fresh_flip") else 12
        bull_pts -= 10
    elif sar_state == "PARTIAL_SHORT":
        bear_pts += 8
    elif sar_conf.get("sar_side") == "LONG":
        bull_pts += 4
    elif sar_conf.get("sar_side") == "SHORT":
        bear_pts += 4

    # 4. Volume flow & Open Interest
    flow_dir = (vol_flow or {}).get("flow")
    if flow_dir == "ENTRANDO":
        bull_pts += 8
        bear_pts -= 5
    elif flow_dir == "SALIENDO":
        bear_pts += 8
        bull_pts -= 5

    if category == "CRYPTO_MAJOR":
        if oi_change_1h >= 1.2 and chg_24h >= 0:
            bull_pts += 6
        elif oi_change_1h >= 1.2 and chg_24h < 0:
            bear_pts += 6

    # 5. EMA Ribbon & Retest bonus
    if ribbon.get("state") == "IGNICION":
        bull_pts += 8
    if ema_struct.get("setup") == "RETEST":
        if ema_struct.get("stack") == "ALCISTA":
            bull_pts += 7
        elif ema_struct.get("stack") == "BAJISTA":
            bear_pts += 7

    # 6. Oversold / Overbought bounce or penalty
    if rsi_1h < 34 and last_price <= (bb["lower"] * 1.008 if bb else last_price):
        bull_pts += 9  # Oversold bounce at lower band
        bear_pts -= 8
    elif rsi_1h > 72 and last_price >= (bb["upper"] * 0.992 if bb else last_price):
        bear_pts += 7
        bull_pts -= 6

    direction = "LONG" if bull_pts >= bear_pts else "SHORT"
    raw_score = bull_pts if direction == "LONG" else bear_pts

    # Anti-chase & stretch assessment
    anchor_ema = ema20_1h if ema20_1h > 0 else ema21_15m
    if direction == "LONG":
        dist_ema_atr = (last_price - anchor_ema) / atr_1h if atr_1h > 0 else 0.0
    else:
        dist_ema_atr = (anchor_ema - last_price) / atr_1h if atr_1h > 0 else 0.0
    dist_ema_atr = round(dist_ema_atr, 2)

    is_stretched = (
        dist_ema_atr > 0.92
        or (direction == "LONG" and (rsi_15m >= 66 or rsi_1h >= 69))
        or (direction == "SHORT" and (rsi_15m <= 34 or rsi_1h <= 31))
    )
    if dist_ema_atr > 1.6:
        raw_score -= 8  # Slight penalty for being extended right now

    score = round(max(38.0, min(96.0, raw_score)), 1)

    # Determine Action State & Entry Level
    fp = _format_asset_price
    if score < 60.0:
        action_state = "WATCH"
        action_label = "⚪ EN RANGO · ESPERAR SEÑAL"
    elif is_stretched:
        action_state = "WAIT_PULLBACK"
        action_label = "🟡 ESPERAR PULLBACK · ORDEN LIMIT"
    else:
        action_state = "READY_MARKET"
        action_label = "🟢 EN ZONA · ENTRADA VIABLE"

    # Calculate Planned Entry (Market vs Structural Pullback Limit)
    if direction == "LONG":
        candidates = [
            ("EMA 21 (15m)", ema21_15m),
            ("EMA 20 (1h)", ema20_1h),
            ("VWAP 24h", vwap),
            ("EMA 50 (1h)", ema50_1h),
        ]
        below_magnets = [
            (lbl, val) for lbl, val in candidates
            if val and val < last_price - 0.08 * atr_1h and (last_price - val) <= 2.4 * atr_1h
        ]
        if action_state in ("WAIT_PULLBACK", "WATCH") and below_magnets:
            below_magnets.sort(key=lambda x: x[1], reverse=True)
            snap_to, planned_entry = below_magnets[0]
            order_type = "LIMIT"
            entry_max = planned_entry
            entry_min = planned_entry - 0.30 * atr_15m
            wait_pct = round(((last_price - planned_entry) / last_price) * 100.0, 2)
        else:
            planned_entry = last_price
            order_type = "MARKET" if action_state == "READY_MARKET" else "LIMIT"
            snap_to = "Zona Base Actual" if order_type == "MARKET" else "Soporte EMA 20"
            if order_type == "LIMIT":
                planned_entry = min(last_price, ema20_1h if ema20_1h > 0 else last_price - 0.5 * atr_15m)
            entry_min = planned_entry - 0.25 * atr_15m
            entry_max = planned_entry + 0.08 * atr_15m
            wait_pct = round(max(0.0, ((last_price - planned_entry) / last_price) * 100.0), 2)
    else:
        candidates = [
            ("EMA 21 (15m)", ema21_15m),
            ("EMA 20 (1h)", ema20_1h),
            ("VWAP 24h", vwap),
            ("EMA 50 (1h)", ema50_1h),
        ]
        above_magnets = [
            (lbl, val) for lbl, val in candidates
            if val and val > last_price + 0.08 * atr_1h and (val - last_price) <= 2.4 * atr_1h
        ]
        if action_state in ("WAIT_PULLBACK", "WATCH") and above_magnets:
            above_magnets.sort(key=lambda x: x[1])
            snap_to, planned_entry = above_magnets[0]
            order_type = "LIMIT"
            entry_min = planned_entry
            entry_max = planned_entry + 0.30 * atr_15m
            wait_pct = round(((planned_entry - last_price) / last_price) * 100.0, 2)
        else:
            planned_entry = last_price
            order_type = "MARKET" if action_state == "READY_MARKET" else "LIMIT"
            snap_to = "Zona Base Actual" if order_type == "MARKET" else "Resistencia EMA 20"
            if order_type == "LIMIT":
                planned_entry = max(last_price, ema20_1h if ema20_1h > 0 else last_price + 0.5 * atr_15m)
            entry_min = planned_entry - 0.08 * atr_15m
            entry_max = planned_entry + 0.25 * atr_15m
            wait_pct = round(max(0.0, ((planned_entry - last_price) / last_price) * 100.0), 2)

    # Risk & Targets anchored to planned_entry
    risk_unit = max(atr_1h * 1.35, atr_15m * 1.85, planned_entry * 0.007)
    if direction == "LONG":
        sl = planned_entry - risk_unit
        tp1 = planned_entry + 1.2 * risk_unit
        tp2 = planned_entry + 2.2 * risk_unit
        tp3 = planned_entry + 3.4 * risk_unit
    else:
        sl = planned_entry + risk_unit
        tp1 = planned_entry - 1.2 * risk_unit
        tp2 = planned_entry - 2.2 * risk_unit
        tp3 = planned_entry - 3.4 * risk_unit

    risk_pct = round((abs(planned_entry - sl) / planned_entry) * 100.0, 2) if planned_entry > 0 else 1.5
    reward_pct = round((abs(tp2 - planned_entry) / planned_entry) * 100.0, 2) if planned_entry > 0 else 3.3

    # Setup Tag & Reasons in Spanish
    if sar_state in ("TRIPLE_LONG", "TRIPLE_SHORT"):
        setup_tag = "🔥 Triple Confluencia SAR + Vol"
    elif ema_struct.get("setup") == "RETEST":
        setup_tag = "🎯 Retest Institucional EMA 50/200"
    elif ribbon.get("state") == "IGNICION":
        setup_tag = "🚀 Ignición Ribbon EMA"
    elif action_state == "WAIT_PULLBACK":
        setup_tag = f"⏳ Pullback a {snap_to}"
    elif tf_1h_trend == tf_4h_trend and tf_1h_trend != "NEUTRAL":
        setup_tag = "📈 Tendencia Multitemporal Alineada"
    else:
        setup_tag = "🧭 Estructura de Rango / Swing"

    reasons = []
    if action_state == "READY_MARKET":
        reasons.append(
            f"Precio en zona operativa cerca de {snap_to} ({dist_ema_atr:+.2f} ATR) con RSI 15m en {rsi_15m} (sin agotamiento)."
        )
    elif action_state == "WAIT_PULLBACK":
        reasons.append(
            f"Movimiento estirado ({dist_ema_atr:+.2f} ATR, RSI 15m {rsi_15m}). No persigas a mercado: coloca orden LIMIT {direction} en {fp(planned_entry, last_price)} ({snap_to}, espera {wait_pct:.2f}%)."
        )
    else:
        reasons.append(
            f"Estructura neutral/mixta. Vigilar reacción en {fp(planned_entry, last_price)} ({snap_to}) antes de comprometer capital."
        )

    if sar_state in ("TRIPLE_LONG", "TRIPLE_SHORT", "PARTIAL_LONG", "PARTIAL_SHORT"):
        reasons.append(sar_conf.get("verdict") or "Parabolic SAR alineado con la dirección sugerida.")
    else:
        reasons.append(
            f"Tendencia 1h {tf_1h_trend} y 4h {tf_4h_trend} (EMA 50: {fp(ema50_1h, last_price)} · EMA 200: {fp(ema200_1h, last_price)})."
        )

    if category == "CRYPTO_MAJOR":
        flow_lbl = (vol_flow or {}).get("flow") or "NEUTRAL"
        delta_pct = (vol_flow or {}).get("delta_pct") or 0.0
        reasons.append(
            f"Flujo 3h: {flow_lbl} ({delta_pct:+.1f}%) · ΔOI 1h: {oi_change_1h:+.2f}% · Funding: {(funding_rate * 100):.4f}%."
        )
    else:
        m_label = (
            "Wall Street Abierto 🟢" if market_state == "REGULAR"
            else ("Pre-Market 🟡" if market_state == "PRE" else "After-Hours / RWA 24/7 🌙")
        )
        flow_lbl = (vol_flow or {}).get("flow") or "NEUTRAL"
        reasons.append(
            f"{m_label} · Token RWA ({token_ticker}) · Flujo institucional estimado: {flow_lbl} · VWAP: {fp(vwap or last_price, last_price)}."
        )

    sparkline = [
        {
            "o": fp(float(k[1]), last_price),
            "h": fp(float(k[2]), last_price),
            "l": fp(float(k[3]), last_price),
            "c": fp(float(k[4]), last_price),
        }
        for k in klines_1h[-22:]
    ]

    res_row = {
        "coin": coin,
        "name": name,
        "token_ticker": token_ticker,
        "category": category,
        "tier": tier,
        "sector": sector,
        "market_state": market_state,
        "last_price": fp(last_price, last_price),
        "price_change_percent": round(chg_24h, 2),
        "quote_volume": round(quote_vol, 2),
        "high_24h": fp(high_24h, last_price),
        "low_24h": fp(low_24h, last_price),
        "direction": direction,
        "score": score,
        "action_state": action_state,
        "action_label": action_label,
        "setup_tag": setup_tag,
        "order_type": order_type,
        "planned_entry": fp(planned_entry, last_price),
        "entry_min": fp(min(entry_min, entry_max), last_price),
        "entry_max": fp(max(entry_min, entry_max), last_price),
        "wait_pct": wait_pct,
        "snap_to": snap_to,
        "sl": fp(sl, last_price),
        "tp1": fp(tp1, last_price),
        "tp2": fp(tp2, last_price),
        "tp3": fp(tp3, last_price),
        "risk_pct": risk_pct,
        "reward_pct": reward_pct,
        "rr_ratio": 2.2,
        "suggested_leverage": suggested_lev,
        "rsi_1h": rsi_1h,
        "rsi_15m": rsi_15m,
        "tf_15m_trend": tf_15m_trend,
        "tf_1h_trend": tf_1h_trend,
        "tf_4h_trend": tf_4h_trend,
        "dist_ema_atr": dist_ema_atr,
        "ema20_1h": fp(ema20_1h, last_price),
        "ema50_1h": fp(ema50_1h, last_price),
        "ema200_1h": fp(ema200_1h, last_price),
        "vwap": fp(vwap, last_price) if vwap else None,
        "pdh": fp(pdh, last_price) if pdh else None,
        "pdl": fp(pdl, last_price) if pdl else None,
        "sar_state": sar_state,
        "sar_side": sar_conf.get("sar_side"),
        "sar_fresh": bool(sar_conf.get("fresh_flip")),
        "oi_change_1h": oi_change_1h,
        "funding_rate": funding_rate,
        "volume_flow": (vol_flow or {}).get("flow") or "NEUTRAL",
        "reasons": reasons,
        "sparkline": sparkline,
        "sr_levels": classify_sr_levels(klines_1h, last_price, "1h"),
    }
    MAJORS_ASSET_CACHE[coin] = {"ts": time.time(), "data": res_row}
    return res_row


@app.get("/api/majors-scan")
def get_majors_scan(force: bool = False, extra: Optional[str] = None):
    global MAJORS_SCAN_CACHE
    from concurrent.futures import ThreadPoolExecutor, as_completed

    now = datetime.utcnow()
    cached = MAJORS_SCAN_CACHE.get("result")
    cached_at = MAJORS_SCAN_CACHE.get("timestamp")
    if not force and not extra and cached and cached_at and cached.get("items") and (now - cached_at).total_seconds() < 60:
        return cached

    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    }
    perp_tickers_by_sym = {}
    funding_by_sym = {}
    try:
        tickers = _http_json("https://fapi.binance.com/fapi/v1/ticker/24hr", headers, 8)
        if isinstance(tickers, list):
            for t in tickers:
                sym = t.get("symbol")
                if sym:
                    perp_tickers_by_sym[sym] = t
    except Exception as e:
        print(f"Majors scan perp tickers error: {e}")

    try:
        premium = _http_json("https://fapi.binance.com/fapi/v1/premiumIndex", headers, 8)
        if isinstance(premium, list):
            for p in premium:
                sym = p.get("symbol")
                if sym:
                    try:
                        funding_by_sym[sym] = float(p.get("lastFundingRate") or 0.0)
                    except (TypeError, ValueError):
                        pass
    except Exception as e:
        print(f"Majors scan premium error: {e}")

    # Curated universe: 12 Crypto Majors + 13 Tokenized Stocks/ETFs
    default_stocks = [
        TOKENIZED_STOCKS_CATALOG[k]
        for k in ["NVDA", "TSLA", "MSTR", "COIN", "AAPL", "MSFT", "META", "AMZN", "GOOGL", "AMD", "PLTR", "SPY", "QQQ"]
        if k in TOKENIZED_STOCKS_CATALOG
    ]
    catalog_items = list(CRYPTO_MAJORS_CATALOG) + default_stocks

    if extra:
        raw_extra = re.sub(r"[^\w]", "", extra).upper()
        if raw_extra.endswith("USDT"):
            raw_extra = raw_extra[:-4]
        if raw_extra:
            st = _resolve_tokenized_stock(raw_extra)
            if st and all(x["coin"] != st["coin"] for x in catalog_items):
                catalog_items.insert(0, st)
            elif all(x["coin"] != raw_extra for x in catalog_items):
                if f"{raw_extra}USDT" in perp_tickers_by_sym:
                    catalog_items.insert(0, {
                        "coin": raw_extra,
                        "name": raw_extra,
                        "category": "CRYPTO_MAJOR",
                        "tier": "CUSTOM",
                        "sector": "Cripto Personalizada",
                        "suggested_lev": "5x - 8x",
                    })
                else:
                    catalog_items.insert(0, {
                        "coin": raw_extra,
                        "token_ticker": f"{raw_extra}x",
                        "yahoo": raw_extra,
                        "name": f"{raw_extra} Tokenizada",
                        "category": "TOKENIZED_STOCK",
                        "tier": "CUSTOM",
                        "sector": "Acción / ETF Personalizado",
                        "suggested_lev": "3x - 5x",
                    })

    stock_syms = [
        (x.get("yahoo") or x["coin"]).upper()
        for x in catalog_items
        if x.get("category") == "TOKENIZED_STOCK"
    ]
    cnbc_quotes_by_sym = _fetch_cnbc_quotes_batch(stock_syms, headers)

    items = []
    # Use 4 workers with persistent Keep-Alive connections to avoid DNS/SSL handshake saturation
    with ThreadPoolExecutor(max_workers=4) as pool:
        futs = {
            pool.submit(_analyze_major_or_stock_asset, dict(item), headers, perp_tickers_by_sym, funding_by_sym, force, cnbc_quotes_by_sym): item["coin"]
            for item in catalog_items
        }
        for fut in as_completed(futs):
            try:
                res = fut.result()
                if res:
                    items.append(res)
            except Exception as e:
                print(f"Majors asset analysis failed for {futs[fut]}: {e}")

    if not items and cached and cached.get("items"):
        return cached

    action_rank = {"READY_MARKET": 2, "WAIT_PULLBACK": 1, "WATCH": 0}
    items.sort(
        key=lambda r: (
            1 if r.get("tier") == "CUSTOM" else 0,
            action_rank.get(r.get("action_state") or "WATCH", 0),
            float(r.get("score") or 0.0),
        ),
        reverse=True,
    )

    crypto_items = [r for r in items if r.get("category") == "CRYPTO_MAJOR"]
    stock_items = [r for r in items if r.get("category") == "TOKENIZED_STOCK"]
    top_picks = [r for r in items if r.get("action_state") in ("READY_MARKET", "WAIT_PULLBACK") and float(r.get("score") or 0) >= 65.0]

    result = {
        "updated_at": int(time.time() * 1000),
        "total_count": len(items),
        "crypto_count": len(crypto_items),
        "stocks_count": len(stock_items),
        "top_picks_count": len(top_picks),
        "items": items,
    }
    if not extra and len(items) > 0:
        MAJORS_SCAN_CACHE = {"timestamp": now, "result": result}
    return result



@app.get("/api/backtest-results")
def get_backtest_results():
    """Return latest saved OKX scanner backtest summary (without full per-trade list)."""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "backtest_results", "summary.json")
    if not os.path.exists(path):
        raise HTTPException(status_code=404, detail="No hay resultados de backtest guardados.")
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    return {
        "generated_at": data.get("generated_at"),
        "symbols": data.get("symbols"),
        "data_coverage": data.get("data_coverage"),
        "assumptions": data.get("assumptions"),
        "table": data.get("table"),
        "best_portfolio_oos": data.get("best_portfolio_oos"),
        "skipped_scanners": data.get("skipped_scanners"),
    }


if __name__ == "__main__":
    uvicorn.run("main:app", host="127.0.0.1", port=8000, reload=True)
