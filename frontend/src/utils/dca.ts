export type DcaMode = 'TIME' | 'DIP';
export type DcaStatus = 'ACTIVE' | 'DONE' | 'STOPPED';

export interface DcaFill {
  id: string;
  at: number;
  price: number;
  amountUsd: number;
  qty: number;
}

export interface DcaPlan {
  id: string;
  coin: string;
  symbol: string;
  mode: DcaMode;
  amountUsd: number;
  maxFills: number;
  intervalHours: number;
  dipPct: number;
  startedAt: number;
  anchorPrice: number;
  dipRef: number;
  nextDueAt: number | null;
  fills: DcaFill[];
  pending: boolean;
  status: DcaStatus;
}

export interface DcaStats {
  fills: number;
  qty: number;
  invested: number;
  avg: number;
  value: number;
  pnl: number;
  pnlPct: number;
  trigger: number;
  remaining: number;
}

const STORAGE_KEY = 'cryptopulse-dca-plans';

export function loadDcaPlans(): DcaPlan[] {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw) as DcaPlan[];
    return Array.isArray(parsed) ? parsed : [];
  } catch {
    return [];
  }
}

export function saveDcaPlans(plans: DcaPlan[]) {
  localStorage.setItem(STORAGE_KEY, JSON.stringify(plans));
}

/** Fri 20:00 UTC through Sunday. Professor: no DCA on weekend thin book. */
export function isDcaWeekend(at: number = Date.now()): boolean {
  const dt = new Date(at);
  const utcDay = dt.getUTCDay();
  const utcH = dt.getUTCHours() + dt.getUTCMinutes() / 60;
  if (utcDay === 6 || utcDay === 0) return true;
  if (utcDay === 5 && utcH >= 20) return true;
  return false;
}

export function dcaStats(plan: DcaPlan, mark: number): DcaStats {
  const qty = plan.fills.reduce((sum, fill) => sum + fill.qty, 0);
  const invested = plan.fills.reduce((sum, fill) => sum + fill.amountUsd, 0);
  const avg = qty > 0 ? invested / qty : 0;
  const value = qty * (mark || 0);
  const pnl = value - invested;
  const pnlPct = invested > 0 ? (pnl / invested) * 100 : 0;
  const ref = plan.dipRef || plan.anchorPrice;
  const trigger = plan.mode === 'DIP' && plan.dipPct > 0
    ? ref * (1 - plan.dipPct / 100)
    : 0;
  return {
    fills: plan.fills.length,
    qty,
    invested,
    avg,
    value,
    pnl,
    pnlPct,
    trigger,
    remaining: Math.max(0, plan.maxFills - plan.fills.length),
  };
}

export function dcaTriggerPrice(plan: DcaPlan): number {
  if (plan.mode !== 'DIP') return 0;
  const ref = plan.dipRef || plan.anchorPrice;
  return ref * (1 - (plan.dipPct || 0) / 100);
}

export function armDuePlans(plans: DcaPlan[], now: number, marks: Record<string, number>): DcaPlan[] {
  let changed = false;
  const next = plans.map((plan) => {
    if (plan.status !== 'ACTIVE' || plan.pending || plan.fills.length >= plan.maxFills) {
      return plan;
    }
    if (plan.mode === 'TIME' && plan.nextDueAt && now >= plan.nextDueAt) {
      changed = true;
      return { ...plan, pending: true };
    }
    if (plan.mode === 'DIP') {
      const mark = marks[plan.coin] || 0;
      const trigger = dcaTriggerPrice(plan);
      if (mark > 0 && trigger > 0 && mark <= trigger) {
        changed = true;
        return { ...plan, pending: true };
      }
    }
    return plan;
  });
  return changed ? next : plans;
}

export function confirmFill(plan: DcaPlan, price: number, now: number): DcaPlan {
  if (plan.status !== 'ACTIVE' || price <= 0) return plan;
  if (plan.fills.length >= plan.maxFills) {
    return { ...plan, pending: false, status: 'DONE' };
  }
  const fill: DcaFill = {
    id: `fill-${now}`,
    at: now,
    price,
    amountUsd: plan.amountUsd,
    qty: plan.amountUsd / price,
  };
  const fills = [...plan.fills, fill];
  const done = fills.length >= plan.maxFills;
  return {
    ...plan,
    fills,
    pending: false,
    dipRef: price,
    nextDueAt: plan.mode === 'TIME' ? now + plan.intervalHours * 3600_000 : plan.nextDueAt,
    status: done ? 'DONE' : 'ACTIVE',
  };
}

export function skipFill(plan: DcaPlan, mark: number, now: number): DcaPlan {
  if (plan.mode === 'TIME') {
    return {
      ...plan,
      pending: false,
      nextDueAt: now + plan.intervalHours * 3600_000,
    };
  }
  return {
    ...plan,
    pending: false,
    dipRef: mark > 0 ? mark : plan.dipRef,
  };
}

export function cleanDcaCoin(raw: string): string {
  const clean = raw.trim().toUpperCase().replace(/[^A-Z0-9]/g, '');
  return clean.endsWith('USDT') ? clean.slice(0, -4) : clean;
}

export function formatDcaPrice(n: number): string {
  if (!n) return '—';
  if (n >= 1000) return n.toFixed(2);
  if (n >= 1) return n.toFixed(4);
  return n.toPrecision(4);
}

export function formatUsd(n: number): string {
  const sign = n < 0 ? '-' : '';
  return `${sign}$${Math.abs(n).toFixed(2)}`;
}

export function formatSignedUsd(n: number): string {
  const abs = Math.abs(n).toFixed(2);
  if (n > 0) return `+$${abs}`;
  if (n < 0) return `-$${abs}`;
  return `$${abs}`;
}

export function formatCountdown(ms: number): string {
  if (ms <= 0) return 'ahora';
  const total = Math.floor(ms / 1000);
  const d = Math.floor(total / 86400);
  const h = Math.floor((total % 86400) / 3600);
  const m = Math.floor((total % 3600) / 60);
  if (d > 0) return `${d}d ${h}h`;
  if (h > 0) return `${h}h ${m}m`;
  return `${m}m`;
}

export async function fetchDcaMark(symbol: string): Promise<number> {
  const read = (url: string) =>
    fetch(url).then((res) => {
      if (!res.ok) throw new Error('ticker error');
      return res.json();
    }).then((data) => parseFloat(data.price));

  try {
    const px = await read(`https://fapi.binance.com/fapi/v1/ticker/price?symbol=${symbol}`);
    if (px > 0) return px;
  } catch {
    /* try spot */
  }
  try {
    const px = await read(`https://api.binance.com/api/v3/ticker/price?symbol=${symbol}`);
    if (px > 0) return px;
  } catch {
    /* ignore */
  }
  return 0;
}

export async function resolveDcaSymbol(raw: string): Promise<{ coin: string; symbol: string; mark: number } | null> {
  const cleaned = cleanDcaCoin(raw);
  if (!cleaned) return null;
  const candidates = [`${cleaned}USDT`];
  if (!cleaned.startsWith('1000')) candidates.push(`1000${cleaned}USDT`);
  for (const symbol of candidates) {
    const mark = await fetchDcaMark(symbol);
    if (mark > 0) {
      return { coin: symbol.replace(/USDT$/, ''), symbol, mark };
    }
  }
  return null;
}
