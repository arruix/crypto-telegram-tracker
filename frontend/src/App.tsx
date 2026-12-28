import { useState } from 'react';
import Dashboard from './components/Dashboard';
import SignalList from './components/SignalList';
import ParserWorkspace from './components/ParserWorkspace';
import CoinAnalytics from './components/CoinAnalytics';
import ViabilityCalculator from './components/ViabilityCalculator';
import FundingBoard from './components/FundingBoard';
import SqueezeScanner from './components/SqueezeScanner';
import SquareScanner from './components/SquareScanner';
import EmaRibbonScanner from './components/EmaRibbonScanner';
import GoldenCrossScanner from './components/GoldenCrossScanner';
import VolBreakoutScanner from './components/VolBreakoutScanner';
import ScalpScanner from './components/ScalpScanner';
import DcaPlanner from './components/DcaPlanner';
import MajorsScanner from './components/MajorsScanner';
import AlphaScanner from './components/AlphaScanner';
import SpotScanner from './components/SpotScanner';
import PinnedCoinPanel from './components/PinnedCoinPanel';
import EvaluationStats from './components/EvaluationStats';
import { PinnedCoinProvider } from './utils/pinnedCoin';
import { LayoutGrid, ClipboardList, Database, BarChart3, Bell, Zap, Timer, Rocket, MessageSquare, Layers, Crosshair, Repeat, GitMerge, Sparkles, Flame, Gem, Coins } from 'lucide-react';
import type { CryptoSignal } from './utils/api';

type Tab = 'dashboard' | 'signals' | 'importer' | 'coin-stats' | 'viability' | 'majors' | 'funding' | 'arranques' | 'square' | 'ribbon' | 'cross' | 'breakout' | 'scalp' | 'dca' | 'alpha' | 'spot' | 'evaluation';

const TELEGRAM_CHANNEL_UI = false;

interface ToastMessage {
  id: number;
  text: string;
}

export default function App() {
  const [activeTab, setActiveTab] = useState<Tab>('dashboard');
  const [signals] = useState<CryptoSignal[]>([]);
  const [toasts, setToasts] = useState<ToastMessage[]>([]);
  const [viabilityCoin, setViabilityCoin] = useState<string | undefined>(undefined);
  const [viabilityDirection, setViabilityDirection] = useState<string | undefined>(undefined);

  const loadSignals = () => undefined;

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
    <PinnedCoinProvider>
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

            {TELEGRAM_CHANNEL_UI && (
              <>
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
              </>
            )}

            <li
              className={`nav-item ${activeTab === 'evaluation' ? 'active' : ''}`}
              onClick={() => setActiveTab('evaluation')}
            >
              <BarChart3 size={18} />
              <span>Evaluación Real</span>
            </li>

            <li
              className={`nav-item ${activeTab === 'viability' ? 'active' : ''}`}
              onClick={() => setActiveTab('viability')}
            >
              <Zap size={18} />
              <span>Análisis Viabilidad</span>
            </li>

            <li
              className={`nav-item ${activeTab === 'majors' ? 'active' : ''}`}
              onClick={() => setActiveTab('majors')}
            >
              <Sparkles size={18} />
              <span>Majors & Tokenizadas</span>
            </li>

            <li
              className={`nav-item ${activeTab === 'funding' ? 'active' : ''}`}
              onClick={() => setActiveTab('funding')}
            >
              <Timer size={18} />
              <span>Funding</span>
            </li>

            <li
              className={`nav-item ${activeTab === 'arranques' ? 'active' : ''}`}
              onClick={() => setActiveTab('arranques')}
            >
              <Rocket size={18} />
              <span>Arranques</span>
            </li>

            <li
              className={`nav-item ${activeTab === 'ribbon' ? 'active' : ''}`}
              onClick={() => setActiveTab('ribbon')}
            >
              <Layers size={18} />
              <span>Ribbon EMA</span>
            </li>

            <li
              className={`nav-item ${activeTab === 'cross' ? 'active' : ''}`}
              onClick={() => setActiveTab('cross')}
            >
              <GitMerge size={18} />
              <span>Golden Cross</span>
            </li>

            <li
              className={`nav-item ${activeTab === 'breakout' ? 'active' : ''}`}
              onClick={() => setActiveTab('breakout')}
            >
              <Flame size={18} />
              <span>Ruptura Vol.</span>
            </li>

            <li
              className={`nav-item ${activeTab === 'scalp' ? 'active' : ''}`}
              onClick={() => setActiveTab('scalp')}
            >
              <Crosshair size={18} />
              <span>Scalp</span>
            </li>

            <li
              className={`nav-item ${activeTab === 'spot' ? 'active' : ''}`}
              onClick={() => setActiveTab('spot')}
            >
              <Coins size={18} />
              <span>Binance Spot</span>
            </li>

            <li
              className={`nav-item ${activeTab === 'alpha' ? 'active' : ''}`}
              onClick={() => setActiveTab('alpha')}
            >
              <Gem size={18} />
              <span>Binance Alpha</span>
            </li>

            <li
              className={`nav-item ${activeTab === 'dca' ? 'active' : ''}`}
              onClick={() => setActiveTab('dca')}
            >
              <Repeat size={18} />
              <span>DCA</span>
            </li>

            <li
              className={`nav-item ${activeTab === 'square' ? 'active' : ''}`}
              onClick={() => setActiveTab('square')}
            >
              <MessageSquare size={18} />
              <span>Square</span>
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
        <PinnedCoinPanel onAnalyzeViability={handleNavigateToViability} />
        {activeTab === 'dashboard' && (
          <Dashboard signals={signals} onAnalyzeViability={handleNavigateToViability} />
        )}
        {TELEGRAM_CHANNEL_UI && activeTab === 'signals' && (
          <SignalList 
            signals={signals} 
            onShowToast={showToast} 
            onRefresh={loadSignals} 
            onAnalyzeViability={handleNavigateToViability} 
          />
        )}
        {TELEGRAM_CHANNEL_UI && activeTab === 'importer' && <ParserWorkspace onShowToast={showToast} onRefresh={loadSignals} />}
        {TELEGRAM_CHANNEL_UI && activeTab === 'coin-stats' && <CoinAnalytics signals={signals} />}
        {activeTab === 'evaluation' && <EvaluationStats />}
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
        {activeTab === 'majors' && (
          <MajorsScanner onAnalyzeViability={handleNavigateToViability} />
        )}
        {activeTab === 'funding' && (
          <FundingBoard onAnalyzeViability={handleNavigateToViability} />
        )}
        {activeTab === 'arranques' && (
          <SqueezeScanner onAnalyzeViability={handleNavigateToViability} />
        )}
        {activeTab === 'ribbon' && (
          <EmaRibbonScanner onAnalyzeViability={handleNavigateToViability} />
        )}
        {activeTab === 'cross' && (
          <GoldenCrossScanner onAnalyzeViability={handleNavigateToViability} />
        )}
        {activeTab === 'breakout' && (
          <VolBreakoutScanner onAnalyzeViability={handleNavigateToViability} />
        )}
        {activeTab === 'scalp' && (
          <ScalpScanner onAnalyzeViability={handleNavigateToViability} />
        )}
        {activeTab === 'spot' && (
          <SpotScanner onAnalyzeViability={handleNavigateToViability} />
        )}
        {activeTab === 'alpha' && (
          <AlphaScanner onAnalyzeViability={handleNavigateToViability} />
        )}
        {activeTab === 'dca' && (
          <DcaPlanner onAnalyzeViability={handleNavigateToViability} />
        )}
        {activeTab === 'square' && (
          <SquareScanner onAnalyzeViability={handleNavigateToViability} />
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
    </PinnedCoinProvider>
  );
}
