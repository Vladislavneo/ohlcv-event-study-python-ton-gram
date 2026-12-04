# TONUSDT futures/leverage deep dive — four MTONGA posts

## Scope and non-negotiable limitations

This is a historical stress test, not a recommendation to use leverage. The execution market is Binance USD-M TONUSDT perpetual because the four events predate the TON→GRAM migration. Individual futures and spot trades are official Binance archive data. Telegram publication timestamps are recorded only to the second, so a nominal 0–300 ms alignment cannot establish true end-to-end latency. Archived top-of-book quotes are not available for these dates; the first observed trade is therefore only a price proxy, not a guaranteed executable ask.

## 300 ms and horizon summary

| telegram_id | futures_trades_first_300ms | first_futures_trade_at_or_after_300ms_delta_ms | futures_gap_vs_last_pre_event_pct | futures_vs_spot_basis_pct_at_proxy | return_1m_pct | spot_return_1m_pct | return_5m_pct | return_60m_pct | return_24h_pct | spot_return_24h_pct | mae_24h_last_trade_pct | mark_drawdown_24h_full_minutes_only_pct |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 482.000000 | 0.000000 | 696.000000 | 0.000000 | -0.163666 | 0.139344 | 0.000000 | 2.713115 | 5.581967 | 4.975410 | 4.909984 | -0.114754 | -0.090593 |
| 499.000000 | 0.000000 | 1571.000000 | 0.007538 | -0.097892 | 0.866812 | 0.828313 | 2.999925 | 2.246175 | -0.444712 | -0.451807 | -2.555212 | -2.381850 |
| 501.000000 | 0.000000 | 2844.000000 | 0.029042 | -0.094271 | 1.596864 | 1.595359 | 3.651013 | 5.124483 | 30.187994 | 30.166788 | -0.007258 | 0.515352 |
| 521.000000 | 2.000000 | 677.000000 | 0.000000 | -0.090000 | 1.791612 | 1.750000 | 5.735162 | 10.649585 | -3.838455 | -3.850000 | -4.609148 | -4.368932 |

## Interpretation

- `futures_trades_first_300ms` answers only whether Binance recorded trades in the nominal first 300 ms after the second-level Telegram timestamp.
- `first_futures_trade_at_or_after_300ms_delta_ms` is the first printed futures trade after the requested threshold. It is not necessarily the ask available to a market buy.
- Mark price is available only as 1-minute OHLC. The event-minute low may have occurred before the post; therefore liquidation tables show both an optimistic/confirmed full-minute view and a conservative event-minute-inclusive view.
- A simplified isolated-long liquidation threshold is shown across assumed MMRs of 0.5%, 1.0% and 2.5%. Historical account risk tiers, wallet equity and exact fees are unavailable, so these are ranges rather than exact liquidation prices.

## Cost sensitivity for the nominal 300 ms entry

The CSV `cost_scenarios.csv` applies fee rates of 2/5/10 bps per side and symmetric slippage of 0/2/5/10/20 bps per side to a $2,000 notional position backed by $100 of margin. Funding is added only when a holding window crosses a funding timestamp.
The CSV `breakeven_slippage.csv` solves for the maximum symmetric entry/exit slippage that would reduce net P&L to zero after the selected fee assumption.

## Quality status

Checks: 76 PASS, 0 non-PASS.

## Primary sources

- https://github.com/binance/binance-public-data/blob/master/README.md
- https://data.binance.vision/
- https://developers.binance.com/en/docs/products/derivatives-trading-usds-futures/Introduction
- https://academy.binance.com/en/articles/what-are-perpetual-futures-contracts
- https://www.bybit.com/en/help-center/article/Mark-Price-Calculation-Perpetual-Expiry-Contracts

## Reproducibility

Run `python futures_leverage_event_study.py`. The script downloads checksum-protected official archives, leaves originals unchanged and writes outputs to a separate directory.