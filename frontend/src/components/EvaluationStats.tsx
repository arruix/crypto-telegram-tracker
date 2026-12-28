import { useEffect, useState } from 'react';
import { fetchEvaluationStats, runSignalEvaluation, type EvaluationStatsResponse } from '../utils/api';
import { RefreshCw, AlertTriangle, CheckCircle2, XCircle, BarChart3 } from 'lucide-react';

export default function EvaluationStats() {
  const [data, setData] = useState<EvaluationStatsResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await fetchEvaluationStats();
      setData(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Error cargando evaluación');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    load();
  }, []);

  const handleRunBatch = async () => {
    setRunning(true);
    setError(null);
    try {
      const res = await runSignalEvaluation(50);
      setData(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Error evaluando señales');
    } finally {
      setRunning(false);
    }
  };

  const real = data?.real_evaluation;
  const ch = data?.channel_reported;

  return (
    <div style={{ padding: '20px', maxWidth: '1200px', margin: '0 auto' }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '16px', flexWrap: 'wrap', gap: '12px' }}>
        <div>
          <h2 style={{ display: 'flex', alignItems: 'center', gap: '8px', margin: 0 }}>
            <BarChart3 size={22} /> Evaluación Real vs Canal (Velas Binance Futures)
          </h2>
          <p style={{ margin: '4px 0 0', opacity: 0.75, fontSize: '13px' }}>
            Evalúa TP1 vs SL (1.5× ATR 1H), comisiones taker 0.05%/lado, misma vela = SL, expiración 7 días.
          </p>
        </div>
        <button
          onClick={handleRunBatch}
          disabled={running}
          style={{
            display: 'flex', alignItems: 'center', gap: '6px', padding: '8px 14px',
            borderRadius: '8px', border: '1px solid rgba(255,255,255,0.15)',
            background: 'var(--accent-primary, #3b82f6)', color: '#fff', cursor: running ? 'wait' : 'pointer'
          }}
        >
          <RefreshCw size={15} />
          {running ? 'Evaluando 50 señales...' : 'Evaluar 50 señales más'}
        </button>
      </div>

      {error && (
        <div style={{ padding: '12px', borderRadius: '8px', background: 'rgba(239,68,68,0.15)', color: '#fca5a5', marginBottom: '16px' }}>
          {error}
        </div>
      )}

      {loading && !data ? (
        <div style={{ padding: '24px', opacity: 0.7 }}>Cargando estadísticas de evaluación...</div>
      ) : data && real && ch ? (
        <>
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: '12px', marginBottom: '20px' }}>
            <div className='card' style={{ padding: '14px' }}>
              <div style={{ fontSize: '12px', opacity: 0.7 }}>Win Rate Reportado (Canal)</div>
              <div style={{ fontSize: '26px', fontWeight: 700, color: '#fbbf24' }}>{ch.win_rate_pct}%</div>
              <div style={{ fontSize: '12px', opacity: 0.75 }}>
                {ch.closed_profit}W / {ch.closed_loss}L · {ch.active} activas (total {data.total_signals_in_db})
              </div>
            </div>
            <div className='card' style={{ padding: '14px' }}>
              <div style={{ fontSize: '12px', opacity: 0.7 }}>Win Rate Real (Velas 15m)</div>
              <div style={{ fontSize: '26px', fontWeight: 700, color: real.win_rate_pct >= 50 ? '#34d399' : '#f87171' }}>
                {real.win_rate_pct}%
              </div>
              <div style={{ fontSize: '12px', opacity: 0.75 }}>
                {real.wins}W / {real.losses}L · {real.expired} exp · {real.no_data} sin datos
              </div>
            </div>
            <div className='card' style={{ padding: '14px' }}>
              <div style={{ fontSize: '12px', opacity: 0.7 }}>Expectancy / R Promedio</div>
              <div style={{ fontSize: '26px', fontWeight: 700, color: real.expectancy_r >= 0 ? '#34d399' : '#f87171' }}>
                {real.expectancy_r >= 0 ? '+' : ''}{real.expectancy_r}R
              </div>
              <div style={{ fontSize: '12px', opacity: 0.75 }}>
                Avg Win: +{real.avg_win_r}R · Avg Loss: {real.avg_loss_r}R
              </div>
            </div>
            <div className='card' style={{ padding: '14px' }}>
              <div style={{ fontSize: '12px', opacity: 0.7 }}>LONG vs SHORT (Real)</div>
              <div style={{ fontSize: '14px', marginTop: '6px' }}>
                <strong>LONG:</strong> {data.by_direction.LONG.win_rate_pct}% ({data.by_direction.LONG.wins}W/{data.by_direction.LONG.losses}L) · {data.by_direction.LONG.expectancy_r}R
              </div>
              <div style={{ fontSize: '14px', marginTop: '4px' }}>
                <strong>SHORT:</strong> {data.by_direction.SHORT.win_rate_pct}% ({data.by_direction.SHORT.wins}W/{data.by_direction.SHORT.losses}L) · {data.by_direction.SHORT.expectancy_r}R
              </div>
            </div>
          </div>

          {real.expectancy_r < 0 && real.decided > 0 && (
            <div style={{ display: 'flex', alignItems: 'center', gap: '8px', padding: '10px 14px', borderRadius: '8px', background: 'rgba(251,191,36,0.12)', color: '#fde68a', marginBottom: '18px', fontSize: '13px' }}>
              <AlertTriangle size={16} />
              <span>Expectativa negativa ({real.expectancy_r}R): el TP1 es pequeño frente al Stop Loss por ATR, por lo que las pérdidas superan a las ganancias tras comisiones.</span>
            </div>
          )}

          <div className='card' style={{ padding: '16px', marginBottom: '20px', overflowX: 'auto' }}>
            <h3 style={{ marginTop: 0, marginBottom: '10px', fontSize: '15px' }}>Por Moneda (Top evaluadas)</h3>
            <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: '13px' }}>
              <thead>
                <tr style={{ textAlign: 'left', borderBottom: '1px solid rgba(255,255,255,0.1)' }}>
                  <th style={{ padding: '6px' }}>Moneda</th>
                  <th style={{ padding: '6px' }}>Evaluadas</th>
                  <th style={{ padding: '6px' }}>W / L</th>
                  <th style={{ padding: '6px' }}>Win Rate</th>
                  <th style={{ padding: '6px' }}>Expectancy</th>
                </tr>
              </thead>
              <tbody>
                {data.by_coin.slice(0, 12).map((c) => (
                  <tr key={c.coin} style={{ borderBottom: '1px solid rgba(255,255,255,0.05)' }}>
                    <td style={{ padding: '6px', fontWeight: 600 }}>{c.coin}</td>
                    <td style={{ padding: '6px' }}>{c.decided}</td>
                    <td style={{ padding: '6px' }}>{c.wins}W / {c.losses}L</td>
                    <td style={{ padding: '6px' }}>{c.win_rate_pct}%</td>
                    <td style={{ padding: '6px', color: c.expectancy_r >= 0 ? '#34d399' : '#f87171' }}>
                      {c.expectancy_r >= 0 ? '+' : ''}{c.expectancy_r}R
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div className='card' style={{ padding: '16px', overflowX: 'auto' }}>
            <h3 style={{ marginTop: 0, marginBottom: '10px', fontSize: '15px' }}>Últimas Señales Evaluadas (Canal vs Real)</h3>
            <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: '12px' }}>
              <thead>
                <tr style={{ textAlign: 'left', borderBottom: '1px solid rgba(255,255,255,0.1)' }}>
                  <th style={{ padding: '6px' }}>Fecha</th>
                  <th style={{ padding: '6px' }}>Moneda</th>
                  <th style={{ padding: '6px' }}>Dir</th>
                  <th style={{ padding: '6px' }}>Canal</th>
                  <th style={{ padding: '6px' }}>Real</th>
                  <th style={{ padding: '6px' }}>Real R</th>
                  <th style={{ padding: '6px' }}>SL</th>
                </tr>
              </thead>
              <tbody>
                {data.recent_evaluations.slice(0, 20).map((row) => (
                  <tr key={row.signal_id} style={{ borderBottom: '1px solid rgba(255,255,255,0.05)' }}>
                    <td style={{ padding: '6px' }}>{row.date ? row.date.slice(0, 16).replace('T', ' ') : '-'}</td>
                    <td style={{ padding: '6px', fontWeight: 600 }}>{row.coin}</td>
                    <td style={{ padding: '6px' }}>{row.direction}</td>
                    <td style={{ padding: '6px', opacity: 0.8 }}>{row.channel_status}</td>
                    <td style={{ padding: '6px', display: 'flex', alignItems: 'center', gap: '4px', color: row.real_outcome === 'WIN' ? '#34d399' : row.real_outcome === 'LOSS' ? '#f87171' : '#9ca3af' }}>
                      {row.real_outcome === 'WIN' && <CheckCircle2 size={13} />}
                      {row.real_outcome === 'LOSS' && <XCircle size={13} />}
                      {row.real_outcome}
                    </td>
                    <td style={{ padding: '6px', color: (row.real_r ?? 0) >= 0 ? '#34d399' : '#f87171' }}>
                      {row.real_r !== null && row.real_r !== undefined ? `${row.real_r >= 0 ? '+' : ''}${row.real_r}R` : '-'}
                    </td>
                    <td style={{ padding: '6px', opacity: 0.75 }}>{row.sl_method || '-'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      ) : null}
    </div>
  );
}
