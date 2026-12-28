"""Regime-filter backtest: venv/bin/python -m backtest.regime_run

Re-runs viability_1h and ema_cross_1h (plus majors_1h and squeeze_1h as reference)
with the predefined causal regime filters in backtest/regime.py. Signals are
filtered BEFORE the simulation, so the one-position-per-symbol rule applies to the
filtered signal stream. Same costs, fills, split and portfolio rules as backtest.run.
"""

import json
import os
import time
from datetime import datetime, timezone
from typing import Any, Dict, List

from backtest.data import DEFAULT_SYMBOLS, FundingSchedule, fetch_funding_history, fetch_history_candles, ts_to_iso
from backtest.engine import EXIT_STYLES, TradeRecord, compute_detailed_metrics, simulate_portfolio, simulate_scanner_on_symbol
from backtest.regime import FILTERS, NONE, RegimeFilters
from backtest.scanners import SCANNERS

RESULTS_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "backtest_results")
SCANNER_LIST = ["viability_1h", "ema_cross_1h", "majors_1h", "squeeze_1h"]
PRIMARY = ["viability_1h", "ema_cross_1h"]
MIN_TRADES = 100


def _split_metrics(trades: List[TradeRecord]) -> Dict[str, Any]:
    out = {}
    for name, subset in (
        ("IS", [t for t in trades if t.split == "IS"]),
        ("OOS", [t for t in trades if t.split == "OOS"]),
        ("FULL", trades),
    ):
        m = compute_detailed_metrics(subset)
        out[name] = {
            "trades": m["trades"],
            "win_rate_pct": m["win_rate_pct"],
            "expectancy_r": m["expectancy_r"],
            "profit_factor": m["profit_factor"],
            "total_r": m["total_r"],
            "max_dd_r": m["max_dd_r"],
            "max_losing_streak": m["max_losing_streak"],
            "long": {k: m["long"][k] for k in ("trades", "expectancy_r", "profit_factor", "win_rate_pct")},
            "short": {k: m["short"][k] for k in ("trades", "expectancy_r", "profit_factor", "win_rate_pct")},
        }
    return out


def _qualifies(m: Dict[str, Any]) -> bool:
    return (
        m["IS"]["expectancy_r"] > 0
        and m["OOS"]["expectancy_r"] > 0
        and m["IS"]["trades"] >= MIN_TRADES
        and m["OOS"]["trades"] >= MIN_TRADES
    )


def _fmt(x: float) -> str:
    return f"{x:+.4f}R"


def _side(m: Dict[str, Any], side: str) -> str:
    s = m[side]
    return f"{s['trades']} / {_fmt(s['expectancy_r'])}"


def main() -> None:
    t0 = time.time()
    symbols = list(DEFAULT_SYMBOLS)
    c1h = {s: fetch_history_candles(s, "1H", target_bars=8760, use_cache=True) for s in symbols}
    funding = {s: FundingSchedule(fetch_funding_history(s, max_calls=12, use_cache=True)) for s in symbols}

    starts = [c[0]["ts"] for c in c1h.values()]
    ends = [c[-1]["ts"] for c in c1h.values()]
    min_ts, max_ts = min(starts), max(ends)
    split_ts = int(min_ts + 0.70 * (max_ts - min_ts))

    rf = RegimeFilters(c1h)
    coverage = rf.coverage(c1h)

    # Share of 1H bars in each regime (for context)
    regime_share: Dict[str, Dict[str, float]] = {}
    for label, series in (("BTC_4h_ema200", rf.btc_4h_200),):
        for split_name, cond in (("IS", lambda ts: ts < split_ts), ("OOS", lambda ts: ts >= split_ts)):
            vals = [v for ts, v in series.items() if cond(ts)]
            regime_share[f"{label}_{split_name}"] = {
                k: round(100.0 * sum(1 for v in vals if v == k) / max(1, len(vals)), 1) for k in ("BULL", "BEAR", NONE)
            }

    results: Dict[str, Dict[str, Dict[str, Any]]] = {}
    trades_store: Dict[tuple, List[TradeRecord]] = {}
    signal_counts: Dict[str, Dict[str, int]] = {}

    for scanner in SCANNER_LIST:
        fn = SCANNERS[scanner]
        raw = {s: fn(c1h[s], funding[s]) for s in symbols}
        results[scanner] = {}
        signal_counts[scanner] = {}
        for variant in FILTERS:
            filt = {s: rf.apply(variant, s, raw[s]) for s in symbols}
            signal_counts[scanner][variant] = sum(len(v) for v in filt.values())
            results[scanner][variant] = {}
            for style in EXIT_STYLES:
                tr: List[TradeRecord] = []
                for s in symbols:
                    tr.extend(simulate_scanner_on_symbol(
                        scanner_name=scanner, symbol=s, timeframe="1H", candles=c1h[s],
                        signals=filt[s], funding=funding[s], split_ts=split_ts, exit_style=style,
                    ))
                m = _split_metrics(tr)
                m["qualifies"] = _qualifies(m)
                m["portfolio_full"] = simulate_portfolio(tr, 30.0, 0.75)
                m["portfolio_oos"] = simulate_portfolio([t for t in tr if t.split == "OOS"], 30.0, 0.75)
                m["portfolio_is"] = simulate_portfolio([t for t in tr if t.split == "IS"], 30.0, 0.75)
                results[scanner][variant][style] = m
                trades_store[(scanner, variant, style)] = tr

    # Best exit style per scanner x filter chosen ONLY by IS expectancy (no OOS peeking).
    best_exit: Dict[str, Dict[str, str]] = {}
    for scanner in SCANNER_LIST:
        best_exit[scanner] = {}
        for variant in FILTERS:
            best_exit[scanner][variant] = max(
                EXIT_STYLES, key=lambda st: (results[scanner][variant][st]["IS"]["expectancy_r"], st)
            )

    # Any (scanner, filter, exit) combination that qualifies, listed exhaustively.
    qualifying = [
        {"scanner": sc, "filter": v, "exit_style": st}
        for sc in SCANNER_LIST for v in FILTERS for st in EXIT_STYLES
        if results[sc][v][st]["qualifies"]
    ]

    # Qualifying combos whose exit style is also the one chosen by IS for that scanner x filter.
    qualifying_is_selected = [
        q for q in qualifying if best_exit[q["scanner"]][q["filter"]] == q["exit_style"]
    ]

    # Portfolio candidates (chosen WITHOUT looking at OOS):
    #  - every qualifying combo whose exit is the IS-selected one;
    #  - plus, for context, the best regime filter (F1..F4) per PRIMARY scanner by IS expectancy.
    real_filters = [v for v in FILTERS if v not in ("none", "long_only", "short_only")]
    portfolio_pick = [(q["scanner"], q["filter"], q["exit_style"]) for q in qualifying_is_selected]
    best_filter_primary = []
    for sc in PRIMARY:
        v = max(real_filters, key=lambda vv: results[sc][vv][best_exit[sc][vv]]["IS"]["expectancy_r"])
        best_filter_primary.append((sc, v, best_exit[sc][v]))
        if (sc, v, best_exit[sc][v]) not in portfolio_pick:
            portfolio_pick.append((sc, v, best_exit[sc][v]))

    summary = {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "symbols": symbols,
        "coverage_1h": {"start": ts_to_iso(min_ts), "end": ts_to_iso(max_ts), "split_date": ts_to_iso(split_ts)},
        "filters": FILTERS,
        "regime_coverage": coverage,
        "btc_regime_share_pct": regime_share,
        "selection_rule": "Mejor estilo de salida por scanner x filtro = mayor expectativa IS (sin mirar OOS).",
        "candidate_rule": f"Candidato a paper trading en demo OKX solo si expectativa > 0 en IS Y en OOS, con >= {MIN_TRADES} trades en cada uno.",
        "signal_counts": signal_counts,
        "best_exit_by_is": best_exit,
        "qualifying_combinations": qualifying,
        "qualifying_with_is_selected_exit": qualifying_is_selected,
        "best_regime_filter_primary_by_is": [list(k) for k in best_filter_primary],
        "portfolio_rows": [list(k) for k in portfolio_pick],
        "results": results,
    }

    os.makedirs(RESULTS_DIR, exist_ok=True)
    with open(os.path.join(RESULTS_DIR, "regime_summary.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2, ensure_ascii=False)
    with open(os.path.join(RESULTS_DIR, "regime_summary.md"), "w", encoding="utf-8") as f:
        f.write(build_md(summary))

    print(f"Done in {time.time() - t0:.1f}s. Qualifying combinations: {len(qualifying)}")
    for sc in SCANNER_LIST:
        for v in FILTERS:
            st = best_exit[sc][v]
            m = results[sc][v][st]
            print(
                f"{sc:13s} {v:20s} {st:16s} | IS n={m['IS']['trades']:5d} {_fmt(m['IS']['expectancy_r'])} "
                f"| OOS n={m['OOS']['trades']:5d} {_fmt(m['OOS']['expectancy_r'])} PF={m['OOS']['profit_factor']:.2f} "
                f"| FULL n={m['FULL']['trades']:5d} {_fmt(m['FULL']['expectancy_r'])} | {'OK' if m['qualifies'] else '-'}"
            )


def best_exit_is(s: Dict[str, Any], q: Dict[str, str]) -> bool:
    return s["best_exit_by_is"][q["scanner"]][q["filter"]] == q["exit_style"]


def build_md(s: Dict[str, Any]) -> str:
    L: List[str] = []
    L.append("# Backtest con filtro de régimen (causal) — scanners 1H en OKX")
    L.append("")
    cov = s["coverage_1h"]
    L.append(f"- **Generado:** {s['generated_at']}")
    L.append(f"- **Símbolos ({len(s['symbols'])}):** {', '.join(s['symbols'])}")
    L.append(f"- **Cobertura 1H:** {cov['start']} -> {cov['end']} (corte IS/OOS 70/30 en {cov['split_date']})")
    L.append("- **Costos y reglas:** iguales al backtest base (entrada en open[t+1], taker 0.05%/lado, slippage 0.02%/lado, funding OKX, SL gana si SL y TP caen en la misma vela, max hold 72 velas).")
    L.append("- **Causalidad:** el régimen en la vela t usa solo velas 4H/diarias COMPLETADAS al cierre de t.")
    L.append(f"- **Selección de salida:** {s['selection_rule']}")
    L.append(f"- **Regla de candidato:** {s['candidate_rule']}")
    L.append("")
    L.append("## Variantes de filtro (predefinidas)")
    for k, v in s["filters"].items():
        L.append(f"- **{k}:** {v}")
    L.append("")
    L.append("## Disponibilidad del régimen (primera vela 1H con EMA disponible)")
    L.append("")
    L.append("| Símbolo | 4H EMA200 | 1D EMA200 | 1D EMA50 |")
    L.append("|---|---|---|---|")
    for sym, c in s["regime_coverage"].items():
        L.append(f"| {sym} | {c['4h_ema200_first_known_bar']} | {c['1d_ema200_first_known_bar']} | {c['1d_ema50_first_known_bar']} |")
    L.append("")
    L.append("Reparto del régimen BTC 4H EMA200 (% de velas 1H): " + "; ".join(
        f"{k}: BULL {v['BULL']}%, BEAR {v['BEAR']}%, sin dato {v['NONE']}%" for k, v in s["btc_regime_share_pct"].items()
    ))
    L.append("")

    for sc in SCANNER_LIST:
        L.append(f"## {sc}{'' if sc in PRIMARY else ' (referencia adicional)'}")
        L.append("")
        L.append("| Filtro | Salida (mejor IS) | IS n | IS Exp | OOS n | OOS Exp | PF OOS | Full n | Full Exp | Max DD Full R | LONG IS n/Exp | SHORT IS n/Exp | LONG OOS n/Exp | SHORT OOS n/Exp | Candidato |")
        L.append("|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|---|---|---|---|")
        for v in FILTERS:
            st = s["best_exit_by_is"][sc][v]
            m = s["results"][sc][v][st]
            L.append(
                f"| {v} | {st} | {m['IS']['trades']} | {_fmt(m['IS']['expectancy_r'])} | {m['OOS']['trades']} | "
                f"{_fmt(m['OOS']['expectancy_r'])} | {m['OOS']['profit_factor']:.2f} | {m['FULL']['trades']} | "
                f"{_fmt(m['FULL']['expectancy_r'])} | {m['FULL']['max_dd_r']:.2f} | {_side(m['IS'], 'long')} | "
                f"{_side(m['IS'], 'short')} | {_side(m['OOS'], 'long')} | {_side(m['OOS'], 'short')} | {'SÍ' if m['qualifies'] else 'no'} |"
            )
        L.append("")
        L.append(f"### {sc}: todos los estilos de salida")
        L.append("")
        L.append("| Filtro | Salida | IS n | IS Exp | OOS n | OOS Exp | PF OOS | Full n | Full Exp | Max DD Full R | Candidato |")
        L.append("|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|")
        for v in FILTERS:
            for st in EXIT_STYLES:
                m = s["results"][sc][v][st]
                L.append(
                    f"| {v} | {st} | {m['IS']['trades']} | {_fmt(m['IS']['expectancy_r'])} | {m['OOS']['trades']} | "
                    f"{_fmt(m['OOS']['expectancy_r'])} | {m['OOS']['profit_factor']:.2f} | {m['FULL']['trades']} | "
                    f"{_fmt(m['FULL']['expectancy_r'])} | {m['FULL']['max_dd_r']:.2f} | {'SÍ' if m['qualifies'] else 'no'} |"
                )
        L.append("")

    L.append("## Combinaciones que cumplen la regla de candidato")
    L.append("")
    if s["qualifying_combinations"]:
        for q in s["qualifying_combinations"]:
            sel = best_exit_is(s, q)
            L.append(f"- {q['scanner']} / {q['filter']} / {q['exit_style']}" + ("" if sel else " (la salida NO es la mejor según IS para ese scanner y filtro)"))
    else:
        L.append("- Ninguna.")
    L.append("")
    L.append("## Simulación de portafolio (30 USD, 0.75 USD/trade, 1 posición a la vez)")
    L.append("")
    L.append("Filas: combinaciones candidatas cuya salida es la mejor según IS, el mejor filtro de régimen (por IS) de cada scanner principal, y las referencias sin filtro.")
    L.append("")
    L.append("| Scanner | Filtro | Salida | Periodo | Trades tomados | Omitidos | Exp R | Equity final USD | Max DD USD | Max DD % | Racha máx. pérdidas |")
    L.append("|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|")
    picks = [tuple(k) for k in s["portfolio_rows"]]
    picks += [(sc, "none", s["best_exit_by_is"][sc]["none"]) for sc in PRIMARY]
    for sc, v, st in picks:
        m = s["results"][sc][v][st]
        for per, key in (("IS", "portfolio_is"), ("OOS", "portfolio_oos"), ("Full", "portfolio_full")):
            p = m[key]
            L.append(
                f"| {sc} | {v} | {st} | {per} | {p['trades_taken']} | {p['trades_skipped_overlap']} | {_fmt(p['expectancy_r'])} | "
                f"{p['final_equity_usd']:.2f} | {p['max_dd_usd']:.2f} | {p['max_dd_pct']:.1f}% | {p['max_losing_streak']} |"
            )
    L.append("")
    return "\n".join(L)


if __name__ == "__main__":
    main()
