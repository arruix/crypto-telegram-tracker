import { useState } from 'react';
import { getUpdates, updateSignal, deleteSignal } from '../utils/api';
import type { CryptoSignal, SignalUpdate } from '../utils/api';
import { Search, Eye, Filter, ArrowUpRight, ArrowDownRight, Award, Trash2, X, Check, Zap } from 'lucide-react';

interface SignalListProps {
  signals: CryptoSignal[];
  onShowToast: (msg: string) => void;
  onRefresh: () => void;
  onAnalyzeViability: (coin: string, direction: string) => void;
}

export default function SignalList({ signals, onShowToast, onRefresh, onAnalyzeViability }: SignalListProps) {
  const [searchTerm, setSearchTerm] = useState('');
  const [statusFilter, setStatusFilter] = useState('ALL');
  const [only100Filter, setOnly100Filter] = useState(false);
  const [directionFilter, setDirectionFilter] = useState('ALL');

  // Detail Drawer State
  const [selectedSignal, setSelectedSignal] = useState<CryptoSignal | null>(null);
  const [matchedUpdates, setMatchedUpdates] = useState<SignalUpdate[]>([]);
  const [isEditing, setIsEditing] = useState(false);

  // Edit fields
  const [editStatus, setEditStatus] = useState<CryptoSignal['status']>('ACTIVE');
  const [editMaxProfit, setEditMaxProfit] = useState(0);
  const [editMaxTargetHit, setEditMaxTargetHit] = useState(0);
  const [editNotes, setEditNotes] = useState('');

  const handleOpenDrawer = async (signal: CryptoSignal) => {
    setSelectedSignal(signal);
    setIsEditing(false);
    
    // Load edit values
    setEditStatus(signal.status);
    setEditMaxProfit(signal.maxProfitPercent);
    setEditMaxTargetHit(signal.maxTargetHit);
    setEditNotes(signal.notes || '');

    // Fetch matching updates
    try {
      const allUpdates = await getUpdates();
      const filtered = allUpdates.filter(u => u.signalId === signal.id);
      setMatchedUpdates(filtered.reverse()); // Chronological order
    } catch (err) {
      console.error(err);
    }
  };

  const handleCloseDrawer = () => {
    setSelectedSignal(null);
    setMatchedUpdates([]);
  };

  const handleSaveEdit = async () => {
    if (!selectedSignal) return;

    try {
      await updateSignal(selectedSignal.id, {
        status: editStatus,
        maxProfitPercent: editMaxProfit,
        maxTargetHit: editMaxTargetHit,
        notes: editNotes,
      });

      const updated: CryptoSignal = {
        ...selectedSignal,
        status: editStatus,
        maxProfitPercent: editMaxProfit,
        maxTargetHit: editMaxTargetHit,
        reached100Percent: editMaxProfit >= 100,
        notes: editNotes,
      };

      onShowToast(`Señal para ${updated.coin} actualizada correctamente`);
      setSelectedSignal(updated);
      setIsEditing(false);
      onRefresh();
    } catch (err) {
      onShowToast('Error al actualizar la señal en el servidor');
    }
  };

  const handleDeleteSignal = async (id: string) => {
    if (confirm('¿Estás seguro de que deseas eliminar esta señal?')) {
      try {
        await deleteSignal(id);
        onShowToast('Señal eliminada correctamente');
        handleCloseDrawer();
        onRefresh();
      } catch (err) {
        onShowToast('Error al eliminar la señal');
      }
    }
  };

  // Filter logic
  const filteredSignals = signals.filter(s => {
    const matchesSearch = s.coin.toLowerCase().includes(searchTerm.toLowerCase());
    
    let matchesStatus = true;
    if (statusFilter === 'ACTIVE') matchesStatus = s.status === 'ACTIVE';
    else if (statusFilter === 'PROFIT') matchesStatus = s.status === 'CLOSED_PROFIT';
    else if (statusFilter === 'LOSS') matchesStatus = s.status === 'CLOSED_LOSS';

    let matchesDirection = true;
    if (directionFilter === 'LONG') matchesDirection = s.direction === 'LONG';
    else if (directionFilter === 'SHORT') matchesDirection = s.direction === 'SHORT';

    const matches100 = !only100Filter || s.reached100Percent || s.maxProfitPercent >= 100;

    return matchesSearch && matchesStatus && matchesDirection && matches100;
  });

  return (
    <div>
      <h1 className="page-title">Historial de Predicciones</h1>
      <p className="page-subtitle">Explora, busca y audita la base de datos de señales almacenadas.</p>

      {/* Filter Toolbar */}
      <div className="glass-card" style={{ padding: '16px', marginBottom: '24px', display: 'flex', flexWrap: 'wrap', gap: '16px', alignItems: 'center', justifyContent: 'space-between' }}>
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: '12px', alignItems: 'center', flex: 1 }}>
          {/* Search */}
          <div style={{ position: 'relative', width: '220px' }}>
            <Search size={16} style={{ position: 'absolute', left: '12px', top: '50%', transform: 'translateY(-50%)', color: 'var(--text-muted)' }} />
            <input
              type="text"
              placeholder="Buscar moneda (e.g. BTC)..."
              value={searchTerm}
              onChange={(e) => setSearchTerm(e.target.value)}
              className="form-control"
              style={{ paddingLeft: '36px', height: '38px' }}
            />
          </div>

          {/* Direction Filter */}
          <select
            className="form-control"
            value={directionFilter}
            onChange={(e) => setDirectionFilter(e.target.value)}
            style={{ width: '130px', height: '38px', padding: '0 12px' }}
          >
            <option value="ALL">Longs/Shorts</option>
            <option value="LONG">LONG</option>
            <option value="SHORT">SHORT</option>
          </select>

          {/* Status Filter */}
          <select
            className="form-control"
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
            style={{ width: '130px', height: '38px', padding: '0 12px' }}
          >
            <option value="ALL">Todos Estados</option>
            <option value="ACTIVE">Activas</option>
            <option value="PROFIT">Ganancias</option>
            <option value="LOSS">Pérdidas</option>
          </select>

          {/* Checkbox for 100%+ winners */}
          <label style={{ display: 'flex', alignItems: 'center', gap: '8px', cursor: 'pointer', fontSize: '14px', fontWeight: '500', color: 'var(--text-primary)', marginLeft: '8px' }}>
            <input
              type="checkbox"
              checked={only100Filter}
              onChange={(e) => setOnly100Filter(e.target.checked)}
              style={{ accentColor: 'var(--color-gold)', width: '16px', height: '16px' }}
            />
            <Award size={16} className="text-gold" style={{ color: 'var(--color-gold)' }} />
            Solo de ROI ≥ 100%
          </label>
        </div>

        <div style={{ color: 'var(--text-secondary)', fontSize: '13px', fontWeight: '500' }}>
          Encontradas: <strong>{filteredSignals.length}</strong> / {signals.length}
        </div>
      </div>

      {/* Signals Table */}
      <div className="glass-card" style={{ padding: 0 }}>
        {filteredSignals.length === 0 ? (
          <div className="empty-state">
            <Filter className="empty-state-icon" size={48} />
            <div style={{ fontSize: '18px', fontWeight: '600', marginBottom: '8px' }}>Ninguna señal coincide con los filtros</div>
            <div style={{ color: 'var(--text-muted)', fontSize: '14px' }}>Prueba a cambiar tus criterios o importa nuevos datos en el panel superior.</div>
          </div>
        ) : (
          <div className="table-container">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Fecha</th>
                  <th>Moneda</th>
                  <th>Dirección</th>
                  <th>Leverage</th>
                  <th>Precio Entrada</th>
                  <th>Estado</th>
                  <th>Máx Target</th>
                  <th>Máx ROI %</th>
                  <th style={{ textAlign: 'center' }}>Acciones</th>
                </tr>
              </thead>
              <tbody>
                {filteredSignals.map((s) => {
                  const hasGlow = s.reached100Percent || s.maxProfitPercent >= 100;
                  return (
                    <tr key={s.id} style={hasGlow ? { borderLeft: '3px solid var(--color-gold)' } : undefined}>
                      <td style={{ color: 'var(--text-secondary)', whiteSpace: 'nowrap' }}>
                        {new Date(s.date).toLocaleDateString(undefined, { year: 'numeric', month: 'short', day: 'numeric' })}
                      </td>
                      <td style={{ fontWeight: '700', fontFamily: 'Space Grotesk' }}>{s.coin}</td>
                      <td>
                        <span className={`badge ${s.direction === 'LONG' ? 'badge-long' : 'badge-short'}`}>
                          {s.direction === 'LONG' ? <ArrowUpRight size={13} /> : <ArrowDownRight size={13} />}
                          {s.direction}
                        </span>
                      </td>
                      <td style={{ fontFamily: 'Space Grotesk', fontWeight: '500' }}>{s.leverage}</td>
                      <td style={{ fontFamily: 'Space Grotesk' }}>{s.entryPrice}</td>
                      <td>
                        {s.status === 'ACTIVE' && <span className="badge badge-active">ACTIVA</span>}
                        {s.status === 'CLOSED_PROFIT' && <span className="badge badge-profit">GANANCIA</span>}
                        {s.status === 'CLOSED_LOSS' && <span className="badge badge-loss">PÉRDIDA</span>}
                        {s.status === 'CANCELLED' && <span className="badge">CANCELADA</span>}
                      </td>
                      <td style={{ textAlign: 'center', fontWeight: 'bold' }}>
                        {s.maxTargetHit > 0 ? `TP${s.maxTargetHit}` : '-'}
                      </td>
                      <td style={{ fontWeight: '700', fontFamily: 'Space Grotesk' }}>
                        {s.status === 'CLOSED_LOSS' ? (
                          <span style={{ color: 'var(--color-short)' }}>-100%</span>
                        ) : s.maxProfitPercent > 0 ? (
                          <span
                            style={{
                              color: s.maxProfitPercent >= 100 ? 'var(--color-gold)' : 'var(--color-long)',
                              textShadow: s.maxProfitPercent >= 100 ? '0 0 10px rgba(245, 158, 11, 0.2)' : 'none',
                            }}
                          >
                            +{s.maxProfitPercent}%
                          </span>
                        ) : (
                          <span style={{ color: 'var(--text-muted)' }}>0%</span>
                        )}
                      </td>
                      <td style={{ textAlign: 'center' }}>
                        <button className="btn btn-secondary" style={{ padding: '6px 12px', fontSize: '12px' }} onClick={() => handleOpenDrawer(s)}>
                          <Eye size={14} style={{ marginRight: '4px' }} />
                          Detalles
                        </button>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* Drawer Overlay & Panel */}
      {selectedSignal && (
        <>
          <div className="drawer-overlay" onClick={handleCloseDrawer}></div>
          <div className="drawer">
            <div className="drawer-header">
              <h3 className="drawer-title">{selectedSignal.coin} Details</h3>
              <button className="drawer-close" onClick={handleCloseDrawer}>
                <X size={20} />
              </button>
            </div>

            {/* Badges / Header Details */}
            <div style={{ display: 'flex', gap: '10px', marginBottom: '24px', flexWrap: 'wrap' }}>
              <span className={`badge ${selectedSignal.direction === 'LONG' ? 'badge-long' : 'badge-short'}`}>
                {selectedSignal.direction} {selectedSignal.leverage}
              </span>
              {selectedSignal.maxProfitPercent >= 100 && (
                <span className="badge badge-gold">
                  <Award size={13} style={{ marginRight: '4px' }} />
                  HIT 100%+
                </span>
              )}
              {selectedSignal.status === 'ACTIVE' && <span className="badge badge-active">ACTIVA</span>}
              {selectedSignal.status === 'CLOSED_PROFIT' && <span className="badge badge-profit">CERRADA GANANCIA</span>}
              {selectedSignal.status === 'CLOSED_LOSS' && <span className="badge badge-loss">CERRADA PÉRDIDA</span>}
            </div>

            {/* Quick stats grid */}
            <div className="glass-card" style={{ padding: '16px', display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '16px', marginBottom: '24px', fontSize: '14px', background: 'rgba(255,255,255,0.01)' }}>
              <div>
                <span style={{ color: 'var(--text-muted)', fontSize: '11px', display: 'block', textTransform: 'uppercase' }}>Precio Entrada</span>
                <strong style={{ fontSize: '16px', fontFamily: 'Space Grotesk' }}>{selectedSignal.entryPrice} USDT</strong>
              </div>
              <div>
                <span style={{ color: 'var(--text-muted)', fontSize: '11px', display: 'block', textTransform: 'uppercase' }}>Stop Loss</span>
                <strong style={{ fontSize: '16px', fontFamily: 'Space Grotesk', color: 'var(--color-short)' }}>
                  {selectedSignal.stopLoss ? `${selectedSignal.stopLoss} USDT` : 'Unlimited'}
                </strong>
              </div>
              <div>
                <span style={{ color: 'var(--text-muted)', fontSize: '11px', display: 'block', textTransform: 'uppercase' }}>Máximo Profit</span>
                <strong style={{ fontSize: '16px', fontFamily: 'Space Grotesk', color: 'var(--color-long)' }}>
                  +{selectedSignal.maxProfitPercent}% ROI
                </strong>
              </div>
              <div>
                <span style={{ color: 'var(--text-muted)', fontSize: '11px', display: 'block', textTransform: 'uppercase' }}>Fecha de Emisión</span>
                <span style={{ fontSize: '13px' }}>{new Date(selectedSignal.date).toLocaleString()}</span>
              </div>
            </div>

            {/* Targets Progress Bar */}
            <div className="glass-card" style={{ padding: '20px', marginBottom: '24px', background: 'rgba(255,255,255,0.01)' }}>
              <h4 style={{ margin: '0 0 16px 0', fontSize: '14px', textTransform: 'uppercase', color: 'var(--text-secondary)' }}>Fulfillment Targets</h4>
              <div style={{ display: 'flex', flexDirection: 'column', gap: '12px' }}>
                {selectedSignal.targets.map((tp, index) => {
                  const targetNum = index + 1;
                  const isHit = selectedSignal.maxTargetHit >= targetNum;
                  return (
                    <div key={index} style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', padding: '8px 12px', background: isHit ? 'rgba(16, 185, 129, 0.05)' : 'rgba(255,255,255,0.01)', border: '1px solid', borderColor: isHit ? 'rgba(16, 185, 129, 0.15)' : 'var(--border-color)', borderRadius: '8px' }}>
                      <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                        <div style={{ width: '20px', height: '20px', borderRadius: '50%', background: isHit ? 'var(--color-long)' : 'transparent', border: '2px solid', borderColor: isHit ? 'var(--color-long)' : 'var(--text-muted)', display: 'flex', alignItems: 'center', justifyContent: 'center', color: 'white' }}>
                          {isHit && <Check size={12} style={{ margin: 'auto' }} />}
                        </div>
                        <span style={{ fontWeight: '500', fontSize: '13px' }}>Target #{targetNum}</span>
                      </div>
                      <span style={{ fontFamily: 'Space Grotesk', fontSize: '13px', color: isHit ? 'var(--color-long)' : 'var(--text-secondary)' }}>{tp} USDT</span>
                    </div>
                  );
                })}
              </div>
            </div>

            {/* Editable panel toggler */}
            {!isEditing ? (
              <div style={{ display: 'flex', gap: '12px', flexWrap: 'wrap' }}>
                <button 
                  className="btn btn-primary" 
                  style={{ flex: '1 0 100%', background: 'linear-gradient(135deg, var(--color-info), var(--color-long))' }} 
                  onClick={() => {
                    onAnalyzeViability(selectedSignal.coin, selectedSignal.direction);
                    handleCloseDrawer();
                  }}
                >
                  <Zap size={14} style={{ color: 'var(--color-gold)', fill: 'var(--color-gold)' }} />
                  Analizar Viabilidad
                </button>
                <button className="btn btn-secondary" style={{ flex: 1 }} onClick={() => setIsEditing(true)}>
                  Editar Estado
                </button>
                <button className="btn btn-danger" onClick={() => handleDeleteSignal(selectedSignal.id)}>
                  <Trash2 size={16} />
                </button>
              </div>
            ) : (
              <div className="glass-card" style={{ padding: '20px', background: 'rgba(255, 255, 255, 0.02)' }}>
                <h4 style={{ margin: '0 0 16px 0', fontSize: '14px' }}>Modificar Valores de la Señal</h4>

                <div className="form-group">
                  <label className="form-label">Estado</label>
                  <select
                    className="form-control"
                    value={editStatus}
                    onChange={(e) => setEditStatus(e.target.value as CryptoSignal['status'])}
                  >
                    <option value="ACTIVE">Activa</option>
                    <option value="CLOSED_PROFIT">Cerrada en Ganancias</option>
                    <option value="CLOSED_LOSS">Cerrada en Pérdida</option>
                    <option value="CANCELLED">Cancelada</option>
                  </select>
                </div>

                <div className="grid-2">
                  <div className="form-group">
                    <label className="form-label">Máx ROI %</label>
                    <input
                      type="number"
                      className="form-control"
                      value={editMaxProfit}
                      onChange={(e) => setEditMaxProfit(parseFloat(e.target.value) || 0)}
                    />
                  </div>
                  <div className="form-group">
                    <label className="form-label">Máx Target Hit</label>
                    <input
                      type="number"
                      className="form-control"
                      value={editMaxTargetHit}
                      onChange={(e) => setEditMaxTargetHit(parseInt(e.target.value) || 0)}
                      min="0"
                      max={selectedSignal.targets.length}
                    />
                  </div>
                </div>

                <div className="form-group">
                  <label className="form-label">Notas Adicionales</label>
                  <textarea
                    className="form-control"
                    style={{ height: '60px', resize: 'none' }}
                    value={editNotes}
                    onChange={(e) => setEditNotes(e.target.value)}
                  />
                </div>

                <div style={{ display: 'flex', gap: '12px', marginTop: '8px' }}>
                  <button className="btn btn-primary" style={{ flex: 1 }} onClick={handleSaveEdit}>
                    Guardar
                  </button>
                  <button className="btn btn-secondary" onClick={() => setIsEditing(false)}>
                    Cancelar
                  </button>
                </div>
              </div>
            )}

            {/* Matched Telegram Updates Timeline */}
            <div style={{ marginTop: '32px' }}>
              <h4 style={{ margin: '0 0 16px 0', fontSize: '14px', textTransform: 'uppercase', color: 'var(--text-secondary)' }}>Historial de Actualizaciones (Telegram)</h4>
              {matchedUpdates.length === 0 ? (
                <div style={{ color: 'var(--text-muted)', fontSize: '13px', fontStyle: 'italic', padding: '16px', background: 'rgba(255,255,255,0.01)', border: '1px dashed var(--border-color)', borderRadius: '8px' }}>
                  No se registraron mensajes de actualización vinculados a esta señal.
                </div>
              ) : (
                <div className="timeline">
                  {matchedUpdates.map((u) => {
                    const isSL = /Stop\s*Loss/i.test(u.rawText) || /SL\s*(?:Hit|Reached|Done)/i.test(u.rawText) || u.rawText.includes('❌');
                    return (
                      <div className="timeline-item" key={u.id}>
                        <div className={`timeline-dot ${isSL ? 'danger' : 'success'}`}></div>
                        <div className="timeline-content">
                          <div className="timeline-title">
                            {isSL ? 'Alerta de Stop Loss' : `Target #${u.targetHit} Alcanzado`}
                          </div>
                          <div className="timeline-desc" style={{ fontFamily: 'monospace', fontSize: '12px', color: 'var(--text-primary)', background: 'rgba(0,0,0,0.15)', padding: '6px 10px', borderRadius: '6px', margin: '4px 0' }}>
                            {u.rawText.split('\n')[0] /* show first line of update text */}
                          </div>
                          <div className="timeline-date">{new Date(u.date).toLocaleString()}</div>
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}
            </div>
          </div>
        </>
      )}
    </div>
  );
}
