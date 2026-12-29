import { useEffect, useState } from 'react';
import type { ReactNode } from 'react';
import { getCoinOverview } from '../utils/api';
import type { CoinOverview } from '../utils/api';
import { usePinnedCoin, cleanPinCoin } from '../utils/pinnedCoin';
import { dcaStats, formatDcaPrice, formatSignedUsd, loadDcaPlans } from '../utils/dca';
import { Anchor, ChevronDown, ChevronUp, Loader2, RefreshCw, X, Zap } from 'lucide-react';

interface PinnedCoinPanelProps {
  onAnalyzeViability?: (coin: string, direction: string) => void;
}

type Tone = 'good' | 'bad' | 'warn' | 'muted';

const TONE: Record<Tone, string> = {
  good: 'var(--color-long)',
  bad: 'var(--color-short)',
  warn: 'var(--color-gold)',
  muted: 'var(--text-muted)',
};

function formatPrice(n?: number | null): string {
  if (!n) return '—';
  if (n >= 1000) return n.toFixed(2);
  if (n >= 1) return n.toFixed(4);
  return n.toPrecision(4);
}

function sideTone(side?: string | null): Tone {
  if (side === 'LONG') return 'good';
  if (side === 'SHORT') return 'bad';
  return 'muted';
}

function Tile({ title, status, tone, children }: { title: string; status: string; tone: Tone; children?: ReactNode }) {
  return (
    <div style={{ padding: '8px 10px', borderRadius: '10px', border: '1px solid var(--border-color)', background: 'rgba(255,255,255,0.02)', minWidth: 0 }}>
      <div style={{ fontSize: '10px', color: 'var(--text-muted)', textTransform: 'uppercase', fontWeight: 700, letterSpacing: '0.4px' }}>{title}</div>
      <div style={{ fontSize: '13px', fontWeight: 700, color: TONE[tone], marginTop: '4px' }}>{status}</div>
      {children && (
        <div style={{ fontSize: '11px', color: 'var(--text-secondary)', marginTop: '4px', lineHeight: 1.35 }}>{children}</div>
      )}
    </div>
  );
}

function squeezeTile(d: CoinOverview) {
  const s = d.squeeze;
  if (!s) return <Tile title="Arranque" status="Sin datos" tone="muted" />;
  const stageLabel = s.stage === 'TEMPRANO' ? 'a tiempo' : s.stage === 'PULLBACK' ? 'espera pullback' : s.stage === 'TARDE' ? 'ya corrió' : '';
  const setupLabel: Record<string, string> = {
    SQUEEZE_ARRANQUE: 'Squeeze + arranque',
    VOLUMEN_ARRANQUE: 'Arranque por volumen',
    SQUEEZE: 'Squeeze cargado',
    WATCH: 'Sin arranque',
  };
  const tone: Tone = s.stage === 'TARDE' ? 'bad' : s.setup === 'WATCH' ? 'muted' : 'good';
  return (
    <Tile title="Arranque" status={`${setupLabel[s.setup] ?? s.setup} · ${s.side}`} tone={tone}>
      {stageLabel}
      {s.vol_ratio_1h ? ` · vol 1h ×${s.vol_ratio_1h.toFixed(2)}` : ''}
      {s.oi_change_1h ? ` · OI ${s.oi_change_1h >= 0 ? '+' : ''}${s.oi_change_1h.toFixed(2)}%` : ''}
      {s.path === 'SUCIO' ? ' · zona sucia' : s.path === 'LIMPIO' ? ' · camino limpio' : ''}
    </Tile>
  );
}

function ribbonTile(d: CoinOverview) {
  const r = d.ribbon;
  if (!r || r.ribbon_state === 'NONE') return <Tile title="Ribbon EMA 1h" status="Sin datos" tone="muted" />;
  const label: Record<string, [string, Tone]> = {
    IGNICION: ['Ignición LONG', 'good'],
    COMPRIMIDO: ['Comprimido', 'warn'],
    EXPANDIDO: ['Ya se abrió', 'bad'],
    NEUTRO: ['Neutro', 'muted'],
  };
  const [text, tone] = label[r.ribbon_state] ?? [r.ribbon_state, 'muted'];
  return (
    <Tile title="Ribbon EMA 1h" status={text} tone={tone}>
      ovillo {r.width_pct?.toFixed(2)}% · precio {r.price_vs_ribbon === 'ABOVE' ? 'sobre' : r.price_vs_ribbon === 'BELOW' ? 'debajo' : 'dentro'}
    </Tile>
  );
}

function crossTile(d: CoinOverview) {
  const c = d.cross;
  if (!c || c.event === 'NONE' || c.bars_ago === null) {
    return <Tile title="Golden cross (EMA 10)" status="Sin cruce reciente" tone="muted">{c?.verdict?.split('.')[0]}</Tile>;
  }
  const fresh = c.bars_ago <= 8;
  const tone: Tone = c.event === 'GOLDEN' ? (fresh ? 'good' : 'warn') : fresh ? 'bad' : 'warn';
  return (
    <Tile title="Golden cross (EMA 10)" status={`${c.event === 'GOLDEN' ? '10 sobre todas' : '10 bajo todas'} · hace ${c.bars_ago}h`} tone={tone}>
      {fresh ? 'fresco' : 'ya no fresco'}
      {c.last_hurdle ? ` · último obstáculo EMA ${c.last_hurdle}` : ''}
      {c.stacked ? ' · abanico limpio' : ''}
    </Tile>
  );
}

function breakoutTile(d: CoinOverview) {
  const b = d.breakout;
  if (!b || b.state === 'NONE') return <Tile title="Ruptura vol. 15m" status="Dentro del rango" tone="muted" />;
  const label: Record<string, [string, Tone]> = {
    CONFIRMADA: ['Confirmada', 'good'],
    EN_CURSO: ['En curso', 'warn'],
    PARCIAL: ['Parcial', 'warn'],
    ABSORCION: ['Absorción (trampa)', 'bad'],
    FALLIDA: ['Fallida', 'muted'],
  };
  const [text, tone] = label[b.state] ?? [b.state, 'muted'];
  return (
    <Tile title="Ruptura vol. 15m" status={`${text}${b.side ? ` · ${b.side}` : ''}`} tone={tone}>
      nivel {formatPrice(b.level)} · vol ×{(b.vol_ratio ?? 1).toFixed(2)}
      {b.pillars_met !== undefined ? ` · ${b.pillars_met}/6` : ''}
    </Tile>
  );
}

function scalpTile(d: CoinOverview) {
  const s = d.scalp;
  if (!s) return <Tile title="Scalp 5m" status="Sin datos" tone="muted" />;
  const tone: Tone = s.setup === 'GO' ? 'good' : s.setup === 'WAIT' ? 'warn' : 'muted';
  const status = s.setup === 'GO' ? `GO ${s.side}` : s.setup === 'WAIT' ? `Esperar · ${s.side}` : 'No viable ahora';
  return (
    <Tile title="Scalp 5m" status={status} tone={tone}>
      {s.setup !== 'NO' && s.entry
        ? `entrada ${formatPrice(s.entry)} · SL ${formatPrice(s.sl)} · TP ${formatPrice(s.tp)}`
        : s.verdict?.split('.')[0]}
      {s.rejection && s.rejection.state === 'RECHAZO' ? ` · mecha ${s.rejection.bias}` : ''}
    </Tile>
  );
}

function viabilityTile(d: CoinOverview) {
  const v = d.viability;
  if (!v) return <Tile title="Viabilidad" status="Sin datos" tone="muted" />;
  const score = v.viability_score ?? 0;
  const observe = v.long_mode === 'observe_only';
  const tone: Tone = observe ? 'warn' : score >= 60 ? 'good' : score >= 40 ? 'warn' : 'bad';
  return (
    <Tile title={`Viabilidad ${v.direction}`} status={`${score}% · ${v.sentiment_summary}${observe ? ' · SOLO OBSERVAR' : ''}`} tone={tone}>
      {v.sar_confluence ? `SAR ${v.sar_confluence.sar_side} ${v.sar_confluence.pillars_met}/3` : ''}
    </Tile>
  );
}

function btcTile(d: CoinOverview) {
  const b = d.viability?.btc_correlation;
  if (!b) return <Tile title="Marea BTC" status="Sin datos" tone="muted" />;
  const status = b.regime === 'RISK_ON' ? 'Empuje alcista' : b.regime === 'RISK_OFF' ? 'Arrastre bajista' : 'Mixto';
  const tone: Tone = b.aligned ? (b.regime === 'MIXED' ? 'muted' : 'good') : 'bad';
  return (
    <Tile title="Marea BTC" status={`${status}${b.aligned ? '' : ' · en contra'}`} tone={tone}>
      BTC 4h {b.change_4h != null ? `${b.change_4h >= 0 ? '+' : ''}${b.change_4h.toFixed(2)}%` : '—'}
      {b.corr != null ? ` · corr ${b.corr.toFixed(2)}` : ''}
    </Tile>
  );
}

function dcaTile(d: CoinOverview) {
  const plans = loadDcaPlans().filter((p) => p.coin === d.coin || p.symbol === d.symbol);
  const active = plans.find((p) => p.status === 'ACTIVE') ?? plans[0];
  if (!active) return <Tile title="DCA" status="Sin plan" tone="muted">créalo en la pestaña DCA</Tile>;
  const stats = dcaStats(active, d.last_price);
  return (
    <Tile title="DCA" status={`${active.mode === 'TIME' ? 'Por tiempo' : 'Por caída'} · ${stats.fills}/${active.maxFills}`} tone={stats.pnl >= 0 ? 'good' : 'bad'}>
      promedio {formatDcaPrice(stats.avg)} · {formatSignedUsd(stats.pnl)} ({stats.pnlPct.toFixed(1)}%)
    </Tile>
  );
}

function srTile(d: CoinOverview) {
  const sr = d.sr_levels || d.viability?.sr_levels;
  if (!sr || (!sr.resistance && !sr.support)) {
    return <Tile title="S/R" status="Sin niveles cerca" tone="muted" />;
  }
  const nearR = sr.resistance && Math.abs(sr.resistance.dist_pct) <= 1.2;
  const nearS = sr.support && Math.abs(sr.support.dist_pct) <= 1.2;
  const tone: Tone = nearR || nearS ? 'warn' : sideTone(d.side);
  const status =
    d.side === 'SHORT'
      ? 'SHORT: límite @ R · objetivo @ S'
      : 'LONG: techo @ R · piso @ S';
  return (
    <Tile title={`S/R · ${sr.tf}`} status={status} tone={tone}>
      {d.side === 'SHORT' ? (
        <>
          {sr.resistance ? `límite ${formatPrice(sr.resistance.price)} (+${sr.resistance.dist_pct.toFixed(2)}%)` : 'límite —'}
          {' · '}
          {sr.support ? `obj ${formatPrice(sr.support.price)} (${sr.support.dist_pct.toFixed(2)}%)` : 'obj —'}
        </>
      ) : (
        <>
          {sr.resistance ? `techo ${formatPrice(sr.resistance.price)} (+${sr.resistance.dist_pct.toFixed(2)}%)` : 'techo —'}
          {' · '}
          {sr.support ? `piso ${formatPrice(sr.support.price)} (${sr.support.dist_pct.toFixed(2)}%)` : 'piso —'}
        </>
      )}
    </Tile>
  );
}

export default function PinnedCoinPanel({ onAnalyzeViability }: PinnedCoinPanelProps) {
  const { pinned, pin, unpin } = usePinnedCoin();
  const [data, setData] = useState<CoinOverview | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [collapsed, setCollapsed] = useState(false);
  const [draft, setDraft] = useState('');

  useEffect(() => {
    if (!pinned) {
      setData(null);
      return;
    }
    let cancelled = false;
    const load = async () => {
      setLoading(true);
      try {
        const res = await getCoinOverview(pinned);
        if (!cancelled) {
          setData(res);
          setError(null);
        }
      } catch (err) {
        if (!cancelled) setError(err instanceof Error ? err.message : 'Error al cargar la moneda');
      } finally {
        if (!cancelled) setLoading(false);
      }
    };
    setData(null);
    load();
    const id = setInterval(load, 30000);
    return () => {
      cancelled = true;
      clearInterval(id);
    };
  }, [pinned]);

  const submit = () => {
    const clean = cleanPinCoin(draft);
    if (clean) {
      pin(clean);
      setDraft('');
    }
  };

  const input = (
    <input
      value={draft}
      onChange={(e) => setDraft(e.target.value)}
      onKeyDown={(e) => {
        if (e.key === 'Enter') submit();
      }}
      placeholder={pinned ? 'Cambiar moneda…' : 'Anclar moneda (ej. SOL)'}
      style={{
        width: '150px',
        padding: '5px 10px',
        borderRadius: '8px',
        border: '1px solid var(--border-color)',
        background: 'rgba(255,255,255,0.03)',
        color: 'var(--text-primary)',
        fontSize: '12px',
      }}
    />
  );

  if (!pinned) {
    return (
      <div style={{ display: 'flex', justifyContent: 'flex-end', alignItems: 'center', gap: '8px', marginBottom: '16px', fontSize: '12px', color: 'var(--text-muted)' }}>
        <Anchor size={13} />
        {input}
      </div>
    );
  }

  const chg = data?.price_change_percent ?? 0;

  return (
    <div
      className="glass-card"
      style={{
        position: 'sticky',
        top: '12px',
        zIndex: 20,
        padding: '12px 16px',
        marginBottom: '20px',
        border: '1px solid rgba(245, 158, 11, 0.35)',
      }}
    >
      <div style={{ display: 'flex', alignItems: 'center', gap: '12px', flexWrap: 'wrap' }}>
        <Anchor size={16} style={{ color: 'var(--color-gold)' }} />
        <strong style={{ fontFamily: 'Space Grotesk', fontSize: '18px' }}>{data?.coin ?? pinned}</strong>
        {data && (
          <>
            <span style={{ fontSize: '14px' }}>{formatPrice(data.last_price)}</span>
            <span style={{ fontSize: '12px', fontWeight: 700, color: chg >= 0 ? 'var(--color-long)' : 'var(--color-short)' }}>
              {chg >= 0 ? '+' : ''}{chg.toFixed(2)}%
            </span>
            <span style={{ fontSize: '11px', fontWeight: 700, color: TONE[sideTone(data.side)], border: `1px solid ${TONE[sideTone(data.side)]}`, borderRadius: '999px', padding: '1px 8px' }}>
              sesgo {data.side}
            </span>
          </>
        )}
        {loading ? <Loader2 size={13} style={{ animation: 'spin 1s linear infinite', color: 'var(--text-muted)' }} /> : <RefreshCw size={13} style={{ color: 'var(--text-muted)' }} />}
        <div style={{ flex: 1 }} />
        {input}
        {data && onAnalyzeViability && (
          <button
            type="button"
            onClick={() => onAnalyzeViability(data.coin, data.side)}
            style={{ display: 'inline-flex', alignItems: 'center', gap: '4px', padding: '5px 10px', borderRadius: '8px', border: '1px solid var(--border-color)', background: 'transparent', color: 'var(--text-secondary)', fontSize: '12px', cursor: 'pointer' }}
          >
            <Zap size={12} /> Viabilidad completa
          </button>
        )}
        <button
          type="button"
          onClick={() => setCollapsed((c) => !c)}
          title={collapsed ? 'Mostrar detalle' : 'Ocultar detalle'}
          style={{ padding: '4px', borderRadius: '6px', border: '1px solid var(--border-color)', background: 'transparent', color: 'var(--text-muted)', cursor: 'pointer', display: 'inline-flex' }}
        >
          {collapsed ? <ChevronDown size={14} /> : <ChevronUp size={14} />}
        </button>
        <button
          type="button"
          onClick={unpin}
          title="Desanclar"
          style={{ padding: '4px', borderRadius: '6px', border: '1px solid var(--border-color)', background: 'transparent', color: 'var(--text-muted)', cursor: 'pointer', display: 'inline-flex' }}
        >
          <X size={14} />
        </button>
      </div>

      {error && <div style={{ marginTop: '10px', fontSize: '12px', color: 'var(--color-short)' }}>{error}</div>}

      {!collapsed && !data && !error && (
        <div style={{ marginTop: '10px', fontSize: '12px', color: 'var(--text-muted)' }}>
          Leyendo arranque, ribbon, cruces, ruptura, scalp y viabilidad…
        </div>
      )}

      {!collapsed && data && (
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(150px, 1fr))', gap: '8px', marginTop: '12px' }}>
          {squeezeTile(data)}
          {ribbonTile(data)}
          {crossTile(data)}
          {breakoutTile(data)}
          {srTile(data)}
          {scalpTile(data)}
          {viabilityTile(data)}
          {btcTile(data)}
          {dcaTile(data)}
        </div>
      )}
    </div>
  );
}
