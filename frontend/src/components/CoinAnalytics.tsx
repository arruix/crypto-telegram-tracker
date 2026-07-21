import { useState } from 'react';
import type { CryptoSignal } from '../utils/api';
import { ChevronDown, ChevronUp, AlertCircle, Coins, Award, TrendingUp } from 'lucide-react';

interface CoinMetric {
  coin: string;
  totalSignals: number;
  activeSignals: number;
  closedSignals: number;
  winningSignals: number;
  losingSignals: number;
  winRate: number;
  avgProfit: number;
  totalProfit: number;
  winners100Count: number;
}

interface CoinAnalyticsProps {
  signals: CryptoSignal[];
}

export default function CoinAnalytics({ signals }: CoinAnalyticsProps) {
  const [sortField, setSortField] = useState<keyof CoinMetric>('totalProfit');
  const [sortOrder, setSortOrder] = useState<'asc' | 'desc'>('desc');

  // Group signals by coin directly in render
  const groups: { [coin: string]: CryptoSignal[] } = {};
  signals.forEach((s) => {
    if (!groups[s.coin]) {
      groups[s.coin] = [];
    }
    groups[s.coin].push(s);
  });

  // Calculate metrics for each coin group
  const metrics: CoinMetric[] = Object.keys(groups).map((coin) => {
    const coinSignals = groups[coin];
    const totalSignals = coinSignals.length;
    const activeSignals = coinSignals.filter((s) => s.status === 'ACTIVE').length;
    const closedSignals = coinSignals.filter((s) => s.status !== 'ACTIVE' && s.status !== 'CANCELLED');
    const winningSignals = closedSignals.filter((s) => s.status === 'CLOSED_PROFIT').length;
    const losingSignals = closedSignals.filter((s) => s.status === 'CLOSED_LOSS').length;

    const winRate = closedSignals.length > 0 ? Math.round((winningSignals / closedSignals.length) * 100) : 0;
    
    const winners100Count = coinSignals.filter(
      (s) => s.reached100Percent || s.maxProfitPercent >= 100
    ).length;

    const winningSubs = closedSignals.filter((s) => s.status === 'CLOSED_PROFIT');
    const avgProfit =
      winningSubs.length > 0
        ? Math.round(winningSubs.reduce((acc, s) => acc + s.maxProfitPercent, 0) / winningSubs.length)
        : 0;

    // Cumulative profit (Wins add max profit, losses subtract -100%)
    const totalProfit = closedSignals.reduce((sum, s) => {
      return sum + (s.status === 'CLOSED_PROFIT' ? s.maxProfitPercent : -100);
    }, 0);

    return {
      coin,
      totalSignals,
      activeSignals,
      closedSignals: closedSignals.length,
      winningSignals,
      losingSignals,
      winRate,
      avgProfit,
      totalProfit,
      winners100Count,
    };
  });

  const handleSort = (field: keyof CoinMetric) => {
    if (sortField === field) {
      setSortOrder(sortOrder === 'asc' ? 'desc' : 'asc');
    } else {
      setSortField(field);
      setSortOrder('desc');
    }
  };

  const sortedMetrics = [...metrics].sort((a, b) => {
    const valA = a[sortField];
    const valB = b[sortField];

    if (typeof valA === 'string' && typeof valB === 'string') {
      return sortOrder === 'asc' ? valA.localeCompare(valB) : valB.localeCompare(valA);
    }
    
    if (typeof valA === 'number' && typeof valB === 'number') {
      return sortOrder === 'asc' ? valA - valB : valB - valA;
    }

    return 0;
  });

  const renderSortArrow = (field: keyof CoinMetric) => {
    if (sortField !== field) return null;
    return sortOrder === 'asc' ? <ChevronUp size={14} style={{ marginLeft: '4px' }} /> : <ChevronDown size={14} style={{ marginLeft: '4px' }} />;
  };

  return (
    <div>
      <h1 className="page-title">Estadísticas por Moneda</h1>
      <p className="page-subtitle">Rendimiento agrupado por criptoactivo para identificar cuáles son los más rentables.</p>

      {/* Overview stats cards */}
      <div className="metrics-grid">
        <div className="glass-card metric-card">
          <div className="metric-header">
            <span className="metric-title">Monedas Analizadas</span>
            <div className="metric-icon-box">
              <Coins size={18} style={{ color: 'var(--color-info)' }} />
            </div>
          </div>
          <div className="metric-value">{metrics.length}</div>
          <div className="metric-footer">
            <span>Activos diferentes en cartera</span>
          </div>
        </div>

        <div className="glass-card metric-card long-border">
          <div className="metric-header">
            <span className="metric-title">Top Rentabilidad</span>
            <div className="metric-icon-box">
              <TrendingUp size={18} />
            </div>
          </div>
          <div className="metric-value" style={{ color: 'var(--color-long)' }}>
            {metrics.length > 0
              ? [...metrics].sort((a, b) => b.totalProfit - a.totalProfit)[0]?.coin
              : '-'}
          </div>
          <div className="metric-footer">
            <span>
              Con +
              {metrics.length > 0
                ? [...metrics].sort((a, b) => b.totalProfit - a.totalProfit)[0]?.totalProfit
                : 0}
              % de ganancia acumulada
            </span>
          </div>
        </div>

        <div className="glass-card metric-card gold-border">
          <div className="metric-header">
            <span className="metric-title">Top 100%+ Predicciones</span>
            <div className="metric-icon-box">
              <Award size={18} />
            </div>
          </div>
          <div className="metric-value" style={{ color: 'var(--color-gold)' }}>
            {metrics.length > 0 && [...metrics].sort((a, b) => b.winners100Count - a.winners100Count)[0]?.winners100Count > 0
              ? [...metrics].sort((a, b) => b.winners100Count - a.winners100Count)[0]?.coin
              : '-'}
          </div>
          <div className="metric-footer">
            <span>
              {metrics.length > 0
                ? [...metrics].sort((a, b) => b.winners100Count - a.winners100Count)[0]?.winners100Count
                : 0}{' '}
              trades superiores al 100%
            </span>
          </div>
        </div>
      </div>

      {/* Main Stats Table */}
      <div className="glass-card" style={{ padding: 0 }}>
        {sortedMetrics.length === 0 ? (
          <div className="empty-state">
            <AlertCircle className="empty-state-icon" size={48} />
            <div style={{ fontSize: '18px', fontWeight: '600', marginBottom: '8px' }}>Sin estadísticas disponibles</div>
            <div style={{ color: 'var(--text-muted)', fontSize: '14px' }}>Importa señales en la pestaña de Importación para ver el rendimiento por moneda.</div>
          </div>
        ) : (
          <div className="table-container">
            <table className="data-table">
              <thead>
                <tr>
                  <th style={{ cursor: 'pointer' }} onClick={() => handleSort('coin')}>
                    <div style={{ display: 'flex', alignItems: 'center' }}>
                      Activo / Par {renderSortArrow('coin')}
                    </div>
                  </th>
                  <th style={{ cursor: 'pointer', textAlign: 'center' }} onClick={() => handleSort('totalSignals')}>
                    <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
                      Señales {renderSortArrow('totalSignals')}
                    </div>
                  </th>
                  <th style={{ cursor: 'pointer', textAlign: 'center' }} onClick={() => handleSort('activeSignals')}>
                    <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
                      Activas {renderSortArrow('activeSignals')}
                    </div>
                  </th>
                  <th style={{ cursor: 'pointer', textAlign: 'center' }} onClick={() => handleSort('winRate')}>
                    <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
                      Win Rate {renderSortArrow('winRate')}
                    </div>
                  </th>
                  <th style={{ cursor: 'pointer', textAlign: 'center' }} onClick={() => handleSort('avgProfit')}>
                    <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
                      ROI Promedio (Ganadoras) {renderSortArrow('avgProfit')}
                    </div>
                  </th>
                  <th style={{ cursor: 'pointer', textAlign: 'center' }} onClick={() => handleSort('winners100Count')}>
                    <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
                      Ganadoras ≥ 100% {renderSortArrow('winners100Count')}
                    </div>
                  </th>
                  <th style={{ cursor: 'pointer', textAlign: 'right' }} onClick={() => handleSort('totalProfit')}>
                    <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'flex-end' }}>
                      ROI Acumulado {renderSortArrow('totalProfit')}
                    </div>
                  </th>
                </tr>
              </thead>
              <tbody>
                {sortedMetrics.map((m) => {
                  return (
                    <tr key={m.coin}>
                      <td style={{ fontWeight: '700', fontFamily: 'Space Grotesk', fontSize: '15px' }}>{m.coin}</td>
                      <td style={{ textAlign: 'center', fontFamily: 'Space Grotesk' }}>{m.totalSignals}</td>
                      <td style={{ textAlign: 'center', fontFamily: 'Space Grotesk' }}>
                        {m.activeSignals > 0 ? (
                          <span className="badge badge-active" style={{ padding: '2px 8px', fontSize: '11px' }}>
                            {m.activeSignals} activa
                          </span>
                        ) : (
                          '-'
                        )}
                      </td>
                      <td style={{ textAlign: 'center' }}>
                        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'center', gap: '8px' }}>
                          <span style={{ fontWeight: '600', color: m.winRate >= 70 ? 'var(--color-long)' : m.winRate >= 50 ? 'var(--color-info)' : 'var(--text-secondary)' }}>
                            {m.winRate}%
                          </span>
                          <div style={{ width: '60px', height: '6px', background: 'rgba(255,255,255,0.05)', borderRadius: '3px', overflow: 'hidden' }}>
                            <div style={{ width: `${m.winRate}%`, height: '100%', background: m.winRate >= 70 ? 'var(--color-long)' : 'var(--color-info)', borderRadius: '3px' }}></div>
                          </div>
                        </div>
                      </td>
                      <td style={{ textAlign: 'center', fontWeight: '600', color: 'var(--color-long)', fontFamily: 'Space Grotesk' }}>
                        {m.avgProfit > 0 ? `+${m.avgProfit}%` : '0%'}
                      </td>
                      <td style={{ textAlign: 'center', fontWeight: 'bold' }}>
                        {m.winners100Count > 0 ? (
                          <span className="badge badge-gold" style={{ padding: '3px 8px', fontSize: '11px' }}>
                            {m.winners100Count} trades
                          </span>
                        ) : (
                          '-'
                        )}
                      </td>
                      <td style={{ textAlign: 'right', fontWeight: '700', fontFamily: 'Space Grotesk', fontSize: '15px' }}>
                        {m.totalProfit > 0 ? (
                          <span style={{ color: 'var(--color-long)' }}>+{m.totalProfit}%</span>
                        ) : m.totalProfit < 0 ? (
                          <span style={{ color: 'var(--color-short)' }}>{m.totalProfit}%</span>
                        ) : (
                          <span style={{ color: 'var(--text-muted)' }}>0%</span>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
