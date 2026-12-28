import { useEffect, useMemo, useState } from 'react';
import { getEmaRibbonScan } from '../utils/api';
import type { EmaRibbonScan as EmaRibbonScanData, EmaRibbonScanRow } from '../utils/api';
import { Layers, Loader2, RefreshCw, Zap } from 'lucide-react';
import { PinButton } from '../utils/pinnedCoin';
import { SrLevelsLine } from '../utils/srLevels';

interface EmaRibbonScannerProps {
  onAnalyzeViability?: (coin: string, direction: string) => void;
}

type FilterId = 'all' | 'ignition' | 'compressed';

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

function stateCopy(state: EmaRibbonScanRow['ribbon_state']) {
  if (state === 'IGNICION') return { label: 'Ignición LONG', tone: 'var(--color-long)' };
  if (state === 'COMPRIMIDO') return { label: 'Comprimido', tone: 'var(--color-gold)' };
  if (state === 'EXPANDIDO') return { label: 'Ya se abrió', tone: 'var(--color-short)' };
  return { label: state, tone: 'var(--text-muted)' };
}

function biasCopy(bias: EmaRibbonScanRow['ribbon_bias']) {
  if (bias === 'LONG') return { label: 'Brinco posible', tone: 'var(--color-long)' };
  if (bias === 'WATCH_LONG') return { label: 'Vigilar ruptura', tone: 'var(--color-gold)' };
  if (bias === 'LATE') return { label: 'Tarde', tone: 'var(--color-short)' };
  return { label: 'Sin lado', tone: 'var(--text-muted)' };
}

export default function EmaRibbonScanner({ onAnalyzeViability }: EmaRibbonScannerProps) {
  const [data, setData] = useState<EmaRibbonScanData | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [filter, setFilter] = useState<FilterId>('all');

  const load = async () => {
    try {
      const scan = await getEmaRibbonScan();
      setData(scan);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'No se pudo escanear el ribbon');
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
    if (filter === 'ignition') return items.filter((row) => row.ribbon_state === 'IGNICION');
    if (filter === 'compressed') return items.filter((row) => row.ribbon_state === 'COMPRIMIDO');
    return items;
  }, [items, filter]);

  const ignitionHits = items.filter((row) => row.ribbon_state === 'IGNICION').length;
  const compressedHits = items.filter((row) => row.ribbon_state === 'COMPRIMIDO').length;

  return (
    <div>
      <h1 className="page-title">Ribbon EMA</h1>
      <p className="page-subtitle">
        Escanea perpetuos USDT donde EMA 10, 20, 50 y 200 están casi juntas. Eso comprime energía;
        el brinco LONG solo se marca si el ovillo se abre hacia arriba y el precio está sobre el
        medio. Alineadas solas no predicen el lado.
      </p>

      <div style={{ display: 'flex', alignItems: 'center', gap: '10px', marginBottom: '18px', color: 'var(--text-muted)', fontSize: '12px' }}>
        {loading ? <Loader2 size={14} style={{ animation: 'spin 1s linear infinite' }} /> : <RefreshCw size={14} />}
        <span>
          {data
            ? `${data.count} candidatos planos · ${data.scanned} con ribbon 1h · cache 2 min`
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
              <Layers size={18} style={{ color: 'var(--color-gold)' }} />
            </div>
          </div>
          <div style={{ fontSize: '13px', lineHeight: 1.5, color: 'var(--text-secondary)' }}>
            Ovillo 10/20/50/200 en 1h. Comprimido = espera ruptura. Ignición = 10&gt;20 y precio
            saliendo del ovillo. Clic abre viabilidad LONG.
          </div>
        </div>
        <div className="glass-card metric-card">
          <div className="metric-header">
            <span className="metric-title">Ignición ahora</span>
            <div className="metric-icon-box">
              <Zap size={18} style={{ color: 'var(--color-long)' }} />
            </div>
          </div>
          <div className="metric-value">{ignitionHits}</div>
          <div className="metric-footer">{compressedHits} aún comprimidos</div>
        </div>
      </div>

      <div style={{ display: 'flex', gap: '8px', flexWrap: 'wrap', marginBottom: '16px' }}>
        {([
          { id: 'all' as const, label: 'Todos' },
          { id: 'ignition' as const, label: 'Ignición' },
          { id: 'compressed' as const, label: 'Comprimido' },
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
          No hay ovillos 10/20/50/200 lo bastante juntos ahora. El mercado está expandido o ya corrió.
        </div>
      )}

      <div style={{ display: 'flex', flexDirection: 'column', gap: '10px' }}>
        {filtered.map((row) => (
          <RibbonCard key={row.symbol} row={row} onPick={onAnalyzeViability} />
        ))}
      </div>
    </div>
  );
}

function RibbonCard({
  row,
  onPick,
}: {
  row: EmaRibbonScanRow;
  onPick?: (coin: string, direction: string) => void;
}) {
  const state = stateCopy(row.ribbon_state);
  const bias = biasCopy(row.ribbon_bias);

  return (
    <button
      type="button"
      onClick={() => onPick?.(row.coin, 'LONG')}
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
        <SrLevelsLine levels={row.sr_levels} side={row.ribbon_bias === 'LONG' || row.ribbon_bias === 'WATCH_LONG' ? 'LONG' : undefined} />
        <div style={{ fontSize: '11px', fontWeight: 700, color: state.tone, marginTop: '6px', textTransform: 'uppercase' }}>
          {state.label}
        </div>
      </div>

      <div style={{ fontSize: '12px' }}>
        <div style={{ color: 'var(--text-secondary)', lineHeight: 1.4, marginBottom: '8px' }}>{row.verdict}</div>
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, minmax(0, 1fr))', gap: '8px', fontSize: '11px' }}>
          <div>
            <div style={{ color: 'var(--text-muted)' }}>Ancho ovillo</div>
            <strong>{row.width_pct.toFixed(2)}%</strong>
          </div>
          <div>
            <div style={{ color: 'var(--text-muted)' }}>Hace 12h</div>
            <strong>{row.width_prev_pct.toFixed(2)}%</strong>
          </div>
          <div>
            <div style={{ color: 'var(--text-muted)' }}>Precio</div>
            <strong>{row.price_vs_ribbon === 'ABOVE' ? 'sobre' : row.price_vs_ribbon === 'BELOW' ? 'debajo' : 'dentro'}</strong>
          </div>
        </div>
      </div>

      <div style={{ textAlign: 'right' }}>
        <strong style={{ fontFamily: 'Space Grotesk', fontSize: '22px' }}>{row.long_score}</strong>
        <div style={{ fontSize: '11px', fontWeight: 700, color: bias.tone, marginTop: '4px' }}>{bias.label}</div>
        <div style={{ fontSize: '11px', color: 'var(--text-muted)', marginTop: '6px' }}>
          {(row.notes ?? []).slice(0, 2).join(' · ')}
        </div>
      </div>
    </button>
  );
}
