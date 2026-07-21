import { useState, useEffect } from 'react';
import Dashboard from './components/Dashboard';
import SignalList from './components/SignalList';
import ParserWorkspace from './components/ParserWorkspace';
import CoinAnalytics from './components/CoinAnalytics';
import ViabilityCalculator from './components/ViabilityCalculator';
import { LayoutGrid, ClipboardList, Database, BarChart3, Bell, Zap } from 'lucide-react';
import { getSignals } from './utils/api';
import type { CryptoSignal } from './utils/api';

type Tab = 'dashboard' | 'signals' | 'importer' | 'coin-stats' | 'viability';

interface ToastMessage {
  id: number;
  text: string;
}

export default function App() {
  const [activeTab, setActiveTab] = useState<Tab>('dashboard');
  const [signals, setSignals] = useState<CryptoSignal[]>([]);
  const [toasts, setToasts] = useState<ToastMessage[]>([]);
  const [viabilityCoin, setViabilityCoin] = useState<string | undefined>(undefined);
  const [viabilityDirection, setViabilityDirection] = useState<string | undefined>(undefined);

  const loadSignals = () => {
    getSignals().then((list) => {
      setSignals(list);
    }).catch(err => {
      console.error('Failed to query API', err);
    });
  };

  // Verify API connection and start polling on launch
  useEffect(() => {
    loadSignals();
    
    // Check if API is alive
    getSignals().then(() => {
      console.log('API Server connected');
    }).catch(err => {
      console.error('Failed to connect to API', err);
      showToast('Servidor Backend inactivo. Inícialo con python main.py');
    });

    const timer = setInterval(loadSignals, 5000);
    return () => clearInterval(timer);
  }, []);

  const showToast = (text: string) => {
    const id = Date.now();
    setToasts((prev) => [...prev, { id, text }]);
    setTimeout(() => {
      setToasts((prev) => prev.filter((t) => t.id !== id));
    }, 4000);
  };

  const handleNavigateToViability = (coin: string, direction: string) => {
    setViabilityCoin(coin);
    setViabilityDirection(direction);
    setActiveTab('viability');
  };

  return (
    <div className="app-container">
      {/* Sidebar Navigation */}
      <aside className="sidebar">
        <div className="logo-container">
          <div className="logo-icon">
            <Database size={20} />
          </div>
          <span className="logo-text">CryptoPulse</span>
        </div>

        <nav>
          <ul className="nav-menu">
            <li
              className={`nav-item ${activeTab === 'dashboard' ? 'active' : ''}`}
              onClick={() => setActiveTab('dashboard')}
            >
              <LayoutGrid size={18} />
              <span>Panel de Control</span>
            </li>
            
            <li
              className={`nav-item ${activeTab === 'signals' ? 'active' : ''}`}
              onClick={() => setActiveTab('signals')}
            >
              <ClipboardList size={18} />
              <span>Historial Señales</span>
            </li>

            <li
              className={`nav-item ${activeTab === 'importer' ? 'active' : ''}`}
              onClick={() => setActiveTab('importer')}
            >
              <Database size={18} />
              <span>Importar & Pegar</span>
            </li>

            <li
              className={`nav-item ${activeTab === 'coin-stats' ? 'active' : ''}`}
              onClick={() => setActiveTab('coin-stats')}
            >
              <BarChart3 size={18} />
              <span>Estadísticas Moneda</span>
            </li>

            <li
              className={`nav-item ${activeTab === 'viability' ? 'active' : ''}`}
              onClick={() => setActiveTab('viability')}
            >
              <Zap size={18} />
              <span>Análisis Viabilidad</span>
            </li>
          </ul>
        </nav>

        <div className="sidebar-footer">
          <div>Crypto Tracker v1.0.0</div>
          <div style={{ marginTop: '4px', fontSize: '11px', display: 'flex', alignItems: 'center', gap: '4px' }}>
            <span style={{ width: '8px', height: '8px', borderRadius: '50%', background: 'var(--color-long)', display: 'inline-block' }}></span>
            <span>Local DB Ready</span>
          </div>
        </div>
      </aside>

      {/* Main Panel Content */}
      <main className="main-content">
        {activeTab === 'dashboard' && (
          <Dashboard signals={signals} onAnalyzeViability={handleNavigateToViability} />
        )}
        {activeTab === 'signals' && (
          <SignalList 
            signals={signals} 
            onShowToast={showToast} 
            onRefresh={loadSignals} 
            onAnalyzeViability={handleNavigateToViability} 
          />
        )}
        {activeTab === 'importer' && <ParserWorkspace onShowToast={showToast} onRefresh={loadSignals} />}
        {activeTab === 'coin-stats' && <CoinAnalytics signals={signals} />}
        {activeTab === 'viability' && (
          <ViabilityCalculator 
            signals={signals} 
            initialCoin={viabilityCoin} 
            initialDirection={viabilityDirection}
            onClearInitial={() => {
              setViabilityCoin(undefined);
              setViabilityDirection(undefined);
            }}
          />
        )}
      </main>

      {/* Global Toast Stack */}
      <div className="toast-container">
        {toasts.map((t) => (
          <div className="toast" key={t.id}>
            <Bell size={16} style={{ color: 'var(--color-info)' }} />
            <span>{t.text}</span>
          </div>
        ))}
      </div>
    </div>
  );
}
