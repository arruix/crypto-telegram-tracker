import type { SrLevel, SrLevels } from './api';

export type SrSide = 'LONG' | 'SHORT' | string | null | undefined;

function formatPrice(n?: number | null): string {
  if (n == null || !Number.isFinite(n)) return '—';
  if (n >= 1000) return n.toFixed(2);
  if (n >= 1) return n.toFixed(4);
  return n.toPrecision(4);
}

function distLabel(pct?: number | null): string {
  if (pct == null || !Number.isFinite(pct)) return '';
  const sign = pct >= 0 ? '+' : '';
  return `${sign}${pct.toFixed(2)}%`;
}

function levelBit(lv: SrLevel | null | undefined): string {
  if (!lv) return '—';
  return `${formatPrice(lv.price)} (${distLabel(lv.dist_pct)} · ${lv.source})`;
}

/** Texto operativo según el lado del trade. */
export function srOpsCopy(levels?: SrLevels | null, side?: SrSide): string {
  if (!levels || (!levels.resistance && !levels.support)) {
    return 'Sin techo/límite cercano';
  }
  const r = levels.resistance;
  const s = levels.support;
  if (side === 'SHORT') {
    const parts: string[] = [];
    if (r) parts.push(`límite @ ${formatPrice(r.price)} (${distLabel(r.dist_pct)})`);
    if (s) parts.push(`objetivo @ ${formatPrice(s.price)} (${distLabel(s.dist_pct)})`);
    return parts.length ? `SHORT: ${parts.join(' · ')}` : 'SHORT: sin límite/objetivo S/R';
  }
  if (side === 'LONG') {
    const parts: string[] = [];
    if (r) parts.push(`techo @ ${formatPrice(r.price)} (${distLabel(r.dist_pct)})`);
    if (s) parts.push(`piso @ ${formatPrice(s.price)} (${distLabel(s.dist_pct)})`);
    return parts.length ? `LONG: ${parts.join(' · ')}` : 'LONG: sin techo/piso S/R';
  }
  const parts: string[] = [];
  if (r) parts.push(`techo/límite ${formatPrice(r.price)}`);
  if (s) parts.push(`piso/objetivo ${formatPrice(s.price)}`);
  return parts.join(' · ') || 'Sin techo/límite cercano';
}

/** Línea compacta: S/R + lectura operativa (techo LONG / límite+objetivo SHORT). */
export function SrLevelsLine({
  levels,
  side,
  compact = false,
}: {
  levels?: SrLevels | null;
  side?: SrSide;
  compact?: boolean;
}) {
  if (!levels || (!levels.resistance && !levels.support)) {
    return (
      <div style={{ fontSize: '11px', color: 'var(--text-muted)', marginTop: compact ? 0 : '6px' }}>
        S/R: sin niveles cercanos
      </div>
    );
  }

  const r = levels.resistance;
  const s = levels.support;
  const ops = srOpsCopy(levels, side);
  const opsColor =
    side === 'SHORT' ? 'var(--color-short)' : side === 'LONG' ? 'var(--color-long)' : 'var(--text-secondary)';

  return (
    <div
      style={{
        fontSize: '11px',
        color: 'var(--text-secondary)',
        marginTop: compact ? 0 : '6px',
        lineHeight: 1.35,
      }}
      title={levels.verdict || undefined}
    >
      <div style={{ fontWeight: 700, color: opsColor }}>{ops}</div>
      <div style={{ display: 'flex', flexWrap: 'wrap', gap: '6px 10px', marginTop: '2px' }}>
        {r ? (
          <span>
            <span style={{ color: 'var(--color-short)', fontWeight: 700 }}>R</span>{' '}
            {levelBit(r)}
          </span>
        ) : null}
        {s ? (
          <span>
            <span style={{ color: 'var(--color-long)', fontWeight: 700 }}>S</span>{' '}
            {levelBit(s)}
          </span>
        ) : null}
        {levels.tf ? <span style={{ color: 'var(--text-muted)' }}>{levels.tf}</span> : null}
      </div>
    </div>
  );
}
