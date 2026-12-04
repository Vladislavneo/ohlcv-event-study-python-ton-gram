# Futures/leverage deep dive

This package reproduces the Binance USD-M `TONUSDT` perpetual analysis for Telegram posts 482, 499, 501 and 521.

## Run

Install dependencies once:

```powershell
py -m pip install -r requirements.txt
```

Then run from this folder:

```powershell
py futures_leverage_event_study.py
```

The script downloads official Binance archives and `.CHECKSUM` files into `futures_raw/`, verifies SHA-256, leaves originals unchanged, and writes results to `futures_deep_dive_run/`.

## Main limitations

- Telegram publication timestamps are second-resolved, so sub-second event alignment is nominal.
- Historical best bid/ask is unavailable for these dates; the first observed trade is a proxy, not a guaranteed market-order fill.
- Mark/index/premium archives are 1-minute OHLC, so intraminute liquidation ordering remains unknown.
- Historical account-specific maintenance-margin brackets and wallet state are unavailable; liquidation results are scenarios rather than exact reconstructions.
- Four selected events cannot establish a stable probability or causal trading edge.
