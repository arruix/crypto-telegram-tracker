import { useEffect, useMemo, useState, type ReactNode } from 'react';
import { Repeat, Loader2, Check, SkipForward, Square, Trash2 } from 'lucide-react';
import { PinButton } from '../utils/pinnedCoin';
import {
  armDuePlans,
  confirmFill,
  dcaStats,
  dcaTriggerPrice,
  fetchDcaMark,
  formatCountdown,
  formatDcaPrice,
  formatSignedUsd,
  formatUsd,
  isDcaWeekend,
  loadDcaPlans,
  resolveDcaSymbol,
  saveDcaPlans,
  skipFill,
  type DcaMode,
  type DcaPlan,
} from '../utils/dca';

interface DcaPlannerProps {
  onAnalyzeViability?: (coin: string, direction: string) => void;
}

function persist(plans: DcaPlan[]) {
  saveDcaPlans(plans);
  return plans;
}

export default function DcaPlanner({ onAnalyzeViability }: DcaPlannerProps) {
  const [plans, setPlans] = useState<DcaPlan[]>(() => loadDcaPlans());
  const [marks, setMarks] = useState<Record<string, number>>({});
  const [now, setNow] = useState(Date.now());
  const [coin, setCoin] = useState('BTC');
  const [amountUsd, setAmountUsd] = useState(50);
  const [maxFills, setMaxFills] = useState(12);
  const [mode, setMode] = useState<DcaMode>('DIP');
  const [intervalValue, setIntervalValue] = useState(7);
  const [intervalUnit, setIntervalUnit] = useState<'hours' | 'days'>('days');
  const [dipPct, setDipPct] = useState(5);
  const [buyNow, setBuyNow] = useState(false);
  const [creating, setCreating] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [fillPrice, setFillPrice] = useState<Record<string, string>>({});

  const active = plans.filter((p) => p.status === 'ACTIVE');
  const archived = plans.filter((p) => p.status !== 'ACTIVE');

  const update = (next: DcaPlan[]) => {
    setPlans(persist(next));
  };

  useEffect(() => {
    const tick = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(tick);
  }, []);

  useEffect(() => {
    const coins = Array.from(new Set(active.map((p) => p.symbol)));
    if (coins.length === 0) return;
    let cancelled = false;
    const pull = () => {
      Promise.all(coins.map(async (symbol) => {
        const price = await fetchDcaMark(symbol);
        return { symbol, price };
      })).then((rows) => {
        if (cancelled) return;
        setMarks((prev) => {
          const next = { ...prev };
          for (const row of rows) {
            if (row.price > 0) {
              const plan = active.find((p) => p.symbol === row.symbol);
              if (plan) next[plan.coin] = row.price;
              next[row.symbol] = row.price;
            }
          }
          return next;
        });
      });
    };
    pull();
    const id = setInterval(pull, 3000);
    return () => {
      cancelled = true;
      clearInterval(id);
    };
  }, [active.map((p) => p.symbol).join('|')]);

  useEffect(() => {
    setPlans((prev) => {
      const coinMarks: Record<string, number> = {};
      for (const plan of prev) {
        const mark = marks[plan.coin] || marks[plan.symbol] || 0;
        if (mark > 0) coinMarks[plan.coin] = mark;
      }
      const next = armDuePlans(prev, now, coinMarks);
      if (next === prev) return prev;
      saveDcaPlans(next);
      return next;
    });
  }, [now, marks]);

  const createPlan = async () => {
    if (amountUsd <= 0 || maxFills < 1) {
      setError('Monto y número de compras tienen que ser válidos.');
      return;
    }
    if (isDcaWeekend() && buyNow) {
      setError('Fin de semana: no registres la primera compra ahora. El libro está delgado. Crea el plan sin “Primera ahora”.');
      return;
    }
    setCreating(true);
    setError(null);
    try {
      const resolved = await resolveDcaSymbol(coin);
      if (!resolved) {
        setError(`No hay ${coin.trim().toUpperCase()}USDT en Binance.`);
        return;
      }
      const started = Date.now();
      const intervalHours = Math.max(1, intervalUnit === 'days' ? intervalValue * 24 : intervalValue);
      const base: DcaPlan = {
        id: `dca-${started}`,
        coin: resolved.coin,
        symbol: resolved.symbol,
        mode,
        amountUsd,
        maxFills,
        intervalHours,
        dipPct: Math.max(0.1, dipPct),
        startedAt: started,
        anchorPrice: resolved.mark,
        dipRef: resolved.mark,
        nextDueAt: mode === 'TIME' ? started + intervalHours * 3600_000 : null,
        fills: [],
        pending: buyNow,
        status: 'ACTIVE',
      };
      const saved = buyNow ? confirmFill(base, resolved.mark, started) : base;
      update([saved, ...plans]);
      setMarks((prev) => ({ ...prev, [resolved.coin]: resolved.mark, [resolved.symbol]: resolved.mark }));
    } catch {
      setError('No se pudo leer el precio.');
    } finally {
      setCreating(false);
    }
  };

  const markOf = (plan: DcaPlan) => marks[plan.coin] || marks[plan.symbol] || 0;

  return (
    <div>
      <h1 className="page-title">DCA</h1>
      <p className="page-subtitle">
        Acumula una tesis a plazos o en dips. No manda órdenes: cuando toque, compras en el exchange
        y marcas Hecho. No lo uses para scalps de 12 minutos. Fin de semana: no DCA.
      </p>
      {isDcaWeekend() && (
        <div
          className="glass-card"
          style={{
            padding: '10px 14px',
            marginBottom: '14px',
            border: '1px solid rgba(245, 158, 11, 0.4)',
            color: 'var(--color-gold)',
            fontSize: 13,
            fontWeight: 700,
          }}
        >
          Thin book de fin de semana. No confirmes fills ni “primera ahora”. El plan puede quedar armado para el lunes.
        </div>
      )}

      <div
        className="glass-card"
        style={{
          padding: '16px 18px',
          marginBottom: '20px',
          position: 'sticky',
          top: 12,
          zIndex: 8,
          border: '1px solid rgba(245, 158, 11, 0.35)',
          background: 'rgba(12, 14, 22, 0.92)',
          backdropFilter: 'blur(12px)',
        }}
      >
        <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 12 }}>
          <Repeat size={16} style={{ color: 'var(--color-gold)' }} />
          <strong style={{ fontSize: 13 }}>Nuevo plan</strong>
        </div>
        <form
          onSubmit={(e) => {
            e.preventDefault();
            createPlan();
          }}
          style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(120px, 1fr))', gap: 10, alignItems: 'end' }}
        >
          <Field label="Moneda">
            <input className="dca-input" value={coin} onChange={(e) => setCoin(e.target.value.toUpperCase())} placeholder="BTC" />
          </Field>
          <Field label="USD por compra">
            <input className="dca-input" type="number" min={1} step="1" value={amountUsd} onChange={(e) => setAmountUsd(Number(e.target.value))} />
          </Field>
          <Field label="Compras máx.">
            <input className="dca-input" type="number" min={1} max={60} value={maxFills} onChange={(e) => setMaxFills(Number(e.target.value))} />
          </Field>
          <Field label="Modo">
            <select className="dca-input" value={mode} onChange={(e) => setMode(e.target.value as DcaMode)}>
              <option value="DIP">Dip %</option>
              <option value="TIME">Tiempo</option>
            </select>
          </Field>
          {mode === 'DIP' ? (
            <Field label="Dip para comprar">
              <input className="dca-input" type="number" min={0.2} step="0.1" value={dipPct} onChange={(e) => setDipPct(Number(e.target.value))} />
            </Field>
          ) : (
            <>
              <Field label="Cada">
                <input className="dca-input" type="number" min={1} value={intervalValue} onChange={(e) => setIntervalValue(Number(e.target.value))} />
              </Field>
              <Field label="Unidad">
                <select className="dca-input" value={intervalUnit} onChange={(e) => setIntervalUnit(e.target.value as 'hours' | 'days')}>
                  <option value="days">días</option>
                  <option value="hours">horas</option>
                </select>
              </Field>
            </>
          )}
          <label style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 12, color: 'var(--text-secondary)', paddingBottom: 8 }}>
            <input type="checkbox" checked={buyNow} onChange={(e) => setBuyNow(e.target.checked)} />
            Primera ahora
          </label>
          <button className="btn btn-primary" type="submit" disabled={creating} style={{ padding: '8px 14px', fontSize: 13 }}>
            {creating ? <Loader2 size={14} style={{ animation: 'spin 1s linear infinite' }} /> : <Repeat size={14} />}
            Crear
          </button>
        </form>
        {error && <div style={{ color: 'var(--color-short)', fontSize: 12, marginTop: 10 }}>{error}</div>}
      </div>

      {active.length === 0 && (
        <div className="glass-card" style={{ padding: '20px 22px', color: 'var(--text-muted)', marginBottom: 16 }}>
          No hay un DCA activo. BTC 5% de dip o $50 cada 7 días es un buen arranque.
        </div>
      )}

      <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
        {active.map((plan) => (
          <PlanCard
            key={plan.id}
            plan={plan}
            mark={markOf(plan)}
            now={now}
            fillPrice={fillPrice[plan.id] ?? ''}
            onFillPrice={(value) => setFillPrice((prev) => ({ ...prev, [plan.id]: value }))}
            onConfirm={() => {
              if (isDcaWeekend()) {
                setError('Fin de semana: DCA prohibido. Salta el fill o espera al lunes.');
                return;
              }
              const typed = parseFloat(fillPrice[plan.id] || '');
              const price = typed > 0 ? typed : markOf(plan);
              if (price <= 0) return;
              update(plans.map((p) => (p.id === plan.id ? confirmFill(p, price, Date.now()) : p)));
              setFillPrice((prev) => ({ ...prev, [plan.id]: '' }));
            }}
            onSkip={() => update(plans.map((p) => (p.id === plan.id ? skipFill(p, markOf(plan), Date.now()) : p)))}
            onStop={() => update(plans.map((p) => (p.id === plan.id ? { ...p, pending: false, status: 'STOPPED' } : p)))}
            onViability={() => onAnalyzeViability?.(plan.coin.replace(/^1000/, ''), 'LONG')}
          />
        ))}
      </div>

      {archived.length > 0 && (
        <div style={{ marginTop: 28 }}>
          <h3 className="chart-title" style={{ marginBottom: 12 }}>Cerrados</h3>
          <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
            {archived.map((plan) => {
              const stats = dcaStats(plan, markOf(plan) || plan.fills[plan.fills.length - 1]?.price || 0);
              return (
                <div key={plan.id} className="glass-card" style={{ padding: '12px 14px', display: 'flex', justifyContent: 'space-between', gap: 12, alignItems: 'center' }}>
                  <div>
                    <strong>{plan.coin}</strong>
                    <span style={{ marginLeft: 8, fontSize: 11, color: plan.status === 'DONE' ? 'var(--color-long)' : 'var(--text-muted)' }}>{plan.status === 'DONE' ? 'Completado' : 'Detenido'}</span>
                    <div style={{ fontSize: 12, color: 'var(--text-muted)', marginTop: 4 }}>
                      {stats.fills} compras · avg {formatDcaPrice(stats.avg)} · {formatUsd(stats.invested)}
                    </div>
                  </div>
                  <button className="btn btn-danger" type="button" onClick={() => update(plans.filter((p) => p.id !== plan.id))} style={{ padding: '6px 10px', fontSize: 12 }}>
                    <Trash2 size={12} />
                  </button>
                </div>
              );
            })}
          </div>
        </div>
      )}

      <style>{`
        .dca-input {
          width: 100%;
          padding: 8px 10px;
          border-radius: 8px;
          border: 1px solid var(--border-color);
          background: rgba(0,0,0,0.25);
          color: inherit;
          font-size: 13px;
        }
      `}</style>
    </div>
  );
}

function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <label style={{ display: 'flex', flexDirection: 'column', gap: 4, fontSize: 11, color: 'var(--text-muted)' }}>
      {label}
      {children}
    </label>
  );
}

function PlanCard({
  plan,
  mark,
  now,
  fillPrice,
  onFillPrice,
  onConfirm,
  onSkip,
  onStop,
  onViability,
}: {
  plan: DcaPlan;
  mark: number;
  now: number;
  fillPrice: string;
  onFillPrice: (value: string) => void;
  onConfirm: () => void;
  onSkip: () => void;
  onStop: () => void;
  onViability: () => void;
}) {
  const stats = useMemo(() => dcaStats(plan, mark), [plan, mark]);
  const trigger = dcaTriggerPrice(plan);
  const dueIn = plan.mode === 'TIME' && plan.nextDueAt ? plan.nextDueAt - now : 0;
  const progress = Math.min(100, (stats.fills / plan.maxFills) * 100);
  const pnlColor = stats.pnl >= 0 ? 'var(--color-long)' : 'var(--color-short)';

  return (
    <div
      className="glass-card"
      style={{
        padding: '16px 18px',
        border: plan.pending ? '1px solid rgba(245, 158, 11, 0.55)' : '1px solid var(--border-color)',
        background: plan.pending ? 'rgba(245, 158, 11, 0.06)' : 'rgba(255,255,255,0.02)',
      }}
    >
      <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'baseline', gap: 10, marginBottom: 12 }}>
        <strong style={{ fontFamily: 'Space Grotesk', fontSize: 22 }}>{plan.coin}</strong>
        <PinButton coin={plan.coin} />
        <span style={{ fontSize: 12, fontWeight: 800, color: 'var(--color-long)' }}>LONG</span>
        <span style={{ fontSize: 12, fontWeight: 800, color: 'var(--color-gold)' }}>
          {plan.mode === 'DIP' ? `DIP ${plan.dipPct}%` : `CADA ${plan.intervalHours >= 24 && plan.intervalHours % 24 === 0 ? `${plan.intervalHours / 24}d` : `${plan.intervalHours}h`}`}
        </span>
        <span style={{ fontSize: 12, color: 'var(--text-muted)' }}>
          {stats.fills}/{plan.maxFills} · {formatUsd(plan.amountUsd)} c/u
        </span>
        <span style={{ marginLeft: 'auto', fontSize: 12, color: plan.pending ? 'var(--color-gold)' : 'var(--text-muted)', fontWeight: 700 }}>
          {plan.pending ? 'PENDIENTE' : plan.mode === 'TIME' ? `próxima ${formatCountdown(dueIn)}` : trigger ? `compra ≤ ${formatDcaPrice(trigger)}` : 'esperando dip'}
        </span>
      </div>

      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(110px, 1fr))', gap: 10, fontSize: 13 }}>
        <Stat label="Mark" value={formatDcaPrice(mark)} />
        <Stat label="Avg" value={formatDcaPrice(stats.avg)} />
        <Stat label="Invertido" value={formatUsd(stats.invested)} />
        <Stat label="Valor" value={formatUsd(stats.value)} />
        <Stat label="PnL" value={stats.fills ? `${formatSignedUsd(stats.pnl)} (${stats.pnlPct >= 0 ? '+' : ''}${stats.pnlPct.toFixed(2)}%)` : '—'} color={stats.fills ? pnlColor : undefined} />
        <Stat label="Qty" value={stats.qty ? stats.qty.toPrecision(6) : '—'} />
      </div>

      <div style={{ marginTop: 12, height: 8, borderRadius: 99, background: 'rgba(255,255,255,0.06)', overflow: 'hidden' }}>
        <div style={{ width: `${progress}%`, height: '100%', background: 'var(--color-gold)', transition: 'width 0.3s ease' }} />
      </div>

      {plan.pending && (
        <div style={{ marginTop: 14, padding: '12px', borderRadius: 10, border: '1px solid rgba(245, 158, 11, 0.35)', background: 'rgba(0,0,0,0.2)' }}>
          <div style={{ fontSize: 13, marginBottom: 8 }}>
            Toca comprar {formatUsd(plan.amountUsd)} de {plan.coin} @ {formatDcaPrice(mark)}. Ejecuta en el exchange y confirma.
          </div>
          <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8, alignItems: 'center' }}>
            <input
              className="dca-input"
              style={{ maxWidth: 160 }}
              placeholder={`Precio ${formatDcaPrice(mark)}`}
              value={fillPrice}
              onChange={(e) => onFillPrice(e.target.value)}
            />
            <button className="btn btn-primary" type="button" onClick={onConfirm} style={{ padding: '8px 12px', fontSize: 13 }}>
              <Check size={14} />
              Hecho
            </button>
            <button className="btn btn-secondary" type="button" onClick={onSkip} style={{ padding: '8px 12px', fontSize: 13 }}>
              <SkipForward size={14} />
              Saltar
            </button>
          </div>
        </div>
      )}

      <div style={{ display: 'flex', gap: 8, marginTop: 12 }}>
        <button className="btn btn-secondary" type="button" onClick={onViability} style={{ padding: '6px 10px', fontSize: 12 }}>1h</button>
        <button className="btn btn-danger" type="button" onClick={onStop} style={{ padding: '6px 10px', fontSize: 12 }}>
          <Square size={12} />
          Detener
        </button>
      </div>

      {plan.fills.length > 0 && (
        <div style={{ marginTop: 12, fontSize: 12, color: 'var(--text-secondary)' }}>
          {plan.fills.slice().reverse().slice(0, 6).map((fill) => (
            <div key={fill.id} style={{ display: 'flex', justifyContent: 'space-between', padding: '4px 0', borderTop: '1px solid rgba(255,255,255,0.04)' }}>
              <span>{new Date(fill.at).toLocaleString()}</span>
              <span>{formatUsd(fill.amountUsd)} @ {formatDcaPrice(fill.price)}</span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

function Stat({ label, value, color }: { label: string; value: string; color?: string }) {
  return (
    <div>
      <div style={{ color: 'var(--text-muted)', fontSize: 11 }}>{label}</div>
      <strong style={{ color: color || 'inherit' }}>{value}</strong>
    </div>
  );
}
