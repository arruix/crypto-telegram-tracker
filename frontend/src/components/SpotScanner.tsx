import { useEffect, useMemo, useState } from 'react';
import { getSpotScan } from '../utils/api';
import type { SpotScan, SpotScanRow } from '../utils/api';
import { ChevronDown, ChevronUp, Coins, Loader2, RefreshCw, ShieldAlert, Zap } from 'lucide-react';
import { PinButton } from '../utils/pinnedCoin';
import { SrLevelsLine } from '../utils/srLevels';
import { BTC_COPY, STATES, Stat, formatPrice, formatUsd, pct } from './AlphaScanner';

interface SpotScannerProps {
  onAnalyzeViability?: (coin: string, direction: string) => void;
}

type FilterId = 'all' | 'impulso' | 'vigilar' | 'estirado' | 'debil' | 'buyers' | 'strong';

export default function SpotScanner({ onAnalyzeViability }: SpotScannerProps) {
  const [data, setData] = useState<SpotScan | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [filter, setFilter] = useState<FilterId>('all');
  const [query, setQuery] = useState('');

  const load = async () => {
    setLoading(true);
    try {
      const scan = await getSpotScan();
      setData(scan);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'No se pudo escanear Binance Spot');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    load();
    const refresh = setInterval(load, 120000);
    return () => clearInterval(refresh);
  }, []);

  const items = data?.items ?? [];
  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    return items.filter((r) => {
      if (q && !r.coin.toLowerCase().includes(q)) return false;
      if (filter === 'all') return true;
      if (filter === 'buyers') return r.taker_buy_pct >= 53;
      if (filter === 'strong') return (r.rel_btc_24h ?? 0) >= 3;
      return r.state.toLowerCase() === filter;
    });
  }, [items, filter, query]);

  const impulse = items.filter((r) => r.state === 'IMPULSO').length;
  const watch = items.filter((r) => r.state === 'VIGILAR').length;
  const stretched = items.filter((r) => r.state === 'ESTIRADO').length;
  const weak = items.filter((r) => r.state === 'DEBIL').length;

  return (
    <div>
      <h1 className="page-title">Binance Spot</h1>
      <p className="page-subtitle">
        Pares USDT de Spot con al menos $2M de volumen 24h, analizados en velas de 1h. El puntaje mide
        qué tan buena está la compra: EMAs, volumen, presión compradora, fuerza frente a BTC y ruptura
        del rango. Excluye stablecoins y acciones tokenizadas.
      </p>

      <div style={{ display: 'flex', alignItems: 'center', gap: '10px', marginBottom: '18px', color: 'var(--text-muted)', fontSize: '12px' }}>
        {loading ? (
          <Loader2 size={14} style={{ animation: 'spin 1s linear infinite' }} />
        ) : (
          <button type="button" onClick={load} title="Actualizar" style={{ background: 'none', border: 'none', color: 'inherit', cursor: 'pointer', padding: 0, display: 'inline-flex' }}>
            <RefreshCw size={14} />
          </button>
        )}
        <span>
          {data
            ? `${data.count} líquidos · ${items.length} analizados en 1h · ${BTC_COPY[data.btc_regime] ?? 'BTC mixto'} · cache 2 min`
            : 'Leyendo universo Binance Spot…'}
        </span>
      </div>

      {error && (
        <div className="glass-card" style={{ padding: '16px 20px', marginBottom: '16px', color: 'var(--color-short)' }}>
          {error}
        </div>
      )}

      <div className="metrics-grid" style={{ marginBottom: '20px' }}>
        <div className="glass-card metric-card">
          <div className="metric-header">
            <span className="metric-title">Con impulso</span>
            <div className="metric-icon-box">
              <Coins size={18} style={{ color: 'var(--color-long)' }} />
            </div>
          </div>
          <div className="metric-value">{impulse}</div>
          <div className="metric-footer">{watch} para vigilar</div>
        </div>
        <div className="glass-card metric-card">
          <div className="metric-header">
            <span className="metric-title">Estirados</span>
            <div className="metric-icon-box">
              <ShieldAlert size={18} style={{ color: 'var(--color-gold)' }} />
            </div>
          </div>
          <div className="metric-value">{stretched}</div>
          <div className="metric-footer">{weak} débiles</div>
        </div>
      </div>

      <div style={{ display: 'flex', gap: '8px', flexWrap: 'wrap', marginBottom: '16px', alignItems: 'center' }}>
        {([
          { id: 'all' as const, label: 'Todos' },
          { id: 'impulso' as const, label: 'Impulso' },
          { id: 'vigilar' as const, label: 'Vigilar' },
          { id: 'estirado' as const, label: 'Estirados' },
          { id: 'debil' as const, label: 'Débiles' },
          { id: 'buyers' as const, label: 'Compradores' },
          { id: 'strong' as const, label: 'Más fuertes que BTC' },
        ]).map((chip) => (
          <button
            key={chip.id}
            type="button"
            onClick={() => setFilter(chip.id)}
            style={{
              padding: '6px 12px',
              borderRadius: '999px',
              border: filter === chip.id ? '1px solid var(--color-gold)' : '1px solid var(--border-color)',
              background: filter === chip.id ? 'rgba(245, 158, 11, 0.12)' : 'rgba(255,255,255,0.02)',
              color: filter === chip.id ? 'var(--color-gold)' : 'var(--text-secondary)',
              fontSize: '12px',
              fontWeight: 600,
              cursor: 'pointer',
            }}
          >
            {chip.label}
          </button>
        ))}
        <input
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="Buscar moneda…"
          style={{
            marginLeft: 'auto',
            padding: '6px 10px',
            borderRadius: '8px',
            border: '1px solid var(--border-color)',
            background: 'rgba(255,255,255,0.03)',
            color: 'var(--text-primary)',
            fontSize: '12px',
            width: '160px',
          }}
        />
      </div>

      {!loading && !error && filtered.length === 0 && (
        <div className="glass-card" style={{ padding: '20px 22px', color: 'var(--text-muted)' }}>
          No hay monedas de Spot que coincidan con este filtro.
        </div>
      )}

      <div style={{ display: 'flex', flexDirection: 'column', gap: '10px' }}>
        {filtered.map((row) => (
          <SpotCard key={row.symbol} row={row} onAnalyze={onAnalyzeViability} />
        ))}
      </div>
    </div>
  );
}

function SpotCard({ row, onAnalyze }: { row: SpotScanRow; onAnalyze?: (coin: string, direction: string) => void }) {
  const [open, setOpen] = useState(false);
  const state = STATES[row.state];

  return (
    <div
      style={{
        padding: '14px 16px',
        borderRadius: '12px',
        border: row.state === 'IMPULSO' ? '1px solid rgba(16, 185, 129, 0.35)' : '1px solid var(--border-color)',
        background: 'rgba(255,255,255,0.02)',
      }}
    >
      <div
        role="button"
        tabIndex={0}
        aria-expanded={open}
        onClick={() => setOpen((o) => !o)}
        onKeyDown={(e) => {
          if (e.target === e.currentTarget && (e.key === 'Enter' || e.key === ' ')) {
            e.preventDefault();
            setOpen((o) => !o);
          }
        }}
        style={{ display: 'flex', flexWrap: 'wrap', gap: '14px', alignItems: 'center', cursor: 'pointer' }}
      >
        <div style={{ flex: '1 1 150px', minWidth: 0 }}>
          <div style={{ display: 'flex', alignItems: 'baseline', gap: '8px', flexWrap: 'wrap' }}>
            <strong style={{ fontFamily: 'Space Grotesk', fontSize: '16px' }}>{row.coin}</strong>
            {row.perp_coin && <PinButton coin={row.perp_coin} />}
            <span style={{ fontSize: '12px', fontWeight: 700, color: row.price_change_percent >= 0 ? 'var(--color-long)' : 'var(--color-short)' }}>
              {pct(row.price_change_percent)}
            </span>
          </div>
          <div style={{ fontSize: '11px', color: 'var(--text-muted)', marginTop: '4px' }}>
            {formatPrice(row.last_price)} · {formatUsd(row.quote_volume)} 24h
          </div>
          <div style={{ fontSize: '11px', fontWeight: 700, color: state.tone, marginTop: '6px', textTransform: 'uppercase' }}>
            {state.label}
          </div>
        </div>

        <div style={{ fontSize: '12px', flex: '2 1 280px', minWidth: 0 }}>
          <div style={{ color: 'var(--text-secondary)', lineHeight: 1.4, marginBottom: '8px' }}>{row.verdict}</div>
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(4, minmax(0, 1fr))', gap: '8px', fontSize: '11px' }}>
            <Stat label="Tendencia" value={row.trend.toLowerCase()} />
            <Stat label="RSI 1h" value={row.rsi.toFixed(1)} />
            <Stat label="Vol 2h" value={`×${row.vol_ratio_2h.toFixed(2)}`} />
            <Stat label="Compras 3h" value={`${row.taker_buy_pct.toFixed(0)}%`} />
          </div>
          <SrLevelsLine levels={row.sr_levels} side={row.state === 'DEBIL' ? undefined : 'LONG'} />
        </div>

        <div style={{ textAlign: 'right', flex: '0 0 auto', marginLeft: 'auto' }}>
          <strong style={{ fontFamily: 'Space Grotesk', fontSize: '22px' }}>{row.score}</strong>
          <div style={{ fontSize: '11px', color: 'var(--text-muted)', marginTop: '4px' }}>
            {row.rel_btc_24h != null ? `${pct(row.rel_btc_24h)} vs BTC` : 'Referencia'}
          </div>
          <div style={{ color: 'var(--text-muted)', marginTop: '4px' }}>
            {open ? <ChevronUp size={14} /> : <ChevronDown size={14} />}
          </div>
        </div>
      </div>

      {open && (
        <div style={{ marginTop: '12px', paddingTop: '12px', borderTop: '1px solid var(--border-color)' }}>
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(120px, 1fr))', gap: '10px', fontSize: '11px' }}>
            <Stat label="Mov 4h" value={pct(row.change_4h_pct)} />
            <Stat label="Rango diario" value={`${row.range_pct_24h.toFixed(2)}%`} />
            <Stat label="ATR 1h" value={`${row.atr_pct.toFixed(2)}%`} />
            <Stat label="EMA 10" value={formatPrice(row.ema10)} />
            <Stat label="EMA 20" value={formatPrice(row.ema20)} />
            <Stat label="EMA 50" value={formatPrice(row.ema50)} />
            <Stat label="EMA 200" value={formatPrice(row.ema200)} />
            <Stat label="Dist. EMA 20" value={`${row.dist_ema20_atr.toFixed(2)} ATR`} />
            <Stat label="Rango 24h" value={row.breakout === 'UP' ? 'Roto al alza' : row.breakout === 'DOWN' ? 'Roto a la baja' : 'Dentro'} />
            <Stat
              label="Cruce EMA 10"
              value={row.cross_event === 'NONE' ? 'Sin cruce' : `${row.cross_event === 'GOLDEN' ? 'Sobre todas' : 'Bajo todas'} · ${row.cross_bars_ago}h`}
            />
            {row.btc_corr != null && <Stat label="Corr. BTC" value={row.btc_corr.toFixed(2)} />}
            {row.perp_symbol && (
              <>
                <Stat label="Funding" value={row.funding_rate != null ? `${(row.funding_rate * 100).toFixed(4)}%` : '—'} />
                <Stat label="OI 1h" value={row.oi_change_1h != null ? pct(row.oi_change_1h) : '—'} />
              </>
            )}
          </div>
          {row.notes.length > 0 && (
            <div style={{ fontSize: '11px', color: 'var(--text-muted)', marginTop: '10px' }}>{row.notes.join(' · ')}</div>
          )}
          {onAnalyze && (
            <button
              type="button"
              className="btn btn-secondary"
              onClick={() => onAnalyze(row.coin, 'LONG')}
              style={{ marginTop: '10px', padding: '6px 10px', fontSize: '12px', gap: '4px' }}
            >
              <Zap size={12} /> Ver viabilidad
            </button>
          )}
        </div>
      )}
    </div>
  );
}
