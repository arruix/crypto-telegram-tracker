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

def compute_viability(coin: str, direction: Optional[str] = None, db: Session = None):
    # Dynamic database session management if not provided (important for thread safety)
    db_created = False
    if db is None:
        db = SessionLocal()
        db_created = True
        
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

        # 1. Fetch Google News RSS feed
        news_items = []
        avg_sentiment = 0.0
        try:
            query = f"{coin_clean} crypto news"
            encoded_query = urllib.parse.quote(query)
            url = f"https://news.google.com/rss/search?q={encoded_query}&hl=en-US&gl=US&ceid=US:en"
            
            headers = {
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
            }
            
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
            
        # 2. Fetch Binance Ticker
        market_data = None
        try:
            symbol = f"{coin_clean}USDT"
            url = f"https://api.binance.com/api/v3/ticker/24hr?symbol={symbol}"
            headers = {
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
            }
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
                
        # Combine scores with weights:
        # Sentiment (30%), Market Momentum (30%), Alignment (25%), Local History (15%)
        weighted_score = (
            (sentiment_pct * 0.3) +
            (momentum_score * 0.3) +
            (align_score * 0.25) +
            (history_score * 0.15)
        )
        
        # Cap final score between 10.0% and 98.0%
        final_score = round(max(10.0, min(98.0, weighted_score)), 1)
        
        # Verdict text in Spanish
        if final_score >= 80.0:
            verdict = f"EXCELENTE VIABILIDAD ({final_score}%). El análisis de noticias es mayoritariamente alcista y la tendencia de mercado en Binance acompaña firmemente la dirección. Gran oportunidad para seguir la predicción."
            sentiment_summary = "Altamente Alcista"
        elif final_score >= 60.0:
            verdict = f"VIABLE / FAVORABLE ({final_score}%). Condiciones generales de mercado y sentimiento de noticias positivos. Es un buen momento para seguir la señal, con gestión de riesgo estándar."
            sentiment_summary = "Favorable"
        elif final_score >= 40.0:
            verdict = f"PRECAUCIÓN / NEUTRAL ({final_score}%). Señales encontradas. El sentimiento de noticias o la tendencia de mercado muestran contradicciones menores. Se aconseja reducir apalancamiento (leverage) o esperar confirmación."
            sentiment_summary = "Neutral"
        else:
            verdict = f"RIESGO ELEVADO / EVITAR ({final_score}%). Fuertes discrepancias entre la predicción de Telegram y la tendencia actual de Binance o noticias negativas sobre {coin_clean}. Se sugiere abstenerse de entrar."
            sentiment_summary = "Bajista / De Riesgo"

        # Actionable suggestions in Spanish
        suggestions = []
        if final_score >= 80.0:
            suggestions = [
                "Ejecutar posición con apalancamiento estándar del canal (ej. 10x-20x)",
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
            
            # Calculate daily volatility index (default to 4% if range is zero)
            daily_range_pct = ((high - low) / last_price) * 100 if last_price > 0 else 4.0
            if daily_range_pct <= 0:
                daily_range_pct = 4.0
                
            # Volatility multiplier (relative to a 4% average daily range)
            vol_multiplier = max(0.5, min(2.5, daily_range_pct / 4.0))
            
            # Determine active prediction direction (default to LONG if neutral and no clear sign)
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
            
            # Calculate estimated validity window based on volatility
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

        return {
            "coin": coin_clean,
            "direction": direction_upper or "NEUTRAL",
            "viability_score": final_score,
            "verdict": verdict,
            "sentiment_summary": sentiment_summary,
            "news": news_items,
            "market_data": market_data,
            "breakdown": {
                "sentiment": round(sentiment_pct, 1),
                "momentum": round(momentum_score, 1),
                "alignment": round(align_score, 1),
                "history": round(history_score, 1)
            },
            "recommendations": suggestions,
            "prediction": prediction
        }
    finally:
        if db_created:
            db.close()

@app.get("/api/viability")
def get_viability(coin: str, direction: Optional[str] = None, db: Session = Depends(get_db)):
    return compute_viability(coin, direction, db)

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

if __name__ == "__main__":
    uvicorn.run("main:app", host="127.0.0.1", port=8000, reload=True)
