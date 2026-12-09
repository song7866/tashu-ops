#!/usr/bin/env python3
"""Export observed future stock labels from an append-only live archive.

The source database is read-only. A row describes an actual receipt near a
half-hour anchor, not an invented observation at the anchor. Future labels are
the first actual receipt at/after +30/+60 minutes, within the stated tolerance.
No rental/return counts are inferred from net stock changes.
"""
from __future__ import annotations

import argparse
from contextlib import closing, contextmanager
import csv
from datetime import datetime, timedelta, timezone
from functools import lru_cache
import gzip
import io
import json
import math
import os
from pathlib import Path
import sqlite3
import tempfile


ROOT = Path(__file__).resolve().parents[1]
KST = timezone(timedelta(hours=9))
BIN_SECONDS = 1800
DEFAULT_TOLERANCE = 120
FIELDS = [
    "station_id", "anchor_time", "base_time", "base_epoch", "base_delay_seconds",
    "stock_now", "y_stock30", "y_stock60", "label_time30", "label_time60",
    "label_delay_seconds30", "label_delay_seconds60", "valid_stock30", "valid_stock60",
    "temperature", "rain_mm", "wind_ms", "humidity", "weather_observed_at",
    "weather_received_at", "weather_age_minutes",
]


def iso(epoch):
    return datetime.fromtimestamp(epoch, KST).isoformat()


def parse_boundary(value):
    """CLI dates mean a Korean calendar day; datetimes must carry timezone."""
    if value is None:
        return None
    parsed = datetime.fromisoformat(value)
    if len(value) == 10:
        parsed = parsed.replace(tzinfo=KST)
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("Datetime boundaries must carry a timezone")
    return parsed.timestamp()


def stock_values(payload):
    values = json.loads(payload)
    if not isinstance(values, dict):
        raise ValueError("Archive stock payload must be an object")
    for station_id, stock in values.items():
        if not isinstance(station_id, str) or not station_id:
            raise ValueError("Archive station IDs must be nonempty strings")
        if isinstance(stock, bool) or not isinstance(stock, int) or stock < 0:
            raise ValueError("Archive stock values must be nonnegative integers")
    return values


@contextmanager
def atomic_csv_gzip(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix="." + path.name + ".", suffix=".tmp", dir=path.parent)
    temporary = Path(name)
    try:
        with os.fdopen(fd, "wb") as raw:
            with gzip.GzipFile(fileobj=raw, mode="wb", filename="", mtime=0) as compressed:
                with io.TextIOWrapper(compressed, encoding="utf-8", newline="") as text:
                    writer = csv.DictWriter(text, fieldnames=FIELDS, lineterminator="\n")
                    writer.writeheader()
                    yield writer
            raw.flush()
            os.fsync(raw.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def atomic_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix="." + path.name + ".", suffix=".tmp", dir=path.parent)
    temporary = Path(name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(value, stream, ensure_ascii=False, indent=2, allow_nan=False)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def finite_weather(value):
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) else None


def weather_at(db, epoch, has_weather):
    if not has_weather:
        return {}
    row = db.execute("""SELECT payload FROM weather_samples
        WHERE observed_epoch BETWEEN ? AND ? AND received_epoch<=?
          AND model_available_epoch<=?
        ORDER BY observed_epoch DESC,received_epoch DESC,record_key DESC LIMIT 1""",
        (epoch - 10800, epoch - 3600, epoch, epoch)).fetchone()
    if row is None:
        return {}
    weather = json.loads(row[0])
    if not isinstance(weather, dict):
        return {}
    observed = weather.get("observedAt")
    try:
        observed_dt = datetime.fromisoformat(observed)
        age = (epoch - observed_dt.timestamp()) / 60 if observed_dt.tzinfo is not None else None
    except (TypeError, ValueError):
        age = None
    return {
        "temperature": finite_weather(weather.get("temperature")),
        "rain_mm": finite_weather(weather.get("rainMm")),
        "wind_ms": finite_weather(weather.get("windMs")),
        "humidity": finite_weather(weather.get("humidity")),
        "weather_observed_at": observed,
        "weather_received_at": weather.get("receivedAt"),
        "weather_age_minutes": age,
    }


def build_live_ground_truth(source=None, output=None, start=None, end=None,
                            tolerance_seconds=DEFAULT_TOLERANCE):
    source = Path(source or ROOT / "runtime/stock_history.sqlite").resolve()
    output = Path(output or ROOT / "dataset/live_ground_truth").resolve()
    if not source.is_file():
        raise FileNotFoundError("Live archive database does not exist")
    if not isinstance(tolerance_seconds, int) or isinstance(tolerance_seconds, bool) or not 0 <= tolerance_seconds < BIN_SECONDS:
        raise ValueError("Tolerance must be an integer between 0 and 1799 seconds")
    lower = parse_boundary(start)
    upper = parse_boundary(end)
    if lower is not None and upper is not None and upper <= lower:
        raise ValueError("End boundary must be later than start")
    summary = {
        "schema_version": "live-stock-gt-v1", "created_at": datetime.now(timezone.utc).isoformat(),
        "source_name": source.name, "time_basis": "server_received_epoch_seconds", "timezone": "Asia/Seoul",
        "tolerance_seconds": tolerance_seconds, "start_inclusive": start, "end_exclusive": end,
        "rows": 0, "origins": 0, "valid_stock30_rows": 0, "valid_stock60_rows": 0,
        "rows_with_weather": 0, "partitions": [],
        "label_definition": "Future API-observed parking_count, not rentals, returns, or unmet demand.",
        "anchor_policy": "First actual receipt at/after each half-hour anchor within tolerance; base_time remains its actual stored receipt second.",
        "future_policy": "First actual receipt at/after base_time+horizon within tolerance; absent or immature labels remain NULL (CSV blank).",
        "weather_policy": "Only archived weather received by base_time, observed 1-3 hours earlier, and model-available by base_time.",
        "limitations": ["Receipt timestamps are not upstream observation timestamps.",
                        "Labels are approximate horizons with actual delay columns; missing observations are never zero-filled.",
                        "Only stations present at the base receipt generate rows.",
                        "No automatic model training or deployment is performed.",
                        "Existing partitions outside the requested range are left untouched; this manifest describes this export only."],
    }
    with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True, timeout=15)) as db:
        # A stable read snapshot excludes observations appended mid-export.
        db.execute("BEGIN")
        first, last, count = db.execute("SELECT min(epoch),max(epoch),count(*) FROM samples").fetchone()
        summary.update(source_receipt_count=count, source_watermark_epoch=last,
                       first_source_receipt=iso(first) if first is not None else None,
                       last_source_receipt=iso(last) if last is not None else None)
        if first is not None:
            tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            has_weather = "weather_samples" in tables
            first_anchor = max(first - tolerance_seconds, lower) if lower is not None else first - tolerance_seconds
            last_anchor = min(last + 1, upper) if upper is not None else last + 1
            current_day = datetime.fromtimestamp(first_anchor, KST).replace(hour=0, minute=0, second=0, microsecond=0)

            @lru_cache(maxsize=128)
            def stocks(epoch):
                row = db.execute("SELECT payload FROM samples WHERE epoch=?", (epoch,)).fetchone()
                if row is None:
                    raise ValueError("Snapshot receipt disappeared inside read transaction")
                return stock_values(row[0])

            while current_day.timestamp() < last_anchor:
                day_start = max(current_day.timestamp(), first_anchor)
                day_end = min((current_day + timedelta(days=1)).timestamp(), last_anchor)
                # Anchor filtering is separate from receipt filtering so a late
                # receipt at day boundary cannot leak into an earlier anchor.
                origins = db.execute("""SELECT CAST(epoch / 1800 AS INTEGER)*1800 AS anchor, min(epoch)
                    FROM samples WHERE epoch>=? AND epoch<? AND epoch<=? AND (epoch % 1800) <= ?
                    AND CAST(epoch / 1800 AS INTEGER)*1800 >= ?
                    AND CAST(epoch / 1800 AS INTEGER)*1800 < ?
                    GROUP BY anchor ORDER BY anchor""", (math.floor(day_start / BIN_SECONDS) * BIN_SECONDS,
                                                          day_end + tolerance_seconds, last,
                                                          tolerance_seconds, day_start, day_end)).fetchall()
                if origins:
                    relative = Path(str(current_day.year)) / (current_day.date().isoformat() + ".csv.gz")
                    partition = {"path": relative.as_posix(), "rows": 0, "origins": len(origins),
                                 "valid_stock30_rows": 0, "valid_stock60_rows": 0}
                    with atomic_csv_gzip(output / relative) as writer:
                        for anchor, base_epoch in origins:
                            base = stocks(base_epoch)
                            future = {}
                            for horizon in (30, 60):
                                target = base_epoch + horizon * 60
                                found = db.execute("SELECT epoch FROM samples WHERE epoch>=? AND epoch<=? AND epoch<=? ORDER BY epoch LIMIT 1",
                                                   (target, target + tolerance_seconds, last)).fetchone()
                                future[horizon] = (found[0], stocks(found[0])) if found else (None, {})
                            weather = weather_at(db, base_epoch, has_weather)
                            for station_id, stock in sorted(base.items()):
                                row = {"station_id": station_id, "anchor_time": iso(anchor),
                                       "base_time": iso(base_epoch), "base_epoch": base_epoch,
                                       "base_delay_seconds": base_epoch - anchor, "stock_now": stock, **weather}
                                for horizon in (30, 60):
                                    label_epoch, values = future[horizon]
                                    valid = station_id in values
                                    row["valid_stock" + str(horizon)] = int(valid)
                                    row["y_stock" + str(horizon)] = values.get(station_id) if valid else None
                                    row["label_time" + str(horizon)] = iso(label_epoch) if valid else None
                                    row["label_delay_seconds" + str(horizon)] = label_epoch - (base_epoch + horizon * 60) if valid else None
                                    partition["valid_stock" + str(horizon) + "_rows"] += int(valid)
                                writer.writerow(row)
                                partition["rows"] += 1
                                summary["rows_with_weather"] += int(bool(weather))
                    summary["partitions"].append(partition)
                    for name in ("rows", "origins", "valid_stock30_rows", "valid_stock60_rows"):
                        summary[name] += partition[name]
                current_day += timedelta(days=1)
    atomic_json(output / "manifest.json", summary)
    return summary


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=ROOT / "runtime/stock_history.sqlite")
    parser.add_argument("--output", type=Path, default=ROOT / "dataset/live_ground_truth")
    parser.add_argument("--start", help="Inclusive Korean calendar date or timezone-aware datetime anchor")
    parser.add_argument("--end", help="Exclusive Korean calendar date or timezone-aware datetime anchor")
    parser.add_argument("--tolerance-seconds", type=int, default=DEFAULT_TOLERANCE)
    args = parser.parse_args(argv)
    summary = build_live_ground_truth(args.source, args.output, args.start, args.end, args.tolerance_seconds)
    print(json.dumps({key: summary[key] for key in ("rows", "origins", "valid_stock30_rows", "valid_stock60_rows", "rows_with_weather", "source_watermark_epoch")}, ensure_ascii=False))


if __name__ == "__main__":
    main()
