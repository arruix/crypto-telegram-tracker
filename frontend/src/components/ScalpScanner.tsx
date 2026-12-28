import { useEffect, useMemo, useState } from 'react';
import { getScalpScan, getScalpWatch } from '../utils/api';
import type { ScalpScan as ScalpScanData, ScalpScanRow } from '../utils/api';
import { Crosshair, Loader2, Pin, RefreshCw, Timer, X } from 'lucide-react';
import { PinButton } from '../utils/pinnedCoin';
import { SrLevelsLine } from '../utils/srLevels';

interface ScalpScannerProps {
  onAnalyzeViability?: (coin: string, direction: string) => void;
}

type FilterId = 'all' | 'go' | 'wait' | 'long' | 'short';
type WatchStatus = 'ABIERTA' | 'TP' | 'SL' | 'TIEMPO';

interface ScalpWatch {
  coin: string;
  symbol: string;
  side: 'LONG' | 'SHORT' | 'NONE';
  entry: number;
  sl: number;
  tp: number;
  holdMins: number;
  orderType: 'MARKET' | 'LIMIT';
  setup: string;
  startedAt: number;
  latched: 'TP' | 'SL' | null;
}

const WATCH_KEY = 'cryptopulse-scalp-watch';

function formatPrice(n: number): string {
  if (!n) return '—';
  if (n >= 1000) return n.toFixed(2);
  if (n >= 1) return n.toFixed(4);
  return n.toPrecision(4);
}

function loadWatch(): ScalpWatch | null {
  try {
    const raw = localStorage.getItem(WATCH_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as ScalpWatch;
    if (!parsed?.coin || !parsed.startedAt) return null;
    return parsed;
  } catch {
    return null;
  }
}

function persistWatch(watch: ScalpWatch | null) {
  if (!watch) {
    localStorage.removeItem(WATCH_KEY);
    return;
  }
  localStorage.setItem(WATCH_KEY, JSON.stringify(watch));
}

function watchFromRow(row: ScalpScanRow): ScalpWatch {
  return {
    coin: row.coin,
    symbol: row.symbol || `${row.coin}USDT`,
    side: row.side,
    entry: row.entry,
    sl: row.sl,
    tp: row.tp,
    holdMins: row.hold_mins || 12,
    orderType: row.order_type,
    setup: row.setup,
    startedAt: Date.now(),
    latched: null,
  };
}

function deriveStatus(watch: ScalpWatch, mark: number, now: number): WatchStatus {
  if (watch.latched === 'TP' || watch.latched === 'SL') return watch.latched;
  const hasLevels = watch.entry > 0 && watch.sl > 0 && watch.tp > 0 && mark > 0;
  if (hasLevels && watch.side === 'LONG') {
    if (mark >= watch.tp) return 'TP';
    if (mark <= watch.sl) return 'SL';
  }
  if (hasLevels && watch.side === 'SHORT') {
    if (mark <= watch.tp) return 'TP';
    if (mark >= watch.sl) return 'SL';
  }
  if (now - watch.startedAt >= watch.holdMins * 60_000) return 'TIEMPO';
  return 'ABIERTA';
}

function elapsedLabel(startedAt: number, now: number): string {
  const sec = Math.max(0, Math.floor((now - startedAt) / 1000));
  const m = Math.floor(sec / 60);
  const s = sec % 60;
  return `${m}:${String(s).padStart(2, '0')}`;
}

function fetchMark(symbol: string): Promise<number> {
  return fetch(`https://fapi.binance.com/fapi/v1/ticker/price?symbol=${symbol}`)
    .then((res) => {
      if (!res.ok) throw new Error('futures ticker error');
      return res.json();
    })
    .then((data) => parseFloat(data.price))
    .catch(() =>
      fetch(`https://api.binance.com/api/v3/ticker/price?symbol=${symbol}`)
        .then((res) => {
          if (!res.ok) throw new Error('spot ticker error');
          return res.json();
        })
        .then((data) => parseFloat(data.price))
        .catch(() => 0),
    );
}

export default function ScalpScanner({ onAnalyzeViability }: ScalpScannerProps) {
  const [data, setData] = useState<ScalpScanData | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [filter, setFilter] = useState<FilterId>('all');
  const [watch, setWatch] = useState<ScalpWatch | null>(() => loadWatch());
  const [mark, setMark] = useState(0);
  const [live, setLive] = useState<ScalpScanRow | null>(null);
  const [now, setNow] = useState(Date.now());
  const [coinInput, setCoinInput] = useState('');
  const [watchError, setWatchError] = useState<string | null>(null);
  const [pinning, setPinning] = useState(false);

  const pin = (next: ScalpWatch) => {
    persistWatch(next);
    setWatch(next);
    setMark(0);
    setLive(null);
    setWatchError(null);
  };

  const unpin = () => {
    persistWatch(null);
    setWatch(null);
    setMark(0);
    setLive(null);
    setWatchError(null);
  };

  const pinRow = (row: ScalpScanRow) => {
    pin(watchFromRow(row));
  };

  const pinTyped = async () => {
    const raw = coinInput.trim().toUpperCase().replace(/[^A-Z0-9]/g, '');
    if (!raw) return;
    setPinning(true);
    setWatchError(null);
    try {
      const row = await getScalpWatch(raw);
      pin(watchFromRow(row));
      setMark(row.last_price || 0);
      setLive(row);
      setCoinInput('');
    } catch (err) {
      setWatchError(err instanceof Error ? err.message : 'No se pudo fijar esa moneda');
    } finally {
      setPinning(false);
    }
  };

  const load = async () => {
    try {
      const scan = await getScalpScan();
      setData(scan);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'No se pudo escanear scalps');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    load();
    const refresh = setInterval(load, 25000);
    return () => clearInterval(refresh);
  }, []);

  useEffect(() => {
    if (!watch) return;
    const tick = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(tick);
  }, [watch?.coin]);

  useEffect(() => {
    if (!watch) return;
    let cancelled = false;
    const pull = () => {
      fetchMark(watch.symbol).then((price) => {
        if (!cancelled && price > 0) setMark(price);
      });
    };
    pull();
    const id = setInterval(pull, 3000);
    return () => {
      cancelled = true;
      clearInterval(id);
    };
  }, [watch?.symbol]);

  useEffect(() => {
    if (!watch) return;
    let cancelled = false;
    const pull = () => {
      getScalpWatch(watch.coin)
        .then((row) => {
          if (cancelled) return;
          setLive(row);
          if (row.last_price > 0) {
            setMark((prev) => prev || row.last_price);
          }
        })
        .catch(() => undefined);
    };
    pull();
    const id = setInterval(pull, 15000);
    return () => {
      cancelled = true;
      clearInterval(id);
    };
  }, [watch?.coin]);

  useEffect(() => {
    if (!watch) return;
    const status = deriveStatus(watch, mark, now);
    if ((status === 'TP' || status === 'SL') && watch.latched !== status) {
      const next = { ...watch, latched: status };
      persistWatch(next);
      setWatch(next);
    }
  }, [watch, mark, now]);

  const items = data?.items ?? [];
  const filtered = useMemo(() => {
    if (filter === 'go') return items.filter((row) => row.setup === 'GO');
    if (filter === 'wait') return items.filter((row) => row.setup === 'WAIT');
    if (filter === 'long') return items.filter((row) => row.side === 'LONG');
    if (filter === 'short') return items.filter((row) => row.side === 'SHORT');
    return items;
  }, [items, filter]);

  const goHits = items.filter((row) => row.setup === 'GO').length;
  const status = watch ? deriveStatus(watch, mark, now) : 'ABIERTA';

  return (
    <div>
      <h1 className="page-title">Scalp 5m</h1>
      <p className="page-subtitle">
        Perpetuos líquidos. EMA 9/21, volumen y taker. GO se degrada si hay zona sucia o estás fuera
        de ventana UTC. SL puede ir a la invalidez estructural (0.55–1.35 ATR). TP 1R, ~12 min.
      </p>

      {data?.window_label && (
        <div
          className="glass-card"
          style={{
            padding: '10px 14px',
            marginBottom: '14px',
            border: data.hunt ? '1px solid rgba(16, 185, 129, 0.35)' : '1px solid rgba(245, 158, 11, 0.35)',
            color: data.hunt ? 'var(--color-long)' : 'var(--color-gold)',
            fontSize: 13,
            fontWeight: 700,
          }}
        >
          {data.hunt ? 'Ventana de caza' : 'Fuera de caza'} · {data.window_label}
          {data.hunt ? '' : ' · no hay GO de mercado'}
        </div>
      )}

      <WatchPanel
        watch={watch}
        mark={mark}
        live={live}
        now={now}
        status={status}
        coinInput={coinInput}
        pinning={pinning}
        watchError={watchError}
        onCoinInput={setCoinInput}
        onPinTyped={pinTyped}
        onUnpin={unpin}
      />

      <div style={{ display: 'flex', alignItems: 'center', gap: '10px', marginBottom: '18px', color: 'var(--text-muted)', fontSize: '12px' }}>
        {loading ? <Loader2 size={14} style={{ animation: 'spin 1s linear infinite' }} /> : <RefreshCw size={14} />}
        <span>
          {data
            ? `${data.count} líquidos · ${data.scanned} en 5m · refresh 25s`
            : 'Leyendo Binance…'}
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
            <span className="metric-title">Cómo usarlo</span>
            <div className="metric-icon-box">
              <Crosshair size={18} style={{ color: 'var(--color-gold)' }} />
            </div>
          </div>
          <div style={{ fontSize: '13px', lineHeight: 1.5, color: 'var(--text-secondary)' }}>
            GO = mercado cerca de EMA 9. WAIT = limit en la 9. Pulsa <strong>Scalpear</strong> para
            dejarla fija arriba. 1h abre viabilidad. Si en 12 min no llega a 1R, cierra.
          </div>
        </div>
        <div className="glass-card metric-card">
          <div className="metric-header">
            <span className="metric-title">Listos ahora</span>
            <div className="metric-icon-box">
              <Timer size={18} style={{ color: 'var(--color-long)' }} />
            </div>
          </div>
          <div className="metric-value">{goHits}</div>
          <div className="metric-footer">{items.length - goHits} esperando pullback</div>
        </div>
      </div>

      <div style={{ display: 'flex', gap: '8px', flexWrap: 'wrap', marginBottom: '16px' }}>
        {([
          { id: 'all' as const, label: 'Todos' },
          { id: 'go' as const, label: 'GO' },
          { id: 'wait' as const, label: 'Espera 9' },
          { id: 'long' as const, label: 'LONG' },
          { id: 'short' as const, label: 'SHORT' },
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
      </div>

      {!loading && filtered.length === 0 && (
        <div className="glass-card" style={{ padding: '20px 22px', color: 'var(--text-muted)' }}>
          No hay microtendencia limpia en 5m entre los más líquidos. Mejor no forzar el scalp.
        </div>
      )}

      <div style={{ display: 'flex', flexDirection: 'column', gap: '10px' }}>
        {filtered.map((row) => (
          <ScalpCard
            key={row.symbol}
            row={row}
            pinned={watch?.coin === row.coin}
            onPin={pinRow}
            onPick={onAnalyzeViability}
          />
        ))}
      </div>
    </div>
  );
}

function WatchPanel({
  watch,
  mark,
  live,
  now,
  status,
  coinInput,
  pinning,
  watchError,
  onCoinInput,
  onPinTyped,
  onUnpin,
}: {
  watch: ScalpWatch | null;
  mark: number;
  live: ScalpScanRow | null;
  now: number;
  status: WatchStatus;
  coinInput: string;
  pinning: boolean;
  watchError: string | null;
  onCoinInput: (value: string) => void;
  onPinTyped: () => void;
  onUnpin: () => void;
}) {
  const sideColor = watch?.side === 'SHORT' ? 'var(--color-short)' : 'var(--color-long)';
  const statusColor =
    status === 'TP' ? 'var(--color-long)' :
    status === 'SL' ? 'var(--color-short)' :
    status === 'TIEMPO' ? 'var(--color-gold)' :
    'var(--text-secondary)';
  const statusLabel =
    status === 'TP' ? 'TP tocado' :
    status === 'SL' ? 'SL tocado' :
    status === 'TIEMPO' ? 'Tiempo agotado' :
    'Monitoreando';

  const pnlPct = (() => {
    if (!watch || !mark || !watch.entry) return null;
    if (watch.side === 'LONG') return ((mark - watch.entry) / watch.entry) * 100;
    if (watch.side === 'SHORT') return ((watch.entry - mark) / watch.entry) * 100;
    return null;
  })();

  const rMultiple = (() => {
    if (!watch || !mark || !watch.entry || !watch.sl) return null;
    const risk = Math.abs(watch.entry - watch.sl);
    if (risk <= 0) return null;
    if (watch.side === 'LONG') return (mark - watch.entry) / risk;
    if (watch.side === 'SHORT') return (watch.entry - mark) / risk;
    return null;
  })();

  const progress = (() => {
    if (!watch || !mark || !watch.sl || !watch.tp) return 0;
    const lo = Math.min(watch.sl, watch.tp);
    const hi = Math.max(watch.sl, watch.tp);
    if (hi <= lo) return 0;
    const raw = ((mark - lo) / (hi - lo)) * 100;
    return Math.max(0, Math.min(100, watch.side === 'SHORT' ? 100 - raw : raw));
  })();

  return (
    <div
      className="glass-card"
      style={{
        padding: '16px 18px',
        marginBottom: '20px',
        position: 'sticky',
        top: 12,
        zIndex: 8,
        border: watch ? '1px solid rgba(245, 158, 11, 0.35)' : '1px solid var(--border-color)',
        background: watch ? 'rgba(12, 14, 22, 0.92)' : 'rgba(255,255,255,0.02)',
        backdropFilter: 'blur(12px)',
      }}
    >
      <div style={{ display: 'flex', flexWrap: 'wrap', gap: '10px', alignItems: 'center', marginBottom: watch ? '14px' : 0 }}>
        <Pin size={16} style={{ color: 'var(--color-gold)' }} />
        <strong style={{ fontSize: '13px' }}>Scalp activo</strong>
        <form
          onSubmit={(e) => {
            e.preventDefault();
            onPinTyped();
          }}
          style={{ display: 'flex', gap: '8px', flex: 1, minWidth: 220 }}
        >
          <input
            value={coinInput}
            onChange={(e) => onCoinInput(e.target.value.toUpperCase())}
            placeholder={watch ? 'Cambiar moneda…' : 'BTC, ETH, SOL…'}
            style={{
              flex: 1,
              minWidth: 120,
              padding: '8px 12px',
              borderRadius: 8,
              border: '1px solid var(--border-color)',
              background: 'rgba(0,0,0,0.25)',
              color: 'inherit',
              fontSize: 13,
            }}
          />
          <button className="btn btn-primary" type="submit" disabled={pinning} style={{ padding: '8px 14px', fontSize: 13 }}>
            {pinning ? <Loader2 size={14} style={{ animation: 'spin 1s linear infinite' }} /> : <Pin size={14} />}
            Fijar
          </button>
        </form>
        {watch && (
          <button className="btn btn-danger" type="button" onClick={onUnpin} style={{ padding: '8px 12px', fontSize: 13 }}>
            <X size={14} />
            Soltar
          </button>
        )}
      </div>

      {watchError && (
        <div style={{ color: 'var(--color-short)', fontSize: 12, marginTop: 8 }}>{watchError}</div>
      )}

      {!watch && (
        <div style={{ fontSize: 12, color: 'var(--text-muted)', marginTop: 10 }}>
          Elige una de la lista o escribe el ticker. Entrada, SL y TP se congelan; el mark sigue vivo.
        </div>
      )}

      {watch && (
        <div>
          <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'baseline', gap: '10px', marginBottom: 12 }}>
            <strong style={{ fontFamily: 'Space Grotesk', fontSize: 22 }}>{watch.coin}</strong>
            <span style={{ fontSize: 12, fontWeight: 800, color: sideColor }}>{watch.side}</span>
            <span style={{ fontSize: 12, fontWeight: 800, color: 'var(--color-gold)' }}>{watch.setup}</span>
            <span style={{ fontSize: 12, fontWeight: 700, color: statusColor }}>{statusLabel}</span>
            <span style={{ fontSize: 12, color: 'var(--text-muted)', marginLeft: 'auto' }}>
              {elapsedLabel(watch.startedAt, now)} / {watch.holdMins}m · {watch.orderType}
            </span>
          </div>

          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(110px, 1fr))', gap: 10, fontSize: 13 }}>
            <div>
              <div style={{ color: 'var(--text-muted)', fontSize: 11 }}>Mark</div>
              <strong>{formatPrice(mark || live?.last_price || 0)}</strong>
            </div>
            <div>
              <div style={{ color: 'var(--text-muted)', fontSize: 11 }}>Entrada fija</div>
              <strong>{formatPrice(watch.entry)}</strong>
            </div>
            <div>
              <div style={{ color: 'var(--text-muted)', fontSize: 11 }}>SL fijo</div>
              <strong style={{ color: 'var(--color-short)' }}>{formatPrice(watch.sl)}</strong>
            </div>
            <div>
              <div style={{ color: 'var(--text-muted)', fontSize: 11 }}>TP 1R fijo</div>
              <strong style={{ color: 'var(--color-long)' }}>{formatPrice(watch.tp)}</strong>
            </div>
            <div>
              <div style={{ color: 'var(--text-muted)', fontSize: 11 }}>PnL</div>
              <strong style={{ color: (pnlPct ?? 0) >= 0 ? 'var(--color-long)' : 'var(--color-short)' }}>
                {pnlPct == null ? '—' : `${pnlPct >= 0 ? '+' : ''}${pnlPct.toFixed(2)}%`}
              </strong>
            </div>
            <div>
              <div style={{ color: 'var(--text-muted)', fontSize: 11 }}>R</div>
              <strong>{rMultiple == null ? '—' : `${rMultiple >= 0 ? '+' : ''}${rMultiple.toFixed(2)}R`}</strong>
            </div>
            <div>
              <div style={{ color: 'var(--text-muted)', fontSize: 11 }}>RSI / flow</div>
              <strong>{live ? `${live.rsi} · ${live.flow}` : '…'}</strong>
            </div>
          </div>

          <div style={{ marginTop: 12, height: 8, borderRadius: 99, background: 'rgba(255,255,255,0.06)', overflow: 'hidden' }}>
            <div
              style={{
                width: `${progress}%`,
                height: '100%',
                background: status === 'SL' ? 'var(--color-short)' : 'var(--color-gold)',
                transition: 'width 0.3s ease',
              }}
            />
          </div>
          <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 11, color: 'var(--text-muted)', marginTop: 4 }}>
            <span>SL {formatPrice(watch.sl)}</span>
            <span>TP {formatPrice(watch.tp)}</span>
          </div>
          <RejectionStrip rejection={live?.rejection} watchSide={watch.side} />
        </div>
      )}
    </div>
  );
}

function RejectionStrip({
  rejection,
  watchSide,
}: {
  rejection?: ScalpScanRow['rejection'];
  watchSide: 'LONG' | 'SHORT' | 'NONE';
}) {
  const state = rejection?.state || 'NONE';
  const bias = rejection?.bias || 'NONE';
  const aligned = bias !== 'NONE' && watchSide !== 'NONE' && bias === watchSide;
  const opposed = bias !== 'NONE' && watchSide !== 'NONE' && bias !== watchSide;
  const color =
    state === 'RECHAZO' && aligned ? 'var(--color-long)' :
    state === 'RECHAZO' && opposed ? 'var(--color-short)' :
    state === 'PINCHE' ? 'var(--color-gold)' :
    'var(--text-muted)';
  const tone =
    state === 'RECHAZO' && aligned ? 'A favor' :
    state === 'RECHAZO' && opposed ? 'En contra' :
    state === 'PINCHE' ? 'Vigilando' :
    'Sin barrido';
  const border =
    state === 'RECHAZO' && aligned ? 'rgba(16, 185, 129, 0.35)' :
    state === 'RECHAZO' && opposed ? 'rgba(244, 63, 94, 0.35)' :
    state === 'PINCHE' ? 'rgba(245, 158, 11, 0.4)' :
    'var(--border-color)';

  return (
    <div
      style={{
        marginTop: 12,
        padding: '10px 12px',
        borderRadius: 10,
        border: `1px solid ${border}`,
        background: 'rgba(255,255,255,0.03)',
      }}
    >
      <div style={{ display: 'flex', gap: 8, alignItems: 'baseline', flexWrap: 'wrap' }}>
        <span style={{ fontSize: 11, fontWeight: 800, color }}>{tone}</span>
        {bias !== 'NONE' && (
          <span style={{ fontSize: 11, fontWeight: 800, color: bias === 'SHORT' ? 'var(--color-short)' : 'var(--color-long)' }}>
            {bias}
          </span>
        )}
        {rejection?.magnet && (
          <span style={{ fontSize: 11, color: 'var(--color-gold)', fontWeight: 700 }}>{rejection.magnet}</span>
        )}
        {state !== 'NONE' && rejection?.excursion_atr ? (
          <span style={{ fontSize: 11, color: 'var(--text-muted)' }}>
            {rejection.excursion_atr.toFixed(2)} ATR
            {rejection.retrace ? ` · volvió ${(rejection.retrace * 100).toFixed(0)}%` : ''}
          </span>
        ) : null}
      </div>
      <div style={{ fontSize: 13, marginTop: 4, color: 'var(--text-secondary)', lineHeight: 1.4 }}>
        {rejection?.label || 'Leyendo mechas en 1m…'}
      </div>
    </div>
  );
}

function ScalpCard({
  row,
  pinned,
  onPin,
  onPick,
}: {
  row: ScalpScanRow;
  pinned: boolean;
  onPin: (row: ScalpScanRow) => void;
  onPick?: (coin: string, direction: string) => void;
}) {
  const go = row.setup === 'GO';
  const sideColor = row.side === 'LONG' ? 'var(--color-long)' : 'var(--color-short)';

  return (
    <div
      style={{
        display: 'grid',
        gridTemplateColumns: 'minmax(150px, 1fr) minmax(220px, 1.3fr) minmax(170px, 0.9fr)',
        gap: '14px',
        alignItems: 'center',
        width: '100%',
        padding: '14px 16px',
        borderRadius: '12px',
        border: pinned
          ? '1px solid rgba(245, 158, 11, 0.55)'
          : go
            ? '1px solid rgba(16, 185, 129, 0.35)'
            : '1px solid var(--border-color)',
        background: pinned ? 'rgba(245, 158, 11, 0.06)' : 'rgba(255,255,255,0.02)',
      }}
    >
      <div>
        <div style={{ display: 'flex', alignItems: 'baseline', gap: '8px' }}>
          <strong style={{ fontFamily: 'Space Grotesk', fontSize: '16px' }}>{row.coin}</strong>
          <PinButton coin={row.coin} />
          <span style={{ fontSize: '11px', fontWeight: 800, color: sideColor }}>{row.side}</span>
          <span style={{ fontSize: '11px', fontWeight: 800, color: go ? 'var(--color-long)' : 'var(--color-gold)' }}>
            {go ? 'GO' : 'WAIT'}
          </span>
          {row.path === 'SUCIO' && (
            <span style={{ fontSize: '11px', fontWeight: 800, color: 'var(--color-short)' }}>SUCIO</span>
          )}
          {(row.path === 'LIMPIO' || row.path === 'DUMP') && (
            <span style={{ fontSize: '11px', fontWeight: 800, color: 'var(--color-long)' }}>LIMPIO</span>
          )}
          {pinned && (
            <span style={{ fontSize: '11px', fontWeight: 800, color: 'var(--color-gold)' }}>FIJA</span>
          )}
        </div>
        <div style={{ fontSize: '11px', color: 'var(--text-muted)', marginTop: '4px' }}>
          {formatPrice(row.last_price)} · RSI {row.rsi} · {row.order_type} · {row.hold_mins}m
        </div>
        <SrLevelsLine levels={row.sr_levels} side={row.side === 'NONE' ? undefined : row.side} />
        <div style={{ fontSize: '12px', color: 'var(--text-secondary)', marginTop: '8px', lineHeight: 1.4 }}>
          {row.verdict}
        </div>
        <div style={{ display: 'flex', gap: 8, marginTop: 10 }}>
          <button
            className="btn btn-primary"
            type="button"
            onClick={() => onPin(row)}
            style={{ padding: '6px 10px', fontSize: 12 }}
          >
            <Pin size={12} />
            {pinned ? 'Refijar' : 'Scalpear'}
          </button>
          <button
            className="btn btn-secondary"
            type="button"
            onClick={() => onPick?.(row.coin, row.side === 'SHORT' ? 'SHORT' : 'LONG')}
            style={{ padding: '6px 10px', fontSize: 12 }}
          >
            1h
          </button>
        </div>
      </div>

      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, minmax(0, 1fr))', gap: '8px', fontSize: '12px' }}>
        <div>
          <div style={{ color: 'var(--text-muted)', fontSize: '11px' }}>Entrada</div>
          <strong>{formatPrice(row.entry)}</strong>
        </div>
        <div>
          <div style={{ color: 'var(--text-muted)', fontSize: '11px' }}>SL</div>
          <strong style={{ color: 'var(--color-short)' }}>{formatPrice(row.sl)}</strong>
        </div>
        <div>
          <div style={{ color: 'var(--text-muted)', fontSize: '11px' }}>TP 1R</div>
          <strong style={{ color: 'var(--color-long)' }}>{formatPrice(row.tp)}</strong>
        </div>
        <div>
          <div style={{ color: 'var(--text-muted)', fontSize: '11px' }}>Vs EMA 9</div>
          <strong>{row.dist_9_atr >= 0 ? '+' : ''}{row.dist_9_atr.toFixed(2)} ATR</strong>
        </div>
        <div>
          <div style={{ color: 'var(--text-muted)', fontSize: '11px' }}>Vol 5m</div>
          <strong>×{row.vol_ratio.toFixed(2)}</strong>
        </div>
        <div>
          <div style={{ color: 'var(--text-muted)', fontSize: '11px' }}>Taker</div>
          <strong>{row.flow}</strong>
        </div>
      </div>

      <div style={{ textAlign: 'right' }}>
        <strong style={{ fontFamily: 'Space Grotesk', fontSize: '22px' }}>{row.score}</strong>
        <div style={{ fontSize: '11px', color: 'var(--text-muted)', marginTop: '6px' }}>
          {(row.notes ?? []).slice(0, 2).join(' · ')}
        </div>
      </div>
    </div>
  );
}
