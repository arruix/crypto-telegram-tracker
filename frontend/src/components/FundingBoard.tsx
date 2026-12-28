import { useEffect, useState } from 'react';
import { getFundingBoard } from '../utils/api';
import type { FundingBoard as FundingBoardData, FundingBoardRow } from '../utils/api';
import { Timer, Clock, Flame, Loader2, RefreshCw, ArrowDownToLine } from 'lucide-react';
import { PinButton } from '../utils/pinnedCoin';

interface FundingBoardProps {
  onAnalyzeViability?: (coin: string, direction: string) => void;
}

function etaFromMs(msLeft: number): string {
  const sec = Math.max(0, Math.floor(msLeft / 1000));
  const hours = Math.floor(sec / 3600);
  const minutes = Math.floor((sec % 3600) / 60);
  const seconds = sec % 60;
  if (hours > 0) return `${hours}h ${String(minutes).padStart(2, '0')}m`;
  if (minutes > 0) return `${minutes}m ${String(seconds).padStart(2, '0')}s`;
  return `${seconds}s`;
}

function collectCopy(row: FundingBoardRow) {
  if (row.collect_side === 'SHORT') {
    return { badge: 'Cobra SHORT', hint: 'Los longs pagan', tone: 'var(--color-short)' };
  }
  if (row.collect_side === 'LONG') {
    return { badge: 'Cobra LONG', hint: 'Los shorts pagan', tone: 'var(--color-long)' };
  }
  return { badge: 'Neutro', hint: 'Funding ~0', tone: 'var(--text-muted)' };
}

function FundingRow({
  row,
  now,
  onPick,
}: {
  row: FundingBoardRow;
  now: number;
  onPick?: (coin: string, direction: string) => void;
}) {
  const copy = collectCopy(row);
  const msLeft = row.next_funding_time - now;
  const rateColor = row.funding_rate > 0 ? 'var(--color-short)' : row.funding_rate < 0 ? 'var(--color-long)' : 'var(--text-primary)';

  return (
    <button
      type="button"
      onClick={() => onPick?.(row.coin, row.collect_side === 'NEUTRAL' ? 'LONG' : row.collect_side)}
      style={{
        display: 'grid',
        gridTemplateColumns: '88px 1fr auto',
        gap: '10px',
        alignItems: 'center',
        width: '100%',
        textAlign: 'left',
        padding: '10px 12px',
        borderRadius: '10px',
        border: '1px solid var(--border-color)',
        background: 'rgba(255,255,255,0.02)',
        cursor: onPick ? 'pointer' : 'default',
        color: 'inherit',
      }}
    >
      <div>
        <div style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
          <strong style={{ fontFamily: 'Space Grotesk', fontSize: '13px', color: 'var(--text-primary)' }}>{row.coin}</strong>
          <PinButton coin={row.coin} size={11} />
        </div>
        <div style={{ fontSize: '10px', color: 'var(--text-muted)', marginTop: '2px' }}>{row.interval_hours}h</div>
      </div>
      <div>
        <div style={{ fontSize: '11px', fontWeight: 700, color: copy.tone, textTransform: 'uppercase' }}>{copy.badge}</div>
        <div style={{ fontSize: '11px', color: 'var(--text-muted)' }}>{copy.hint} · {etaFromMs(msLeft)}</div>
      </div>
      <strong style={{ fontFamily: 'Space Grotesk', fontSize: '13px', color: rateColor, whiteSpace: 'nowrap' }}>
        {row.funding_rate >= 0 ? '+' : ''}{row.funding_rate_pct.toFixed(4)}%
      </strong>
    </button>
  );
}

export default function FundingBoard({ onAnalyzeViability }: FundingBoardProps) {
  const [data, setData] = useState<FundingBoardData | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [now, setNow] = useState(Date.now());

  const load = async () => {
    try {
      const board = await getFundingBoard();
      setData(board);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'No se pudo cargar el funding');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    load();
    const refresh = setInterval(load, 30000);
    const tick = setInterval(() => setNow(Date.now()), 1000);
    return () => {
      clearInterval(refresh);
      clearInterval(tick);
    };
  }, []);

  return (
    <div>
      <h1 className="page-title">Tasa de financiación</h1>
      <p className="page-subtitle">
        Perpetuos USDT de Binance. Si el funding es positivo, abre SHORT para cobrar. Si es negativo, abre LONG.
      </p>

      <div style={{ display: 'flex', alignItems: 'center', gap: '10px', marginBottom: '18px', color: 'var(--text-muted)', fontSize: '12px' }}>
        {loading ? <Loader2 size={14} style={{ animation: 'spin 1s linear infinite' }} /> : <RefreshCw size={14} />}
        <span>{data ? `${data.count} contratos · se actualiza cada 30s` : 'Cargando Binance…'}</span>
      </div>

      {error && (
        <div className="glass-card" style={{ padding: '16px 20px', marginBottom: '16px', color: 'var(--color-short)' }}>
          {error}
        </div>
      )}

      <div className="metrics-grid" style={{ marginBottom: '20px' }}>
        <div className="glass-card metric-card">
          <div className="metric-header">
            <span className="metric-title">Cómo se cobra</span>
            <div className="metric-icon-box">
              <ArrowDownToLine size={18} style={{ color: 'var(--color-gold)' }} />
            </div>
          </div>
          <div style={{ fontSize: '13px', lineHeight: 1.5, color: 'var(--text-secondary)' }}>
            Funding positivo: los <strong style={{ color: 'var(--color-short)' }}>LONG pagan</strong>, tú cobras en SHORT.
            Funding negativo: los <strong style={{ color: 'var(--color-long)' }}>SHORT pagan</strong>, tú cobras en LONG.
          </div>
        </div>
      </div>

      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(320px, 1fr))', gap: '18px' }}>
        <div className="glass-card" style={{ padding: '20px 22px' }}>
          <h3 className="chart-title" style={{ display: 'flex', alignItems: 'center', gap: '8px', marginBottom: '6px' }}>
            <Timer size={18} style={{ color: 'var(--color-gold)' }} />
            Próximas a pagar
          </h3>
          <p style={{ fontSize: '12px', color: 'var(--text-muted)', margin: '0 0 14px' }}>
            Las que liquidan funding más pronto. Entre las del mismo horario, primero las de mayor tasa.
          </p>
          <div style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
            {(data?.soonest ?? []).map((row) => (
              <FundingRow key={`soon-${row.symbol}`} row={row} now={now} onPick={onAnalyzeViability} />
            ))}
          </div>
        </div>

        <div className="glass-card" style={{ padding: '20px 22px' }}>
          <h3 className="chart-title" style={{ display: 'flex', alignItems: 'center', gap: '8px', marginBottom: '6px' }}>
            <Clock size={18} style={{ color: 'var(--color-info)' }} />
            Más tardadas
          </h3>
          <p style={{ fontSize: '12px', color: 'var(--text-muted)', margin: '0 0 14px' }}>
            Las que acaban de pagar o tienen el intervalo más largo hasta el siguiente cobro.
          </p>
          <div style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
            {(data?.latest ?? []).map((row) => (
              <FundingRow key={`late-${row.symbol}`} row={row} now={now} onPick={onAnalyzeViability} />
            ))}
          </div>
        </div>
      </div>

      <div className="glass-card" style={{ padding: '20px 22px', marginTop: '18px' }}>
        <h3 className="chart-title" style={{ display: 'flex', alignItems: 'center', gap: '8px', marginBottom: '6px' }}>
          <Flame size={18} style={{ color: 'var(--color-short)' }} />
          Mayor tasa ahora
        </h3>
        <p style={{ fontSize: '12px', color: 'var(--text-muted)', margin: '0 0 14px' }}>
          Las más jugosas en valor absoluto, da igual si pagan en 10 minutos o en 7 horas.
        </p>
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(280px, 1fr))', gap: '8px' }}>
          {(data?.highest_abs ?? []).map((row) => (
            <FundingRow key={`abs-${row.symbol}`} row={row} now={now} onPick={onAnalyzeViability} />
          ))}
        </div>
      </div>
    </div>
  );
}
