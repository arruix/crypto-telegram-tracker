import { useEffect, useMemo, useState } from 'react';
import { getEmaCrossScan } from '../utils/api';
import type { EmaCrossScan as EmaCrossScanData, EmaCrossScanRow } from '../utils/api';
import { GitMerge, Loader2, RefreshCw, TrendingDown, TrendingUp } from 'lucide-react';
import { PinButton } from '../utils/pinnedCoin';
import { SrLevelsLine } from '../utils/srLevels';

interface GoldenCrossScannerProps {
  onAnalyzeViability?: (coin: string, direction: string) => void;
}

type FilterId = 'all' | 'golden' | 'death' | 'fresh';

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

function ageCopy(barsAgo: number | null): string {
  if (barsAgo === null) return 'sin cruce';
  if (barsAgo === 0) return 'esta hora';
  if (barsAgo === 1) return 'hace 1h';
  return `hace ${barsAgo}h`;
}

function eventCopy(event: EmaCrossScanRow['event']) {
  if (event === 'GOLDEN') return { label: '10 sobre todas', tone: 'var(--color-long)' };
  if (event === 'DEATH') return { label: '10 bajo todas', tone: 'var(--color-short)' };
  return { label: 'Sin cruce', tone: 'var(--text-muted)' };
}

export default function GoldenCrossScanner({ onAnalyzeViability }: GoldenCrossScannerProps) {
  const [data, setData] = useState<EmaCrossScanData | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [filter, setFilter] = useState<FilterId>('all');

  const load = async () => {
    try {
      const scan = await getEmaCrossScan();
      setData(scan);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'No se pudo escanear cruces EMA');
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
    if (filter === 'golden') return items.filter((row) => row.event === 'GOLDEN');
    if (filter === 'death') return items.filter((row) => row.event === 'DEATH');
    if (filter === 'fresh') return items.filter((row) => (row.bars_ago ?? 99) <= 8);
    return items;
  }, [items, filter]);

  const goldenHits = items.filter((row) => row.event === 'GOLDEN').length;
  const deathHits = items.filter((row) => row.event === 'DEATH').length;
  const freshHits = items.filter((row) => (row.bars_ago ?? 99) <= 8).length;

  return (
    <div>
      <h1 className="page-title">Golden Cross</h1>
      <p className="page-subtitle">
        Escanea perpetuos USDT líquidos y marca cuando EMA 10 (casi la 9) acaba de quedar
        por encima — o por debajo — de 20, 50 y 200 a la vez en 1h. Eso es el ovillo
        alineándose, no el golden 50/200 de fondo. Clic abre viabilidad.
      </p>

      <div style={{ display: 'flex', alignItems: 'center', gap: '10px', marginBottom: '18px', color: 'var(--text-muted)', fontSize: '12px' }}>
        {loading ? <Loader2 size={14} style={{ animation: 'spin 1s linear infinite' }} /> : <RefreshCw size={14} />}
        <span>
          {data
            ? `${data.count} líquidos · ${data.scanned} con 1h 10/20/50/200 · cache 2 min`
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
            <span className="metric-title">Qué busca</span>
            <div className="metric-icon-box">
              <GitMerge size={18} style={{ color: 'var(--color-gold)' }} />
            </div>
          </div>
          <div style={{ fontSize: '13px', lineHeight: 1.5, color: 'var(--text-secondary)' }}>
            EMA 10 cruza las tres: 20, 50 y 200. Fresco = ≤8h. Score sube si el abanico
            queda 10&gt;20&gt;50&gt;200 y el último obstáculo era la 200.
          </div>
        </div>
        <div className="glass-card metric-card">
          <div className="metric-header">
            <span className="metric-title">Alineados ahora</span>
            <div className="metric-icon-box">
              <TrendingUp size={18} style={{ color: 'var(--color-long)' }} />
            </div>
          </div>
          <div className="metric-value">{goldenHits}</div>
          <div className="metric-footer">{freshHits} frescos ≤8h · {deathHits} death</div>
        </div>
      </div>

      <div style={{ display: 'flex', gap: '8px', flexWrap: 'wrap', marginBottom: '16px' }}>
        {([
          { id: 'all' as const, label: 'Todos' },
          { id: 'golden' as const, label: '10 sobre todas' },
          { id: 'death' as const, label: '10 bajo todas' },
          { id: 'fresh' as const, label: 'Fresco ≤8h' },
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
          No hay EMA 10 cruzando 20/50/200 en las últimas 36 horas del universo líquido.
          El ovillo ya está alineado o la 10 sigue en medio.
        </div>
      )}

      <div style={{ display: 'flex', flexDirection: 'column', gap: '10px' }}>
        {filtered.map((row) => (
          <CrossCard key={row.symbol} row={row} onPick={onAnalyzeViability} />
        ))}
      </div>
    </div>
  );
}

function CrossCard({
  row,
  onPick,
}: {
  row: EmaCrossScanRow;
  onPick?: (coin: string, direction: string) => void;
}) {
  const event = eventCopy(row.event);
  const direction = row.side === 'SHORT' ? 'SHORT' : 'LONG';
  const vs10 = row.price_vs_10_pct ?? row.price_vs_50_pct;
  const spread = row.spread_pct;

  return (
    <button
      type="button"
      onClick={() => onPick?.(row.coin, direction)}
      style={{
        display: 'grid',
        gridTemplateColumns: 'minmax(140px, 1.1fr) minmax(220px, 1.4fr) minmax(160px, 0.9fr)',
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
      }}
    >
      <div>
        <div style={{ display: 'flex', alignItems: 'baseline', gap: '8px' }}>
          <strong style={{ fontFamily: 'Space Grotesk', fontSize: '16px' }}>{row.coin}</strong>
          <PinButton coin={row.coin} />
          <span style={{ fontSize: '12px', color: row.price_change_percent >= 0 ? 'var(--color-long)' : 'var(--color-short)', fontWeight: 700 }}>
            {row.price_change_percent >= 0 ? '+' : ''}{row.price_change_percent.toFixed(2)}%
          </span>
        </div>
        <div style={{ fontSize: '11px', color: 'var(--text-muted)', marginTop: '4px' }}>
          {formatPrice(row.last_price)} · {formatUsd(row.quote_volume)} 24h
        </div>
        <SrLevelsLine levels={row.sr_levels} side={row.side} />
        <div style={{ fontSize: '11px', fontWeight: 700, color: event.tone, marginTop: '6px', textTransform: 'uppercase' }}>
          {event.label} · {ageCopy(row.bars_ago)}
        </div>
      </div>

      <div style={{ fontSize: '12px' }}>
        <div style={{ color: 'var(--text-secondary)', lineHeight: 1.4, marginBottom: '8px' }}>{row.verdict}</div>
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, minmax(0, 1fr))', gap: '8px', fontSize: '11px' }}>
          <div>
            <div style={{ color: 'var(--text-muted)' }}>Ancho ovillo</div>
            <strong>{spread === null ? '—' : `${spread.toFixed(2)}%`}</strong>
          </div>
          <div>
            <div style={{ color: 'var(--text-muted)' }}>Precio vs 10</div>
            <strong>{vs10 === null || vs10 === undefined ? '—' : `${vs10 >= 0 ? '+' : ''}${vs10.toFixed(2)}%`}</strong>
          </div>
          <div>
            <div style={{ color: 'var(--text-muted)' }}>Último cruce</div>
            <strong>{row.last_hurdle ? `EMA ${row.last_hurdle}` : '—'}</strong>
          </div>
        </div>
      </div>

      <div style={{ textAlign: 'right' }}>
        <strong style={{ fontFamily: 'Space Grotesk', fontSize: '22px' }}>{row.score}</strong>
        <div style={{ fontSize: '11px', fontWeight: 700, color: event.tone, marginTop: '4px', display: 'flex', justifyContent: 'flex-end', alignItems: 'center', gap: '4px' }}>
          {row.event === 'DEATH' ? <TrendingDown size={12} /> : <TrendingUp size={12} />}
          {(row.bars_ago ?? 99) <= 8 ? 'Fresco' : 'Ya no fresco'}
          {row.stacked ? ' · stack' : ''}
        </div>
        <div style={{ fontSize: '11px', color: 'var(--text-muted)', marginTop: '6px' }}>
          {(row.notes ?? []).slice(0, 2).join(' · ')}
        </div>
      </div>
    </button>
  );
}
