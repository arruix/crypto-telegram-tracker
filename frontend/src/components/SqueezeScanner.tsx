import { useEffect, useMemo, useState, type ReactNode } from 'react';
import { getSqueezeScan } from '../utils/api';
import type { SqueezeScan as SqueezeScanData, SqueezeScanRow } from '../utils/api';
import { Flame, Loader2, RefreshCw, Rocket, TrendingDown, TrendingUp, Volume2 } from 'lucide-react';
import { PinButton } from '../utils/pinnedCoin';
import { SrLevelsLine } from '../utils/srLevels';

interface SqueezeScannerProps {
  onAnalyzeViability?: (coin: string, direction: string) => void;
}

type FilterId = 'early' | 'all' | 'squeeze' | 'volume' | 'watch' | 'long' | 'short' | 'sweet' | 'clean' | 'sar';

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

function setupCopy(setup: SqueezeScanRow['setup']) {
  if (setup === 'SQUEEZE_ARRANQUE') {
    return { label: 'Squeeze + arranque', tone: 'var(--color-gold)' };
  }
  if (setup === 'VOLUMEN_ARRANQUE') {
    return { label: 'Volumen arranque', tone: 'var(--color-long)' };
  }
  if (setup === 'SQUEEZE') {
    return { label: 'Squeeze', tone: 'var(--color-short)' };
  }
  return { label: 'Vigilando', tone: 'var(--text-muted)' };
}

function riskCopy(risk: SqueezeScanRow['squeeze_risk']) {
  if (risk === 'HIGH') return { label: 'Squeeze alto', tone: 'var(--color-gold)' };
  if (risk === 'MEDIUM') return { label: 'Squeeze medio', tone: 'var(--color-info)' };
  if (risk === 'LOW') return { label: 'Squeeze bajo', tone: 'var(--text-secondary)' };
  return { label: 'Sin squeeze', tone: 'var(--text-muted)' };
}

function pct(n: number, digits = 2): string {
  const sign = n > 0 ? '+' : '';
  return `${sign}${n.toFixed(digits)}%`;
}

function fundingPct(rate: number): string {
  const value = rate * 100;
  const sign = value > 0 ? '+' : '';
  return `${sign}${value.toFixed(4)}%`;
}

export default function SqueezeScanner({ onAnalyzeViability }: SqueezeScannerProps) {
  const [data, setData] = useState<SqueezeScanData | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [filter, setFilter] = useState<FilterId>('early');

  const load = async () => {
    try {
      setLoading(true);
      const scan = await getSqueezeScan();
      setData(scan);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'No se pudo escanear el mercado');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    load();
    const refresh = setInterval(load, 45000);
    return () => clearInterval(refresh);
  }, []);

  const items = data?.items ?? [];
  const filtered = useMemo(() => {
    if (filter === 'early') {
      return items.filter((row) => (row.stage || 'TEMPRANO') === 'TEMPRANO');
    }
    if (filter === 'squeeze') {
      return items.filter((row) => row.setup === 'SQUEEZE_ARRANQUE' || row.setup === 'SQUEEZE');
    }
    if (filter === 'volume') {
      return items.filter((row) => row.setup === 'VOLUMEN_ARRANQUE' || row.vol_ratio_1h >= 1.8);
    }
    if (filter === 'watch') {
      return items.filter((row) => row.setup === 'WATCH');
    }
    if (filter === 'long') {
      return items.filter((row) => (row.side || 'LONG') === 'LONG');
    }
    if (filter === 'short') {
      return items.filter((row) => row.side === 'SHORT');
    }
    if (filter === 'sweet') {
      return items.filter((row) => {
        const abs = Math.abs(row.price_change_percent);
        return abs >= 0.4 && abs <= 4.0;
      });
    }
    if (filter === 'clean') {
      return items.filter((row) => row.path === 'LIMPIO' || row.path === 'DUMP' || row.vol_break_15m);
    }
    if (filter === 'sar') {
      return items.filter((row) => row.sar_triple);
    }
    return items;
  }, [items, filter]);

  const earlyHits = items.filter((row) => (row.stage || 'TEMPRANO') === 'TEMPRANO').length;
  const pullbackHits = items.filter((row) => row.stage === 'PULLBACK').length;
  const longHits = items.filter((row) => (row.side || 'LONG') === 'LONG').length;
  const shortHits = items.filter((row) => row.side === 'SHORT').length;

  return (
    <div>
      <h1 className="page-title">Arranques y squeeze</h1>
      <p className="page-subtitle">
        Detecta pre-arranques en la base (compresión + OI 15m entrando + giro SAR 1–3 velas) y descarta monedas que ya volaron.
        Si una moneda ya despegó, te marca el precio exacto de pullback (LIMIT en EMA 9/21) para no comprar el techo.
      </p>

      {data?.window_label && (
        <div
          className="glass-card"
          style={{
            padding: '10px 14px',
            marginBottom: '14px',
            border: data.hunt ? '1px solid rgba(16, 185, 129, 0.35)' : '1px solid rgba(245, 158, 11, 0.35)',
            color: data.hunt ? 'var(--color-long)' : 'var(--color-gold)',
            fontSize: 13,
            fontWeight: 700,
          }}
        >
          {data.hunt ? 'Ventana de caza' : 'Fuera de caza'} · {data.window_label}
        </div>
      )}

      <div style={{ display: 'flex', alignItems: 'center', gap: '10px', marginBottom: '18px', color: 'var(--text-muted)', fontSize: '12px' }}>
        <button
          type="button"
          onClick={load}
          disabled={loading}
          style={{
            display: 'inline-flex',
            alignItems: 'center',
            gap: '6px',
            padding: '4px 10px',
            borderRadius: '6px',
            border: '1px solid var(--border-color)',
            background: 'rgba(255,255,255,0.03)',
            color: 'var(--text-secondary)',
            fontSize: '11px',
            cursor: 'pointer',
          }}
        >
          {loading ? <Loader2 size={12} style={{ animation: 'spin 1s linear infinite' }} /> : <RefreshCw size={12} />}
          Refrescar
        </button>
        <span>
          {data
            ? `${data.count} candidatos · ${earlyHits} en base (a tiempo) · ${pullbackHits} en pullback · cache 30s`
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
            <span className="metric-title">Filtro Anti-Chase (No entrar tarde)</span>
            <div className="metric-icon-box">
              <Rocket size={18} style={{ color: 'var(--color-gold)' }} />
            </div>
          </div>
          <div style={{ fontSize: '13px', lineHeight: 1.5, color: 'var(--text-secondary)' }}>
            Prioriza monedas pegadas a EMA 9/21 (&lt;0.85 ATR) con OI 15m subiendo antes del pump.
            Bloquea velas extendidas (&gt;2.2% en 30m o RSI 5m &gt;71).
          </div>
        </div>
        <div className="glass-card metric-card">
          <div className="metric-header">
            <span className="metric-title">A tiempo en la base</span>
            <div className="metric-icon-box">
              <Flame size={18} style={{ color: 'var(--color-long)' }} />
            </div>
          </div>
          <div className="metric-value">{earlyHits}</div>
          <div className="metric-footer">
            {longHits} LONG · {shortHits} SHORT · {pullbackHits} esperan Limit en pullback
          </div>
        </div>
      </div>

      <div style={{ display: 'flex', gap: '8px', flexWrap: 'wrap', marginBottom: '16px' }}>
        {([
          { id: 'early' as const, label: `🟢 A tiempo (${earlyHits})` },
          { id: 'all' as const, label: 'Todos (incluye Pullback)' },
          { id: 'sar' as const, label: 'SAR + OI + Vol' },
          { id: 'long' as const, label: 'LONG' },
          { id: 'short' as const, label: 'SHORT' },
          { id: 'squeeze' as const, label: 'Squeeze' },
          { id: 'sweet' as const, label: '0.5–4% (Base)' },
          { id: 'clean' as const, label: 'Camino limpio' },
          { id: 'volume' as const, label: 'Volumen' },
          { id: 'watch' as const, label: 'Vigilando' },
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
          No hay nombres en este filtro ahora. El mercado puede estar plano o ya muy extendido (&gt;18% 24h).
        </div>
      )}

      <div style={{ display: 'flex', flexDirection: 'column', gap: '10px' }}>
        {filtered.map((row) => (
          <SqueezeCard key={row.symbol} row={row} onPick={onAnalyzeViability} />
        ))}
      </div>
    </div>
  );
}

function SqueezeCard({
  row,
  onPick,
}: {
  row: SqueezeScanRow;
  onPick?: (coin: string, direction: string) => void;
}) {
  const setup = setupCopy(row.setup);
  const risk = riskCopy(row.squeeze_risk);
  const side = row.side === 'SHORT' ? 'SHORT' : 'LONG';
  const sideColor = side === 'SHORT' ? 'var(--color-short)' : 'var(--color-long)';
  const chgColor = row.price_change_percent < 0 ? 'var(--color-short)' : 'var(--color-long)';
  const fundingColor = row.funding_rate < 0 ? 'var(--color-long)' : row.funding_rate > 0 ? 'var(--color-short)' : 'var(--text-primary)';
  const stage = row.stage || 'TEMPRANO';
  const stageBadge =
    stage === 'TEMPRANO'
      ? { label: '🟢 A TIEMPO · EN BASE', color: 'var(--color-long)', bg: 'rgba(16, 185, 129, 0.12)' }
      : stage === 'PULLBACK'
        ? { label: `🟡 EN VUELO · LIMIT @ ${formatPrice(row.planned_entry || row.last_price)}`, color: 'var(--color-gold)', bg: 'rgba(245, 158, 11, 0.12)' }
        : { label: '🔴 YA PASÓ · NO PERSEGUIR', color: 'var(--color-short)', bg: 'rgba(244, 63, 94, 0.12)' };

  return (
    <button
      type="button"
      onClick={() => onPick?.(row.coin, side)}
      style={{
        display: 'grid',
        gridTemplateColumns: 'minmax(160px, 1.15fr) minmax(240px, 1.45fr) minmax(180px, 1fr)',
        gap: '14px',
        alignItems: 'center',
        width: '100%',
        textAlign: 'left',
        padding: '14px 16px',
        borderRadius: '12px',
        border: side === 'SHORT' ? '1px solid rgba(244, 63, 94, 0.28)' : '1px solid rgba(16, 185, 129, 0.28)',
        background: 'rgba(255,255,255,0.02)',
        cursor: onPick ? 'pointer' : 'default',
        color: 'inherit',
      }}
    >
      <div>
        <div style={{ display: 'flex', alignItems: 'baseline', gap: '8px', flexWrap: 'wrap' }}>
          <strong style={{ fontFamily: 'Space Grotesk', fontSize: '16px' }}>{row.coin}</strong>
          <PinButton coin={row.coin} />
          <span style={{ fontSize: '11px', fontWeight: 800, color: sideColor }}>{side}</span>
          <span style={{ fontSize: '12px', color: chgColor, fontWeight: 700 }}>
            {pct(row.price_change_percent)} 24h
          </span>
        </div>
        <div style={{ fontSize: '11px', color: 'var(--text-muted)', marginTop: '4px' }}>
          Actual: <strong>{formatPrice(row.last_price)}</strong>
          {row.invalidation ? ` · SL inv: ${formatPrice(row.invalidation)}` : ''}
          {` · ${formatUsd(row.quote_volume)}`}
        </div>
        <SrLevelsLine levels={row.sr_levels} side={side} />
        <div style={{ marginTop: '6px', display: 'flex', alignItems: 'center', gap: '6px', flexWrap: 'wrap' }}>
          <span
            style={{
              fontSize: '10px',
              fontWeight: 800,
              padding: '2px 7px',
              borderRadius: '6px',
              color: stageBadge.color,
              background: stageBadge.bg,
            }}
          >
            {stageBadge.label}
          </span>
          <span style={{ fontSize: '10.5px', fontWeight: 700, color: setup.tone, textTransform: 'uppercase' }}>
            {setup.label}
            {row.sar_triple ? ' · SAR+OI+VOL 🔥' : ''}
            {row.path === 'LIMPIO' || row.path === 'DUMP' ? ' · LIMPIO' : row.path === 'SUCIO' ? ' · SUCIO' : ''}
          </span>
        </div>
      </div>

      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, minmax(0, 1fr))', gap: '8px', fontSize: '11px' }}>
        <Stat label="OI 15m / 1h" value={`${pct(row.oi_change_15m ?? 0)} / ${pct(row.oi_change_1h)}`} />
        <Stat label="Mov 15m / 30m" value={`${pct(row.change_15m_pct ?? 0)} / ${pct(row.change_30m_pct ?? 0)}`} />
        <Stat label="Estiramiento" value={`${(row.dist_ema21_atr ?? 0).toFixed(2)} ATR · RSI ${(row.rsi_5m ?? 50).toFixed(0)}`} />
        <Stat label="Vol 1h" value={`×${row.vol_ratio_1h.toFixed(2)}`} icon={<Volume2 size={12} />} />
        <Stat label="Funding" value={fundingPct(row.funding_rate)} color={fundingColor} />
        <Stat label="Taker / L-S" value={`${row.taker_buy_sell_ratio.toFixed(2)} / ${row.long_short_ratio.toFixed(2)}`} />
      </div>

      <div style={{ textAlign: 'right' }}>
        <div style={{ display: 'flex', justifyContent: 'flex-end', alignItems: 'center', gap: '8px' }}>
          {side === 'SHORT'
            ? <TrendingDown size={14} style={{ color: 'var(--color-short)' }} />
            : <TrendingUp size={14} style={{ color: 'var(--color-long)' }} />}
          <strong style={{ fontFamily: 'Space Grotesk', fontSize: '22px' }}>{row.score}</strong>
        </div>
        <div style={{ fontSize: '11px', fontWeight: 700, color: risk.tone, marginTop: '4px' }}>
          {risk.label} · {row.squeeze_score}
        </div>
        <div style={{ fontSize: '11px', color: 'var(--text-muted)', marginTop: '6px' }}>
          {(row.notes ?? []).slice(0, 3).join(' · ') || 'Sin notas extra'}
        </div>
      </div>
    </button>
  );
}

function Stat({
  label,
  value,
  color,
  icon,
}: {
  label: string;
  value: string;
  color?: string;
  icon?: ReactNode;
}) {
  return (
    <div>
      <div style={{ color: 'var(--text-muted)', display: 'flex', alignItems: 'center', gap: '4px' }}>
        {icon}
        {label}
      </div>
      <div style={{ fontWeight: 700, color: color || 'var(--text-primary)', marginTop: '2px' }}>{value}</div>
    </div>
  );
}
