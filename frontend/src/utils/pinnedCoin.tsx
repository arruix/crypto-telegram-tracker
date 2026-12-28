import { createContext, useCallback, useContext, useState } from 'react';
import type { ReactNode, MouseEvent, KeyboardEvent } from 'react';
import { Anchor } from 'lucide-react';

const PIN_KEY = 'cryptopulse-pinned-coin';

interface PinnedCoinState {
  pinned: string | null;
  pin: (coin: string) => void;
  unpin: () => void;
}

const PinnedCoinContext = createContext<PinnedCoinState>({
  pinned: null,
  pin: () => undefined,
  unpin: () => undefined,
});

export function cleanPinCoin(raw: string): string {
  const clean = raw.trim().toUpperCase().replace(/[^A-Z0-9]/g, '');
  return clean.endsWith('USDT') ? clean.slice(0, -4) : clean;
}

export function samePinCoin(a: string | null, b: string | null): boolean {
  if (!a || !b) return false;
  const norm = (x: string) => cleanPinCoin(x).replace(/^1000/, '');
  return norm(a) === norm(b);
}

export function PinnedCoinProvider({ children }: { children: ReactNode }) {
  const [pinned, setPinned] = useState<string | null>(() => localStorage.getItem(PIN_KEY));

  const pin = useCallback((coin: string) => {
    const clean = cleanPinCoin(coin);
    if (!clean) return;
    localStorage.setItem(PIN_KEY, clean);
    setPinned(clean);
  }, []);

  const unpin = useCallback(() => {
    localStorage.removeItem(PIN_KEY);
    setPinned(null);
  }, []);

  return <PinnedCoinContext.Provider value={{ pinned, pin, unpin }}>{children}</PinnedCoinContext.Provider>;
}

export function usePinnedCoin() {
  return useContext(PinnedCoinContext);
}

export function PinButton({ coin, size = 13 }: { coin: string; size?: number }) {
  const { pinned, pin, unpin } = usePinnedCoin();
  const active = samePinCoin(pinned, coin);

  const toggle = (e: MouseEvent | KeyboardEvent) => {
    e.stopPropagation();
    e.preventDefault();
    if (active) unpin();
    else pin(coin);
  };

  return (
    <span
      role="button"
      tabIndex={0}
      title={active ? 'Desanclar' : 'Anclar arriba con toda la información'}
      onClick={toggle}
      onKeyDown={(e) => {
        if (e.key === 'Enter' || e.key === ' ') toggle(e);
      }}
      style={{
        display: 'inline-flex',
        alignItems: 'center',
        justifyContent: 'center',
        width: '22px',
        height: '22px',
        borderRadius: '6px',
        border: `1px solid ${active ? 'var(--color-gold)' : 'var(--border-color)'}`,
        background: active ? 'rgba(245, 158, 11, 0.15)' : 'transparent',
        color: active ? 'var(--color-gold)' : 'var(--text-muted)',
        cursor: 'pointer',
        flexShrink: 0,
      }}
    >
      <Anchor size={size} />
    </span>
  );
}
