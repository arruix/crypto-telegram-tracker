import { useEffect, useMemo, useState } from 'react';
import { getAlphaScan } from '../utils/api';
import type { AlphaScan, AlphaScanRow, AlphaState } from '../utils/api';
import { ChevronDown, ChevronUp, Gem, Loader2, RefreshCw, ShieldAlert, Zap } from 'lucide-react';
import { PinButton } from '../utils/pinnedCoin';
import { SrLevelsLine } from '../utils/srLevels';

interface AlphaScannerProps {
  onAnalyzeViability?: (coin: string, direction: string) => void;
}

type FilterId = 'all' | 'impulso' | 'vigilar' | 'estirado' | 'debil' | 'futures';

export function formatUsd(n: number): string {
  if (n >= 1e9) return `$${(n / 1e9).toFixed(2)}B`;
  if (n >= 1e6) return `$${(n / 1e6).toFixed(1)}M`;
  if (n >= 1e3) return `$${(n / 1e3).toFixed(0)}K`;
  return `$${n.toFixed(0)}`;
}

export function formatPrice(n: number | null): string {
  if (n == null) return '—';
  if (n >= 1000) return n.toFixed(2);
  if (n >= 1) return n.toFixed(4);
  return n.toPrecision(4);
}

export function pct(n: number): string {
  return `${n >= 0 ? '+' : ''}${n.toFixed(2)}%`;
}

export const STATES: Record<AlphaState, { label: string; tone: string }> = {
  IMPULSO: { label: 'Impulso', tone: 'var(--color-long)' },
  VIGILAR: { label: 'Vigilar', tone: 'var(--color-info)' },
  ESTIRADO: { label: 'Estirado', tone: 'var(--color-gold)' },
  DEBIL: { label: 'Débil', tone: 'var(--color-short)' },
};

export const BTC_COPY: Record<AlphaScan['btc_regime'], string> = {
  RISK_ON: 'BTC empujando',
  RISK_OFF: 'BTC arrastrando',
  MIXED: 'BTC mixto',
};

export default function AlphaScanner({ onAnalyzeViability }: AlphaScannerProps) {
  const [data, setData] = useState<AlphaScan | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [filter, setFilter] = useState<FilterId>('all');
  const [query, setQuery] = useState('');

  const load = async () => {
    setLoading(true);
    try {
      const scan = await getAlphaScan();
      setData(scan);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'No se pudo escanear Binance Alpha');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    load();
    const refresh = setInterval(load, 120000);
    return () => clearInterval(refresh);
  }, []);

  const items = data?.items ?? [];
  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    return items.filter((r) => {
      if (q && !r.coin.toLowerCase().includes(q) && !r.name.toLowerCase().includes(q)) return false;
      if (filter === 'all') return true;
      if (filter === 'futures') return Boolean(r.perp_symbol);
      return r.state.toLowerCase() === filter;
    });
  }, [items, filter, query]);

  const impulse = items.filter((r) => r.state === 'IMPULSO').length;
  const watch = items.filter((r) => r.state === 'VIGILAR').length;
  const stretched = items.filter((r) => r.state === 'ESTIRADO').length;
  const inflated = items.filter((r) => r.inflated_volume).length;

  return (
    <div>
      <h1 className="page-title">Binance Alpha</h1>
      <p className="page-subtitle">
        Tokens de Alpha con al menos $500K de volumen 24h y $200K de liquidez, analizados en velas de 1h.
        Alpha es compra al contado, así que el puntaje mide qué tan buena está la entrada. Funding y
        Open Interest aparecen solo cuando el token también tiene futuros.
      </p>

      <div style={{ display: 'flex', alignItems: 'center', gap: '10px', marginBottom: '18px', color: 'var(--text-muted)', fontSize: '12px' }}>
        {loading ? (
          <Loader2 size={14} style={{ animation: 'spin 1s linear infinite' }} />
        ) : (
          <button type="button" onClick={load} title="Actualizar" style={{ background: 'none', border: 'none', color: 'inherit', cursor: 'pointer', padding: 0, display: 'inline-flex' }}>
            <RefreshCw size={14} />
          </button>
        )}
        <span>
          {data
            ? `${data.count} líquidos · ${items.length} con velas útiles de ${data.scanned} · ${BTC_COPY[data.btc_regime] ?? 'BTC mixto'} · cache 2 min`
            : 'Leyendo universo Binance Alpha…'}
        </span>
      </div>

      {error && (
        <div className="glass-card" style={{ padding: '16px 20px', marginBottom: '16px', color: 'var(--color-short)' }}>
          {error}
        </div>
      )}

      <div className="metrics-grid" style={{ marginBottom: '20px' }}>
        <div className="glass-card metric-card">
          <div className="metric-header">
            <span className="metric-title">Con impulso</span>
            <div className="metric-icon-box">
              <Gem size={18} style={{ color: 'var(--color-long)' }} />
            </div>
          </div>
          <div className="metric-value">{impulse}</div>
          <div className="metric-footer">{watch} para vigilar</div>
        </div>
        <div className="glass-card metric-card">
          <div className="metric-header">
            <span className="metric-title">Estirados</span>
            <div className="metric-icon-box">
              <ShieldAlert size={18} style={{ color: 'var(--color-gold)' }} />
            </div>
          </div>
          <div className="metric-value">{stretched}</div>
          <div className="metric-footer">{inflated} con volumen inflado</div>
        </div>
      </div>

      <div style={{ display: 'flex', gap: '8px', flexWrap: 'wrap', marginBottom: '16px', alignItems: 'center' }}>
        {([
          { id: 'all' as const, label: 'Todos' },
          { id: 'impulso' as const, label: 'Impulso' },
          { id: 'vigilar' as const, label: 'Vigilar' },
          { id: 'estirado' as const, label: 'Estirados' },
          { id: 'debil' as const, label: 'Débiles' },
          { id: 'futures' as const, label: 'Con futuros' },
        ]).map((chip) => (
          <button
            key={chip.id}
            type="button"
            onClick={() => setFilter(chip.id)}
            style={{
              padding: '6px 12px',
              borderRadius: '999px',
              border: filter === chip.id ? '1px solid var(--color-gold)' : '1px solid var(--border-color)',
              background: filter === chip.id ? 'rgba(245, 158, 11, 0.12)' : 'rgba(255,255,255,0.02)',
              color: filter === chip.id ? 'var(--color-gold)' : 'var(--text-secondary)',
              fontSize: '12px',
              fontWeight: 600,
              cursor: 'pointer',
            }}
          >
            {chip.label}
          </button>
        ))}
        <input
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="Buscar token…"
          style={{
            marginLeft: 'auto',
            padding: '6px 10px',
            borderRadius: '8px',
            border: '1px solid var(--border-color)',
            background: 'rgba(255,255,255,0.03)',
            color: 'var(--text-primary)',
            fontSize: '12px',
            width: '160px',
          }}
        />
      </div>

      {!loading && !error && filtered.length === 0 && (
        <div className="glass-card" style={{ padding: '20px 22px', color: 'var(--text-muted)' }}>
          No hay tokens de Alpha que coincidan con este filtro.
        </div>
      )}

      <div style={{ display: 'flex', flexDirection: 'column', gap: '10px' }}>
        {filtered.map((row) => (
          <AlphaCard key={row.symbol} row={row} onAnalyze={onAnalyzeViability} />
        ))}
      </div>
    </div>
  );
}

function AlphaCard({ row, onAnalyze }: { row: AlphaScanRow; onAnalyze?: (coin: string, direction: string) => void }) {
  const [open, setOpen] = useState(false);
  const state = STATES[row.state];
  const bearish = row.trend === 'BAJISTA';
  const srSide = bearish ? (row.perp_coin ? 'SHORT' : undefined) : 'LONG';

  return (
    <div
      style={{
        padding: '14px 16px',
        borderRadius: '12px',
        border: row.state === 'IMPULSO' ? '1px solid rgba(16, 185, 129, 0.35)' : '1px solid var(--border-color)',
        background: 'rgba(255,255,255,0.02)',
      }}
    >
      <div
        role="button"
        tabIndex={0}
        aria-expanded={open}
        onClick={() => setOpen((o) => !o)}
        onKeyDown={(e) => {
          if (e.target === e.currentTarget && (e.key === 'Enter' || e.key === ' ')) {
            e.preventDefault();
            setOpen((o) => !o);
          }
        }}
        style={{
          display: 'flex',
          flexWrap: 'wrap',
          gap: '14px',
          alignItems: 'center',
          cursor: 'pointer',
        }}
      >
        <div style={{ flex: '1 1 150px', minWidth: 0 }}>
          <div style={{ display: 'flex', alignItems: 'baseline', gap: '8px', flexWrap: 'wrap' }}>
            <strong style={{ fontFamily: 'Space Grotesk', fontSize: '16px' }}>{row.coin}</strong>
            {row.perp_coin && <PinButton coin={row.perp_coin} />}
            <span style={{ fontSize: '12px', fontWeight: 700, color: row.price_change_percent >= 0 ? 'var(--color-long)' : 'var(--color-short)' }}>
              {pct(row.price_change_percent)}
            </span>
          </div>
          <div style={{ fontSize: '11px', color: 'var(--text-muted)', marginTop: '4px' }}>
            {formatPrice(row.last_price)} · {row.chain}
            {row.points_multiplier > 1 ? ` · puntos ×${row.points_multiplier}` : ''}
          </div>
          <div style={{ fontSize: '11px', fontWeight: 700, color: state.tone, marginTop: '6px', textTransform: 'uppercase' }}>
            {state.label}
            {row.inflated_volume ? ' · volumen inflado' : ''}
          </div>
        </div>

        <div style={{ fontSize: '12px', flex: '2 1 280px', minWidth: 0 }}>
          <div style={{ color: 'var(--text-secondary)', lineHeight: 1.4, marginBottom: '8px' }}>{row.verdict}</div>
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(4, minmax(0, 1fr))', gap: '8px', fontSize: '11px' }}>
            <Stat label="Tendencia" value={row.trend.toLowerCase()} />
            <Stat label="RSI 1h" value={row.rsi.toFixed(1)} />
            <Stat label="Vol 3h" value={`×${row.vol_ratio_3h.toFixed(2)}`} />
            <Stat label="Mov 4h" value={pct(row.change_4h_pct)} />
          </div>
          <SrLevelsLine levels={row.sr_levels} side={srSide} />
        </div>

        <div style={{ textAlign: 'right', flex: '0 0 auto', marginLeft: 'auto' }}>
          <strong style={{ fontFamily: 'Space Grotesk', fontSize: '22px' }}>{row.score}</strong>
          <div style={{ fontSize: '11px', color: 'var(--text-muted)', marginTop: '4px' }}>
            {row.perp_symbol ? 'Con futuros' : 'Solo Alpha'}
          </div>
          <div style={{ color: 'var(--text-muted)', marginTop: '4px' }}>
            {open ? <ChevronUp size={14} /> : <ChevronDown size={14} />}
          </div>
        </div>
      </div>

      {open && (
        <div style={{ marginTop: '12px', paddingTop: '12px', borderTop: '1px solid var(--border-color)' }}>
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(120px, 1fr))', gap: '10px', fontSize: '11px' }}>
            <Stat label="Nombre" value={row.name} />
            <Stat label="Volumen 24h" value={formatUsd(row.quote_volume)} />
            <Stat label="Liquidez" value={formatUsd(row.liquidity)} />
            <Stat label="Market cap" value={formatUsd(row.market_cap)} />
            <Stat label="Holders" value={row.holders.toLocaleString('es-MX')} />
            <Stat label="EMA 10" value={formatPrice(row.ema10)} />
            <Stat label="EMA 20" value={formatPrice(row.ema20)} />
            <Stat label="EMA 50" value={formatPrice(row.ema50)} />
            <Stat label="EMA 200" value={formatPrice(row.ema200)} />
            <Stat label="Dist. EMA 20" value={`${row.dist_ema20_atr.toFixed(2)} ATR`} />
            <Stat label="Rango 24h" value={row.breakout === 'UP' ? 'Roto al alza' : row.breakout === 'DOWN' ? 'Roto a la baja' : 'Dentro'} />
            <Stat
              label="Cruce EMA 10"
              value={row.cross_event === 'NONE' ? 'Sin cruce' : `${row.cross_event === 'GOLDEN' ? 'Sobre todas' : 'Bajo todas'} · ${row.cross_bars_ago}h`}
            />
            {row.perp_symbol && (
              <>
                <Stat label="Funding" value={row.funding_rate != null ? `${(row.funding_rate * 100).toFixed(4)}%` : '—'} />
                <Stat label="OI 1h" value={row.oi_change_1h != null ? pct(row.oi_change_1h) : '—'} />
              </>
            )}
          </div>
          {row.notes.length > 0 && (
            <div style={{ fontSize: '11px', color: 'var(--text-muted)', marginTop: '10px' }}>{row.notes.join(' · ')}</div>
          )}
          {row.perp_coin && onAnalyze && (
            <button
              type="button"
              className="btn btn-secondary"
              onClick={() => onAnalyze(row.perp_coin!, bearish ? 'SHORT' : 'LONG')}
              style={{ marginTop: '10px', padding: '6px 10px', fontSize: '12px', gap: '4px' }}
            >
              <Zap size={12} /> Viabilidad en futuros
            </button>
          )}
        </div>
      )}
    </div>
  );
}

export function Stat({ label, value }: { label: string; value: string }) {
  return (
    <div style={{ minWidth: 0 }}>
      <div style={{ color: 'var(--text-muted)' }}>{label}</div>
      <strong style={{ overflowWrap: 'anywhere' }}>{value}</strong>
    </div>
  );
}
