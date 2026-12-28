# Backtest con filtro de régimen (causal) — scanners 1H en OKX

- **Generado:** 2026-12-28 21:47 UTC
- **Símbolos (12):** BTC, ETH, SOL, GALA, XRP, DOGE, BNB, ADA, AVAX, LINK, SUI, LTC
- **Cobertura 1H:** 2025-12-28 21:00 UTC -> 2026-12-28 20:00 UTC (corte IS/OOS 70/30 en 2026-09-10 08:18 UTC)
- **Costos y reglas:** iguales al backtest base (entrada en open[t+1], taker 0.05%/lado, slippage 0.02%/lado, funding OKX, SL gana si SL y TP caen en la misma vela, max hold 72 velas).
- **Causalidad:** el régimen en la vela t usa solo velas 4H/diarias COMPLETADAS al cierre de t.
- **Selección de salida:** Mejor estilo de salida por scanner x filtro = mayor expectativa IS (sin mirar OOS).
- **Regla de candidato:** Candidato a paper trading en demo OKX solo si expectativa > 0 en IS Y en OOS, con >= 100 trades en cada uno.

## Variantes de filtro (predefinidas)
- **none:** Sin filtro (referencia)
- **long_only:** Solo LONG, sin filtro (referencia)
- **short_only:** Solo SHORT, sin filtro (referencia)
- **F1_sym_4h_ema200:** F1: tendencia propia, cierre 4H completado vs EMA200 4H
- **F2_sym_1d_ema200:** F2: tendencia propia, cierre diario UTC completado vs EMA200 diaria (sin EMA = no operar)
- **F2b_sym_1d_ema50:** F2b: alternativa declarada, cierre diario UTC completado vs EMA50 diaria
- **F3_btc_4h_ema200:** F3: regimen de BTC, cierre 4H completado de BTC vs EMA200 4H
- **F4_F1_and_F3:** F4: F1 y F3 de acuerdo

## Disponibilidad del régimen (primera vela 1H con EMA disponible)

| Símbolo | 4H EMA200 | 1D EMA200 | 1D EMA50 |
|---|---|---|---|
| BTC | 2026-01-31 07:00 UTC | 2026-07-16 23:00 UTC | 2026-02-16 23:00 UTC |
| ETH | 2026-01-31 07:00 UTC | 2026-07-16 23:00 UTC | 2026-02-16 23:00 UTC |
| SOL | 2026-01-31 07:00 UTC | 2026-07-16 23:00 UTC | 2026-02-16 23:00 UTC |
| GALA | 2026-01-31 07:00 UTC | 2026-07-16 23:00 UTC | 2026-02-16 23:00 UTC |
| XRP | 2026-01-31 07:00 UTC | 2026-07-16 23:00 UTC | 2026-02-16 23:00 UTC |
| DOGE | 2026-01-31 07:00 UTC | 2026-07-16 23:00 UTC | 2026-02-16 23:00 UTC |
| BNB | 2026-01-31 07:00 UTC | 2026-07-16 23:00 UTC | 2026-02-16 23:00 UTC |
| ADA | 2026-01-31 07:00 UTC | 2026-07-16 23:00 UTC | 2026-02-16 23:00 UTC |
| AVAX | 2026-01-31 07:00 UTC | 2026-07-16 23:00 UTC | 2026-02-16 23:00 UTC |
| LINK | 2026-01-31 07:00 UTC | 2026-07-16 23:00 UTC | 2026-02-16 23:00 UTC |
| SUI | 2026-01-31 07:00 UTC | 2026-07-16 23:00 UTC | 2026-02-16 23:00 UTC |
| LTC | 2026-01-31 07:00 UTC | 2026-07-16 23:00 UTC | 2026-02-16 23:00 UTC |

Reparto del régimen BTC 4H EMA200 (% de velas 1H): BTC_4h_ema200_IS: BULL 37.4%, BEAR 49.5%, sin dato 13.1%; BTC_4h_ema200_OOS: BULL 34.9%, BEAR 65.1%, sin dato 0.0%

## viability_1h

| Filtro | Salida (mejor IS) | IS n | IS Exp | OOS n | OOS Exp | PF OOS | Full n | Full Exp | Max DD Full R | LONG IS n/Exp | SHORT IS n/Exp | LONG OOS n/Exp | SHORT OOS n/Exp | Candidato |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|---|---|---|---|
| none | all_tp2 | 910 | -0.1039R | 366 | +0.1335R | 1.21 | 1276 | -0.0358R | 169.31 | 368 / -0.3644R | 542 / +0.0730R | 90 / -0.3543R | 276 / +0.2926R | no |
| long_only | all_tp1 | 401 | -0.3056R | 98 | -0.1382R | 0.76 | 499 | -0.2727R | 136.09 | 401 / -0.3056R | 0 / +0.0000R | 98 / -0.1382R | 0 / +0.0000R | no |
| short_only | all_tp2 | 542 | +0.0730R | 276 | +0.2926R | 1.52 | 818 | +0.1471R | 64.30 | 0 / +0.0000R | 542 / +0.0730R | 0 / +0.0000R | 276 / +0.2926R | SÍ |
| F1_sym_4h_ema200 | all_tp2 | 664 | -0.0707R | 296 | +0.2127R | 1.36 | 960 | +0.0167R | 123.61 | 229 / -0.3039R | 435 / +0.0521R | 51 / -0.3296R | 245 / +0.3256R | no |
| F2_sym_1d_ema200 | all_tp1 | 144 | -0.3055R | 277 | +0.0224R | 1.05 | 421 | -0.0898R | 59.43 | 35 / -0.5066R | 109 / -0.2409R | 46 / -0.1684R | 231 / +0.0604R | no |
| F2b_sym_1d_ema50 | all_tp2 | 569 | -0.1233R | 282 | +0.2027R | 1.34 | 851 | -0.0153R | 115.84 | 171 / -0.3136R | 398 / -0.0415R | 49 / -0.2389R | 233 / +0.2955R | no |
| F3_btc_4h_ema200 | all_tp2 | 624 | -0.0408R | 263 | +0.1866R | 1.31 | 887 | +0.0266R | 111.13 | 253 / -0.3560R | 371 / +0.1741R | 46 / -0.2458R | 217 / +0.2782R | no |
| F4_F1_and_F3 | all_tp2 | 572 | -0.0094R | 263 | +0.1865R | 1.31 | 835 | +0.0523R | 96.42 | 211 / -0.3080R | 361 / +0.1651R | 46 / -0.2458R | 217 / +0.2782R | no |

### viability_1h: todos los estilos de salida

| Filtro | Salida | IS n | IS Exp | OOS n | OOS Exp | PF OOS | Full n | Full Exp | Max DD Full R | Candidato |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|
| none | all_tp1 | 1013 | -0.1461R | 405 | +0.0174R | 1.04 | 1418 | -0.0994R | 202.79 | no |
| none | all_tp2 | 910 | -0.1039R | 366 | +0.1335R | 1.21 | 1276 | -0.0358R | 169.31 | no |
| none | half_tp1_be_tp2 | 982 | -0.1392R | 390 | +0.0483R | 1.10 | 1372 | -0.0859R | 190.34 | no |
| long_only | all_tp1 | 401 | -0.3056R | 98 | -0.1382R | 0.76 | 499 | -0.2727R | 136.09 | no |
| long_only | all_tp2 | 368 | -0.3644R | 90 | -0.3543R | 0.56 | 458 | -0.3624R | 165.97 | no |
| long_only | half_tp1_be_tp2 | 394 | -0.3224R | 97 | -0.2084R | 0.64 | 491 | -0.2999R | 147.24 | no |
| short_only | all_tp1 | 612 | -0.0416R | 307 | +0.0670R | 1.15 | 919 | -0.0053R | 90.89 | no |
| short_only | all_tp2 | 542 | +0.0730R | 276 | +0.2926R | 1.52 | 818 | +0.1471R | 64.30 | SÍ |
| short_only | half_tp1_be_tp2 | 588 | -0.0164R | 293 | +0.1333R | 1.29 | 881 | +0.0334R | 77.60 | no |
| F1_sym_4h_ema200 | all_tp1 | 743 | -0.1225R | 328 | +0.0411R | 1.09 | 1071 | -0.0724R | 149.59 | no |
| F1_sym_4h_ema200 | all_tp2 | 664 | -0.0707R | 296 | +0.2127R | 1.36 | 960 | +0.0167R | 123.61 | no |
| F1_sym_4h_ema200 | half_tp1_be_tp2 | 719 | -0.1090R | 317 | +0.0883R | 1.18 | 1036 | -0.0486R | 138.53 | no |
| F2_sym_1d_ema200 | all_tp1 | 144 | -0.3055R | 277 | +0.0224R | 1.05 | 421 | -0.0898R | 59.43 | no |
| F2_sym_1d_ema200 | all_tp2 | 130 | -0.3137R | 252 | +0.1492R | 1.25 | 382 | -0.0084R | 64.22 | no |
| F2_sym_1d_ema200 | half_tp1_be_tp2 | 140 | -0.3190R | 268 | +0.0563R | 1.11 | 408 | -0.0725R | 59.63 | no |
| F2b_sym_1d_ema50 | all_tp1 | 633 | -0.1759R | 314 | +0.0278R | 1.06 | 947 | -0.1083R | 139.68 | no |
| F2b_sym_1d_ema50 | all_tp2 | 569 | -0.1233R | 282 | +0.2027R | 1.34 | 851 | -0.0153R | 115.84 | no |
| F2b_sym_1d_ema50 | half_tp1_be_tp2 | 612 | -0.1556R | 303 | +0.0702R | 1.14 | 915 | -0.0809R | 122.22 | no |
| F3_btc_4h_ema200 | all_tp1 | 696 | -0.0849R | 293 | +0.0181R | 1.04 | 989 | -0.0544R | 123.84 | no |
| F3_btc_4h_ema200 | all_tp2 | 624 | -0.0408R | 263 | +0.1866R | 1.31 | 887 | +0.0266R | 111.13 | no |
| F3_btc_4h_ema200 | half_tp1_be_tp2 | 672 | -0.0676R | 283 | +0.0495R | 1.10 | 955 | -0.0329R | 110.10 | no |
| F4_F1_and_F3 | all_tp1 | 638 | -0.0739R | 293 | +0.0181R | 1.04 | 931 | -0.0449R | 111.91 | no |
| F4_F1_and_F3 | all_tp2 | 572 | -0.0094R | 263 | +0.1865R | 1.31 | 835 | +0.0523R | 96.42 | no |
| F4_F1_and_F3 | half_tp1_be_tp2 | 616 | -0.0521R | 283 | +0.0495R | 1.10 | 899 | -0.0201R | 97.88 | no |

## ema_cross_1h

| Filtro | Salida (mejor IS) | IS n | IS Exp | OOS n | OOS Exp | PF OOS | Full n | Full Exp | Max DD Full R | LONG IS n/Exp | SHORT IS n/Exp | LONG OOS n/Exp | SHORT OOS n/Exp | Candidato |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|---|---|---|---|
| none | all_tp2 | 1529 | -0.0719R | 623 | +0.1188R | 1.17 | 2152 | -0.0167R | 206.79 | 682 / -0.0604R | 847 / -0.0811R | 228 / -0.2225R | 395 / +0.3158R | no |
| long_only | all_tp2 | 715 | -0.0617R | 231 | -0.1998R | 0.76 | 946 | -0.0954R | 104.30 | 715 / -0.0617R | 0 / +0.0000R | 231 / -0.1998R | 0 / +0.0000R | no |
| short_only | half_tp1_be_tp2 | 914 | -0.0618R | 428 | +0.2446R | 1.47 | 1342 | +0.0359R | 158.97 | 0 / +0.0000R | 914 / -0.0618R | 0 / +0.0000R | 428 / +0.2446R | no |
| F1_sym_4h_ema200 | half_tp1_be_tp2 | 1026 | -0.0523R | 466 | +0.2087R | 1.39 | 1492 | +0.0292R | 125.45 | 343 / -0.0176R | 683 / -0.0697R | 117 / +0.0193R | 349 / +0.2722R | no |
| F2_sym_1d_ema200 | all_tp1 | 235 | -0.2026R | 424 | +0.1143R | 1.20 | 659 | +0.0013R | 67.06 | 51 / -0.0238R | 184 / -0.2521R | 122 / -0.2211R | 302 / +0.2499R | no |
| F2b_sym_1d_ema50 | half_tp1_be_tp2 | 850 | -0.1334R | 439 | +0.2202R | 1.41 | 1289 | -0.0130R | 170.29 | 232 / -0.1303R | 618 / -0.1345R | 118 / +0.0221R | 321 / +0.2930R | no |
| F3_btc_4h_ema200 | all_tp2 | 899 | -0.0299R | 418 | +0.2333R | 1.34 | 1317 | +0.0537R | 123.99 | 377 / +0.0121R | 522 / -0.0601R | 118 / +0.1265R | 300 / +0.2754R | no |
| F4_F1_and_F3 | half_tp1_be_tp2 | 817 | -0.0011R | 432 | +0.1936R | 1.36 | 1249 | +0.0662R | 72.21 | 294 / +0.0006R | 523 / -0.0021R | 112 / +0.0688R | 320 / +0.2373R | no |

### ema_cross_1h: todos los estilos de salida

| Filtro | Salida | IS n | IS Exp | OOS n | OOS Exp | PF OOS | Full n | Full Exp | Max DD Full R | Candidato |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|
| none | all_tp1 | 1672 | -0.0784R | 684 | +0.0610R | 1.10 | 2356 | -0.0380R | 178.29 | no |
| none | all_tp2 | 1529 | -0.0719R | 623 | +0.1188R | 1.17 | 2152 | -0.0167R | 206.79 | no |
| none | half_tp1_be_tp2 | 1636 | -0.0736R | 663 | +0.0922R | 1.16 | 2299 | -0.0258R | 200.36 | no |
| long_only | all_tp1 | 772 | -0.1008R | 248 | -0.1755R | 0.74 | 1020 | -0.1190R | 124.54 | no |
| long_only | all_tp2 | 715 | -0.0617R | 231 | -0.1998R | 0.76 | 946 | -0.0954R | 104.30 | no |
| long_only | half_tp1_be_tp2 | 758 | -0.0940R | 241 | -0.1744R | 0.75 | 999 | -0.1134R | 122.40 | no |
| short_only | all_tp1 | 936 | -0.0680R | 442 | +0.1945R | 1.37 | 1378 | +0.0162R | 135.32 | no |
| short_only | all_tp2 | 866 | -0.0848R | 400 | +0.3084R | 1.46 | 1266 | +0.0395R | 201.52 | no |
| short_only | half_tp1_be_tp2 | 914 | -0.0618R | 428 | +0.2446R | 1.47 | 1342 | +0.0359R | 158.97 | no |
| F1_sym_4h_ema200 | all_tp1 | 1046 | -0.0608R | 484 | +0.1625R | 1.30 | 1530 | +0.0098R | 118.66 | no |
| F1_sym_4h_ema200 | all_tp2 | 972 | -0.0596R | 434 | +0.2667R | 1.39 | 1406 | +0.0411R | 137.05 | no |
| F1_sym_4h_ema200 | half_tp1_be_tp2 | 1026 | -0.0523R | 466 | +0.2087R | 1.39 | 1492 | +0.0292R | 125.45 | no |
| F2_sym_1d_ema200 | all_tp1 | 235 | -0.2026R | 424 | +0.1143R | 1.20 | 659 | +0.0013R | 67.06 | no |
| F2_sym_1d_ema200 | all_tp2 | 217 | -0.3173R | 384 | +0.1863R | 1.26 | 601 | +0.0045R | 81.83 | no |
| F2_sym_1d_ema200 | half_tp1_be_tp2 | 229 | -0.2373R | 409 | +0.1587R | 1.29 | 638 | +0.0165R | 70.86 | no |
| F2b_sym_1d_ema50 | all_tp1 | 863 | -0.1351R | 454 | +0.1672R | 1.31 | 1317 | -0.0309R | 163.84 | no |
| F2b_sym_1d_ema50 | all_tp2 | 810 | -0.1662R | 410 | +0.2786R | 1.41 | 1220 | -0.0167R | 187.21 | no |
| F2b_sym_1d_ema50 | half_tp1_be_tp2 | 850 | -0.1334R | 439 | +0.2202R | 1.41 | 1289 | -0.0130R | 170.29 | no |
| F3_btc_4h_ema200 | all_tp1 | 982 | -0.0323R | 457 | +0.1553R | 1.29 | 1439 | +0.0273R | 87.17 | no |
| F3_btc_4h_ema200 | all_tp2 | 899 | -0.0299R | 418 | +0.2333R | 1.34 | 1317 | +0.0537R | 123.99 | no |
| F3_btc_4h_ema200 | half_tp1_be_tp2 | 959 | -0.0308R | 444 | +0.1964R | 1.36 | 1403 | +0.0411R | 105.20 | no |
| F4_F1_and_F3 | all_tp1 | 835 | -0.0102R | 445 | +0.1547R | 1.28 | 1280 | +0.0471R | 61.22 | no |
| F4_F1_and_F3 | all_tp2 | 774 | -0.0112R | 406 | +0.2326R | 1.34 | 1180 | +0.0727R | 92.51 | no |
| F4_F1_and_F3 | half_tp1_be_tp2 | 817 | -0.0011R | 432 | +0.1936R | 1.36 | 1249 | +0.0662R | 72.21 | no |

## majors_1h (referencia adicional)

| Filtro | Salida (mejor IS) | IS n | IS Exp | OOS n | OOS Exp | PF OOS | Full n | Full Exp | Max DD Full R | LONG IS n/Exp | SHORT IS n/Exp | LONG OOS n/Exp | SHORT OOS n/Exp | Candidato |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|---|---|---|---|
| none | all_tp1 | 5553 | -0.1378R | 2313 | -0.0701R | 0.88 | 7866 | -0.1179R | 941.66 | 2413 / -0.2141R | 3140 / -0.0792R | 830 / -0.2482R | 1483 / +0.0297R | no |
| long_only | all_tp1 | 2642 | -0.2050R | 949 | -0.2239R | 0.66 | 3591 | -0.2100R | 759.86 | 2642 / -0.2050R | 0 / +0.0000R | 949 / -0.2239R | 0 / +0.0000R | no |
| short_only | all_tp1 | 3384 | -0.0806R | 1586 | +0.0370R | 1.07 | 4970 | -0.0431R | 419.77 | 0 / +0.0000R | 3384 / -0.0806R | 0 / +0.0000R | 1586 / +0.0370R | no |
| F1_sym_4h_ema200 | all_tp1 | 3925 | -0.1238R | 1829 | +0.0037R | 1.01 | 5754 | -0.0833R | 643.33 | 1300 / -0.1777R | 2625 / -0.0972R | 462 / -0.1959R | 1367 / +0.0712R | no |
| F2_sym_1d_ema200 | all_tp1 | 728 | -0.2083R | 1600 | -0.0124R | 0.98 | 2328 | -0.0736R | 281.57 | 175 / -0.1678R | 553 / -0.2211R | 452 / -0.2553R | 1148 / +0.0833R | no |
| F2b_sym_1d_ema50 | all_tp1 | 3230 | -0.1268R | 1737 | -0.0002R | 1.00 | 4967 | -0.0825R | 545.46 | 879 / -0.1530R | 2351 / -0.1170R | 463 / -0.1900R | 1274 / +0.0688R | no |
| F3_btc_4h_ema200 | all_tp1 | 3729 | -0.1079R | 1718 | -0.0025R | 1.00 | 5447 | -0.0747R | 577.13 | 1458 / -0.1941R | 2271 / -0.0526R | 481 / -0.1901R | 1237 / +0.0705R | no |
| F4_F1_and_F3 | all_tp2 | 2287 | -0.0889R | 1112 | +0.1027R | 1.15 | 3399 | -0.0262R | 311.85 | 802 / -0.1550R | 1485 / -0.0532R | 296 / -0.1268R | 816 / +0.1859R | no |

### majors_1h: todos los estilos de salida

| Filtro | Salida | IS n | IS Exp | OOS n | OOS Exp | PF OOS | Full n | Full Exp | Max DD Full R | Candidato |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|
| none | all_tp1 | 5553 | -0.1378R | 2313 | -0.0701R | 0.88 | 7866 | -0.1179R | 941.66 | no |
| none | all_tp2 | 3785 | -0.1664R | 1591 | -0.0184R | 0.97 | 5376 | -0.1226R | 734.40 | no |
| none | half_tp1_be_tp2 | 4585 | -0.1516R | 1873 | -0.0817R | 0.86 | 6458 | -0.1313R | 858.25 | no |
| long_only | all_tp1 | 2642 | -0.2050R | 949 | -0.2239R | 0.66 | 3591 | -0.2100R | 759.86 | no |
| long_only | all_tp2 | 1922 | -0.2603R | 723 | -0.2087R | 0.74 | 2645 | -0.2462R | 651.16 | no |
| long_only | half_tp1_be_tp2 | 2209 | -0.2147R | 812 | -0.2102R | 0.68 | 3021 | -0.2135R | 648.59 | no |
| short_only | all_tp1 | 3384 | -0.0806R | 1586 | +0.0370R | 1.07 | 4970 | -0.0431R | 419.77 | no |
| short_only | all_tp2 | 2350 | -0.0982R | 1076 | +0.1467R | 1.22 | 3426 | -0.0213R | 365.25 | no |
| short_only | half_tp1_be_tp2 | 2785 | -0.1022R | 1252 | +0.0290R | 1.05 | 4037 | -0.0615R | 393.42 | no |
| F1_sym_4h_ema200 | all_tp1 | 3925 | -0.1238R | 1829 | +0.0037R | 1.01 | 5754 | -0.0833R | 643.33 | no |
| F1_sym_4h_ema200 | all_tp2 | 2706 | -0.1451R | 1225 | +0.0975R | 1.15 | 3931 | -0.0695R | 494.63 | no |
| F1_sym_4h_ema200 | half_tp1_be_tp2 | 3210 | -0.1353R | 1448 | -0.0048R | 0.99 | 4658 | -0.0948R | 539.31 | no |
| F2_sym_1d_ema200 | all_tp1 | 728 | -0.2083R | 1600 | -0.0124R | 0.98 | 2328 | -0.0736R | 281.57 | no |
| F2_sym_1d_ema200 | all_tp2 | 534 | -0.2468R | 1088 | +0.0664R | 1.10 | 1622 | -0.0367R | 204.72 | no |
| F2_sym_1d_ema200 | half_tp1_be_tp2 | 607 | -0.2273R | 1271 | -0.0246R | 0.96 | 1878 | -0.0901R | 230.42 | no |
| F2b_sym_1d_ema50 | all_tp1 | 3230 | -0.1268R | 1737 | -0.0002R | 1.00 | 4967 | -0.0825R | 545.46 | no |
| F2b_sym_1d_ema50 | all_tp2 | 2250 | -0.1527R | 1160 | +0.0858R | 1.13 | 3410 | -0.0716R | 453.90 | no |
| F2b_sym_1d_ema50 | half_tp1_be_tp2 | 2655 | -0.1293R | 1369 | -0.0102R | 0.98 | 4024 | -0.0888R | 457.82 | no |
| F3_btc_4h_ema200 | all_tp1 | 3729 | -0.1079R | 1718 | -0.0025R | 1.00 | 5447 | -0.0747R | 577.13 | no |
| F3_btc_4h_ema200 | all_tp2 | 2565 | -0.1247R | 1162 | +0.0808R | 1.12 | 3727 | -0.0606R | 439.06 | no |
| F3_btc_4h_ema200 | half_tp1_be_tp2 | 3046 | -0.1180R | 1361 | -0.0189R | 0.97 | 4407 | -0.0874R | 491.71 | no |
| F4_F1_and_F3 | all_tp1 | 3351 | -0.0930R | 1665 | +0.0116R | 1.02 | 5016 | -0.0583R | 465.04 | no |
| F4_F1_and_F3 | all_tp2 | 2287 | -0.0889R | 1112 | +0.1027R | 1.15 | 3399 | -0.0262R | 311.85 | no |
| F4_F1_and_F3 | half_tp1_be_tp2 | 2721 | -0.0972R | 1310 | -0.0012R | 1.00 | 4031 | -0.0660R | 374.58 | no |

## squeeze_1h (referencia adicional)

| Filtro | Salida (mejor IS) | IS n | IS Exp | OOS n | OOS Exp | PF OOS | Full n | Full Exp | Max DD Full R | LONG IS n/Exp | SHORT IS n/Exp | LONG OOS n/Exp | SHORT OOS n/Exp | Candidato |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|---|---|---|---|
| none | all_tp1 | 1224 | -0.1015R | 538 | -0.0752R | 0.88 | 1762 | -0.0935R | 223.91 | 479 / -0.2288R | 745 / -0.0197R | 209 / -0.1257R | 329 / -0.0432R | no |
| long_only | all_tp1 | 511 | -0.2259R | 226 | -0.1640R | 0.76 | 737 | -0.2069R | 172.37 | 511 / -0.2259R | 0 / +0.0000R | 226 / -0.1640R | 0 / +0.0000R | no |
| short_only | all_tp2 | 699 | +0.0243R | 327 | +0.0629R | 1.08 | 1026 | +0.0366R | 137.90 | 0 / +0.0000R | 699 / +0.0243R | 0 / +0.0000R | 327 / +0.0629R | SÍ |
| F1_sym_4h_ema200 | half_tp1_be_tp2 | 637 | -0.0285R | 318 | -0.0183R | 0.97 | 955 | -0.0251R | 107.36 | 173 / -0.1541R | 464 / +0.0183R | 69 / -0.3523R | 249 / +0.0742R | no |
| F2_sym_1d_ema200 | all_tp2 | 130 | +0.2214R | 297 | +0.0301R | 1.04 | 427 | +0.0884R | 51.30 | 23 / -0.0237R | 107 / +0.2741R | 81 / -0.5115R | 216 / +0.2332R | SÍ |
| F2b_sym_1d_ema50 | half_tp1_be_tp2 | 563 | -0.0166R | 302 | -0.0027R | 1.00 | 865 | -0.0117R | 98.55 | 121 / -0.1515R | 442 / +0.0204R | 74 / -0.2745R | 228 / +0.0856R | no |
| F3_btc_4h_ema200 | all_tp1 | 679 | +0.0044R | 318 | -0.1024R | 0.84 | 997 | -0.0296R | 93.97 | 245 / -0.1551R | 434 / +0.0945R | 87 / -0.3794R | 231 / +0.0019R | no |
| F4_F1_and_F3 | all_tp1 | 582 | +0.0110R | 297 | -0.0824R | 0.87 | 879 | -0.0206R | 82.31 | 173 / -0.1598R | 409 / +0.0832R | 66 / -0.3770R | 231 / +0.0018R | no |

### squeeze_1h: todos los estilos de salida

| Filtro | Salida | IS n | IS Exp | OOS n | OOS Exp | PF OOS | Full n | Full Exp | Max DD Full R | Candidato |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|
| none | all_tp1 | 1224 | -0.1015R | 538 | -0.0752R | 0.88 | 1762 | -0.0935R | 223.91 | no |
| none | all_tp2 | 1064 | -0.1377R | 480 | -0.0474R | 0.94 | 1544 | -0.1096R | 223.59 | no |
| none | half_tp1_be_tp2 | 1138 | -0.1054R | 506 | -0.0426R | 0.93 | 1644 | -0.0861R | 202.60 | no |
| long_only | all_tp1 | 511 | -0.2259R | 226 | -0.1640R | 0.76 | 737 | -0.2069R | 172.37 | no |
| long_only | all_tp2 | 460 | -0.2940R | 211 | -0.3325R | 0.62 | 671 | -0.3061R | 213.39 | no |
| long_only | half_tp1_be_tp2 | 480 | -0.2392R | 217 | -0.2126R | 0.70 | 697 | -0.2309R | 170.85 | no |
| short_only | all_tp1 | 796 | -0.0008R | 362 | -0.0898R | 0.86 | 1158 | -0.0286R | 122.40 | no |
| short_only | all_tp2 | 699 | +0.0243R | 327 | +0.0629R | 1.08 | 1026 | +0.0366R | 137.90 | SÍ |
| short_only | half_tp1_be_tp2 | 741 | +0.0132R | 338 | -0.0201R | 0.97 | 1079 | +0.0027R | 123.52 | no |
| F1_sym_4h_ema200 | all_tp1 | 691 | -0.0370R | 333 | -0.0934R | 0.86 | 1024 | -0.0553R | 113.02 | no |
| F1_sym_4h_ema200 | all_tp2 | 604 | -0.0308R | 312 | +0.0696R | 1.09 | 916 | +0.0034R | 124.45 | no |
| F1_sym_4h_ema200 | half_tp1_be_tp2 | 637 | -0.0285R | 318 | -0.0183R | 0.97 | 955 | -0.0251R | 107.36 | no |
| F2_sym_1d_ema200 | all_tp1 | 152 | +0.0925R | 322 | -0.0993R | 0.85 | 474 | -0.0378R | 66.53 | no |
| F2_sym_1d_ema200 | all_tp2 | 130 | +0.2214R | 297 | +0.0301R | 1.04 | 427 | +0.0884R | 51.30 | SÍ |
| F2_sym_1d_ema200 | half_tp1_be_tp2 | 137 | +0.1085R | 301 | -0.0395R | 0.94 | 438 | +0.0068R | 54.65 | no |
| F2b_sym_1d_ema50 | all_tp1 | 612 | -0.0463R | 318 | -0.0856R | 0.87 | 930 | -0.0597R | 102.37 | no |
| F2b_sym_1d_ema50 | all_tp2 | 541 | -0.0287R | 298 | +0.1029R | 1.14 | 839 | +0.0180R | 116.90 | no |
| F2b_sym_1d_ema50 | half_tp1_be_tp2 | 563 | -0.0166R | 302 | -0.0027R | 1.00 | 865 | -0.0117R | 98.55 | no |
| F3_btc_4h_ema200 | all_tp1 | 679 | +0.0044R | 318 | -0.1024R | 0.84 | 997 | -0.0296R | 93.97 | no |
| F3_btc_4h_ema200 | all_tp2 | 594 | -0.0043R | 298 | +0.0485R | 1.06 | 892 | +0.0133R | 76.26 | no |
| F3_btc_4h_ema200 | half_tp1_be_tp2 | 625 | -0.0012R | 304 | -0.0369R | 0.94 | 929 | -0.0129R | 84.02 | no |
| F4_F1_and_F3 | all_tp1 | 582 | +0.0110R | 297 | -0.0824R | 0.87 | 879 | -0.0206R | 82.31 | no |
| F4_F1_and_F3 | all_tp2 | 506 | +0.0094R | 277 | +0.0779R | 1.10 | 783 | +0.0337R | 81.17 | SÍ |
| F4_F1_and_F3 | half_tp1_be_tp2 | 534 | +0.0090R | 283 | -0.0162R | 0.97 | 817 | +0.0003R | 68.20 | no |

## Combinaciones que cumplen la regla de candidato

- viability_1h / short_only / all_tp2
- squeeze_1h / short_only / all_tp2
- squeeze_1h / F2_sym_1d_ema200 / all_tp2
- squeeze_1h / F4_F1_and_F3 / all_tp2 (la salida NO es la mejor según IS para ese scanner y filtro)

## Simulación de portafolio (30 USD, 0.75 USD/trade, 1 posición a la vez)

Filas: combinaciones candidatas cuya salida es la mejor según IS, el mejor filtro de régimen (por IS) de cada scanner principal, y las referencias sin filtro.

| Scanner | Filtro | Salida | Periodo | Trades tomados | Omitidos | Exp R | Equity final USD | Max DD USD | Max DD % | Racha máx. pérdidas |
|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|
| viability_1h | short_only | all_tp2 | IS | 145 | 397 | -0.1414R | 14.62 | 21.50 | 64.4% | 9 |
| viability_1h | short_only | all_tp2 | OOS | 56 | 220 | +0.3096R | 43.00 | 3.63 | 8.8% | 4 |
| viability_1h | short_only | all_tp2 | Full | 201 | 617 | -0.0158R | 27.62 | 21.50 | 64.4% | 9 |
| squeeze_1h | short_only | all_tp2 | IS | 161 | 538 | +0.0250R | 33.02 | 26.42 | 70.3% | 16 |
| squeeze_1h | short_only | all_tp2 | OOS | 77 | 250 | +0.0135R | 30.78 | 7.60 | 23.9% | 7 |
| squeeze_1h | short_only | all_tp2 | Full | 242 | 784 | +0.0073R | 31.32 | 26.42 | 70.3% | 16 |
| squeeze_1h | F2_sym_1d_ema200 | all_tp2 | IS | 41 | 89 | +0.3941R | 42.12 | 3.72 | 12.4% | 4 |
| squeeze_1h | F2_sym_1d_ema200 | all_tp2 | OOS | 82 | 215 | -0.2013R | 17.62 | 21.61 | 63.4% | 18 |
| squeeze_1h | F2_sym_1d_ema200 | all_tp2 | Full | 127 | 300 | -0.0277R | 27.36 | 21.61 | 49.3% | 18 |
| viability_1h | F4_F1_and_F3 | all_tp2 | IS | 155 | 417 | -0.1028R | 18.05 | 18.35 | 50.4% | 10 |
| viability_1h | F4_F1_and_F3 | all_tp2 | OOS | 57 | 206 | +0.0913R | 33.90 | 6.12 | 20.4% | 4 |
| viability_1h | F4_F1_and_F3 | all_tp2 | Full | 212 | 623 | -0.0506R | 21.95 | 24.47 | 67.2% | 10 |
| ema_cross_1h | F4_F1_and_F3 | half_tp1_be_tp2 | IS | 158 | 659 | +0.0955R | 41.32 | 9.34 | 19.6% | 5 |
| ema_cross_1h | F4_F1_and_F3 | half_tp1_be_tp2 | OOS | 64 | 368 | +0.2431R | 41.67 | 6.99 | 19.1% | 5 |
| ema_cross_1h | F4_F1_and_F3 | half_tp1_be_tp2 | Full | 222 | 1027 | +0.1380R | 52.98 | 9.34 | 19.6% | 5 |
| viability_1h | none | all_tp2 | IS | 222 | 688 | -0.2975R | -19.53 | 50.94 | 169.8% | 19 |
| viability_1h | none | all_tp2 | OOS | 76 | 290 | +0.1237R | 37.05 | 7.02 | 17.4% | 6 |
| viability_1h | none | all_tp2 | Full | 298 | 978 | -0.1901R | -12.48 | 51.83 | 172.8% | 19 |
| ema_cross_1h | none | all_tp2 | IS | 220 | 1309 | +0.0598R | 39.87 | 8.59 | 21.9% | 9 |
| ema_cross_1h | none | all_tp2 | OOS | 93 | 530 | +0.1278R | 38.91 | 13.18 | 35.6% | 15 |
| ema_cross_1h | none | all_tp2 | Full | 314 | 1838 | +0.0728R | 47.14 | 13.18 | 29.1% | 15 |
