export const TP1_CLOSE_PCT = 0.4;
export const TP2_CLOSE_PCT = 0.3;

export type PositionSide = 'LONG' | 'SHORT';

export interface TrackedPosition {
  id: string;
  coin: string;
  direction: PositionSide;
  entryPrice: number;
  leverage: number;
  tp1: number;
  tp2: number;
  tp3: number;
  sl: number;
  size: number;
  originalSize?: number;
  remainingSize?: number;
  realizedPnl?: number;
  tp1Hit?: boolean;
  tp2Hit?: boolean;
  originalSl?: number;
  openedAt?: string;
  status?: string;
  challengeId?: string | null;
  exitPrice?: number;
  closedAt?: string;
  finalRoi?: number;
  finalPnl?: number;
  closeReason?: string;
}

export interface PositionAlert {
  kind: 'LIQ' | 'SL' | 'TP1' | 'TP2' | 'TP3';
  message: string;
}

export function normalizePosition(p: TrackedPosition): TrackedPosition {
  const originalSize = p.originalSize ?? p.size;
  const remainingSize = p.remainingSize ?? p.size;
  return {
    ...p,
    originalSize,
    remainingSize,
    realizedPnl: p.realizedPnl ?? 0,
    tp1Hit: Boolean(p.tp1Hit),
    tp2Hit: Boolean(p.tp2Hit),
    originalSl: p.originalSl ?? p.sl,
  };
}

export function slicePnl(pos: TrackedPosition, closeSize: number, exitPrice: number): number {
  if (!pos.entryPrice || !closeSize) return 0;
  const dir = pos.direction === 'LONG' ? 1 : -1;
  const roi = dir * ((exitPrice - pos.entryPrice) / pos.entryPrice) * pos.leverage * 100;
  return (closeSize * roi) / 100;
}

function hitTp(isLong: boolean, mark: number, level: number): boolean {
  if (!level) return false;
  return isLong ? mark >= level : mark <= level;
}

function hitSl(isLong: boolean, mark: number, sl: number): boolean {
  if (!sl) return false;
  return isLong ? mark <= sl : mark >= sl;
}

function betterSl(direction: PositionSide, current: number, candidate: number): number {
  if (!candidate) return current;
  if (!current) return candidate;
  return direction === 'LONG' ? Math.max(current, candidate) : Math.min(current, candidate);
}

function takeSlice(pos: TrackedPosition, pctOfOriginal: number, exitPrice: number) {
  const original = pos.originalSize ?? pos.size;
  const remaining = pos.remainingSize ?? pos.size;
  const wanted = original * pctOfOriginal;
  const closeSize = Math.min(remaining, wanted);
  if (closeSize <= 0) {
    return { pos, pnl: 0, closeSize: 0 };
  }
  const pnl = slicePnl(pos, closeSize, exitPrice);
  const nextRemaining = Math.max(0, remaining - closeSize);
  return {
    pos: {
      ...pos,
      remainingSize: nextRemaining,
      size: nextRemaining,
      realizedPnl: (pos.realizedPnl ?? 0) + pnl,
    },
    pnl,
    closeSize,
  };
}

function closeAll(pos: TrackedPosition, exitPrice: number, reason: string): TrackedPosition {
  const remaining = pos.remainingSize ?? pos.size;
  const leftover = slicePnl(pos, remaining, exitPrice);
  const realized = (pos.realizedPnl ?? 0) + leftover;
  const original = pos.originalSize ?? pos.size;
  return {
    ...pos,
    remainingSize: 0,
    size: original,
    realizedPnl: realized,
    exitPrice,
    closedAt: new Date().toISOString(),
    status: 'CLOSED',
    closeReason: reason,
    finalPnl: parseFloat(realized.toFixed(2)),
    finalRoi: original > 0 ? parseFloat(((realized / original) * 100).toFixed(2)) : 0,
  };
}

export function stepPosition(raw: TrackedPosition, mark: number): {
  position: TrackedPosition;
  closed: boolean;
  changed: boolean;
  pnlDelta: number;
  alerts: PositionAlert[];
} {
  let pos = normalizePosition(raw);
  const alerts: PositionAlert[] = [];
  let pnlDelta = 0;
  let changed = false;
  const isLong = pos.direction === 'LONG';
  const original = pos.originalSize ?? pos.size;

  const liqPrice = isLong
    ? pos.entryPrice * (1 - 0.95 / pos.leverage)
    : pos.entryPrice * (1 + 0.95 / pos.leverage);
  const liquidated = isLong ? mark <= liqPrice : mark >= liqPrice;
  if (liquidated) {
    const closed = closeAll(pos, liqPrice, 'LIQ');
    return {
      position: closed,
      closed: true,
      changed: true,
      pnlDelta: (closed.realizedPnl ?? 0) - (pos.realizedPnl ?? 0),
      alerts: [{
        kind: 'LIQ',
        message: `🚨 <b>ALERTA DE LIQUIDACIÓN</b> 🚨\n\nTu posición <b>${pos.direction} ${pos.coin} ${pos.leverage}x</b> fue liquidada.\n\n• Entrada: ${pos.entryPrice}\n• Liquidación: ${liqPrice}\n• PnL total: ${(closed.finalPnl ?? 0).toFixed(2)} USDT`,
      }],
    };
  }

  if (hitSl(isLong, mark, pos.sl)) {
    const closed = closeAll(pos, pos.sl, pos.tp1Hit ? 'BE_SL' : 'SL');
    return {
      position: closed,
      closed: true,
      changed: true,
      pnlDelta: (closed.realizedPnl ?? 0) - (pos.realizedPnl ?? 0),
      alerts: [{
        kind: 'SL',
        message: `🛑 <b>STOP LOSS EJECUTADO</b> 🛑\n\nTu posición <b>${pos.direction} ${pos.coin} ${pos.leverage}x</b> tocó el Stop Loss.\n\n• Entrada: ${pos.entryPrice}\n• SL: ${pos.sl}\n• PnL total: ${(closed.finalPnl ?? 0).toFixed(2)} USDT (${closed.finalRoi}%)`,
      }],
    };
  }

  if (!pos.tp1Hit && hitTp(isLong, mark, pos.tp1)) {
    const slice = takeSlice(pos, TP1_CLOSE_PCT, pos.tp1);
    pos = { ...slice.pos, tp1Hit: true, sl: betterSl(pos.direction, slice.pos.sl, pos.entryPrice) };
    pnlDelta += slice.pnl;
    changed = true;
    alerts.push({
      kind: 'TP1',
      message: `💰 <b>TP1 — 40% cerrado</b>\n\n<b>${pos.direction} ${pos.coin}</b>\n• Cerrado: ${slice.closeSize.toFixed(2)} USDT @ ${pos.tp1}\n• PnL parcial: ${slice.pnl >= 0 ? '+' : ''}${slice.pnl.toFixed(2)} USDT\n• SL movido a break-even (${pos.entryPrice})\n• Runner: ${(pos.remainingSize ?? 0).toFixed(2)} USDT`,
    });
  }

  if (!pos.tp2Hit && hitTp(isLong, mark, pos.tp2) && (pos.remainingSize ?? 0) > 0) {
    const slice = takeSlice(pos, TP2_CLOSE_PCT, pos.tp2);
    pos = { ...slice.pos, tp2Hit: true, sl: betterSl(pos.direction, slice.pos.sl, pos.tp1) };
    pnlDelta += slice.pnl;
    changed = true;
    alerts.push({
      kind: 'TP2',
      message: `💰 <b>TP2 — 30% cerrado</b>\n\n<b>${pos.direction} ${pos.coin}</b>\n• Cerrado: ${slice.closeSize.toFixed(2)} USDT @ ${pos.tp2}\n• PnL parcial: ${slice.pnl >= 0 ? '+' : ''}${slice.pnl.toFixed(2)} USDT\n• SL del runner en TP1 (${pos.tp1})\n• Runner: ${(pos.remainingSize ?? 0).toFixed(2)} USDT`,
    });
  }

  if (hitTp(isLong, mark, pos.tp3) && (pos.remainingSize ?? 0) > 0) {
    const closed = closeAll(pos, pos.tp3, 'TP3');
    pnlDelta += (closed.realizedPnl ?? 0) - (pos.realizedPnl ?? 0);
    alerts.push({
      kind: 'TP3',
      message: `🚀 <b>TP3 — runner cerrado</b>\n\n<b>${pos.direction} ${pos.coin} ${pos.leverage}x</b>\n• Salida: ${pos.tp3}\n• PnL total: ${(closed.finalPnl ?? 0).toFixed(2)} USDT (${closed.finalRoi}%)\n• Tamaño original: ${original} USDT`,
    });
    return { position: closed, closed: true, changed: true, pnlDelta, alerts };
  }

  if ((pos.remainingSize ?? 0) <= 0.0001) {
    const closed = closeAll(pos, mark, pos.tp2Hit ? 'TP2' : 'TP1');
    return { position: closed, closed: true, changed: true, pnlDelta, alerts };
  }

  return { position: pos, closed: false, changed, pnlDelta, alerts };
}

export function livePositionPnl(pos: TrackedPosition, mark: number) {
  const n = normalizePosition(pos);
  const unrealized = slicePnl(n, n.remainingSize ?? n.size, mark);
  const total = (n.realizedPnl ?? 0) + unrealized;
  const original = n.originalSize ?? n.size;
  return {
    realized: n.realizedPnl ?? 0,
    unrealized,
    total,
    roi: original > 0 ? (total / original) * 100 : 0,
    remaining: n.remainingSize ?? n.size,
    original,
  };
}
