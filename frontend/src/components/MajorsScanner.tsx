import { useEffect, useState } from 'react';
import {
  getMajorsScan,
  type MajorsAssetRow,
  type MajorsCandle,
  type MajorsScanResponse,
} from '../utils/api';
import { PinButton } from '../utils/pinnedCoin';
import { SrLevelsLine } from '../utils/srLevels';
import {
  Briefcase,
  Coins,
  Flame,
  Loader2,
  RefreshCw,
  Search,
  Sparkles,
  Target,
  TrendingDown,
  TrendingUp,
  CheckCircle2,
  Zap,
} from 'lucide-react';
import { normalizePosition } from '../utils/positions';

interface MajorsScannerProps {
  onAnalyzeViability: (coin: string, direction: string) => void;
}

type CategoryTab = 'TOP' | 'CRYPTO' | 'STOCKS' | 'ALL';
type ActionFilter = 'ALL' | 'READY' | 'PULLBACK';

function formatPrice(price: number): string {
  if (!price || price <= 0) return '0.00';
  if (price < 0.01) return price.toFixed(6);
  if (price < 1) return price.toFixed(4);
  if (price < 20) return price.toFixed(3);
  return price.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

function formatVolUsd(vol: number): string {
  if (!vol || vol <= 0) return '—';
  if (vol >= 1e9) return `$${(vol / 1e9).toFixed(2)}B`;
  if (vol >= 1e6) return `$${(vol / 1e6).toFixed(1)}M`;
  if (vol >= 1e3) return `$${(vol / 1e3).toFixed(0)}K`;
  return `$${vol.toFixed(0)}`;
}

function AssetSparkline({
  candles,
  entry,
  sl,
  tp1,
}: {
  candles: MajorsCandle[];
  entry: number;
  sl: number;
  tp1: number;
}) {
  if (!candles || candles.length === 0) return null;

  const highs = candles.map((c) => c.h);
  const lows = candles.map((c) => c.l);
  const allPrices = [...highs, ...lows, entry, sl, tp1].filter((v) => v > 0);
  const maxVal = Math.max(...allPrices);
  const minVal = Math.min(...allPrices);
  const range = maxVal - minVal || 1;

  const width = 280;
  const height = 58;
  const pad = 5;
  const step = (width - pad * 2) / candles.length;
  const candleW = Math.max(2, Math.floor(step) - 3);

  const getY = (val: number) => {
    const pct = (val - minVal) / range;
    return height - pad - pct * (height - pad * 2);
  };

  return (
    <div
      style={{
        background: 'rgba(0, 0, 0, 0.25)',
        borderRadius: '8px',
        padding: '6px 8px',
        border: '1px solid rgba(255, 255, 255, 0.06)',
        marginBottom: '12px',
      }}
    >
      <div
        style={{
          display: 'flex',
          justifyContent: 'space-between',
          fontSize: '10px',
          color: 'var(--text-muted)',
          marginBottom: '3px',
          fontFamily: 'Space Grotesk',
        }}
      >
        <span>Velas 1H (últimas {candles.length}h)</span>
        <span style={{ display: 'flex', gap: '8px' }}>
          <span style={{ color: '#60a5fa' }}>── Entrada</span>
          <span style={{ color: 'var(--color-long)' }}>┄┄ TP1</span>
          <span style={{ color: 'var(--color-short)' }}>┄┄ SL</span>
        </span>
      </div>
      <svg width="100%" height={height} viewBox={`0 0 ${width} ${height}`} style={{ overflow: 'visible' }}>
        {/* Target, Entry, SL horizontal lines */}
        {tp1 > 0 && (
          <line
            x1={0}
            y1={getY(tp1)}
            x2={width}
            y2={getY(tp1)}
            stroke="var(--color-long)"
            strokeWidth="1"
            strokeDasharray="3,3"
            opacity={0.65}
          />
        )}
        {entry > 0 && (
          <line
            x1={0}
            y1={getY(entry)}
            x2={width}
            y2={getY(entry)}
            stroke="#60a5fa"
            strokeWidth="1"
            opacity={0.75}
          />
        )}
        {sl > 0 && (
          <line
            x1={0}
            y1={getY(sl)}
            x2={width}
            y2={getY(sl)}
            stroke="var(--color-short)"
            strokeWidth="1"
            strokeDasharray="3,3"
            opacity={0.65}
          />
        )}
        {candles.map((c, idx) => {
          const x = pad + idx * step;
          const openY = getY(c.o);
          const closeY = getY(c.c);
          const highY = getY(c.h);
          const lowY = getY(c.l);
          const isGreen = c.c >= c.o;
          const color = isGreen ? 'var(--color-long)' : 'var(--color-short)';
          const top = Math.min(openY, closeY);
          const barH = Math.max(1.5, Math.abs(openY - closeY));
          return (
            <g key={idx}>
              <line
                x1={x + candleW / 2}
                y1={highY}
                x2={x + candleW / 2}
                y2={lowY}
                stroke={color}
                strokeWidth="1"
              />
              <rect
                x={x}
                y={top}
                width={candleW}
                height={barH}
                fill={color}
                opacity={isGreen ? 0.85 : 0.9}
                rx="0.5"
              />
            </g>
          );
        })}
      </svg>
    </div>
  );
}

export default function MajorsScanner({ onAnalyzeViability }: MajorsScannerProps) {
  const [data, setData] = useState<MajorsScanResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [categoryTab, setCategoryTab] = useState<CategoryTab>('TOP');
  const [actionFilter, setActionFilter] = useState<ActionFilter>('ALL');
  const [customTicker, setCustomTicker] = useState('');
  const [searchingTicker, setSearchingTicker] = useState(false);
  const [trackedMsg, setTrackedMsg] = useState<string | null>(null);

  const loadData = async (force = false, extra?: string) => {
    try {
      setError(null);
      if (extra) {
        setSearchingTicker(true);
      } else if (force) {
        setRefreshing(true);
      } else if (!data) {
        setLoading(true);
      }
      const res = await getMajorsScan(force, extra);
      setData(res);
      if (extra) {
        setCategoryTab('ALL');
      }
    } catch (e: any) {
      setError(e.message || 'No se pudo cargar el radar de Majors y Acciones Tokenizadas');
    } finally {
      setLoading(false);
      setRefreshing(false);
      setSearchingTicker(false);
    }
  };

  useEffect(() => {
    loadData(false);
    const id = setInterval(() => loadData(false), 60000);
    return () => clearInterval(id);
  }, []);

  const handleCustomSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    const clean = customTicker.trim().toUpperCase();
    if (!clean) return;
    loadData(true, clean);
  };

  const handleTrackPosition = (row: MajorsAssetRow) => {
    const saved = localStorage.getItem('my_active_positions');
    const activeList = saved ? JSON.parse(saved) : [];
    const levNum = parseInt(row.suggested_leverage.replace(/[^\d]/g, ''), 10) || 5;

    const newPos = normalizePosition({
      id: `major-${row.coin}-${Date.now()}`,
      coin: row.coin,
      direction: row.direction,
      entryPrice: row.planned_entry,
      size: 100,
      leverage: levNum,
      tp1: row.tp1,
      tp2: row.tp2,
      tp3: row.tp3,
      sl: row.sl,
      openedAt: new Date().toISOString(),
    });

    const updated = [newPos, ...activeList];
    localStorage.setItem('my_active_positions', JSON.stringify(updated));
    window.dispatchEvent(new Event('positions_updated'));
    setTrackedMsg(
      `Posición ${row.direction} en ${row.coin} (${row.order_type} @ $${formatPrice(row.planned_entry)}) agregada al Panel de Control.`
    );
    setTimeout(() => setTrackedMsg(null), 4500);
  };

  const allItems = data?.items || [];

  const filteredItems = allItems.filter((item) => {
    if (categoryTab === 'TOP') {
      const isTopSetup =
        (item.action_state === 'READY_MARKET' || item.action_state === 'WAIT_PULLBACK') &&
        item.score >= 64;
      const isCoreThree = ['BTC', 'ETH', 'SOL', 'NVDA', 'TSLA', 'MSTR'].includes(item.coin);
      if (!isTopSetup && !isCoreThree) return false;
    } else if (categoryTab === 'CRYPTO') {
      if (item.category !== 'CRYPTO_MAJOR') return false;
    } else if (categoryTab === 'STOCKS') {
      if (item.category !== 'TOKENIZED_STOCK') return false;
    }

    if (actionFilter === 'READY' && item.action_state !== 'READY_MARKET') return false;
    if (actionFilter === 'PULLBACK' && item.action_state !== 'WAIT_PULLBACK') return false;

    return true;
  });

  const readyCount = allItems.filter((i) => i.action_state === 'READY_MARKET').length;
  const pullbackCount = allItems.filter((i) => i.action_state === 'WAIT_PULLBACK').length;
  const coreCryptos = allItems.filter((i) => ['BTC', 'ETH', 'SOL'].includes(i.coin));

  return (
    <div>
      {/* Header */}
      <div
        style={{
          display: 'flex',
          justifyContent: 'space-between',
          alignItems: 'flex-start',
          flexWrap: 'wrap',
          gap: '12px',
          marginBottom: '16px',
        }}
      >
        <div>
          <h1 className="page-title" style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
            <Sparkles size={26} style={{ color: 'var(--color-gold)' }} />
            <span>Majors Cripto & Acciones Tokenizadas</span>
          </h1>
          <p className="page-subtitle" style={{ margin: 0 }}>
             Planes operativos con niveles exactos de Entrada (Mercado vs Pullback Límite), Stop Loss y Take Profits
            para <strong>BTC, ETH, SOL, líderes de narrativa</strong> y <strong>Acciones Tokenizadas (NVDAx, TSLAx, MSTRx, SPYx...)</strong>.
          </p>
        </div>

        <div style={{ display: 'flex', gap: '8px', alignItems: 'center', flexWrap: 'wrap' }}>
          <form onSubmit={handleCustomSubmit} style={{ display: 'flex', gap: '6px' }}>
            <input
              type="text"
              value={customTicker}
              onChange={(e) => setCustomTicker(e.target.value.toUpperCase())}
              placeholder="Ej: NFLX, HOOD, ADA..."
              style={{
                padding: '7px 12px',
                borderRadius: '8px',
                border: '1px solid var(--border-color)',
                background: 'rgba(255,255,255,0.04)',
                color: 'var(--text-primary)',
                fontSize: '12px',
                width: '165px',
              }}
            />
            <button
              type="submit"
              disabled={searchingTicker}
              style={{
                padding: '7px 12px',
                borderRadius: '8px',
                border: '1px solid rgba(59, 130, 246, 0.4)',
                background: 'rgba(59, 130, 246, 0.15)',
                color: '#60a5fa',
                fontSize: '12px',
                fontWeight: 700,
                cursor: 'pointer',
                display: 'flex',
                alignItems: 'center',
                gap: '5px',
              }}
            >
              {searchingTicker ? <Loader2 size={13} className="spin" /> : <Search size={13} />}
              Analizar
            </button>
          </form>

          <button
            onClick={() => loadData(true)}
            disabled={refreshing || loading}
            style={{
              padding: '7px 12px',
              borderRadius: '8px',
              border: '1px solid var(--border-color)',
              background: 'rgba(255,255,255,0.05)',
              color: 'var(--text-primary)',
              fontSize: '12px',
              fontWeight: 700,
              cursor: 'pointer',
              display: 'flex',
              alignItems: 'center',
              gap: '6px',
            }}
          >
            <RefreshCw size={13} className={refreshing ? 'spin' : ''} />
            {refreshing ? 'Actualizando...' : 'Refrescar'}
          </button>
        </div>
      </div>

      {trackedMsg && (
        <div
          className="glass-card"
          style={{
            padding: '10px 14px',
            marginBottom: '14px',
            border: '1px solid rgba(16, 185, 129, 0.45)',
            background: 'rgba(16, 185, 129, 0.12)',
            color: 'var(--color-long)',
            fontSize: '13px',
            fontWeight: 700,
            display: 'flex',
            alignItems: 'center',
            gap: '8px',
          }}
        >
          <CheckCircle2 size={16} />
          <span>{trackedMsg}</span>
        </div>
      )}

      {/* Quick Core 3 Strip (BTC, ETH, SOL) */}
      {coreCryptos.length > 0 && (
        <div
          style={{
            display: 'grid',
            gridTemplateColumns: 'repeat(auto-fit, minmax(260px, 1fr))',
            gap: '12px',
            marginBottom: '18px',
          }}
        >
          {['BTC', 'ETH', 'SOL'].map((sym) => {
            const item = coreCryptos.find((c) => c.coin === sym);
            if (!item) return null;
            const isLong = item.direction === 'LONG';
            const isReady = item.action_state === 'READY_MARKET';
            const isPullback = item.action_state === 'WAIT_PULLBACK';
            return (
              <div
                key={item.coin}
                className="glass-card"
                style={{
                  padding: '12px 14px',
                  border: isReady
                    ? '1px solid rgba(16, 185, 129, 0.45)'
                    : isPullback
                    ? '1px solid rgba(245, 158, 11, 0.4)'
                    : '1px solid var(--border-color)',
                  background: 'linear-gradient(135deg, rgba(255,255,255,0.03), rgba(0,0,0,0.2))',
                }}
              >
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                    <span style={{ fontWeight: 800, fontSize: '16px', fontFamily: 'Space Grotesk' }}>
                      {item.coin}
                    </span>
                    <span style={{ fontSize: '12px', color: 'var(--text-muted)' }}>
                      ${formatPrice(item.last_price)}
                    </span>
                    <span
                      style={{
                        fontSize: '11px',
                        fontWeight: 700,
                        color: item.price_change_percent >= 0 ? 'var(--color-long)' : 'var(--color-short)',
                      }}
                    >
                      {item.price_change_percent >= 0 ? '+' : ''}
                      {item.price_change_percent}%
                    </span>
                  </div>
                  <span
                    style={{
                      padding: '2px 8px',
                      borderRadius: '999px',
                      fontSize: '11px',
                      fontWeight: 800,
                      background: isLong ? 'rgba(16, 185, 129, 0.16)' : 'rgba(239, 68, 68, 0.16)',
                      color: isLong ? 'var(--color-long)' : 'var(--color-short)',
                    }}
                  >
                    {item.direction} · {item.score}%
                  </span>
                </div>
                <div
                  style={{
                    marginTop: '8px',
                    fontSize: '11px',
                    display: 'flex',
                    justifyContent: 'space-between',
                    color: 'var(--text-secondary)',
                  }}
                >
                  <span>
                    {item.order_type === 'LIMIT' ? '⏳ Límite:' : '🟢 Entrada:'}{' '}
                    <strong style={{ color: 'var(--text-primary)' }}>${formatPrice(item.planned_entry)}</strong>
                  </span>
                  <span>
                    TP2: <strong style={{ color: 'var(--color-long)' }}>${formatPrice(item.tp2)}</strong>
                  </span>
                  <span>
                    SL: <strong style={{ color: 'var(--color-short)' }}>${formatPrice(item.sl)}</strong>
                  </span>
                </div>
              </div>
            );
          })}
        </div>
      )}

      {/* Filter Bar */}
      <div
        className="glass-card"
        style={{
          padding: '12px 16px',
          marginBottom: '18px',
          display: 'flex',
          justifyContent: 'space-between',
          alignItems: 'center',
          flexWrap: 'wrap',
          gap: '12px',
        }}
      >
        <div style={{ display: 'flex', gap: '8px', flexWrap: 'wrap' }}>
          <button
            onClick={() => setCategoryTab('TOP')}
            style={{
              padding: '7px 13px',
              borderRadius: '8px',
              border: categoryTab === 'TOP' ? '1px solid var(--color-gold)' : '1px solid var(--border-color)',
              background: categoryTab === 'TOP' ? 'rgba(245, 158, 11, 0.16)' : 'rgba(255,255,255,0.02)',
              color: categoryTab === 'TOP' ? 'var(--color-gold)' : 'var(--text-secondary)',
              fontSize: '12px',
              fontWeight: 700,
              cursor: 'pointer',
              display: 'flex',
              alignItems: 'center',
              gap: '6px',
            }}
          >
            <Flame size={14} />
            Mejores Setups ({data?.top_picks_count ?? 0})
          </button>

          <button
            onClick={() => setCategoryTab('CRYPTO')}
            style={{
              padding: '7px 13px',
              borderRadius: '8px',
              border: categoryTab === 'CRYPTO' ? '1px solid var(--color-long)' : '1px solid var(--border-color)',
              background: categoryTab === 'CRYPTO' ? 'rgba(16, 185, 129, 0.15)' : 'rgba(255,255,255,0.02)',
              color: categoryTab === 'CRYPTO' ? 'var(--color-long)' : 'var(--text-secondary)',
              fontSize: '12px',
              fontWeight: 700,
              cursor: 'pointer',
              display: 'flex',
              alignItems: 'center',
              gap: '6px',
            }}
          >
            <Coins size={14} />
            Cripto Majors ({data?.crypto_count ?? 0})
          </button>

          <button
            onClick={() => setCategoryTab('STOCKS')}
            style={{
              padding: '7px 13px',
              borderRadius: '8px',
              border: categoryTab === 'STOCKS' ? '1px solid #60a5fa' : '1px solid var(--border-color)',
              background: categoryTab === 'STOCKS' ? 'rgba(59, 130, 246, 0.16)' : 'rgba(255,255,255,0.02)',
              color: categoryTab === 'STOCKS' ? '#60a5fa' : 'var(--text-secondary)',
              fontSize: '12px',
              fontWeight: 700,
              cursor: 'pointer',
              display: 'flex',
              alignItems: 'center',
              gap: '6px',
            }}
          >
            <Briefcase size={14} />
            Acciones Tokenizadas ({data?.stocks_count ?? 0})
          </button>

          <button
            onClick={() => setCategoryTab('ALL')}
            style={{
              padding: '7px 13px',
              borderRadius: '8px',
              border: categoryTab === 'ALL' ? '1px solid var(--text-primary)' : '1px solid var(--border-color)',
              background: categoryTab === 'ALL' ? 'rgba(255,255,255,0.1)' : 'rgba(255,255,255,0.02)',
              color: categoryTab === 'ALL' ? 'var(--text-primary)' : 'var(--text-secondary)',
              fontSize: '12px',
              fontWeight: 700,
              cursor: 'pointer',
            }}
          >
            Todos ({data?.total_count ?? 0})
          </button>
        </div>

        {/* Execution stage filter */}
        <div style={{ display: 'flex', gap: '6px', alignItems: 'center', flexWrap: 'wrap' }}>
          <span style={{ fontSize: '11px', color: 'var(--text-muted)', marginRight: '4px' }}>Momento de entrada:</span>
          <button
            onClick={() => setActionFilter('ALL')}
            style={{
              padding: '5px 10px',
              borderRadius: '6px',
              fontSize: '11px',
              fontWeight: 700,
              cursor: 'pointer',
              border: actionFilter === 'ALL' ? '1px solid var(--text-primary)' : '1px solid var(--border-color)',
              background: actionFilter === 'ALL' ? 'rgba(255,255,255,0.08)' : 'transparent',
              color: 'var(--text-primary)',
            }}
          >
            Todos
          </button>
          <button
            onClick={() => setActionFilter('READY')}
            style={{
              padding: '5px 10px',
              borderRadius: '6px',
              fontSize: '11px',
              fontWeight: 700,
              cursor: 'pointer',
              border: actionFilter === 'READY' ? '1px solid var(--color-long)' : '1px solid var(--border-color)',
              background: actionFilter === 'READY' ? 'rgba(16, 185, 129, 0.15)' : 'transparent',
              color: 'var(--color-long)',
            }}
          >
            🟢 En Zona ({readyCount})
          </button>
          <button
            onClick={() => setActionFilter('PULLBACK')}
            style={{
              padding: '5px 10px',
              borderRadius: '6px',
              fontSize: '11px',
              fontWeight: 700,
              cursor: 'pointer',
              border: actionFilter === 'PULLBACK' ? '1px solid var(--color-gold)' : '1px solid var(--border-color)',
              background: actionFilter === 'PULLBACK' ? 'rgba(245, 158, 11, 0.15)' : 'transparent',
              color: 'var(--color-gold)',
            }}
          >
            🟡 Orden Límite ({pullbackCount})
          </button>
        </div>
      </div>

      {loading && (
        <div className="glass-card" style={{ padding: '48px', textAlign: 'center' }}>
          <Loader2 size={28} className="spin" style={{ color: 'var(--color-gold)', marginBottom: '10px' }} />
          <div style={{ fontSize: '14px', fontWeight: 600 }}>
            Calculando estructuras multitemporales, SAR, flujo y niveles de entrada para Cripto Majors y Acciones Tokenizadas...
          </div>
        </div>
      )}

      {error && (
        <div
          className="glass-card"
          style={{
            padding: '16px',
            marginBottom: '16px',
            border: '1px solid rgba(239, 68, 68, 0.4)',
            color: 'var(--color-short)',
          }}
        >
          {error}
        </div>
      )}

      {!loading && filteredItems.length === 0 && (
        <div className="glass-card" style={{ padding: '32px', textAlign: 'center', color: 'var(--text-secondary)' }}>
          No hay activos que coincidan con este filtro en este momento. Prueba cambiando a <strong>Todos</strong>.
        </div>
      )}

      {/* Cards Grid */}
      {!loading && filteredItems.length > 0 && (
        <div
          style={{
            display: 'grid',
            gridTemplateColumns: 'repeat(auto-fill, minmax(360px, 1fr))',
            gap: '16px',
          }}
        >
          {filteredItems.map((row) => {
            const isLong = row.direction === 'LONG';
            const isStock = row.category === 'TOKENIZED_STOCK';
            const isReady = row.action_state === 'READY_MARKET';
            const isPullback = row.action_state === 'WAIT_PULLBACK';

            const borderColor = isReady
              ? isLong
                ? 'rgba(16, 185, 129, 0.48)'
                : 'rgba(239, 68, 68, 0.48)'
              : isPullback
              ? 'rgba(245, 158, 11, 0.42)'
              : 'var(--border-color)';

            return (
              <div
                key={row.coin}
                className="glass-card"
                style={{
                  padding: '16px',
                  border: `1px solid ${borderColor}`,
                  display: 'flex',
                  flexDirection: 'column',
                  justifyContent: 'space-between',
                }}
              >
                <div>
                  {/* Card Top Header */}
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: '8px' }}>
                    <div>
                      <div style={{ display: 'flex', alignItems: 'center', gap: '8px', flexWrap: 'wrap' }}>
                        <span style={{ fontSize: '20px', fontWeight: 800, fontFamily: 'Space Grotesk' }}>
                          {row.coin}
                        </span>
                        <PinButton coin={row.coin} />
                        <span
                          style={{
                            fontSize: '10px',
                            fontWeight: 700,
                            padding: '2px 7px',
                            borderRadius: '4px',
                            background: isStock ? 'rgba(59, 130, 246, 0.16)' : 'rgba(16, 185, 129, 0.14)',
                            color: isStock ? '#60a5fa' : 'var(--color-long)',
                            border: isStock ? '1px solid rgba(59, 130, 246, 0.35)' : '1px solid rgba(16, 185, 129, 0.3)',
                          }}
                        >
                          {isStock ? `RWA · ${row.token_ticker}` : 'CRYPTO MAJOR'}
                        </span>
                        <span style={{ fontSize: '12px', color: 'var(--text-secondary)', fontWeight: 600 }}>
                          {row.name}
                        </span>
                      </div>
                      <div style={{ fontSize: '11px', color: 'var(--text-muted)', marginTop: '2px' }}>
                        {row.sector}
                        {isStock && (
                          <span style={{ marginLeft: '6px', color: row.market_state === 'REGULAR' ? 'var(--color-long)' : 'var(--color-gold)' }}>
                            • {row.market_state === 'REGULAR' ? 'NYSE/Nasdaq Abierto' : 'After-Hours / 24h On-Chain'}
                          </span>
                        )}
                      </div>
                      <SrLevelsLine levels={row.sr_levels} side={row.direction} />
                    </div>

                    {/* Direction + Score Pill */}
                    <div style={{ textAlign: 'right' }}>
                      <div
                        style={{
                          display: 'inline-flex',
                          alignItems: 'center',
                          gap: '5px',
                          padding: '4px 10px',
                          borderRadius: '999px',
                          fontWeight: 800,
                          fontSize: '12px',
                          background: isLong ? 'rgba(16, 185, 129, 0.18)' : 'rgba(239, 68, 68, 0.18)',
                          color: isLong ? 'var(--color-long)' : 'var(--color-short)',
                          border: `1px solid ${isLong ? 'rgba(16, 185, 129, 0.4)' : 'rgba(239, 68, 68, 0.4)'}`,
                        }}
                      >
                        {isLong ? <TrendingUp size={14} /> : <TrendingDown size={14} />}
                        {row.direction} · {row.score}%
                      </div>
                      <div style={{ marginTop: '4px', fontSize: '14px', fontWeight: 700, fontFamily: 'Space Grotesk' }}>
                        ${formatPrice(row.last_price)}{' '}
                        <span
                          style={{
                            fontSize: '11px',
                            color: row.price_change_percent >= 0 ? 'var(--color-long)' : 'var(--color-short)',
                          }}
                        >
                          ({row.price_change_percent >= 0 ? '+' : ''}
                          {row.price_change_percent}%)
                        </span>
                      </div>
                    </div>
                  </div>

                  {/* Stage & Setup Banner */}
                  <div
                    style={{
                      marginTop: '10px',
                      marginBottom: '10px',
                      padding: '7px 10px',
                      borderRadius: '8px',
                      display: 'flex',
                      justifyContent: 'space-between',
                      alignItems: 'center',
                      flexWrap: 'wrap',
                      gap: '6px',
                      background: isReady
                        ? 'rgba(16, 185, 129, 0.12)'
                        : isPullback
                        ? 'rgba(245, 158, 11, 0.12)'
                        : 'rgba(255, 255, 255, 0.04)',
                      border: isReady
                        ? '1px solid rgba(16, 185, 129, 0.35)'
                        : isPullback
                        ? '1px solid rgba(245, 158, 11, 0.35)'
                        : '1px solid rgba(255, 255, 255, 0.08)',
                    }}
                  >
                    <span
                      style={{
                        fontSize: '11px',
                        fontWeight: 800,
                        color: isReady ? 'var(--color-long)' : isPullback ? 'var(--color-gold)' : 'var(--text-secondary)',
                      }}
                    >
                      {row.action_label}
                    </span>
                    <span
                      style={{
                        fontSize: '11px',
                        fontWeight: 700,
                        color: 'var(--text-primary)',
                        background: 'rgba(0,0,0,0.25)',
                        padding: '2px 8px',
                        borderRadius: '999px',
                      }}
                    >
                      {row.setup_tag}
                    </span>
                  </div>

                  {/* Sparkline Candlestick with Entry, TP1, SL */}
                  <AssetSparkline
                    candles={row.sparkline}
                    entry={row.planned_entry}
                    sl={row.sl}
                    tp1={row.tp1}
                  />

                  {/* Actionable Trade Levels Box */}
                  <div
                    style={{
                      background: 'rgba(255, 255, 255, 0.025)',
                      border: '1px solid rgba(255, 255, 255, 0.07)',
                      borderRadius: '10px',
                      padding: '10px 12px',
                      marginBottom: '12px',
                    }}
                  >
                    <div
                      style={{
                        display: 'flex',
                        justifyContent: 'space-between',
                        alignItems: 'center',
                        marginBottom: '8px',
                        paddingBottom: '6px',
                        borderBottom: '1px solid rgba(255,255,255,0.06)',
                      }}
                    >
                      <span style={{ fontSize: '11px', color: 'var(--text-secondary)', fontWeight: 700 }}>
                        {row.order_type === 'LIMIT' ? (
                          <>
                            ORDEN <strong style={{ color: 'var(--color-gold)' }}>LIMIT ({row.snap_to})</strong>
                          </>
                        ) : (
                          <>
                            ORDEN <strong style={{ color: 'var(--color-long)' }}>MARKET / EN ZONA</strong>
                          </>
                        )}
                      </span>
                      <span style={{ fontSize: '11px', color: 'var(--text-muted)' }}>
                        Lev sugerido: <strong style={{ color: 'var(--text-primary)' }}>{row.suggested_leverage}</strong>
                      </span>
                    </div>

                    <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, 1fr)', gap: '8px', fontSize: '12px' }}>
                      <div>
                        <div style={{ fontSize: '10px', color: 'var(--text-muted)' }}>
                          Entrada {row.wait_pct > 0.15 ? `(-${row.wait_pct}%)` : ''}
                        </div>
                        <div style={{ fontWeight: 800, color: '#60a5fa', fontFamily: 'Space Grotesk' }}>
                          ${formatPrice(row.planned_entry)}
                        </div>
                        <div style={{ fontSize: '10px', color: 'var(--text-muted)' }}>
                          Zona: {formatPrice(row.entry_min)}–{formatPrice(row.entry_max)}
                        </div>
                      </div>

                      <div>
                        <div style={{ fontSize: '10px', color: 'var(--text-muted)' }}>
                          Stop Loss (-{row.risk_pct}%)
                        </div>
                        <div style={{ fontWeight: 800, color: 'var(--color-short)', fontFamily: 'Space Grotesk' }}>
                          ${formatPrice(row.sl)}
                        </div>
                        <div style={{ fontSize: '10px', color: 'var(--text-muted)' }}>
                          Invalidación ATR
                        </div>
                      </div>

                      <div>
                        <div style={{ fontSize: '10px', color: 'var(--text-muted)' }}>
                          TP2 (+{row.reward_pct}% · 2.2R)
                        </div>
                        <div style={{ fontWeight: 800, color: 'var(--color-long)', fontFamily: 'Space Grotesk' }}>
                          ${formatPrice(row.tp2)}
                        </div>
                        <div style={{ fontSize: '10px', color: 'var(--text-muted)' }}>
                          TP1: ${formatPrice(row.tp1)} · TP3: ${formatPrice(row.tp3)}
                        </div>
                      </div>
                    </div>
                  </div>

                  {/* Technical Badges */}
                  <div
                    style={{
                      display: 'flex',
                      flexWrap: 'wrap',
                      gap: '6px',
                      marginBottom: '10px',
                      fontSize: '11px',
                    }}
                  >
                    <span
                      style={{
                        padding: '3px 7px',
                        borderRadius: '6px',
                        background: 'rgba(255,255,255,0.04)',
                        color: 'var(--text-secondary)',
                      }}
                    >
                      15m/1h/4h:{' '}
                      <strong style={{ color: 'var(--text-primary)' }}>
                        {row.tf_15m_trend === 'BULLISH' ? '🟢' : '🔴'}/
                        {row.tf_1h_trend === 'BULLISH' ? '🟢' : row.tf_1h_trend === 'BEARISH' ? '🔴' : '⚪'}/
                        {row.tf_4h_trend === 'BULLISH' ? '🟢' : '🔴'}
                      </strong>
                    </span>

                    <span
                      style={{
                        padding: '3px 7px',
                        borderRadius: '6px',
                        background: 'rgba(255,255,255,0.04)',
                        color: 'var(--text-secondary)',
                      }}
                    >
                      RSI 15m/1h:{' '}
                      <strong style={{ color: 'var(--text-primary)' }}>
                        {row.rsi_15m} / {row.rsi_1h}
                      </strong>
                    </span>

                    {row.sar_state && row.sar_state !== 'NONE' && (
                      <span
                        style={{
                          padding: '3px 7px',
                          borderRadius: '6px',
                          background: row.sar_state.startsWith('TRIPLE')
                            ? 'rgba(16, 185, 129, 0.16)'
                            : 'rgba(255,255,255,0.04)',
                          color: row.sar_state.startsWith('TRIPLE') ? 'var(--color-long)' : 'var(--text-secondary)',
                          fontWeight: row.sar_state.startsWith('TRIPLE') ? 700 : 500,
                        }}
                      >
                        SAR: {row.sar_state.replace('_', ' ')}
                      </span>
                    )}

                    <span
                      style={{
                        padding: '3px 7px',
                        borderRadius: '6px',
                        background: 'rgba(255,255,255,0.04)',
                        color: 'var(--text-secondary)',
                      }}
                    >
                      Vol 24h: <strong style={{ color: 'var(--text-primary)' }}>{formatVolUsd(row.quote_volume)}</strong>
                    </span>
                  </div>

                  {/* Reasons / Thesis */}
                  <ul
                    style={{
                      margin: '0 0 14px 0',
                      paddingLeft: '16px',
                      fontSize: '12px',
                      color: 'var(--text-secondary)',
                      lineHeight: 1.45,
                    }}
                  >
                    {row.reasons.map((r, i) => (
                      <li key={i} style={{ marginBottom: '4px' }}>
                        {r}
                      </li>
                    ))}
                  </ul>
                </div>

                {/* Action Buttons */}
                <div style={{ display: 'flex', gap: '8px', marginTop: 'auto' }}>
                  <button
                    onClick={() => handleTrackPosition(row)}
                    style={{
                      flex: 1,
                      padding: '8px 10px',
                      borderRadius: '8px',
                      border: '1px solid rgba(16, 185, 129, 0.4)',
                      background: 'rgba(16, 185, 129, 0.14)',
                      color: 'var(--color-long)',
                      fontSize: '12px',
                      fontWeight: 700,
                      cursor: 'pointer',
                      display: 'flex',
                      alignItems: 'center',
                      justifyContent: 'center',
                      gap: '6px',
                    }}
                  >
                    <Target size={14} />
                    Seguir Operación
                  </button>

                  <button
                    onClick={() => onAnalyzeViability(row.coin, row.direction)}
                    style={{
                      flex: 1,
                      padding: '8px 10px',
                      borderRadius: '8px',
                      border: '1px solid var(--border-color)',
                      background: 'rgba(255, 255, 255, 0.05)',
                      color: 'var(--text-primary)',
                      fontSize: '12px',
                      fontWeight: 700,
                      cursor: 'pointer',
                      display: 'flex',
                      alignItems: 'center',
                      justifyContent: 'center',
                      gap: '6px',
                    }}
                  >
                    <Zap size={14} style={{ color: 'var(--color-gold)' }} />
                    Viabilidad Completa
                  </button>
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
