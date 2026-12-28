# Investigacion de LONGs en Viability (1H, 12 perpetuos OKX)

- **Periodo**: 2025-12-28 21:00 UTC a 2026-12-28 20:00 UTC (corte IS/OOS 70/30 en 2026-09-10 08:18 UTC)
- **Regla anti-overfitting**: diagnostico y seleccion SOLO en IS (n >= 100); maximo 2 finalistas validados una sola vez en OOS.
- **Regla de aprobacion**: Expectancy > 0 en IS y OOS, con n >= 100 en ambos.

## 1. Diagnostico en IS (solo entrenamiento)

- Baseline LONG `all_tp2`: n=368, WR=24.46%, Exp=-0.3644R, PF=0.56.
- Baseline LONG `all_tp1`: n=401, WR=39.4%, Exp=-0.3056R, PF=0.54.
- Costos promedio: comisiones 0.0762R + funding 0.0028R (~0.08R). El edge bruto ya es negativo.
- El 72.6% de las entradas cae >= 0.5 ATR dentro de las primeras 3 velas.
- En trades que tocan SL, la MFE mediana antes del SL es 0.41R (42.1% llega a +0.5R, 17.6% llega a +1.0R).
- Perseguir rallies hunde el resultado: con BTC 24h >= +1.5% (n=80), WR=8.8%, Exp=-0.8187R; con dist_EMA50 >= 1 ATR (n=179), Exp=-0.5328R vs -0.2048R cuando < 1 ATR.
- 11 de 12 simbolos son negativos en IS.

## 2. Evaluacion de variantes (IS todas; OOS solo finalistas y referencia)

| Variante | Salida (IS) | IS n | IS Exp | IS PF | OOS n | OOS Exp | OOS PF | Veredicto |
|---|---|---:|---:|---:|---:|---:|---:|---|
| L0_baseline | all_tp1 | 401 | -0.3056R | 0.54 | 98 | -0.1382R | 0.76 | Referencia |
| L1_no_chase_fresh | all_tp2 | 99 | +0.1123R | 1.17 | — | — | — | No elegible (IS n<100) |
| L2_pullback_limit | all_tp1 | 329 | -0.2984R | 0.55 | — | — | — | No finalista |
| L3_wider_sl_closer_tp | all_tp1 | 356 | -0.2259R | 0.60 | — | — | — | No finalista |
| L4_ema50_deep_pullback | all_tp1 | 341 | -0.1317R | 0.77 | — | — | — | No finalista |
| L5_htf_trend_reclaim | all_tp2 | 279 | -0.0709R | 0.90 | 154 | +0.0742R | 1.11 | RECHAZADA |
| L6_oversold_bb_reclaim | all_tp1 | 427 | -0.0483R | 0.91 | 203 | -0.1364R | 0.76 | RECHAZADA |
| L7_rsi_oversold_reclaim | all_tp1 | 344 | -0.1412R | 0.75 | — | — | — | No finalista |
| L8_vol_conviction_no_chase | all_tp2 | 99 | -0.1404R | 0.81 | — | — | — | No elegible (IS n<100) |
| L9_combo_limit_no_chase | all_tp2 | 74 | +0.2930R | 1.50 | — | — | — | No elegible (IS n<100) |

## 3. Simulacion de portafolio (30 USD, 0.75 USD riesgo/trade, 1 posicion a la vez)

| Combinacion | 12m Equity final | 12m Max DD | 12m Racha perdedora | OOS Equity final | OOS Max DD |
|---|---:|---:|---:|---:|---:|
| short_only_all_tp2 | 27.62 USD | 21.50 USD (64.4%) | 9 | 43.00 USD | 3.63 USD (8.8%) |
| L0_baseline_plus_short_tp2 | -16.77 USD | 57.42 USD (191.4%) | 13 | 35.09 USD | 7.33 USD (20.4%) |
| L6_oversold_bb_reclaim_plus_short_tp2 | 8.96 USD | 27.63 USD (91.3%) | 6 | 30.47 USD | 7.30 USD (22.4%) |
| L5_htf_trend_reclaim_plus_short_tp2 | 19.65 USD | 27.06 USD (81.0%) | 9 | 36.97 USD | 7.77 USD (24.7%) |

## 4. Veredicto

- **Finalistas elegidos en IS**: L6_oversold_bb_reclaim, L5_htf_trend_reclaim
- **Variantes aprobadas (IS>0, OOS>0, n>=100 en ambos)**: NINGUNA

Comando para reproducir: `cd backend && venv/bin/python -m backtest.long_research`
