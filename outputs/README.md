# TON / GRAM MTONGA event study

Historical, reproducible analysis of four Pavel Durov posts using official
Binance Spot 1-second `TONUSDT` and `BTCUSDT` kline archives.

This project is not trading advice and does not recommend positions or leverage.

## Run on Windows

```powershell
python -m pip install -r requirements.txt
python ton_gram_event_study.py
```

The second command downloads only the required daily archives, verifies Binance
SHA-256 checksums, and writes CSV, Markdown, and PNG results to
`analysis_outputs`. Existing archives are reused and never modified.

Optional paths:

```powershell
python ton_gram_event_study.py --data-dir .\data --output-dir .\analysis_outputs
```

For an offline rerun after the archives have already been downloaded:

```powershell
python ton_gram_event_study.py --no-download
```

## Main assumptions

- Telegram publication timestamps come from the machine-readable UTC
  `datetime` attribute in the public widget.
- The primary base is the `open` of the next full 1-second candle.
- Binance timestamps identify candle open time and are UTC.
- All four +24-hour windows occur before the TON-to-GRAM ticker transition, so
  no ticker stitching is performed.
- Second candles still do not reveal the order of `high` and `low` within the
  second.
- The four-event sample is descriptive and cannot establish a stable causal
  effect.
