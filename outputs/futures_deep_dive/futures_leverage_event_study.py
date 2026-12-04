from __future__ import annotations

import argparse
import hashlib
import json
import math
import time
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import requests


# ------------------------------ configuration ------------------------------

SCRIPT_DIR = Path(__file__).resolve().parent
DEFAULT_DATA_DIR = SCRIPT_DIR / "futures_raw"
DEFAULT_OUTPUT_DIR = SCRIPT_DIR / "futures_deep_dive_run"
BINANCE_ARCHIVE = "https://data.binance.vision/data"

SYMBOL = "TONUSDT"  # All four events predate the TON -> GRAM venue migration.
LEVERAGE = 20.0
MARGIN_USDT = 100.0
NOTIONAL_USDT = LEVERAGE * MARGIN_USDT

ENTRY_DELAYS_MS = [0, 50, 100, 200, 300, 500, 1_000, 2_000, 5_000]
HOLD_SECONDS = [1, 5, 10, 30, 60, 120, 300, 900, 3_600, 14_400, 43_200, 86_400]
MMR_SCENARIOS = [0.005, 0.01, 0.025]
TAKER_FEE_BPS_SCENARIOS = [2.0, 5.0, 10.0]
SLIPPAGE_BPS_SCENARIOS = [0.0, 2.0, 5.0, 10.0, 20.0]


@dataclass(frozen=True)
class Event:
    telegram_id: int
    step: int
    timestamp_utc: str

    @property
    def ts(self) -> pd.Timestamp:
        return pd.Timestamp(self.timestamp_utc)


EVENTS = [
    Event(482, 1, "2026-04-09T14:09:27Z"),
    Event(499, 2, "2026-04-23T17:12:59Z"),
    Event(501, 3, "2026-05-04T14:54:43Z"),
    Event(521, 4, "2026-06-01T15:40:13Z"),
]


DAILY_FUTURES_TYPES = {
    "trades": "trades/{symbol}/{symbol}-trades-{date}.zip",
    "bookDepth": "bookDepth/{symbol}/{symbol}-bookDepth-{date}.zip",
    "klines": "klines/{symbol}/1m/{symbol}-1m-{date}.zip",
    "markPriceKlines": "markPriceKlines/{symbol}/1m/{symbol}-1m-{date}.zip",
    "indexPriceKlines": "indexPriceKlines/{symbol}/1m/{symbol}-1m-{date}.zip",
    "premiumIndexKlines": "premiumIndexKlines/{symbol}/1m/{symbol}-1m-{date}.zip",
    "metrics": "metrics/{symbol}/{symbol}-metrics-{date}.zip",
}


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def download_file(url: str, target: Path, session: requests.Session) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists() and target.stat().st_size > 0:
        return
    temporary = target.with_suffix(target.suffix + ".part")
    with session.get(url, stream=True, timeout=90) as response:
        response.raise_for_status()
        with temporary.open("wb") as handle:
            for chunk in response.iter_content(chunk_size=1024 * 1024):
                if chunk:
                    handle.write(chunk)
    temporary.replace(target)


def download_and_verify(relative: str, data_dir: Path, session: requests.Session) -> tuple[Path, dict]:
    url = f"{BINANCE_ARCHIVE}/{relative}"
    target = data_dir / relative
    checksum_target = target.with_suffix(target.suffix + ".CHECKSUM")
    download_file(url, target, session)
    download_file(url + ".CHECKSUM", checksum_target, session)
    expected = checksum_target.read_text(encoding="utf-8").split()[0].lower()
    actual = sha256_file(target)
    if actual != expected:
        raise ValueError(f"SHA-256 mismatch for {target.name}: {actual} != {expected}")
    return target, {
        "check": "sha256",
        "status": "PASS",
        "file": str(target),
        "source_url": url,
        "expected": expected,
        "actual": actual,
        "bytes": target.stat().st_size,
    }


def archive_paths(data_dir: Path) -> tuple[dict, list[dict]]:
    session = requests.Session()
    session.headers.update({"User-Agent": "TON-futures-event-study/1.0"})
    paths: dict[str, list[Path]] = {key: [] for key in DAILY_FUTURES_TYPES}
    paths["spot_trades"] = []
    paths["fundingRate"] = []
    qa: list[dict] = []

    daily_dates = sorted(
        {
            event.ts.date().isoformat()
            for event in EVENTS
        }
        | {
            (event.ts + pd.Timedelta(days=1)).date().isoformat()
            for event in EVENTS
        }
    )

    for data_type, template in DAILY_FUTURES_TYPES.items():
        for date in daily_dates:
            leaf = template.format(symbol=SYMBOL, date=date)
            relative = f"futures/um/daily/{leaf}"
            path, record = download_and_verify(relative, data_dir, session)
            paths[data_type].append(path)
            qa.append(record | {"data_type": data_type})

    for date in daily_dates:
        relative = f"spot/daily/trades/{SYMBOL}/{SYMBOL}-trades-{date}.zip"
        path, record = download_and_verify(relative, data_dir, session)
        paths["spot_trades"].append(path)
        qa.append(record | {"data_type": "spot_trades"})

    for month in sorted({event.ts.strftime("%Y-%m") for event in EVENTS}):
        relative = f"futures/um/monthly/fundingRate/{SYMBOL}/{SYMBOL}-fundingRate-{month}.zip"
        path, record = download_and_verify(relative, data_dir, session)
        paths["fundingRate"].append(path)
        qa.append(record | {"data_type": "fundingRate"})
    return paths, qa


def read_zipped_csv(path: Path, *, header: int | None | str = "infer", names: list[str] | None = None) -> pd.DataFrame:
    with zipfile.ZipFile(path) as archive:
        members = [name for name in archive.namelist() if name.lower().endswith(".csv")]
        if len(members) != 1:
            raise ValueError(f"Expected one CSV in {path}, found {members}")
        with archive.open(members[0]) as handle:
            return pd.read_csv(handle, header=header, names=names)


def concat_archives(
    paths: Iterable[Path],
    *,
    header: int | None | str = "infer",
    names: list[str] | None = None,
) -> pd.DataFrame:
    frames = [read_zipped_csv(path, header=header, names=names) for path in paths]
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()


def parse_ms(series: pd.Series) -> pd.Series:
    return pd.to_datetime(pd.to_numeric(series), unit="ms", utc=True)


def prepare_data(paths: dict[str, list[Path]]) -> dict[str, pd.DataFrame]:
    data: dict[str, pd.DataFrame] = {}

    futures_trades = concat_archives(paths["trades"])
    futures_trades["time"] = parse_ms(futures_trades["time"])
    for column in ["price", "qty", "quote_qty"]:
        futures_trades[column] = pd.to_numeric(futures_trades[column])
    futures_trades["is_buyer_maker"] = futures_trades["is_buyer_maker"].astype(str).str.lower().eq("true")
    futures_trades = futures_trades.sort_values(["time", "id"]).drop_duplicates("id").reset_index(drop=True)
    data["futures_trades"] = futures_trades

    spot_trades = concat_archives(
        paths["spot_trades"],
        header=None,
        names=["id", "price", "qty", "quoteQty", "time", "isBuyerMaker", "isBestMatch"],
    )
    numeric_time = pd.to_numeric(spot_trades["time"])
    unit = "us" if numeric_time.median() > 10**14 else "ms"
    spot_trades["time"] = pd.to_datetime(numeric_time, unit=unit, utc=True)
    for column in ["price", "qty", "quoteQty"]:
        spot_trades[column] = pd.to_numeric(spot_trades[column])
    spot_trades["is_buyer_maker"] = spot_trades["isBuyerMaker"].astype(str).str.lower().eq("true")
    spot_trades = spot_trades.sort_values(["time", "id"]).drop_duplicates("id").reset_index(drop=True)
    data["spot_trades"] = spot_trades

    for key in ["klines", "markPriceKlines", "indexPriceKlines", "premiumIndexKlines"]:
        frame = concat_archives(paths[key])
        frame["open_time"] = parse_ms(frame["open_time"])
        frame["close_time"] = parse_ms(frame["close_time"])
        for column in ["open", "high", "low", "close"]:
            frame[column] = pd.to_numeric(frame[column])
        data[key] = frame.sort_values("open_time").drop_duplicates("open_time").reset_index(drop=True)

    book = concat_archives(paths["bookDepth"])
    book["timestamp"] = pd.to_datetime(book["timestamp"], utc=True)
    for column in ["percentage", "depth", "notional"]:
        book[column] = pd.to_numeric(book[column])
    data["bookDepth"] = book.sort_values(["timestamp", "percentage"]).reset_index(drop=True)

    metrics = concat_archives(paths["metrics"])
    metrics["create_time"] = pd.to_datetime(metrics["create_time"], utc=True)
    for column in metrics.columns:
        if column not in {"create_time", "symbol"}:
            metrics[column] = pd.to_numeric(metrics[column])
    data["metrics"] = metrics.sort_values("create_time").drop_duplicates("create_time").reset_index(drop=True)

    funding = concat_archives(paths["fundingRate"])
    funding["calc_time"] = parse_ms(funding["calc_time"])
    funding["funding_interval_hours"] = pd.to_numeric(funding["funding_interval_hours"])
    funding["last_funding_rate"] = pd.to_numeric(funding["last_funding_rate"])
    data["fundingRate"] = funding.sort_values("calc_time").drop_duplicates("calc_time").reset_index(drop=True)
    return data


def data_quality(data: dict[str, pd.DataFrame], download_qa: list[dict]) -> pd.DataFrame:
    rows = list(download_qa)
    for name, frame in data.items():
        time_col = {
            "futures_trades": "time",
            "spot_trades": "time",
            "klines": "open_time",
            "markPriceKlines": "open_time",
            "indexPriceKlines": "open_time",
            "premiumIndexKlines": "open_time",
            "bookDepth": "timestamp",
            "metrics": "create_time",
            "fundingRate": "calc_time",
        }[name]
        rows.append({
            "check": "table_structure",
            "status": "PASS" if len(frame) > 0 and frame[time_col].is_monotonic_increasing else "FAIL",
            "data_type": name,
            "file": "combined",
            "source_url": "",
            "expected": "non-empty, sorted UTC",
            "actual": f"rows={len(frame)}; start={frame[time_col].min()}; end={frame[time_col].max()}",
            "bytes": "",
        })
    return pd.DataFrame(rows)


def last_before(frame: pd.DataFrame, column: str, timestamp: pd.Timestamp) -> pd.Series | None:
    subset = frame[frame[column] < timestamp]
    return None if subset.empty else subset.iloc[-1]


def first_at_or_after(frame: pd.DataFrame, column: str, timestamp: pd.Timestamp) -> pd.Series | None:
    subset = frame[frame[column] >= timestamp]
    return None if subset.empty else subset.iloc[0]


def last_at_or_before(frame: pd.DataFrame, column: str, timestamp: pd.Timestamp) -> pd.Series | None:
    subset = frame[frame[column] <= timestamp]
    return None if subset.empty else subset.iloc[-1]


def trade_slice(frame: pd.DataFrame, event: Event, start_s: float, end_s: float) -> pd.DataFrame:
    start = event.ts + pd.Timedelta(seconds=start_s)
    end = event.ts + pd.Timedelta(seconds=end_s)
    return frame[(frame["time"] >= start) & (frame["time"] < end)]


def signed_taker_notional(frame: pd.DataFrame, quote_column: str) -> tuple[float, float, float]:
    if frame.empty:
        return 0.0, 0.0, math.nan
    buy = float(frame.loc[~frame["is_buyer_maker"], quote_column].sum())
    sell = float(frame.loc[frame["is_buyer_maker"], quote_column].sum())
    imbalance = (buy - sell) / (buy + sell) if buy + sell else math.nan
    return buy, sell, imbalance


def window_statistics(data: dict[str, pd.DataFrame]) -> pd.DataFrame:
    windows = [
        (-1.0, 0.0, "pre_1000ms"),
        (0.0, 0.1, "0_100ms"),
        (0.1, 0.2, "100_200ms"),
        (0.2, 0.3, "200_300ms"),
        (0.3, 0.5, "300_500ms"),
        (0.5, 1.0, "500_1000ms"),
        (1.0, 2.0, "1_2s"),
        (2.0, 5.0, "2_5s"),
        (5.0, 10.0, "5_10s"),
        (10.0, 30.0, "10_30s"),
        (30.0, 60.0, "30_60s"),
    ]
    rows: list[dict] = []
    for event in EVENTS:
        for market, frame, quote_column in [
            ("futures", data["futures_trades"], "quote_qty"),
            ("spot", data["spot_trades"], "quoteQty"),
        ]:
            event_frame = frame[
                (frame["time"] >= event.ts - pd.Timedelta(seconds=2))
                & (frame["time"] < event.ts + pd.Timedelta(seconds=61))
            ]
            for start_s, end_s, label in windows:
                sample = trade_slice(event_frame, event, start_s, end_s)
                buy, sell, imbalance = signed_taker_notional(sample, quote_column)
                rows.append({
                    "telegram_id": event.telegram_id,
                    "step": event.step,
                    "market": market,
                    "window": label,
                    "start_ms": int(start_s * 1000),
                    "end_ms": int(end_s * 1000),
                    "trade_count": len(sample),
                    "first_trade_delta_ms": ((sample.iloc[0]["time"] - event.ts).total_seconds() * 1000) if len(sample) else math.nan,
                    "first_price": sample.iloc[0]["price"] if len(sample) else math.nan,
                    "last_price": sample.iloc[-1]["price"] if len(sample) else math.nan,
                    "min_price": sample["price"].min() if len(sample) else math.nan,
                    "max_price": sample["price"].max() if len(sample) else math.nan,
                    "vwap": np.average(sample["price"], weights=sample["qty"]) if len(sample) and sample["qty"].sum() else math.nan,
                    "notional_usdt": sample[quote_column].sum() if len(sample) else 0.0,
                    "aggressive_buy_usdt": buy,
                    "aggressive_sell_usdt": sell,
                    "taker_imbalance": imbalance,
                })
    return pd.DataFrame(rows)


def first_price_crossings(data: dict[str, pd.DataFrame]) -> pd.DataFrame:
    futures = data["futures_trades"]
    rows: list[dict] = []
    for event in EVENTS:
        sample = futures[
            (futures["time"] >= event.ts - pd.Timedelta(seconds=2))
            & (futures["time"] <= event.ts + pd.Timedelta(seconds=60))
        ]
        pre = last_before(sample, "time", event.ts)
        if pre is None:
            continue
        post = sample[sample["time"] >= event.ts]
        above = post[post["price"] > pre["price"]]
        below = post[post["price"] < pre["price"]]
        above_row = above.iloc[0] if len(above) else None
        below_row = below.iloc[0] if len(below) else None
        above_ms = (above_row["time"] - event.ts).total_seconds() * 1000 if above_row is not None else math.nan
        below_ms = (below_row["time"] - event.ts).total_seconds() * 1000 if below_row is not None else math.nan
        if pd.notna(above_ms) and pd.notna(below_ms):
            direction = "up_before_down" if above_ms < below_ms else "down_before_up"
        elif pd.notna(above_ms):
            direction = "up_only_within_60s"
        elif pd.notna(below_ms):
            direction = "down_only_within_60s"
        else:
            direction = "no_cross_within_60s"
        rows.append({
            "telegram_id": event.telegram_id,
            "step": event.step,
            "pre_event_futures_price": pre["price"],
            "first_above_pre_event_ms": above_ms,
            "first_above_price": above_row["price"] if above_row is not None else math.nan,
            "first_below_pre_event_ms": below_ms,
            "first_below_price": below_row["price"] if below_row is not None else math.nan,
            "first_observed_cross_direction": direction,
            "timestamp_caveat": "Telegram publication time is second-resolved; sub-second ordering is nominal",
        })
    return pd.DataFrame(rows)


def minute_mark_bounds(mark: pd.DataFrame, start: pd.Timestamp, end: pd.Timestamp) -> dict:
    event_minute = start.floor("min")
    including = mark[(mark["open_time"] >= event_minute) & (mark["open_time"] <= end.floor("min"))]
    first_full_minute = start.ceil("min")
    full = mark[(mark["open_time"] >= first_full_minute) & (mark["open_time"] <= end.floor("min"))]
    return {
        "event_minute_open": including.iloc[0]["open"] if len(including) else math.nan,
        "event_minute_high": including.iloc[0]["high"] if len(including) else math.nan,
        "event_minute_low": including.iloc[0]["low"] if len(including) else math.nan,
        "event_minute_close": including.iloc[0]["close"] if len(including) else math.nan,
        "mark_min_including_event_minute": including["low"].min() if len(including) else math.nan,
        "mark_max_including_event_minute": including["high"].max() if len(including) else math.nan,
        "mark_min_full_minutes_only": full["low"].min() if len(full) else math.nan,
        "mark_max_full_minutes_only": full["high"].max() if len(full) else math.nan,
        "first_full_mark_minute": first_full_minute,
    }


def entry_and_horizon_analysis(data: dict[str, pd.DataFrame]) -> tuple[pd.DataFrame, pd.DataFrame]:
    futures = data["futures_trades"]
    spot = data["spot_trades"]
    mark = data["markPriceKlines"]
    entries: list[dict] = []
    horizons: list[dict] = []

    for event in EVENTS:
        event_futures = futures[
            (futures["time"] >= event.ts - pd.Timedelta(minutes=1))
            & (futures["time"] <= event.ts + pd.Timedelta(hours=24, minutes=1))
        ]
        event_spot = spot[
            (spot["time"] >= event.ts - pd.Timedelta(minutes=1))
            & (spot["time"] <= event.ts + pd.Timedelta(hours=24, minutes=1))
        ]
        pre_fut = last_before(event_futures, "time", event.ts)
        pre_spot = last_before(event_spot, "time", event.ts)
        for delay_ms in ENTRY_DELAYS_MS:
            target = event.ts + pd.Timedelta(milliseconds=delay_ms)
            fut_entry = first_at_or_after(event_futures, "time", target)
            spot_entry = first_at_or_after(event_spot, "time", target)
            if fut_entry is None:
                continue
            actual_delta_ms = (fut_entry["time"] - event.ts).total_seconds() * 1000
            spot_price = spot_entry["price"] if spot_entry is not None else math.nan
            basis = (fut_entry["price"] / spot_price - 1) * 100 if pd.notna(spot_price) else math.nan
            entries.append({
                "telegram_id": event.telegram_id,
                "step": event.step,
                "event_time_utc": event.ts,
                "requested_delay_ms": delay_ms,
                "target_time_utc": target,
                "futures_actual_trade_time_utc": fut_entry["time"],
                "futures_actual_delta_ms": actual_delta_ms,
                "futures_wait_after_target_ms": (fut_entry["time"] - target).total_seconds() * 1000,
                "futures_entry_trade_price_proxy": fut_entry["price"],
                "futures_entry_trade_qty": fut_entry["qty"],
                "futures_entry_trade_aggressor": "sell" if fut_entry["is_buyer_maker"] else "buy",
                "futures_last_pre_event_price": pre_fut["price"] if pre_fut is not None else math.nan,
                "futures_gap_vs_last_pre_event_pct": (fut_entry["price"] / pre_fut["price"] - 1) * 100 if pre_fut is not None else math.nan,
                "spot_actual_trade_time_utc": spot_entry["time"] if spot_entry is not None else pd.NaT,
                "spot_actual_delta_ms": (spot_entry["time"] - event.ts).total_seconds() * 1000 if spot_entry is not None else math.nan,
                "spot_trade_price_proxy": spot_price,
                "spot_last_pre_event_price": pre_spot["price"] if pre_spot is not None else math.nan,
                "futures_vs_spot_basis_pct": basis,
                "execution_caveat": "first observed trade is not the executable ask; Telegram timestamp has one-second resolution",
            })

            for hold_s in HOLD_SECONDS:
                exit_target = fut_entry["time"] + pd.Timedelta(seconds=hold_s)
                exit_trade = last_at_or_before(event_futures, "time", exit_target)
                if exit_trade is None or exit_trade["time"] < fut_entry["time"]:
                    continue
                path = event_futures[(event_futures["time"] >= fut_entry["time"]) & (event_futures["time"] <= exit_target)]
                spot_exit = last_at_or_before(event_spot, "time", exit_target)
                return_pct = (exit_trade["price"] / fut_entry["price"] - 1) * 100
                spot_return_pct = (
                    (spot_exit["price"] / spot_entry["price"] - 1) * 100
                    if spot_entry is not None and spot_exit is not None and spot_exit["time"] >= spot_entry["time"]
                    else math.nan
                )
                mfe_pct = (path["price"].max() / fut_entry["price"] - 1) * 100 if len(path) else math.nan
                mae_pct = (path["price"].min() / fut_entry["price"] - 1) * 100 if len(path) else math.nan
                mark_bounds = minute_mark_bounds(mark, fut_entry["time"], exit_target)
                funding_rows = data["fundingRate"][(data["fundingRate"]["calc_time"] > fut_entry["time"]) & (data["fundingRate"]["calc_time"] <= exit_target)]
                funding_rate_sum = float(funding_rows["last_funding_rate"].sum())
                horizons.append({
                    "telegram_id": event.telegram_id,
                    "step": event.step,
                    "requested_delay_ms": delay_ms,
                    "entry_time_utc": fut_entry["time"],
                    "entry_price_proxy": fut_entry["price"],
                    "hold_seconds": hold_s,
                    "exit_target_utc": exit_target,
                    "exit_trade_time_utc": exit_trade["time"],
                    "exit_price_proxy": exit_trade["price"],
                    "return_pct": return_pct,
                    "spot_exit_trade_time_utc": spot_exit["time"] if spot_exit is not None else pd.NaT,
                    "spot_exit_price_proxy": spot_exit["price"] if spot_exit is not None else math.nan,
                    "spot_return_pct": spot_return_pct,
                    "futures_minus_spot_return_pct": return_pct - spot_return_pct if pd.notna(spot_return_pct) else math.nan,
                    "futures_vs_spot_basis_at_exit_pct": (exit_trade["price"] / spot_exit["price"] - 1) * 100 if spot_exit is not None else math.nan,
                    "mfe_last_trade_pct": mfe_pct,
                    "mae_last_trade_pct": mae_pct,
                    "gross_pnl_usdt_at_20x_100_margin": NOTIONAL_USDT * return_pct / 100,
                    "funding_events": len(funding_rows),
                    "funding_rate_sum": funding_rate_sum,
                    "long_funding_pnl_usdt_on_2000_notional": -NOTIONAL_USDT * funding_rate_sum,
                    **mark_bounds,
                    "mark_drawdown_including_event_minute_pct": (mark_bounds["mark_min_including_event_minute"] / fut_entry["price"] - 1) * 100,
                    "mark_drawdown_full_minutes_only_pct": (mark_bounds["mark_min_full_minutes_only"] / fut_entry["price"] - 1) * 100 if pd.notna(mark_bounds["mark_min_full_minutes_only"]) else math.nan,
                })
    return pd.DataFrame(entries), pd.DataFrame(horizons)


def liquidation_scenarios(horizons: pd.DataFrame) -> pd.DataFrame:
    base = horizons[(horizons["requested_delay_ms"] == 300) & (horizons["hold_seconds"].isin([60, 300, 3_600, 86_400]))]
    rows: list[dict] = []
    for _, record in base.iterrows():
        for mmr in MMR_SCENARIOS:
            liq_price = record["entry_price_proxy"] * (1 - 1 / LEVERAGE) / (1 - mmr)
            liq_drawdown = (liq_price / record["entry_price_proxy"] - 1) * 100
            rows.append({
                "telegram_id": record["telegram_id"],
                "step": record["step"],
                "entry_delay_ms": 300,
                "hold_seconds": record["hold_seconds"],
                "leverage": LEVERAGE,
                "margin_usdt": MARGIN_USDT,
                "notional_usdt": NOTIONAL_USDT,
                "mmr_assumption": mmr,
                "simplified_liquidation_price": liq_price,
                "simplified_liquidation_drawdown_pct": liq_drawdown,
                "mark_low_including_event_minute": record["mark_min_including_event_minute"],
                "mark_low_full_minutes_only": record["mark_min_full_minutes_only"],
                "possible_cross_including_event_minute": bool(record["mark_min_including_event_minute"] <= liq_price),
                "confirmed_cross_in_full_post_event_minutes": bool(pd.notna(record["mark_min_full_minutes_only"]) and record["mark_min_full_minutes_only"] <= liq_price),
                "caveat": "scenario only; historical risk bracket, wallet balance, fees and exact sub-minute mark path are unavailable",
            })
    return pd.DataFrame(rows)


def cost_scenarios(horizons: pd.DataFrame) -> pd.DataFrame:
    base = horizons[(horizons["requested_delay_ms"] == 300) & (horizons["hold_seconds"].isin([60, 300, 3_600]))]
    rows: list[dict] = []
    for _, record in base.iterrows():
        for fee_bps in TAKER_FEE_BPS_SCENARIOS:
            for slip_bps in SLIPPAGE_BPS_SCENARIOS:
                entry_fill = record["entry_price_proxy"] * (1 + slip_bps / 10_000)
                exit_fill = record["exit_price_proxy"] * (1 - slip_bps / 10_000)
                quantity = NOTIONAL_USDT / entry_fill
                gross = quantity * (exit_fill - entry_fill)
                entry_fee = NOTIONAL_USDT * fee_bps / 10_000
                exit_notional = quantity * exit_fill
                exit_fee = exit_notional * fee_bps / 10_000
                funding = record["long_funding_pnl_usdt_on_2000_notional"]
                net = gross - entry_fee - exit_fee + funding
                rows.append({
                    "telegram_id": record["telegram_id"],
                    "step": record["step"],
                    "entry_delay_ms": 300,
                    "hold_seconds": record["hold_seconds"],
                    "fee_each_side_bps": fee_bps,
                    "slippage_each_side_bps": slip_bps,
                    "entry_fill_assumption": entry_fill,
                    "exit_fill_assumption": exit_fill,
                    "gross_pnl_usdt": gross,
                    "entry_fee_usdt": entry_fee,
                    "exit_fee_usdt": exit_fee,
                    "funding_pnl_usdt": funding,
                    "net_pnl_usdt": net,
                    "net_return_on_100_margin_pct": net / MARGIN_USDT * 100,
                })
    return pd.DataFrame(rows)


def breakeven_slippage(horizons: pd.DataFrame) -> pd.DataFrame:
    base = horizons[
        (horizons["requested_delay_ms"] == 300)
        & (horizons["hold_seconds"].isin([60, 300, 3_600]))
    ]
    rows: list[dict] = []
    for _, record in base.iterrows():
        raw_ratio = record["exit_price_proxy"] / record["entry_price_proxy"]
        for fee_bps in TAKER_FEE_BPS_SCENARIOS:
            fee = fee_bps / 10_000
            required_fill_ratio = (1 + fee) / (1 - fee)
            b = required_fill_ratio / raw_ratio
            symmetric_slippage = (1 - b) / (1 + b)
            rows.append({
                "telegram_id": record["telegram_id"],
                "step": record["step"],
                "entry_delay_ms": 300,
                "hold_seconds": record["hold_seconds"],
                "raw_return_pct": record["return_pct"],
                "fee_each_side_bps": fee_bps,
                "break_even_symmetric_slippage_each_side_bps": symmetric_slippage * 10_000,
                "interpretation": "negative means fees alone exceed the observed gross return",
            })
    return pd.DataFrame(rows)


def liquidity_and_positioning(data: dict[str, pd.DataFrame]) -> tuple[pd.DataFrame, pd.DataFrame]:
    liquidity_rows: list[dict] = []
    positioning_rows: list[dict] = []
    book = data["bookDepth"]
    metrics = data["metrics"]
    for event in EVENTS:
        timestamps = book["timestamp"].drop_duplicates()
        before_times = timestamps[timestamps <= event.ts]
        after_times = timestamps[timestamps > event.ts]
        for label, selected in [
            ("before", before_times.iloc[-1] if len(before_times) else pd.NaT),
            ("after", after_times.iloc[0] if len(after_times) else pd.NaT),
        ]:
            if pd.isna(selected):
                continue
            snapshot = book[book["timestamp"] == selected]
            bid = snapshot[np.isclose(snapshot["percentage"], -0.2)]
            ask = snapshot[np.isclose(snapshot["percentage"], 0.2)]
            bid_notional = float(bid.iloc[0]["notional"]) if len(bid) else math.nan
            ask_notional = float(ask.iloc[0]["notional"]) if len(ask) else math.nan
            liquidity_rows.append({
                "telegram_id": event.telegram_id,
                "step": event.step,
                "snapshot_side": label,
                "snapshot_time_utc": selected,
                "delta_seconds_from_event": (selected - event.ts).total_seconds(),
                "bid_notional_within_minus_0_2pct": bid_notional,
                "ask_notional_within_plus_0_2pct": ask_notional,
                "2000_notional_as_pct_of_ask_bucket": NOTIONAL_USDT / ask_notional * 100 if ask_notional else math.nan,
                "caveat": "coarse percentage-depth snapshot, not top-of-book and not a millisecond snapshot",
            })

        pre = last_at_or_before(metrics, "create_time", event.ts)
        for horizon_min in [5, 15, 60]:
            target = event.ts + pd.Timedelta(minutes=horizon_min)
            post = first_at_or_after(metrics, "create_time", target)
            if pre is None or post is None:
                continue
            positioning_rows.append({
                "telegram_id": event.telegram_id,
                "step": event.step,
                "horizon_minutes": horizon_min,
                "pre_metric_time": pre["create_time"],
                "post_metric_time": post["create_time"],
                "pre_open_interest_value": pre["sum_open_interest_value"],
                "post_open_interest_value": post["sum_open_interest_value"],
                "open_interest_value_change_pct": (post["sum_open_interest_value"] / pre["sum_open_interest_value"] - 1) * 100,
                "pre_open_interest_contracts": pre["sum_open_interest"],
                "post_open_interest_contracts": post["sum_open_interest"],
                "open_interest_contracts_change_pct": (post["sum_open_interest"] / pre["sum_open_interest"] - 1) * 100,
                "pre_global_long_short_accounts_ratio": pre["count_long_short_ratio"],
                "post_global_long_short_accounts_ratio": post["count_long_short_ratio"],
                "pre_top_trader_positions_ratio": pre["sum_toptrader_long_short_ratio"],
                "post_top_trader_positions_ratio": post["sum_toptrader_long_short_ratio"],
                "post_taker_long_short_volume_ratio": post["sum_taker_long_short_vol_ratio"],
            })
    return pd.DataFrame(liquidity_rows), pd.DataFrame(positioning_rows)


def summary_table(entries: pd.DataFrame, horizons: pd.DataFrame, windows: pd.DataFrame) -> pd.DataFrame:
    rows: list[dict] = []
    for event in EVENTS:
        entry = entries[(entries["telegram_id"] == event.telegram_id) & (entries["requested_delay_ms"] == 300)].iloc[0]
        h = horizons[(horizons["telegram_id"] == event.telegram_id) & (horizons["requested_delay_ms"] == 300)]
        fut_300 = windows[(windows["telegram_id"] == event.telegram_id) & (windows["market"] == "futures") & (windows["window"].isin(["0_100ms", "100_200ms", "200_300ms"]))]
        spot_300 = windows[(windows["telegram_id"] == event.telegram_id) & (windows["market"] == "spot") & (windows["window"].isin(["0_100ms", "100_200ms", "200_300ms"]))]
        get_h = lambda seconds, column: h.loc[h["hold_seconds"] == seconds, column].iloc[0]
        rows.append({
            "telegram_id": event.telegram_id,
            "step": event.step,
            "event_time_utc": event.ts,
            "futures_trades_first_300ms": int(fut_300["trade_count"].sum()),
            "futures_notional_first_300ms": fut_300["notional_usdt"].sum(),
            "spot_trades_first_300ms": int(spot_300["trade_count"].sum()),
            "spot_notional_first_300ms": spot_300["notional_usdt"].sum(),
            "requested_entry_delay_ms": 300,
            "first_futures_trade_at_or_after_300ms_delta_ms": entry["futures_actual_delta_ms"],
            "first_futures_trade_price_proxy": entry["futures_entry_trade_price_proxy"],
            "futures_gap_vs_last_pre_event_pct": entry["futures_gap_vs_last_pre_event_pct"],
            "futures_vs_spot_basis_pct_at_proxy": entry["futures_vs_spot_basis_pct"],
            "return_1m_pct": get_h(60, "return_pct"),
            "spot_return_1m_pct": get_h(60, "spot_return_pct"),
            "futures_minus_spot_return_1m_pct": get_h(60, "futures_minus_spot_return_pct"),
            "mae_1m_last_trade_pct": get_h(60, "mae_last_trade_pct"),
            "return_5m_pct": get_h(300, "return_pct"),
            "spot_return_5m_pct": get_h(300, "spot_return_pct"),
            "futures_minus_spot_return_5m_pct": get_h(300, "futures_minus_spot_return_pct"),
            "mae_5m_last_trade_pct": get_h(300, "mae_last_trade_pct"),
            "return_60m_pct": get_h(3_600, "return_pct"),
            "spot_return_60m_pct": get_h(3_600, "spot_return_pct"),
            "futures_minus_spot_return_60m_pct": get_h(3_600, "futures_minus_spot_return_pct"),
            "mae_60m_last_trade_pct": get_h(3_600, "mae_last_trade_pct"),
            "return_24h_pct": get_h(86_400, "return_pct"),
            "spot_return_24h_pct": get_h(86_400, "spot_return_pct"),
            "futures_minus_spot_return_24h_pct": get_h(86_400, "futures_minus_spot_return_pct"),
            "mfe_24h_last_trade_pct": get_h(86_400, "mfe_last_trade_pct"),
            "mae_24h_last_trade_pct": get_h(86_400, "mae_last_trade_pct"),
            "mark_drawdown_24h_including_event_minute_pct": get_h(86_400, "mark_drawdown_including_event_minute_pct"),
            "mark_drawdown_24h_full_minutes_only_pct": get_h(86_400, "mark_drawdown_full_minutes_only_pct"),
            "funding_rate_sum_24h": get_h(86_400, "funding_rate_sum"),
            "funding_pnl_usdt_24h_on_2000_notional": get_h(86_400, "long_funding_pnl_usdt_on_2000_notional"),
        })
    return pd.DataFrame(rows)


def plot_events(data: dict[str, pd.DataFrame], entries: pd.DataFrame, output_dir: Path) -> None:
    plot_dir = output_dir / "plots"
    plot_dir.mkdir(parents=True, exist_ok=True)
    futures = data["futures_trades"]
    spot = data["spot_trades"]
    mark = data["markPriceKlines"]
    for event in EVENTS:
        fut = futures[(futures["time"] >= event.ts - pd.Timedelta(seconds=5)) & (futures["time"] <= event.ts + pd.Timedelta(seconds=60))].copy()
        spt = spot[(spot["time"] >= event.ts - pd.Timedelta(seconds=5)) & (spot["time"] <= event.ts + pd.Timedelta(seconds=60))].copy()
        fut["seconds"] = (fut["time"] - event.ts).dt.total_seconds()
        spt["seconds"] = (spt["time"] - event.ts).dt.total_seconds()
        fig, ax = plt.subplots(figsize=(11, 5.5))
        ax.step(fut["seconds"], fut["price"], where="post", label="Binance USD-M perpetual trades", color="#1f77b4", linewidth=1.4)
        ax.step(spt["seconds"], spt["price"], where="post", label="Binance spot trades", color="#ff7f0e", linewidth=1.1, alpha=0.85)
        ax.axvspan(0, 0.3, color="#2ca02c", alpha=0.18, label="nominal 0–300 ms")
        ax.axvline(0, color="black", linewidth=1, linestyle="--")
        ax.set_title(f"Post {event.telegram_id}: observed trades around Telegram timestamp")
        ax.set_xlabel("Seconds from Telegram timestamp (timestamp itself has 1-second resolution)")
        ax.set_ylabel("USDT price")
        ax.grid(alpha=0.2)
        ax.legend(loc="best")
        fig.tight_layout()
        fig.savefig(plot_dir / f"post_{event.telegram_id}_first_60s.png", dpi=180)
        plt.close(fig)

        entry = entries[(entries["telegram_id"] == event.telegram_id) & (entries["requested_delay_ms"] == 300)].iloc[0]
        start = event.ts.floor("min")
        end = event.ts + pd.Timedelta(hours=24)
        event_mark = mark[(mark["open_time"] >= start) & (mark["open_time"] <= end)].copy()
        event_mark["hours"] = (event_mark["open_time"] - event.ts).dt.total_seconds() / 3600
        fig, ax = plt.subplots(figsize=(11, 5.5))
        ax.plot(event_mark["hours"], event_mark["close"] / entry["futures_entry_trade_price_proxy"] * 100, label="Mark close, entry proxy = 100", color="#9467bd")
        ax.fill_between(event_mark["hours"], event_mark["low"] / entry["futures_entry_trade_price_proxy"] * 100, event_mark["high"] / entry["futures_entry_trade_price_proxy"] * 100, color="#9467bd", alpha=0.14, label="Mark 1m high-low")
        for mmr, color in zip(MMR_SCENARIOS, ["#7f7f7f", "#d62728", "#8c1d18"]):
            liq = (1 - 1 / LEVERAGE) / (1 - mmr) * 100
            ax.axhline(liq, color=color, linestyle="--", linewidth=1, label=f"20x simplified liq, MMR {mmr:.1%}")
        ax.axhline(100, color="black", linewidth=0.8)
        ax.set_title(f"Post {event.telegram_id}: 24h mark-price path and abstract 20x thresholds")
        ax.set_xlabel("Hours from Telegram timestamp")
        ax.set_ylabel("Index (entry trade proxy = 100)")
        ax.grid(alpha=0.2)
        ax.legend(loc="best", fontsize=8)
        fig.tight_layout()
        fig.savefig(plot_dir / f"post_{event.telegram_id}_mark_liquidation.png", dpi=180)
        plt.close(fig)


def write_report(
    output_dir: Path,
    summary: pd.DataFrame,
    entries: pd.DataFrame,
    costs: pd.DataFrame,
    breakeven: pd.DataFrame,
    liquidation: pd.DataFrame,
    qa: pd.DataFrame,
) -> None:
    report_columns = [
        "telegram_id",
        "futures_trades_first_300ms",
        "first_futures_trade_at_or_after_300ms_delta_ms",
        "futures_gap_vs_last_pre_event_pct",
        "futures_vs_spot_basis_pct_at_proxy",
        "return_1m_pct",
        "spot_return_1m_pct",
        "return_5m_pct",
        "return_60m_pct",
        "return_24h_pct",
        "spot_return_24h_pct",
        "mae_24h_last_trade_pct",
        "mark_drawdown_24h_full_minutes_only_pct",
    ]
    headers = report_columns
    markdown_rows = ["| " + " | ".join(headers) + " |", "| " + " | ".join(["---"] * len(headers)) + " |"]
    for _, record in summary[report_columns].iterrows():
        values = []
        for value in record:
            if pd.isna(value):
                values.append("")
            elif isinstance(value, (float, np.floating)):
                values.append(f"{value:.6f}")
            else:
                values.append(str(value))
        markdown_rows.append("| " + " | ".join(values) + " |")
    lines = [
        "# TONUSDT futures/leverage deep dive — four MTONGA posts",
        "",
        "## Scope and non-negotiable limitations",
        "",
        "This is a historical stress test, not a recommendation to use leverage. The execution market is Binance USD-M TONUSDT perpetual because the four events predate the TON→GRAM migration. Individual futures and spot trades are official Binance archive data. Telegram publication timestamps are recorded only to the second, so a nominal 0–300 ms alignment cannot establish true end-to-end latency. Archived top-of-book quotes are not available for these dates; the first observed trade is therefore only a price proxy, not a guaranteed executable ask.",
        "",
        "## 300 ms and horizon summary",
        "",
        "\n".join(markdown_rows),
        "",
        "## Interpretation",
        "",
        "- `futures_trades_first_300ms` answers only whether Binance recorded trades in the nominal first 300 ms after the second-level Telegram timestamp.",
        "- `first_futures_trade_at_or_after_300ms_delta_ms` is the first printed futures trade after the requested threshold. It is not necessarily the ask available to a market buy.",
        "- Mark price is available only as 1-minute OHLC. The event-minute low may have occurred before the post; therefore liquidation tables show both an optimistic/confirmed full-minute view and a conservative event-minute-inclusive view.",
        "- A simplified isolated-long liquidation threshold is shown across assumed MMRs of 0.5%, 1.0% and 2.5%. Historical account risk tiers, wallet equity and exact fees are unavailable, so these are ranges rather than exact liquidation prices.",
        "",
        "## Cost sensitivity for the nominal 300 ms entry",
        "",
        "The CSV `cost_scenarios.csv` applies fee rates of 2/5/10 bps per side and symmetric slippage of 0/2/5/10/20 bps per side to a $2,000 notional position backed by $100 of margin. Funding is added only when a holding window crosses a funding timestamp.",
        "The CSV `breakeven_slippage.csv` solves for the maximum symmetric entry/exit slippage that would reduce net P&L to zero after the selected fee assumption.",
        "",
        "## Quality status",
        "",
        f"Checks: {(qa['status'] == 'PASS').sum()} PASS, {(qa['status'] != 'PASS').sum()} non-PASS.",
        "",
        "## Primary sources",
        "",
        "- https://github.com/binance/binance-public-data/blob/master/README.md",
        "- https://data.binance.vision/",
        "- https://developers.binance.com/en/docs/products/derivatives-trading-usds-futures/Introduction",
        "- https://academy.binance.com/en/articles/what-are-perpetual-futures-contracts",
        "- https://www.bybit.com/en/help-center/article/Mark-Price-Calculation-Perpetual-Expiry-Contracts",
        "",
        "## Reproducibility",
        "",
        "Run `python futures_leverage_event_study.py`. The script downloads checksum-protected official archives, leaves originals unchanged and writes outputs to a separate directory.",
    ]
    (output_dir / "futures_report.md").write_text("\n".join(lines), encoding="utf-8")


def write_sources(output_dir: Path) -> None:
    rows = [
        ("Binance public archive schema and checksums", "https://github.com/binance/binance-public-data/blob/master/README.md"),
        ("Binance public archive", "https://data.binance.vision/"),
        ("Binance USD-M Futures developer docs", "https://developers.binance.com/en/docs/products/derivatives-trading-usds-futures/Introduction"),
        ("Binance perpetual futures, mark price, funding and liquidation concepts", "https://academy.binance.com/en/articles/what-are-perpetual-futures-contracts"),
        ("Binance fee calculation and maker/taker distinction", "https://academy.binance.com/en/articles/how-to-calculate-transaction-fees-on-binance"),
        ("Bybit primary explanation of mark price", "https://www.bybit.com/en/help-center/article/Mark-Price-Calculation-Perpetual-Expiry-Contracts"),
        ("Bybit execution, slippage and liquidation FAQ", "https://www.bybit.com/en/help-center/article/FAQ-Order-Execution-and-Liquidation"),
        ("Telegram MTProto update delivery", "https://core.telegram.org/api/updates"),
    ]
    pd.DataFrame(rows, columns=["item", "url"]).to_csv(output_dir / "futures_sources.csv", index=False)


def main() -> None:
    parser = argparse.ArgumentParser(description="Deep futures/leverage event study for four MTONGA posts")
    parser.add_argument("--data-dir", type=Path, default=DEFAULT_DATA_DIR)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    args = parser.parse_args()
    args.output_dir.mkdir(parents=True, exist_ok=True)

    start = time.time()
    paths, download_qa = archive_paths(args.data_dir)
    data = prepare_data(paths)
    qa = data_quality(data, download_qa)
    windows = window_statistics(data)
    crossings = first_price_crossings(data)
    entries, horizons = entry_and_horizon_analysis(data)
    liquidation = liquidation_scenarios(horizons)
    costs = cost_scenarios(horizons)
    breakeven = breakeven_slippage(horizons)
    liquidity, positioning = liquidity_and_positioning(data)
    summary = summary_table(entries, horizons, windows)
    summary = summary.merge(
        crossings[[
            "telegram_id",
            "pre_event_futures_price",
            "first_above_pre_event_ms",
            "first_below_pre_event_ms",
            "first_observed_cross_direction",
        ]],
        on="telegram_id",
        how="left",
    )

    outputs = {
        "futures_summary.csv": summary,
        "millisecond_trade_windows.csv": windows,
        "first_price_crossings.csv": crossings,
        "entry_latency_scenarios.csv": entries,
        "futures_horizon_results.csv": horizons,
        "liquidation_scenarios.csv": liquidation,
        "cost_slippage_scenarios.csv": costs,
        "breakeven_slippage.csv": breakeven,
        "liquidity_snapshots.csv": liquidity,
        "positioning_open_interest.csv": positioning,
        "futures_data_quality.csv": qa,
    }
    for filename, frame in outputs.items():
        frame.to_csv(args.output_dir / filename, index=False)
    plot_events(data, entries, args.output_dir)
    write_report(args.output_dir, summary, entries, costs, breakeven, liquidation, qa)
    write_sources(args.output_dir)
    manifest = []
    for path in sorted(args.output_dir.rglob("*")):
        if path.is_file():
            manifest.append({"file": str(path.relative_to(args.output_dir)), "bytes": path.stat().st_size, "sha256": sha256_file(path)})
    pd.DataFrame(manifest).to_csv(args.output_dir / "futures_output_manifest.csv", index=False)
    print(json.dumps({
        "status": "complete",
        "elapsed_seconds": round(time.time() - start, 2),
        "output_dir": str(args.output_dir),
        "qa_failures": int((qa["status"] != "PASS").sum()),
        "summary": summary.to_dict(orient="records"),
    }, default=str, indent=2))


if __name__ == "__main__":
    main()
