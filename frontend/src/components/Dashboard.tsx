import { useState, useEffect, useRef } from 'react';
import type { CryptoSignal, ScannedOpportunity, SignalUpdate } from '../utils/api';
import { API_BASE, adminHeaders } from '../utils/api';
import { getMarketScan, getUpdates } from '../utils/api';
import { TrendingUp, Award, Activity, AlertCircle, Percent, Zap, RefreshCw, Loader2, Trophy, CheckCircle2 } from 'lucide-react';
import { livePositionPnl, normalizePosition, slicePnl, stepPosition } from '../utils/positions';
import type { TrackedPosition } from '../utils/positions';
import { PinButton } from '../utils/pinnedCoin';

const SHOW_TELEGRAM_CHANNEL = false;

interface MiniCandlestickChartProps {
  coin: string;
}

function MiniCandlestickChart({ coin }: MiniCandlestickChartProps) {
  const [klines, setKlines] = useState<any[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(false);
  const [venue, setVenue] = useState<'FUTURES' | 'SPOT'>('FUTURES');

  useEffect(() => {
    let active = true;
    const cleanCoin = coin.replace(/[^a-zA-Z0-9]/g, '').toUpperCase();
    const symbol = cleanCoin.endsWith('USDT') ? cleanCoin : `${cleanCoin}USDT`;
    const futuresUrl = `https://fapi.binance.com/fapi/v1/klines?symbol=${symbol}&interval=1h&limit=15`;
    const spotUrl = `https://api.binance.com/api/v3/klines?symbol=${symbol}&interval=1h&limit=15`;

    const load = async () => {
      try {
        const futuresRes = await fetch(futuresUrl);
        if (futuresRes.ok) {
          const data = await futuresRes.json();
          if (active) {
            setKlines(data);
            setVenue('FUTURES');
            setLoading(false);
          }
          return;
        }
        const spotRes = await fetch(spotUrl);
        if (!spotRes.ok) throw new Error('API error');
        const spotData = await spotRes.json();
        if (active) {
          setKlines(spotData);
          setVenue('SPOT');
          setLoading(false);
        }
      } catch {
        if (active) {
          setError(true);
          setLoading(false);
        }
      }
    };

    load();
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
        <span>
          Último: <strong style={{ color: 'var(--text-primary)' }}>{parsed[parsed.length - 1].close.toLocaleString(undefined, { maximumFractionDigits: 4 })}</strong>
          <span style={{ marginLeft: '6px', color: venue === 'FUTURES' ? '#f0b90b' : 'var(--text-muted)', fontWeight: 700 }}>
            {venue === 'FUTURES' ? 'FUT' : 'SPOT'}
          </span>
        </span>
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

  // --- Challenge Mode States ---
  const [activeChallenge, setActiveChallenge] = useState<any | null>(null);
  const [challengeTarget, setChallengeTarget] = useState(20);
  const [challengeBalance, setChallengeBalance] = useState(100);
  const [challengeLeverage, setChallengeLeverage] = useState(10);
  const [showCelebrationModal, setShowCelebrationModal] = useState(false);

  useEffect(() => {
    const loadChallenge = () => {
      const saved = localStorage.getItem('my_active_trading_challenge');
      setActiveChallenge(saved ? JSON.parse(saved) : null);
    };
    
    loadChallenge();
    window.addEventListener('storage', loadChallenge);
    window.addEventListener('challenge_updated', loadChallenge);
    return () => {
      window.removeEventListener('storage', loadChallenge);
      window.removeEventListener('challenge_updated', loadChallenge);
    };
  }, []);

  // --- Track Positions States ---
  const [activePositions, setActivePositions] = useState<any[]>([]);
  const [closedPositions, setClosedPositions] = useState<any[]>([]);
  const [livePrices, setLivePrices] = useState<{ [key: string]: number }>({});
  const sentWarningsRef = useRef<{ [key: string]: boolean }>({});
  const managingRef = useRef(false);
  
  // Load positions on mount and storage events
  useEffect(() => {
    const loadPositions = () => {
      const active = localStorage.getItem('my_active_positions');
      const closed = localStorage.getItem('my_closed_positions');
      setActivePositions(active ? JSON.parse(active) : []);
      setClosedPositions(closed ? JSON.parse(closed) : []);
    };
    
    loadPositions();
    
    window.addEventListener('storage', loadPositions);
    window.addEventListener('positions_updated', loadPositions);
    return () => {
      window.removeEventListener('storage', loadPositions);
      window.removeEventListener('positions_updated', loadPositions);
    };
  }, []);

  const sendTelegramEmergencyAlert = (message: string) => {
    fetch(`${API_BASE}/send_telegram_emergency`, {
      method: 'POST',
      headers: adminHeaders({
        'Content-Type': 'application/json'
      }),
      body: JSON.stringify({ message })
    })
    .then(res => res.json())
    .then(data => {
      console.log('Emergency alert result:', data);
    })
    .catch(err => {
      console.error('Failed to send emergency alert:', err);
    });
  };

  const applyChallengePnl = (pnl: number, incrementStep: boolean) => {
    if (!pnl && !incrementStep) return;
    const challengeSaved = localStorage.getItem('my_active_trading_challenge');
    if (!challengeSaved) return;
    const challenge = JSON.parse(challengeSaved);
    const updatedProfit = challenge.currentProfit + pnl;
    const updatedSteps = challenge.stepsCount + (incrementStep ? 1 : 0);
    const isCompleted = updatedProfit >= challenge.targetProfit;
    const updatedChallenge = {
      ...challenge,
      currentProfit: parseFloat(updatedProfit.toFixed(2)),
      stepsCount: updatedSteps,
      status: isCompleted ? 'COMPLETED' : 'ACTIVE'
    };
    localStorage.setItem('my_active_trading_challenge', JSON.stringify(updatedChallenge));
    setActiveChallenge(updatedChallenge);
    if (isCompleted) {
      setShowCelebrationModal(true);
    }
    window.dispatchEvent(new Event('challenge_updated'));
  };

  const applyScaleManagement = (prices: { [key: string]: number }) => {
    const active = localStorage.getItem('my_active_positions');
    const closed = localStorage.getItem('my_closed_positions');
    const activeList: TrackedPosition[] = active ? JSON.parse(active) : [];
    if (activeList.length === 0) return;
    const closedList: TrackedPosition[] = closed ? JSON.parse(closed) : [];

    const nextActive: TrackedPosition[] = [];
    let changed = false;

    for (const raw of activeList) {
      const mark = prices[raw.coin];
      if (!mark) {
        nextActive.push(raw);
        continue;
      }
      const result = stepPosition(raw, mark);
      if (result.changed) changed = true;
      result.alerts.forEach((alert) => sendTelegramEmergencyAlert(alert.message));
      if (raw.challengeId === 'ACTIVE_CHALLENGE' && result.pnlDelta) {
        applyChallengePnl(result.pnlDelta, result.closed);
      } else if (raw.challengeId === 'ACTIVE_CHALLENGE' && result.closed) {
        applyChallengePnl(0, true);
      }
      if (result.closed) {
        closedList.unshift(result.position);
      } else {
        nextActive.push(result.position);
      }

      const n = normalizePosition(result.closed ? result.position : result.position);
      const roiOpen = livePositionPnl(n, mark).roi;
      if (!result.closed && roiOpen <= -70) {
        const warnKey = `${raw.id}-warn-70`;
        if (!sentWarningsRef.current[warnKey]) {
          sentWarningsRef.current[warnKey] = true;
          const liqPrice = raw.direction === 'LONG'
            ? raw.entryPrice * (1 - 0.95 / raw.leverage)
            : raw.entryPrice * (1 + 0.95 / raw.leverage);
          sendTelegramEmergencyAlert(
            `⚠️ <b>ADVERTENCIA DE RIESGO DE LIQUIDACIÓN</b> ⚠️\n\nTu posición <b>${raw.direction} ${raw.coin} ${raw.leverage}x</b> está en riesgo crítico de liquidación.\n\n• ROI actual: ${roiOpen.toFixed(2)}%\n• Entrada: ${raw.entryPrice}\n• Precio actual: ${mark}\n• Liquidación estimada: ${liqPrice}\n\n<i>¡Toma medidas en tu exchange inmediatamente!</i>`
          );
        }
      }
    }

    if (!changed) return;
    localStorage.setItem('my_active_positions', JSON.stringify(nextActive));
    localStorage.setItem('my_closed_positions', JSON.stringify(closedList));
    setActivePositions(nextActive);
    setClosedPositions(closedList);
  };

  // Fetch live prices for active positions every 10 seconds
  useEffect(() => {
    if (activePositions.length === 0) return;
    
    const fetchPrices = () => {
      const uniqueCoins = Array.from(new Set(activePositions.map(p => p.coin)));
      
      Promise.all(uniqueCoins.map(coin => {
        const clean = coin.replace(/[^a-zA-Z0-9]/g, '').toUpperCase();
        const symbol = clean.endsWith('USDT') ? clean : `${clean}USDT`;
        return fetch(`https://fapi.binance.com/fapi/v1/ticker/price?symbol=${symbol}`)
          .then(res => {
            if (!res.ok) throw new Error('futures ticker error');
            return res.json();
          })
          .then(data => ({ coin, price: parseFloat(data.price) }))
          .catch(() =>
            fetch(`https://api.binance.com/api/v3/ticker/price?symbol=${symbol}`)
              .then(res => {
                if (!res.ok) throw new Error('API error');
                return res.json();
              })
              .then(data => ({ coin, price: parseFloat(data.price) }))
              .catch(() => ({ coin, price: 0 }))
          );
      }))
      .then(results => {
        const prices: { [key: string]: number } = {};
        results.forEach(r => {
          if (r.price > 0) {
            prices[r.coin] = r.price;
          }
        });
        setLivePrices(prev => ({ ...prev, ...prices }));
        if (managingRef.current) return;
        managingRef.current = true;
        try {
          applyScaleManagement(prices);
        } finally {
          managingRef.current = false;
        }
      });
    };
    
    fetchPrices();
    const interval = setInterval(fetchPrices, 10000);
    return () => clearInterval(interval);
  }, [activePositions]);

  const handleClosePosition = (id: string, exitPrice?: number) => {
    const active = localStorage.getItem('my_active_positions');
    const closed = localStorage.getItem('my_closed_positions');
    
    const activeList = active ? JSON.parse(active) : [];
    const closedList = closed ? JSON.parse(closed) : [];
    
    const pos = activeList.find((p: any) => p.id === id);
    if (!pos) return;
    
    const n = normalizePosition(pos);
    const markPrice = exitPrice || livePrices[pos.coin] || pos.entryPrice;
    const remaining = n.remainingSize ?? n.size;
    const leftover = slicePnl(n, remaining, markPrice);
    const realized = (n.realizedPnl ?? 0) + leftover;
    const original = n.originalSize ?? n.size;
    
    const closedPos = {
      ...n,
      remainingSize: 0,
      size: original,
      realizedPnl: realized,
      exitPrice: markPrice,
      closedAt: new Date().toISOString(),
      status: 'CLOSED',
      closeReason: 'MANUAL',
      finalPnl: parseFloat(realized.toFixed(2)),
      finalRoi: original > 0 ? parseFloat(((realized / original) * 100).toFixed(2)) : 0
    };
    
    const remainingActive = activeList.filter((p: any) => p.id !== id);
    closedList.unshift(closedPos);
    
    localStorage.setItem('my_active_positions', JSON.stringify(remainingActive));
    localStorage.setItem('my_closed_positions', JSON.stringify(closedList));
    
    setActivePositions(remainingActive);
    setClosedPositions(closedList);
    
    if (pos.challengeId === 'ACTIVE_CHALLENGE') {
      applyChallengePnl(leftover, true);
    }
    
    window.dispatchEvent(new Event('positions_updated'));
  };

  const handleSetBreakEven = (id: string) => {
    const active = localStorage.getItem('my_active_positions');
    if (!active) return;
    const activeList = JSON.parse(active);
    const updated = activeList.map((p: any) => {
      if (p.id !== id) return p;
      const isLong = p.direction === 'LONG';
      const be = p.entryPrice;
      const nextSl = isLong ? Math.max(p.sl || 0, be) : (p.sl > 0 ? Math.min(p.sl, be) : be);
      return { ...p, sl: nextSl };
    });
    localStorage.setItem('my_active_positions', JSON.stringify(updated));
    setActivePositions(updated);
    window.dispatchEvent(new Event('positions_updated'));
    
    // Trigger Telegram emergency notification to let them know it has been adjusted
    const pos = activeList.find((p: any) => p.id === id);
    if (pos) {
      sendTelegramEmergencyAlert(
        `🛡️ <b>POSICIÓN PROTEGIDA (BREAK-EVEN)</b> 🛡️\n\nTu Stop Loss para <b>${pos.coin}</b> ha sido ajustado a su precio de entrada.\n\n• Entrada: ${pos.entryPrice.toLocaleString()} USDT\n• Nuevo SL: ${pos.entryPrice.toLocaleString()} USDT\n\n<i>¡Operación ahora libre de riesgo!</i>`
      );
    }
  };

  const handleStartChallenge = () => {
    const newChallenge = {
      targetProfit: Number(challengeTarget),
      balance: Number(challengeBalance),
      leverage: Number(challengeLeverage),
      currentProfit: 0,
      stepsCount: 0,
      status: 'ACTIVE',
      createdAt: new Date().toISOString()
    };
    localStorage.setItem('my_active_trading_challenge', JSON.stringify(newChallenge));
    setActiveChallenge(newChallenge);
    window.dispatchEvent(new Event('challenge_updated'));
  };

  const handleCancelChallenge = () => {
    if (window.confirm('¿Estás seguro de que deseas cancelar el reto actual? Perderás todo tu progreso acumulado.')) {
      localStorage.removeItem('my_active_trading_challenge');
      setActiveChallenge(null);
      window.dispatchEvent(new Event('challenge_updated'));
    }
  };

  const executeChallengeStep = (opp: any) => {
    const savedActive = localStorage.getItem('my_active_positions');
    const activeList = savedActive ? JSON.parse(savedActive) : [];
    
    // Check if we already have this coin in our active positions
    const alreadyOpen = activeList.some((p: any) => p.coin === opp.coin && p.status === 'ACTIVE');
    if (alreadyOpen) {
      alert(`Ya tienes una posición activa abierta para ${opp.coin}. Ciérrala antes de iniciar otra.`);
      return;
    }

    const cleanPrice = opp.last_price || 0;
    const isLong = opp.direction === 'LONG';
    
    const newPos = {
      id: `${opp.coin}-challenge-${Date.now()}`,
      coin: opp.coin,
      direction: opp.direction,
      entryPrice: cleanPrice,
      leverage: challengeLeverage,
      tp1: isLong ? cleanPrice * 1.015 : cleanPrice * 0.985,
      tp2: isLong ? cleanPrice * 1.03 : cleanPrice * 0.97,
      tp3: isLong ? cleanPrice * 1.05 : cleanPrice * 0.95,
      sl: isLong ? cleanPrice * 0.98 : cleanPrice * 1.02,
      size: challengeBalance,
      originalSize: challengeBalance,
      remainingSize: challengeBalance,
      realizedPnl: 0,
      tp1Hit: false,
      tp2Hit: false,
      originalSl: isLong ? cleanPrice * 0.98 : cleanPrice * 1.02,
      openedAt: new Date().toISOString(),
      status: 'ACTIVE',
      challengeId: 'ACTIVE_CHALLENGE'
    };
    
    activeList.push(newPos);
    localStorage.setItem('my_active_positions', JSON.stringify(activeList));
    
    window.dispatchEvent(new Event('positions_updated'));
    alert(`¡Posición para ${opp.coin} (${opp.direction}) abierta automáticamente y vinculada al reto!`);
  };

  const resetChallenge = () => {
    localStorage.removeItem('my_active_trading_challenge');
    setActiveChallenge(null);
    setShowCelebrationModal(false);
    window.dispatchEvent(new Event('challenge_updated'));
  };
  // ------------------------------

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

    if (SHOW_TELEGRAM_CHANNEL) {
      fetchTargetHits();
    }
    const hitsInterval = SHOW_TELEGRAM_CHANNEL ? setInterval(fetchTargetHits, 30000) : null;

    return () => {
      clearInterval(scanInterval);
      if (hitsInterval) clearInterval(hitsInterval);
    };
  }, []);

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

  const breakEvenAlerts = activePositions.filter(p => {
    const markPrice = livePrices[p.coin];
    if (!markPrice) return false;
    const isLong = p.direction === 'LONG';
    const isBE = isLong ? (p.sl >= p.entryPrice) : (p.sl > 0 && p.sl <= p.entryPrice);
    if (isBE || p.tp1Hit) return false;
    const hasHitTp1 = isLong ? (markPrice >= p.tp1) : (markPrice <= p.tp1);
    return hasHitTp1;
  });

  return (
    <div>
      <h1 className="page-title">Panel de Control</h1>
      <p className="page-subtitle">Posiciones propias, escáner de oportunidades y reto de trading. Sin canal de Telegram.</p>

      {/* Global Break-Even Action Banner */}
      {breakEvenAlerts.length > 0 && (
        <div className="glass-card" style={{ 
          marginBottom: '24px', 
          background: 'rgba(234, 179, 8, 0.12)', 
          border: '1px solid rgba(234, 179, 8, 0.3)', 
          borderLeft: '5px solid var(--color-gold)',
          padding: '16px 20px',
          borderRadius: '12px',
          display: 'flex',
          justifyContent: 'space-between',
          alignItems: 'center',
          flexWrap: 'wrap',
          gap: '16px',
          textAlign: 'left'
        }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: '12px' }}>
            <span style={{ fontSize: '24px' }}>🛡️</span>
            <div>
              <strong style={{ color: 'var(--color-gold)', display: 'block', fontSize: '14px', textTransform: 'uppercase', letterSpacing: '0.5px' }}>
                Protección de Capital Sugerida (Break-Even)
              </strong>
              <span style={{ fontSize: '12.5px', color: 'var(--text-primary)', marginTop: '2px', display: 'block' }}>
                Tu posición de <strong>{breakEvenAlerts.map(p => p.coin).join(', ')}</strong> ha tocado el Take Profit 1 (TP1). Asegura que el trade sea libre de riesgo moviendo el Stop Loss al precio de entrada.
              </span>
            </div>
          </div>
          <div style={{ display: 'flex', gap: '8px' }}>
            {breakEvenAlerts.map(p => (
              <button 
                key={p.id}
                className="btn btn-primary"
                onClick={() => handleSetBreakEven(p.id)}
                style={{ 
                  padding: '6px 12px', 
                  fontSize: '11px', 
                  background: 'var(--color-gold)', 
                  color: '#111', 
                  border: 'none', 
                  borderRadius: '6px',
                  fontWeight: 'bold',
                  cursor: 'pointer'
                }}
              >
                Proteger {p.coin}
              </button>
            ))}
          </div>
        </div>
      )}

      {/* Recent Signals & Success Probability Row (Split layout with TP feed on desktop) */}
      <div className="dashboard-top-grid">
        {/* Left Column: Recent Signals */}
        <div style={{ textAlign: 'left', display: 'flex', flexDirection: 'column', gap: '16px' }}>
          
          {/* Section: Mis Posiciones Activas */}
          {activePositions.length > 0 && (
            <div style={{ display: 'flex', flexDirection: 'column', gap: '12px', marginBottom: '8px' }}>
              <h3 className="chart-title" style={{ display: 'flex', alignItems: 'center', gap: '8px', margin: 0 }}>
                <span style={{ width: '8px', height: '8px', borderRadius: '50%', background: '#8b5cf6', display: 'inline-block', animation: 'pulse 1.5s infinite' }}></span>
                Mis Posiciones Activas
              </h3>
              
              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(280px, 1fr))', gap: '16px' }}>
                {activePositions.map((p) => {
                  const markPrice = livePrices[p.coin] || p.entryPrice;
                  const isLong = p.direction === 'LONG';
                  const pnlNow = livePositionPnl(p, markPrice);
                  const roi = pnlNow.roi;
                  const pnl = pnlNow.total;
                  
                  const isProfit = roi >= 0;
                  const roiColor = isProfit ? 'var(--color-long)' : 'var(--color-short)';
                  
                  let advisorText = '📈 MANTENER: Operando dentro del rango.';
                  let advisorColor = 'var(--text-secondary)';
                  
                  if (p.tp2Hit) {
                    advisorText = '🛡️ Runner 30% con SL en TP1. Esperando TP3.';
                    advisorColor = 'var(--color-long)';
                  } else if (p.tp1Hit) {
                    advisorText = '💰 TP1 cerrado (40%). SL en BE. Runner 60%.';
                    advisorColor = 'var(--color-long)';
                  } else if (isLong) {
                    if (markPrice >= p.tp3) {
                      advisorText = '🚀 CERRAR COMPLETO: TP3 alcanzado.';
                      advisorColor = 'var(--color-long)';
                    } else if (markPrice >= p.tp2) {
                      advisorText = '💰 TOMAR GANANCIA: TP2. Cierra 30% y SL a TP1.';
                      advisorColor = 'var(--color-long)';
                    } else if (markPrice >= p.tp1) {
                      advisorText = '💰 TOMAR GANANCIA: TP1. Cierra 40% y SL a BE.';
                      advisorColor = 'var(--color-long)';
                    } else if (markPrice <= p.sl) {
                      advisorText = '❌ CERRAR: Stop Loss tocado.';
                      advisorColor = 'var(--color-short)';
                    }
                  } else {
                    if (markPrice <= p.tp3) {
                      advisorText = '🚀 CERRAR COMPLETO: TP3 alcanzado.';
                      advisorColor = 'var(--color-long)';
                    } else if (markPrice <= p.tp2) {
                      advisorText = '💰 TOMAR GANANCIA: TP2. Cierra 30% y SL a TP1.';
                      advisorColor = 'var(--color-long)';
                    } else if (markPrice <= p.tp1) {
                      advisorText = '💰 TOMAR GANANCIA: TP1. Cierra 40% y SL a BE.';
                      advisorColor = 'var(--color-long)';
                    } else if (markPrice >= p.sl) {
                      advisorText = '❌ CERRAR: Stop Loss tocado.';
                      advisorColor = 'var(--color-short)';
                    }
                  }
                  
                  return (
                    <div 
                      key={p.id} 
                      className="glass-card" 
                      style={{ 
                        borderLeft: `4px solid ${isLong ? 'var(--color-long)' : 'var(--color-short)'}`,
                        padding: '16px 20px',
                        display: 'flex',
                        flexDirection: 'column',
                        gap: '12px'
                      }}
                    >
                      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start' }}>
                        <div>
                          <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                            <strong style={{ fontSize: '15px', fontFamily: 'Space Grotesk' }}>{p.coin}</strong>
                            <PinButton coin={p.coin} />
                            <span className={`badge ${isLong ? 'badge-long' : 'badge-short'}`} style={{ padding: '2px 6px', fontSize: '9px' }}>
                              {p.direction} {p.leverage}x
                            </span>
                          </div>
                          <span style={{ fontSize: '11px', color: 'var(--text-muted)', display: 'block', marginTop: '2px' }}>
                            Runner: {pnlNow.remaining.toFixed(0)} / {pnlNow.original.toFixed(0)} USDT
                            {pnlNow.realized !== 0 ? ` · cerrado ${pnlNow.realized >= 0 ? '+' : ''}${pnlNow.realized.toFixed(2)}` : ''}
                          </span>
                        </div>
                        
                        <div style={{ textAlign: 'right' }}>
                          <span style={{ fontSize: '16px', fontWeight: '800', color: roiColor, fontFamily: 'Space Grotesk' }}>
                            {roi >= 0 ? '+' : ''}{roi.toFixed(2)}%
                          </span>
                          <span style={{ display: 'block', fontSize: '11px', color: roiColor, fontWeight: '500' }}>
                            {pnl >= 0 ? '+' : ''}{pnl.toFixed(2)} USDT
                          </span>
                        </div>
                      </div>

                      {/* Prices Row */}
                      {(() => {
                        const liqPrice = isLong 
                          ? p.entryPrice * (1 - 0.95 / p.leverage)
                          : p.entryPrice * (1 + 0.95 / p.leverage);
                        return (
                          <>
                            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr 1.2fr', gap: '10px', fontSize: '12px', background: 'rgba(255,255,255,0.01)', padding: '8px 10px', borderRadius: '8px', border: '1px solid var(--border-color)' }}>
                              <div>
                                <span style={{ color: 'var(--text-secondary)', display: 'block', fontSize: '9px', textTransform: 'uppercase' }}>Precio Entrada</span>
                                <strong style={{ fontFamily: 'Space Grotesk' }}>{p.entryPrice.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 6 })}</strong>
                              </div>
                              <div>
                                <span style={{ color: 'var(--text-secondary)', display: 'block', fontSize: '9px', textTransform: 'uppercase' }}>Precio Actual</span>
                                <strong style={{ fontFamily: 'Space Grotesk', color: 'var(--text-primary)' }}>{markPrice.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 6 })}</strong>
                              </div>
                              <div>
                                <span style={{ color: 'var(--color-short)', display: 'block', fontSize: '9px', textTransform: 'uppercase', fontWeight: 'bold' }}>Liq. Estimado</span>
                                <strong style={{ fontFamily: 'Space Grotesk', color: 'var(--color-short)' }}>{liqPrice.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 6 })}</strong>
                              </div>
                            </div>

                            {roi <= -70 && (
                              <div style={{ fontSize: '11px', padding: '6px 8px', background: 'rgba(244, 63, 94, 0.08)', borderRadius: '6px', border: '1px solid rgba(244, 63, 94, 0.3)', color: 'var(--color-short)', fontWeight: 'bold', display: 'flex', alignItems: 'center', gap: '6px', marginTop: '2px' }}>
                                <AlertCircle size={14} style={{ color: 'var(--color-short)' }} />
                                RIESGO CRÍTICO DE LIQUIDACIÓN ({roi.toFixed(1)}%)
                              </div>
                            )}

                            {(() => {
                              const levels = [
                                { label: p.tp2Hit ? 'TP3' : 'TP3', price: p.tp3, color: 'var(--color-long)' },
                                { label: p.tp2Hit ? 'TP2 ✓' : 'TP2', price: p.tp2, color: 'var(--color-long)' },
                                { label: p.tp1Hit ? 'TP1 ✓' : 'TP1', price: p.tp1, color: 'var(--color-long)' },
                                { label: 'Live', price: markPrice, color: 'var(--color-info)' },
                                { label: 'Entrada', price: p.entryPrice, color: 'var(--color-gold)' },
                                { label: p.tp2Hit ? 'SL · TP1' : p.tp1Hit ? 'SL · BE' : 'SL', price: p.sl, color: 'var(--color-short)' },
                              ].filter(l => typeof l.price === 'number' && l.price > 0);
                              const sorted = [...levels].sort((a, b) => isLong ? b.price - a.price : a.price - b.price);
                              return (
                                <div style={{ display: 'flex', flexDirection: 'column', gap: '3px' }}>
                                  {sorted.map((lvl) => (
                                    <div key={lvl.label} style={{ display: 'flex', justifyContent: 'space-between', fontSize: '10px', color: lvl.color, fontWeight: lvl.label === 'Live' || lvl.label === 'Entrada' ? 700 : 500 }}>
                                      <span>{lvl.label}</span>
                                      <span style={{ fontFamily: 'Space Grotesk', color: 'var(--text-primary)' }}>
                                        {lvl.price.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 6 })}
                                      </span>
                                    </div>
                                  ))}
                                </div>
                              );
                            })()}
                          </>
                        );
                      })()}

                      <div style={{ fontSize: '11.5px', padding: '6px 8px', background: 'rgba(255,255,255,0.02)', borderRadius: '6px', borderLeft: `3px solid ${advisorColor}`, color: 'var(--text-primary)' }}>
                        <span style={{ fontSize: '9px', color: 'var(--text-muted)', display: 'block', textTransform: 'uppercase', fontWeight: 'bold' }}>Asesor de Salida</span>
                        <strong>{advisorText}</strong>
                      </div>

                      <div style={{ display: 'flex', gap: '8px', marginTop: '4px', alignItems: 'center' }}>
                        <button 
                          className="btn btn-secondary"
                          onClick={() => {
                            if (window.confirm(`¿Estás seguro de que deseas cerrar esta posición de ${p.coin}?`)) {
                              handleClosePosition(p.id);
                            }
                          }}
                          style={{ flex: 1, padding: '4px 8px', fontSize: '11px', height: '28px' }}
                        >
                          Cerrar Trade
                        </button>
                        
                        {(() => {
                          const isLong = p.direction === 'LONG';
                          const isBE = isLong ? (p.sl >= p.entryPrice) : (p.sl > 0 && p.sl <= p.entryPrice);
                          
                          if (p.tp2Hit) {
                            return (
                              <div style={{ 
                                display: 'flex', 
                                alignItems: 'center', 
                                justifyContent: 'center',
                                gap: '4px', 
                                fontSize: '10px', 
                                color: 'var(--color-long)', 
                                padding: '4px 10px', 
                                background: 'rgba(16, 185, 129, 0.08)', 
                                border: '1px solid rgba(16, 185, 129, 0.2)', 
                                borderRadius: '6px',
                                height: '28px',
                                fontWeight: 'bold',
                                flex: 1.2
                              }}>
                                <CheckCircle2 size={12} />
                                SL en TP1
                              </div>
                            );
                          }

                          if (isBE || p.tp1Hit) {
                            return (
                              <div style={{ 
                                display: 'flex', 
                                alignItems: 'center', 
                                justifyContent: 'center',
                                gap: '4px', 
                                fontSize: '10px', 
                                color: 'var(--color-long)', 
                                padding: '4px 10px', 
                                background: 'rgba(16, 185, 129, 0.08)', 
                                border: '1px solid rgba(16, 185, 129, 0.2)', 
                                borderRadius: '6px',
                                height: '28px',
                                fontWeight: 'bold',
                                flex: 1.2
                              }}>
                                <CheckCircle2 size={12} />
                                BE Seguro
                              </div>
                            );
                          }
                          
                          const hasHitTp1 = isLong ? (markPrice >= p.tp1) : (markPrice <= p.tp1);
                          return (
                            <button 
                              className="btn"
                              onClick={() => handleSetBreakEven(p.id)}
                              style={{ 
                                flex: 1.2, 
                                padding: '4px 8px', 
                                fontSize: '11px', 
                                height: '28px',
                                background: hasHitTp1 ? 'rgba(234, 179, 8, 0.15)' : 'rgba(255, 255, 255, 0.03)',
                                color: hasHitTp1 ? 'var(--color-gold)' : 'var(--text-secondary)',
                                border: `1px solid ${hasHitTp1 ? 'rgba(234, 179, 8, 0.3)' : 'var(--border-color)'}`,
                                cursor: 'pointer',
                                fontWeight: '600'
                              }}
                            >
                              {hasHitTp1 ? '🚨 Mover a BE' : 'SL a BE'}
                            </button>
                          );
                        })()}
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>
          )}

          {SHOW_TELEGRAM_CHANNEL && (
            <>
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
                          <PinButton coin={s.coin} />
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
            </>
          )}
        </div>

        {/* Right Column: Live Target Hits Timeline and Challenge Mode */}
        <div style={{ display: 'flex', flexDirection: 'column', gap: '20px' }}>
          
          {/* Card: Challenge Mode (Planificador de Objetivos) */}
          <div className="glass-card" style={{ textAlign: 'left', display: 'flex', flexDirection: 'column', gap: '16px', borderLeft: '4px solid var(--color-gold)' }}>
            {!activeChallenge ? (
              // Case A: Create Challenge Form
              <>
                <h3 className="chart-title" style={{ display: 'flex', alignItems: 'center', gap: '8px', margin: 0 }}>
                  <Trophy size={18} style={{ color: 'var(--color-gold)' }} />
                  Reto de Trading: Planificador
                </h3>
                <p style={{ color: 'var(--text-secondary)', fontSize: '13px', margin: 0 }}>
                  Establece un objetivo de ganancia en USD y te guiaremos paso a paso sugiriendo trades ideales en base al escáner.
                </p>
                
                <div style={{ display: 'flex', flexDirection: 'column', gap: '12px' }}>
                  <div>
                    <label style={{ fontSize: '11px', color: 'var(--text-muted)', textTransform: 'uppercase', display: 'block', marginBottom: '4px' }}>Objetivo de Ganancia (USD)</label>
                    <input 
                      type="number" 
                      min="1"
                      value={challengeTarget}
                      onChange={(e) => setChallengeTarget(Math.max(1, Number(e.target.value)))}
                      className="form-input"
                      style={{ padding: '6px 10px', fontSize: '13px' }}
                    />
                  </div>
                  <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '12px' }}>
                    <div>
                      <label style={{ fontSize: '11px', color: 'var(--text-muted)', textTransform: 'uppercase', display: 'block', marginBottom: '4px' }}>Capital Inicial (USD)</label>
                      <input 
                        type="number" 
                        min="10"
                        value={challengeBalance}
                        onChange={(e) => setChallengeBalance(Math.max(10, Number(e.target.value)))}
                        className="form-input"
                        style={{ padding: '6px 10px', fontSize: '13px' }}
                      />
                    </div>
                    <div>
                      <label style={{ fontSize: '11px', color: 'var(--text-muted)', textTransform: 'uppercase', display: 'block', marginBottom: '4px' }}>Apalancamiento</label>
                      <input 
                        type="number" 
                        min="1"
                        max="125"
                        value={challengeLeverage}
                        onChange={(e) => setChallengeLeverage(Math.max(1, Number(e.target.value)))}
                        className="form-input"
                        style={{ padding: '6px 10px', fontSize: '13px' }}
                      />
                    </div>
                  </div>
                  
                  <button 
                    className="btn btn-primary"
                    onClick={handleStartChallenge}
                    style={{ padding: '8px 12px', fontSize: '13px', width: '100%', marginTop: '4px', gap: '8px' }}
                  >
                    <Zap size={14} style={{ color: 'var(--color-gold)' }} />
                    Comenzar Reto de ${challengeTarget} USD
                  </button>
                </div>
              </>
            ) : (() => {
              // Case B: Active Challenge View
              const remaining = Math.max(0, activeChallenge.targetProfit - activeChallenge.currentProfit);
              const progressPct = Math.min(100, Math.round((activeChallenge.currentProfit / activeChallenge.targetProfit) * 100));
              
              // Find best scan opportunity for step suggestion (score >= 60)
              const viableOpps = opportunities.filter(o => o.viability_score >= 60);
              const bestOpp = viableOpps.length > 0 ? viableOpps[0] : null;
              
              const estRoiPct = 1.5 * activeChallenge.leverage;
              const sizeRequired = (remaining * 100) / estRoiPct;
              const recommendedCapital = Math.min(activeChallenge.balance, Math.round(sizeRequired / activeChallenge.leverage));
              const finalCapital = Math.max(10, recommendedCapital);
              const estProfit = (finalCapital * activeChallenge.leverage * estRoiPct) / 100;
              
              return (
                <>
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                    <h3 className="chart-title" style={{ display: 'flex', alignItems: 'center', gap: '8px', margin: 0 }}>
                      <Trophy size={18} style={{ color: 'var(--color-gold)' }} />
                      Reto Activo: Ganar ${activeChallenge.targetProfit} USD
                    </h3>
                    <button 
                      onClick={handleCancelChallenge}
                      style={{ background: 'none', border: 'none', color: 'var(--color-short)', cursor: 'pointer', fontSize: '12px', fontWeight: 'bold' }}
                    >
                      Detener
                    </button>
                  </div>
                  
                  <div style={{ padding: '12px 14px', background: 'rgba(255,255,255,0.01)', border: '1px solid var(--border-color)', borderRadius: '10px' }}>
                    <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '12px', color: 'var(--text-secondary)', marginBottom: '6px' }}>
                      <span>Progreso del Reto:</span>
                      <strong>${activeChallenge.currentProfit.toFixed(2)} / ${activeChallenge.targetProfit.toFixed(2)} USD</strong>
                    </div>
                    <div style={{ width: '100%', height: '6px', background: 'rgba(255,255,255,0.04)', borderRadius: '3px', overflow: 'hidden', marginBottom: '8px' }}>
                      <div style={{ width: `${progressPct}%`, height: '100%', background: 'var(--color-gold)', borderRadius: '3px', transition: 'width 0.4s ease' }}></div>
                    </div>
                    
                    <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '8px', fontSize: '11px', color: 'var(--text-muted)', borderTop: '1px solid rgba(255,255,255,0.02)', paddingTop: '8px', marginTop: '4px' }}>
                      <span>Capital: <strong>${activeChallenge.balance} USD</strong></span>
                      <span>Apalancamiento: <strong>{activeChallenge.leverage}x</strong></span>
                      <span>Trades: <strong>{activeChallenge.stepsCount}</strong></span>
                      <span>Faltante: <strong style={{ color: 'var(--color-gold)' }}>${remaining.toFixed(2)} USD</strong></span>
                    </div>
                  </div>

                  <div style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
                    <span style={{ fontSize: '11px', color: 'var(--text-muted)', textTransform: 'uppercase', fontWeight: 'bold' }}>Siguiente Paso Recomendado:</span>
                    
                    {opportunities.length === 0 ? (
                      <div style={{ padding: '12px', background: 'rgba(255,255,255,0.02)', border: '1px solid var(--border-color)', borderRadius: '8px', fontSize: '12px', color: 'var(--text-muted)', fontStyle: 'italic', textAlign: 'center' }}>
                        Por favor presiona el botón <strong>"Escanear"</strong> en el panel de abajo para buscar oportunidades.
                      </div>
                    ) : !bestOpp ? (
                      <div style={{ padding: '12px', background: 'rgba(255,255,255,0.02)', border: '1px solid var(--border-color)', borderRadius: '8px', fontSize: '12px', color: 'var(--text-muted)', fontStyle: 'italic', textAlign: 'center' }}>
                        ⚠️ No se encontraron oportunidades con viabilidad ≥ 60% en este momento. Intenta presionar <strong>"Escanear"</strong> abajo en unos minutos para buscar nuevas condiciones.
                      </div>
                    ) : (
                      <div style={{ padding: '14px', background: 'rgba(139, 92, 246, 0.02)', border: '1px solid rgba(139, 92, 246, 0.15)', borderRadius: '10px', display: 'flex', flexDirection: 'column', gap: '10px' }}>
                        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                          <span style={{ fontSize: '14px', fontWeight: '800', fontFamily: 'Space Grotesk' }}>
                            {bestOpp.coin} <PinButton coin={bestOpp.coin} size={11} />
                          </span>
                          <span className={`badge ${bestOpp.direction === 'LONG' ? 'badge-long' : 'badge-short'}`} style={{ padding: '1px 5px', fontSize: '9px' }}>
                            {bestOpp.direction}
                          </span>
                        </div>
                        
                        <div style={{ display: 'flex', flexDirection: 'column', gap: '4px', fontSize: '12px', color: 'var(--text-secondary)' }}>
                          <div style={{ display: 'flex', justifyContent: 'space-between' }}>
                            <span>Viabilidad:</span>
                            <strong style={{ color: '#10b981' }}>{bestOpp.viability_score}%</strong>
                          </div>
                          <div style={{ display: 'flex', justifyContent: 'space-between' }}>
                            <span>Monto a Usar:</span>
                            <strong style={{ color: 'var(--text-primary)' }}>${finalCapital} USD</strong>
                          </div>
                          <div style={{ display: 'flex', justifyContent: 'space-between' }}>
                            <span>Precio Entrada:</span>
                            <strong style={{ color: 'var(--text-primary)' }}>{bestOpp.last_price.toLocaleString()}</strong>
                          </div>
                          <div style={{ display: 'flex', justifyContent: 'space-between', borderTop: '1px solid rgba(255,255,255,0.03)', paddingTop: '4px', marginTop: '2px' }}>
                            <span>Ganancia Estimada (TP1):</span>
                            <strong style={{ color: 'var(--color-long)' }}>+${estProfit.toFixed(2)} USD (+{estRoiPct}%)</strong>
                          </div>
                        </div>

                        <button 
                          className="btn btn-primary"
                          onClick={() => executeChallengeStep(bestOpp)}
                          style={{ padding: '6px 12px', fontSize: '12px', width: '100%', height: '30px', gap: '4px', marginTop: '4px' }}
                        >
                          <TrendingUp size={12} />
                          Ejecutar Trade de Paso
                        </button>
                      </div>
                    )}
                  </div>
                </>
              );
            })()}
          </div>

          {SHOW_TELEGRAM_CHANNEL && (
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
          )}
      </div>
    </div>

      {SHOW_TELEGRAM_CHANNEL && (
      <>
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
      </>
      )}

      {/* Scanner & Highlights Grid */}
      <div className="dashboard-bottom-grid">
        
        {/* Market Scanner Card */}
        <div className="glass-card" style={{ textAlign: 'left', display: 'flex', flexDirection: 'column', gap: '16px', gridColumn: '1 / -1' }}>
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
          ) : (() => {
            const longs = opportunities.filter((o) => o.direction === 'LONG');
            const shorts = opportunities.filter((o) => o.direction === 'SHORT');

            return (
              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(320px, 1fr))', gap: '24px', marginTop: '8px' }}>
                
                {/* Panel 1: LONG */}
                <div style={{ display: 'flex', flexDirection: 'column', gap: '12px' }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: '8px', borderBottom: '1px solid rgba(16, 185, 129, 0.15)', paddingBottom: '6px' }}>
                    <span style={{ width: '8px', height: '8px', borderRadius: '50%', background: 'var(--color-long)' }}></span>
                    <strong style={{ fontSize: '13px', textTransform: 'uppercase', color: 'var(--color-long)', letterSpacing: '0.5px' }}>Oportunidades LONG (Compras)</strong>
                    <span className="badge badge-long" style={{ fontSize: '9px', padding: '1px 5px' }}>{longs.length}</span>
                  </div>
                  
                  {longs.length === 0 ? (
                    <span style={{ fontSize: '12px', color: 'var(--text-muted)', fontStyle: 'italic', padding: '12px' }}>Sin oportunidades de compra</span>
                  ) : (
                    <div className="table-container" style={{ maxHeight: '280px', overflowY: 'auto' }}>
                      <table className="data-table">
                        <thead>
                          <tr>
                            <th>Activo</th>
                            <th>Viabilidad</th>
                            <th>Precio</th>
                            <th>Acción</th>
                          </tr>
                        </thead>
                        <tbody>
                          {longs.map((opp) => {
                            const scoreColor = opp.viability_score >= 80 
                              ? 'var(--color-long)' 
                              : opp.viability_score >= 60 
                                ? '#10b981' 
                                : opp.viability_score >= 40 
                                  ? 'var(--color-gold)' 
                                  : 'var(--color-short)';

                            return (
                              <tr key={`${opp.coin}-long`}>
                                <td>
                                  <div style={{ display: 'flex', flexDirection: 'column' }}>
                                    <div style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
                                      <strong style={{ fontFamily: 'Space Grotesk', fontSize: '14px' }}>{opp.coin}</strong>
                                      <PinButton coin={opp.coin} size={11} />
                                    </div>
                                    <span style={{ fontSize: '11px', color: 'var(--text-muted)' }}>{opp.sentiment_summary}</span>
                                    {opp.long_mode === 'observe_only' && (
                                      <span style={{ fontSize: '9px', fontWeight: 800, color: 'var(--color-gold)', letterSpacing: '0.4px' }}>SOLO OBSERVAR</span>
                                    )}
                                  </div>
                                </td>
                                <td>
                                  <div style={{ display: 'flex', flexDirection: 'column', gap: '4px', width: '70px' }}>
                                    <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '11px', fontWeight: '700' }}>
                                      <span style={{ color: scoreColor }}>{opp.viability_score}%</span>
                                    </div>
                                    <div style={{ width: '100%', height: '3px', background: 'rgba(255, 255, 255, 0.04)', borderRadius: '1.5px', overflow: 'hidden' }}>
                                      <div style={{ width: `${opp.viability_score}%`, height: '100%', background: scoreColor, borderRadius: '1.5px' }}></div>
                                    </div>
                                    {opp.validity_mins && (
                                      <span style={{ fontSize: '9px', color: 'var(--text-secondary)', display: 'flex', alignItems: 'center', gap: '2px', marginTop: '1px' }}>
                                        ⏱ {opp.validity_mins}m
                                      </span>
                                    )}
                                  </div>
                                </td>
                                <td>
                                  <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'flex-start' }}>
                                    <span style={{ fontFamily: 'Space Grotesk', fontWeight: '600', fontSize: '13.5px' }}>
                                      {opp.last_price.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 4 })}
                                    </span>
                                    <span style={{ fontSize: '10.5px', color: opp.price_change_percent >= 0 ? 'var(--color-long)' : 'var(--color-short)', fontWeight: '500' }}>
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

                {/* Panel 2: SHORT */}
                <div style={{ display: 'flex', flexDirection: 'column', gap: '12px' }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: '8px', borderBottom: '1px solid rgba(244, 63, 94, 0.15)', paddingBottom: '6px' }}>
                    <span style={{ width: '8px', height: '8px', borderRadius: '50%', background: 'var(--color-short)' }}></span>
                    <strong style={{ fontSize: '13px', textTransform: 'uppercase', color: 'var(--color-short)', letterSpacing: '0.5px' }}>Oportunidades SHORT (Ventas)</strong>
                    <span className="badge badge-short" style={{ fontSize: '9px', padding: '1px 5px' }}>{shorts.length}</span>
                  </div>
                  
                  {shorts.length === 0 ? (
                    <span style={{ fontSize: '12px', color: 'var(--text-muted)', fontStyle: 'italic', padding: '12px' }}>Sin oportunidades de venta</span>
                  ) : (
                    <div className="table-container" style={{ maxHeight: '280px', overflowY: 'auto' }}>
                      <table className="data-table">
                        <thead>
                          <tr>
                            <th>Activo</th>
                            <th>Viabilidad</th>
                            <th>Precio</th>
                            <th>Acción</th>
                          </tr>
                        </thead>
                        <tbody>
                          {shorts.map((opp) => {
                            const scoreColor = opp.viability_score >= 80 
                              ? 'var(--color-long)' 
                              : opp.viability_score >= 60 
                                ? '#10b981' 
                                : opp.viability_score >= 40 
                                  ? 'var(--color-gold)' 
                                  : 'var(--color-short)';

                            return (
                              <tr key={`${opp.coin}-short`}>
                                <td>
                                  <div style={{ display: 'flex', flexDirection: 'column' }}>
                                    <div style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
                                      <strong style={{ fontFamily: 'Space Grotesk', fontSize: '14px' }}>{opp.coin}</strong>
                                      <PinButton coin={opp.coin} size={11} />
                                    </div>
                                    <span style={{ fontSize: '11px', color: 'var(--text-muted)' }}>{opp.sentiment_summary}</span>
                                    {opp.long_mode === 'observe_only' && (
                                      <span style={{ fontSize: '9px', fontWeight: 800, color: 'var(--color-gold)', letterSpacing: '0.4px' }}>SOLO OBSERVAR</span>
                                    )}
                                  </div>
                                </td>
                                <td>
                                  <div style={{ display: 'flex', flexDirection: 'column', gap: '4px', width: '70px' }}>
                                    <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '11px', fontWeight: '700' }}>
                                      <span style={{ color: scoreColor }}>{opp.viability_score}%</span>
                                    </div>
                                    <div style={{ width: '100%', height: '3px', background: 'rgba(255, 255, 255, 0.04)', borderRadius: '1.5px', overflow: 'hidden' }}>
                                      <div style={{ width: `${opp.viability_score}%`, height: '100%', background: scoreColor, borderRadius: '1.5px' }}></div>
                                    </div>
                                    {opp.validity_mins && (
                                      <span style={{ fontSize: '9px', color: 'var(--text-secondary)', display: 'flex', alignItems: 'center', gap: '2px', marginTop: '1px' }}>
                                        ⏱ {opp.validity_mins}m
                                      </span>
                                    )}
                                  </div>
                                </td>
                                <td>
                                  <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'flex-start' }}>
                                    <span style={{ fontFamily: 'Space Grotesk', fontWeight: '600', fontSize: '13.5px' }}>
                                      {opp.last_price.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 4 })}
                                    </span>
                                    <span style={{ fontSize: '10.5px', color: opp.price_change_percent >= 0 ? 'var(--color-long)' : 'var(--color-short)', fontWeight: '500' }}>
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
              </div>
            );
          })()}
        </div>

        {SHOW_TELEGRAM_CHANNEL && (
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
        )}

      </div>

      {/* Section: Mi Historial de Trades */}
      {closedPositions.length > 0 && (
        <div className="glass-card" style={{ textAlign: 'left', marginTop: '24px' }}>
          <h3 className="chart-title" style={{ display: 'flex', alignItems: 'center', gap: '8px', marginBottom: '16px' }}>
            <Trophy size={18} style={{ color: 'var(--color-gold)' }} />
            Mi Historial de Trades Abiertos Manualmente
          </h3>
          
          <div className="table-container" style={{ maxHeight: '250px', overflowY: 'auto' }}>
            <table className="data-table">
              <thead>
                <tr>
                  <th>Activo</th>
                  <th>Sentido</th>
                  <th>Precio Entrada</th>
                  <th>Precio Salida</th>
                  <th>Tamaño</th>
                  <th>Apalancamiento</th>
                  <th>Retorno (ROI%)</th>
                  <th>PnL Realizado</th>
                </tr>
              </thead>
              <tbody>
                {closedPositions.map((p) => {
                  const original = p.originalSize ?? p.size;
                  const isProfit = (p.finalRoi ?? 0) >= 0;
                  const pnl = typeof p.finalPnl === 'number' ? p.finalPnl : (original * (p.finalRoi ?? 0)) / 100;
                  return (
                    <tr key={p.id}>
                      <td>
                        <strong style={{ fontFamily: 'Space Grotesk' }}>{p.coin}</strong>{' '}
                        <PinButton coin={p.coin} size={11} />
                      </td>
                      <td>
                        <span className={`badge ${p.direction === 'LONG' ? 'badge-long' : 'badge-short'}`} style={{ padding: '1px 5px', fontSize: '9px' }}>
                          {p.direction}
                        </span>
                      </td>
                      <td style={{ fontSize: '13px', fontFamily: 'Space Grotesk' }}>
                        {p.entryPrice.toLocaleString()}
                      </td>
                      <td style={{ fontSize: '13px', fontFamily: 'Space Grotesk' }}>
                        {p.exitPrice.toLocaleString()}
                      </td>
                      <td style={{ fontSize: '13px' }}>
                        {original} USDT
                      </td>
                      <td style={{ fontSize: '13px' }}>
                        {p.leverage}x
                      </td>
                      <td style={{ fontFamily: 'Space Grotesk', fontWeight: 'bold', color: isProfit ? 'var(--color-long)' : 'var(--color-short)' }}>
                        {(p.finalRoi ?? 0) >= 0 ? '+' : ''}{p.finalRoi}%
                      </td>
                      <td style={{ fontFamily: 'Space Grotesk', fontWeight: 'bold', color: isProfit ? 'var(--color-long)' : 'var(--color-short)' }}>
                        {pnl >= 0 ? '+' : ''}{pnl.toFixed(2)} USDT
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* Celebration Modal: Challenge Completed */}
      {showCelebrationModal && (
        <div style={{
          position: 'fixed',
          top: 0,
          left: 0,
          right: 0,
          bottom: 0,
          background: 'rgba(0, 0, 0, 0.85)',
          backdropFilter: 'blur(12px)',
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          zIndex: 10000,
          padding: '20px'
        }}>
          <div className="glass-card" style={{
            width: '100%',
            maxWidth: '450px',
            padding: '36px',
            border: '2px solid var(--color-gold)',
            display: 'flex',
            flexDirection: 'column',
            alignItems: 'center',
            textAlign: 'center',
            gap: '24px',
            boxShadow: '0 0 40px rgba(245, 158, 11, 0.25)',
            position: 'relative'
          }}>
            <div style={{ fontSize: '64px' }}>🎉</div>
            
            <div style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
              <h2 style={{ margin: 0, fontSize: '24px', fontWeight: '800', color: 'var(--color-gold)', fontFamily: 'Space Grotesk' }}>
                ¡Reto Completado!
              </h2>
              <p style={{ margin: 0, fontSize: '14px', color: 'var(--text-secondary)' }}>
                Has alcanzado exitosamente tu objetivo de rentabilidad acumulada.
              </p>
            </div>
            
            <div style={{ width: '100%', display: 'flex', flexDirection: 'column', gap: '12px', background: 'rgba(255,255,255,0.02)', padding: '16px 20px', borderRadius: '12px', border: '1px solid var(--border-color)' }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '13px' }}>
                <span style={{ color: 'var(--text-secondary)' }}>Meta Propuesta:</span>
                <strong style={{ color: 'var(--text-primary)' }}>${activeChallenge?.targetProfit} USD</strong>
              </div>
              <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '13px' }}>
                <span style={{ color: 'var(--text-secondary)' }}>Ganancia Total:</span>
                <strong style={{ color: 'var(--color-long)' }}>+${activeChallenge?.currentProfit.toFixed(2)} USD</strong>
              </div>
              <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '13px' }}>
                <span style={{ color: 'var(--text-secondary)' }}>Trades Realizados:</span>
                <strong style={{ color: 'var(--text-primary)' }}>{activeChallenge?.stepsCount} trades</strong>
              </div>
              <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '13px' }}>
                <span style={{ color: 'var(--text-secondary)' }}>Capital Inicial:</span>
                <strong style={{ color: 'var(--text-primary)' }}>${activeChallenge?.balance} USD</strong>
              </div>
            </div>

            <button 
              className="btn btn-primary"
              onClick={resetChallenge}
              style={{ width: '100%', padding: '10px 20px', fontSize: '14px', gap: '8px' }}
            >
              Comenzar un Nuevo Reto
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
