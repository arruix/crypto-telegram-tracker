export interface CryptoSignal {
  id: string;
  date: string;
  coin: string;
  direction: 'LONG' | 'SHORT';
  leverage: string;
  entryPrice: number;
  targets: number[];
  stopLoss?: number;
  status: 'ACTIVE' | 'CLOSED_PROFIT' | 'CLOSED_LOSS' | 'CANCELLED';
  maxTargetHit: number;
  maxProfitPercent: number;
  reached100Percent: boolean;
  sourceMessageId?: number;
  successProbability?: number;
  durationStr?: string;
  latestTargetName?: string;
  timeToTargetStr?: string;
  notes?: string;
}

export interface SignalUpdate {
  id: string;
  signalId?: string;
  coin: string;
  targetHit?: number;
  profitPercent?: number;
  rawText: string;
  date: string;
  messageId: number;
}

const API_BASE = 'http://localhost:8000/api';

export async function getSignals(): Promise<CryptoSignal[]> {
  const res = await fetch(`${API_BASE}/signals`);
  if (!res.ok) throw new Error('Error al obtener señales del servidor');
  const data = await res.json();
  
  return data.map((s: any) => ({
    id: s.id,
    date: s.date,
    coin: s.coin,
    direction: s.direction,
    leverage: s.leverage,
    entryPrice: s.entry_price,
    targets: s.targets,
    stopLoss: s.stop_loss,
    status: s.status,
    maxTargetHit: s.max_target_hit,
    maxProfitPercent: s.max_profit_percent,
    reached100Percent: s.reached_100_percent,
    sourceMessageId: s.source_message_id,
    successProbability: s.success_probability,
    durationStr: s.duration_str,
    latestTargetName: s.latest_target_name,
    timeToTargetStr: s.time_to_target_str,
    notes: s.notes,
  }));
}

export async function getUpdates(): Promise<SignalUpdate[]> {
  const res = await fetch(`${API_BASE}/updates`);
  if (!res.ok) throw new Error('Error al obtener actualizaciones del servidor');
  const data = await res.json();
  
  return data.map((u: any) => ({
    id: u.id,
    signalId: u.signal_id,
    coin: u.coin,
    targetHit: u.target_hit,
    profitPercent: u.profit_percent,
    rawText: u.raw_text,
    date: u.date,
    messageId: u.message_id,
  }));
}

export async function updateSignal(
  id: string,
  payload: {
    status: string;
    maxProfitPercent: number;
    maxTargetHit: number;
    notes: string;
  }
): Promise<void> {
  const res = await fetch(`${API_BASE}/signals/${id}`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      status: payload.status,
      max_profit_percent: payload.maxProfitPercent,
      max_target_hit: payload.maxTargetHit,
      notes: payload.notes,
    }),
  });
  if (!res.ok) throw new Error('Error al actualizar señal en el servidor');
}

export async function deleteSignal(id: string): Promise<void> {
  const res = await fetch(`${API_BASE}/signals/${id}`, {
    method: 'DELETE',
  });
  if (!res.ok) throw new Error('Error al eliminar señal del servidor');
}

export async function syncChannelHistory(limit: number = 300): Promise<{
  signalsImported: number;
  updatesImported: number;
  totalSignals: number;
  totalUpdates: number;
}> {
  const res = await fetch(`${API_BASE}/sync?limit=${limit}`, {
    method: 'POST',
  });
  if (!res.ok) {
    const errorData = await res.json().catch(() => ({}));
    throw new Error(errorData.detail || 'Error al sincronizar historial con Telegram');
  }
  const s = await res.json();
  return {
    signalsImported: s.signals_imported,
    updatesImported: s.updates_imported,
    totalSignals: s.total_signals,
    totalUpdates: s.total_updates,
  };
}

export async function resetDatabase(): Promise<void> {
  const res = await fetch(`${API_BASE}/reset`, {
    method: 'POST',
  });
  if (!res.ok) throw new Error('Error al reiniciar base de datos');
}

export interface NewsItem {
  title: string;
  link: string;
  date: string;
  source: string;
  sentiment: 'BULLISH' | 'BEARISH' | 'NEUTRAL';
  score: number;
}

export interface MarketData {
  last_price: number;
  price_change_percent: number;
  volume: number;
  quote_volume: number;
  high: number;
  low: number;
}

export interface MarketPrediction {
  direction: 'LONG' | 'SHORT';
  entry_min: number;
  entry_max: number;
  tp1: number;
  tp2: number;
  tp3: number;
  sl: number;
  volatility_multiplier: number;
  explanation: string;
  validity_mins: number;
  validity_desc: string;
}

export interface ViabilityAnalysis {
  coin: string;
  direction: string;
  viability_score: number;
  verdict: string;
  sentiment_summary: string;
  news: NewsItem[];
  market_data: MarketData | null;
  technical_data?: {
    rsi: number;
    ema_50: number;
    ema_200: number;
    volume_spike: boolean;
    current_volume: number;
    avg_volume_24h: number;
    trend: string;
    tf_15m_rsi: number;
    tf_15m_trend: string;
    tf_4h_rsi: number;
    tf_4h_trend: string;
  } | null;
  futures_data?: {
    funding_rate: number;
    long_short_ratio: number;
    sentiment: string;
    open_interest_change_1h: number;
    whale_activity: string;
  } | null;
  btc_correlation?: {
    btc_trend: string;
    aligned: boolean;
  } | null;
  breakdown: {
    sentiment: number;
    momentum: number;
    alignment: number;
    history: number;
    technical?: number;
    volume?: number;
    futures?: number;
  };
  recommendations: string[];
  prediction?: MarketPrediction | null;
}

export async function getSignalViability(
  coin: string, 
  direction?: string,
  weights?: {
    sentiment: number;
    momentum: number;
    technical: number;
    volume: number;
    futures: number;
    history: number;
  }
): Promise<ViabilityAnalysis> {
  const url = new URL(`${API_BASE}/viability`);
  url.searchParams.append('coin', coin);
  if (direction) {
    url.searchParams.append('direction', direction);
  }
  if (weights) {
    url.searchParams.append('w_sentiment', weights.sentiment.toString());
    url.searchParams.append('w_momentum', weights.momentum.toString());
    url.searchParams.append('w_technical', weights.technical.toString());
    url.searchParams.append('w_volume', weights.volume.toString());
    url.searchParams.append('w_futures', weights.futures.toString());
    url.searchParams.append('w_history', weights.history.toString());
  }
  const res = await fetch(url.toString());
  if (!res.ok) {
    const errorData = await res.json().catch(() => ({}));
    throw new Error(errorData.detail || 'Error al calcular la viabilidad en el servidor');
  }
  return res.json();
}

export interface ScannedOpportunity {
  coin: string;
  direction: 'LONG' | 'SHORT';
  viability_score: number;
  sentiment_summary: string;
  last_price: number;
  price_change_percent: number;
  verdict: string;
  validity_mins?: number;
}

export async function getMarketScan(): Promise<ScannedOpportunity[]> {
  const res = await fetch(`${API_BASE}/scan`);
  if (!res.ok) {
    const errorData = await res.json().catch(() => ({}));
    throw new Error(errorData.detail || 'Error al escanear el mercado');
  }
  return res.json();
}

export interface BacktestOptimizeResult {
  status: string;
  optimal_weights: {
    sentiment: number;
    momentum: number;
    technical: number;
    volume: number;
    futures: number;
    history: number;
  };
  accuracy_percent: number;
  signals_evaluated: number;
  message: string;
}

export async function runBacktestOptimization(): Promise<BacktestOptimizeResult> {
  const res = await fetch(`${API_BASE}/backtest-optimize`);
  if (!res.ok) {
    const errorData = await res.json().catch(() => ({}));
    throw new Error(errorData.detail || 'Error al optimizar pesos en el servidor');
  }
  return res.json();
}
