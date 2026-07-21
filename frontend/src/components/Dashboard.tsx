import { useState, useEffect } from 'react';
import type { CryptoSignal, ScannedOpportunity, SignalUpdate } from '../utils/api';
import { getMarketScan, getUpdates } from '../utils/api';
import { TrendingUp, Award, Activity, AlertCircle, Percent, Zap, RefreshCw, Loader2, ArrowUpRight, ArrowDownRight, Trophy } from 'lucide-react';

interface MiniCandlestickChartProps {
  coin: string;
}

function MiniCandlestickChart({ coin }: MiniCandlestickChartProps) {
  const [klines, setKlines] = useState<any[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(false);

  useEffect(() => {
    let active = true;
    const cleanCoin = coin.replace(/[^a-zA-Z0-9]/g, '').toUpperCase();
    const symbol = cleanCoin.endsWith('USDT') ? cleanCoin : `${cleanCoin}USDT`;
    
    fetch(`https://api.binance.com/api/v3/klines?symbol=${symbol}&interval=1h&limit=15`)
      .then(res => {
        if (!res.ok) throw new Error('API error');
        return res.json();
      })
      .then(data => {
        if (active) {
          setKlines(data);
          setLoading(false);
        }
      })
      .catch(() => {
        if (active) {
          setError(true);
          setLoading(false);
        }
      });
      
    return () => {
      active = false;
    };
  }, [coin]);

  if (loading) {
    return (
      <div style={{ height: '70px', display: 'flex', alignItems: 'center', justifyContent: 'center', background: 'rgba(255, 255, 255, 0.01)', borderRadius: '8px', border: '1px solid rgba(255, 255, 255, 0.05)', marginTop: '12px' }}>
        <span style={{ fontSize: '11px', color: 'var(--text-muted)' }}>Cargando vela...</span>
      </div>
    );
  }

  if (error || klines.length === 0) {
    return (
      <div style={{ height: '70px', display: 'flex', alignItems: 'center', justifyContent: 'center', background: 'rgba(255, 255, 255, 0.01)', borderRadius: '8px', border: '1px solid rgba(255, 255, 255, 0.05)', marginTop: '12px' }}>
        <span style={{ fontSize: '11px', color: 'var(--text-muted)' }}>Sin vela de Binance</span>
      </div>
    );
  }

  const parsed = klines.map(k => ({
    open: parseFloat(k[1]),
    high: parseFloat(k[2]),
    low: parseFloat(k[3]),
    close: parseFloat(k[4]),
  }));

  const highs = parsed.map(p => p.high);
  const lows = parsed.map(p => p.low);
  const maxVal = Math.max(...highs);
  const minVal = Math.min(...lows);
  const range = maxVal - minVal || 1;

  const chartHeight = 50;
  const chartWidth = 240;
  const padding = 4;
  const candleWidth = Math.floor((chartWidth - padding * 2) / parsed.length) - 3;
  const step = (chartWidth - padding * 2) / parsed.length;

  const getY = (val: number) => {
    const percentage = (val - minVal) / range;
    return chartHeight - padding - percentage * (chartHeight - padding * 2);
  };

  return (
    <div style={{ marginTop: '12px', background: 'rgba(0, 0, 0, 0.15)', padding: '6px 8px', borderRadius: '8px', border: '1px solid var(--border-color)' }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '9px', color: 'var(--text-secondary)', marginBottom: '4px', fontFamily: 'Space Grotesk' }}>
        <span>Min: {minVal.toLocaleString(undefined, { maximumFractionDigits: 4 })}</span>
        <span>Último: <strong style={{ color: 'var(--text-primary)' }}>{parsed[parsed.length - 1].close.toLocaleString(undefined, { maximumFractionDigits: 4 })}</strong></span>
        <span>Max: {maxVal.toLocaleString(undefined, { maximumFractionDigits: 4 })}</span>
      </div>
      <svg width="100%" height={chartHeight} style={{ overflow: 'visible' }} viewBox={`0 0 ${chartWidth} ${chartHeight}`}>
        <line x1="0" y1={getY(minVal)} x2={chartWidth} y2={getY(minVal)} stroke="rgba(255,255,255,0.03)" strokeDasharray="2,2" />
        <line x1="0" y1={getY((minVal + maxVal) / 2)} x2={chartWidth} y2={getY((minVal + maxVal) / 2)} stroke="rgba(255,255,255,0.03)" strokeDasharray="2,2" />
        <line x1="0" y1={getY(maxVal)} x2={chartWidth} y2={getY(maxVal)} stroke="rgba(255,255,255,0.03)" strokeDasharray="2,2" />
        
        {parsed.map((candle, idx) => {
          const x = padding + idx * step;
          const openY = getY(candle.open);
          const closeY = getY(candle.close);
          const highY = getY(candle.high);
          const lowY = getY(candle.low);
          
          const isGreen = candle.close >= candle.open;
          const color = isGreen ? 'var(--color-long)' : 'var(--color-short)';
          const top = Math.min(openY, closeY);
          const height = Math.max(1, Math.abs(openY - closeY));
          
          return (
            <g key={idx}>
              <line x1={x + candleWidth / 2} y1={highY} x2={x + candleWidth / 2} y2={lowY} stroke={color} strokeWidth="1" />
              <rect x={x} y={top} width={candleWidth} height={height} fill={color} opacity={isGreen ? 0.8 : 0.9} rx="0.5" />
            </g>
          );
        })}
      </svg>
    </div>
  );
}

interface DashboardProps {
  signals: CryptoSignal[];
  onAnalyzeViability: (coin: string, direction: string) => void;
}

export default function Dashboard({ signals, onAnalyzeViability }: DashboardProps) {
  const [opportunities, setOpportunities] = useState<ScannedOpportunity[]>([]);
  const [scanning, setScanning] = useState(false);
  const [scanError, setScanError] = useState<string | null>(null);

  const [targetHits, setTargetHits] = useState<SignalUpdate[]>([]);
  const [loadingHits, setLoadingHits] = useState(false);

  const handleScan = () => {
    setScanning(true);
    setScanError(null);
    getMarketScan()
      .then((data) => {
        setOpportunities(data);
      })
      .catch((err) => {
        console.error(err);
        setScanError('Error al escanear oportunidades del mercado.');
      })
      .finally(() => {
        setScanning(false);
      });
  };

  const fetchTargetHits = () => {
    setLoadingHits(true);
    getUpdates()
      .then((data) => {
        const hits = data.filter((u) => u.targetHit !== null && u.targetHit !== undefined && u.targetHit > 0);
        setTargetHits(hits.slice(0, 5));
      })
      .catch((err) => {
        console.error('Error fetching target hits:', err);
      })
      .finally(() => {
        setLoadingHits(false);
      });
  };

  useEffect(() => {
    handleScan();
    const scanInterval = setInterval(handleScan, 300000);
    
    fetchTargetHits();
    const hitsInterval = setInterval(fetchTargetHits, 30000);

    return () => {
      clearInterval(scanInterval);
      clearInterval(hitsInterval);
    };
  }, [signals]);

  const getRelativeTime = (isoString: string) => {
    try {
      const date = new Date(isoString);
      const now = new Date();
      const diffMs = now.getTime() - date.getTime();
      const diffMins = Math.floor(diffMs / 60000);
      const diffHours = Math.floor(diffMins / 60);
      const diffDays = Math.floor(diffHours / 24);

      if (diffMins < 1) return 'Hace instantes';
      if (diffMins < 60) return `Hace ${diffMins} min`;
      if (diffHours < 24) return `Hace ${diffHours} h`;
      return `Hace ${diffDays} d`;
    } catch {
      return '';
    }
  };
  // Pre-calculate stats directly from props for real-time reactivity
  const total = signals.length;
  const active = signals.filter((s) => s.status === 'ACTIVE').length;
  const closed = signals.filter((s) => s.status !== 'ACTIVE' && s.status !== 'CANCELLED');
  const winning = closed.filter((s) => s.status === 'CLOSED_PROFIT').length;
  const losing = closed.filter((s) => s.status === 'CLOSED_LOSS').length;
  const winRate = closed.length > 0 ? Math.round((winning / closed.length) * 100) : 0;

  const winners100 = signals.filter((s) => s.reached100Percent || s.maxProfitPercent >= 100).length;

  const winningSignals = closed.filter((s) => s.status === 'CLOSED_PROFIT');
  const avgProfit =
    winningSignals.length > 0
      ? Math.round(winningSignals.reduce((acc, curr) => acc + curr.maxProfitPercent, 0) / winningSignals.length)
      : 0;

  const maxProfit = signals.reduce((max, curr) => (curr.maxProfitPercent > max ? curr.maxProfitPercent : max), 0);

  const stats = {
    total,
    active,
    winning,
    losing,
    winRate,
    winners100,
    avgProfit,
    maxProfit,
  };

  // Pre-calculate running cumulative equity for the performance curve
  const getEquityPoints = () => {
    const closed = [...signals]
      .filter((s) => s.status !== 'ACTIVE' && s.status !== 'CANCELLED')
      .reverse(); // Chronological order

    if (closed.length === 0) return [];

    let currentSum = 0;
    const points = closed.map((s, idx) => {
      // closed profit adds profit, closed loss subtracts (we treat SL hit as roughly -100% ROI if leverage is applied, or we check its SL percent)
      const value = s.status === 'CLOSED_PROFIT' ? s.maxProfitPercent : -100;
      currentSum += value;
      return {
        label: new Date(s.date).toLocaleDateString(undefined, { month: 'short', day: 'numeric' }),
        value: currentSum,
        index: idx,
      };
    });

    return points;
  };

  const equityPoints = getEquityPoints();

  // Generate SVG Path for Performance Curve
  const generateSvgPath = (points: { value: number; index: number }[], width: number, height: number) => {
    if (points.length < 2) return { linePath: '', areaPath: '', getX: () => 0, getY: () => 0 };

    const padding = 20;
    const chartWidth = width - padding * 2;
    const chartHeight = height - padding * 2;

    const values = points.map((p) => p.value);
    const minVal = Math.min(...values, 0);
    const maxVal = Math.max(...values, 100);
    const valRange = maxVal - minVal;

    const getX = (idx: number) => padding + (idx / (points.length - 1)) * chartWidth;
    const getY = (val: number) => {
      const percentage = (val - minVal) / valRange;
      return height - padding - percentage * chartHeight;
    };

    let linePath = `M ${getX(0)} ${getY(points[0].value)}`;
    for (let i = 1; i < points.length; i++) {
      // Smooth cubic bezier calculation
      const x1 = getX(i - 1);
      const y1 = getY(points[i - 1].value);
      const x2 = getX(i);
      const y2 = getY(points[i].value);
      const cpX1 = x1 + (x2 - x1) / 2;
      const cpY1 = y1;
      const cpX2 = x1 + (x2 - x1) / 2;
      const cpY2 = y2;
      linePath += ` C ${cpX1} ${cpY1}, ${cpX2} ${cpY2}, ${x2} ${y2}`;
    }

    const areaPath =
      `${linePath} L ${getX(points.length - 1)} ${height - padding} L ${getX(0)} ${height - padding} Z`;

    return { linePath, areaPath, getX, getY };
  };

  const chartWidth = 700;
  const chartHeight = 240;
  const { linePath, areaPath, getY } = generateSvgPath(equityPoints, chartWidth, chartHeight);

  // Donut chart parameters
  const radius = 60;
  const strokeWidth = 14;
  const circumference = 2 * Math.PI * radius;
  const winStrokeDashoffset = circumference - (stats.winRate / 100) * circumference;

  const recentSignals = signals.slice(0, 3);

  return (
    <div>
      <h1 className="page-title">Panel de Control</h1>
      <p className="page-subtitle">Estadísticas e historial de rentabilidad acumulada de predicciones de criptomonedas.</p>
      {/* Recent Signals & Success Probability Row (Split layout with TP feed on desktop) */}
      <div className="dashboard-top-grid">
        {/* Left Column: Recent Signals */}
        <div style={{ textAlign: 'left', display: 'flex', flexDirection: 'column', gap: '16px' }}>
          <h3 className="chart-title" style={{ display: 'flex', alignItems: 'center', gap: '8px', margin: 0 }}>
            <span style={{ width: '8px', height: '8px', borderRadius: '50%', background: 'var(--color-long)', display: 'inline-block', animation: 'pulse 2s infinite' }}></span>
            Últimas Señales de Telegram & Progreso
          </h3>
          
          {recentSignals.length === 0 ? (
            <div className="glass-card" style={{ padding: '24px', textAlign: 'center', color: 'var(--text-secondary)', height: '100%', display: 'flex', flexDirection: 'column', justifyContent: 'center', alignItems: 'center' }}>
              <Activity size={24} style={{ opacity: 0.6, color: 'var(--text-muted)', marginBottom: '8px' }} />
              <div style={{ fontSize: '14px', fontWeight: '500' }}>Monitoreando canal... Esperando nuevas señales activas</div>
            </div>
          ) : (
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(240px, 1fr))', gap: '20px' }}>
              {recentSignals.map((s) => {
                const isActive = s.status === 'ACTIVE';
                const isProfit = s.status === 'CLOSED_PROFIT';
                const isLoss = s.status === 'CLOSED_LOSS';

                // Determine color based on state
                let statusColor = 'var(--color-info)';
                if (isProfit) {
                  statusColor = 'var(--color-long)';
                } else if (isLoss) {
                  statusColor = 'var(--color-short)';
                }

                // Duration text mapping
                const durationLabel = isActive ? 'Abierto' : 'Tardó';
                const durationValue = s.durationStr || (isActive ? 'Hace instantes' : 'Desconocido');

                // Gauge parameters
                const cardRadius = 20;
                const cardStroke = 4;
                const cardCircum = 2 * Math.PI * cardRadius;
                
                let gaugePercent = 0;
                let gaugeText = '';
                let gaugeSubtext = '';
                let gaugeColor = statusColor;

                if (isActive) {
                  gaugePercent = s.successProbability || 65.0;
                  gaugeText = `${gaugePercent}%`;
                  gaugeSubtext = 'Éxito';
                  gaugeColor = gaugePercent >= 75 ? 'var(--color-long)' : gaugePercent >= 60 ? 'var(--color-info)' : 'var(--color-short)';
                } else if (isProfit) {
                  gaugePercent = 100;
                  gaugeText = `+${s.maxProfitPercent}%`;
                  gaugeSubtext = 'ROI';
                } else if (isLoss) {
                  gaugePercent = 100;
                  gaugeText = '-100%';
                  gaugeSubtext = 'ROI';
                } else {
                  gaugePercent = 0;
                  gaugeText = 'Canc.';
                  gaugeSubtext = '';
                }

                const cardOffset = cardCircum - (Math.min(100, Math.max(0, gaugePercent)) / 100) * cardCircum;

                // Target progress calculations
                const totalTargets = s.targets.length;
                const targetsHit = s.maxTargetHit;
                const progressPercent = totalTargets > 0 ? Math.round((targetsHit / totalTargets) * 100) : 0;
                
                let progressBarColor = 'var(--color-info)';
                if (isProfit) progressBarColor = 'var(--color-long)';
                else if (isLoss) progressBarColor = 'var(--color-short)';

                return (
                  <div 
                    key={s.id} 
                    className="glass-card" 
                    style={{ 
                      display: 'flex', 
                      flexDirection: 'column', 
                      justifyContent: 'space-between', 
                      borderLeft: `4px solid ${isActive ? 'var(--color-info)' : isProfit ? 'var(--color-long)' : 'var(--color-short)'}`, 
                      padding: '16px 20px',
                      minHeight: '185px'
                    }}
                  >
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                      <div>
                        <div style={{ display: 'flex', alignItems: 'center', gap: '8px', marginBottom: '4px' }}>
                          <strong style={{ fontSize: '16px', fontFamily: 'Space Grotesk' }}>{s.coin}</strong>
                          <span className={`badge ${s.direction === 'LONG' ? 'badge-long' : 'badge-short'}`} style={{ padding: '2px 6px', fontSize: '9px' }}>
                            {s.direction}
                          </span>
                        </div>
                        <div style={{ fontSize: '13px', color: 'var(--text-secondary)' }}>
                          Entrada: <strong style={{ fontFamily: 'Space Grotesk', color: 'var(--text-primary)' }}>{s.entryPrice}</strong>
                        </div>
                        <div style={{ fontSize: '12px', color: 'var(--text-muted)', marginTop: '2px', display: 'flex', gap: '8px' }}>
                          <span>Leverage: <strong style={{ color: 'var(--text-secondary)' }}>{s.leverage}</strong></span>
                          <span>•</span>
                          <span>{durationLabel}: <strong style={{ color: 'var(--text-secondary)' }}>{durationValue}</strong></span>
                        </div>
                        <div style={{ fontSize: '12px', color: 'var(--text-muted)', marginTop: '2px' }}>
                          Último Target: <strong style={{ color: s.latestTargetName === 'Stop Loss' ? 'var(--color-short)' : s.latestTargetName !== 'Ninguno' ? 'var(--color-long)' : 'var(--text-muted)' }}>{s.latestTargetName}</strong>
                        </div>
                      </div>

                      <div style={{ position: 'relative', width: '52px', height: '52px', flexShrink: 0 }}>
                        <svg width="52" height="52" viewBox="0 0 52 52">
                          <circle
                            cx="26"
                            cy="26"
                            r={cardRadius}
                            fill="transparent"
                            stroke="rgba(255,255,255,0.03)"
                            strokeWidth={cardStroke}
                          />
                          <circle
                            cx="26"
                            cy="26"
                            r={cardRadius}
                            fill="transparent"
                            stroke={gaugeColor}
                            strokeWidth={cardStroke}
                            strokeDasharray={cardCircum}
                            strokeDashoffset={cardOffset}
                            strokeLinecap="round"
                            transform="rotate(-90 26 26)"
                            style={{ transition: 'stroke-dashoffset 0.8s ease' }}
                          />
                        </svg>
                        <div style={{ position: 'absolute', top: 0, left: 0, right: 0, bottom: 0, display: 'flex', flexDirection: 'column', alignItems: 'center', justifyContent: 'center', lineHeight: '1.1' }}>
                          <span style={{ fontSize: gaugeText.length > 5 ? '8px' : '9px', fontWeight: '800', fontFamily: 'Space Grotesk', color: 'var(--text-primary)' }}>{gaugeText}</span>
                          <span style={{ fontSize: '6.5px', color: 'var(--text-muted)', textTransform: 'uppercase', fontWeight: 'bold', marginTop: '1px' }}>{gaugeSubtext}</span>
                        </div>
                      </div>
                    </div>

                    {/* Target fulfillment bar */}
                    <div style={{ marginTop: '12px', borderTop: '1px solid var(--border-color)', paddingTop: '10px' }}>
                      <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '11px', color: 'var(--text-secondary)', marginBottom: '4px' }}>
                        <span>Progreso de Targets</span>
                        <strong style={{ color: 'var(--text-primary)' }}>{targetsHit} / {totalTargets} ({progressPercent}%)</strong>
                      </div>
                      <div style={{ width: '100%', height: '4px', background: 'rgba(255,255,255,0.05)', borderRadius: '2px', overflow: 'hidden' }}>
                        <div style={{ width: `${progressPercent}%`, height: '100%', background: progressBarColor, borderRadius: '2px', transition: 'width 0.4s ease' }}></div>
                      </div>
                    </div>

                    {/* Candlestick chart preview */}
                    <MiniCandlestickChart coin={s.coin} />
                  </div>
                );
              })}
            </div>
          )}
        </div>

        {/* Right Column: Live Target Hits Timeline */}
        <div className="glass-card" style={{ textAlign: 'left', display: 'flex', flexDirection: 'column', gap: '16px' }}>
          <h3 className="chart-title" style={{ display: 'flex', alignItems: 'center', gap: '8px', margin: 0 }}>
            <Trophy size={18} style={{ color: 'var(--color-gold)' }} />
            Objetivos Alcanzados (TP Hits)
          </h3>
          
          {loadingHits && targetHits.length === 0 ? (
            <div style={{ display: 'flex', flexDirection: 'column', gap: '12px', padding: '10px 0', height: '100%', justifyContent: 'center' }}>
              <div className="shimmer skeleton-line"></div>
              <div className="shimmer skeleton-line"></div>
              <div className="shimmer skeleton-line short"></div>
            </div>
          ) : targetHits.length === 0 ? (
            <div style={{ textAlign: 'center', padding: '40px 20px', color: 'var(--text-secondary)', fontStyle: 'italic', height: '100%', display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
              Esperando tomas de ganancias...
            </div>
          ) : (
            <div style={{ display: 'flex', flexDirection: 'column', gap: '16px', position: 'relative', paddingLeft: '16px', borderLeft: '2px solid rgba(255, 255, 255, 0.05)', height: '100%', justifyContent: 'flex-start' }}>
              {targetHits.map((hit) => (
                <div key={hit.id} style={{ position: 'relative', display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '12px' }}>
                  {/* Timeline dot */}
                  <div 
                    style={{ 
                      position: 'absolute', 
                      left: '-24px', 
                      top: '4px', 
                      width: '14px', 
                      height: '14px', 
                      borderRadius: '50%', 
                      background: 'rgba(16, 185, 129, 0.2)',
                      border: '3px solid var(--background-dark)', 
                      display: 'flex',
                      alignItems: 'center',
                      justifyContent: 'center'
                    }}
                  >
                    <div style={{ width: '6px', height: '6px', borderRadius: '50%', background: '#10b981' }}></div>
                  </div>

                  <div style={{ display: 'flex', flexDirection: 'column', gap: '2px' }}>
                    <div style={{ fontSize: '13px', fontWeight: '600' }}>
                      <span style={{ fontFamily: 'Space Grotesk', color: 'var(--text-primary)' }}>{hit.coin}</span>
                      <span style={{ color: 'var(--text-secondary)', fontWeight: '400' }}> alcanzó </span>
                      <span style={{ color: 'var(--color-long)', fontWeight: '700' }}>Target #{hit.targetHit}</span>
                    </div>
                    <span style={{ fontSize: '11px', color: 'var(--text-muted)' }}>
                      {getRelativeTime(hit.date)}
                    </span>
                  </div>

                  <span 
                    className="badge badge-long" 
                    style={{ 
                      padding: '4px 8px', 
                      fontSize: '11px', 
                      fontWeight: '700',
                      fontFamily: 'Space Grotesk',
                      flexShrink: 0
                    }}
                  >
                    +{hit.profitPercent}% ROI
                  </span>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>

      {/* Metrics Row */}
      <div className="metrics-grid">
        <div className="glass-card metric-card long-border">
          <div className="metric-header">
            <span className="metric-title">Win Rate (Aciertos)</span>
            <div className="metric-icon-box">
              <Percent size={18} />
            </div>
          </div>
          <div className="metric-value">{stats.winRate}%</div>
          <div className="metric-footer">
            <span>{stats.winning} Ganadas / {stats.losing} Perdidas</span>
          </div>
        </div>

        <div className="glass-card metric-card gold-border">
          <div className="metric-header">
            <span className="metric-title">Predicciones 100%+</span>
            <div className="metric-icon-box">
              <Award size={18} />
            </div>
          </div>
          <div className="metric-value">{stats.winners100}</div>
          <div className="metric-footer">
            <span>Señales con ROI ≥ 100%</span>
          </div>
        </div>

        <div className="glass-card metric-card short-border">
          <div className="metric-header">
            <span className="metric-title">Trades Fallidos</span>
            <div className="metric-icon-box">
              <AlertCircle size={18} style={{ color: 'var(--color-short)' }} />
            </div>
          </div>
          <div className="metric-value" style={{ color: 'var(--color-short)' }}>{stats.losing}</div>
          <div className="metric-footer">
            <span>Señales que tocaron Stop Loss</span>
          </div>
        </div>

        <div className="glass-card metric-card">
          <div className="metric-header">
            <span className="metric-title">Promedio ROI (Ganadoras)</span>
            <div className="metric-icon-box">
              <TrendingUp size={18} style={{ color: '#10b981' }} />
            </div>
          </div>
          <div className="metric-value" style={{ color: '#10b981' }}>
            +{stats.avgProfit}%
          </div>
          <div className="metric-footer">
            <span>Promedio por trade en ganancias</span>
          </div>
        </div>

        <div className="glass-card metric-card">
          <div className="metric-header">
            <span className="metric-title">Total Señales</span>
            <div className="metric-icon-box">
              <Activity size={18} style={{ color: '#3b82f6' }} />
            </div>
          </div>
          <div className="metric-value">{stats.total}</div>
          <div className="metric-footer">
            <span>{stats.active} Señales Activas</span>
          </div>
        </div>
      </div>

      {/* Charts Grid */}
      <div className="charts-grid">
        {/* Cumulative Profit Chart */}
        <div className="glass-card chart-card">
          <div className="chart-title-container">
            <h3 className="chart-title">Rendimiento Acumulado</h3>
            <p className="chart-subtitle">Evolución de rentabilidad en base al histórico de señales</p>
          </div>

          <div className="svg-chart-container" style={{ flex: 1 }}>
            {equityPoints.length < 2 ? (
              <div className="empty-state" style={{ padding: '40px 0' }}>
                <AlertCircle className="empty-state-icon" size={32} />
                <p>Inserta más señales históricas para ver la curva de rendimiento</p>
              </div>
            ) : (
              <svg width="100%" height="100%" viewBox={`0 0 ${chartWidth} ${chartHeight}`} preserveAspectRatio="none">
                <defs>
                  <linearGradient id="chartGradient" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="0%" stopColor="#3b82f6" stopOpacity="0.45" />
                    <stop offset="100%" stopColor="#3b82f6" stopOpacity="0.0" />
                  </linearGradient>
                  <filter id="glow" x="-20%" y="-20%" width="140%" height="140%">
                    <feGaussianBlur stdDeviation="6" result="blur" />
                    <feComposite in="SourceGraphic" in2="blur" operator="over" />
                  </filter>
                </defs>

                {/* Horizontal reference lines */}
                <line x1="0" y1={getY(0)} x2={chartWidth} y2={getY(0)} stroke="rgba(255,255,255,0.06)" strokeWidth="1" strokeDasharray="4,4" />
                
                {/* Area under line */}
                <path d={areaPath} fill="url(#chartGradient)" />

                {/* Main line */}
                <path
                  d={linePath}
                  fill="none"
                  stroke="#3b82f6"
                  strokeWidth="3.5"
                  filter="url(#glow)"
                />

                {/* Zero level text */}
                <text x="10" y={getY(0) - 6} fill="var(--text-muted)" fontSize="10" fontFamily="monospace">0% ROI</text>

                {/* Data points */}
                {equityPoints.map((p, idx) => {
                  const x = 20 + (idx / (equityPoints.length - 1)) * (chartWidth - 40);
                  const y = getY(p.value);
                  // Only render circles for some points to prevent clutter
                  if (equityPoints.length > 30 && idx % Math.ceil(equityPoints.length / 10) !== 0) return null;
                  return (
                    <g key={idx}>
                      <circle
                        cx={x}
                        cy={y}
                        r="5"
                        fill="#07090e"
                        stroke="#3b82f6"
                        strokeWidth="2.5"
                      />
                    </g>
                  );
                })}
              </svg>
            )}
          </div>
        </div>

        {/* Win/Loss Donut Chart */}
        <div className="glass-card chart-card" style={{ display: 'flex', flexDirection: 'column', alignItems: 'center' }}>
          <div className="chart-title-container" style={{ width: '100%' }}>
            <h3 className="chart-title" style={{ textAlign: 'center' }}>Distribución</h3>
            <p className="chart-subtitle" style={{ textAlign: 'center' }}>Porcentaje de trades ganados vs perdidos</p>
          </div>

          <div style={{ position: 'relative', width: '160px', height: '160px', margin: '20px 0' }}>
            <svg width="160" height="160" viewBox="0 0 160 160">
              <circle
                cx="80"
                cy="80"
                r={radius}
                fill="transparent"
                stroke="rgba(255,255,255,0.03)"
                strokeWidth={strokeWidth}
              />
              <circle
                cx="80"
                cy="80"
                r={radius}
                fill="transparent"
                stroke="var(--color-long)"
                strokeWidth={strokeWidth}
                strokeDasharray={circumference}
                strokeDashoffset={winStrokeDashoffset}
                strokeLinecap="round"
                transform="rotate(-90 80 80)"
                style={{ transition: 'stroke-dashoffset 0.8s ease' }}
              />
            </svg>
            <div
              style={{
                position: 'absolute',
                top: 0,
                left: 0,
                right: 0,
                bottom: 0,
                display: 'flex',
                flexDirection: 'column',
                alignItems: 'center',
                justifyContent: 'center',
              }}
            >
              <span style={{ fontSize: '28px', fontWeight: '800', fontFamily: 'Space Grotesk' }}>
                {stats.winRate}%
              </span>
              <span style={{ fontSize: '11px', color: 'var(--text-secondary)', textTransform: 'uppercase', letterSpacing: '0.5px' }}>
                Acierto
              </span>
            </div>
          </div>

          <div style={{ width: '100%', display: 'flex', justifyContent: 'space-around', marginTop: '10px' }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
              <span style={{ width: '10px', height: '10px', borderRadius: '50%', background: 'var(--color-long)' }}></span>
              <div style={{ display: 'flex', flexDirection: 'column' }}>
                <span style={{ fontSize: '12px', color: 'var(--text-secondary)' }}>Ganadas</span>
                <span style={{ fontSize: '14px', fontWeight: '600' }}>{stats.winning}</span>
              </div>
            </div>

            <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
              <span style={{ width: '10px', height: '10px', borderRadius: '50%', background: 'var(--border-color)' }}></span>
              <div style={{ display: 'flex', flexDirection: 'column' }}>
                <span style={{ fontSize: '12px', color: 'var(--text-secondary)' }}>Perdidas</span>
                <span style={{ fontSize: '14px', fontWeight: '600' }}>{stats.losing}</span>
              </div>
            </div>
          </div>
        </div>
      </div>

      {/* Scanner & Highlights Grid */}
      <div className="dashboard-bottom-grid">
        
        {/* Market Scanner Card */}
        <div className="glass-card" style={{ textAlign: 'left', display: 'flex', flexDirection: 'column', gap: '16px' }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
            <div>
              <h3 className="chart-title" style={{ display: 'flex', alignItems: 'center', gap: '8px', margin: 0 }}>
                <Activity size={18} style={{ color: 'var(--color-info)' }} />
                Escáner de Oportunidades
              </h3>
              <p style={{ color: 'var(--text-secondary)', fontSize: '13px', margin: '4px 0 0 0' }}>
                Ordenado de mayor a menor viabilidad de éxito para operar en Binance.
              </p>
            </div>
            <button 
              className="btn btn-secondary" 
              onClick={handleScan} 
              disabled={scanning}
              style={{ padding: '6px 12px', fontSize: '12px', height: '32px', gap: '6px' }}
            >
              {scanning ? (
                <Loader2 className="spinner" size={14} style={{ animation: 'spin 1s linear infinite' }} />
              ) : (
                <RefreshCw size={14} />
              )}
              Escanear
            </button>
          </div>

          {scanError && (
            <div style={{ padding: '12px', background: 'rgba(244, 63, 94, 0.05)', border: '1px solid rgba(244, 63, 94, 0.1)', borderRadius: '8px', color: 'var(--color-short)', fontSize: '13px', display: 'flex', gap: '8px', alignItems: 'center' }}>
              <AlertCircle size={16} />
              <span>{scanError}</span>
            </div>
          )}

          {scanning && opportunities.length === 0 ? (
            <div style={{ display: 'flex', flexDirection: 'column', gap: '12px', padding: '10px 0' }}>
              <div className="shimmer skeleton-line"></div>
              <div className="shimmer skeleton-line"></div>
              <div className="shimmer skeleton-line"></div>
              <div className="shimmer skeleton-line short"></div>
            </div>
          ) : opportunities.length === 0 ? (
            <div style={{ textAlign: 'center', padding: '40px 20px', color: 'var(--text-secondary)', fontStyle: 'italic' }}>
              No se han escaneado oportunidades aún.
            </div>
          ) : (
            <div className="table-container" style={{ maxHeight: '240px', overflowY: 'auto' }}>
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Activo</th>
                    <th>Sentido</th>
                    <th>Viabilidad</th>
                    <th>Precio</th>
                    <th>Acción</th>
                  </tr>
                </thead>
                <tbody>
                  {opportunities.map((opp) => {
                    const isLong = opp.direction === 'LONG';
                    const scoreColor = opp.viability_score >= 80 
                      ? 'var(--color-long)' 
                      : opp.viability_score >= 60 
                        ? '#10b981' 
                        : opp.viability_score >= 40 
                          ? 'var(--color-gold)' 
                          : 'var(--color-short)';

                    return (
                      <tr key={opp.coin}>
                        <td>
                          <div style={{ display: 'flex', flexDirection: 'column' }}>
                            <strong style={{ fontFamily: 'Space Grotesk', fontSize: '14px' }}>{opp.coin}</strong>
                            <span style={{ fontSize: '11px', color: 'var(--text-muted)' }}>{opp.sentiment_summary}</span>
                          </div>
                        </td>
                        <td>
                          <span 
                            className={`badge ${isLong ? 'badge-long' : 'badge-short'}`}
                            style={{ padding: '2px 6px', fontSize: '9px', gap: '4px' }}
                          >
                            {isLong ? <ArrowUpRight size={10} /> : <ArrowDownRight size={10} />}
                            {opp.direction}
                          </span>
                        </td>
                        <td>
                          <div style={{ display: 'flex', flexDirection: 'column', gap: '4px', width: '80px' }}>
                            <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '11px', fontWeight: '700' }}>
                              <span style={{ color: scoreColor }}>{opp.viability_score}%</span>
                            </div>
                            <div style={{ width: '100%', height: '3px', background: 'rgba(255, 255, 255, 0.04)', borderRadius: '1.5px', overflow: 'hidden' }}>
                              <div 
                                style={{ 
                                  width: `${opp.viability_score}%`, 
                                  height: '100%', 
                                  background: scoreColor, 
                                  borderRadius: '1.5px' 
                                }}
                              ></div>
                            </div>
                            {opp.validity_mins && (
                              <span style={{ fontSize: '10px', color: 'var(--text-secondary)', display: 'flex', alignItems: 'center', gap: '3px', marginTop: '1px' }}>
                                ⏱ {opp.validity_mins} min
                              </span>
                            )}
                          </div>
                        </td>
                        <td>
                          <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'flex-start' }}>
                            <span style={{ fontFamily: 'Space Grotesk', fontWeight: '600', fontSize: '13.5px' }}>
                              {opp.last_price.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 4 })}
                            </span>
                            <span 
                              style={{ 
                                fontSize: '10.5px', 
                                color: opp.price_change_percent >= 0 ? 'var(--color-long)' : 'var(--color-short)',
                                fontWeight: '500'
                              }}
                            >
                              {opp.price_change_percent >= 0 ? '+' : ''}{opp.price_change_percent.toFixed(2)}%
                            </span>
                          </div>
                        </td>
                        <td>
                          <button 
                            className="btn btn-primary" 
                            onClick={() => onAnalyzeViability(opp.coin, opp.direction)}
                            style={{ padding: '4px 8px', fontSize: '11px', height: '26px', gap: '4px' }}
                          >
                            <Zap size={11} style={{ color: 'var(--color-gold)' }} />
                            Analizar
                          </button>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </div>

        {/* Performance Statistics Highlights */}
        <div className="glass-card" style={{ textAlign: 'left', margin: 0, height: 'fit-content' }}>
          <h3 className="chart-title" style={{ marginBottom: '16px' }}>Destacados del Rendimiento</h3>
          <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '24px' }}>
            <div>
              <div style={{ display: 'flex', justifyContent: 'space-between', padding: '12px 0', borderBottom: '1px solid var(--border-color)' }}>
                <span style={{ color: 'var(--text-secondary)' }}>Máximo retorno individual</span>
                <span style={{ fontWeight: '600', color: 'var(--color-long)' }}>+{stats.maxProfit}% ROI</span>
              </div>
              <div style={{ display: 'flex', justifyContent: 'space-between', padding: '12px 0', borderBottom: '1px solid var(--border-color)' }}>
                <span style={{ color: 'var(--text-secondary)' }}>Predicciones cerradas</span>
                <span style={{ fontWeight: '600' }}>{stats.winning + stats.losing}</span>
              </div>
            </div>
            <div>
              <div style={{ display: 'flex', justifyContent: 'space-between', padding: '12px 0', borderBottom: '1px solid var(--border-color)' }}>
                <span style={{ color: 'var(--text-secondary)' }}>Rentabilidad promedio por trade</span>
                <span style={{ fontWeight: '600', color: 'var(--color-info)' }}>
                  {stats.winning + stats.losing > 0
                    ? Math.round(
                        (signals
                          .filter((s) => s.status !== 'ACTIVE' && s.status !== 'CANCELLED')
                          .reduce((sum, curr) => sum + (curr.status === 'CLOSED_PROFIT' ? curr.maxProfitPercent : -100), 0) /
                          (stats.winning + stats.losing))
                      )
                    : 0}
                  % ROI
                </span>
              </div>
              <div style={{ display: 'flex', justifyContent: 'space-between', padding: '12px 0', borderBottom: '1px solid var(--border-color)' }}>
                <span style={{ color: 'var(--text-secondary)' }}>Ratio de ganancias / pérdidas</span>
                <span style={{ fontWeight: '600' }}>
                  {stats.losing > 0 ? (stats.winning / stats.losing).toFixed(1) : stats.winning} : 1
                </span>
              </div>
            </div>
          </div>
        </div>

      </div>
    </div>
  );
}
