# TON / GRAM — MTONGA Event Study

A reproducible event study of how `TONUSDT` reacted to four Telegram posts by Pavel Durov from the **Make TON Great Again (MTONGA)** series.

The project combines:

- **Spot analysis** — official Binance 1-second `TONUSDT` klines with `BTCUSDT` as a market control.
- **Futures deep dive** — tick-level Binance USD-M `TONUSDT` perpetual trades: a nominal 300 ms entry, fees and slippage, funding, and liquidation scenarios.

All raw archives are downloaded from [data.binance.vision](https://data.binance.vision/) and verified against the official SHA-256 checksums.

> [!WARNING]
> This is a historical, descriptive study. It is **not** trading advice and does not recommend positions or leverage. A sample of four events cannot establish a stable causal effect.

## Events

| Post | Date (2026, UTC) | Topic |
|---:|---|---|
| [482](https://t.me/durov/482) | April 9 | Step 1 — sub-second block times on TON |
| [499](https://t.me/durov/499) | April 23 | Sixfold reduction in network fees |
| [501](https://t.me/durov/501) | May 4 | Step 3 — Telegram as the largest validator, new ton.org and developer tooling |
| [521](https://t.me/durov/521) | June 1 | Step 4 — proposal to rename Toncoin/TON to Gram/GRAM |

## Key results (spot, 1-second data)

| Post | 1-min reaction | MFE 24h | MAE 24h | Return 24h | TON − BTC 24h |
|---:|---|---:|---:|---:|---:|
| 482 | mixed | +8.354% | −0.082% | +5.078% | +2.691% |
| 499 | mixed | +3.913% | −2.558% | −0.527% | −0.316% |
| 501 | positive | +38.724% | +0.000% | +30.312% | +29.202% |
| 521 | mixed | +14.043% | −4.648% | −3.898% | +1.855% |

- Not every post was followed by a gain: the 24-hour sign depends on the event.
- After posts 499 and 521, price first traded below the base level.
- Post 521 had a noticeable pre-event run-up of about +2.9% in the preceding hour.
- Automated data-quality checks: **0 FAIL** (spot), **76 / 76 PASS** (futures).

![Aggregate comparison](outputs/plots/aggregate_comparison.png)

Full reports:

- Spot: [`outputs/report.md`](outputs/report.md) (Ukrainian)
- Futures: [`outputs/futures_deep_dive/futures_report.md`](outputs/futures_deep_dive/futures_report.md) (English) · [Ukrainian version](outputs/futures_deep_dive/futures_report_uk.md)

## Repository structure

```
.
├── outputs/                              # Spot event study (1-second klines)
│   ├── ton_gram_event_study.py           # Main analysis script
│   ├── requirements.txt
│   ├── report.md                         # Full spot report
│   ├── event_study_results.xlsx          # All result tables in one workbook
│   ├── event_metrics.csv                 # Per-event metrics (MFE, MAE, returns)
│   ├── horizon_results.csv               # Returns at 1 min … 24 h horizons
│   ├── aggregate_statistics.csv          # Cross-event averages / medians
│   ├── delay_sensitivity.csv             # 0 / 1 / 2 / 5 min entry delays
│   ├── threshold_crossings.csv           # First crossings of price thresholds
│   ├── verified_event_timestamps.csv     # Telegram post timestamps (UTC)
│   ├── data_quality_log.csv              # Automated checks
│   ├── sources.md / sources.csv          # Primary sources
│   ├── plots/                            # Per-event and aggregate charts
│   └── futures_deep_dive/                # USD-M perpetual analysis
│       ├── futures_leverage_event_study.py
│       ├── futures_report.md / futures_report_uk.md
│       ├── futures_leverage_deep_dive.xlsx
│       ├── *.csv                         # Latency, costs, liquidations, OI, liquidity
│       └── plots/
├── work/                                 # Working directory (raw data, intermediate runs)
└── LICENSE
```

## Reproducing the results

Requires **Python 3.10+**. Commands below are for Windows PowerShell.

### Spot event study

```powershell
cd outputs
python -m pip install -r requirements.txt
python ton_gram_event_study.py
```

The script downloads only the required daily archives, verifies Binance SHA-256 checksums, and writes CSV, Markdown, and PNG results to `analysis_outputs/`. Existing archives are reused and never modified.

Optional arguments:

```powershell
python ton_gram_event_study.py --data-dir .\data --output-dir .\analysis_outputs
python ton_gram_event_study.py --no-download   # offline rerun with existing archives
```

### Futures deep dive

```powershell
cd outputs\futures_deep_dive
python -m pip install -r requirements.txt
python futures_leverage_event_study.py
```

Archives and `.CHECKSUM` files are saved to `futures_raw/`; results are written to `futures_deep_dive_run/`.

## Methodology and assumptions

- **Event time:** Telegram publication timestamps come from the machine-readable UTC `datetime` attribute in the public widget (second resolution).
- **Base price:** the `open` of the next full 1-second candle after the post. Entry delays of 0, 1, 2, and 5 minutes are reported separately.
- **Timestamps:** Binance kline timestamps mark the candle open time in UTC.
- **Ticker:** all +24-hour windows end before the TON → GRAM ticker change (June 15, 2026), so no ticker stitching is required.
- **Intra-second order:** 1-second OHLC candles do not reveal whether `high` or `low` came first within a second.
- **Market control:** `TON − BTC` returns and a pre-event market model reduce, but do not remove, the influence of market-wide news.
- **Futures execution:** historical best bid/ask is unavailable, so the first observed trade is only a proxy for the fill price. Mark price is 1-minute OHLC, so intraminute liquidation ordering is unknown. Liquidation results are scenarios across assumed maintenance-margin rates, not exact account reconstructions.

## Data sources

- [Binance Public Data](https://github.com/binance/binance-public-data) — spot klines, futures trades, mark/index/premium klines
- [Pavel Durov's Telegram channel](https://t.me/durov) — event posts
- See [`outputs/sources.md`](outputs/sources.md) for the full list.

## License

[MIT](LICENSE) © 2026 Vladislavneo
