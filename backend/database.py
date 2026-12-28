import os
import json
from datetime import datetime
from sqlalchemy import create_engine, Column, String, Float, Integer, Boolean, DateTime, ForeignKey
from sqlalchemy.orm import declarative_base, sessionmaker, relationship
from dotenv import load_dotenv

# Load configurations
load_dotenv()

# Read Database URL from .env, fallback to SQLite if not provided
DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./signals.db")

# Conditional parameters (check_same_thread is SQLite-specific)
engine_args = {}
if DATABASE_URL.startswith("sqlite"):
    engine_args["connect_args"] = {"check_same_thread": False}

engine = create_engine(DATABASE_URL, **engine_args)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()

class Signal(Base):
    __tablename__ = "signals"

    id = Column(String, primary_key=True, index=True)
    date = Column(DateTime, default=datetime.utcnow)
    coin = Column(String, index=True)
    direction = Column(String)  # 'LONG', 'SHORT'
    leverage = Column(String)
    entry_price = Column(Float)
    targets_json = Column(String)  # Stored as JSON array string, e.g. "[13.826, 13.963]"
    stop_loss = Column(Float, nullable=True)
    status = Column(String)  # 'ACTIVE', 'CLOSED_PROFIT', 'CLOSED_LOSS', 'CANCELLED'
    max_target_hit = Column(Integer, default=0)
    max_profit_percent = Column(Float, default=0.0)
    reached_100_percent = Column(Boolean, default=False)
    source_message_id = Column(Integer, nullable=True)
    notes = Column(String, nullable=True)
    success_probability = Column(Float, nullable=True)

    updates = relationship("Update", back_populates="signal", cascade="all, delete-orphan")

    @property
    def targets(self):
        if not self.targets_json:
            return []
        try:
            return json.loads(self.targets_json)
        except Exception:
            return []

    @targets.setter
    def targets(self, value):
        self.targets_json = json.dumps(value)

class Update(Base):
    __tablename__ = "updates"

    id = Column(String, primary_key=True, index=True)
    signal_id = Column(String, ForeignKey("signals.id"), nullable=True)
    coin = Column(String)
    target_hit = Column(Integer, nullable=True)
    profit_percent = Column(Float, nullable=True)
    raw_text = Column(String)
    date = Column(DateTime)
    message_id = Column(Integer)

    signal = relationship("Signal", back_populates="updates")

class SignalEvaluation(Base):
    __tablename__ = "signal_evaluations"

    signal_id = Column(String, ForeignKey("signals.id"), primary_key=True, index=True)
    real_outcome = Column(String)  # 'WIN', 'LOSS', 'EXPIRED', 'NO_DATA'
    real_r = Column(Float, nullable=True)
    sl_price = Column(Float, nullable=True)
    tp1_price = Column(Float, nullable=True)
    sl_method = Column(String, nullable=True)
    fee_r = Column(Float, nullable=True)
    candles_checked = Column(Integer, default=0)
    hit_time = Column(DateTime, nullable=True)
    evaluated_at = Column(DateTime)

def init_db():
    Base.metadata.create_all(bind=engine)
    
    # Check if column exists, if not add it (SQLite simple migration)
    from sqlalchemy import inspect, text
    inspector = inspect(engine)
    columns = [col['name'] for col in inspector.get_columns('signals')]
    if 'success_probability' not in columns:
        with engine.begin() as conn:
            conn.execute(text("ALTER TABLE signals ADD COLUMN success_probability FLOAT"))
            print("Database migrated: success_probability column added to signals table.")
