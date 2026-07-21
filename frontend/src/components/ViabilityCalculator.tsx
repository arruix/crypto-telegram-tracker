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
  Loader2
} from 'lucide-react';
import { getSignalViability, runBacktestOptimization } from '../utils/api';
import type { CryptoSignal, ViabilityAnalysis } from '../utils/api';

interface ViabilityCalculatorProps {
  signals: CryptoSignal[];
  initialCoin?: string;
  initialDirection?: string;
  onClearInitial?: () => void;
}

export default function ViabilityCalculator({ 
  signals, 
  initialCoin, 
  initialDirection, 
  onClearInitial 
}: ViabilityCalculatorProps) {
  // Extract unique coins from history for the selection dropdown
  const uniqueCoins = Array.from(new Set(signals.map(s => s.coin))).filter(Boolean).sort();
  
  // Default popular coins as fallback/starters
  const popularCoins = ['BTC', 'ETH', 'SOL', 'BNB', 'XRP', 'ADA', 'AVAX', 'DOT', 'LINK', 'DOGE'];
  const selectCoins = Array.from(new Set([...popularCoins, ...uniqueCoins]));

  const [selectedCoin, setSelectedCoin] = useState('BTC');
  const [customCoin, setCustomCoin] = useState('');
  const [isCustom, setIsCustom] = useState(false);
  const [direction, setDirection] = useState<'LONG' | 'SHORT' | 'NEUTRAL'>('LONG');

  const [loading, setLoading] = useState(false);
  const [analysis, setAnalysis] = useState<ViabilityAnalysis | null>(null);
  const [error, setError] = useState<string | null>(null);

  // Weights configuration state
  const [showWeightsConfig, setShowWeightsConfig] = useState(false);
  const [optimizing, setOptimizing] = useState(false);
  const [optResult, setOptResult] = useState<any>(null);
  const [weights, setWeights] = useState({
    sentiment: 0.15,
    momentum: 0.15,
    technical: 0.20,
    volume: 0.15,
    futures: 0.15,
    history: 0.20
  });

  // Trigger analysis
  const handleAnalyze = async (
    coinSymbol: string, 
    tradeDir: 'LONG' | 'SHORT' | 'NEUTRAL',
    currentWeights = weights
  ) => {
    setLoading(true);
    setError(null);
    try {
      const result = await getSignalViability(
        coinSymbol, 
        tradeDir === 'NEUTRAL' ? undefined : tradeDir,
        currentWeights
      );
      setAnalysis(result);
    } catch (err: any) {
      console.error(err);
      setError(err.message || 'Error al conectar con el servidor de análisis.');
    } finally {
      setLoading(false);
    }
  };

  // Run weights backtesting optimization
  const handleOptimizeWeights = async () => {
    setOptimizing(true);
    setError(null);
    setOptResult(null);
    try {
      const res = await runBacktestOptimization();
      if (res.status === 'success') {
        setWeights(res.optimal_weights);
        setOptResult(res);
        // Re-analyze with new weights if coin is selected
        const coinQuery = isCustom ? customCoin.trim().toUpperCase() : selectedCoin;
        if (coinQuery) {
          handleAnalyze(coinQuery, direction, res.optimal_weights);
        }
      } else {
        setError(res.message);
      }
    } catch (err: any) {
      console.error(err);
      setError(err.message || 'Error al optimizar los pesos de análisis.');
    } finally {
      setOptimizing(false);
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
      handleAnalyze(cleanCoin, validDir, weights);

      // Clear the trigger flags in parent
      if (onClearInitial) {
        onClearInitial();
      }
    }
  }, [initialCoin, initialDirection]);

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    const coinQuery = isCustom ? customCoin.trim().toUpperCase() : selectedCoin;
    if (!coinQuery) {
      setError('Por favor, ingresa un símbolo de moneda válido.');
      return;
    }
    handleAnalyze(coinQuery, direction, weights);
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
          
          {optResult && (
            <span style={{ fontSize: '12.5px', color: 'var(--color-long)' }}>
              Pesos optimizados con <strong>{optResult.signals_evaluated}</strong> señales ({optResult.accuracy_percent}% de acierto histórico).
            </span>
          )}
        </div>

        {showWeightsConfig && (
          <div style={{ marginTop: '16px', padding: '16px', background: 'rgba(255, 255, 255, 0.01)', border: '1px solid var(--border-color)', borderRadius: '8px', display: 'flex', flexDirection: 'column', gap: '16px' }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '10px' }}>
              <div>
                <h4 style={{ margin: 0, fontSize: '14px', color: 'var(--text-primary)' }}>Ponderación de Factores (Suman {Math.round(Object.values(weights).reduce((a, b) => a + b, 0) * 100)}%)</h4>
                <p style={{ margin: '4px 0 0 0', fontSize: '12px', color: 'var(--text-secondary)' }}>Ajusta la importancia de cada factor o ejecute la optimización automática.</p>
              </div>
              <button
                type="button"
                className="btn btn-primary"
                onClick={handleOptimizeWeights}
                disabled={optimizing}
                style={{ fontSize: '12px', padding: '6px 12px', height: 'auto', background: 'var(--color-gold)', borderColor: 'var(--color-gold)' }}
              >
                {optimizing ? (
                  <>
                    <Loader2 className="spinner" size={12} style={{ animation: 'spin 1s linear infinite', marginRight: '6px' }} />
                    Backtesting...
                  </>
                ) : (
                  <>
                    <Sparkles size={12} style={{ marginRight: '6px' }} />
                    Optimizar con Backtesting
                  </>
                )}
              </button>
            </div>
            
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(180px, 1fr))', gap: '16px' }}>
              {Object.entries(weights).map(([key, value]) => {
                const labelMap: Record<string, string> = {
                  sentiment: 'Noticias / IA (Sentimiento)',
                  momentum: 'Tendencia 24h (Binance)',
                  technical: 'Análisis Técnico (RSI/EMA)',
                  volume: 'Volumen (Spikes)',
                  futures: 'Futuros (Funding/Ratio)',
                  history: 'Historial del Canal'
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
                <h3 className="chart-title" style={{ display: 'flex', alignItems: 'center', gap: '8px', marginBottom: '24px' }}>
                  <Activity size={18} style={{ color: 'var(--color-info)' }} />
                  Índice de Viabilidad del Activo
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
                      <div className="breakdown-row">
                        <div className="breakdown-info">
                          <span>Mercado de Futuros</span>
                          <strong>{analysis.breakdown.futures}%</strong>
                        </div>
                        <div className="breakdown-bar-bg">
                          <div 
                            className="breakdown-bar-fill" 
                            style={{ 
                              width: `${analysis.breakdown.futures}%`, 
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
                <p style={{ fontSize: '14.5px', color: 'var(--text-primary)', lineHeight: '1.6', marginTop: '10px', background: 'rgba(255,255,255,0.01)', padding: '12px 16px', borderRadius: '8px', border: '1px solid var(--border-color)' }}>
                  {analysis.verdict}
                </p>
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
            <h3 className="chart-title" style={{ display: 'flex', alignItems: 'center', gap: '8px', marginBottom: '20px' }}>
              <Coins size={18} style={{ color: 'var(--color-info)' }} />
              Gráfico de Velas en Tiempo Real — {analysis.coin}/USDT (Binance)
            </h3>
            <div style={{ width: '100%', height: '380px', borderRadius: '12px', overflow: 'hidden', border: '1px solid var(--border-color)', background: '#131722' }}>
              <iframe
                title="tradingview-live-candlestick-chart"
                src={`https://s.tradingview.com/widgetembed/?frameElementId=tradingview_chart&symbol=BINANCE%3A${(() => {
                  const clean = analysis.coin.replace(/[^a-zA-Z0-9]/g, '').toUpperCase();
                  return clean.endsWith('USDT') ? clean : `${clean}USDT`;
                })()}&interval=60&hidesidetoolbar=1&symboledit=0&saveimage=0&toolbarbg=131722&theme=dark&style=1`}
                style={{ width: '100%', height: '100%', border: 'none' }}
              />
            </div>
            <div style={{ fontSize: '12px', color: 'var(--text-muted)', marginTop: '8px', display: 'flex', alignItems: 'center', gap: '6px' }}>
              <Info size={14} style={{ color: 'var(--color-info)' }} />
              <span>Gráfico interactivo que consulta datos de Binance en tiempo real. Puedes arrastrar, hacer zoom y usar herramientas de análisis técnico.</span>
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
                    Niveles calculados por el motor predictivo en base a la volatilidad del mercado en Binance.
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
                      <span style={{ fontSize: '10px', fontWeight: '700', textTransform: 'uppercase', color: 'var(--color-long)' }}>TP1 (Rápido)</span>
                      <ArrowUpRight size={12} style={{ color: 'var(--color-long)' }} />
                    </div>
                    <strong style={{ fontSize: '16px', fontFamily: 'Space Grotesk', color: 'var(--text-primary)' }}>
                      {analysis.prediction.tp1}
                    </strong>
                    <span style={{ fontSize: '11px', color: 'var(--color-long)', fontWeight: '600' }}>
                      {analysis.prediction.direction === 'LONG' ? '+' : '-'}{(1.5 * analysis.prediction.volatility_multiplier).toFixed(1)}% ROI
                    </span>
                  </div>

                  {/* TP2 */}
                  <div style={{ padding: '12px', background: 'rgba(16, 185, 129, 0.04)', border: '1px solid rgba(16, 185, 129, 0.15)', borderRadius: '12px', display: 'flex', flexDirection: 'column', gap: '4px' }}>
                    <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
                      <span style={{ fontSize: '10px', fontWeight: '700', textTransform: 'uppercase', color: 'var(--color-long)' }}>TP2 (Medio)</span>
                      <ArrowUpRight size={12} style={{ color: 'var(--color-long)' }} />
                    </div>
                    <strong style={{ fontSize: '16px', fontFamily: 'Space Grotesk', color: 'var(--text-primary)' }}>
                      {analysis.prediction.tp2}
                    </strong>
                    <span style={{ fontSize: '11px', color: 'var(--color-long)', fontWeight: '600' }}>
                      {analysis.prediction.direction === 'LONG' ? '+' : '-'}{(3.5 * analysis.prediction.volatility_multiplier).toFixed(1)}% ROI
                    </span>
                  </div>

                  {/* TP3 */}
                  <div style={{ padding: '12px', background: 'rgba(16, 185, 129, 0.06)', border: '1px solid rgba(16, 185, 129, 0.2)', borderRadius: '12px', display: 'flex', flexDirection: 'column', gap: '4px' }}>
                    <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
                      <span style={{ fontSize: '10px', fontWeight: '700', textTransform: 'uppercase', color: 'var(--color-long)' }}>TP3 (Extendido)</span>
                      <ArrowUpRight size={12} style={{ color: 'var(--color-long)' }} />
                    </div>
                    <strong style={{ fontSize: '16px', fontFamily: 'Space Grotesk', color: 'var(--text-primary)' }}>
                      {analysis.prediction.tp3}
                    </strong>
                    <span style={{ fontSize: '11px', color: 'var(--color-long)', fontWeight: '600' }}>
                      {analysis.prediction.direction === 'LONG' ? '+' : '-'}{(6.0 * analysis.prediction.volatility_multiplier).toFixed(1)}% ROI
                    </span>
                  </div>

                </div>

                {/* Stop Loss (SL) */}
                <div style={{ padding: '16px', background: 'rgba(244, 63, 94, 0.02)', border: '1px solid rgba(244, 63, 94, 0.1)', borderRadius: '12px', display: 'flex', flexDirection: 'column', gap: '6px' }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: '8px', color: 'var(--color-short)', fontSize: '12px', fontWeight: '700', textTransform: 'uppercase', letterSpacing: '0.5px' }}>
                    <ShieldAlert size={14} />
                    Stop Loss (Límite)
                  </div>
                  <strong style={{ fontSize: '20px', fontFamily: 'Space Grotesk', color: 'var(--text-primary)' }}>
                    {analysis.prediction.sl}
                  </strong>
                  <span style={{ fontSize: '12px', color: 'var(--color-short)', fontWeight: '600' }}>
                    {analysis.prediction.direction === 'LONG' ? '-' : '+'}{(3.0 * analysis.prediction.volatility_multiplier).toFixed(1)}% ROI
                  </span>
                </div>

              </div>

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
                  color: 'var(--text-primary)'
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
                  </div>
                </div>

                {/* Futures details & Whale open interest */}
                {analysis.futures_data && (
                  <div style={{ padding: '16px', background: 'rgba(255, 255, 255, 0.01)', border: '1px solid var(--border-color)', borderRadius: '12px' }}>
                    <span style={{ fontSize: '11px', color: 'var(--text-muted)', display: 'block', textTransform: 'uppercase', fontWeight: '700' }}>Métricas de Futuros & Open Interest</span>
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
                  </div>
                )}

                {/* BTC Correlation Macro Check */}
                {analysis.btc_correlation && (
                  <div style={{ padding: '16px', background: 'rgba(255, 255, 255, 0.01)', border: '1px solid var(--border-color)', borderRadius: '12px' }}>
                    <span style={{ fontSize: '11px', color: 'var(--text-muted)', display: 'block', textTransform: 'uppercase', fontWeight: '700' }}>Filtro Macro (Bitcoin)</span>
                    <div style={{ marginTop: '8px', display: 'flex', flexDirection: 'column', gap: '6px' }}>
                      <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '13px' }}>
                        <span>Tendencia BTC:</span>
                        <strong style={{ color: analysis.btc_correlation.btc_trend === 'BULLISH' ? 'var(--color-long)' : 'var(--color-short)' }}>
                          {analysis.btc_correlation.btc_trend === 'BULLISH' ? 'ALCISTA' : 'BAJISTA'}
                        </strong>
                      </div>
                      <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '13px' }}>
                        <span>Alineación Macro:</span>
                        <span className={`badge ${analysis.btc_correlation.aligned ? 'badge-long' : 'badge-short'}`} style={{ padding: '1px 6px', fontSize: '9px' }}>
                          {analysis.btc_correlation.aligned ? 'ALINEADO' : 'PENALIZADO'}
                        </span>
                      </div>
                      <div style={{ fontSize: '10.5px', color: 'var(--text-muted)', marginTop: '4px', lineHeight: '1.3' }}>
                        {analysis.btc_correlation.aligned 
                          ? 'La tendencia general de BTC respalda esta operación.'
                          : 'Riesgo alto: La tendencia de BTC va en contra de la dirección sugerida.'}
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
    </div>
  );
}
