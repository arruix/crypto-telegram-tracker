import { useEffect, useMemo, useState } from 'react';
import { getVolBreakoutScan } from '../utils/api';
import type { VolBreakoutRow, VolBreakoutScan, VolBreakoutState } from '../utils/api';
import { Flame, Loader2, RefreshCw, ShieldAlert } from 'lucide-react';
import { PinButton } from '../utils/pinnedCoin';
import { SrLevelsLine } from '../utils/srLevels';

interface VolBreakoutScannerProps {
  onAnalyzeViability?: (coin: string, direction: string) => void;
}

type FilterId = 'all' | 'long' | 'short' | 'confirmed' | 'traps';

const PILLARS: { key: keyof NonNullable<VolBreakoutRow['pillars']>; label: string }[] = [
  { key: 'close_beyond', label: 'Cierre' },
  { key: 'volume', label: 'Vol ×1.8' },
  { key: 'body', label: 'Cuerpo' },
  { key: 'flow', label: 'Flujo' },
  { key: 'oi', label: 'OI' },
  { key: 'hold', label: 'Sostiene' },
];

function formatUsd(n: number): string {
  if (n >= 1e9) return `$${(n / 1e9).toFixed(2)}B`;
  if (n >= 1e6) return `$${(n / 1e6).toFixed(1)}M`;
  if (n >= 1e3) return `$${(n / 1e3).toFixed(0)}K`;
  return `$${n.toFixed(0)}`;
}

function formatPrice(n: number): string {
  if (n >= 1000) return n.toFixed(2);
  if (n >= 1) return n.toFixed(4);
  return n.toPrecision(4);
}

function stateCopy(state: VolBreakoutState) {
  if (state === 'CONFIRMADA') return { label: 'Confirmada', tone: 'var(--color-long)' };
  if (state === 'EN_CURSO') return { label: 'En curso', tone: 'var(--color-gold)' };
  if (state === 'PARCIAL') return { label: 'Parcial', tone: 'var(--color-info)' };
  if (state === 'ABSORCION') return { label: 'Absorción', tone: 'var(--color-short)' };
  return { label: 'Fallida', tone: 'var(--text-muted)' };
}

function ageCopy(barsAgo: number | null): string {
  if (barsAgo === null) return '';
  if (barsAgo === 0) return 'última vela 15m';
  return `hace ${barsAgo * 15}m`;
}

export default function VolBreakoutScanner({ onAnalyzeViability }: VolBreakoutScannerProps) {
  const [data, setData] = useState<VolBreakoutScan | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [filter, setFilter] = useState<FilterId>('all');

  const load = async () => {
    try {
      const scan = await getVolBreakoutScan();
      setData(scan);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'No se pudo escanear rupturas');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    load();
    const refresh = setInterval(load, 60000);
    return () => clearInterval(refresh);
  }, []);

  const items = data?.items ?? [];
  const filtered = useMemo(() => {
    if (filter === 'long') return items.filter((r) => r.side === 'LONG' && r.state !== 'ABSORCION' && r.state !== 'FALLIDA');
    if (filter === 'short') return items.filter((r) => r.side === 'SHORT' && r.state !== 'ABSORCION' && r.state !== 'FALLIDA');
    if (filter === 'confirmed') return items.filter((r) => r.state === 'CONFIRMADA');
    if (filter === 'traps') return items.filter((r) => r.state === 'ABSORCION' || r.state === 'FALLIDA');
    return items;
  }, [items, filter]);

  const confirmed = items.filter((r) => r.state === 'CONFIRMADA').length;
  const live = items.filter((r) => r.state === 'EN_CURSO').length;
  const traps = items.filter((r) => r.state === 'ABSORCION' || r.state === 'FALLIDA').length;

  return (
    <div>
      <h1 className="page-title">Ruptura Volumétrica</h1>
      <p className="page-subtitle">
        Escanea perpetuos USDT líquidos en 15m. Ruptura = cierre fuera del rango de las últimas 8h
        con volumen ≥1.8× el promedio, cuerpo limpio, takers a favor, Open Interest subiendo y
        el precio sosteniéndose afuera. Mecha con volumen y cierre adentro = absorción (trampa).
      </p>

      <div style={{ display: 'flex', alignItems: 'center', gap: '10px', marginBottom: '18px', color: 'var(--text-muted)', fontSize: '12px' }}>
        {loading ? <Loader2 size={14} style={{ animation: 'spin 1s linear infinite' }} /> : <RefreshCw size={14} />}
        <span>
          {data
            ? `${data.count} líquidos · ${data.scanned} escaneados en 15m · cache 1 min`
            : 'Leyendo universo Binance…'}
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
            <span className="metric-title">Confirmadas</span>
            <div className="metric-icon-box">
              <Flame size={18} style={{ color: 'var(--color-long)' }} />
            </div>
          </div>
          <div className="metric-value">{confirmed}</div>
          <div className="metric-footer">{live} en curso (última vela)</div>
        </div>
        <div className="glass-card metric-card">
          <div className="metric-header">
            <span className="metric-title">Trampas</span>
            <div className="metric-icon-box">
              <ShieldAlert size={18} style={{ color: 'var(--color-short)' }} />
            </div>
          </div>
          <div className="metric-value">{traps}</div>
          <div className="metric-footer">absorción o regresó al rango</div>
        </div>
      </div>

      <div style={{ display: 'flex', gap: '8px', flexWrap: 'wrap', marginBottom: '16px' }}>
        {([
          { id: 'all' as const, label: 'Todas' },
          { id: 'long' as const, label: 'LONG' },
          { id: 'short' as const, label: 'SHORT' },
          { id: 'confirmed' as const, label: 'Confirmadas' },
          { id: 'traps' as const, label: 'Trampas' },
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
      </div>

      {!loading && filtered.length === 0 && (
        <div className="glass-card" style={{ padding: '20px 22px', color: 'var(--text-muted)' }}>
          No hay rupturas de rango en las últimas 3 velas de 15m. El mercado está dentro de sus rangos.
        </div>
      )}

      <div style={{ display: 'flex', flexDirection: 'column', gap: '10px' }}>
        {filtered.map((row) => (
          <BreakoutCard key={row.symbol} row={row} onPick={onAnalyzeViability} />
        ))}
      </div>
    </div>
  );
}

function BreakoutCard({
  row,
  onPick,
}: {
  row: VolBreakoutRow;
  onPick?: (coin: string, direction: string) => void;
}) {
  const state = stateCopy(row.state);
  const direction = row.side === 'SHORT' ? 'SHORT' : 'LONG';
  const sideTone = direction === 'SHORT' ? 'var(--color-short)' : 'var(--color-long)';
  const isTrap = row.state === 'ABSORCION' || row.state === 'FALLIDA';

  return (
    <button
      type="button"
      onClick={() => onPick?.(row.coin, direction)}
      style={{
        display: 'grid',
        gridTemplateColumns: 'minmax(140px, 1fr) minmax(240px, 1.6fr) minmax(140px, 0.8fr)',
        gap: '14px',
        alignItems: 'center',
        width: '100%',
        textAlign: 'left',
        padding: '14px 16px',
        borderRadius: '12px',
        border: '1px solid var(--border-color)',
        background: 'rgba(255,255,255,0.02)',
        cursor: onPick ? 'pointer' : 'default',
        color: 'inherit',
        opacity: isTrap ? 0.8 : 1,
      }}
    >
      <div>
        <div style={{ display: 'flex', alignItems: 'baseline', gap: '8px' }}>
          <strong style={{ fontFamily: 'Space Grotesk', fontSize: '16px' }}>{row.coin}</strong>
          <PinButton coin={row.coin} />
          <span style={{ fontSize: '12px', fontWeight: 700, color: sideTone }}>{direction}</span>
        </div>
        <div style={{ fontSize: '11px', color: 'var(--text-muted)', marginTop: '4px' }}>
          {formatPrice(row.last_price)} · {formatUsd(row.quote_volume)} 24h
        </div>
        <div style={{ fontSize: '11px', fontWeight: 700, color: state.tone, marginTop: '6px', textTransform: 'uppercase' }}>
          {state.label} {row.bars_ago !== null ? `· ${ageCopy(row.bars_ago)}` : ''}
        </div>
      </div>

      <div style={{ fontSize: '12px' }}>
        <div style={{ color: 'var(--text-secondary)', lineHeight: 1.4, marginBottom: '8px' }}>{row.verdict}</div>
        {!isTrap || row.state === 'FALLIDA' ? (
          <div style={{ display: 'flex', gap: '6px', flexWrap: 'wrap' }}>
            {PILLARS.map((p) => {
              const ok = Boolean(row.pillars?.[p.key]);
              return (
                <span
                  key={p.key}
                  style={{
                    fontSize: '10px',
                    fontWeight: 700,
                    padding: '2px 7px',
                    borderRadius: '999px',
                    border: `1px solid ${ok ? 'var(--color-long)' : 'var(--border-color)'}`,
                    color: ok ? 'var(--color-long)' : 'var(--text-muted)',
                  }}
                >
                  {ok ? '✓' : '·'} {p.label}
                </span>
              );
            })}
          </div>
        ) : null}
        <div style={{ fontSize: '11px', color: 'var(--text-muted)', marginTop: '6px' }}>
          Nivel {row.level !== null ? formatPrice(row.level) : '—'} · vol ×{row.vol_ratio.toFixed(2)}
          {row.oi_change_1h !== null && row.oi_change_1h !== undefined
            ? ` · OI ${row.oi_change_1h >= 0 ? '+' : ''}${row.oi_change_1h.toFixed(2)}%`
            : ''}
        </div>
        <SrLevelsLine levels={row.sr_levels} side={row.side} />
      </div>

      <div style={{ textAlign: 'right' }}>
        <strong style={{ fontFamily: 'Space Grotesk', fontSize: '22px' }}>{row.score}</strong>
        <div style={{ fontSize: '11px', fontWeight: 700, color: state.tone, marginTop: '4px' }}>
          {row.pillars_met !== undefined && !isTrap ? `${row.pillars_met}/6 pilares` : state.label}
        </div>
        <div style={{ fontSize: '11px', color: 'var(--text-muted)', marginTop: '6px' }}>
          {(row.notes ?? []).slice(0, 2).join(' · ')}
        </div>
      </div>
    </button>
  );
}
