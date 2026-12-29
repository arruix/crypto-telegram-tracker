import { useState, useEffect } from 'react';
import { 
  AlertTriangle, 
  CheckCircle2, 
  Info, 
  ExternalLink, 
  Coins, 
  Activity, 
  Sparkles, 
  Clock, 
  ArrowUpRight, 
  ArrowDownRight,
  ShieldCheck,
  ShieldAlert,
  Loader2,
  TrendingUp,
  Fish,
  LineChart,
  Bitcoin
} from 'lucide-react';
import { getSignalViability } from '../utils/api';
import type { CryptoSignal, ViabilityAnalysis } from '../utils/api';
import { PinButton } from '../utils/pinnedCoin';

interface ViabilityCalculatorProps {
  signals: CryptoSignal[];
  initialCoin?: string;
  initialDirection?: string;
  onClearInitial?: () => void;
}

function formatLevel(price: number) {
  return price.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 6 });
}

function formatUsdFlow(n: number) {
  const abs = Math.abs(n);
  if (abs >= 1_000_000) return `${n < 0 ? '-' : ''}$${(abs / 1_000_000).toFixed(2)}M`;
  if (abs >= 1_000) return `${n < 0 ? '-' : ''}$${(abs / 1_000).toFixed(0)}k`;
  return `$${n.toFixed(0)}`;
}

function rLabel(entry: number, target: number, direction: 'LONG' | 'SHORT', r: string) {
  if (!entry) return r;
  const pct = ((target - entry) / entry) * 100;
  const signed = direction === 'LONG' ? pct : -pct;
  return `${r} · ${signed >= 0 ? '+' : ''}${signed.toFixed(2)}%`;
}

function PlacementLadder({
  lastPrice,
  direction,
  entryLow,
  entryHigh,
  plannedEntry,
  tp1,
  tp2,
  tp3,
  sl,
  orderType,
  magnets = [],
}: {
  lastPrice: number;
  direction: 'LONG' | 'SHORT';
  entryLow: number | null;
  entryHigh: number | null;
  plannedEntry: number | null;
  tp1: number;
  tp2: number;
  tp3: number;
  sl: number;
  orderType: 'MARKET' | 'LIMIT' | 'WAIT';
  magnets?: { id: string; label: string; price: number; tone?: 'magnet' | 'liq' }[];
}) {
  const isLong = direction === 'LONG';
  const rows: { id: string; label: string; price: number; tone: 'tp' | 'spot' | 'entry' | 'sl' | 'magnet' | 'liq' }[] = [
    { id: 'tp3', label: 'TP3 · 3R', price: tp3, tone: 'tp' },
    { id: 'tp2', label: 'TP2 · 2R', price: tp2, tone: 'tp' },
    { id: 'tp1', label: 'TP1 · 1R', price: tp1, tone: 'tp' },
    { id: 'spot', label: 'Precio actual', price: lastPrice, tone: 'spot' },
    ...(orderType === 'WAIT' || plannedEntry == null
      ? []
      : [{ id: 'entry', label: orderType === 'LIMIT' ? 'Coloca el límite aquí' : 'Entrada a mercado', price: plannedEntry, tone: 'entry' as const }]),
    { id: 'sl', label: 'Stop Loss · 1.75 ATR', price: sl, tone: 'sl' },
    ...magnets.map((m) => ({ id: m.id, label: m.label, price: m.price, tone: (m.tone ?? 'magnet') as 'magnet' | 'liq' })),
  ];
  const sorted = [...rows].sort((a, b) => (isLong ? b.price - a.price : a.price - b.price));
  const toneColor: Record<string, string> = {
    tp: 'var(--color-long)',
    spot: 'var(--color-info)',
    entry: 'var(--color-gold)',
    sl: 'var(--color-short)',
    magnet: 'var(--text-muted)',
    liq: '#f97316',
  };

  return (
    <div style={{ marginTop: '4px' }}>
      <div style={{ fontSize: '11px', color: 'var(--text-muted)', marginBottom: '8px', textTransform: 'uppercase', letterSpacing: '0.4px' }}>
        Escalera ATR · {isLong ? 'arriba = take profit' : 'arriba = stop'} · {orderType === 'WAIT' || entryLow == null || entryHigh == null ? 'sin entrada · esperar retroceso' : `zona ${formatLevel(entryLow)} – ${formatLevel(entryHigh)}`}
      </div>
      <div style={{ display: 'flex', flexDirection: 'column', gap: '6px' }}>
        {sorted.map((row) => (
          <div
            key={row.id}
            style={{
              display: 'grid',
              gridTemplateColumns: '160px 1fr auto',
              gap: '10px',
              alignItems: 'center',
              padding: row.tone === 'entry' ? '8px 10px' : '5px 10px',
              borderRadius: '8px',
              border: row.tone === 'entry' ? '1px solid var(--color-gold)' : '1px solid var(--border-color)',
              background: row.tone === 'entry' ? 'rgba(234, 179, 8, 0.08)' : 'rgba(255,255,255,0.02)',
              opacity: row.tone === 'magnet' || row.tone === 'liq' ? 0.8 : 1,
            }}
          >
            <span style={{ fontSize: '11px', fontWeight: 700, color: toneColor[row.tone], textTransform: 'uppercase' }}>
              {row.label}
            </span>
            <div style={{ height: '4px', borderRadius: '2px', background: 'rgba(255,255,255,0.06)', overflow: 'hidden' }}>
              <div style={{ height: '100%', width: row.tone === 'entry' ? '100%' : row.tone === 'magnet' || row.tone === 'liq' ? '40%' : '70%', background: toneColor[row.tone], opacity: 0.7 }} />
            </div>
            <strong style={{ fontFamily: 'Space Grotesk', fontSize: '13px', color: 'var(--text-primary)', whiteSpace: 'nowrap' }}>
              {formatLevel(row.price)}
            </strong>
          </div>
        ))}
      </div>
    </div>
  );
}

export default function ViabilityCalculator({ 
  signals, 
  initialCoin, 
  initialDirection, 
  onClearInitial 
}: ViabilityCalculatorProps) {
  // Extract unique coins from history for the selection dropdown
  const uniqueCoins = Array.from(new Set(signals.map(s => s.coin))).filter(Boolean).sort();
  
  // Default popular coins + tokenized stocks as fallback/starters
  const popularCoins = [
    'BTC', 'ETH', 'SOL', 'BNB', 'XRP', 'SUI', 'LINK', 'AVAX', 'TAO', 'AAVE', 'DOGE', 'PAXG',
    'NVDA', 'TSLA', 'MSTR', 'COIN', 'AAPL', 'MSFT', 'META', 'AMZN', 'GOOGL', 'AMD', 'PLTR', 'SPY', 'QQQ',
  ];
  const selectCoins = Array.from(new Set([...popularCoins, ...uniqueCoins]));

  const [selectedCoin, setSelectedCoin] = useState('BTC');
  const [customCoin, setCustomCoin] = useState('');
  const [isCustom, setIsCustom] = useState(false);
  const [direction, setDirection] = useState<'LONG' | 'SHORT' | 'NEUTRAL'>('LONG');
  const [marketType, setMarketType] = useState<'SPOT' | 'FUTURES' | 'AUTO'>('FUTURES');
  const [chartVenue, setChartVenue] = useState<'SPOT' | 'FUTURES'>('FUTURES');

  const [loading, setLoading] = useState(false);
  const [analysis, setAnalysis] = useState<ViabilityAnalysis | null>(null);
  const [error, setError] = useState<string | null>(null);

  // Weights configuration state
  const [showWeightsConfig, setShowWeightsConfig] = useState(false);
  // Slider defaults mirror backend/long_rules.py DEFAULT_VIABILITY_WEIGHTS (shared source of truth).
  const [weights, setWeights] = useState({
    sentiment: 0.10,
    momentum: 0.10,
    technical: 0.18,
    volume: 0.11,
    futures: 0.13,
    history: 0.15,
    btc: 0.13,
    alignment: 0.10,
  });
  // Weights are sent only after the user moves a slider; otherwise the backend score/verdict is used unchanged.
  const [weightsCustomized, setWeightsCustomized] = useState(false);

  // State for opening a position
  const [showOpenPositionModal, setShowOpenPositionModal] = useState(false);
  const [saveSuccess, setSaveSuccess] = useState(false);
  const [hasActiveChallenge, setHasActiveChallenge] = useState(false);
  const [associateWithChallenge, setAssociateWithChallenge] = useState(false);
  const [positionForm, setPositionForm] = useState({
    coin: '',
    direction: 'LONG' as 'LONG' | 'SHORT',
    entryPrice: 0,
    leverage: 10,
    tp1: 0,
    tp2: 0,
    tp3: 0,
    sl: 0,
    size: 100
  });

  useEffect(() => {
    if (showOpenPositionModal) {
      const activeChallenge = localStorage.getItem('my_active_trading_challenge');
      setHasActiveChallenge(!!activeChallenge);
      setAssociateWithChallenge(!!activeChallenge);
    }
  }, [showOpenPositionModal]);

  const handleSavePosition = () => {
    const saved = localStorage.getItem('my_active_positions');
    const positions = saved ? JSON.parse(saved) : [];
    
    const newPos = {
      id: `${positionForm.coin}-${Date.now()}`,
      coin: positionForm.coin,
      direction: positionForm.direction,
      entryPrice: Number(positionForm.entryPrice),
      leverage: Number(positionForm.leverage),
      tp1: Number(positionForm.tp1),
      tp2: Number(positionForm.tp2),
      tp3: Number(positionForm.tp3),
      sl: Number(positionForm.sl),
      size: Number(positionForm.size),
      originalSize: Number(positionForm.size),
      remainingSize: Number(positionForm.size),
      realizedPnl: 0,
      tp1Hit: false,
      tp2Hit: false,
      originalSl: Number(positionForm.sl),
      openedAt: new Date().toISOString(),
      status: 'ACTIVE',
      challengeId: associateWithChallenge ? 'ACTIVE_CHALLENGE' : null
    };
    
    positions.push(newPos);
    localStorage.setItem('my_active_positions', JSON.stringify(positions));
    
    // Dispatch event to sync components in same window
    window.dispatchEvent(new Event('positions_updated'));
    
    setSaveSuccess(true);
    setTimeout(() => {
      setSaveSuccess(false);
      setShowOpenPositionModal(false);
    }, 1500);
  };

  // Trigger analysis
  const handleAnalyze = async (
    coinSymbol: string, 
    tradeDir: 'LONG' | 'SHORT' | 'NEUTRAL',
    currentWeights = weights,
    selectedMarket = marketType
  ) => {
    setLoading(true);
    setError(null);
    try {
      const result = await getSignalViability(
        coinSymbol, 
        tradeDir === 'NEUTRAL' ? undefined : tradeDir,
        weightsCustomized ? currentWeights : null,
        selectedMarket
      );
      setAnalysis(result);
    } catch (err: any) {
      console.error(err);
      setError(err.message || 'Error al conectar con el servidor de análisis.');
    } finally {
      setLoading(false);
    }
  };


  // Pre-fill parameters when redirected from active signals or history
  useEffect(() => {
    if (initialCoin) {
      const cleanCoin = initialCoin.toUpperCase();
      if (selectCoins.includes(cleanCoin)) {
        setSelectedCoin(cleanCoin);
        setIsCustom(false);
      } else {
        setSelectedCoin('CUSTOM');
        setCustomCoin(cleanCoin);
        setIsCustom(true);
      }
      
      const cleanDir = initialDirection?.toUpperCase() as any;
      const validDir = ['LONG', 'SHORT', 'NEUTRAL'].includes(cleanDir) ? cleanDir : 'LONG';
      setDirection(validDir);

      // Run analysis automatically
      handleAnalyze(cleanCoin, validDir, weights, 'AUTO');

      // Clear the trigger flags in parent
      if (onClearInitial) {
        onClearInitial();
      }
    }
  }, [initialCoin, initialDirection]);

  useEffect(() => {
    if (marketType === 'SPOT') {
      setChartVenue('SPOT');
    } else {
      setChartVenue('FUTURES');
    }
  }, [marketType]);

  useEffect(() => {
    if (analysis?.is_futures_only) {
      setChartVenue('FUTURES');
    }
  }, [analysis?.coin, analysis?.is_futures_only]);

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    const coinQuery = isCustom ? customCoin.trim().toUpperCase() : selectedCoin;
    if (!coinQuery) {
      setError('Por favor, ingresa un símbolo de moneda válido.');
      return;
    }
    handleAnalyze(coinQuery, direction, weights, marketType);
  };

  // Helper for color mapping of score
  const getScoreColor = (score: number) => {
    if (score >= 80) return 'var(--color-long)'; // Green
    if (score >= 60) return '#10b981'; // Lighter green/emerald
    if (score >= 40) return 'var(--color-gold)'; // Yellow/Amber
    return 'var(--color-short)'; // Red
  };

  // Gauge calculations
  const radius = 70;
  const stroke = 12;
  const normalizedRadius = radius - stroke * 2;
  const circumference = normalizedRadius * 2 * Math.PI;
  const score = analysis?.viability_score || 0;
  const strokeDashoffset = circumference - (score / 100) * circumference;

  // Format relative news date helper
  const getRelativeTime = (isoString: string) => {
    try {
      const date = new Date(isoString);
      const now = new Date();
      const diffMs = now.getTime() - date.getTime();
      const diffMins = Math.floor(diffMs / 60000);
      const diffHours = Math.floor(diffMins / 60);
      const diffDays = Math.floor(diffHours / 24);

      if (diffMins < 60) {
        return `Hace ${Math.max(1, diffMins)} min`;
      }
      if (diffHours < 24) {
        return `Hace ${diffHours} h`;
      }
      return `Hace ${diffDays} d`;
    } catch {
      return isoString;
    }
  };

  return (
    <div style={{ textAlign: 'left' }}>
      <h1 className="page-title">Calculadora de Viabilidad</h1>
      <p className="page-subtitle">
        Analiza noticias en tiempo real con inteligencia artificial léxica e indicadores de Binance para evaluar si es buen momento para operar.
      </p>

      {/* Control Panel Form */}
      <div className="glass-card" style={{ marginBottom: '32px' }}>
        <form onSubmit={handleSubmit} style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(200px, 1fr))', gap: '20px', alignItems: 'flex-end' }}>
          
          {/* Active selection */}
          <div className="form-group" style={{ marginBottom: 0 }}>
            <label className="form-label">Criptomoneda / Activo</label>
            <select
              className="form-control"
              value={isCustom ? 'CUSTOM' : selectedCoin}
              onChange={(e) => {
                if (e.target.value === 'CUSTOM') {
                  setIsCustom(true);
                } else {
                  setIsCustom(false);
                  setSelectedCoin(e.target.value);
                }
              }}
            >
              {selectCoins.map(coin => (
                <option key={coin} value={coin}>{coin}</option>
              ))}
              <option value="CUSTOM">Otro activo...</option>
            </select>
          </div>

          {/* Custom coin input (conditional) */}
          {isCustom && (
            <div className="form-group" style={{ marginBottom: 0 }}>
              <label className="form-label">Escribe Símbolo (ej. SOL, XRP)</label>
              <input
                type="text"
                className="form-control"
                placeholder="Ej. MATIC, NEAR..."
                value={customCoin}
                onChange={(e) => setCustomCoin(e.target.value)}
                style={{ textTransform: 'uppercase' }}
              />
            </div>
          )}

          {/* Direction toggle */}
          <div className="form-group" style={{ marginBottom: 0 }}>
            <label className="form-label">Dirección Recomendada</label>
            <div className="direction-toggle">
              <button
                type="button"
                className={`direction-btn ${direction === 'LONG' ? 'active-long' : ''}`}
                onClick={() => setDirection('LONG')}
              >
                <ArrowUpRight size={14} />
                LONG
              </button>
              <button
                type="button"
                className={`direction-btn ${direction === 'SHORT' ? 'active-short' : ''}`}
                onClick={() => setDirection('SHORT')}
              >
                <ArrowDownRight size={14} />
                SHORT
              </button>
              <button
                type="button"
                className={`direction-btn ${direction === 'NEUTRAL' ? 'active-neutral' : ''}`}
                onClick={() => setDirection('NEUTRAL')}
              >
                <Activity size={14} />
                General
              </button>
            </div>
          </div>

          {/* Market selection toggle */}
          <div className="form-group" style={{ marginBottom: 0 }}>
            <label className="form-label">Mercado</label>
            <div className="direction-toggle">
              <button
                type="button"
                className={`direction-btn ${marketType === 'SPOT' ? 'active-long' : ''}`}
                onClick={() => setMarketType('SPOT')}
                style={{ fontSize: '11px', padding: '6px 12px' }}
              >
                SPOT
              </button>
              <button
                type="button"
                className={`direction-btn ${marketType === 'FUTURES' ? 'active-neutral' : ''}`}
                onClick={() => setMarketType('FUTURES')}
                style={{ 
                  fontSize: '11px', 
                  padding: '6px 12px',
                  ...(marketType === 'FUTURES' ? {
                    background: 'rgba(240, 185, 11, 0.1)', 
                    color: '#f0b90b', 
                    border: '1px solid rgba(240, 185, 11, 0.2)'
                  } : {})
                }}
              >
                FUTUROS
              </button>
              <button
                type="button"
                className={`direction-btn ${marketType === 'AUTO' ? 'active-neutral' : ''}`}
                onClick={() => setMarketType('AUTO')}
                style={{ fontSize: '11px', padding: '6px 12px' }}
              >
                AUTO
              </button>
            </div>
          </div>

          {/* Action button */}
          <button
            type="submit"
            className="btn btn-primary"
            style={{ height: '45px', justifyContent: 'center' }}
            disabled={loading}
          >
            {loading ? (
              <>
                <Loader2 className="spinner" size={16} style={{ animation: 'spin 1s linear infinite' }} />
                Analizando...
              </>
            ) : (
              <>
                <Sparkles size={16} />
                Analizar Mercado
              </>
            )}
          </button>
        </form>
        
        {/* Advanced Weights Config Button & Panel */}
        <div style={{ marginTop: '20px', borderTop: '1px solid var(--border-color)', paddingTop: '16px', display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '12px' }}>
          <button 
            type="button" 
            className="btn btn-secondary"
            onClick={() => setShowWeightsConfig(!showWeightsConfig)}
            style={{ fontSize: '13px', padding: '6px 12px' }}
          >
            {showWeightsConfig ? 'Ocultar Pesos Avanzados' : 'Ajustar Pesos Avanzados'}
          </button>
        </div>

        {showWeightsConfig && (
          <div style={{ marginTop: '16px', padding: '16px', background: 'rgba(255, 255, 255, 0.01)', border: '1px solid var(--border-color)', borderRadius: '8px', display: 'flex', flexDirection: 'column', gap: '16px' }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '10px' }}>
              <div>
                <h4 style={{ margin: 0, fontSize: '14px', color: 'var(--text-primary)' }}>Ponderación de Factores (Suman {Math.round(Object.values(weights).reduce((a, b) => a + b, 0) * 100)}%)</h4>
                <p style={{ margin: '4px 0 0 0', fontSize: '12px', color: 'var(--text-secondary)' }}>Ajusta la importancia de cada factor.</p>
              </div>
            </div>
            
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(180px, 1fr))', gap: '16px' }}>
              {Object.entries(weights).filter(([key]) => key !== 'history').map(([key, value]) => {
                const labelMap: Record<string, string> = {
                  sentiment: 'Noticias / IA (Sentimiento)',
                  momentum: 'Tendencia 24h (Binance)',
                  technical: 'Análisis Técnico (RSI/EMA)',
                  volume: 'Volumen (Spikes)',
                  futures: 'Futuros (Funding/Ratio)',
                  history: 'Historial del Canal',
                  btc: 'Marea BTC (alts siguen a Bitcoin)',
                  alignment: 'Alineación dirección / tendencia',
                };
                return (
                  <div key={key} style={{ display: 'flex', flexDirection: 'column', gap: '4px' }}>
                    <label style={{ fontSize: '12px', color: 'var(--text-secondary)', display: 'flex', justifyContent: 'space-between' }}>
                      <span>{labelMap[key] || key}</span>
                      <strong>{(value * 100).toFixed(0)}%</strong>
                    </label>
                    <input
                      type="range"
                      min="0"
                      max="100"
                      step="5"
                      value={Math.round(value * 100)}
                      onChange={(e) => {
                        const newVal = parseFloat(e.target.value) / 100;
                        setWeightsCustomized(true);
                        setWeights(prev => ({
                          ...prev,
                          [key]: newVal
                        }));
                      }}
                      style={{ width: '100%', accentColor: 'var(--color-primary)' }}
                    />
                  </div>
                );
              })}
            </div>
          </div>
        )}
      </div>

      {error && (
        <div className="glass-card" style={{ borderLeft: '4px solid var(--color-short)', display: 'flex', gap: '12px', alignItems: 'center', marginBottom: '32px', color: 'var(--color-short)' }}>
          <AlertTriangle size={20} />
          <span>{error}</span>
        </div>
      )}

      {/* Loading Skeletons */}
      {loading && (
        <div className="viability-main-grid">
          <div className="glass-card" style={{ display: 'flex', flexDirection: 'column', gap: '20px' }}>
            <div className="shimmer skeleton-title"></div>
            <div style={{ display: 'flex', justifyContent: 'center' }}>
              <div className="shimmer skeleton-gauge"></div>
            </div>
            <div className="shimmer skeleton-line"></div>
            <div className="shimmer skeleton-line short"></div>
          </div>
          <div className="glass-card" style={{ display: 'flex', flexDirection: 'column', gap: '20px' }}>
            <div className="shimmer skeleton-title"></div>
            <div className="shimmer skeleton-line"></div>
            <div className="shimmer skeleton-line"></div>
            <div className="shimmer skeleton-line"></div>
            <div className="shimmer skeleton-line short"></div>
          </div>
        </div>
      )}

      {/* Empty State */}
      {!loading && !analysis && !error && (
        <div className="glass-card" style={{ padding: '60px 20px', textAlign: 'center', color: 'var(--text-secondary)' }}>
          <Coins size={48} style={{ color: 'var(--text-muted)', marginBottom: '16px', opacity: 0.6 }} />
          <h3 style={{ fontSize: '18px', fontWeight: '600', color: 'var(--text-primary)', marginBottom: '8px' }}>Calculador de Sentimiento & Viabilidad</h3>
          <p style={{ maxWidth: '500px', margin: '0 auto', fontSize: '14px' }}>
            Selecciona una moneda del listado o ingresa una de tu preferencia, escoge la dirección esperada del trade y haz clic en <strong>Analizar Mercado</strong> para comenzar.
          </p>
        </div>
      )}

      {/* Analysis Results Display */}
      {!loading && analysis && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: '24px' }}>
          
          <div className="viability-main-grid">
            
            {/* Left Card: Gauge and Breakdown metrics */}
            <div className="glass-card" style={{ display: 'flex', flexDirection: 'column', justifyContent: 'space-between', padding: '24px 28px' }}>
              <div>
                <h3 className="chart-title" style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: '8px', marginBottom: '24px' }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                    <Activity size={18} style={{ color: 'var(--color-info)' }} />
                    Índice de Viabilidad de {analysis.coin}
                    <PinButton coin={analysis.coin} />
                  </div>
                  <span className="badge" style={{ 
                    fontSize: '11px',
                    padding: '2px 8px',
                    ...(analysis.is_futures_only ? {
                      background: 'rgba(240, 185, 11, 0.1)', 
                      color: '#f0b90b', 
                      border: '1px solid rgba(240, 185, 11, 0.2)'
                    } : {
                      background: 'rgba(16, 185, 129, 0.1)', 
                      color: 'var(--color-long)', 
                      border: '1px solid rgba(16, 185, 129, 0.2)'
                    })
                  }}>
                    {analysis.is_futures_only ? 'FUTUROS' : 'SPOT'}
                  </span>
                </h3>

                <div style={{ display: 'grid', gridTemplateColumns: '1fr 1.3fr', gap: '24px', alignItems: 'center' }}>
                  
                  {/* Radial Gauge SVG */}
                  <div className="gauge-container">
                    <div className="gauge-svg-wrapper">
                      <svg width="200" height="200" viewBox="0 0 200 200">
                        <defs>
                          <linearGradient id="gaugeGrad" x1="0" y1="0" x2="1" y2="1">
                            <stop offset="0%" stopColor={getScoreColor(analysis.viability_score)} stopOpacity="1" />
                            <stop offset="100%" stopColor="#1e3a8a" stopOpacity="0.4" />
                          </linearGradient>
                        </defs>
                        {/* Background track circle */}
                        <circle
                          cx="100"
                          cy="100"
                          r={normalizedRadius}
                          fill="transparent"
                          stroke="rgba(255,255,255,0.03)"
                          strokeWidth={stroke}
                        />
                        {/* Main progress circle */}
                        <circle
                          cx="100"
                          cy="100"
                          r={normalizedRadius}
                          fill="transparent"
                          stroke="url(#gaugeGrad)"
                          strokeWidth={stroke}
                          strokeDasharray={circumference}
                          strokeDashoffset={strokeDashoffset}
                          strokeLinecap="round"
                          transform="rotate(-90 100 100)"
                          style={{ transition: 'stroke-dashoffset 1s ease-out' }}
                        />
                      </svg>
                      {/* Central values overlay */}
                      <div style={{ position: 'absolute', top: 0, left: 0, right: 0, bottom: 0, display: 'flex', flexDirection: 'column', alignItems: 'center', justifyContent: 'center' }}>
                        <span style={{ fontSize: '38px', fontWeight: '800', fontFamily: 'Space Grotesk', color: 'var(--text-primary)', textShadow: '0 0 20px rgba(255,255,255,0.1)' }}>
                          {analysis.viability_score}%
                        </span>
                        <span style={{ fontSize: '11px', color: 'var(--text-muted)', textTransform: 'uppercase', fontWeight: '700', letterSpacing: '0.5px', marginTop: '2px' }}>
                          Índice
                        </span>
                      </div>
                    </div>
                  </div>

                  {/* Component Breakdown progress list */}
                  <div className="breakdown-list">
                    
                    {/* 1. News Sentiment */}
                    <div className="breakdown-row">
                      <div className="breakdown-info">
                        <span>Sentimiento Noticias</span>
                        <strong>{analysis.breakdown.sentiment}%</strong>
                      </div>
                      <div className="breakdown-bar-bg">
                        <div 
                          className="breakdown-bar-fill" 
                          style={{ 
                            width: `${analysis.breakdown.sentiment}%`, 
                            background: 'var(--color-info)' 
                          }}
                        ></div>
                      </div>
                    </div>

                    {/* 2. Market Momentum */}
                    <div className="breakdown-row">
                      <div className="breakdown-info">
                        <span>Momento Mercado 24h</span>
                        <strong>{analysis.breakdown.momentum}%</strong>
                      </div>
                      <div className="breakdown-bar-bg">
                        <div 
                          className="breakdown-bar-fill" 
                          style={{ 
                            width: `${analysis.breakdown.momentum}%`, 
                            background: analysis.breakdown.momentum >= 50 ? 'var(--color-long)' : 'var(--color-short)' 
                          }}
                        ></div>
                      </div>
                    </div>

                    {analysis.breakdown.btc !== undefined && (
                      <div className="breakdown-row">
                        <div className="breakdown-info">
                          <span>Marea BTC</span>
                          <strong>{analysis.breakdown.btc}%</strong>
                        </div>
                        <div className="breakdown-bar-bg">
                          <div
                            className="breakdown-bar-fill"
                            style={{
                              width: `${analysis.breakdown.btc}%`,
                              background: analysis.breakdown.btc >= 50 ? 'var(--color-gold)' : 'var(--color-short)',
                            }}
                          ></div>
                        </div>
                      </div>
                    )}

                    {/* 3. Trade Alignment */}
                    <div className="breakdown-row">
                      <div className="breakdown-info">
                        <span>Alineación Dirección</span>
                        <strong>{analysis.breakdown.alignment}%</strong>
                      </div>
                      <div className="breakdown-bar-bg">
                        <div 
                          className="breakdown-bar-fill" 
                          style={{ 
                            width: `${analysis.breakdown.alignment}%`, 
                            background: 'var(--color-gold)' 
                          }}
                        ></div>
                      </div>
                    </div>

                    {/* 4. Local Track Record */}
                    <div className="breakdown-row">
                      <div className="breakdown-info">
                        <span>Historial del Canal</span>
                        <strong>{analysis.breakdown.history}%</strong>
                      </div>
                      <div className="breakdown-bar-bg">
                        <div 
                          className="breakdown-bar-fill" 
                          style={{ 
                            width: `${analysis.breakdown.history}%`, 
                            background: 'var(--text-secondary)' 
                          }}
                        ></div>
                      </div>
                    </div>

                    {/* 5. Technical Indicators */}
                    {analysis.breakdown.technical !== undefined && (
                      <div className="breakdown-row">
                        <div className="breakdown-info">
                          <span>Análisis Técnico (RSI/EMA)</span>
                          <strong>{analysis.breakdown.technical}%</strong>
                        </div>
                        <div className="breakdown-bar-bg">
                          <div 
                            className="breakdown-bar-fill" 
                            style={{ 
                              width: `${analysis.breakdown.technical}%`, 
                              background: '#3b82f6' 
                            }}
                          ></div>
                        </div>
                      </div>
                    )}

                    {/* 6. Volume Analysis */}
                    {analysis.breakdown.volume !== undefined && (
                      <div className="breakdown-row">
                        <div className="breakdown-info">
                          <span>Análisis de Volumen</span>
                          <strong>{analysis.breakdown.volume}%</strong>
                        </div>
                        <div className="breakdown-bar-bg">
                          <div 
                            className="breakdown-bar-fill" 
                            style={{ 
                              width: `${analysis.breakdown.volume}%`, 
                              background: '#06b6d4' 
                            }}
                          ></div>
                        </div>
                      </div>
                    )}

                    {/* 7. Futures Market */}
                    {analysis.breakdown.futures !== undefined && (
                      <div className="breakdown-row" style={!analysis.is_futures_analyzed ? { opacity: 0.4 } : {}}>
                        <div className="breakdown-info">
                          <span>Mercado de Futuros</span>
                          <strong>{analysis.is_futures_analyzed ? `${analysis.breakdown.futures}%` : 'N/A'}</strong>
                        </div>
                        <div className="breakdown-bar-bg">
                          <div 
                            className="breakdown-bar-fill" 
                            style={{ 
                              width: `${analysis.is_futures_analyzed ? analysis.breakdown.futures : 0}%`, 
                              background: '#8b5cf6' 
                            }}
                          ></div>
                        </div>
                      </div>
                    )}

                  </div>

                </div>
              </div>

              {/* General Sentiment Overview Pill */}
              <div style={{ marginTop: '24px', borderTop: '1px solid var(--border-color)', paddingTop: '16px', display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
                <span style={{ fontSize: '13px', color: 'var(--text-muted)' }}>Sentimiento General:</span>
                <span className="badge" style={{ 
                  background: 'rgba(255,255,255,0.03)',
                  borderColor: getScoreColor(analysis.viability_score),
                  color: getScoreColor(analysis.viability_score),
                  padding: '4px 12px' 
                }}>
                  {analysis.sentiment_summary}
                </span>
              </div>

            </div>

            {/* Right Card: Binance Live details & Veredicto / Recommendations */}
            <div className="glass-card" style={{ display: 'flex', flexDirection: 'column', gap: '20px', borderLeft: `4px solid ${getScoreColor(analysis.viability_score)}` }}>
              <div>
                <h3 className="chart-title" style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                  {analysis.viability_score >= 60 ? (
                    <ShieldCheck size={18} style={{ color: 'var(--color-long)' }} />
                  ) : (
                    <ShieldAlert size={18} style={{ color: 'var(--color-short)' }} />
                  )}
                  Veredicto de Operación
                </h3>
                {analysis.long_mode === 'observe_only' && (
                  <div style={{ marginTop: '10px', padding: '10px 14px', borderRadius: '8px', background: 'rgba(234, 179, 8, 0.10)', border: '1px solid rgba(234, 179, 8, 0.35)' }}>
                    <span style={{ fontSize: '12px', fontWeight: 800, letterSpacing: '0.5px', color: 'var(--color-gold)' }}>
                      {analysis.long_mode_label || 'SOLO OBSERVAR'}
                    </span>
                    <p style={{ margin: '4px 0 0 0', fontSize: '12.5px', color: 'var(--text-secondary)', lineHeight: 1.45 }}>
                      {analysis.long_mode_note}
                    </p>
                    {(analysis.long_adjustments || []).map((adj, i) => (
                      <p key={i} style={{ margin: '4px 0 0 0', fontSize: '12.5px', color: 'var(--color-gold)', lineHeight: 1.45 }}>{adj}</p>
                    ))}
                  </div>
                )}
                <p style={{ fontSize: '14.5px', color: 'var(--text-primary)', lineHeight: '1.6', marginTop: '10px', background: 'rgba(255,255,255,0.01)', padding: '12px 16px', borderRadius: '8px', border: '1px solid var(--border-color)' }}>
                  {analysis.verdict}
                </p>
                {analysis.shadow_long_signals && (
                  <p style={{ margin: '8px 0 0 0', fontSize: '12px', color: 'var(--text-muted)', lineHeight: 1.45 }}>
                    Señales sombra (solo registro, no cambian el veredicto): L1 {analysis.shadow_long_signals.L1?.triggered ? 'activaría' : 'no activa'} · L9 {analysis.shadow_long_signals.L9?.triggered ? 'activaría' : 'no activa'}
                    {analysis.shadow_long_signals.note ? ` · ${analysis.shadow_long_signals.note}` : ''}
                  </p>
                )}
              </div>

              {/* Recommendations Checklists */}
              <div>
                <h4 style={{ margin: '0 0 10px 0', fontSize: '13px', textTransform: 'uppercase', color: 'var(--text-secondary)', letterSpacing: '0.5px' }}>
                  Pautas de Operación Sugeridas
                </h4>
                <div style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
                  {analysis.recommendations.map((rec, idx) => (
                    <div 
                      key={idx} 
                      style={{ 
                        display: 'flex', 
                        alignItems: 'flex-start', 
                        gap: '10px', 
                        fontSize: '13.5px', 
                        color: 'var(--text-primary)',
                        padding: '6px 0'
                      }}
                    >
                      {analysis.viability_score >= 60 ? (
                        <CheckCircle2 size={16} style={{ color: 'var(--color-long)', marginTop: '2px', flexShrink: 0 }} />
                      ) : (
                        <Info size={16} style={{ color: 'var(--color-gold)', marginTop: '2px', flexShrink: 0 }} />
                      )}
                      <span>{rec}</span>
                    </div>
                  ))}
                </div>
              </div>

              {/* Binance Live Ticker Card */}
              {analysis.market_data ? (
                <div style={{ borderTop: '1px solid var(--border-color)', paddingTop: '16px' }}>
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '12px' }}>
                    <span style={{ fontSize: '13px', color: 'var(--text-secondary)', fontWeight: '600' }}>Precios de Binance (En Vivo)</span>
                    <span className={`badge ${analysis.market_data.price_change_percent >= 0 ? 'badge-long' : 'badge-short'}`} style={{ padding: '2px 8px', fontSize: '11px' }}>
                      {analysis.market_data.price_change_percent >= 0 ? '+' : ''}
                      {analysis.market_data.price_change_percent}%
                    </span>
                  </div>
                  
                  <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '12px' }}>
                    <div style={{ padding: '10px', background: 'rgba(255,255,255,0.01)', border: '1px solid var(--border-color)', borderRadius: '8px' }}>
                      <span style={{ fontSize: '11px', color: 'var(--text-muted)', display: 'block', textTransform: 'uppercase' }}>Último Precio</span>
                      <strong style={{ fontSize: '15px', fontFamily: 'Space Grotesk', color: 'var(--text-primary)' }}>
                        {analysis.market_data.last_price.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 6 })} USDT
                      </strong>
                    </div>
                    
                    <div style={{ padding: '10px', background: 'rgba(255,255,255,0.01)', border: '1px solid var(--border-color)', borderRadius: '8px' }}>
                      <span style={{ fontSize: '11px', color: 'var(--text-muted)', display: 'block', textTransform: 'uppercase' }}>Volumen 24h</span>
                      <strong style={{ fontSize: '15px', fontFamily: 'Space Grotesk', color: 'var(--text-secondary)' }}>
                        {analysis.market_data.volume.toLocaleString(undefined, { maximumFractionDigits: 0 })} {analysis.coin}
                      </strong>
                    </div>

                    <div style={{ padding: '8px 10px', background: 'rgba(255,255,255,0.01)', border: '1px solid var(--border-color)', borderRadius: '8px', display: 'flex', justifyContent: 'space-between', fontSize: '12px', gridColumn: 'span 2' }}>
                      <span>Rango 24h:</span>
                      <span style={{ fontFamily: 'Space Grotesk' }}>
                        Low: <strong style={{ color: 'var(--color-short)' }}>{analysis.market_data.low}</strong> • High: <strong style={{ color: 'var(--color-long)' }}>{analysis.market_data.high}</strong>
                      </span>
                    </div>
                    {analysis.okx_data && (
                      <div style={{ padding: '8px 10px', background: 'rgba(59,130,246,0.06)', border: '1px solid rgba(59,130,246,0.25)', borderRadius: '8px', display: 'flex', justifyContent: 'space-between', flexWrap: 'wrap', gap: '8px', fontSize: '12px', gridColumn: 'span 2' }}>
                        <span><strong>OKX Perp ({analysis.okx_data.inst_id}):</strong> {analysis.okx_data.last_price.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 6 })} USDT</span>
                        <span>
                          Funding OKX: <strong>{analysis.okx_data.funding_rate_pct !== null ? `${analysis.okx_data.funding_rate_pct}%` : 'N/A'}</strong>
                        </span>
                      </div>
                    )}
                  </div>
                </div>
              ) : (
                <div style={{ borderTop: '1px solid var(--border-color)', paddingTop: '16px', color: 'var(--text-muted)', fontSize: '12px', fontStyle: 'italic' }}>
                  No se pudieron recuperar datos de precio en vivo de Binance para el símbolo {analysis.coin}.
                </div>
              )}

            </div>

          </div>

          {/* New Card: Real-time Candlestick Chart (TradingView Widget) */}
          <div className="glass-card" style={{ padding: '24px 28px' }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '12px', flexWrap: 'wrap', marginBottom: '16px' }}>
              <h3 className="chart-title" style={{ display: 'flex', alignItems: 'center', gap: '8px', margin: 0 }}>
                <Coins size={18} style={{ color: 'var(--color-info)' }} />
                Gráfico de Velas — {analysis.coin}/USDT {chartVenue === 'FUTURES' ? 'Perpetuo' : 'Spot'}
              </h3>
              <div className="direction-toggle">
                <button
                  type="button"
                  className={`direction-btn ${chartVenue === 'FUTURES' ? 'active-neutral' : ''}`}
                  onClick={() => setChartVenue('FUTURES')}
                  style={{
                    fontSize: '11px',
                    padding: '6px 12px',
                    ...(chartVenue === 'FUTURES' ? {
                      background: 'rgba(240, 185, 11, 0.1)',
                      color: '#f0b90b',
                      border: '1px solid rgba(240, 185, 11, 0.2)'
                    } : {})
                  }}
                >
                  FUTUROS
                </button>
                <button
                  type="button"
                  className={`direction-btn ${chartVenue === 'SPOT' ? 'active-long' : ''}`}
                  onClick={() => setChartVenue('SPOT')}
                  style={{ fontSize: '11px', padding: '6px 12px' }}
                >
                  SPOT
                </button>
              </div>
            </div>
            <div style={{ width: '100%', height: '380px', borderRadius: '12px', overflow: 'hidden', border: '1px solid var(--border-color)', background: '#131722' }}>
              <iframe
                key={`${analysis.coin}-${chartVenue}`}
                title="tradingview-live-candlestick-chart"
                src={`https://s.tradingview.com/widgetembed/?frameElementId=tradingview_chart&symbol=${(() => {
                  const clean = analysis.coin.replace(/[^a-zA-Z0-9]/g, '').toUpperCase();
                  const pair = clean.endsWith('USDT') ? clean : `${clean}USDT`;
                  const tvSymbol = chartVenue === 'FUTURES' ? `BINANCE:${pair}.P` : `BINANCE:${pair}`;
                  return encodeURIComponent(tvSymbol);
                })()}&interval=60&hidesidetoolbar=1&symboledit=0&saveimage=0&toolbarbg=131722&theme=dark&style=1`}
                style={{ width: '100%', height: '100%', border: 'none' }}
              />
            </div>
            <div style={{ fontSize: '12px', color: 'var(--text-muted)', marginTop: '8px', display: 'flex', alignItems: 'center', gap: '6px' }}>
              <Info size={14} style={{ color: 'var(--color-info)' }} />
              <span>
                {chartVenue === 'FUTURES'
                  ? 'Contrato perpetuo USDT-M de Binance (TradingView BINANCE:*.P). Mismo mercado que el análisis de futuros.'
                  : 'Par spot de Binance. Cambia a Futuros para ver el perpetuo.'}
              </span>
            </div>
          </div>

          {/* Middle Card: Suggested Operational Prediction (Entry, TP1/2/3, SL) */}
          {analysis.prediction && (
            <div 
              className="glass-card" 
              style={{ 
                borderLeft: `4px solid ${analysis.prediction.direction === 'LONG' ? 'var(--color-long)' : 'var(--color-short)'}`,
                padding: '24px 28px',
                display: 'flex',
                flexDirection: 'column',
                gap: '20px'
              }}
            >
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', flexWrap: 'wrap', gap: '12px' }}>
                <div>
                  <h3 className="chart-title" style={{ display: 'flex', alignItems: 'center', gap: '8px', margin: 0 }}>
                    <Sparkles size={18} style={{ color: 'var(--color-gold)' }} />
                    Predicción Operativa Sugerida
                  </h3>
                  <p style={{ color: 'var(--text-secondary)', fontSize: '13px', margin: '4px 0 0 0' }}>
                    Niveles en ATR 15m: SL 1.75 ATR, TP 1R / 2R / 3R desde la entrada planificada
                    {analysis.prediction.atr ? ` (ATR ${analysis.prediction.atr})` : ''}
                    {analysis.prediction.snap_to && analysis.prediction.snap_to !== 'spot' ? ` · ancla ${analysis.prediction.snap_to}` : ''}.
                  </p>
                </div>
                
                {/* Validity Badge */}
                <div 
                  style={{ 
                    display: 'flex', 
                    alignItems: 'center', 
                    gap: '6px', 
                    padding: '6px 12px', 
                    borderRadius: '20px', 
                    fontSize: '12px', 
                    fontWeight: '700',
                    background: analysis.prediction.validity_mins <= 30 
                      ? 'rgba(244, 63, 94, 0.1)' 
                      : analysis.prediction.validity_mins <= 60 
                        ? 'rgba(245, 158, 11, 0.1)' 
                        : 'rgba(16, 185, 129, 0.1)',
                    border: `1px solid ${
                      analysis.prediction.validity_mins <= 30 
                        ? 'rgba(244, 63, 94, 0.2)' 
                        : analysis.prediction.validity_mins <= 60 
                          ? 'rgba(245, 158, 11, 0.2)' 
                          : 'rgba(16, 185, 129, 0.2)'
                    }`,
                    color: analysis.prediction.validity_mins <= 30 
                      ? 'var(--color-short)' 
                      : analysis.prediction.validity_mins <= 60 
                        ? 'var(--color-gold)' 
                        : 'var(--color-long)'
                  }}
                >
                  <Clock size={12} style={{ animation: analysis.prediction.validity_mins <= 30 ? 'pulse 1.5s infinite' : 'none' }} />
                  <span>Válido por: ~{analysis.prediction.validity_mins} min</span>
                </div>
              </div>

              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(200px, 1fr))', gap: '20px' }}>
                
                {/* Entry Price Range */}
                <div style={{ padding: '16px', background: 'rgba(255, 255, 255, 0.01)', border: '1px solid var(--border-color)', borderRadius: '12px', display: 'flex', flexDirection: 'column', gap: '6px' }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: '8px', color: 'var(--color-info)', fontSize: '12px', fontWeight: '700', textTransform: 'uppercase', letterSpacing: '0.5px' }}>
                    <Coins size={14} />
                    Zona de Entrada Ideal
                  </div>
                  <strong style={{ fontSize: '20px', fontFamily: 'Space Grotesk', color: 'var(--text-primary)' }}>
                    {analysis.prediction.entry_min} - {analysis.prediction.entry_max}
                  </strong>
                  <span style={{ fontSize: '12px', color: 'var(--text-muted)' }}>USDT</span>
                </div>

                {/* Take Profits Targets */}
                <div style={{ gridColumn: 'span 2', display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(125px, 1fr))', gap: '12px' }}>
                  
                  {/* TP1 */}
                  <div style={{ padding: '12px', background: 'rgba(16, 185, 129, 0.02)', border: '1px solid rgba(16, 185, 129, 0.1)', borderRadius: '12px', display: 'flex', flexDirection: 'column', gap: '4px' }}>
                    <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
                      <span style={{ fontSize: '10px', fontWeight: '700', textTransform: 'uppercase', color: 'var(--color-long)' }}>TP1 (1R)</span>
                      <ArrowUpRight size={12} style={{ color: 'var(--color-long)' }} />
                    </div>
                    <strong style={{ fontSize: '16px', fontFamily: 'Space Grotesk', color: 'var(--text-primary)' }}>
                      {analysis.prediction.tp1}
                    </strong>
                    <span style={{ fontSize: '11px', color: 'var(--color-long)', fontWeight: '600' }}>
                      {rLabel(analysis.smart_entry_advisor?.planned_entry ?? analysis.prediction.entry_max, analysis.prediction.tp1, analysis.prediction.direction, '1R')}
                    </span>
                  </div>

                  {/* TP2 */}
                  <div style={{ padding: '12px', background: 'rgba(16, 185, 129, 0.04)', border: '1px solid rgba(16, 185, 129, 0.15)', borderRadius: '12px', display: 'flex', flexDirection: 'column', gap: '4px' }}>
                    <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
                      <span style={{ fontSize: '10px', fontWeight: '700', textTransform: 'uppercase', color: 'var(--color-long)' }}>TP2 (2R)</span>
                      <ArrowUpRight size={12} style={{ color: 'var(--color-long)' }} />
                    </div>
                    <strong style={{ fontSize: '16px', fontFamily: 'Space Grotesk', color: 'var(--text-primary)' }}>
                      {analysis.prediction.tp2}
                    </strong>
                    <span style={{ fontSize: '11px', color: 'var(--color-long)', fontWeight: '600' }}>
                      {rLabel(analysis.smart_entry_advisor?.planned_entry ?? analysis.prediction.entry_max, analysis.prediction.tp2, analysis.prediction.direction, '2R')}
                    </span>
                  </div>

                  {/* TP3 */}
                  <div style={{ padding: '12px', background: 'rgba(16, 185, 129, 0.06)', border: '1px solid rgba(16, 185, 129, 0.2)', borderRadius: '12px', display: 'flex', flexDirection: 'column', gap: '4px' }}>
                    <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
                      <span style={{ fontSize: '10px', fontWeight: '700', textTransform: 'uppercase', color: 'var(--color-long)' }}>TP3 (3R)</span>
                      <ArrowUpRight size={12} style={{ color: 'var(--color-long)' }} />
                    </div>
                    <strong style={{ fontSize: '16px', fontFamily: 'Space Grotesk', color: 'var(--text-primary)' }}>
                      {analysis.prediction.tp3}
                    </strong>
                    <span style={{ fontSize: '11px', color: 'var(--color-long)', fontWeight: '600' }}>
                      {rLabel(analysis.smart_entry_advisor?.planned_entry ?? analysis.prediction.entry_max, analysis.prediction.tp3, analysis.prediction.direction, '3R')}
                    </span>
                  </div>

                </div>

                {/* Stop Loss (SL) */}
                <div style={{ padding: '16px', background: 'rgba(244, 63, 94, 0.02)', border: '1px solid rgba(244, 63, 94, 0.1)', borderRadius: '12px', display: 'flex', flexDirection: 'column', gap: '6px' }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: '8px', color: 'var(--color-short)', fontSize: '12px', fontWeight: '700', textTransform: 'uppercase', letterSpacing: '0.5px' }}>
                    <ShieldAlert size={14} />
                    Stop Loss (1.75 ATR)
                  </div>
                  <strong style={{ fontSize: '20px', fontFamily: 'Space Grotesk', color: 'var(--text-primary)' }}>
                    {analysis.prediction.sl}
                  </strong>
                  <span style={{ fontSize: '12px', color: 'var(--color-short)', fontWeight: '600' }}>
                    {rLabel(analysis.smart_entry_advisor?.planned_entry ?? analysis.prediction.entry_min, analysis.prediction.sl, analysis.prediction.direction, '−1R')}
                  </span>
                </div>

              </div>

              {/* Smart Entry & Pullback Advisor Card */}
              {analysis.smart_entry_advisor && (
                <div 
                  className="glass-card" 
                  style={{ 
                    marginTop: '16px',
                    marginBottom: '16px',
                    padding: '20px 24px',
                    borderLeft: `5px solid ${
                      analysis.smart_entry_advisor.status === 'AVOID_EXHAUSTION' ? 'var(--color-short)' :
                      analysis.smart_entry_advisor.status === 'PULLBACK_RECOMMENDED' ? 'var(--color-gold)' :
                      'var(--color-long)'
                    }`,
                    background: 'rgba(255, 255, 255, 0.015)',
                    textAlign: 'left'
                  }}
                >
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '12px' }}>
                    <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
                      <span style={{ fontSize: '20px' }}>
                        {analysis.smart_entry_advisor.status === 'AVOID_EXHAUSTION' ? '🛑' :
                         analysis.smart_entry_advisor.status === 'PULLBACK_RECOMMENDED' ? '⏳' :
                         '✅'}
                      </span>
                      <div>
                        <strong style={{ fontSize: '14px', letterSpacing: '0.3px', textTransform: 'uppercase', color: 'var(--text-primary)' }}>
                          Asesor de Entrada Inteligente
                        </strong>
                        <div style={{ fontSize: '11px', color: 'var(--text-secondary)', marginTop: '2px' }}>
                          Evaluador de Agotamiento de Tendencia y Zonas de Pullback
                        </div>
                      </div>
                    </div>

                    <div style={{ display: 'flex', gap: '8px', alignItems: 'center' }}>
                      <span style={{ fontSize: '11px', color: 'var(--text-secondary)' }}>Agotamiento:</span>
                      <span 
                        className="badge" 
                        style={{ 
                          fontSize: '11px',
                          fontWeight: 'bold',
                          padding: '3px 8px',
                          background: 
                            analysis.smart_entry_advisor.status === 'AVOID_EXHAUSTION' ? 'rgba(239, 68, 68, 0.15)' :
                            analysis.smart_entry_advisor.status === 'PULLBACK_RECOMMENDED' ? 'rgba(234, 179, 8, 0.15)' :
                            'rgba(16, 185, 129, 0.15)',
                          color: 
                            analysis.smart_entry_advisor.status === 'AVOID_EXHAUSTION' ? 'var(--color-short)' :
                            analysis.smart_entry_advisor.status === 'PULLBACK_RECOMMENDED' ? 'var(--color-gold)' :
                            'var(--color-long)',
                          border: `1px solid ${
                            analysis.smart_entry_advisor.status === 'AVOID_EXHAUSTION' ? 'rgba(239, 68, 68, 0.3)' :
                            analysis.smart_entry_advisor.status === 'PULLBACK_RECOMMENDED' ? 'rgba(234, 179, 8, 0.3)' :
                            'rgba(16, 185, 129, 0.3)'
                          }`
                        }}
                      >
                        {analysis.smart_entry_advisor.exhaustion_level} ({analysis.smart_entry_advisor.exhaustion_score}%)
                      </span>
                    </div>
                  </div>

                  <div style={{ marginTop: '14px', padding: '12px 16px', background: 'rgba(255,255,255,0.01)', border: '1px solid var(--border-color)', borderRadius: '8px' }}>
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '8px' }}>
                      <span style={{ fontSize: '13px', color: 'var(--text-secondary)' }}>
                        {analysis.smart_entry_advisor.order_type === 'WAIT' ? 'Sin entrada:' : analysis.smart_entry_advisor.order_type === 'LIMIT' ? 'Coloca la orden límite en:' : 'Entrada a mercado en:'}
                      </span>
                      <strong style={{ fontSize: '18px', fontFamily: 'Space Grotesk', color: 'var(--text-primary)' }}>
                        {analysis.smart_entry_advisor.order_type === 'WAIT'
                          ? 'Esperar retroceso'
                          : `${formatLevel((analysis.smart_entry_advisor.planned_entry ?? analysis.smart_entry_advisor.suggested_entry_high) ?? 0)} USDT`}
                      </strong>
                    </div>
                    <div style={{ marginTop: '8px', fontSize: '12px', color: 'var(--text-muted)' }}>
                      {analysis.smart_entry_advisor.order_type === 'WAIT' || analysis.smart_entry_advisor.suggested_entry_low == null || analysis.smart_entry_advisor.suggested_entry_high == null
                        ? 'No hay soporte cercano para una orden límite; no entres a mercado.'
                        : `Zona ${formatLevel(analysis.smart_entry_advisor.suggested_entry_low)} – ${formatLevel(analysis.smart_entry_advisor.suggested_entry_high)}`}
                      {analysis.smart_entry_advisor.snap_to ? ` · ancla ${analysis.smart_entry_advisor.snap_to}` : ''}
                      {analysis.smart_entry_advisor.order_type === 'LIMIT' && (analysis.smart_entry_advisor.wait_pct ?? 0) > 0
                        ? ` · espera ${analysis.smart_entry_advisor.wait_pct?.toFixed(1)}%`
                        : ''}
                    </div>
                  </div>

                  <p style={{ margin: '12px 0 0 0', fontSize: '13px', color: 'var(--text-secondary)', lineHeight: '1.5' }}>
                    {analysis.smart_entry_advisor.rationale}
                  </p>
                </div>
              )}

              {analysis.market_data && analysis.prediction && (
                <PlacementLadder
                  lastPrice={analysis.market_data.last_price}
                  direction={analysis.prediction.direction}
                  entryLow={analysis.smart_entry_advisor?.suggested_entry_low ?? analysis.prediction.entry_min}
                  entryHigh={analysis.smart_entry_advisor?.suggested_entry_high ?? analysis.prediction.entry_max}
                  plannedEntry={analysis.smart_entry_advisor?.planned_entry ?? ((analysis.prediction.entry_min + analysis.prediction.entry_max) / 2)}
                  tp1={analysis.prediction.tp1}
                  tp2={analysis.prediction.tp2}
                  tp3={analysis.prediction.tp3}
                  sl={analysis.prediction.sl}
                  orderType={analysis.smart_entry_advisor?.order_type ?? 'MARKET'}
                  magnets={[
                    analysis.prediction.vwap ? { id: 'vwap', label: 'VWAP 24h', price: analysis.prediction.vwap } : null,
                    analysis.prediction.pdh ? { id: 'pdh', label: 'PDH 24h', price: analysis.prediction.pdh } : null,
                    analysis.prediction.pdl ? { id: 'pdl', label: 'PDL 24h', price: analysis.prediction.pdl } : null,
                    ...(analysis.short_squeeze_analysis?.liquidation_clusters ?? []).map((cluster, i) => ({
                      id: `liq-${i}`,
                      label: cluster.kind === 'LONG_LIQ' ? `Liq longs · ${cluster.count ?? cluster.leverage}` : `Liq shorts · ${cluster.count ?? cluster.leverage}`,
                      price: cluster.price,
                      tone: 'liq' as const,
                    })),
                  ].filter((m): m is { id: string; label: string; price: number; tone?: 'magnet' | 'liq' } => m != null)}
                />
              )}

              {/* Technical Explanation Alert */}
              <div 
                style={{ 
                  display: 'flex', 
                  gap: '12px', 
                  alignItems: 'center', 
                  padding: '14px 18px', 
                  background: 'rgba(255, 255, 255, 0.02)', 
                  border: '1px solid var(--border-color)', 
                  borderRadius: '10px',
                  fontSize: '13.5px',
                  lineHeight: '1.5',
                  color: 'var(--text-primary)',
                  textAlign: 'left'
                }}
              >
                <Info size={18} style={{ color: 'var(--color-info)', flexShrink: 0 }} />
                <div style={{ display: 'flex', flexDirection: 'column', gap: '4px' }}>
                  <span>{analysis.prediction.explanation}</span>
                  <span style={{ fontSize: '12px', color: 'var(--text-secondary)', fontWeight: '500', display: 'flex', alignItems: 'center', gap: '4px' }}>
                    <strong>Validez:</strong> {analysis.prediction.validity_desc}
                  </span>
                </div>
              </div>

              {/* Button to Open Position */}
              <div style={{ marginTop: '20px', display: 'flex', justifyContent: 'flex-end' }}>
                <button
                  className="btn btn-primary"
                  onClick={() => {
                    if (analysis && analysis.prediction) {
                      const advisor = analysis.smart_entry_advisor;
                      const calculatedEntry = advisor?.order_type === 'WAIT' ? 0 : advisor?.planned_entry
                        ?? (advisor && (advisor.status === 'PULLBACK_RECOMMENDED' || advisor.status === 'AVOID_EXHAUSTION')
                          ? (analysis.prediction.direction === 'SHORT' ? advisor.suggested_entry_low : advisor.suggested_entry_high)
                          : (analysis.market_data?.last_price || 0)) ?? 0;

                      setPositionForm({
                        coin: analysis.coin,
                        direction: (analysis.prediction.direction === 'SHORT' ? 'SHORT' : 'LONG') as 'LONG' | 'SHORT',
                        entryPrice: calculatedEntry,
                        leverage: 10,
                        tp1: analysis.prediction.tp1,
                        tp2: analysis.prediction.tp2,
                        tp3: analysis.prediction.tp3,
                        sl: analysis.prediction.sl,
                        size: 100
                      });
                      setShowOpenPositionModal(true);
                    }
                  }}
                  style={{ gap: '8px', padding: '10px 20px', fontSize: '13.5px' }}
                >
                  <TrendingUp size={16} />
                  Abrir Posición en {analysis.coin}
                </button>
              </div>

            </div>
          )}

          {/* New Card: Short Squeeze Detector */}
          {analysis.short_squeeze_analysis && (
            <div className="glass-card" style={{ 
              padding: '24px 28px',
              borderLeft: `4px solid ${
                analysis.short_squeeze_analysis.risk_level === 'CRITICAL' ? 'var(--color-short)' :
                analysis.short_squeeze_analysis.risk_level === 'HIGH' ? '#f97316' :
                analysis.short_squeeze_analysis.risk_level === 'MEDIUM' ? 'var(--color-gold)' :
                'var(--color-long)'
              }`
            }}>
              <h3 className="chart-title" style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: '8px', marginBottom: '20px' }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                  <AlertTriangle size={18} style={{ 
                    color: analysis.short_squeeze_analysis.risk_level === 'CRITICAL' ? 'var(--color-short)' :
                           analysis.short_squeeze_analysis.risk_level === 'HIGH' ? '#f97316' :
                           'var(--color-gold)'
                  }} />
                  Detector de Riesgo de Short Squeeze
                </div>
                <span className="badge" style={{
                  fontSize: '11px',
                  padding: '3px 10px',
                  fontWeight: 'bold',
                  background: analysis.short_squeeze_analysis.risk_level === 'CRITICAL' ? 'rgba(244, 63, 94, 0.15)' :
                              analysis.short_squeeze_analysis.risk_level === 'HIGH' ? 'rgba(249, 115, 22, 0.15)' :
                              analysis.short_squeeze_analysis.risk_level === 'MEDIUM' ? 'rgba(234, 179, 8, 0.15)' :
                              'rgba(16, 185, 129, 0.15)',
                  color: analysis.short_squeeze_analysis.risk_level === 'CRITICAL' ? 'var(--color-short)' :
                         analysis.short_squeeze_analysis.risk_level === 'HIGH' ? '#f97316' :
                         analysis.short_squeeze_analysis.risk_level === 'MEDIUM' ? 'var(--color-gold)' :
                         'var(--color-long)',
                  border: `1px solid ${
                    analysis.short_squeeze_analysis.risk_level === 'CRITICAL' ? 'rgba(244, 63, 94, 0.3)' :
                    analysis.short_squeeze_analysis.risk_level === 'HIGH' ? 'rgba(249, 115, 22, 0.3)' :
                    analysis.short_squeeze_analysis.risk_level === 'MEDIUM' ? 'rgba(234, 179, 8, 0.3)' :
                    'rgba(16, 185, 129, 0.3)'
                  }`
                }}>
                  {analysis.short_squeeze_analysis.risk_level}
                </span>
              </h3>

              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(300px, 1fr))', gap: '24px' }}>
                
                {/* Left Side: Score & Verdict */}
                <div style={{ display: 'flex', flexDirection: 'column', gap: '16px' }}>
                  <div>
                    <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: '8px', fontSize: '13px', color: 'var(--text-secondary)' }}>
                      <span>Probabilidad de Squeeze</span>
                      <strong style={{ fontSize: '15px', color: 'var(--text-primary)' }}>
                        {analysis.short_squeeze_analysis.probability_score}%
                      </strong>
                    </div>
                    <div className="breakdown-bar-bg" style={{ height: '10px' }}>
                      <div 
                        className="breakdown-bar-fill" 
                        style={{ 
                          width: `${analysis.short_squeeze_analysis.probability_score}%`, 
                          background: `linear-gradient(90deg, 
                            var(--color-long) 0%, 
                            var(--color-gold) 50%, 
                            var(--color-short) 100%)`,
                          borderRadius: '5px'
                        }}
                      ></div>
                    </div>
                  </div>

                  <div style={{ 
                    padding: '16px', 
                    background: 'rgba(255, 255, 255, 0.01)', 
                    border: '1px solid var(--border-color)', 
                    borderRadius: '12px',
                    fontSize: '13.5px',
                    lineHeight: '1.5',
                    color: 'var(--text-primary)'
                  }}>
                    {analysis.short_squeeze_analysis.verdict}
                  </div>
                </div>

                {/* Right Side: Factors & Liquidation Levels */}
                <div style={{ display: 'flex', flexDirection: 'column', gap: '16px' }}>
                  
                  {/* Table of Factors */}
                  <div style={{ display: 'flex', flexDirection: 'column', gap: '8px', fontSize: '12.5px' }}>
                    <div style={{ display: 'flex', justifyContent: 'space-between', padding: '4px 0', borderBottom: '1px solid rgba(255,255,255,0.02)' }}>
                      <span style={{ color: 'var(--text-secondary)' }}>Tasa de Financiación (FR):</span>
                      <strong>{analysis.short_squeeze_analysis.factors.funding_rate_status}</strong>
                    </div>
                    <div style={{ display: 'flex', justifyContent: 'space-between', padding: '4px 0', borderBottom: '1px solid rgba(255,255,255,0.02)' }}>
                      <span style={{ color: 'var(--text-secondary)' }}>Interés Abierto (OI 1h):</span>
                      <strong>{analysis.short_squeeze_analysis.factors.oi_status}</strong>
                    </div>
                    <div style={{ display: 'flex', justifyContent: 'space-between', padding: '4px 0', borderBottom: '1px solid rgba(255,255,255,0.02)' }}>
                      <span style={{ color: 'var(--text-secondary)' }}>Ratio Long/Short:</span>
                      <strong>{analysis.short_squeeze_analysis.factors.ls_ratio_status}</strong>
                    </div>
                    <div style={{ display: 'flex', justifyContent: 'space-between', padding: '4px 0' }}>
                      <span style={{ color: 'var(--text-secondary)' }}>Liquidaciones Recientes de Shorts:</span>
                      <strong style={{ 
                        color: analysis.short_squeeze_analysis.factors.recent_liquidations_count > 0 ? 'var(--color-short)' : 'var(--text-primary)' 
                      }}>
                        {analysis.short_squeeze_analysis.factors.recent_liquidations_count} órdenes
                      </strong>
                    </div>
                  </div>

                  {/* Liquidation Clusters */}
                  {analysis.short_squeeze_analysis.liquidation_clusters && (
                    <div style={{ padding: '12px', background: 'rgba(255, 255, 255, 0.02)', border: '1px solid var(--border-color)', borderRadius: '12px' }}>
                      <span style={{ fontSize: '11px', color: 'var(--text-muted)', display: 'block', textTransform: 'uppercase', fontWeight: '700', marginBottom: '8px' }}>
                        Clusters reales (stream forceOrder Binance)
                      </span>
                      {analysis.short_squeeze_analysis.liquidation_clusters.length === 0 ? (
                        <span style={{ fontSize: '12px', color: 'var(--text-muted)' }}>
                          Aún no hay liquidaciones recientes en el stream. El plan usa ATR hasta que lleguen.
                        </span>
                      ) : (
                      <div style={{ display: 'flex', flexDirection: 'column', gap: '6px' }}>
                        {analysis.short_squeeze_analysis.liquidation_clusters.map((cluster, i) => (
                          <div key={i} style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', fontSize: '12px' }}>
                            <div style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
                              <span className="badge" style={{ 
                                padding: '1px 6px', 
                                fontSize: '10px',
                                background: cluster.risk === 'CRITICAL' ? 'rgba(244, 63, 94, 0.1)' :
                                            cluster.risk === 'HIGH' ? 'rgba(249, 115, 22, 0.1)' :
                                            'rgba(234, 179, 8, 0.1)',
                                color: cluster.risk === 'CRITICAL' ? 'var(--color-short)' :
                                       cluster.risk === 'HIGH' ? '#f97316' :
                                       'var(--color-gold)'
                              }}>
                                {cluster.kind === 'LONG_LIQ' ? 'Liq longs' : 'Liq shorts'}
                              </span>
                              <span style={{ color: 'var(--text-muted)' }}>
                                {cluster.count ?? cluster.leverage} · {cluster.pct_change > 0 ? '+' : ''}{cluster.pct_change}%
                              </span>
                            </div>
                            <strong style={{ fontFamily: 'Space Grotesk' }}>
                              {cluster.price.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 4 })} USDT
                            </strong>
                          </div>
                        ))}
                      </div>
                      )}
                    </div>
                  )}

                </div>

              </div>
            </div>
          )}

          {(analysis.technical_data?.price_stretch || analysis.technical_data?.volume_flow || analysis.technical_data?.ema_structure || analysis.technical_data?.ema_ribbon || analysis.technical_data?.sar_confluence || analysis.technical_data?.sr_levels) && (
            <div className="glass-card" style={{ padding: '24px 28px' }}>
              <h3 className="chart-title" style={{ display: 'flex', alignItems: 'center', gap: '8px', marginBottom: '18px' }}>
                <TrendingUp size={18} style={{ color: 'var(--color-gold)' }} />
                Precio, EMAs, SAR, S/R y flujo de volumen
              </h3>
              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(260px, 1fr))', gap: '16px' }}>
                {analysis.technical_data.sr_levels && (analysis.technical_data.sr_levels.resistance || analysis.technical_data.sr_levels.support) && (() => {
                  const sr = analysis.technical_data.sr_levels!;
                  const fmt = (n: number) => (n >= 1000 ? n.toFixed(2) : n >= 1 ? n.toFixed(4) : n.toPrecision(4));
                  const isShort = analysis.direction === 'SHORT';
                  return (
                    <div style={{ padding: '16px', background: 'rgba(255,255,255,0.02)', border: '1px solid var(--border-color)', borderRadius: '12px' }}>
                      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '10px' }}>
                        <span style={{ fontSize: '11px', color: 'var(--text-muted)', textTransform: 'uppercase', fontWeight: 700 }}>
                          {isShort ? 'Límite / objetivo SHORT' : 'Techo / piso LONG'} · {sr.tf}
                        </span>
                      </div>
                      <p style={{ margin: '0 0 12px', fontSize: '13px', color: 'var(--text-secondary)', lineHeight: 1.45 }}>
                        {isShort
                          ? `SHORT: límite de entrada en resistencia${sr.resistance ? ` @ ${fmt(sr.resistance.price)}` : ''} · objetivo hacia soporte${sr.support ? ` @ ${fmt(sr.support.price)}` : ''}. Si rompe la R al alza, el short queda invalidado.`
                          : `LONG: techo de subida en resistencia${sr.resistance ? ` @ ${fmt(sr.resistance.price)}` : ''} · piso en soporte${sr.support ? ` @ ${fmt(sr.support.price)}` : ''}. Si pierde la S, el long queda invalidado.`}
                      </p>
                      <div style={{ display: 'flex', flexDirection: 'column', gap: '6px', fontSize: '13px' }}>
                        {sr.resistance && (
                          <div style={{ display: 'flex', justifyContent: 'space-between' }}>
                            <span style={{ color: 'var(--color-short)' }}>
                              {isShort ? `Límite SHORT (${sr.resistance.source})` : `Techo LONG (${sr.resistance.source})`}
                            </span>
                            <strong>{fmt(sr.resistance.price)} · +{sr.resistance.dist_pct.toFixed(2)}%</strong>
                          </div>
                        )}
                        {sr.support && (
                          <div style={{ display: 'flex', justifyContent: 'space-between' }}>
                            <span style={{ color: 'var(--color-long)' }}>
                              {isShort ? `Objetivo SHORT (${sr.support.source})` : `Piso LONG (${sr.support.source})`}
                            </span>
                            <strong>{fmt(sr.support.price)} · {sr.support.dist_pct.toFixed(2)}%</strong>
                          </div>
                        )}
                      </div>
                    </div>
                  );
                })()}
                {analysis.technical_data.price_stretch && (() => {
                  const stretch = analysis.technical_data.price_stretch;
                  const hot = stretch.status === 'INFLADO' || stretch.status === 'ESTIRADO';
                  const cold = stretch.status === 'DEPRIMIDO' || stretch.status === 'DEBIL';
                  const tone = hot ? 'var(--color-short)' : cold ? 'var(--color-info)' : 'var(--color-long)';
                  return (
                    <div style={{ padding: '16px', background: 'rgba(255,255,255,0.02)', border: '1px solid var(--border-color)', borderRadius: '12px' }}>
                      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '10px' }}>
                        <span style={{ fontSize: '11px', color: 'var(--text-muted)', textTransform: 'uppercase', fontWeight: 700 }}>Precio vs valor</span>
                        <span className="badge" style={{ padding: '2px 8px', fontSize: '10px', color: tone, border: `1px solid ${tone}` }}>{stretch.status}</span>
                      </div>
                      <p style={{ margin: '0 0 12px', fontSize: '13px', color: 'var(--text-secondary)', lineHeight: 1.45 }}>{stretch.verdict}</p>
                      <div style={{ display: 'flex', flexDirection: 'column', gap: '6px', fontSize: '13px' }}>
                        <div style={{ display: 'flex', justifyContent: 'space-between' }}>
                          <span>Vs VWAP 24h</span>
                          <strong style={{ color: stretch.vwap_pct > 1.5 ? 'var(--color-short)' : stretch.vwap_pct < -1.5 ? 'var(--color-long)' : 'var(--text-primary)' }}>
                            {stretch.vwap_pct >= 0 ? '+' : ''}{stretch.vwap_pct.toFixed(2)}%
                          </strong>
                        </div>
                        <div style={{ display: 'flex', justifyContent: 'space-between' }}>
                          <span>Estiramiento ATR</span>
                          <strong>{stretch.atr_stretch >= 0 ? '+' : ''}{stretch.atr_stretch.toFixed(2)} ATR</strong>
                        </div>
                        <div style={{ display: 'flex', justifyContent: 'space-between' }}>
                          <span>Vs EMA 50</span>
                          <strong>{stretch.ema50_pct >= 0 ? '+' : ''}{stretch.ema50_pct.toFixed(2)}%</strong>
                        </div>
                        {typeof stretch.premium_pct === 'number' && (
                          <div style={{ display: 'flex', justifyContent: 'space-between' }}>
                            <span>Prima perp vs índice</span>
                            <strong style={{ color: stretch.premium_pct > 0.1 ? 'var(--color-short)' : stretch.premium_pct < -0.1 ? 'var(--color-long)' : 'var(--text-primary)' }}>
                              {stretch.premium_pct >= 0 ? '+' : ''}{stretch.premium_pct.toFixed(3)}%
                            </strong>
                          </div>
                        )}
                      </div>
                      {stretch.notes.length > 0 && (
                        <div style={{ marginTop: '10px', fontSize: '11px', color: 'var(--text-muted)' }}>{stretch.notes.join(' · ')}</div>
                      )}
                    </div>
                  );
                })()}

                {analysis.technical_data.ema_structure && analysis.technical_data.ema_structure.setup !== 'NONE' && (() => {
                  const ema = analysis.technical_data.ema_structure;
                  const setupLabel =
                    ema.setup === 'RETEST' ? 'Retest EMA 50' :
                    ema.setup === 'CHASE' ? 'Lejos / chase' :
                    ema.setup === 'CHOP' ? 'Chop 50-200' :
                    ema.setup === 'CONTRA' ? 'A contracorriente' :
                    'Sostiene EMA 50';
                  const actionLabel =
                    ema.action === 'LIMIT_RETEST' ? 'Limit en retest' :
                    ema.action === 'ESPERAR' ? 'Espera retest' :
                    ema.action === 'CONTRA' ? 'No como tendencia' :
                    ema.action === 'CUIDADO' ? 'Cuidado' :
                    'OK con limit';
                  const tone =
                    ema.setup === 'RETEST' ? 'var(--color-long)' :
                    ema.setup === 'CHASE' || ema.setup === 'CONTRA' ? 'var(--color-short)' :
                    ema.setup === 'CHOP' ? 'var(--color-gold)' :
                    'var(--color-info)';
                  const stackTone = ema.stack === 'ALCISTA' ? 'var(--color-long)' : ema.stack === 'BAJISTA' ? 'var(--color-short)' : 'var(--text-muted)';
                  return (
                    <div style={{ padding: '16px', background: 'rgba(255,255,255,0.02)', border: '1px solid var(--border-color)', borderRadius: '12px' }}>
                      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '10px' }}>
                        <span style={{ fontSize: '11px', color: 'var(--text-muted)', textTransform: 'uppercase', fontWeight: 700, display: 'flex', alignItems: 'center', gap: '6px' }}>
                          <LineChart size={12} /> EMA 50 / 200
                        </span>
                        <span className="badge" style={{ padding: '2px 8px', fontSize: '10px', color: tone, border: `1px solid ${tone}` }}>{setupLabel}</span>
                      </div>
                      <p style={{ margin: '0 0 12px', fontSize: '13px', color: 'var(--text-secondary)', lineHeight: 1.45 }}>{ema.verdict}</p>
                      <div style={{ display: 'flex', flexDirection: 'column', gap: '6px', fontSize: '13px' }}>
                        <div style={{ display: 'flex', justifyContent: 'space-between' }}>
                          <span>Stack</span>
                          <strong style={{ color: stackTone }}>{ema.stack}{ema.ema50_rising ? ' · 50 sube' : ''}</strong>
                        </div>
                        <div style={{ display: 'flex', justifyContent: 'space-between' }}>
                          <span>Vs EMA 50</span>
                          <strong style={{ color: ema.near_50 ? 'var(--color-gold)' : 'var(--text-primary)' }}>
                            {ema.ema50_pct >= 0 ? '+' : ''}{ema.ema50_pct.toFixed(2)}%
                            {ema.dist_50_atr ? ` · ${ema.dist_50_atr >= 0 ? '+' : ''}${ema.dist_50_atr.toFixed(2)} ATR` : ''}
                          </strong>
                        </div>
                        <div style={{ display: 'flex', justifyContent: 'space-between' }}>
                          <span>Vs EMA 200</span>
                          <strong>{ema.ema200_pct >= 0 ? '+' : ''}{ema.ema200_pct.toFixed(2)}%</strong>
                        </div>
                        <div style={{ display: 'flex', justifyContent: 'space-between' }}>
                          <span>Acción</span>
                          <strong style={{ color: tone }}>{actionLabel}</strong>
                        </div>
                      </div>
                      {ema.notes.length > 0 && (
                        <div style={{ marginTop: '10px', fontSize: '11px', color: 'var(--text-muted)' }}>{ema.notes.join(' · ')}</div>
                      )}
                    </div>
                  );
                })()}

                {analysis.technical_data.ema_ribbon && analysis.technical_data.ema_ribbon.state !== 'NONE' && (() => {
                  const rib = analysis.technical_data.ema_ribbon;
                  const stateLabel =
                    rib.state === 'IGNICION' ? 'Ignición LONG' :
                    rib.state === 'COMPRIMIDO' ? 'Ovillo comprimido' :
                    rib.state === 'EXPANDIDO' ? 'Ya se abrió' :
                    'Sin ovillo';
                  const tone =
                    rib.state === 'IGNICION' ? 'var(--color-long)' :
                    rib.state === 'COMPRIMIDO' ? 'var(--color-gold)' :
                    rib.state === 'EXPANDIDO' ? 'var(--color-short)' :
                    'var(--text-muted)';
                  return (
                    <div style={{ padding: '16px', background: 'rgba(255,255,255,0.02)', border: '1px solid var(--border-color)', borderRadius: '12px' }}>
                      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '10px' }}>
                        <span style={{ fontSize: '11px', color: 'var(--text-muted)', textTransform: 'uppercase', fontWeight: 700 }}>Ribbon 10 / 20 / 50 / 200</span>
                        <span className="badge" style={{ padding: '2px 8px', fontSize: '10px', color: tone, border: `1px solid ${tone}` }}>{stateLabel}</span>
                      </div>
                      <p style={{ margin: '0 0 12px', fontSize: '13px', color: 'var(--text-secondary)', lineHeight: 1.45 }}>{rib.verdict}</p>
                      <div style={{ display: 'flex', flexDirection: 'column', gap: '6px', fontSize: '13px' }}>
                        <div style={{ display: 'flex', justifyContent: 'space-between' }}>
                          <span>Ancho del ovillo</span>
                          <strong>{rib.width_pct.toFixed(2)}% <span style={{ color: 'var(--text-muted)', fontWeight: 500 }}>(12h: {rib.width_prev_pct.toFixed(2)}%)</span></strong>
                        </div>
                        <div style={{ display: 'flex', justifyContent: 'space-between' }}>
                          <span>Precio vs ribbon</span>
                          <strong>{rib.price_vs_ribbon === 'ABOVE' ? 'Por encima' : rib.price_vs_ribbon === 'BELOW' ? 'Por debajo' : 'Dentro'}</strong>
                        </div>
                        <div style={{ display: 'flex', justifyContent: 'space-between' }}>
                          <span>Score brinco LONG</span>
                          <strong style={{ color: tone }}>{rib.long_score}</strong>
                        </div>
                      </div>
                      {rib.notes.length > 0 && (
                        <div style={{ marginTop: '10px', fontSize: '11px', color: 'var(--text-muted)' }}>{rib.notes.join(' · ')}</div>
                      )}
                    </div>
                  );
                })()}

                {analysis.technical_data.sar_confluence && analysis.technical_data.sar_confluence.sar_side !== 'NEUTRAL' && (() => {
                  const sar = analysis.technical_data.sar_confluence;
                  const isTripleLong = sar.state === 'TRIPLE_LONG';
                  const isTripleShort = sar.state === 'TRIPLE_SHORT';
                  const isExtended = sar.state === 'EXTENDED_LONG' || sar.state === 'EXTENDED_SHORT';
                  const isPartial = sar.state === 'PARTIAL_LONG' || sar.state === 'PARTIAL_SHORT';

                  const badgeLabel =
                    isTripleLong ? '3/3 TRIPLE LONG' :
                    isTripleShort ? '3/3 TRIPLE SHORT' :
                    isExtended ? `Maduro (${sar.bars_since_flip}v)` :
                    isPartial ? `2/3 ${sar.sar_side}` :
                    `1/3 Solo SAR ${sar.sar_side}`;

                  const tone =
                    isTripleLong ? 'var(--color-long)' :
                    isTripleShort ? 'var(--color-short)' :
                    isExtended ? 'var(--color-short)' :
                    isPartial ? 'var(--color-gold)' :
                    'var(--text-muted)';

                  return (
                    <div style={{
                      padding: '16px',
                      background: isTripleLong ? 'rgba(16, 185, 129, 0.04)' : isTripleShort ? 'rgba(244, 63, 94, 0.04)' : 'rgba(255,255,255,0.02)',
                      border: isTripleLong ? '1px solid rgba(16, 185, 129, 0.35)' : isTripleShort ? '1px solid rgba(244, 63, 94, 0.35)' : '1px solid var(--border-color)',
                      borderRadius: '12px',
                    }}>
                      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '10px' }}>
                        <span style={{ fontSize: '11px', color: 'var(--text-muted)', textTransform: 'uppercase', fontWeight: 700 }}>
                          SAR + OI + Volumen
                        </span>
                        <span className="badge" style={{ padding: '2px 8px', fontSize: '10px', color: tone, border: `1px solid ${tone}` }}>
                          {badgeLabel}
                        </span>
                      </div>
                      <p style={{ margin: '0 0 12px', fontSize: '13px', color: 'var(--text-secondary)', lineHeight: 1.45 }}>
                        {sar.verdict}
                      </p>
                      <div style={{ display: 'flex', flexDirection: 'column', gap: '6px', fontSize: '13px' }}>
                        <div style={{ display: 'flex', justifyContent: 'space-between' }}>
                          <span>1. Puntos SAR (1h)</span>
                          <strong style={{ color: sar.sar_side === 'LONG' ? 'var(--color-long)' : 'var(--color-short)' }}>
                            {sar.sar_side === 'LONG' ? 'Abajo (LONG)' : 'Arriba (SHORT)'} · {sar.bars_since_flip}v
                            {sar.fresh_flip ? ' 🔥' : ''}
                          </strong>
                        </div>
                        <div style={{ display: 'flex', justifyContent: 'space-between' }}>
                          <span>2. Open Interest (1h)</span>
                          <strong style={{ color: sar.oi_rising ? 'var(--color-long)' : sar.oi_change_1h < 0 ? 'var(--color-short)' : 'var(--text-muted)' }}>
                            {sar.oi_change_1h >= 0 ? '+' : ''}{sar.oi_change_1h.toFixed(2)}% {sar.oi_rising ? '✓' : '—'}
                          </strong>
                        </div>
                        <div style={{ display: 'flex', justifyContent: 'space-between' }}>
                          <span>3. Volumen vs media</span>
                          <strong style={{ color: sar.vol_rising ? 'var(--color-long)' : 'var(--text-muted)' }}>
                            ×{sar.vol_ratio.toFixed(2)} {sar.vol_rising ? '✓' : '—'}
                          </strong>
                        </div>
                        <div style={{ display: 'flex', justifyContent: 'space-between' }}>
                          <span>Trailing SAR 1h</span>
                          <strong>
                            {formatLevel(sar.sar_value)} <span style={{ color: 'var(--text-muted)', fontWeight: 500 }}>({sar.sar_dist_pct >= 0 ? '+' : ''}{sar.sar_dist_pct.toFixed(2)}%)</span>
                          </strong>
                        </div>
                      </div>
                      {sar.notes.length > 0 && (
                        <div style={{ marginTop: '10px', fontSize: '11px', color: 'var(--text-muted)' }}>
                          {sar.notes.join(' · ')}
                        </div>
                      )}
                    </div>
                  );
                })()}

                {analysis.technical_data.volume_flow && (() => {
                  const flow = analysis.technical_data.volume_flow;
                  const total = flow.buy_quote + flow.sell_quote;
                  const buyPct = total > 0 ? (flow.buy_quote / total) * 100 : 50;
                  const tone = flow.flow === 'ENTRANDO' ? 'var(--color-long)' : flow.flow === 'SALIENDO' ? 'var(--color-short)' : 'var(--text-muted)';
                  return (
                    <div style={{ padding: '16px', background: 'rgba(255,255,255,0.02)', border: '1px solid var(--border-color)', borderRadius: '12px' }}>
                      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '10px' }}>
                        <span style={{ fontSize: '11px', color: 'var(--text-muted)', textTransform: 'uppercase', fontWeight: 700 }}>Volumen {flow.window}</span>
                        <span className="badge" style={{ padding: '2px 8px', fontSize: '10px', color: tone, border: `1px solid ${tone}` }}>
                          {flow.flow === 'ENTRANDO' ? 'ENTRANDO' : flow.flow === 'SALIENDO' ? 'SALIENDO' : 'MIXTO'}
                        </span>
                      </div>
                      <div style={{ display: 'flex', height: '10px', borderRadius: '6px', overflow: 'hidden', marginBottom: '10px', background: 'rgba(255,255,255,0.06)' }}>
                        <div style={{ width: `${buyPct}%`, background: 'var(--color-long)' }} />
                        <div style={{ width: `${100 - buyPct}%`, background: 'var(--color-short)' }} />
                      </div>
                      <div style={{ display: 'flex', flexDirection: 'column', gap: '6px', fontSize: '13px' }}>
                        <div style={{ display: 'flex', justifyContent: 'space-between' }}>
                          <span style={{ display: 'flex', alignItems: 'center', gap: '4px' }}><ArrowUpRight size={14} style={{ color: 'var(--color-long)' }} /> Compra taker</span>
                          <strong style={{ color: 'var(--color-long)' }}>{formatUsdFlow(flow.buy_quote)}</strong>
                        </div>
                        <div style={{ display: 'flex', justifyContent: 'space-between' }}>
                          <span style={{ display: 'flex', alignItems: 'center', gap: '4px' }}><ArrowDownRight size={14} style={{ color: 'var(--color-short)' }} /> Venta taker</span>
                          <strong style={{ color: 'var(--color-short)' }}>{formatUsdFlow(flow.sell_quote)}</strong>
                        </div>
                        <div style={{ display: 'flex', justifyContent: 'space-between' }}>
                          <span>Delta neto</span>
                          <strong style={{ color: flow.delta_quote >= 0 ? 'var(--color-long)' : 'var(--color-short)' }}>
                            {flow.delta_quote >= 0 ? '+' : ''}{formatUsdFlow(flow.delta_quote)} ({flow.delta_pct >= 0 ? '+' : ''}{flow.delta_pct.toFixed(1)}%)
                          </strong>
                        </div>
                        <div style={{ display: 'flex', justifyContent: 'space-between' }}>
                          <span>Última vela 15m</span>
                          <strong style={{ color: flow.last_bar_flow === 'ENTRANDO' ? 'var(--color-long)' : flow.last_bar_flow === 'SALIENDO' ? 'var(--color-short)' : 'var(--text-primary)' }}>
                            {flow.last_bar_flow} {flow.last_bar_delta_pct >= 0 ? '+' : ''}{flow.last_bar_delta_pct.toFixed(1)}%
                          </strong>
                        </div>
                      </div>
                    </div>
                  );
                })()}
              </div>
            </div>
          )}

          {analysis.futures_data?.whale_radar && (
            <div className="glass-card" style={{ padding: '24px 28px' }}>
              <h3 className="chart-title" style={{ display: 'flex', alignItems: 'center', gap: '8px', marginBottom: '8px' }}>
                <Fish size={18} style={{ color: 'var(--color-info)' }} />
                Radar de ballenas
              </h3>
              <p style={{ fontSize: '12px', color: 'var(--text-muted)', margin: '0 0 16px' }}>
                Prints grandes en el perp (p95 de aggTrades) y muros del libro ±2%. No es on-chain de wallets.
              </p>
              {(() => {
                const radar = analysis.futures_data?.whale_radar;
                if (!radar) return null;
                const tone = radar.bias === 'COMPRAN' ? 'var(--color-long)' : radar.bias === 'VENDEN' ? 'var(--color-short)' : 'var(--text-muted)';
                const total = radar.buy_usd + radar.sell_usd;
                const buyPct = total > 0 ? (radar.buy_usd / total) * 100 : 50;
                return (
                  <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(260px, 1fr))', gap: '16px' }}>
                    <div style={{ padding: '16px', background: 'rgba(255,255,255,0.02)', border: '1px solid var(--border-color)', borderRadius: '12px' }}>
                      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '10px' }}>
                        <span style={{ fontSize: '11px', color: 'var(--text-muted)', textTransform: 'uppercase', fontWeight: 700 }}>Sesgo</span>
                        <span className="badge" style={{ padding: '2px 8px', fontSize: '10px', color: tone, border: `1px solid ${tone}` }}>{radar.bias}</span>
                      </div>
                      <p style={{ margin: '0 0 12px', fontSize: '13px', color: 'var(--text-secondary)', lineHeight: 1.45 }}>{radar.verdict}</p>
                      <div style={{ display: 'flex', height: '10px', borderRadius: '6px', overflow: 'hidden', marginBottom: '10px', background: 'rgba(255,255,255,0.06)' }}>
                        <div style={{ width: `${buyPct}%`, background: 'var(--color-long)' }} />
                        <div style={{ width: `${100 - buyPct}%`, background: 'var(--color-short)' }} />
                      </div>
                      <div style={{ display: 'flex', flexDirection: 'column', gap: '6px', fontSize: '13px' }}>
                        <div style={{ display: 'flex', justifyContent: 'space-between' }}>
                          <span>Compras ballena</span>
                          <strong style={{ color: 'var(--color-long)' }}>{formatUsdFlow(radar.buy_usd)}</strong>
                        </div>
                        <div style={{ display: 'flex', justifyContent: 'space-between' }}>
                          <span>Ventas ballena</span>
                          <strong style={{ color: 'var(--color-short)' }}>{formatUsdFlow(radar.sell_usd)}</strong>
                        </div>
                        <div style={{ display: 'flex', justifyContent: 'space-between' }}>
                          <span>Delta</span>
                          <strong style={{ color: radar.delta_usd >= 0 ? 'var(--color-long)' : 'var(--color-short)' }}>
                            {radar.delta_usd >= 0 ? '+' : ''}{formatUsdFlow(radar.delta_usd)}
                          </strong>
                        </div>
                        <div style={{ display: 'flex', justifyContent: 'space-between' }}>
                          <span>Umbral print</span>
                          <strong>≥ {formatUsdFlow(radar.threshold_usd)} · {radar.print_count} prints</strong>
                        </div>
                      </div>
                    </div>
                    <div style={{ padding: '16px', background: 'rgba(255,255,255,0.02)', border: '1px solid var(--border-color)', borderRadius: '12px' }}>
                      <span style={{ fontSize: '11px', color: 'var(--text-muted)', textTransform: 'uppercase', fontWeight: 700, display: 'block', marginBottom: '10px' }}>Muros y prints</span>
                      <div style={{ display: 'flex', flexDirection: 'column', gap: '8px', fontSize: '13px' }}>
                        <div style={{ display: 'flex', justifyContent: 'space-between' }}>
                          <span>Muro bid</span>
                          <strong style={{ color: 'var(--color-long)' }}>
                            {radar.bid_wall ? `${formatLevel(radar.bid_wall.price)} · ${formatUsdFlow(radar.bid_wall.usd)}` : '—'}
                          </strong>
                        </div>
                        <div style={{ display: 'flex', justifyContent: 'space-between' }}>
                          <span>Muro ask</span>
                          <strong style={{ color: 'var(--color-short)' }}>
                            {radar.ask_wall ? `${formatLevel(radar.ask_wall.price)} · ${formatUsdFlow(radar.ask_wall.usd)}` : '—'}
                          </strong>
                        </div>
                        {radar.largest.map((print, i) => (
                          <div key={`${print.side}-${i}`} style={{ display: 'flex', justifyContent: 'space-between', color: print.side === 'BUY' ? 'var(--color-long)' : 'var(--color-short)' }}>
                            <span>{print.side === 'BUY' ? 'Buy' : 'Sell'} {formatLevel(print.price)}</span>
                            <strong>{formatUsdFlow(print.usd)}</strong>
                          </div>
                        ))}
                        {radar.largest.length === 0 && (
                          <span style={{ color: 'var(--text-muted)', fontSize: '12px' }}>Aún no hay prints por encima del umbral.</span>
                        )}
                      </div>
                    </div>
                  </div>
                );
              })()}
            </div>
          )}

          {/* New Card: Technical & Futures Indicators Detail */}
          {analysis.technical_data && (
            <div className="glass-card" style={{ padding: '24px 28px' }}>
              <h3 className="chart-title" style={{ display: 'flex', alignItems: 'center', gap: '8px', marginBottom: '20px' }}>
                <Activity size={18} style={{ color: 'var(--color-long)' }} />
                Detalles del Análisis Técnico e Indicadores de Futuros
              </h3>
              
              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: '20px' }}>
                
                {/* Multi-Timeframe Trend and RSI */}
                <div style={{ padding: '16px', background: 'rgba(255, 255, 255, 0.01)', border: '1px solid var(--border-color)', borderRadius: '12px' }}>
                  <span style={{ fontSize: '11px', color: 'var(--text-muted)', display: 'block', textTransform: 'uppercase', fontWeight: '700' }}>Tendencia y Multi-Temporalidad</span>
                  <div style={{ marginTop: '8px', display: 'flex', flexDirection: 'column', gap: '6px' }}>
                    <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '12px', borderBottom: '1px solid rgba(255, 255, 255, 0.02)', paddingBottom: '4px' }}>
                      <span>M15 Trend:</span>
                      <strong style={{ color: analysis.technical_data.tf_15m_trend === 'BULLISH' ? 'var(--color-long)' : 'var(--color-short)' }}>
                        {analysis.technical_data.tf_15m_trend === 'BULLISH' ? 'ALCISTA' : 'BAJISTA'} (RSI: {analysis.technical_data.tf_15m_rsi})
                      </strong>
                    </div>
                    <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '12px', borderBottom: '1px solid rgba(255, 255, 255, 0.02)', paddingBottom: '4px' }}>
                      <span>H1 Trend (RSI: {analysis.technical_data.rsi}):</span>
                      <strong style={{ color: analysis.technical_data.trend === 'BULLISH' ? 'var(--color-long)' : analysis.technical_data.trend === 'BEARISH' ? 'var(--color-short)' : 'var(--text-muted)' }}>
                        {analysis.technical_data.trend === 'BULLISH' ? 'ALCISTA' : analysis.technical_data.trend === 'BEARISH' ? 'BAJISTA' : 'NEUTRAL'}
                        {analysis.technical_data.ema_structure?.setup === 'RETEST' ? ' · retest 50' :
                          analysis.technical_data.ema_structure?.setup === 'CHASE' ? ' · lejos 50' :
                          analysis.technical_data.ema_structure?.setup === 'CHOP' ? ' · chop' : ''}
                      </strong>
                    </div>
                    <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '12px' }}>
                      <span>H4 Trend:</span>
                      <strong style={{ color: analysis.technical_data.tf_4h_trend === 'BULLISH' ? 'var(--color-long)' : 'var(--color-short)' }}>
                        {analysis.technical_data.tf_4h_trend === 'BULLISH' ? 'ALCISTA' : 'BAJISTA'} (RSI: {analysis.technical_data.tf_4h_rsi})
                      </strong>
                    </div>
                  </div>
                </div>

                {/* Volume indicators */}
                <div style={{ padding: '16px', background: 'rgba(255, 255, 255, 0.01)', border: '1px solid var(--border-color)', borderRadius: '12px' }}>
                  <span style={{ fontSize: '11px', color: 'var(--text-muted)', display: 'block', textTransform: 'uppercase', fontWeight: '700' }}>Análisis de Volumen</span>
                  <div style={{ marginTop: '8px', display: 'flex', flexDirection: 'column', gap: '6px' }}>
                    <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '13px' }}>
                      <span>Volumen Actual (1h):</span>
                      <strong>{analysis.technical_data.current_volume.toLocaleString()}</strong>
                    </div>
                    <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '13px' }}>
                      <span>Volumen Promedio 24h:</span>
                      <strong>{analysis.technical_data.avg_volume_24h.toLocaleString()}</strong>
                    </div>
                    <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '13px' }}>
                      <span>Pico de Volumen:</span>
                      <strong style={{ color: analysis.technical_data.volume_spike ? 'var(--color-long)' : 'var(--text-muted)' }}>
                        {analysis.technical_data.volume_spike ? 'SÍ (Volumen > 2x)' : 'NO'}
                      </strong>
                    </div>
                    {analysis.technical_data.volume_flow && (
                      <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '13px' }}>
                        <span>Flujo 3h:</span>
                        <strong style={{ color: analysis.technical_data.volume_flow.flow === 'ENTRANDO' ? 'var(--color-long)' : analysis.technical_data.volume_flow.flow === 'SALIENDO' ? 'var(--color-short)' : 'var(--text-primary)' }}>
                          {analysis.technical_data.volume_flow.flow} {analysis.technical_data.volume_flow.delta_pct >= 0 ? '+' : ''}{analysis.technical_data.volume_flow.delta_pct.toFixed(1)}%
                        </strong>
                      </div>
                    )}
                  </div>
                </div>

                {/* Futures details & Whale open interest */}
                <div style={{ 
                  padding: '16px', 
                  background: 'rgba(255, 255, 255, 0.01)', 
                  border: '1px solid var(--border-color)', 
                  borderRadius: '12px',
                  ...(!analysis.is_futures_analyzed ? { opacity: 0.5 } : {}) 
                }}>
                  <span style={{ fontSize: '11px', color: 'var(--text-muted)', display: 'block', textTransform: 'uppercase', fontWeight: '700' }}>Métricas de Futuros & Open Interest</span>
                  {!analysis.is_futures_analyzed ? (
                    <div style={{ marginTop: '24px', textAlign: 'center', fontSize: '12.5px', color: 'var(--text-muted)', fontStyle: 'italic' }}>
                      N/A (Análisis en SPOT)
                    </div>
                  ) : (
                    analysis.futures_data && (
                      <div style={{ marginTop: '8px', display: 'flex', flexDirection: 'column', gap: '6px' }}>
                        <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '13px' }}>
                          <span>Funding Rate:</span>
                          <strong style={{ color: analysis.futures_data.funding_rate > 0.0008 ? 'var(--color-short)' : 'var(--text-primary)' }}>
                            {(analysis.futures_data.funding_rate * 100).toFixed(4)}%
                          </strong>
                        </div>
                        <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '13px' }}>
                          <span>Long/Short Ratio:</span>
                          <strong style={{ color: analysis.futures_data.long_short_ratio > 1.2 ? 'var(--color-long)' : analysis.futures_data.long_short_ratio < 0.8 ? 'var(--color-short)' : 'var(--text-primary)' }}>
                            {analysis.futures_data.long_short_ratio.toFixed(2)}
                          </strong>
                        </div>
                        <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '13px' }}>
                          <span>Taker buy/sell 15m:</span>
                          <strong style={{ color: (analysis.futures_data.taker_buy_sell_ratio ?? 1) > 1.15 ? 'var(--color-long)' : (analysis.futures_data.taker_buy_sell_ratio ?? 1) < 0.85 ? 'var(--color-short)' : 'var(--text-primary)' }}>
                            {(analysis.futures_data.taker_buy_sell_ratio ?? 1).toFixed(2)}
                            {analysis.futures_data.taker_bias === 'BUYERS' ? ' · compran' : analysis.futures_data.taker_bias === 'SELLERS' ? ' · venden' : ''}
                          </strong>
                        </div>
                        <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '13px' }}>
                          <span>Top traders L/S:</span>
                          <strong style={{ color: (analysis.futures_data.top_trader_ls_ratio ?? 1) > 1.2 ? 'var(--color-long)' : (analysis.futures_data.top_trader_ls_ratio ?? 1) < 0.8 ? 'var(--color-short)' : 'var(--text-primary)' }}>
                            {(analysis.futures_data.top_trader_ls_ratio ?? 1).toFixed(2)}
                          </strong>
                        </div>
                        <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '13px' }}>
                          <span>Open Interest (1h):</span>
                          <strong style={{ color: analysis.futures_data.open_interest_change_1h > 0 ? 'var(--color-long)' : 'var(--color-short)' }}>
                            {analysis.futures_data.open_interest_change_1h >= 0 ? '+' : ''}{analysis.futures_data.open_interest_change_1h}%
                          </strong>
                        </div>
                        <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '13px' }}>
                          <span>Flujo de Ballenas:</span>
                          <span className={`badge ${analysis.futures_data.whale_activity === 'ACCUMULATION' ? 'badge-long' : analysis.futures_data.whale_activity === 'DISTRIBUTION' ? 'badge-short' : 'badge-neutral'}`} style={{ padding: '1px 6px', fontSize: '9px' }}>
                            {analysis.futures_data.whale_activity === 'ACCUMULATION' ? 'ACUMULACIÓN' : analysis.futures_data.whale_activity === 'DISTRIBUTION' ? 'DISTRIBUCIÓN' : analysis.futures_data.whale_activity === 'LIQUIDATION_SQUEEZE' ? 'SQUEEZE / VOLÁTIL' : 'NORMAL'}
                          </span>
                        </div>
                      </div>
                    )
                  )}
                </div>

                {/* BTC Correlation Macro Check */}
                {analysis.btc_correlation && (
                  <div style={{ padding: '16px', background: 'rgba(255, 255, 255, 0.01)', border: '1px solid var(--border-color)', borderRadius: '12px' }}>
                    <span style={{ fontSize: '11px', color: 'var(--text-muted)', display: 'flex', alignItems: 'center', gap: '6px', textTransform: 'uppercase', fontWeight: '700' }}>
                      <Bitcoin size={12} /> Marea Bitcoin
                    </span>
                    <div style={{ marginTop: '8px', display: 'flex', flexDirection: 'column', gap: '6px' }}>
                      <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '13px' }}>
                        <span>Régimen:</span>
                        <strong style={{
                          color: analysis.btc_correlation.regime === 'RISK_ON'
                            ? 'var(--color-long)'
                            : analysis.btc_correlation.regime === 'RISK_OFF'
                              ? 'var(--color-short)'
                              : 'var(--color-gold)',
                        }}>
                          {analysis.btc_correlation.regime === 'RISK_ON'
                            ? 'EMPUJE ALCISTA'
                            : analysis.btc_correlation.regime === 'RISK_OFF'
                              ? 'ARRASTRE BAJISTA'
                              : 'MIXTO'}
                        </strong>
                      </div>
                      <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '13px' }}>
                        <span>BTC 1h / 4h / 24h:</span>
                        <strong>
                          {[
                            analysis.btc_correlation.change_1h,
                            analysis.btc_correlation.change_4h,
                            analysis.btc_correlation.change_24h,
                          ].map((n) => (n == null ? '—' : `${n >= 0 ? '+' : ''}${n.toFixed(2)}%`)).join(' · ')}
                        </strong>
                      </div>
                      <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '13px' }}>
                        <span>Sigue a BTC:</span>
                        <strong>
                          {analysis.btc_correlation.corr == null
                            ? '—'
                            : `${analysis.btc_correlation.corr.toFixed(2)}${analysis.btc_correlation.coupled ? ' acoplada' : ' desacoplada'}`}
                        </strong>
                      </div>
                      <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '13px' }}>
                        <span>Alineación:</span>
                        <span className={`badge ${analysis.btc_correlation.aligned ? 'badge-long' : 'badge-short'}`} style={{ padding: '1px 6px', fontSize: '9px' }}>
                          {analysis.btc_correlation.aligned ? 'A FAVOR' : 'A CONTRACORRIENTE'}
                        </span>
                      </div>
                      <div style={{ fontSize: '10.5px', color: 'var(--text-muted)', marginTop: '4px', lineHeight: '1.3' }}>
                        {analysis.btc_correlation.verdict
                          || (analysis.btc_correlation.aligned
                            ? 'Si BTC sube, esta alt suele subir; si BTC baja, suele caer.'
                            : 'BTC va en contra de este lado. Las alts suelen copiar ese movimiento.')}
                      </div>
                    </div>
                  </div>
                )}

                {/* Bollinger Bands Analysis */}
                {analysis.technical_data.bollinger_bands && (
                  <div style={{ padding: '16px', background: 'rgba(255, 255, 255, 0.01)', border: '1px solid var(--border-color)', borderRadius: '12px', gridColumn: 'span 2' }}>
                    <span style={{ fontSize: '11px', color: 'var(--text-muted)', display: 'block', textTransform: 'uppercase', fontWeight: '700' }}>Bandas de Bollinger (20, 2)</span>
                    <div style={{ marginTop: '10px' }}>
                      {/* Visual price position slider */}
                      {(() => {
                        const bb = analysis.technical_data.bollinger_bands;
                        const lastPrice = analysis.market_data?.last_price || bb.middle;
                        const range = bb.upper - bb.lower;
                        const rawPct = range > 0 ? ((lastPrice - bb.lower) / range) * 100 : 50;
                        const pct = Math.max(0, Math.min(100, rawPct));
                        
                        return (
                          <div style={{ position: 'relative', height: '14px', background: 'rgba(255,255,255,0.03)', border: '1px solid var(--border-color)', borderRadius: '7px', marginBottom: '16px', marginTop: '20px' }}>
                            {/* Bands lines markers */}
                            <div style={{ position: 'absolute', left: 0, top: '-14px', fontSize: '9px', color: 'var(--text-muted)' }}>BB Inf: {bb.lower.toLocaleString()}</div>
                            <div style={{ position: 'absolute', right: 0, top: '-14px', fontSize: '9px', color: 'var(--text-muted)' }}>BB Sup: {bb.upper.toLocaleString()}</div>
                            <div style={{ position: 'absolute', left: '50%', transform: 'translateX(-50%)', top: '-14px', fontSize: '9px', color: 'var(--text-muted)' }}>M: {bb.middle.toLocaleString()}</div>
                            
                            {/* Center divider line */}
                            <div style={{ position: 'absolute', left: '50%', top: 0, bottom: 0, width: '1px', background: 'rgba(255,255,255,0.1)' }}></div>
                            
                            {/* Current Price Dot */}
                            <div 
                              style={{ 
                                position: 'absolute', 
                                left: `${pct}%`, 
                                top: '50%', 
                                transform: 'translate(-50%, -50%)', 
                                width: '10px', 
                                height: '10px', 
                                borderRadius: '50%', 
                                background: bb.position === 'UPPER_TOUCH' ? 'var(--color-short)' : 
                                            bb.position === 'LOWER_TOUCH' ? 'var(--color-long)' : 
                                            '#3b82f6',
                                border: '2px solid #fff',
                                boxShadow: '0 0 8px rgba(255,255,255,0.6)',
                                transition: 'left 0.5s ease-out'
                              }}
                            ></div>
                          </div>
                        );
                      })()}
                      
                      <div style={{ display: 'flex', flexDirection: 'column', gap: '6px', fontSize: '12px', marginTop: '12px' }}>
                        <div style={{ display: 'flex', justifyContent: 'space-between', borderBottom: '1px solid rgba(255, 255, 255, 0.02)', paddingBottom: '4px' }}>
                          <span>Ancho de Banda (BW):</span>
                          <strong>{(analysis.technical_data.bollinger_bands.bandwidth * 100).toFixed(2)}%</strong>
                        </div>
                        <div style={{ display: 'flex', justifyContent: 'space-between', borderBottom: '1px solid rgba(255, 255, 255, 0.02)', paddingBottom: '4px' }}>
                          <span>Percentil de Volatilidad:</span>
                          <strong>{analysis.technical_data.bollinger_bands.percentile}%</strong>
                        </div>
                        <div style={{ display: 'flex', justifyContent: 'space-between', borderBottom: '1px solid rgba(255, 255, 255, 0.02)', paddingBottom: '4px' }}>
                          <span>Compresión (Squeeze):</span>
                          <span className={`badge ${analysis.technical_data.bollinger_bands.is_squeeze ? 'badge-short' : 'badge-neutral'}`} style={{ 
                            padding: '1px 6px', 
                            fontSize: '9px',
                            ...(analysis.technical_data.bollinger_bands.is_squeeze ? {
                              background: 'rgba(139, 92, 246, 0.15)',
                              color: '#8b5cf6',
                              border: '1px solid rgba(139, 92, 246, 0.3)',
                              animation: 'pulse 1.5s infinite'
                            } : {})
                          }}>
                            {analysis.technical_data.bollinger_bands.is_squeeze ? 'SQUEEZE ACTIVO' : 'NO'}
                          </span>
                        </div>
                        <div style={{ color: 'var(--text-secondary)', fontSize: '11px', marginTop: '4px', lineHeight: '1.4', fontWeight: '500' }}>
                          {analysis.technical_data.bollinger_bands.signal_desc}
                        </div>
                      </div>
                    </div>
                  </div>
                )}
                
              </div>
            </div>
          )}

          {/* Bottom Card: Google News Stream List */}
          <div className="glass-card">
            <h3 className="chart-title" style={{ display: 'flex', alignItems: 'center', gap: '8px', marginBottom: '20px' }}>
              <Clock size={18} style={{ color: 'var(--color-gold)' }} />
              Noticias del Activo y Análisis de Sentimiento
            </h3>

            {analysis.news.length === 0 ? (
              <div style={{ textAlign: 'center', padding: '32px 0', color: 'var(--text-secondary)', fontStyle: 'italic' }}>
                No se encontraron noticias recientes en Google News relacionadas a {analysis.coin}.
              </div>
            ) : (
              <div className="news-stream">
                {analysis.news.map((item, idx) => {
                  let sentimentBadge = 'neutral';
                  let sentimentText = 'NEUTRAL';
                  if (item.sentiment === 'BULLISH') {
                    sentimentBadge = 'news-bullish';
                    sentimentText = 'ALCISTA';
                  } else if (item.sentiment === 'BEARISH') {
                    sentimentBadge = 'news-bearish';
                    sentimentText = 'BAJISTA';
                  }

                  return (
                    <div key={idx} className={`news-item-card ${sentimentBadge}`} style={{ borderRadius: '12px' }}>
                      <div style={{ flex: 1 }}>
                        <a 
                          href={item.link} 
                          target="_blank" 
                          rel="noopener noreferrer" 
                          className="news-title-link"
                        >
                          {item.title}
                        </a>
                        
                        <div className="news-meta">
                          <span className="news-source">{item.source}</span>
                          <span>•</span>
                          <span>{getRelativeTime(item.date)}</span>
                          {item.score !== 0 && (
                            <>
                              <span>•</span>
                              <span style={{ fontFamily: 'monospace', color: item.score > 0 ? 'var(--color-long)' : 'var(--color-short)' }}>
                                Score: {item.score > 0 ? '+' : ''}{item.score}
                              </span>
                            </>
                          )}
                        </div>
                      </div>

                      <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'flex-end', gap: '8px' }}>
                        <span className={`badge ${item.sentiment === 'BULLISH' ? 'badge-long' : item.sentiment === 'BEARISH' ? 'badge-short' : ''}`} style={{ padding: '3px 8px', fontSize: '9px' }}>
                          {sentimentText}
                        </span>
                        
                        <a 
                          href={item.link} 
                          target="_blank" 
                          rel="noopener noreferrer" 
                          className="btn btn-secondary" 
                          style={{ padding: '6px 10px', fontSize: '11px', gap: '4px' }}
                        >
                          Leer
                          <ExternalLink size={12} />
                        </a>
                      </div>
                    </div>
                  );
                })}
              </div>
            )}

          </div>

        </div>
      )}

      {/* Modal: Configurar Apertura de Posición */}
      {showOpenPositionModal && (
        <div style={{
          position: 'fixed',
          top: 0,
          left: 0,
          right: 0,
          bottom: 0,
          background: 'rgba(0, 0, 0, 0.75)',
          backdropFilter: 'blur(8px)',
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          zIndex: 1000,
          padding: '20px'
        }}>
          <div className="glass-card" style={{
            width: '100%',
            maxWidth: '500px',
            padding: '28px',
            border: '1px solid var(--border-color)',
            display: 'flex',
            flexDirection: 'column',
            gap: '20px',
            textAlign: 'left'
          }}>
            {saveSuccess ? (
              <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', justifyContent: 'center', gap: '12px', padding: '40px 0' }}>
                <div style={{ width: '48px', height: '48px', borderRadius: '50%', background: 'rgba(16, 185, 129, 0.1)', display: 'flex', alignItems: 'center', justifyContent: 'center', color: 'var(--color-long)' }}>
                  <CheckCircle2 size={28} />
                </div>
                <strong style={{ fontSize: '18px', color: 'var(--text-primary)' }}>¡Posición Abierta!</strong>
                <span style={{ fontSize: '13px', color: 'var(--text-secondary)', textAlign: 'center' }}>Registrada con éxito. Rastrea su PnL en tiempo real en el Dashboard.</span>
              </div>
            ) : (
              <>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', borderBottom: '1px solid var(--border-color)', paddingBottom: '12px' }}>
                  <h3 style={{ margin: 0, fontSize: '18px', fontWeight: '700', display: 'flex', alignItems: 'center', gap: '8px' }}>
                    <TrendingUp size={20} style={{ color: 'var(--color-info)' }} />
                    Configurar Apertura de Posición
                  </h3>
                  <button 
                    onClick={() => setShowOpenPositionModal(false)}
                    style={{ background: 'none', border: 'none', color: 'var(--text-muted)', cursor: 'pointer', fontSize: '20px' }}
                  >
                    &times;
                  </button>
                </div>

                <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '16px' }}>
                  <div>
                    <label style={{ fontSize: '11px', color: 'var(--text-muted)', textTransform: 'uppercase', display: 'block', marginBottom: '6px' }}>Activo</label>
                    <input 
                      type="text" 
                      value={positionForm.coin} 
                      disabled 
                      className="form-input" 
                      style={{ background: 'rgba(255, 255, 255, 0.02)', cursor: 'not-allowed' }}
                    />
                  </div>
                  <div>
                    <label style={{ fontSize: '11px', color: 'var(--text-muted)', textTransform: 'uppercase', display: 'block', marginBottom: '6px' }}>Sentido</label>
                    <select 
                      value={positionForm.direction} 
                      onChange={(e) => setPositionForm({ ...positionForm, direction: e.target.value as 'LONG' | 'SHORT' })}
                      className="form-input"
                    >
                      <option value="LONG">LONG (Comprar)</option>
                      <option value="SHORT">SHORT (Vender)</option>
                    </select>
                  </div>
                </div>

                <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '16px' }}>
                  <div>
                    <label style={{ fontSize: '11px', color: 'var(--text-muted)', textTransform: 'uppercase', display: 'block', marginBottom: '6px' }}>Precio de Entrada (USDT)</label>
                    <input 
                      type="number" 
                      value={positionForm.entryPrice} 
                      onChange={(e) => setPositionForm({ ...positionForm, entryPrice: Number(e.target.value) })}
                      className="form-input" 
                    />
                  </div>
                  <div>
                    <label style={{ fontSize: '11px', color: 'var(--text-muted)', textTransform: 'uppercase', display: 'block', marginBottom: '6px' }}>Apalancamiento</label>
                    <input 
                      type="number" 
                      min="1" 
                      max="125"
                      value={positionForm.leverage} 
                      onChange={(e) => setPositionForm({ ...positionForm, leverage: Number(e.target.value) })}
                      className="form-input" 
                    />
                  </div>
                </div>

                <div>
                  <label style={{ fontSize: '11px', color: 'var(--text-muted)', textTransform: 'uppercase', display: 'block', marginBottom: '6px' }}>Tamaño de la Posición (USDT)</label>
                    <input 
                      type="number" 
                      min="1" 
                      value={positionForm.size} 
                      onChange={(e) => setPositionForm({ ...positionForm, size: Number(e.target.value) })}
                      className="form-input" 
                    />
                    <span style={{ fontSize: '11px', color: 'var(--text-muted)', display: 'block', marginTop: '6px' }}>
                      Escala automática: 40% en TP1 (SL a BE) · 30% en TP2 (SL a TP1) · 30% runner a TP3.
                    </span>
                </div>

                <div style={{ borderTop: '1px solid var(--border-color)', paddingTop: '16px' }}>
                  <span style={{ fontSize: '11px', color: 'var(--text-muted)', textTransform: 'uppercase', display: 'block', marginBottom: '12px' }}>Objetivos y Límites Sugeridos</span>
                  <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '16px' }}>
                    <div>
                      <label style={{ fontSize: '11px', color: 'var(--text-muted)', display: 'block', marginBottom: '4px' }}>Target 1 (TP1)</label>
                      <input 
                        type="number" 
                        value={positionForm.tp1} 
                        onChange={(e) => setPositionForm({ ...positionForm, tp1: Number(e.target.value) })}
                        className="form-input" 
                      />
                    </div>
                    <div>
                      <label style={{ fontSize: '11px', color: 'var(--text-muted)', display: 'block', marginBottom: '4px' }}>Target 2 (TP2)</label>
                      <input 
                        type="number" 
                        value={positionForm.tp2} 
                        onChange={(e) => setPositionForm({ ...positionForm, tp2: Number(e.target.value) })}
                        className="form-input" 
                      />
                    </div>
                    <div>
                      <label style={{ fontSize: '11px', color: 'var(--text-muted)', display: 'block', marginBottom: '4px' }}>Target 3 (TP3)</label>
                      <input 
                        type="number" 
                        value={positionForm.tp3} 
                        onChange={(e) => setPositionForm({ ...positionForm, tp3: Number(e.target.value) })}
                        className="form-input" 
                      />
                    </div>
                    <div>
                      <label style={{ fontSize: '11px', color: 'var(--color-short)', display: 'block', marginBottom: '4px' }}>Stop Loss (SL)</label>
                      <input 
                        type="number" 
                        value={positionForm.sl} 
                        onChange={(e) => setPositionForm({ ...positionForm, sl: Number(e.target.value) })}
                        className="form-input" 
                        style={{ borderColor: 'rgba(244, 63, 94, 0.3)' }}
                      />
                    </div>
                  </div>
                </div>

                {hasActiveChallenge && (
                  <div style={{ display: 'flex', alignItems: 'center', gap: '8px', padding: '10px 12px', background: 'rgba(139, 92, 246, 0.05)', border: '1px solid rgba(139, 92, 246, 0.2)', borderRadius: '8px', marginTop: '4px' }}>
                    <input 
                      type="checkbox" 
                      id="associateChallenge" 
                      checked={associateWithChallenge}
                      onChange={(e) => setAssociateWithChallenge(e.target.checked)}
                      style={{ cursor: 'pointer' }}
                    />
                    <label htmlFor="associateChallenge" style={{ fontSize: '12px', color: 'var(--text-primary)', cursor: 'pointer', fontWeight: '500' }}>
                      Asociar este trade al Reto de Ganancias Activo
                    </label>
                  </div>
                )}

                <div style={{ display: 'flex', gap: '12px', marginTop: '8px' }}>
                  <button 
                    className="btn btn-secondary" 
                    onClick={() => setShowOpenPositionModal(false)}
                    style={{ flex: 1 }}
                  >
                    Cancelar
                  </button>
                  <button 
                    className="btn btn-primary" 
                    onClick={handleSavePosition}
                    style={{ flex: 2 }}
                  >
                    Confirmar Apertura
                  </button>
                </div>
              </>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
