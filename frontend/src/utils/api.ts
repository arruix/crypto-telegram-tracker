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

export const API_BASE = 'http://localhost:8000/api';
const ADMIN_TOKEN = (import.meta.env.VITE_ADMIN_TOKEN as string | undefined) || '';
export function adminHeaders(extra: Record<string, string> = {}): Record<string, string> {
  return ADMIN_TOKEN ? { ...extra, 'X-Admin-Token': ADMIN_TOKEN } : { ...extra };
}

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
  atr?: number;
  sl_atr_mult?: number;
  snap_to?: string;
  pdh?: number | null;
  pdl?: number | null;
  vwap?: number | null;
}

export interface LiquidationCluster {
  leverage: string;
  price: number;
  pct_change: number;
  risk: string;
  kind?: 'SHORT_LIQ' | 'LONG_LIQ';
  count?: number;
  notional?: number;
}

export interface WhaleRadar {
  bias: 'COMPRAN' | 'VENDEN' | 'MIXTO';
  score: number;
  print_count: number;
  buy_usd: number;
  sell_usd: number;
  delta_usd: number;
  threshold_usd: number;
  largest: { side: 'BUY' | 'SELL'; usd: number; price: number }[];
  bid_wall: { price: number; usd: number; side: string } | null;
  ask_wall: { price: number; usd: number; side: string } | null;
  verdict: string;
}

export interface SrLevel {
  price: number;
  dist_pct: number;
  source: string;
  touches: number;
  role: 'RESISTANCE' | 'SUPPORT';
}

export interface SrLevels {
  tf: string;
  resistance: SrLevel | null;
  support: SrLevel | null;
  above: SrLevel[];
  below: SrLevel[];
  verdict: string;
}

export interface ViabilityAnalysis {
  coin: string;
  direction: string;
  viability_score: number;
  verdict: string;
  verdict_level?: 'EXCELENTE' | 'VIABLE' | 'PRECAUCION' | 'EVITAR';
  base_verdict_level?: 'EXCELENTE' | 'VIABLE' | 'PRECAUCION' | 'EVITAR';
  long_adjustments?: string[];
  long_mode?: 'observe_only' | null;
  long_mode_label?: string | null;
  long_mode_note?: string | null;
  long_features?: {
    dist_ema50_atr_1h: number | null;
    change_24h: number | null;
    btc_change_24h: number | null;
  };
  shadow_long_signals?: {
    bar_ts: number | null;
    note?: string;
    L1: { triggered: boolean; order_type?: string; entry_ref?: number; sl?: number; tp1?: number; tp2?: number };
    L9: { triggered: boolean; order_type?: string; entry?: number; sl?: number; tp1?: number; tp2?: number; expiry_bars?: number };
  } | null;
  weights_used?: Record<string, number>;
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
    atr?: number;
    atr_1h?: number;
    pdh?: number | null;
    pdl?: number | null;
    vwap?: number | null;
    volume_flow?: {
      window: string;
      buy_quote: number;
      sell_quote: number;
      delta_quote: number;
      delta_pct: number;
      taker_ratio: number;
      flow: 'ENTRANDO' | 'SALIENDO' | 'MIXTO';
      last_bar_delta_pct: number;
      last_bar_flow: 'ENTRANDO' | 'SALIENDO' | 'MIXTO';
    } | null;
    price_stretch?: {
      status: 'INFLADO' | 'ESTIRADO' | 'JUSTO' | 'DEBIL' | 'DEPRIMIDO';
      score: number;
      vwap_pct: number;
      atr_stretch: number;
      ema50_pct: number;
      premium_pct: number;
      notes: string[];
      verdict: string;
    } | null;
    ema_structure?: {
      setup: 'RETEST' | 'HOLDING' | 'CHASE' | 'CHOP' | 'CONTRA' | 'NONE';
      stack: 'ALCISTA' | 'BAJISTA' | 'PLANO';
      ema50_pct: number;
      ema200_pct: number;
      dist_50_atr: number;
      near_50: boolean;
      near_200: boolean;
      retest_50: boolean;
      ema50_rising: boolean;
      action: 'LIMIT_RETEST' | 'ESPERAR' | 'OK' | 'CUIDADO' | 'CONTRA';
      verdict: string;
      notes: string[];
    } | null;
    ema_ribbon?: {
      state: 'COMPRIMIDO' | 'IGNICION' | 'EXPANDIDO' | 'NEUTRO' | 'NONE';
      width_pct: number;
      width_prev_pct: number;
      ema10: number;
      ema20: number;
      ema50: number;
      ema200: number;
      long_score: number;
      bias: 'LONG' | 'WATCH_LONG' | 'WATCH' | 'LATE';
      price_vs_ribbon: 'ABOVE' | 'INSIDE' | 'BELOW';
      verdict: string;
      notes: string[];
    } | null;
    sar_confluence?: {
      state: 'TRIPLE_LONG' | 'TRIPLE_SHORT' | 'PARTIAL_LONG' | 'PARTIAL_SHORT' | 'EXTENDED_LONG' | 'EXTENDED_SHORT' | 'NEUTRAL';
      sar_side: 'LONG' | 'SHORT' | 'NEUTRAL';
      sar_value: number;
      sar_15m_side?: 'LONG' | 'SHORT' | null;
      sar_15m_value?: number | null;
      bars_since_flip: number;
      bars_15m_since_flip?: number | null;
      fresh_flip: boolean;
      sar_dist_pct: number;
      sar_dist_atr: number;
      af: number;
      oi_change_1h: number;
      oi_rising: boolean;
      vol_ratio: number;
      vol_rising: boolean;
      wick_warning: boolean;
      funding_overheated: boolean;
      pillars_met: number;
      score: number;
      verdict: string;
      notes: string[];
    } | null;
    bollinger_bands?: {
      middle: number;
      upper: number;
      lower: number;
      bandwidth: number;
      percentile: number;
      is_squeeze: boolean;
      position: 'UPPER_TOUCH' | 'LOWER_TOUCH' | 'INSIDE_UPPER' | 'INSIDE_LOWER' | 'MIDDLE';
      signal_desc: string;
    } | null;
    sr_levels?: SrLevels | null;
  } | null;
  futures_data?: {
    funding_rate: number;
    long_short_ratio: number;
    sentiment: string;
    open_interest_change_1h: number;
    whale_activity: string;
    taker_buy_sell_ratio?: number;
    top_trader_ls_ratio?: number;
    taker_bias?: 'BUYERS' | 'SELLERS' | 'NEUTRAL';
    taker_buy_vol?: number;
    taker_sell_vol?: number;
    premium_pct?: number;
    mark_price?: number;
    index_price?: number;
    liq_clusters?: LiquidationCluster[];
    recent_short_liquidations?: number;
    recent_long_liquidations?: number;
    whale_radar?: WhaleRadar | null;
  } | null;
  btc_correlation?: {
    btc_trend: string;
    regime?: 'RISK_ON' | 'RISK_OFF' | 'MIXED';
    impulse?: 'STRONG' | 'MILD' | 'FLAT';
    change_1h?: number | null;
    change_4h?: number | null;
    change_24h?: number | null;
    corr?: number | null;
    coupled?: boolean;
    aligned: boolean;
    score?: number;
    verdict?: string;
    notes?: string[];
  } | null;
  breakdown: {
    sentiment: number;
    momentum: number;
    alignment: number;
    history: number;
    technical?: number;
    volume?: number;
    futures?: number;
    btc?: number;
  };
  recommendations: string[];
  prediction?: MarketPrediction | null;
  is_futures_only?: boolean;
  is_futures_analyzed?: boolean;
  history_candles_count?: number;
  short_squeeze_analysis?: {
    probability_score: number;
    risk_level: 'LOW' | 'MEDIUM' | 'HIGH' | 'CRITICAL';
    factors: {
      funding_rate_status: string;
      oi_status: string;
      ls_ratio_status: string;
      recent_liquidations_count: number;
    };
    liquidation_clusters: LiquidationCluster[];
    verdict: string;
  } | null;
  okx_data?: {
    source: string;
    inst_id: string;
    last_price: number;
    change_24h_pct: number;
    funding_rate: number | null;
    funding_rate_pct: number | null;
    open_interest_ccy: number | null;
    open_interest_usd: number | null;
  } | null;
  smart_entry_advisor?: {
    status: 'IMMEDIATE_ENTRY' | 'PULLBACK_RECOMMENDED' | 'AVOID_EXHAUSTION';
    exhaustion_score: number;
    exhaustion_level: 'LOW' | 'MEDIUM' | 'HIGH' | 'CRITICAL';
    suggested_entry_low: number | null;
    suggested_entry_high: number | null;
    planned_entry?: number | null;
    wait_pct?: number;
    order_type?: 'MARKET' | 'LIMIT' | 'WAIT';
    no_entry?: boolean;
    snap_to?: string;
    rationale: string;
  } | null;
}

export async function getSignalViability(
  coin: string, 
  direction?: string,
  // Only pass weights when the user customized them. Otherwise the backend applies
  // its shared defaults (backend/long_rules.py DEFAULT_VIABILITY_WEIGHTS) and
  // returns the score and verdict that the UI displays as-is.
  weights?: {
    sentiment: number;
    momentum: number;
    technical: number;
    volume: number;
    futures: number;
    history: number;
    btc?: number;
  } | null,
  market?: string
): Promise<ViabilityAnalysis> {
  const url = new URL(`${API_BASE}/viability`);
  url.searchParams.append('coin', coin);
  if (direction) {
    url.searchParams.append('direction', direction);
  }
  if (market) {
    url.searchParams.append('market', market);
  }
  if (weights) {
    url.searchParams.append('w_sentiment', weights.sentiment.toString());
    url.searchParams.append('w_momentum', weights.momentum.toString());
    url.searchParams.append('w_technical', weights.technical.toString());
    url.searchParams.append('w_volume', weights.volume.toString());
    url.searchParams.append('w_futures', weights.futures.toString());
    url.searchParams.append('w_history', weights.history.toString());
    url.searchParams.append('w_btc', (weights.btc ?? 0.15).toString());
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
  long_mode?: 'observe_only' | null;
  verdict_level?: string;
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

export interface FundingBoardRow {
  coin: string;
  symbol: string;
  funding_rate: number;
  funding_rate_pct: number;
  next_funding_time: number;
  ms_left: number;
  eta: string;
  interval_hours: number;
  collect_side: 'LONG' | 'SHORT' | 'NEUTRAL';
  payer_side: 'LONG' | 'SHORT' | 'NEUTRAL';
  mark_price: number;
}

export interface FundingBoard {
  updated_at: number;
  count: number;
  soonest: FundingBoardRow[];
  latest: FundingBoardRow[];
  highest_abs: FundingBoardRow[];
}

export async function getFundingBoard(): Promise<FundingBoard> {
  const res = await fetch(`${API_BASE}/funding-board`);
  if (!res.ok) {
    const errorData = await res.json().catch(() => ({}));
    throw new Error(errorData.detail || 'Error al leer el tablero de funding');
  }
  return res.json();
}

export interface SqueezeScanRow {
  coin: string;
  symbol: string;
  last_price: number;
  price_change_percent: number;
  quote_volume: number;
  funding_rate: number;
  vol_ratio_1h: number;
  change_3h_pct: number;
  oi_change_1h: number;
  taker_buy_sell_ratio: number;
  long_short_ratio: number;
  last_hour_green: boolean;
  side: 'LONG' | 'SHORT';
  score: number;
  squeeze_score: number;
  squeeze_risk: 'NONE' | 'LOW' | 'MEDIUM' | 'HIGH';
  setup: 'SQUEEZE_ARRANQUE' | 'VOLUMEN_ARRANQUE' | 'SQUEEZE' | 'WATCH';
  notes: string[];
  window?: string;
  hunt?: boolean;
  window_label?: string;
  path?: 'LIMPIO' | 'DUMP' | 'SUCIO' | 'NEUTRO';
  path_label?: string;
  invalidation?: number;
  vol_break_15m?: boolean;
  vol_15m_ratio?: number;
  sar_side?: 'LONG' | 'SHORT' | null;
  sar_bars?: number | null;
  sar_triple?: boolean;
  stage?: 'TEMPRANO' | 'PULLBACK' | 'TARDE';
  order_type?: 'MARKET' | 'LIMIT';
  planned_entry?: number;
  dist_ema21_atr?: number;
  rsi_5m?: number;
  change_15m_pct?: number;
  change_30m_pct?: number;
  oi_change_15m?: number;
  sr_levels?: SrLevels | null;
}

export interface SqueezeScan {
  updated_at: number;
  count: number;
  scanned: number;
  items: SqueezeScanRow[];
  window?: string;
  hunt?: boolean;
  window_label?: string;
}

export async function getSqueezeScan(): Promise<SqueezeScan> {
  const res = await fetch(`${API_BASE}/squeeze-scan`);
  if (!res.ok) {
    const errorData = await res.json().catch(() => ({}));
    throw new Error(errorData.detail || 'Error al escanear arranques del mercado');
  }
  return res.json();
}

export interface EmaRibbonScanRow {
  coin: string;
  symbol: string;
  last_price: number;
  price_change_percent: number;
  quote_volume: number;
  range_pct_24h: number;
  vol_ratio_1h: number;
  change_3h_pct: number;
  long_score: number;
  ribbon_state: 'COMPRIMIDO' | 'IGNICION' | 'EXPANDIDO' | 'NEUTRO' | 'NONE';
  ribbon_bias: 'LONG' | 'WATCH_LONG' | 'WATCH' | 'LATE';
  width_pct: number;
  width_prev_pct: number;
  price_vs_ribbon: 'ABOVE' | 'INSIDE' | 'BELOW';
  verdict: string;
  notes: string[];
  sr_levels?: SrLevels | null;
}

export interface EmaRibbonScan {
  updated_at: number;
  count: number;
  scanned: number;
  items: EmaRibbonScanRow[];
}

export async function getEmaRibbonScan(): Promise<EmaRibbonScan> {
  const res = await fetch(`${API_BASE}/ema-ribbon-scan`);
  if (!res.ok) {
    const errorData = await res.json().catch(() => ({}));
    throw new Error(errorData.detail || 'Error al escanear ribbon EMA');
  }
  return res.json();
}

export interface EmaCrossScanRow {
  coin: string;
  symbol: string;
  last_price: number;
  price_change_percent: number;
  quote_volume: number;
  event: 'GOLDEN' | 'DEATH' | 'NONE';
  bars_ago: number | null;
  ema10: number | null;
  ema20: number | null;
  ema50: number | null;
  ema200: number | null;
  spread_pct: number | null;
  price_vs_10_pct: number | null;
  price_vs_50_pct: number | null;
  last_hurdle: '20' | '50' | '200' | null;
  stacked: boolean;
  score: number;
  fresh: boolean;
  side: 'LONG' | 'SHORT' | null;
  verdict: string;
  notes: string[];
  sr_levels?: SrLevels | null;
}

export interface EmaCrossScan {
  updated_at: number;
  count: number;
  scanned: number;
  items: EmaCrossScanRow[];
}

export async function getEmaCrossScan(): Promise<EmaCrossScan> {
  const res = await fetch(`${API_BASE}/ema-cross-scan`);
  if (!res.ok) {
    const errorData = await res.json().catch(() => ({}));
    throw new Error(errorData.detail || 'Error al escanear golden/death cross');
  }
  return res.json();
}

export type VolBreakoutState = 'CONFIRMADA' | 'EN_CURSO' | 'PARCIAL' | 'ABSORCION' | 'FALLIDA';

export interface VolBreakoutRow {
  coin: string;
  symbol: string;
  last_price: number;
  price_change_percent: number;
  quote_volume: number;
  state: VolBreakoutState;
  side: 'LONG' | 'SHORT' | null;
  level: number | null;
  range_high: number | null;
  range_low: number | null;
  bars_ago: number | null;
  vol_ratio: number;
  body_ratio?: number;
  taker_buy_pct?: number;
  oi_change_1h: number | null;
  holding?: boolean;
  retest?: boolean;
  beyond_atr?: number;
  pillars?: Partial<Record<'close_beyond' | 'volume' | 'body' | 'flow' | 'oi' | 'hold', boolean>>;
  pillars_met?: number;
  score: number;
  verdict: string;
  notes: string[];
  sr_levels?: SrLevels | null;
}

export interface VolBreakoutScan {
  updated_at: number;
  count: number;
  scanned: number;
  items: VolBreakoutRow[];
}

export interface CoinOverview {
  updated_at: number;
  coin: string;
  symbol: string;
  last_price: number;
  price_change_percent: number;
  quote_volume: number;
  funding_rate: number;
  side: 'LONG' | 'SHORT';
  squeeze: SqueezeScanRow | null;
  ribbon: EmaRibbonScanRow | null;
  cross: EmaCrossScanRow | null;
  breakout: (Partial<Omit<VolBreakoutRow, 'state'>> & { state: VolBreakoutState | 'NONE' }) | null;
  scalp: ScalpScanRow | null;
  viability: {
    direction: 'LONG' | 'SHORT';
    viability_score: number;
    long_mode?: 'observe_only' | null;
    verdict: string;
    sentiment_summary: string;
    breakdown: ViabilityAnalysis['breakdown'];
    btc_correlation: ViabilityAnalysis['btc_correlation'];
    sar_confluence?: {
      state: string;
      sar_side: string;
      pillars_met: number;
      score: number;
      verdict: string;
    } | null;
    sr_levels?: SrLevels | null;
  } | null;
  sr_levels?: SrLevels | null;
}

export async function getCoinOverview(coin: string): Promise<CoinOverview> {
  const url = new URL(`${API_BASE}/coin-overview`);
  url.searchParams.append('coin', coin);
  const res = await fetch(url.toString());
  if (!res.ok) {
    const errorData = await res.json().catch(() => ({}));
    throw new Error(errorData.detail || 'No se pudo cargar la moneda anclada');
  }
  return res.json();
}

export async function getVolBreakoutScan(): Promise<VolBreakoutScan> {
  const res = await fetch(`${API_BASE}/vol-breakout-scan`);
  if (!res.ok) {
    const errorData = await res.json().catch(() => ({}));
    throw new Error(errorData.detail || 'Error al escanear rupturas volumétricas');
  }
  return res.json();
}

export type AlphaState = 'IMPULSO' | 'VIGILAR' | 'ESTIRADO' | 'DEBIL';

export interface AlphaScanRow {
  coin: string;
  name: string;
  symbol: string;
  alpha_id: string;
  chain: string;
  last_price: number;
  price_change_percent: number;
  range_pct_24h: number;
  quote_volume: number;
  liquidity: number;
  market_cap: number;
  holders: number;
  listed_cex: boolean;
  points_multiplier: number;
  perp_symbol: string | null;
  perp_coin: string | null;
  funding_rate: number | null;
  oi_change_1h: number | null;
  state: AlphaState;
  score: number;
  verdict: string;
  notes: string[];
  trend: 'ALCISTA' | 'BAJISTA' | 'MIXTA';
  rsi: number;
  ema10: number;
  ema20: number;
  ema50: number;
  ema200: number | null;
  dist_ema20_atr: number;
  atr_pct: number;
  change_4h_pct: number;
  vol_ratio_3h: number;
  book_volume_24h: number;
  inflated_volume: boolean;
  breakout: 'UP' | 'DOWN' | 'NONE';
  cross_event: 'GOLDEN' | 'DEATH' | 'NONE';
  cross_bars_ago: number | null;
  sr_levels: SrLevels;
}

export interface AlphaScan {
  updated_at: number;
  count: number;
  scanned: number;
  btc_regime: 'RISK_ON' | 'RISK_OFF' | 'MIXED';
  items: AlphaScanRow[];
}

export async function getAlphaScan(): Promise<AlphaScan> {
  const res = await fetch(`${API_BASE}/alpha-scan`);
  if (!res.ok) {
    const errorData = await res.json().catch(() => ({}));
    throw new Error(errorData.detail || 'Error al escanear Binance Alpha');
  }
  return res.json();
}

export interface SpotScanRow extends Omit<
  AlphaScanRow,
  'name' | 'alpha_id' | 'chain' | 'liquidity' | 'market_cap' | 'holders' | 'listed_cex' | 'points_multiplier' | 'vol_ratio_3h' | 'book_volume_24h' | 'inflated_volume'
> {
  vol_ratio_2h: number;
  taker_buy_pct: number;
  rel_btc_24h: number | null;
  btc_corr: number | null;
}

export interface SpotScan extends Omit<AlphaScan, 'items'> {
  items: SpotScanRow[];
}

export async function getSpotScan(): Promise<SpotScan> {
  const res = await fetch(`${API_BASE}/spot-scan`);
  if (!res.ok) {
    const errorData = await res.json().catch(() => ({}));
    throw new Error(errorData.detail || 'Error al escanear Binance Spot');
  }
  return res.json();
}

export interface ScalpRejection {
  state: 'NONE' | 'PINCHE' | 'RECHAZO';
  bias: 'LONG' | 'SHORT' | 'NONE';
  magnet: string | null;
  extreme: number;
  excursion_atr: number;
  retrace: number;
  mins_ago: number;
  label: string;
}

export interface ScalpScanRow {
  coin: string;
  symbol: string;
  last_price: number;
  price_change_percent: number;
  quote_volume: number;
  setup: 'GO' | 'WAIT' | 'NO';
  side: 'LONG' | 'SHORT' | 'NONE';
  score: number;
  ema9: number;
  ema21: number;
  rsi: number;
  atr: number;
  dist_9_atr: number;
  vol_ratio: number;
  flow: 'ENTRANDO' | 'SALIENDO' | 'MIXTO';
  entry: number;
  sl: number;
  tp: number;
  hold_mins: number;
  order_type: 'MARKET' | 'LIMIT';
  verdict: string;
  notes: string[];
  rejection?: ScalpRejection;
  window?: string;
  hunt?: boolean;
  window_label?: string;
  path?: 'LIMPIO' | 'DUMP' | 'SUCIO' | 'NEUTRO';
  path_label?: string;
  invalidation?: number;
  sr_levels?: SrLevels | null;
}

export interface ScalpScan {
  updated_at: number;
  count: number;
  scanned: number;
  items: ScalpScanRow[];
  window?: string;
  hunt?: boolean;
  window_label?: string;
}

export async function getScalpScan(): Promise<ScalpScan> {
  const res = await fetch(`${API_BASE}/scalp-scan`);
  if (!res.ok) {
    const errorData = await res.json().catch(() => ({}));
    throw new Error(errorData.detail || 'Error al escanear scalps');
  }
  return res.json();
}

export async function getScalpWatch(coin: string): Promise<ScalpScanRow> {
  const url = new URL(`${API_BASE}/scalp-watch`);
  url.searchParams.append('coin', coin);
  const res = await fetch(url.toString());
  if (!res.ok) {
    const errorData = await res.json().catch(() => ({}));
    throw new Error(errorData.detail || 'No se pudo monitorear esa moneda');
  }
  return res.json();
}

export interface SquareScanRow {
  coin: string;
  direction: 'LONG' | 'SHORT';
  mentions: number;
  snippets: string[];
  viability_score: number;
  verdict: string;
  sentiment_summary: string;
  last_price: number;
  price_change_percent: number;
  squeeze_risk?: 'LOW' | 'MEDIUM' | 'HIGH' | 'CRITICAL' | null;
}

export interface SquareScan {
  count: number;
  analyzed: number;
  extracted: { coin: string; mentions: number; direction: string; snippets: string[] }[];
  items: SquareScanRow[];
  message?: string | null;
}

export async function scanSquareFeed(text: string): Promise<SquareScan> {
  const res = await fetch(`${API_BASE}/square-scan`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ text }),
  });
  if (!res.ok) {
    const errorData = await res.json().catch(() => ({}));
    throw new Error(errorData.detail || 'Error al analizar el Square');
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

export interface MajorsCandle {
  o: number;
  h: number;
  l: number;
  c: number;
}

export interface MajorsAssetRow {
  coin: string;
  name: string;
  token_ticker: string;
  category: 'CRYPTO_MAJOR' | 'TOKENIZED_STOCK';
  tier: string;
  sector: string;
  market_state: string;
  last_price: number;
  price_change_percent: number;
  quote_volume: number;
  high_24h: number;
  low_24h: number;
  direction: 'LONG' | 'SHORT';
  score: number;
  action_state: 'READY_MARKET' | 'WAIT_PULLBACK' | 'WATCH';
  action_label: string;
  setup_tag: string;
  order_type: 'MARKET' | 'LIMIT';
  planned_entry: number;
  entry_min: number;
  entry_max: number;
  wait_pct: number;
  snap_to: string;
  sl: number;
  tp1: number;
  tp2: number;
  tp3: number;
  risk_pct: number;
  reward_pct: number;
  rr_ratio: number;
  suggested_leverage: string;
  rsi_1h: number;
  rsi_15m: number;
  tf_15m_trend: string;
  tf_1h_trend: string;
  tf_4h_trend: string;
  dist_ema_atr: number;
  ema20_1h: number;
  ema50_1h: number;
  ema200_1h: number;
  vwap?: number | null;
  pdh?: number | null;
  pdl?: number | null;
  sar_state: string;
  sar_side?: 'LONG' | 'SHORT' | null;
  sar_fresh?: boolean;
  oi_change_1h: number;
  funding_rate: number;
  volume_flow: string;
  reasons: string[];
  sparkline: MajorsCandle[];
  sr_levels?: SrLevels | null;
}

export interface MajorsScanResponse {
  updated_at: number;
  total_count: number;
  crypto_count: number;
  stocks_count: number;
  top_picks_count: number;
  items: MajorsAssetRow[];
}

export async function getMajorsScan(force = false, extra?: string): Promise<MajorsScanResponse> {
  const params = new URLSearchParams();
  if (force) params.set('force', 'true');
  if (extra && extra.trim()) params.set('extra', extra.trim());
  const qs = params.toString();
  const res = await fetch(`${API_BASE}/majors-scan${qs ? `?${qs}` : ''}`);
  if (!res.ok) {
    const errorData = await res.json().catch(() => ({}));
    throw new Error(errorData.detail || 'Error al analizar Majors y Acciones Tokenizadas');
  }
  return res.json();
}

export interface EvaluationGroupStats {
  evaluated: number;
  decided: number;
  wins: number;
  losses: number;
  expired: number;
  no_data: number;
  win_rate_pct: number;
  avg_r: number;
  expectancy_r: number;
  avg_win_r: number;
  avg_loss_r: number;
  coin?: string;
}

export interface EvaluationStatsResponse {
  total_signals_in_db: number;
  newly_evaluated?: number;
  channel_reported: {
    closed_profit: number;
    closed_loss: number;
    active: number;
    win_rate_pct: number;
  };
  real_evaluation: EvaluationGroupStats;
  by_direction: {
    LONG: EvaluationGroupStats;
    SHORT: EvaluationGroupStats;
  };
  by_coin: EvaluationGroupStats[];
  recent_evaluations: {
    signal_id: string;
    date: string | null;
    coin: string;
    direction: string;
    entry_price: number;
    tp1_price: number | null;
    sl_price: number | null;
    sl_method: string | null;
    channel_status: string;
    real_outcome: string;
    real_r: number | null;
    fee_r: number | null;
    evaluated_at: string | null;
  }[];
}

export async function fetchEvaluationStats(): Promise<EvaluationStatsResponse> {
  const res = await fetch(`${API_BASE}/evaluation-stats`);
  if (!res.ok) throw new Error('Failed to load evaluation stats');
  return res.json();
}

export async function runSignalEvaluation(limit: number = 50): Promise<EvaluationStatsResponse> {
  const res = await fetch(`${API_BASE}/evaluate-signals?limit=${limit}`, { method: 'POST' });
  if (!res.ok) throw new Error('Failed to evaluate signals');
  return res.json();
}
