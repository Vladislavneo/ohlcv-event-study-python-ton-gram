#!/usr/bin/env python3
"""Reproducible event study for four Pavel Durov MTONGA posts.

The script downloads official Binance Spot 1-second daily kline archives for
TONUSDT and BTCUSDT, verifies their published SHA-256 checksums when available,
performs data-quality checks, calculates event-study metrics, and writes CSV,
Markdown, and PNG outputs without modifying the downloaded archives.

This is historical research, not trading advice.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import math
import os
import re
import sys
import zipfile
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Iterable

import matplotlib

matplotlib.use("Agg")
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import requests
from zoneinfo import ZoneInfo


# ---------------------------------------------------------------------------
# Configuration: these paths are relative and may be overridden on the CLI.
# ---------------------------------------------------------------------------
SCRIPT_DIR = Path(__file__).resolve().parent
DEFAULT_DATA_DIR = SCRIPT_DIR / "data" / "binance_spot_1s"
DEFAULT_OUTPUT_DIR = SCRIPT_DIR / "analysis_outputs"

BINANCE_ARCHIVE_ROOT = "https://data.binance.vision/data/spot/daily/klines"
ASSET_SYMBOL = "TONUSDT"
CONTROL_SYMBOL = "BTCUSDT"
INTERVAL = "1s"
MARKET = "Binance Spot"

POST_HORIZONS_MINUTES = [1, 2, 3, 5, 10, 15, 30, 60, 120, 360, 720, 1440]
PRE_OFFSETS_MINUTES = [-60, -30, -15, -5, -1]
DELAY_MINUTES = [0, 1, 2, 5]
LIQUIDATION_DRAWDOWN_THRESHOLDS_PCT = [-0.5, -1.0, -2.0, -3.0, -5.0, -10.0]
MARKET_MODEL_START_MINUTES = -1440
MARKET_MODEL_END_MINUTES = -60
VOLUME_BASELINE_MINUTES = 60
PRIMARY_EVENT_WINDOW_MINUTES = 120
FULL_EVENT_WINDOW_MINUTES = 1440

KLINE_COLUMNS = [
    "open_time_raw",
    "open",
    "high",
    "low",
    "close",
    "volume",
    "close_time_raw",
    "quote_volume",
    "trade_count",
    "taker_buy_base_volume",
    "taker_buy_quote_volume",
    "ignore",
]


@dataclass(frozen=True)
class Event:
    telegram_id: int
    step: int
    timestamp_utc: pd.Timestamp
    edited: bool
    short_description: str

    @property
    def label(self) -> str:
        return f"Step {self.step} / post {self.telegram_id}"

    @property
    def source_url(self) -> str:
        return f"https://t.me/durov/{self.telegram_id}"


EVENTS = [
    Event(
        482,
        1,
        pd.Timestamp("2026-04-09T14:09:27Z"),
        False,
        "TON sub-second upgrade; first of seven MTONGA steps.",
    ),
    Event(
        499,
        2,
        pd.Timestamp("2026-04-23T17:12:59Z"),
        True,
        "Announcement that TON fees would be cut sixfold; treated as step 2 by sequence.",
    ),
    Event(
        501,
        3,
        pd.Timestamp("2026-05-04T14:54:43Z"),
        False,
        "Fees reduced; Telegram to become the driving force and largest validator.",
    ),
    Event(
        521,
        4,
        pd.Timestamp("2026-06-01T15:40:13Z"),
        True,
        "Proposal to rename the native currency from Toncoin/TON to Gram/GRAM.",
    ),
]


SOURCES = [
    (
        "Binance public market data",
        "Official daily Binance Spot 1-second kline archives used for TONUSDT and BTCUSDT.",
        "https://github.com/binance/binance-public-data/blob/master/README.md",
    ),
    (
        "Binance Spot API kline specification",
        "Defines kline fields, UTC default, and supported 1-second interval.",
        "https://github.com/binance/binance-spot-api-docs/blob/master/rest-api.md#klinecandlestick-data",
    ),
    (
        "Durov post 482",
        "First MTONGA step and sub-second upgrade announcement.",
        "https://t.me/durov/482",
    ),
    (
        "Durov post 499",
        "Sixfold fee-cut announcement.",
        "https://t.me/durov/499",
    ),
    (
        "Durov post 501",
        "Third step: fees, Telegram validator role, and technical focus.",
        "https://t.me/durov/501",
    ),
    (
        "Durov post 521",
        "Fourth step: Toncoin/TON to Gram/GRAM naming proposal.",
        "https://t.me/durov/521",
    ),
    (
        "TON sub-second documentation",
        "Mainnet timing and technical context for the first step.",
        "https://docs.ton.org/subsecond",
    ),
    (
        "TON Core channel",
        "Fee-reduction rollout, validator vote, and later network updates.",
        "https://t.me/s/toncore",
    ),
    (
        "TON official channel",
        "Community vote and implementation of the Gram rename.",
        "https://t.me/s/toncoin?after=2379",
    ),
    (
        "TON website",
        "Current official distinction between TON blockchain and Gram/GRAM currency.",
        "https://www.ton.org/en",
    ),
    (
        "Bybit rebrand schedule",
        "Venue-specific TON and GRAM delisting/listing dates demonstrating that ticker continuity differs by venue.",
        "https://announcements.bybit.com/en/article/bybit-to-support-toncoin-ton-rebrand-and-ticker-change-to-gram-gram--blt617f4bf48950ab77/",
    ),
    (
        "OKX rebrand schedule",
        "Venue-specific TON delisting and GRAM listing schedule.",
        "https://www.okx.com/en-ae/help/okx-to-support-ton-crypto-migration",
    ),
    (
        "April 9 broad-market context",
        "Contemporaneous report on Bitcoin and risk assets amid uncertainty around the Iran ceasefire.",
        "https://ca.investing.com/news/stock-market-news/bitcoin-slips-below-71k-amid-doubts-over-iran-ceasefire-4556079",
    ),
    (
        "April 23 broad-market context",
        "Reuters market report noting war concerns, oil moves, and a contemporaneous Bitcoin decline.",
        "https://www.kitco.com/news/off-the-wire/2026-04-23/us-world-shares-ease-oil-climbs-investors-juggle-war-worries-mixed",
    ),
    (
        "Early-June broad crypto context",
        "Reuters-based report on Bitcoin weakness, ETF outflows, and market-wide liquidations after the fourth event.",
        "https://m.economictimes.com/markets/cryptocurrency/crypto-news/bitcoin-falls-12-in-a-week-drops-below-key-70k-level-as-etf-outflows-accelerate/amp_articleshow/131478285.cms",
    ),
]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=DEFAULT_DATA_DIR)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    parser.add_argument("--no-download", action="store_true", help="Use already downloaded archives only.")
    return parser.parse_args()


def archive_url(symbol: str, day: date) -> str:
    filename = f"{symbol}-{INTERVAL}-{day.isoformat()}.zip"
    return f"{BINANCE_ARCHIVE_ROOT}/{symbol}/{INTERVAL}/{filename}"


def required_days() -> list[date]:
    days: set[date] = set()
    for event in EVENTS:
        event_day = event.timestamp_utc.date()
        days.add(event_day - timedelta(days=1))
        days.add(event_day)
        days.add(event_day + timedelta(days=1))
    return sorted(days)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def download_file(session: requests.Session, url: str, path: Path) -> None:
    response = session.get(url, timeout=90, stream=True)
    response.raise_for_status()
    temp_path = path.with_suffix(path.suffix + ".part")
    with temp_path.open("wb") as handle:
        for chunk in response.iter_content(1024 * 1024):
            if chunk:
                handle.write(chunk)
    temp_path.replace(path)


def fetch_archives(data_dir: Path, allow_download: bool) -> pd.DataFrame:
    data_dir.mkdir(parents=True, exist_ok=True)
    records: list[dict] = []
    session = requests.Session()
    session.headers.update({"User-Agent": "MTONGA-event-study/1.0"})

    for symbol in (ASSET_SYMBOL, CONTROL_SYMBOL):
        for day in required_days():
            url = archive_url(symbol, day)
            path = data_dir / url.rsplit("/", 1)[-1]
            checksum_url = url + ".CHECKSUM"
            checksum_path = path.with_suffix(path.suffix + ".CHECKSUM")
            if not path.exists():
                if not allow_download:
                    raise FileNotFoundError(f"Missing required archive: {path}")
                print(f"Downloading {url}")
                download_file(session, url, path)
            if not checksum_path.exists() and allow_download:
                try:
                    download_file(session, checksum_url, checksum_path)
                except requests.HTTPError:
                    pass

            actual_hash = sha256_file(path)
            expected_hash = None
            checksum_ok = None
            if checksum_path.exists():
                match = re.search(r"\b([0-9a-fA-F]{64})\b", checksum_path.read_text(encoding="utf-8"))
                if match:
                    expected_hash = match.group(1).lower()
                    checksum_ok = actual_hash == expected_hash
                    if not checksum_ok:
                        raise ValueError(f"Checksum failed for {path.name}")

            records.append(
                {
                    "check": "archive_download_and_checksum",
                    "symbol": symbol,
                    "date": day.isoformat(),
                    "file": path.name,
                    "source_url": url,
                    "bytes": path.stat().st_size,
                    "sha256": actual_hash,
                    "expected_sha256": expected_hash,
                    "status": "PASS" if checksum_ok is not False else "FAIL",
                    "details": "Official checksum verified" if checksum_ok else "Archive downloaded; official checksum unavailable",
                }
            )
    return pd.DataFrame(records)


def read_archive(path: Path, symbol: str, day: date) -> pd.DataFrame:
    with zipfile.ZipFile(path) as archive:
        members = [name for name in archive.namelist() if name.lower().endswith(".csv")]
        if len(members) != 1:
            raise ValueError(f"Expected one CSV inside {path.name}, found {members}")
        with archive.open(members[0]) as handle:
            frame = pd.read_csv(handle, header=None, names=KLINE_COLUMNS)

    numeric_columns = [
        "open",
        "high",
        "low",
        "close",
        "volume",
        "quote_volume",
        "trade_count",
        "taker_buy_base_volume",
        "taker_buy_quote_volume",
    ]
    for column in numeric_columns:
        frame[column] = pd.to_numeric(frame[column], errors="raise")

    # Binance Spot archive timestamps from 2025 onward are microseconds.
    timestamp_digits = len(str(int(frame["open_time_raw"].iloc[0])))
    unit = "us" if timestamp_digits == 16 else "ms"
    frame["timestamp"] = pd.to_datetime(frame["open_time_raw"], unit=unit, utc=True)
    frame["close_timestamp"] = pd.to_datetime(frame["close_time_raw"], unit=unit, utc=True)
    frame["symbol"] = symbol
    frame["source_date"] = day.isoformat()
    return frame


def load_market_data(data_dir: Path) -> tuple[dict[str, pd.DataFrame], pd.DataFrame]:
    frames: dict[str, list[pd.DataFrame]] = {ASSET_SYMBOL: [], CONTROL_SYMBOL: []}
    qa: list[dict] = []

    for symbol in frames:
        for day in required_days():
            path = data_dir / f"{symbol}-{INTERVAL}-{day.isoformat()}.zip"
            frame = read_archive(path, symbol, day)
            expected_start = pd.Timestamp(day, tz="UTC")
            expected_end = expected_start + pd.Timedelta(days=1) - pd.Timedelta(seconds=1)
            gaps = frame["timestamp"].diff().dropna()
            bad_ohlc = (
                (frame["high"] < frame[["open", "close", "low"]].max(axis=1))
                | (frame["low"] > frame[["open", "close", "high"]].min(axis=1))
                | (frame[["open", "high", "low", "close"]] <= 0).any(axis=1)
                | (frame["volume"] < 0)
            )
            close_delta_us = (frame["close_time_raw"] - frame["open_time_raw"]).unique()
            expected_close_delta = 999_999 if len(str(int(frame["open_time_raw"].iloc[0]))) == 16 else 999

            checks = [
                ("row_count_86400", len(frame) == 86_400, f"rows={len(frame)}"),
                ("timestamp_unique", frame["timestamp"].is_unique, f"duplicates={frame['timestamp'].duplicated().sum()}"),
                ("timestamp_sorted", frame["timestamp"].is_monotonic_increasing, "ascending open time"),
                ("one_second_frequency", (gaps == pd.Timedelta(seconds=1)).all(), f"non_1s_gaps={(gaps != pd.Timedelta(seconds=1)).sum()}"),
                ("utc_day_bounds", frame["timestamp"].iloc[0] == expected_start and frame["timestamp"].iloc[-1] == expected_end, f"{frame['timestamp'].iloc[0]} to {frame['timestamp'].iloc[-1]}"),
                ("candle_label_is_open_time", len(close_delta_us) == 1 and close_delta_us[0] == expected_close_delta, f"close_minus_open_raw={close_delta_us.tolist()}"),
                ("ohlcv_consistency", not bad_ohlc.any(), f"bad_rows={int(bad_ohlc.sum())}"),
            ]
            for check_name, passed, details in checks:
                qa.append(
                    {
                        "check": check_name,
                        "symbol": symbol,
                        "date": day.isoformat(),
                        "file": path.name,
                        "status": "PASS" if passed else "FAIL",
                        "details": details,
                    }
                )
            qa.extend(
                [
                    {
                        "check": "zero_volume_seconds",
                        "symbol": symbol,
                        "date": day.isoformat(),
                        "file": path.name,
                        "status": "INFO",
                        "details": f"count={int((frame['volume'] == 0).sum())}; carried prices are expected Binance kline behavior",
                    },
                    {
                        "check": "timestamp_unit",
                        "symbol": symbol,
                        "date": day.isoformat(),
                        "file": path.name,
                        "status": "PASS",
                        "details": "microseconds UTC" if len(str(int(frame["open_time_raw"].iloc[0]))) == 16 else "milliseconds UTC",
                    },
                ]
            )
            frames[symbol].append(frame)

    combined: dict[str, pd.DataFrame] = {}
    for symbol, symbol_frames in frames.items():
        data = pd.concat(symbol_frames, ignore_index=True).sort_values("timestamp")
        if data["timestamp"].duplicated().any():
            raise ValueError(f"Duplicate timestamps after concatenation for {symbol}")
        combined[symbol] = data.set_index("timestamp", drop=False)
    return combined, pd.DataFrame(qa)


def event_timestamp_table() -> pd.DataFrame:
    rows = []
    kyiv = ZoneInfo("Europe/Kyiv")
    for event in EVENTS:
        utc_dt = event.timestamp_utc.to_pydatetime()
        kyiv_dt = utc_dt.astimezone(kyiv)
        rows.append(
            {
                "telegram_id": event.telegram_id,
                "step": event.step,
                "source_timezone": "UTC (+00:00 in Telegram HTML datetime attribute)",
                "published_utc": utc_dt.isoformat(),
                "published_kyiv": kyiv_dt.isoformat(),
                "kyiv_utc_offset": kyiv_dt.strftime("%z"),
                "visible_telegram_precision": "minute",
                "machine_timestamp_precision": "second",
                "edited_flag": event.edited,
                "edit_timestamp_available": False,
                "verification_method": "Public Telegram widget: data-post ID plus machine-readable <time datetime=...+00:00>; visible minute cross-check",
                "confidence": "high for original publication timestamp",
                "short_description": event.short_description,
                "source_url": event.source_url,
            }
        )
    return pd.DataFrame(rows)


def exact_row(data: pd.DataFrame, timestamp: pd.Timestamp) -> pd.Series:
    try:
        row = data.loc[timestamp]
    except KeyError as error:
        raise KeyError(f"Required candle missing at {timestamp}") from error
    if isinstance(row, pd.DataFrame):
        raise ValueError(f"Duplicate candle at {timestamp}")
    return row


def interval_slice(data: pd.DataFrame, start: pd.Timestamp, end: pd.Timestamp) -> pd.DataFrame:
    result = data.loc[(data.index >= start) & (data.index <= end)]
    if result.empty:
        raise ValueError(f"No data in interval {start} to {end}")
    return result


def resample_1m(data: pd.DataFrame) -> pd.DataFrame:
    result = data.resample("1min", label="left", closed="left").agg(
        open=("open", "first"),
        high=("high", "max"),
        low=("low", "min"),
        close=("close", "last"),
        volume=("volume", "sum"),
        quote_volume=("quote_volume", "sum"),
        trade_count=("trade_count", "sum"),
    )
    return result.dropna(subset=["open", "close"])


def market_model(asset: pd.DataFrame, control: pd.DataFrame, event_time: pd.Timestamp) -> dict:
    start = event_time + pd.Timedelta(minutes=MARKET_MODEL_START_MINUTES)
    end = event_time + pd.Timedelta(minutes=MARKET_MODEL_END_MINUTES)
    asset_1m = resample_1m(interval_slice(asset, start, end))
    control_1m = resample_1m(interval_slice(control, start, end))
    joined = pd.DataFrame(
        {
            "asset": np.log(asset_1m["close"]).diff(),
            "control": np.log(control_1m["close"]).diff(),
        }
    ).dropna()
    if len(joined) < 120:
        return {"alpha_per_minute": np.nan, "beta": np.nan, "r_squared": np.nan, "n": len(joined)}
    x = np.column_stack([np.ones(len(joined)), joined["control"].to_numpy()])
    y = joined["asset"].to_numpy()
    coefficients, *_ = np.linalg.lstsq(x, y, rcond=None)
    fitted = x @ coefficients
    residual = y - fitted
    ss_res = float(np.sum(residual**2))
    ss_tot = float(np.sum((y - y.mean()) ** 2))
    r_squared = 1.0 - ss_res / ss_tot if ss_tot > 0 else np.nan
    return {
        "alpha_per_minute": float(coefficients[0]),
        "beta": float(coefficients[1]),
        "r_squared": r_squared,
        "n": int(len(joined)),
    }


def percent_change(value: float, base: float) -> float:
    return (float(value) / float(base) - 1.0) * 100.0


def first_crossing(window: pd.DataFrame, level: float, field: str) -> tuple[float, str | None]:
    hits = window.loc[window[field] >= level]
    if hits.empty:
        return np.nan, None
    timestamp = hits.index[0]
    elapsed = (timestamp - window.index[0]).total_seconds()
    return float(elapsed), timestamp.isoformat()


def analyze_event(
    event: Event,
    asset: pd.DataFrame,
    control: pd.DataFrame,
) -> tuple[dict, list[dict], list[dict], list[dict], pd.DataFrame]:
    event_time = event.timestamp_utc
    event_second = event_time.floor("s")
    next_full_second = event_second + pd.Timedelta(seconds=1)
    pre_event_second = event_second - pd.Timedelta(seconds=1)

    event_row = exact_row(asset, event_second)
    base_row = exact_row(asset, next_full_second)
    pre_row = exact_row(asset, pre_event_second)
    btc_base_row = exact_row(control, next_full_second)
    base_price = float(base_row["open"])
    btc_base_price = float(btc_base_row["open"])

    full_end = next_full_second + pd.Timedelta(minutes=FULL_EVENT_WINDOW_MINUTES) - pd.Timedelta(seconds=1)
    full_window = interval_slice(asset, next_full_second, full_end)
    btc_full_window = interval_slice(control, next_full_second, full_end)
    pre_60 = interval_slice(
        asset,
        event_second - pd.Timedelta(minutes=VOLUME_BASELINE_MINUTES),
        pre_event_second,
    )
    pre_60_1m = resample_1m(pre_60)
    post_120 = interval_slice(
        asset,
        next_full_second,
        next_full_second + pd.Timedelta(minutes=PRIMARY_EVENT_WINDOW_MINUTES) - pd.Timedelta(seconds=1),
    )
    post_120_1m = resample_1m(post_120)
    post_60_1m = post_120_1m.iloc[:60]

    model = market_model(asset, control, event_time)

    max_high_idx = full_window["high"].idxmax()
    min_low_idx = full_window["low"].idxmin()
    max_high = float(full_window.loc[max_high_idx, "high"])
    min_low = float(full_window.loc[min_low_idx, "low"])
    mfe_24h = percent_change(max_high, base_price)
    mae_24h = percent_change(min_low, base_price)
    time_to_mfe_seconds = (max_high_idx - next_full_second).total_seconds()
    time_to_mae_seconds = (min_low_idx - next_full_second).total_seconds()

    # Intrasecond order is unknowable from OHLCV. Report ranges, not paths.
    low_vs_open_pct = ((full_window["low"] / full_window["open"]) - 1.0) * 100.0
    high_low_range_pct = ((full_window["low"] / full_window["high"]) - 1.0) * 100.0
    worst_low_vs_open_idx = low_vs_open_pct.idxmin()
    widest_high_low_idx = high_low_range_pct.idxmin()

    close_1m_time = next_full_second + pd.Timedelta(minutes=1) - pd.Timedelta(seconds=1)
    close_1m = float(exact_row(asset, close_1m_time)["close"])
    first_minute = interval_slice(asset, next_full_second, close_1m_time)
    first_minute_mfe = percent_change(first_minute["high"].max(), base_price)
    first_minute_mae = percent_change(first_minute["low"].min(), base_price)
    close_1m_return = percent_change(close_1m, base_price)
    if close_1m_return > 0 and first_minute_mae >= 0:
        reaction = "positive"
    elif close_1m_return < 0 and first_minute_mfe <= 0:
        reaction = "negative"
    else:
        reaction = "mixed"

    first_high_seconds, first_high_time = first_crossing(full_window, base_price * (1 + 1e-12), "high")
    first_close_seconds, first_close_time = first_crossing(full_window, base_price * (1 + 1e-12), "close")
    lows_below_base = full_window.loc[full_window["low"] < base_price]
    closes_below_base = full_window.loc[full_window["close"] < base_price]
    first_low_below_time = None if lows_below_base.empty else lows_below_base.index[0]
    first_close_below_time = None if closes_below_base.empty else closes_below_base.index[0]

    horizon_rows: list[dict] = []
    for offset in PRE_OFFSETS_MINUTES:
        price_time = event_second + pd.Timedelta(minutes=offset)
        price = float(exact_row(asset, price_time)["close"])
        btc_price = float(exact_row(control, price_time)["close"])
        horizon_rows.append(
            {
                "telegram_id": event.telegram_id,
                "step": event.step,
                "period": "pre",
                "offset_minutes": offset,
                "price_timestamp_utc": price_time.isoformat(),
                "asset_close": price,
                "asset_return_vs_main_base_pct": percent_change(price, base_price),
                "pre_event_runup_to_last_pre_close_pct": percent_change(float(pre_row["close"]), price),
                "btc_close": btc_price,
                "btc_return_vs_main_base_pct": percent_change(btc_price, btc_base_price),
                "market_adjusted_return_pct": np.nan,
                "market_model_abnormal_log_pct": np.nan,
                "mfe_pct": np.nan,
                "mae_pct": np.nan,
            }
        )

    for horizon in POST_HORIZONS_MINUTES:
        end_time = next_full_second + pd.Timedelta(minutes=horizon) - pd.Timedelta(seconds=1)
        window = interval_slice(asset, next_full_second, end_time)
        btc_window = interval_slice(control, next_full_second, end_time)
        asset_close = float(window.iloc[-1]["close"])
        btc_close = float(btc_window.iloc[-1]["close"])
        asset_return = percent_change(asset_close, base_price)
        btc_return = percent_change(btc_close, btc_base_price)
        max_idx = window["high"].idxmax()
        min_idx = window["low"].idxmin()
        minute_volume = resample_1m(window)["volume"]
        alpha = model["alpha_per_minute"]
        beta = model["beta"]
        asset_log = math.log(asset_close / base_price)
        btc_log = math.log(btc_close / btc_base_price)
        abnormal_log = (
            (asset_log - (alpha * horizon + beta * btc_log)) * 100.0
            if np.isfinite(alpha) and np.isfinite(beta)
            else np.nan
        )
        horizon_rows.append(
            {
                "telegram_id": event.telegram_id,
                "step": event.step,
                "period": "post",
                "offset_minutes": horizon,
                "price_timestamp_utc": end_time.isoformat(),
                "asset_close": asset_close,
                "asset_return_vs_main_base_pct": asset_return,
                "pre_event_runup_to_last_pre_close_pct": np.nan,
                "btc_close": btc_close,
                "btc_return_vs_main_base_pct": btc_return,
                "market_adjusted_return_pct": asset_return - btc_return,
                "market_model_abnormal_log_pct": abnormal_log,
                "mfe_pct": percent_change(float(window["high"].max()), base_price),
                "mae_pct": percent_change(float(window["low"].min()), base_price),
                "time_to_mfe_seconds": (max_idx - next_full_second).total_seconds(),
                "time_to_mae_seconds": (min_idx - next_full_second).total_seconds(),
                "max_1s_volume": float(window["volume"].max()),
                "max_1m_volume": float(minute_volume.max()),
                "max_1m_volume_vs_pre60_mean": float(minute_volume.max() / pre_60_1m["volume"].mean()) if pre_60_1m["volume"].mean() > 0 else np.nan,
                "max_1m_volume_vs_pre60_median": float(minute_volume.max() / pre_60_1m["volume"].median()) if pre_60_1m["volume"].median() > 0 else np.nan,
            }
        )

    threshold_rows: list[dict] = []
    for threshold in [1, 2, 3, 5, 10]:
        level = base_price * (1.0 + threshold / 100.0)
        high_seconds, high_time = first_crossing(full_window, level, "high")
        close_seconds, close_time = first_crossing(full_window, level, "close")
        threshold_rows.append(
            {
                "telegram_id": event.telegram_id,
                "step": event.step,
                "threshold_type": "upside",
                "threshold_pct": threshold,
                "reached_by_high": np.isfinite(high_seconds),
                "first_high_cross_seconds": high_seconds,
                "first_high_cross_utc": high_time,
                "reached_by_close": np.isfinite(close_seconds),
                "first_close_cross_seconds": close_seconds,
                "first_close_cross_utc": close_time,
            }
        )
    for threshold in LIQUIDATION_DRAWDOWN_THRESHOLDS_PCT:
        level = base_price * (1.0 + threshold / 100.0)
        hits = full_window.loc[full_window["low"] <= level]
        first_time = None if hits.empty else hits.index[0]
        threshold_rows.append(
            {
                "telegram_id": event.telegram_id,
                "step": event.step,
                "threshold_type": "drawdown",
                "threshold_pct": threshold,
                "reached_by_low": not hits.empty,
                "first_low_cross_seconds": np.nan if hits.empty else (first_time - next_full_second).total_seconds(),
                "first_low_cross_utc": None if hits.empty else first_time.isoformat(),
            }
        )

    delay_rows: list[dict] = []
    for delay in DELAY_MINUTES:
        delayed_base_time = next_full_second + pd.Timedelta(minutes=delay)
        delayed_base = float(exact_row(asset, delayed_base_time)["open"])
        for horizon in POST_HORIZONS_MINUTES:
            delayed_end = delayed_base_time + pd.Timedelta(minutes=horizon) - pd.Timedelta(seconds=1)
            delayed_window = interval_slice(asset, delayed_base_time, delayed_end)
            delay_rows.append(
                {
                    "telegram_id": event.telegram_id,
                    "step": event.step,
                    "delay_minutes": delay,
                    "base_time_utc": delayed_base_time.isoformat(),
                    "base_open": delayed_base,
                    "horizon_minutes": horizon,
                    "close_return_pct": percent_change(float(delayed_window.iloc[-1]["close"]), delayed_base),
                    "mfe_pct": percent_change(float(delayed_window["high"].max()), delayed_base),
                    "mae_pct": percent_change(float(delayed_window["low"].min()), delayed_base),
                }
            )

    after_max = full_window.loc[full_window.index > max_high_idx]
    gain_returned_below_base_after_peak = bool((after_max["low"] < base_price).any()) if not after_max.empty else False
    close_24h = float(full_window.iloc[-1]["close"])

    metrics = {
        "telegram_id": event.telegram_id,
        "step": event.step,
        "event_time_utc": event_time.isoformat(),
        "event_time_kyiv": event_time.tz_convert("Europe/Kyiv").isoformat(),
        "market": MARKET,
        "asset_symbol": ASSET_SYMBOL,
        "control_symbol": CONTROL_SYMBOL,
        "pre_event_close_time_utc": pre_event_second.isoformat(),
        "pre_event_close": float(pre_row["close"]),
        "event_second_open_rough": float(event_row["open"]),
        "event_second_high": float(event_row["high"]),
        "event_second_low": float(event_row["low"]),
        "event_second_close": float(event_row["close"]),
        "event_second_open_return_to_close_pct": percent_change(float(event_row["close"]), float(event_row["open"])),
        "main_base_time_utc": next_full_second.isoformat(),
        "main_base_next_full_second_open": base_price,
        "btc_base_next_full_second_open": btc_base_price,
        "initial_reaction_1m": reaction,
        "close_return_1m_pct": close_1m_return,
        "first_minute_mfe_pct": first_minute_mfe,
        "first_minute_mae_pct": first_minute_mae,
        "mfe_24h_pct": mfe_24h,
        "mae_24h_pct": mae_24h,
        "time_to_mfe_seconds": time_to_mfe_seconds,
        "time_to_mae_seconds": time_to_mae_seconds,
        "mfe_time_utc": max_high_idx.isoformat(),
        "mae_time_utc": min_low_idx.isoformat(),
        "worst_1s_low_vs_open_pct": float(low_vs_open_pct.min()),
        "worst_1s_low_vs_open_time_utc": worst_low_vs_open_idx.isoformat(),
        "widest_1s_high_to_low_range_pct": float(high_low_range_pct.min()),
        "widest_1s_range_time_utc": widest_high_low_idx.isoformat(),
        "max_1s_volume_120m": float(post_120["volume"].max()),
        "max_1s_volume_time_utc": post_120["volume"].idxmax().isoformat(),
        "max_1m_volume_120m": float(post_120_1m["volume"].max()),
        "max_1m_volume_time_utc": post_120_1m["volume"].idxmax().isoformat(),
        "pre60_1m_volume_mean": float(pre_60_1m["volume"].mean()),
        "pre60_1m_volume_median": float(pre_60_1m["volume"].median()),
        "max_1m_volume_vs_pre60_mean": float(post_120_1m["volume"].max() / pre_60_1m["volume"].mean()) if pre_60_1m["volume"].mean() > 0 else np.nan,
        "max_1m_volume_vs_pre60_median": float(post_120_1m["volume"].max() / pre_60_1m["volume"].median()) if pre_60_1m["volume"].median() > 0 else np.nan,
        "pre60_volatility_1m_log_return_pct": float(np.log(pre_60_1m["close"]).diff().std(ddof=1) * 100.0),
        "post60_volatility_1m_log_return_pct": float(np.log(post_60_1m["close"]).diff().std(ddof=1) * 100.0),
        "first_high_above_base_seconds": first_high_seconds,
        "first_high_above_base_utc": first_high_time,
        "first_close_above_base_seconds": first_close_seconds,
        "first_close_above_base_utc": first_close_time,
        "first_low_below_base_seconds": np.nan if first_low_below_time is None else (first_low_below_time - next_full_second).total_seconds(),
        "first_low_below_base_utc": None if first_low_below_time is None else first_low_below_time.isoformat(),
        "first_close_below_base_seconds": np.nan if first_close_below_time is None else (first_close_below_time - next_full_second).total_seconds(),
        "first_close_below_base_utc": None if first_close_below_time is None else first_close_below_time.isoformat(),
        "first_observed_direction": (
            "down_before_up"
            if first_low_below_time is not None
            and (first_high_time is None or first_low_below_time < pd.Timestamp(first_high_time))
            else "up_before_down"
            if first_high_time is not None
            and (first_low_below_time is None or pd.Timestamp(first_high_time) < first_low_below_time)
            else "same_second_or_no_cross"
        ),
        "gain_returned_below_base_after_24h_peak": gain_returned_below_base_after_peak,
        "close_24h": close_24h,
        "return_24h_pct": percent_change(close_24h, base_price),
        "market_model_alpha_per_minute": model["alpha_per_minute"],
        "market_model_beta": model["beta"],
        "market_model_r_squared": model["r_squared"],
        "market_model_observations": model["n"],
        "same_first_base_candle_optimistic_pct": percent_change(float(base_row["high"]), base_price),
        "same_first_base_candle_pessimistic_pct": percent_change(float(base_row["low"]), base_price),
    }

    # Plot helper frame: one-minute data from -60m to +120m.
    plot_start = event_time - pd.Timedelta(minutes=60)
    plot_end = next_full_second + pd.Timedelta(minutes=120) - pd.Timedelta(seconds=1)
    asset_plot = resample_1m(interval_slice(asset, plot_start, plot_end))
    btc_plot = resample_1m(interval_slice(control, plot_start, plot_end))
    plot_frame = pd.DataFrame(index=asset_plot.index)
    plot_frame["asset_close"] = asset_plot["close"]
    plot_frame["asset_volume"] = asset_plot["volume"]
    plot_frame["btc_close"] = btc_plot["close"].reindex(plot_frame.index).ffill()
    plot_frame["minutes_from_event"] = (plot_frame.index - event_time).total_seconds() / 60.0
    plot_frame["asset_normalized"] = plot_frame["asset_close"] / base_price * 100.0
    plot_frame["btc_normalized"] = plot_frame["btc_close"] / btc_base_price * 100.0
    plot_frame["market_adjusted_pct"] = (plot_frame["asset_normalized"] - 100.0) - (plot_frame["btc_normalized"] - 100.0)
    plot_frame["drawdown_from_running_peak_pct"] = (plot_frame["asset_close"] / plot_frame["asset_close"].cummax() - 1.0) * 100.0
    plot_frame["telegram_id"] = event.telegram_id

    return metrics, horizon_rows, threshold_rows, delay_rows, plot_frame.reset_index(names="timestamp")


def aggregate_statistics(horizons: pd.DataFrame, metrics: pd.DataFrame) -> pd.DataFrame:
    post = horizons.loc[horizons["period"] == "post"].copy()
    rows = []
    for horizon, group in post.groupby("offset_minutes", sort=True):
        rows.append(
            {
                "horizon_minutes": int(horizon),
                "mean_return_pct": group["asset_return_vs_main_base_pct"].mean(),
                "median_return_pct": group["asset_return_vs_main_base_pct"].median(),
                "positive_share": (group["asset_return_vs_main_base_pct"] > 0).mean(),
                "mean_market_adjusted_return_pct": group["market_adjusted_return_pct"].mean(),
                "median_market_adjusted_return_pct": group["market_adjusted_return_pct"].median(),
                "caar_market_adjusted_pct": group["market_adjusted_return_pct"].mean(),
                "mean_market_model_abnormal_log_pct": group["market_model_abnormal_log_pct"].mean(),
                "mean_mfe_pct": group["mfe_pct"].mean(),
                "mean_mae_pct": group["mae_pct"].mean(),
                "events": len(group),
                "small_sample_warning": "Only four events; descriptive statistic, not reliable inference.",
            }
        )
    summary = pd.DataFrame(rows)
    summary["overall_mean_mfe_24h_pct"] = metrics["mfe_24h_pct"].mean()
    summary["overall_mean_mae_24h_pct"] = metrics["mae_24h_pct"].mean()
    summary["mean_time_to_mfe_minutes"] = metrics["time_to_mfe_seconds"].mean() / 60.0
    summary["mean_max_1m_volume_multiple_vs_pre_mean"] = metrics["max_1m_volume_vs_pre60_mean"].mean()
    return summary


def plot_event(event: Event, frame: pd.DataFrame, metrics: pd.Series, output_path: Path) -> None:
    plt.style.use("seaborn-v0_8-whitegrid")
    fig, axes = plt.subplots(4, 1, figsize=(12, 13), sharex=True, constrained_layout=True)
    x = frame["minutes_from_event"]
    axes[0].plot(x, frame["asset_normalized"], label="TONUSDT", color="#1677ff", linewidth=1.8)
    axes[0].plot(x, frame["btc_normalized"], label="BTCUSDT", color="#f5a623", linewidth=1.3, alpha=0.9)
    axes[0].axhline(100, color="black", linewidth=0.8)
    axes[0].set_ylabel("Normalized price")
    axes[0].legend(loc="best")

    axes[1].plot(x, frame["market_adjusted_pct"], color="#7b2cbf", linewidth=1.5)
    axes[1].axhline(0, color="black", linewidth=0.8)
    axes[1].set_ylabel("TON − BTC, pp")

    axes[2].bar(x, frame["asset_volume"], width=0.8, color="#4caf50", alpha=0.8)
    axes[2].set_ylabel("TON volume / min")

    axes[3].fill_between(x, frame["drawdown_from_running_peak_pct"], 0, color="#d62728", alpha=0.35)
    axes[3].plot(x, frame["drawdown_from_running_peak_pct"], color="#d62728", linewidth=1.0)
    axes[3].set_ylabel("Drawdown, %")
    axes[3].set_xlabel("Minutes from Telegram timestamp")

    for axis in axes:
        axis.axvline(0, color="#333333", linestyle="--", linewidth=1.1)
        axis.set_xlim(-60, 120)
    fig.suptitle(
        f"MTONGA step {event.step} — post {event.telegram_id}\n"
        f"{event.timestamp_utc.isoformat()} | main base {metrics['main_base_next_full_second_open']:.6g}",
        fontsize=14,
    )
    fig.savefig(output_path, dpi=170)
    plt.close(fig)


def plot_aggregate(plot_frames: pd.DataFrame, output_path: Path) -> None:
    plt.style.use("seaborn-v0_8-whitegrid")
    fig, axes = plt.subplots(4, 1, figsize=(12, 14), sharex=True, constrained_layout=True)
    colors = ["#1677ff", "#f05a28", "#7b2cbf", "#00897b"]
    for color, event in zip(colors, EVENTS):
        frame = plot_frames.loc[plot_frames["telegram_id"] == event.telegram_id]
        x = frame["minutes_from_event"]
        label = f"Step {event.step} ({event.telegram_id})"
        axes[0].plot(x, frame["asset_normalized"], color=color, label=label, linewidth=1.4)
        axes[1].plot(x, frame["market_adjusted_pct"], color=color, label=label, linewidth=1.3)
        pre_volume = frame.loc[(x >= -60) & (x < 0), "asset_volume"].mean()
        volume_multiple = frame["asset_volume"] / pre_volume if pre_volume > 0 else np.nan
        axes[2].plot(x, volume_multiple, color=color, label=label, linewidth=1.1)
        axes[3].plot(x, frame["drawdown_from_running_peak_pct"], color=color, label=label, linewidth=1.2)

    axes[0].axhline(100, color="black", linewidth=0.8)
    axes[0].set_ylabel("Normalized TON")
    axes[0].legend(ncol=2, fontsize=9)
    axes[1].axhline(0, color="black", linewidth=0.8)
    axes[1].set_ylabel("TON − BTC, pp")
    axes[2].axhline(1, color="black", linewidth=0.8)
    axes[2].set_ylabel("Volume / pre mean")
    axes[3].set_ylabel("Drawdown, %")
    axes[3].set_xlabel("Minutes from Telegram timestamp")
    for axis in axes:
        axis.axvline(0, color="#333333", linestyle="--", linewidth=1.0)
        axis.set_xlim(-60, 120)
    fig.suptitle("Four MTONGA events — Binance Spot 1-second source, 1-minute visualization", fontsize=14)
    fig.savefig(output_path, dpi=170)
    plt.close(fig)


def fmt_pct(value: float) -> str:
    return "n/a" if not np.isfinite(value) else f"{value:+.3f}%"


def build_report(
    metrics: pd.DataFrame,
    horizons: pd.DataFrame,
    aggregate: pd.DataFrame,
    qa: pd.DataFrame,
    output_path: Path,
) -> None:
    post = horizons.loc[horizons["period"] == "post"].copy()
    return_pivot = post.pivot(index="telegram_id", columns="offset_minutes", values="asset_return_vs_main_base_pct")
    market_pivot = post.pivot(index="telegram_id", columns="offset_minutes", values="market_adjusted_return_pct")
    all_positive_all_horizons = bool((post["asset_return_vs_main_base_pct"] > 0).all())
    events_with_negative_mae = metrics.loc[metrics["mae_24h_pct"] < 0, "telegram_id"].astype(int).tolist()
    strongest_row = post.loc[post["asset_return_vs_main_base_pct"].idxmax()]
    weakest_row = post.loc[post["asset_return_vs_main_base_pct"].idxmin()]
    strongest_aggregate_row = aggregate.loc[aggregate["mean_return_pct"].idxmax()]
    best_mfe = metrics.loc[metrics["mfe_24h_pct"].idxmax()]
    worst_mae = metrics.loc[metrics["mae_24h_pct"].idxmin()]
    down_first_events = metrics.loc[metrics["first_observed_direction"] == "down_before_up", "telegram_id"].astype(int).tolist()
    qa_failures = int((qa["status"] == "FAIL").sum())

    lines = [
        "# Реакція TON на чотири повідомлення MTONGA",
        "",
        "> Історичне дослідження. Це не торгова рекомендація і не оцінка «безпечного плеча».",
        "",
        "## Дані та метод",
        "",
        "Використано офіційні денні архіви **Binance Spot** для `TONUSDT` і `BTCUSDT` з частотою **1 секунда**. "
        "Кожен день містить 86 400 свічок; мітка часу є початком свічки в UTC. Архіви перевірено за SHA-256, коли Binance надав файл CHECKSUM.",
        "",
        "Усі події та їхні +24-годинні вікна завершуються до офіційної зміни тикера 15 червня 2026 року. "
        "Тому в аналізі використано тільки `TONUSDT`; зшивання з `GRAMUSDT` не виконувалося і не було потрібне.",
        "",
        "Основна база — `open` наступної повної секундної свічки після Telegram timestamp. "
        "Окремо наведено грубу оцінку від `open` подієвої секунди та затримки 0, 1, 2 і 5 хвилин.",
        "",
        "Навіть секундні OHLCV не розкривають порядок `open → high → low → close` всередині секунди. "
        "`low` підтверджує досягнення рівня, але не точну траєкторію чи можливість виконання за цією ціною.",
        "",
        "## Контекст MTONGA та наступні повідомлення",
        "",
        "- [Пост 482](https://t.me/durov/482), 9 квітня: перший із семи кроків Make TON Great Again — sub-second оновлення TON. "
        "[TON Docs](https://docs.ton.org/subsecond) підтверджує близько 400 мс між блоками після активації проти приблизно 2,5 с до неї.",
        "- [Пост 499](https://t.me/durov/499), 23 квітня: анонс шестикратного зниження fees. Текст не містить буквального маркера «step 2», "
        "тому номер 2 — контекстуальне зіставлення за послідовністю. [TON Core](https://t.me/s/toncore) згодом опублікував план оновлення валідаторів і голосування; пропозиції були прийняті.",
        "- [Пост 501](https://t.me/durov/501), 4 травня: третій крок — Telegram як провідна сила та найбільший валідатор, новий ton.org і developer tooling. "
        "Подальші офіційні повідомлення підтвердили найбільшого валідатора; вийшли Acton і Tolk 1.4.",
        "- [Пост 521](https://t.me/durov/521), 1 червня: четвертий крок — пропозиція перейменувати нативну валюту Toncoin/TON на Gram/GRAM, "
        "не перейменовуючи блокчейн TON. Голосування 1–8 червня завершилося 81,22% «за»; зміна назви й тикера набула чинності 15 червня о 12:00 UTC. "
        "Це не on-chain swap: баланси, адреси та контракти не змінювалися.",
        "",
        "Станом на 7 серпня 2026 року четвертий пост був приблизно 66 днів тому — ближче до двох місяців, а не трьох. "
        "Розклад переходу залежав від біржі: наприклад, Bybit мав розрив між TON spot і GRAM spot, а OKX відкрив GRAM за іншим графіком.",
        "",
        "Пошук суміжного контексту виявив суттєвий загальноринковий фон: у квітні risk assets реагували на новини навколо Ірану та цін на нафту, "
        "а на початку червня Bitcoin перебував під тиском ETF-відтоків і ринкових ліквідацій. Точної вичерпної бази всіх новин «до секунди» немає; "
        "тому BTC-контроль зменшує, але не усуває проблему змішаних причин.",
        "",
        "## Підсумок подій",
        "",
        "| Пост | Реакція 1 хв | MFE 24h | MAE 24h | Дохідність 24h | TON−BTC 24h |",
        "|---:|---|---:|---:|---:|---:|",
    ]
    for _, row in metrics.sort_values("step").iterrows():
        post_id = int(row["telegram_id"])
        lines.append(
            f"| {post_id} | {row['initial_reaction_1m']} | {fmt_pct(row['mfe_24h_pct'])} | "
            f"{fmt_pct(row['mae_24h_pct'])} | {fmt_pct(row['return_24h_pct'])} | {fmt_pct(market_pivot.loc[post_id, 1440])} |"
        )

    pre = horizons.loc[horizons["period"] == "pre"].copy()
    pre_pivot = pre.pivot(index="telegram_id", columns="offset_minutes", values="pre_event_runup_to_last_pre_close_pct")
    lines.extend(
        [
            "",
            "## Рух до публікації",
            "",
            "Значення показують зміну від close у відповідній точці до останнього секундного close перед постом. "
            "Позитивний рух до події не доводить витік: це може бути очікування, інша новина або звичайний ринковий рух.",
            "",
            "| Пост | −60 хв | −30 хв | −15 хв | −5 хв | −1 хв |",
            "|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for post_id in pre_pivot.index:
        lines.append(
            f"| {int(post_id)} | {fmt_pct(pre_pivot.loc[post_id, -60])} | {fmt_pct(pre_pivot.loc[post_id, -30])} | "
            f"{fmt_pct(pre_pivot.loc[post_id, -15])} | {fmt_pct(pre_pivot.loc[post_id, -5])} | {fmt_pct(pre_pivot.loc[post_id, -1])} |"
        )
    lines.extend(
        [
            "",
            "Найпомітніший pre-run-up був перед постом 521: близько +2,88% за годину. Це робить просту інтерпретацію всього подальшого руху як реакції лише на пост особливо ненадійною.",
        ]
    )

    lines.extend(
        [
            "",
            "## Пряма відповідь",
            "",
            f"- **Чи всі чотири повідомлення супроводжувалися зростанням?** "
            f"{'Так на всіх виміряних горизонтах.' if all_positive_all_horizons else 'Ні. Знак залежав від події та горизонту; не всі результати були позитивними.'}",
            f"- **Чи ціна після повідомлень ішла нижче бази?** "
            f"{'Так: ' + ', '.join(map(str, events_with_negative_mae)) if events_with_negative_mae else 'Ні в межах доступних секундних low.'}",
            f"- **Чи після будь-якого поста спочатку спостерігалося падіння?** "
            f"{'Так: ' + ', '.join(map(str, down_first_events)) + '. Порівняно перші секундні high/low/close відносно консервативної бази.' if down_first_events else 'Не зафіксовано окремої секунди нижче бази раніше за першу секунду вище бази.'}",
            f"- **Найбільше зростання:** пост {int(best_mfe['telegram_id'])}, MFE за 24 години {fmt_pct(best_mfe['mfe_24h_pct'])}.",
            f"- **Найглибша просадка:** пост {int(worst_mae['telegram_id'])}, MAE за 24 години {fmt_pct(worst_mae['mae_24h_pct'])}.",
            f"- **Найсильніша close-реакція серед заданих горизонтів:** пост {int(strongest_row['telegram_id'])}, "
            f"+{int(strongest_row['offset_minutes'])} хв, {fmt_pct(strongest_row['asset_return_vs_main_base_pct'])}.",
            f"- **Найсильніший агрегований горизонт:** +{int(strongest_aggregate_row['horizon_minutes'])} хв, "
            f"середня дохідність чотирьох подій {fmt_pct(strongest_aggregate_row['mean_return_pct'])}.",
            f"- **Найгірша close-реакція серед заданих горизонтів:** пост {int(weakest_row['telegram_id'])}, "
            f"+{int(weakest_row['offset_minutes'])} хв, {fmt_pct(weakest_row['asset_return_vs_main_base_pct'])}.",
            "- **Чи можна відокремити ефект постів від BTC?** Частково описово: наведено `TON_return − BTC_return` і pre-event market model. "
            "Але BTC не контролює всі новини, ліквідність, потоки між біржами чи інші TON-специфічні події, тому причинність не встановлена.",
            f"- **Чи підтверджено твердження «після такого поста ціна не піде в мінус»?** "
            f"{'Ні: принаймні одна подія мала low нижче консервативної бази.' if events_with_negative_mae else 'Навіть якщо в цих чотирьох вікнах low не був нижче бази, чотири спостереження не доводять такого правила.'}",
            "",
            "## Агрегована статистика",
            "",
            "CAAR тут подано лише як середню market-adjusted дохідність чотирьох подій, без тесту значущості. "
            "За `n=4` статистичний тест створював би фальшиву точність.",
            "",
            "| Горизонт | Середня | Медіана | Частка > 0 | Середня TON−BTC | Середній MFE | Середній MAE |",
            "|---:|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for _, row in aggregate.iterrows():
        lines.append(
            f"| {int(row['horizon_minutes'])} хв | {fmt_pct(row['mean_return_pct'])} | {fmt_pct(row['median_return_pct'])} | "
            f"{row['positive_share']:.0%} | {fmt_pct(row['mean_market_adjusted_return_pct'])} | "
            f"{fmt_pct(row['mean_mfe_pct'])} | {fmt_pct(row['mean_mae_pct'])} |"
        )

    lines.extend(
        [
            "",
            "## Ризик та обмеження",
            "",
            "- Фактична ліквідація не моделювалася: вона залежить від mark price, maintenance margin, комісій, funding, типу маржі, біржі та виконання.",
            "- Таблиця порогів лише показує, чи секундний `low` перетинав абстрактні рівні −0,5%, −1%, −2%, −3%, −5% і −10%.",
            "- Нульовий обсяг у багатьох секундних TON-свічках означає відсутність угод у цю секунду; ціна переноситься з попередньої свічки. Аналіз обсягу тому також показує 1-хвилинну агрегацію.",
            "- Публікація Telegram і фактичне побачення поста користувачем не одночасні; тому наведено затримки 0/1/2/5 хвилин.",
            "- Події не перекриваються між собою в межах ±24 годин.",
            "- У квітні–червні 2026 року існували істотні макро- та крипторинкові новини; BTC-контроль поглинає лише частину загального руху.",
            "- Чотири події — надзвичайно мала, відібрана за змістом вибірка. Вона придатна для опису цих випадків, але не для доведення стабільної закономірності.",
            "",
            "## Якість даних",
            "",
            f"Автоматичні перевірки завершено; кількість FAIL: **{qa_failures}**. Деталі наведено у `data_quality_log.csv`.",
            "",
            "## Відтворення",
            "",
            "```powershell",
            "python ton_gram_event_study.py",
            "```",
            "",
            "Скрипт повторно використовує завантажені ZIP-файли, не змінює їх і записує результати в окрему папку.",
        ]
    )
    output_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_sources(path: Path) -> pd.DataFrame:
    frame = pd.DataFrame(SOURCES, columns=["source", "relevance", "url"])
    lines = ["# Джерела", ""]
    for _, row in frame.iterrows():
        lines.append(f"- [{row['source']}]({row['url']}) — {row['relevance']}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return frame


def main() -> int:
    args = parse_args()
    data_dir = args.data_dir.resolve()
    output_dir = args.output_dir.resolve()
    plots_dir = output_dir / "plots"
    output_dir.mkdir(parents=True, exist_ok=True)
    plots_dir.mkdir(parents=True, exist_ok=True)

    download_qa = fetch_archives(data_dir, allow_download=not args.no_download)
    market_data, data_qa = load_market_data(data_dir)
    qa = pd.concat([download_qa, data_qa], ignore_index=True, sort=False)
    if (qa["status"] == "FAIL").any():
        failures = qa.loc[qa["status"] == "FAIL", ["check", "symbol", "date", "details"]]
        raise ValueError("Data-quality checks failed:\n" + failures.to_string(index=False))

    event_table = event_timestamp_table()
    metrics_rows: list[dict] = []
    horizon_rows: list[dict] = []
    threshold_rows: list[dict] = []
    delay_rows: list[dict] = []
    plot_frames: list[pd.DataFrame] = []

    for event in EVENTS:
        metrics, horizons, thresholds, delays, plot_frame = analyze_event(
            event,
            market_data[ASSET_SYMBOL],
            market_data[CONTROL_SYMBOL],
        )
        metrics_rows.append(metrics)
        horizon_rows.extend(horizons)
        threshold_rows.extend(thresholds)
        delay_rows.extend(delays)
        plot_frames.append(plot_frame)

    metrics_frame = pd.DataFrame(metrics_rows)
    horizons_frame = pd.DataFrame(horizon_rows)
    thresholds_frame = pd.DataFrame(threshold_rows)
    delays_frame = pd.DataFrame(delay_rows)
    plot_frame_all = pd.concat(plot_frames, ignore_index=True)
    aggregate_frame = aggregate_statistics(horizons_frame, metrics_frame)

    outputs = {
        "verified_event_timestamps.csv": event_table,
        "event_metrics.csv": metrics_frame,
        "horizon_results.csv": horizons_frame,
        "threshold_crossings.csv": thresholds_frame,
        "delay_sensitivity.csv": delays_frame,
        "aggregate_statistics.csv": aggregate_frame,
        "data_quality_log.csv": qa,
    }
    for filename, frame in outputs.items():
        frame.to_csv(output_dir / filename, index=False, encoding="utf-8-sig")

    sources_frame = write_sources(output_dir / "sources.md")
    sources_frame.to_csv(output_dir / "sources.csv", index=False, encoding="utf-8-sig")

    for event in EVENTS:
        event_plot = plot_frame_all.loc[plot_frame_all["telegram_id"] == event.telegram_id]
        event_metrics = metrics_frame.loc[metrics_frame["telegram_id"] == event.telegram_id].iloc[0]
        plot_event(event, event_plot, event_metrics, plots_dir / f"event_{event.telegram_id}.png")
    plot_aggregate(plot_frame_all, plots_dir / "aggregate_comparison.png")

    build_report(metrics_frame, horizons_frame, aggregate_frame, qa, output_dir / "report.md")

    manifest = []
    for path in sorted(output_dir.rglob("*")):
        if path.is_file() and path.name != "output_manifest.csv":
            manifest.append(
                {
                    "relative_path": path.relative_to(output_dir).as_posix(),
                    "bytes": path.stat().st_size,
                    "sha256": sha256_file(path),
                }
            )
    pd.DataFrame(manifest).to_csv(output_dir / "output_manifest.csv", index=False, encoding="utf-8-sig")

    print(f"Analysis complete: {output_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
