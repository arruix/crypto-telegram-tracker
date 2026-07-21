import os
import re
import json
import asyncio
import uvicorn
import urllib.request
import urllib.parse
import xml.etree.ElementTree as ET
import email.utils
from datetime import datetime
from contextlib import asynccontextmanager
from typing import List, Optional

from fastapi import FastAPI, Depends, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session
from dotenv import load_dotenv

from database import init_db, SessionLocal, Signal, Update
from parser import parse_signal_text, parse_update_text

# Load environment configuration
load_dotenv()

API_ID_STR = os.getenv("TELEGRAM_API_ID")
API_HASH = os.getenv("TELEGRAM_API_HASH", "")
PHONE = os.getenv("TELEGRAM_PHONE", "")
CHANNEL_RAW = os.getenv("TELEGRAM_CHANNEL", "")
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "")

# Normalize channel parameter and parse numeric Telegram ID if applicable
CHANNEL = CHANNEL_RAW
if CHANNEL_RAW:
    CHANNEL = CHANNEL_RAW.strip().strip("'\"")
    if (CHANNEL.startswith("-") and CHANNEL[1:].isdigit()) or CHANNEL.isdigit():
        CHANNEL = int(CHANNEL)

API_ID = int(API_ID_STR) if (API_ID_STR and API_ID_STR.isdigit()) else 0

# Set up Telethon Client if credentials are provided
telegram_client = None
if API_ID and API_HASH:
    from telethon import TelegramClient, events
    # Save session file in the backend directory
    session_path = os.path.join(os.path.dirname(__file__), "telegram_session")
    telegram_client = TelegramClient(session_path, API_ID, API_HASH)

VIABILITY_CACHE = {}
ALERTED_COINS = {}

# Dependency to get db session
def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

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
    closed_signals = db.query(Signal).filter(
        Signal.coin == coin,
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
        lev_val = int(re.sub(r"[^\d]", "", leverage))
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
            
    # 4. Simulated technical trend alignment (reproducible based on pair string)
    import hashlib
    hash_val = int(hashlib.md5(f"{coin}".encode('utf-8')).hexdigest(), 16)
    market_score = (hash_val % 11) - 5 # returns value between -5 and +5
    
    prob = base_rate + lev_penalty + dir_bonus + market_score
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
                is_sl = "Stop Loss" in raw_text or "SL" in raw_text or "❌" in raw_text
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
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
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
def delete_signal(signal_id: str, db: Session = Depends(get_db)):
    signal = db.query(Signal).filter(Signal.id == signal_id).first()
    if not signal:
        raise HTTPException(status_code=404, detail="Signal not found")
    
    db.delete(signal)
    db.commit()
    return {"status": "deleted"}

@app.post("/api/sync")
async def sync_history(limit: int = 300, db: Session = Depends(get_db)):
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
def clear_db(db: Session = Depends(get_db)):
    db.query(Signal).delete()
    db.query(Update).delete()
    db.commit()
    return {"status": "database reset complete"}

def calculate_ema(prices: list, period: int) -> float:
    if len(prices) < period:
        return prices[-1] if prices else 0.0
    k = 2 / (period + 1)
    ema = sum(prices[:period]) / period
    for p in prices[period:]:
        ema = p * k + ema * (1 - k)
    return ema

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

def compute_viability(
    coin: str, 
    direction: Optional[str] = None, 
    db: Session = None,
    weights: Optional[dict] = None
):
    # Dynamic database session management if not provided (important for thread safety)
    db_created = False
    if db is None:
        db = SessionLocal()
        db_created = True
        
    if weights is None:
        weights = {
            "sentiment": 0.15,
            "momentum": 0.15,
            "technical": 0.20,
            "volume": 0.15,
            "futures": 0.15,
            "history": 0.20
        }
        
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

        # Check memory cache (valid for 5 minutes)
        from datetime import datetime as dt_now, timedelta
        direction_upper = direction.upper() if direction else "NEUTRAL"
        cache_key = (coin_clean, direction_upper)
        global VIABILITY_CACHE
        if cache_key in VIABILITY_CACHE:
            cache_entry = VIABILITY_CACHE[cache_key]
            if dt_now.now() - cache_entry["timestamp"] < timedelta(minutes=5):
                cached_res = cache_entry["result"].copy()
                bd = cached_res["breakdown"]
                # Recalculate weighted score dynamically with current weights
                weighted_score = (
                    (bd["sentiment"] * weights.get("sentiment", 0.15)) +
                    (bd["momentum"] * weights.get("momentum", 0.15)) +
                    (bd["technical"] * weights.get("technical", 0.20)) +
                    (bd["volume"] * weights.get("volume", 0.15)) +
                    (bd["futures"] * weights.get("futures", 0.15)) +
                    (bd["history"] * weights.get("history", 0.20))
                )
                final_score = round(max(10.0, min(98.0, weighted_score)), 1)
                cached_res["viability_score"] = final_score
                
                # Recalculate verdict and suggestions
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
                    verdict = f"RIESGO ELEVADO / EVITAR ({final_score}%). Contradicciones graves en la estructura de mercado."
                    sentiment_summary = "Bajista / De Riesgo"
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
            query = f"{coin_clean} crypto news"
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

        # 2. Fetch Binance Ticker
        market_data = None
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
            print(f"Error fetching Binance for {coin_clean}: {e}")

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
            "tf_4h_trend": "NEUTRAL"
        }
        
        btc_trend = "BULLISH"
        
        try:
            symbol = f"{coin_clean}USDT"
            
            # Fetch 1h Klines (Main)
            kline_url = f"https://api.binance.com/api/v3/klines?symbol={symbol}&interval=1h&limit=100"
            req = urllib.request.Request(kline_url, headers=headers)
            with urllib.request.urlopen(req, timeout=5) as response:
                kline_json = json.loads(response.read().decode())
            closes = [float(k[4]) for k in kline_json]
            volumes = [float(k[5]) for k in kline_json]
            
            if len(closes) >= 50:
                technical_data["rsi"] = round(calculate_rsi(closes, 14), 2)
                technical_data["ema_50"] = round(calculate_ema(closes, 50), 4)
                technical_data["ema_200"] = round(calculate_ema(closes, 200), 4)
                
                last_price = closes[-1]
                if last_price > technical_data["ema_50"] and last_price > technical_data["ema_200"]:
                    technical_data["trend"] = "BULLISH"
                elif last_price < technical_data["ema_50"] and last_price < technical_data["ema_200"]:
                    technical_data["trend"] = "BEARISH"
                
                if len(volumes) >= 25:
                    current_vol = volumes[-1]
                    avg_vol = sum(volumes[-25:-1]) / 24
                    technical_data["current_volume"] = round(current_vol, 2)
                    technical_data["avg_volume_24h"] = round(avg_vol, 2)
                    if current_vol > 2.0 * avg_vol:
                        technical_data["volume_spike"] = True
                        
            # Fetch 15m Klines
            try:
                url_15m = f"https://api.binance.com/api/v3/klines?symbol={symbol}&interval=15m&limit=55"
                req_15m = urllib.request.Request(url_15m, headers=headers)
                with urllib.request.urlopen(req_15m, timeout=5) as response:
                    json_15m = json.loads(response.read().decode())
                closes_15m = [float(k[4]) for k in json_15m]
                if len(closes_15m) >= 50:
                    technical_data["tf_15m_rsi"] = round(calculate_rsi(closes_15m, 14), 2)
                    ema_50_15m = calculate_ema(closes_15m, 50)
                    technical_data["tf_15m_trend"] = "BULLISH" if closes_15m[-1] > ema_50_15m else "BEARISH"
            except Exception as e_15m:
                print(f"Error fetching 15m Klines for {coin_clean}: {e_15m}")

            # Fetch 4h Klines
            try:
                url_4h = f"https://api.binance.com/api/v3/klines?symbol={symbol}&interval=4h&limit=55"
                req_4h = urllib.request.Request(url_4h, headers=headers)
                with urllib.request.urlopen(req_4h, timeout=5) as response:
                    json_4h = json.loads(response.read().decode())
                closes_4h = [float(k[4]) for k in json_4h]
                if len(closes_4h) >= 50:
                    technical_data["tf_4h_rsi"] = round(calculate_rsi(closes_4h, 14), 2)
                    ema_50_4h = calculate_ema(closes_4h, 50)
                    technical_data["tf_4h_trend"] = "BULLISH" if closes_4h[-1] > ema_50_4h else "BEARISH"
            except Exception as e_4h:
                print(f"Error fetching 4h Klines for {coin_clean}: {e_4h}")
                
            # Fetch BTCUSDT 1h trend for correlation check (if analyzed coin is not BTC)
            if coin_clean != "BTC":
                try:
                    btc_url = "https://api.binance.com/api/v3/klines?symbol=BTCUSDT&interval=1h&limit=55"
                    req_btc = urllib.request.Request(btc_url, headers=headers)
                    with urllib.request.urlopen(req_btc, timeout=5) as response:
                        btc_json = json.loads(response.read().decode())
                    btc_closes = [float(k[4]) for k in btc_json]
                    if len(btc_closes) >= 50:
                        btc_ema = calculate_ema(btc_closes, 50)
                        btc_trend = "BULLISH" if btc_closes[-1] > btc_ema else "BEARISH"
                except Exception as e_btc:
                    print(f"Error checking BTC macro trend: {e_btc}")
                    
        except Exception as e:
            print(f"Error fetching Klines for {coin_clean}: {e}")

        # 2c. Fetch Binance Futures Funding, Long/Short Ratio & Open Interest
        futures_data = {
            "funding_rate": 0.0,
            "long_short_ratio": 1.0,
            "sentiment": "NEUTRAL",
            "open_interest_change_1h": 0.0,
            "whale_activity": "NORMAL"
        }
        try:
            symbol = f"{coin_clean}USDT"
            # Funding Rate
            funding_url = f"https://fapi.binance.com/fapi/v1/premiumIndex?symbol={symbol}"
            req_f = urllib.request.Request(funding_url, headers=headers)
            with urllib.request.urlopen(req_f, timeout=5) as response:
                funding_json = json.loads(response.read().decode())
                futures_data["funding_rate"] = float(funding_json.get("lastFundingRate", 0.0))
            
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
                
        except Exception as e:
            print(f"Error fetching Futures data for {coin_clean}: {e}")
            
        # 3. Calculate metrics & viability score
        sentiment_pct = round((avg_sentiment + 1.0) * 50.0, 1) # Maps [-1, +1] to [0, 100]
        
        price_change_pct = market_data["price_change_percent"] if market_data else 0.0
        momentum_score = 50.0
        if price_change_pct > 0:
            momentum_score = min(100.0, 50.0 + (price_change_pct * 10.0)) # +5% change is 100
        elif price_change_pct < 0:
            momentum_score = max(0.0, 50.0 - (abs(price_change_pct) * 10.0)) # -5% change is 0
            
        # Query database for local historical track record
        history_score = 50.0
        closed_signals = db.query(Signal).filter(
            Signal.coin == coin_clean,
            Signal.status != "ACTIVE",
            Signal.status != "CANCELLED"
        ).all()
        if closed_signals:
            wins = sum(1 for s in closed_signals if s.status == "CLOSED_PROFIT")
            coin_win_rate = (wins / len(closed_signals)) * 100
            history_score = coin_win_rate
            
        # Alignment score calculation (Direction matching trend/news)
        align_score = 50.0
        direction_upper = direction.upper() if direction else None
        if direction_upper in ["LONG", "SHORT"] and market_data:
            # Check alignment with 24h trend
            if direction_upper == "LONG":
                if price_change_pct > 0:
                    align_score = 85.0
                elif price_change_pct < -2.0:
                    align_score = 25.0
                else:
                    align_score = 50.0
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
                
            futures_score = max(0.0, min(100.0, futures_score))

        # Combine scores with weights:
        weighted_score = (
            (sentiment_pct * weights.get("sentiment", 0.15)) +
            (momentum_score * weights.get("momentum", 0.15)) +
            (tech_score * weights.get("technical", 0.20)) +
            (vol_score * weights.get("volume", 0.15)) +
            (futures_score * weights.get("futures", 0.15)) +
            (history_score * weights.get("history", 0.20))
        )
        
        # Apply Bitcoin Dominance/Trend Macro Correlation Filter
        if coin_clean != "BTC" and direction_upper in ["LONG", "SHORT"]:
            if btc_trend == "BEARISH":
                weighted_score -= 10.0 # penalty
            elif btc_trend == "BULLISH":
                weighted_score += 5.0 # boost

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

        # Actionable suggestions in Spanish
        suggestions = []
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

        # Extreme volatility warning
        if market_data and abs(market_data["price_change_percent"]) > 8.0:
            suggestions.append(f"ALTA VOLATILIDAD: {coin_clean} se ha movido {price_change_pct}% en 24h. Aumente la distancia del Stop Loss o reduzca la exposición.")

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

        # Calculate simulated prediction (entry range, TP1, TP2, TP3, SL)
        prediction = None
        if market_data and market_data["last_price"] > 0:
            last_price = market_data["last_price"]
            high = market_data["high"]
            low = market_data["low"]
            
            daily_range_pct = ((high - low) / last_price) * 100 if last_price > 0 else 4.0
            if daily_range_pct <= 0:
                daily_range_pct = 4.0
                
            vol_multiplier = max(0.5, min(2.5, daily_range_pct / 4.0))
            
            pred_direction = direction_upper
            if not pred_direction or pred_direction == "NEUTRAL":
                pred_direction = "LONG" if (price_change_pct >= 0 or avg_sentiment >= 0) else "SHORT"
                
            if pred_direction == "LONG":
                entry_min = last_price * (1.0 - 0.012 * vol_multiplier)
                entry_max = last_price * (1.0 + 0.002 * vol_multiplier)
                tp1 = last_price * (1.0 + 0.015 * vol_multiplier)
                tp2 = last_price * (1.0 + 0.035 * vol_multiplier)
                tp3 = last_price * (1.0 + 0.060 * vol_multiplier)
                sl = last_price * (1.0 - 0.030 * vol_multiplier)
                
                explanation = (
                    f"Estrategia alcista (LONG) sugerida con precio actual de {last_price:.4f} USDT. "
                    f"Se aconseja entrar en compras escalonadas dentro del rango ante retrocesos leves. "
                    f"Objetivos ajustados a la volatilidad de Binance ({daily_range_pct:.1f}%)."
                )
            else: # SHORT
                entry_min = last_price * (1.0 - 0.002 * vol_multiplier)
                entry_max = last_price * (1.0 + 0.012 * vol_multiplier)
                tp1 = last_price * (1.0 - 0.015 * vol_multiplier)
                tp2 = last_price * (1.0 - 0.035 * vol_multiplier)
                tp3 = last_price * (1.0 - 0.060 * vol_multiplier)
                sl = last_price * (1.0 + 0.030 * vol_multiplier)
                
                explanation = (
                    f"Estrategia bajista (SHORT) sugerida con precio actual de {last_price:.4f} USDT. "
                    f"Se aconseja entrar en ventas escalonadas dentro del rango en rebotes de precio. "
                    f"Objetivos ajustados a la volatilidad de Binance ({daily_range_pct:.1f}%)."
                )
            
            if vol_multiplier >= 1.8:
                validity_mins = 30
                validity_desc = "Volatilidad extrema. Recomendación válida por un período muy corto (~30 min). Gestione el riesgo estrictamente."
            elif vol_multiplier >= 1.2:
                validity_mins = 60
                validity_desc = "Volatilidad de mercado moderada-alta. Recomendación válida por aprox. 60 min."
            elif vol_multiplier <= 0.6:
                validity_mins = 240
                validity_desc = "Baja volatilidad de precio. Recomendación válida por un período largo de hasta 4 horas (240 min)."
            else:
                validity_mins = 120
                validity_desc = "Volatilidad estándar. Recomendación válida por aprox. 2 horas (120 min)."
                
            prediction = {
                "direction": pred_direction,
                "entry_min": format_price_precision(entry_min, last_price),
                "entry_max": format_price_precision(entry_max, last_price),
                "tp1": format_price_precision(tp1, last_price),
                "tp2": format_price_precision(tp2, last_price),
                "tp3": format_price_precision(tp3, last_price),
                "sl": format_price_precision(sl, last_price),
                "volatility_multiplier": round(vol_multiplier, 2),
                "explanation": explanation,
                "validity_mins": validity_mins,
                "validity_desc": validity_desc
            }

        result = {
            "coin": coin_clean,
            "direction": direction_upper or "NEUTRAL",
            "viability_score": final_score,
            "verdict": verdict,
            "sentiment_summary": sentiment_summary,
            "news": news_items,
            "market_data": market_data,
            "technical_data": technical_data,
            "futures_data": futures_data,
            "btc_correlation": {
                "btc_trend": btc_trend,
                "aligned": (direction_upper == "LONG" and btc_trend == "BULLISH") or (direction_upper == "SHORT" and btc_trend == "BEARISH") if direction_upper in ["LONG", "SHORT"] else True
            },
            "breakdown": {
                "sentiment": round(sentiment_pct, 1),
                "momentum": round(momentum_score, 1),
                "technical": round(tech_score, 1),
                "volume": round(vol_score, 1),
                "futures": round(futures_score, 1),
                "history": round(history_score, 1),
                "alignment": round(align_score, 1)
            },
            "recommendations": suggestions,
            "prediction": prediction
        }
        VIABILITY_CACHE[cache_key] = {
            "timestamp": dt_now.now(),
            "result": result
        }
        return result
    finally:
        if db_created:
            db.close()

@app.get("/api/viability")
def get_viability(
    coin: str, 
    direction: Optional[str] = None, 
    w_sentiment: Optional[float] = None,
    w_momentum: Optional[float] = None,
    w_technical: Optional[float] = None,
    w_volume: Optional[float] = None,
    w_futures: Optional[float] = None,
    w_history: Optional[float] = None,
    db: Session = Depends(get_db)
):
    weights = None
    if any(w is not None for w in [w_sentiment, w_momentum, w_technical, w_volume, w_futures, w_history]):
        weights = {
            "sentiment": w_sentiment if w_sentiment is not None else 0.15,
            "momentum": w_momentum if w_momentum is not None else 0.15,
            "technical": w_technical if w_technical is not None else 0.20,
            "volume": w_volume if w_volume is not None else 0.15,
            "futures": w_futures if w_futures is not None else 0.15,
            "history": w_history if w_history is not None else 0.20
        }
    return compute_viability(coin, direction, db, weights)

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
    
    opportunities = {}
    for res in results:
        if isinstance(res, Exception) or not res or "viability_score" not in res:
            continue
        
        coin = res["coin"]
        direction = res["direction"]
        score = res["viability_score"]
        
        if coin not in opportunities:
            opportunities[coin] = res
        else:
            # Keep the direction with the higher score
            if score > opportunities[coin]["viability_score"]:
                opportunities[coin] = res
                
    # Sort opportunities by viability score descending
    sorted_opps = sorted(opportunities.values(), key=lambda x: x["viability_score"], reverse=True)
    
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
    import random
    # 1. Fetch closed signals from DB, limit to the 15 most recent to avoid API rate limits
    closed_signals = db.query(Signal).filter(
        Signal.status.in_(["CLOSED_PROFIT", "CLOSED_LOSS"])
    ).order_by(Signal.date.desc()).limit(15).all()
    
    if len(closed_signals) < 3:
        return {
            "status": "error",
            "message": f"No hay suficientes señales cerradas en la base de datos (mínimo 3, tienes {len(closed_signals)}).",
            "optimal_weights": {
                "sentiment": 0.15,
                "momentum": 0.15,
                "technical": 0.20,
                "volume": 0.15,
                "futures": 0.15,
                "history": 0.20
            },
            "accuracy_percent": 0.0,
            "signals_evaluated": len(closed_signals)
        }
        
    # 2. Extract features/breakdown for unique (coin, direction) combinations in parallel threads
    unique_keys = list(set((sig.coin, sig.direction) for sig in closed_signals))
    tasks = []
    for coin_name, dir_name in unique_keys:
        tasks.append(asyncio.to_thread(compute_viability, coin_name, dir_name, None))
        
    results = await asyncio.gather(*tasks, return_exceptions=True)
    
    cache = {}
    for idx, key in enumerate(unique_keys):
        res = results[idx]
        if not isinstance(res, Exception) and res and "breakdown" in res:
            cache[key] = res["breakdown"]
            
    data_points = []
    for sig in closed_signals:
        key = (sig.coin, sig.direction)
        if key in cache:
            data_points.append({
                "is_win": sig.status == "CLOSED_PROFIT",
                "breakdown": cache[key]
            })
            
    if len(data_points) < 2:
        return {
            "status": "error",
            "message": "No se pudieron obtener suficientes métricas válidas para las señales cerradas.",
            "optimal_weights": {
                "sentiment": 0.15,
                "momentum": 0.15,
                "technical": 0.20,
                "volume": 0.15,
                "futures": 0.15,
                "history": 0.20
            },
            "accuracy_percent": 0.0,
            "signals_evaluated": len(data_points)
        }

    # 3. Generate candidate weight combinations
    # Since we have 6 categories, let's generate random combinations that sum to 1.0
    rng = random.Random(42)
    best_weights = None
    best_score = -999.0
    best_accuracy = 0.0
    
    candidates = []
    # Always include current default weights
    candidates.append([0.15, 0.15, 0.20, 0.15, 0.15, 0.20])
    
    for _ in range(1000):
        parts = [rng.randint(1, 100) for _ in range(6)]
        total = sum(parts)
        w = [round(p / total, 2) for p in parts]
        diff = round(1.0 - sum(w), 2)
        w[-1] = round(w[-1] + diff, 2)
        candidates.append(w)
        
    # 4. Evaluate each candidate
    keys = ["sentiment", "momentum", "technical", "volume", "futures", "history"]
    for w in candidates:
        weights_dict = {keys[i]: w[i] for i in range(6)}
        
        tp, tn, fp, fn = 0, 0, 0, 0
        win_scores = []
        loss_scores = []
        
        for dp in data_points:
            bd = dp["breakdown"]
            score = sum(bd[k] * weights_dict[k] for k in keys)
            
            is_trade = score >= 60.0
            if dp["is_win"]:
                win_scores.append(score)
                if is_trade:
                    tp += 1
                else:
                    fn += 1
            else:
                loss_scores.append(score)
                if is_trade:
                    fp += 1
                else:
                    tn += 1
                    
        total = len(data_points)
        accuracy = (tp + tn) / total if total > 0 else 0.0
        
        avg_win = sum(win_scores) / len(win_scores) if win_scores else 0.0
        avg_loss = sum(loss_scores) / len(loss_scores) if loss_scores else 0.0
        separation = avg_win - avg_loss
        
        combination_score = accuracy * 1000.0 + separation
        
        if combination_score > best_score:
            best_score = combination_score
            best_accuracy = accuracy
            best_weights = weights_dict
            
    return {
        "status": "success",
        "optimal_weights": best_weights,
        "accuracy_percent": round(best_accuracy * 100, 1),
        "signals_evaluated": len(data_points),
        "message": f"Optimización completada con éxito. Evaluadas {len(data_points)} señales cerradas."
    }

if __name__ == "__main__":
    uvicorn.run("main:app", host="127.0.0.1", port=8000, reload=True)
