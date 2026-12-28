# Backtest Histórico de Scanners en OKX (Perpetuos)

- **Generado:** 2026-12-28 21:39 UTC
- **Símbolos (12):** BTC, ETH, SOL, GALA, XRP, DOGE, BNB, ADA, AVAX, LINK, SUI, LTC
- **Cobertura 1H:** 2025-12-28 21:00 UTC -> 2026-12-28 20:00 UTC (~8760 velas/símbolo; corte IS/OOS 70/30 en 2026-09-10 08:18 UTC)
- **Cobertura 15m:** 2026-09-29 21:15 UTC -> 2026-12-28 21:15 UTC (~8640 velas/símbolo; corte IS/OOS 70/30 en 2026-12-01 21:15 UTC)
- **Costos:** taker 0.05% por lado, slippage 0.02% por lado, funding OKX real (31.8% eventos reales), max hold 72 velas.

## Resultados Out-of-Sample (OOS — último 30% cronológico)

| Scanner | TF | Salida | Trades OOS | Win% | Exp. Net R | PF | Max DD R | Exp. IS R |
|---|---|---|---:|---:|---:|---:|---:|---:|
| viability_1h | 1H | all_tp2 | 366 | 41.5% | +0.1335R | 1.21 | 29.34R | -0.1039R |
| ema_cross_1h | 1H | all_tp2 | 623 | 32.1% | +0.1188R | 1.17 | 59.00R | -0.0719R |
| ema_cross_1h | 1H | half_tp1_be_tp2 | 663 | 45.5% | +0.0922R | 1.16 | 47.88R | -0.0736R |
| ema_cross_1h | 1H | all_tp1 | 684 | 45.5% | +0.0610R | 1.10 | 51.20R | -0.0784R |
| viability_1h | 1H | half_tp1_be_tp2 | 390 | 54.1% | +0.0483R | 1.10 | 25.41R | -0.1392R |
| viability_1h | 1H | all_tp1 | 405 | 54.8% | +0.0174R | 1.04 | 23.51R | -0.1461R |
| majors_1h | 1H | all_tp2 | 1591 | 34.0% | -0.0184R | 0.97 | 130.57R | -0.1664R |
| squeeze_1h | 1H | half_tp1_be_tp2 | 506 | 40.7% | -0.0426R | 0.93 | 74.88R | -0.1054R |
| squeeze_1h | 1H | all_tp2 | 480 | 26.7% | -0.0474R | 0.94 | 56.74R | -0.1377R |
| vol_breakout_15m | 15m | half_tp1_be_tp2 | 473 | 42.5% | -0.0526R | 0.92 | 63.93R | -0.1634R |
| majors_1h | 1H | all_tp1 | 2313 | 46.4% | -0.0701R | 0.88 | 176.41R | -0.1378R |
| squeeze_1h | 1H | all_tp1 | 538 | 40.7% | -0.0752R | 0.88 | 95.81R | -0.1015R |
| vol_breakout_15m | 15m | all_tp1 | 561 | 42.1% | -0.0758R | 0.88 | 73.25R | -0.1794R |
| vol_breakout_15m | 15m | all_tp2 | 465 | 28.0% | -0.0807R | 0.90 | 85.55R | -0.1174R |
| majors_1h | 1H | half_tp1_be_tp2 | 1873 | 44.7% | -0.0817R | 0.86 | 167.61R | -0.1516R |
| vol_breakout_1h | 1H | all_tp2 | 517 | 27.1% | -0.0839R | 0.89 | 61.41R | -0.0685R |
| vol_breakout_1h | 1H | half_tp1_be_tp2 | 527 | 39.3% | -0.0854R | 0.87 | 67.27R | -0.0533R |
| vol_breakout_1h | 1H | all_tp1 | 595 | 39.0% | -0.1154R | 0.82 | 84.12R | -0.0647R |
| scalp_15m | 15m | all_tp2 | 1658 | 35.2% | -0.1555R | 0.80 | 265.36R | -0.3230R |
| scalp_15m | 15m | half_tp1_be_tp2 | 1880 | 49.1% | -0.2016R | 0.67 | 378.98R | -0.3252R |
| scalp_15m | 15m | all_tp1 | 2135 | 49.6% | -0.2172R | 0.65 | 463.71R | -0.3288R |
| ema_ribbon_1h | 1H | all_tp1 | 131 | 32.8% | -0.2929R | 0.61 | 40.92R | -0.1386R |
| ema_ribbon_1h | 1H | half_tp1_be_tp2 | 110 | 31.8% | -0.3535R | 0.53 | 40.03R | -0.1283R |
| ema_ribbon_1h | 1H | all_tp2 | 108 | 17.6% | -0.5103R | 0.44 | 59.91R | -0.1154R |

## Simulación de Portafolio (Regla Armando: 30 USD, 0.75 USD/trade, 1 posición a la vez)
- **Mejor combinación OOS:** viability_1h (all_tp2)
- **OOS:** 76 trades tomados (290 omitidos por solape), Win% 42.1%, Exp +0.1237R, Equity final **37.05 USD** (PnL +7.05 USD, +23.5%), Max DD **7.02 USD** (17.4%).
- **Periodo completo (IS+OOS):** 298 trades, Equity final **-12.48 USD** (PnL -42.48 USD), Max DD **51.83 USD** (172.8%).

## Scanners Omitidos
- **/api/alpha-scan:** Depende de listados Binance Alpha en vivo (tokens recién listados sin historial de perpetuos OKX).
- **/api/spot-scan:** Solo mercado spot; Armando opera futuros perpetuos.
- **/api/square-scan:** Depende de publicaciones en vivo de Binance Square (sin archivo histórico).
- **/api/scan y componentes live de /api/viability:** Dependen de sentimiento de noticias y clusters de liquidación en vivo (sin feed histórico gratuito).
- **/api/majors-scan (acciones tokenizadas):** Usa cotizaciones de acciones CNBC/Yahoo, no perpetuos de OKX (sí se probó la parte de cripto majors).
