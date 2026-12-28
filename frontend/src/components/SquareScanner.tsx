import { useEffect, useState } from 'react';
import { scanSquareFeed } from '../utils/api';
import type { SquareScan, SquareScanRow } from '../utils/api';
import { ClipboardPaste, Loader2, MessageSquare, Search } from 'lucide-react';
import { PinButton } from '../utils/pinnedCoin';

const STORAGE_KEY = 'cryptopulse-square-paste';

interface SquareScannerProps {
  onAnalyzeViability?: (coin: string, direction: string) => void;
}

function scoreTone(score: number) {
  if (score >= 80) return 'var(--color-long)';
  if (score >= 60) return 'var(--color-gold)';
  if (score >= 40) return 'var(--color-info)';
  return 'var(--color-short)';
}

function viableLabel(score: number) {
  if (score >= 80) return 'Excelente';
  if (score >= 60) return 'Viable';
  if (score >= 40) return 'Precaución';
  return 'Evitar';
}

export default function SquareScanner({ onAnalyzeViability }: SquareScannerProps) {
  const [text, setText] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [data, setData] = useState<SquareScan | null>(null);

  useEffect(() => {
    try {
      const saved = localStorage.getItem(STORAGE_KEY);
      if (saved) setText(saved);
    } catch {
      /* ignore */
    }
  }, []);

  const runScan = async () => {
    const payload = text.trim();
    if (payload.length < 8) {
      setError('Pega al menos un post o un bloque del feed.');
      return;
    }
    setLoading(true);
    setError(null);
    try {
      localStorage.setItem(STORAGE_KEY, payload);
      const result = await scanSquareFeed(payload);
      setData(result);
      if (result.message && result.analyzed === 0) {
        setError(result.message);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'No se pudo analizar el Square');
    } finally {
      setLoading(false);
    }
  };

  const pasteClipboard = async () => {
    try {
      const clip = await navigator.clipboard.readText();
      if (!clip.trim()) {
        setError('El portapapeles está vacío.');
        return;
      }
      setText(clip);
      setError(null);
    } catch {
      setError('El navegador no dejó leer el portapapeles. Pega con Cmd+V en el recuadro.');
    }
  };

  const items = data?.items ?? [];

  return (
    <div>
      <h1 className="page-title">Square</h1>
      <p className="page-subtitle">
        Binance no publica un API de lectura del Square, así que no puedo entrar a tu feed solo.
        Copia los posts que te interesan (web o app) y aquí extraigo las monedas y corro viabilidad
        contra perpetuos USDT.
      </p>

      <div className="glass-card" style={{ padding: '20px 22px', marginBottom: '18px' }}>
        <label className="form-label">Texto del feed</label>
        <textarea
          className="form-control"
          value={text}
          onChange={(e) => setText(e.target.value)}
          placeholder={'$WIF long here, squeeze loading\n#PEPE breakout\nBTCUSDT buy the dip\n…'}
          rows={10}
          style={{ minHeight: '180px', resize: 'vertical', fontFamily: 'var(--font-sans)', lineHeight: 1.45 }}
        />
        <div style={{ display: 'flex', gap: '10px', flexWrap: 'wrap', marginTop: '14px' }}>
          <button type="button" className="btn btn-secondary" onClick={pasteClipboard}>
            <ClipboardPaste size={16} />
            Pegar portapapeles
          </button>
          <button type="button" className="btn btn-primary" onClick={runScan} disabled={loading}>
            {loading ? <Loader2 size={16} style={{ animation: 'spin 1s linear infinite' }} /> : <Search size={16} />}
            {loading ? 'Analizando…' : 'Extraer y analizar'}
          </button>
        </div>
        <p style={{ fontSize: '12px', color: 'var(--text-muted)', margin: '12px 0 0' }}>
          En la web de Square: selecciona los posts y copia. Analizo máximo 8 tickers (los más repetidos)
          para no saturar Binance. El texto se guarda local en este navegador.
        </p>
      </div>

      {error && (
        <div className="glass-card" style={{ padding: '16px 20px', marginBottom: '16px', color: 'var(--color-short)' }}>
          {error}
        </div>
      )}

      {data && (
        <div style={{ fontSize: '12px', color: 'var(--text-muted)', marginBottom: '14px' }}>
          {data.count} monedas detectadas · {data.analyzed} con viabilidad
        </div>
      )}

      {items.length === 0 && !loading && data && !error && (
        <div className="glass-card" style={{ padding: '20px 22px', color: 'var(--text-muted)' }}>
          Detecté tickers pero ninguno pudo analizarse en Binance ahora. Reintenta en un momento.
        </div>
      )}

      <div style={{ display: 'flex', flexDirection: 'column', gap: '10px' }}>
        {items.map((row) => (
          <SquareResultCard key={`${row.coin}-${row.direction}`} row={row} onPick={onAnalyzeViability} />
        ))}
      </div>
    </div>
  );
}

function SquareResultCard({
  row,
  onPick,
}: {
  row: SquareScanRow;
  onPick?: (coin: string, direction: string) => void;
}) {
  const tone = scoreTone(row.viability_score);
  const dirColor = row.direction === 'LONG' ? 'var(--color-long)' : 'var(--color-short)';

  return (
    <button
      type="button"
      onClick={() => onPick?.(row.coin, row.direction)}
      style={{
        display: 'grid',
        gridTemplateColumns: 'minmax(140px, 0.9fr) minmax(180px, 1.2fr) minmax(160px, 0.8fr)',
        gap: '14px',
        alignItems: 'center',
        width: '100%',
        textAlign: 'left',
        padding: '14px 16px',
        borderRadius: '12px',
        border: '1px solid var(--border-color)',
        background: 'rgba(255,255,255,0.02)',
        cursor: onPick ? 'pointer' : 'default',
        color: 'inherit',
      }}
    >
      <div>
        <div style={{ display: 'flex', alignItems: 'baseline', gap: '8px' }}>
          <strong style={{ fontFamily: 'Space Grotesk', fontSize: '16px' }}>{row.coin}</strong>
          <PinButton coin={row.coin} />
          <span style={{ fontSize: '11px', fontWeight: 700, color: dirColor }}>{row.direction}</span>
        </div>
        <div style={{ fontSize: '11px', color: 'var(--text-muted)', marginTop: '4px' }}>
          {row.mentions} mención{row.mentions === 1 ? '' : 'es'} en el feed
          {row.squeeze_risk ? ` · squeeze ${row.squeeze_risk}` : ''}
        </div>
      </div>
      <div style={{ fontSize: '12px', color: 'var(--text-secondary)', lineHeight: 1.4 }}>
        {(row.snippets[0] || row.verdict || '').slice(0, 160)}
      </div>
      <div style={{ textAlign: 'right' }}>
        <div style={{ display: 'flex', justifyContent: 'flex-end', alignItems: 'center', gap: '8px' }}>
          <MessageSquare size={14} style={{ color: tone }} />
          <strong style={{ fontFamily: 'Space Grotesk', fontSize: '22px', color: tone }}>{row.viability_score}</strong>
        </div>
        <div style={{ fontSize: '11px', fontWeight: 700, color: tone, marginTop: '4px' }}>
          {viableLabel(row.viability_score)}
        </div>
        <div style={{ fontSize: '11px', color: 'var(--text-muted)', marginTop: '4px' }}>
          {row.price_change_percent >= 0 ? '+' : ''}{row.price_change_percent.toFixed(2)}% 24h
        </div>
      </div>
    </button>
  );
}
