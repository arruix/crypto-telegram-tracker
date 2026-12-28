"""CLI entry point: venv/bin/python -m backtest.run"""

import argparse
import csv
import json
import os
import time
from dataclasses import asdict
from datetime import datetime, timezone
from typing import Any, Dict, List

from backtest.data import (
    DEFAULT_SYMBOLS,
    FundingSchedule,
    fetch_funding_history,
    fetch_history_candles,
    ts_to_iso,
)
from backtest.engine import (
    DEFAULT_MAX_HOLD_BARS,
    DEFAULT_SLIPPAGE,
    DEFAULT_TAKER_FEE,
    EXIT_STYLES,
    TradeRecord,
    compute_detailed_metrics,
    simulate_portfolio,
    simulate_scanner_on_symbol,
)
from backtest.scanners import SCANNER_META, SCANNERS, SKIPPED_SCANNERS

RESULTS_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "backtest_results")


def _write_trades_csv(path: str, trades: List[TradeRecord]) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if not trades:
        return
    fieldnames = list(asdict(trades[0]).keys())
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for t in trades:
            writer.writerow(asdict(t))


def _build_markdown(summary: Dict[str, Any]) -> str:
    lines: List[str] = []
    lines.append("# Backtest Histórico de Scanners en OKX (Perpetuos)")
    lines.append("")
    lines.append(f"- **Generado:** {summary['generated_at']}")
    lines.append(f"- **Símbolos ({len(summary['symbols'])}):** {', '.join(summary['symbols'])}")
    cov = summary["data_coverage"]
    lines.append(f"- **Cobertura 1H:** {cov['1H']['start']} -> {cov['1H']['end']} (~{cov['1H']['avg_bars']} velas/símbolo; corte IS/OOS 70/30 en {cov['1H']['split_date']})")
    lines.append(f"- **Cobertura 15m:** {cov['15m']['start']} -> {cov['15m']['end']} (~{cov['15m']['avg_bars']} velas/símbolo; corte IS/OOS 70/30 en {cov['15m']['split_date']})")
    lines.append(f"- **Costos:** taker {summary['assumptions']['taker_fee_pct']}% por lado, slippage {summary['assumptions']['slippage_pct']}% por lado, funding OKX real ({cov['funding_real_pct']}% eventos reales), max hold {summary['assumptions']['max_hold_bars']} velas.")
    lines.append("")
    lines.append("## Resultados Out-of-Sample (OOS — último 30% cronológico)")
    lines.append("")
    lines.append("| Scanner | TF | Salida | Trades OOS | Win% | Exp. Net R | PF | Max DD R | Exp. IS R |")
    lines.append("|---|---|---|---:|---:|---:|---:|---:|---:|")
    for row in summary["table"]:
        lines.append(
            f"| {row['scanner']} | {row['timeframe']} | {row['exit_style']} | "
            f"{row['oos_trades']} | {row['oos_win_rate_pct']:.1f}% | "
            f"{row['oos_expectancy_r']:+.4f}R | {row['oos_pf']:.2f} | "
            f"{row['oos_max_dd_r']:.2f}R | {row['is_expectancy_r']:+.4f}R |"
        )
    lines.append("")
    bp = summary.get("best_portfolio_oos")
    if bp:
        lines.append("## Simulación de Portafolio (Regla Armando: 30 USD, 0.75 USD/trade, 1 posición a la vez)")
        lines.append(f"- **Mejor combinación OOS:** {bp['scanner']} ({bp['exit_style']})")
        p_oos = bp["oos"]
        p_full = bp["full"]
        lines.append(f"- **OOS:** {p_oos['trades_taken']} trades tomados ({p_oos['trades_skipped_overlap']} omitidos por solape), Win% {p_oos['win_rate_pct']:.1f}%, Exp {p_oos['expectancy_r']:+.4f}R, Equity final **{p_oos['final_equity_usd']:.2f} USD** (PnL {p_oos['net_pnl_usd']:+.2f} USD, {p_oos['net_return_pct']:+.1f}%), Max DD **{p_oos['max_dd_usd']:.2f} USD** ({p_oos['max_dd_pct']:.1f}%).")
        lines.append(f"- **Periodo completo (IS+OOS):** {p_full['trades_taken']} trades, Equity final **{p_full['final_equity_usd']:.2f} USD** (PnL {p_full['net_pnl_usd']:+.2f} USD), Max DD **{p_full['max_dd_usd']:.2f} USD** ({p_full['max_dd_pct']:.1f}%).")
        lines.append("")
    lines.append("## Scanners Omitidos")
    for ep, reason in summary["skipped_scanners"]:
        lines.append(f"- **{ep}:** {reason}")
    lines.append("")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="Backtest crypto-telegram-tracker scanners on real OKX candles")
    parser.add_argument("--symbols", type=str, default=",".join(DEFAULT_SYMBOLS))
    parser.add_argument("--bars-1h", type=int, default=8760, help="Target 1H bars (~12 months = 8760)")
    parser.add_argument("--bars-15m", type=int, default=8640, help="Target 15m bars (~90 days = 8640)")
    parser.add_argument("--fetch-only", action="store_true")
    parser.add_argument("--no-cache", action="store_true")
    args = parser.parse_args()

    symbols = [s.strip().upper() for s in args.symbols.split(",") if s.strip()]
    use_cache = not args.no_cache
    t0 = time.time()

    print(f"Fetching OKX data for {len(symbols)} symbols (1H={args.bars_1h}, 15m={args.bars_15m})...", flush=True)
    candles_by_tf: Dict[str, Dict[str, List[Dict[str, Any]]]] = {"1H": {}, "15m": {}}
    funding_by_sym: Dict[str, FundingSchedule] = {}

    for sym in symbols:
        c1h = fetch_history_candles(sym, "1H", target_bars=args.bars_1h, use_cache=use_cache, verbose=False)
        c15 = fetch_history_candles(sym, "15m", target_bars=args.bars_15m, use_cache=use_cache, verbose=False)
        fhist = fetch_funding_history(sym, max_calls=12, use_cache=use_cache)
        candles_by_tf["1H"][sym] = c1h
        candles_by_tf["15m"][sym] = c15
        funding_by_sym[sym] = FundingSchedule(fhist)
        d1h = f"{ts_to_iso(c1h[0]['ts'])[:10]}..{ts_to_iso(c1h[-1]['ts'])[:10]}" if c1h else "NA"
        d15 = f"{ts_to_iso(c15[0]['ts'])[:10]}..{ts_to_iso(c15[-1]['ts'])[:10]}" if c15 else "NA"
        print(f"  {sym:5s}: 1H={len(c1h):4d} ({d1h}) | 15m={len(c15):4d} ({d15}) | funding={len(fhist):3d} (avg={funding_by_sym[sym].avg_rate*100:+.4f}%)", flush=True)

    print(f"Data ready in {time.time() - t0:.1f}s.", flush=True)
    if args.fetch_only:
        return

    split_ts_by_tf: Dict[str, int] = {}
    cov_summary: Dict[str, Any] = {}
    for tf in ("1H", "15m"):
        starts = [c[0]["ts"] for c in candles_by_tf[tf].values() if c]
        ends = [c[-1]["ts"] for c in candles_by_tf[tf].values() if c]
        counts = [len(c) for c in candles_by_tf[tf].values() if c]
        min_ts = min(starts)
        max_ts = max(ends)
        split_ts = int(min_ts + 0.70 * (max_ts - min_ts))
        split_ts_by_tf[tf] = split_ts
        cov_summary[tf] = {
            "start": ts_to_iso(min_ts),
            "end": ts_to_iso(max_ts),
            "split_date": ts_to_iso(split_ts),
            "avg_bars": int(sum(counts) / max(1, len(counts))),
        }

    all_trades: List[TradeRecord] = []
    detailed_results: Dict[str, Dict[str, Any]] = {}
    table_rows: List[Dict[str, Any]] = []
    total_real_f = 0
    total_fb_f = 0

    for scanner_name, fn in SCANNERS.items():
        meta = SCANNER_META[scanner_name]
        tf = meta["timeframe"]
        split_ts = split_ts_by_tf[tf]

        signals_by_sym = {}
        for sym in symbols:
            candles = candles_by_tf[tf][sym]
            signals_by_sym[sym] = fn(candles, funding_by_sym[sym])

        detailed_results[scanner_name] = {"meta": meta, "exits": {}}

        for exit_style in EXIT_STYLES:
            strat_trades: List[TradeRecord] = []
            for sym in symbols:
                candles = candles_by_tf[tf][sym]
                tr = simulate_scanner_on_symbol(
                    scanner_name=scanner_name,
                    symbol=sym,
                    timeframe=tf,
                    candles=candles,
                    signals=signals_by_sym[sym],
                    funding=funding_by_sym[sym],
                    split_ts=split_ts,
                    exit_style=exit_style,
                )
                strat_trades.extend(tr)

            all_trades.extend(strat_trades)
            for t in strat_trades:
                total_real_f += t.funding_real_events
                total_fb_f += t.funding_fallback_events

            is_trades = [t for t in strat_trades if t.split == "IS"]
            oos_trades = [t for t in strat_trades if t.split == "OOS"]
            is_m = compute_detailed_metrics(is_trades)
            oos_m = compute_detailed_metrics(oos_trades)
            full_m = compute_detailed_metrics(strat_trades)

            detailed_results[scanner_name]["exits"][exit_style] = {
                "IS": is_m,
                "OOS": oos_m,
                "FULL": full_m,
                "portfolio_oos": simulate_portfolio(oos_trades, 30.0, 0.75),
                "portfolio_full": simulate_portfolio(strat_trades, 30.0, 0.75),
            }

            table_rows.append({
                "scanner": scanner_name,
                "timeframe": tf,
                "exit_style": exit_style,
                "is_trades": is_m["trades"],
                "is_win_rate_pct": is_m["win_rate_pct"],
                "is_expectancy_r": is_m["expectancy_r"],
                "is_pf": is_m["profit_factor"],
                "is_max_dd_r": is_m["max_dd_r"],
                "oos_trades": oos_m["trades"],
                "oos_win_rate_pct": oos_m["win_rate_pct"],
                "oos_expectancy_r": oos_m["expectancy_r"],
                "oos_pf": oos_m["profit_factor"],
                "oos_max_dd_r": oos_m["max_dd_r"],
                "oos_max_losing_streak": oos_m["max_losing_streak"],
                "oos_total_r": oos_m["total_r"],
            })

    table_rows.sort(key=lambda r: r["oos_expectancy_r"], reverse=True)
    eligible = [r for r in table_rows if r["oos_trades"] >= 20] or table_rows
    best_row = eligible[0]
    best_ex = detailed_results[best_row["scanner"]]["exits"][best_row["exit_style"]]

    f_total = total_real_f + total_fb_f
    cov_summary["funding_real_events"] = total_real_f
    cov_summary["funding_fallback_events"] = total_fb_f
    cov_summary["funding_real_pct"] = round((total_real_f / f_total) * 100.0, 1) if f_total > 0 else 0.0

    summary = {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "symbols": symbols,
        "data_coverage": cov_summary,
        "assumptions": {
            "taker_fee_pct": DEFAULT_TAKER_FEE * 100.0,
            "slippage_pct": DEFAULT_SLIPPAGE * 100.0,
            "max_hold_bars": DEFAULT_MAX_HOLD_BARS,
            "same_candle_tie_break": "SL_WINS",
            "entry_timing": "open[t+1] after signal on close[t]",
            "split": "70% IS / 30% OOS chronological",
        },
        "table": table_rows,
        "best_portfolio_oos": {
            "scanner": best_row["scanner"],
            "exit_style": best_row["exit_style"],
            "oos": best_ex["portfolio_oos"],
            "full": best_ex["portfolio_full"],
        },
        "detailed": detailed_results,
        "skipped_scanners": SKIPPED_SCANNERS,
    }

    os.makedirs(RESULTS_DIR, exist_ok=True)
    with open(os.path.join(RESULTS_DIR, "summary.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2)
    with open(os.path.join(RESULTS_DIR, "summary.md"), "w", encoding="utf-8") as f:
        f.write(_build_markdown(summary))
    _write_trades_csv(os.path.join(RESULTS_DIR, "trades.csv"), all_trades)

    print(f"\nSaved {len(all_trades)} total simulated trades to {RESULTS_DIR}/")
    print("\n=== TOP 10 OOS RESULTS ===")
    for r in table_rows[:10]:
        print(
            f"  {r['scanner']:18s} {r['exit_style']:15s} | OOS n={r['oos_trades']:4d} WR={r['oos_win_rate_pct']:5.1f}% "
            f"Exp={r['oos_expectancy_r']:+.4f}R PF={r['oos_pf']:5.2f} DD={r['oos_max_dd_r']:5.2f}R | "
            f"IS Exp={r['is_expectancy_r']:+.4f}R (n={r['is_trades']})"
        )


if __name__ == "__main__":
    main()
