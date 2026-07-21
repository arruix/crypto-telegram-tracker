import { useState } from 'react';
import { syncChannelHistory, resetDatabase, getSignals } from '../utils/api';
import { Trash2, Download, RefreshCw, CheckCircle, ShieldCheck } from 'lucide-react';

interface ParserWorkspaceProps {
  onShowToast: (msg: string) => void;
  onRefresh?: () => void;
}

export default function ParserWorkspace({ onShowToast, onRefresh }: ParserWorkspaceProps) {
  const [syncLimit, setSyncLimit] = useState(300);
  const [isSyncing, setIsSyncing] = useState(false);
  const [syncResult, setSyncResult] = useState<{
    signalsImported: number;
    updatesImported: number;
    totalSignals: number;
    totalUpdates: number;
  } | null>(null);

  const handleSync = async () => {
    setIsSyncing(true);
    setSyncResult(null);
    try {
      const result = await syncChannelHistory(syncLimit);
      setSyncResult(result);
      onShowToast(`Sincronización exitosa: +${result.signalsImported} señales`);
      if (onRefresh) onRefresh();
    } catch (err: any) {
      onShowToast(err.message || 'Error al conectar con el servidor de Telegram');
      console.error(err);
    } finally {
      setIsSyncing(false);
    }
  };

  const handleClearDatabase = async () => {
    if (confirm('¿Estás seguro de que deseas vaciar la base de datos por completo? Se borrarán todas las señales en SQLite.')) {
      try {
        await resetDatabase();
        onShowToast('Base de datos SQLite restablecida por completo');
        setSyncResult(null);
        if (onRefresh) onRefresh();
      } catch (err) {
        onShowToast('Error al reiniciar base de datos');
      }
    }
  };

  const handleExportDB = async () => {
    try {
      const signals = await getSignals();
      const dataStr = JSON.stringify(signals, null, 2);
      const dataUri = 'data:application/json;charset=utf-8,' + encodeURIComponent(dataStr);
      const exportFileDefaultName = `crypto_signals_sqlite_backup_${new Date().toISOString().slice(0, 10)}.json`;

      const linkElement = document.createElement('a');
      linkElement.setAttribute('href', dataUri);
      linkElement.setAttribute('download', exportFileDefaultName);
      linkElement.click();
      onShowToast('Copia de seguridad descargada');
    } catch (err) {
      onShowToast('Error al exportar base de datos');
    }
  };

  return (
    <div>
      <h1 className="page-title">Sincronización & Streaming</h1>
      <p className="page-subtitle">Sincroniza el historial del canal o gestiona el estado de tu conexión en tiempo real.</p>

      <div className="importer-container" style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '24px' }}>
        {/* Sync Panel */}
        <div className="glass-card" style={{ display: 'flex', flexDirection: 'column' }}>
          <h3 className="chart-title" style={{ marginBottom: '8px', display: 'flex', alignItems: 'center', gap: '8px' }}>
            <RefreshCw size={20} className="text-info" />
            Sincronizar Historial del Canal
          </h3>
          <p className="chart-subtitle" style={{ marginBottom: '24px' }}>
            Usa Telethon para jalar directamente los mensajes anteriores del canal de Telegram, procesar las señales y vincular sus resultados.
          </p>

          <div style={{ flex: 1, display: 'flex', flexDirection: 'column', justifyContent: 'center' }}>
            <div className="form-group">
              <label className="form-label">Límite de mensajes a descargar</label>
              <input
                type="number"
                className="form-control"
                value={syncLimit}
                onChange={(e) => setSyncLimit(parseInt(e.target.value) || 100)}
                disabled={isSyncing}
                min="10"
                max="2000"
              />
              <span style={{ fontSize: '11px', color: 'var(--text-muted)', marginTop: '4px', display: 'block' }}>
                Un número mayor tardará unos segundos más pero asegura traer trades más antiguos.
              </span>
            </div>

            <button
              className="btn btn-primary"
              style={{ width: '100%', display: 'flex', justifyContent: 'center', alignItems: 'center', gap: '8px', marginTop: '16px' }}
              disabled={isSyncing}
              onClick={handleSync}
            >
              {isSyncing ? (
                <>
                  <RefreshCw size={16} className="animate-spin" />
                  Sincronizando con Telegram...
                </>
              ) : (
                'Comenzar Sincronización'
              )}
            </button>

            {syncResult && (
              <div style={{ marginTop: '24px', background: 'rgba(16, 185, 129, 0.05)', padding: '16px', borderRadius: '12px', border: '1px solid rgba(16, 185, 129, 0.15)' }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: '8px', marginBottom: '12px', color: 'var(--color-long)', fontWeight: '600' }}>
                  <CheckCircle size={18} />
                  Sincronización Completada
                </div>
                <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '12px', fontSize: '13px' }}>
                  <div>Señales importadas: <strong>+{syncResult.signalsImported}</strong></div>
                  <div>Actualizaciones: <strong>+{syncResult.updatesImported}</strong></div>
                  <div>Total Señales en DB: <strong>{syncResult.totalSignals}</strong></div>
                  <div>Total Actualizaciones: <strong>{syncResult.totalUpdates}</strong></div>
                </div>
              </div>
            )}
          </div>
        </div>

        {/* Live Streaming status panel */}
        <div className="glass-card" style={{ display: 'flex', flexDirection: 'column' }}>
          <h3 className="chart-title" style={{ marginBottom: '8px', display: 'flex', alignItems: 'center', gap: '8px' }}>
            <ShieldCheck size={20} style={{ color: 'var(--color-long)' }} />
            Monitoreo en Tiempo Real
          </h3>
          <p className="chart-subtitle" style={{ marginBottom: '20px' }}>
            Una vez encendido el backend (`python main.py`), el servidor escucha de forma permanente los nuevos mensajes del canal.
          </p>

          <div style={{ background: 'rgba(255,255,255,0.01)', border: '1px solid var(--border-color)', borderRadius: '10px', padding: '16px', flex: 1, display: 'flex', flexDirection: 'column', gap: '16px' }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: '12px' }}>
              <div style={{ width: '10px', height: '10px', borderRadius: '50%', background: 'var(--color-long)', boxShadow: '0 0 8px var(--color-long)' }}></div>
              <div>
                <strong style={{ display: 'block', fontSize: '14px' }}>Escucha de Canal Activa</strong>
                <span style={{ fontSize: '12px', color: 'var(--text-secondary)' }}>Telethon conectado y esperando publicaciones.</span>
              </div>
            </div>

            <div style={{ fontSize: '13px', borderTop: '1px solid var(--border-color)', paddingTop: '16px', display: 'flex', flexDirection: 'column', gap: '8px' }}>
              <div><strong>Configuración cargada del archivo .env:</strong></div>
              <ul style={{ margin: '0', paddingLeft: '20px', color: 'var(--text-secondary)', display: 'flex', flexDirection: 'column', gap: '4px' }}>
                <li>Conectado como Userbot (API ID habilitado)</li>
                <li>Escuchando canal de cripto futuros</li>
                <li>Base de datos local SQLite activa (`signals.db`)</li>
              </ul>
            </div>

            <div style={{ background: 'rgba(59, 130, 246, 0.05)', padding: '12px', borderRadius: '8px', border: '1px solid rgba(59, 130, 246, 0.1)', fontSize: '12px', color: 'var(--text-secondary)', marginTop: 'auto' }}>
              <span style={{ display: 'block', fontWeight: 'bold', color: 'var(--color-info)', marginBottom: '4px' }}>¿Cómo funciona el bot?</span>
              Cada vez que el analista publique una señal o actualice que un target se cumplió, el script en Python lo detectará, lo procesará e inyectará automáticamente en la base de datos de esta web.
            </div>
          </div>
        </div>
      </div>

      {/* Database utilities */}
      <div className="glass-card" style={{ marginTop: '24px', textAlign: 'left' }}>
        <h3 className="chart-title" style={{ marginBottom: '8px', color: 'var(--color-short)' }}>
          Mantenimiento de la Base de Datos
        </h3>
        <p className="chart-subtitle" style={{ marginBottom: '20px' }}>
          Realiza copias de seguridad de las señales guardadas o vacía el archivo de base de datos SQLite.
        </p>

        <div style={{ display: 'flex', flexWrap: 'wrap', gap: '12px' }}>
          <button className="btn btn-secondary" onClick={handleExportDB}>
            <Download size={16} />
            Respaldar Base de Datos (JSON)
          </button>

          <button className="btn btn-danger" onClick={handleClearDatabase}>
            <Trash2 size={16} />
            Vaciar Base de Datos (SQLite)
          </button>
        </div>
      </div>
    </div>
  );
}
