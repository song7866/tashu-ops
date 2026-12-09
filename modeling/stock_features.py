#!/usr/bin/env python3
"""Create causal inventory features from the reviewed stock Ground Truth.

Labels are scheduled +30/+60 minute observations. Features use only the
current stock and exact historical slots; no gt_* column enters the model.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

try:
    from .common import enrich_context
except ImportError:
    from common import enrich_context


LAG_MINUTES = (30, 60, 90, 120)


def inventory_features(frame: pd.DataFrame) -> pd.DataFrame:
    """Engineer exact-time lags, including explicit availability counts."""
    df = frame.copy()
    required = {"station_id", "base_time", "stock_now"}
    if not required.issubset(df):
        raise ValueError("Missing inventory columns: " + repr(sorted(required - set(df))))
    if df.duplicated(["station_id", "base_time"]).any():
        raise ValueError("Duplicate station/time inventory keys")
    df = df.sort_values(["base_time", "station_id"]).reset_index(drop=True)
    df["stock_now"] = pd.to_numeric(df["stock_now"], errors="raise").astype("float32")
    if not np.isfinite(df["stock_now"]).all() or (df["stock_now"] < 0).any():
        raise ValueError("Current inventory must be finite and non-negative")
    lookup = df.set_index(["station_id", "base_time"])["stock_now"]
    for minutes in LAG_MINUTES:
        keys = pd.MultiIndex.from_arrays([
            df["station_id"], df["base_time"] - pd.Timedelta(minutes=minutes)
        ], names=["station_id", "base_time"])
        lag = lookup.reindex(keys).to_numpy(dtype="float32")
        df[f"stock_lag_{minutes}m"] = lag
        df[f"stock_lag_{minutes}m_available"] = np.isfinite(lag).astype("float32")
        df[f"stock_change_{minutes}m"] = df["stock_now"].to_numpy() - lag
    for minutes in (60, 120):
        cols = ["stock_now"] + [f"stock_lag_{m}m" for m in LAG_MINUTES if m <= minutes]
        window = df[cols]
        df[f"stock_past_{minutes}m_mean"] = window.mean(axis=1).astype("float32")
        df[f"stock_past_{minutes}m_min"] = window.min(axis=1).astype("float32")
        df[f"stock_past_{minutes}m_max"] = window.max(axis=1).astype("float32")
        df[f"stock_past_{minutes}m_std"] = window.std(axis=1, ddof=0).astype("float32")
        df[f"stock_past_{minutes}m_available_count"] = window.notna().sum(axis=1).astype("float32")
    df["stock_elapsed_hours"] = (
        (df["base_time"] - df["base_time"].min()).dt.total_seconds() / 3600
    ).astype("float32")
    return df


def first_seen_coordinates(project_root: Path, station_ids: set[str]):
    """Use each station's earliest raw observation, never a future stock value."""
    coords = {}
    files_read = []
    paths = sorted((project_root / "dataset/snapshots/snapshots_30min").rglob("*.json"))
    for path in paths:
        payload = json.loads(path.read_text(encoding="utf-8-sig"))
        files_read.append(str(path.relative_to(project_root)))
        for station in payload.get("stations", []):
            station_id = str(station.get("id", ""))
            if station_id not in station_ids or station_id in coords:
                continue
            try:
                lat, lng = float(station["x_pos"]), float(station["y_pos"])
            except (KeyError, TypeError, ValueError):
                continue
            if 33 <= lat <= 39.5 and 124 <= lng <= 132:
                coords[station_id] = (lat, lng)
        if len(coords) == len(station_ids):
            break
    return coords, files_read


def build(project_root: Path, output_path: Path):
    project_root, output_path = Path(project_root).resolve(), Path(output_path).resolve()
    source = project_root / "dataset/tashu_ground_truth/ground_truth/tashu_gt_all.csv"
    columns = ["station_id", "scheduled_at", "stock_now", "gt_stock_30m", "gt_stock_60m",
               "gt_scheduled_at_30m", "gt_scheduled_at_60m"]
    raw = pd.read_csv(source, usecols=columns, dtype={"station_id": "string"})
    if raw["station_id"].isna().any():
        raise ValueError("Missing station ID")
    raw["base_time"] = pd.to_datetime(raw.pop("scheduled_at"), utc=True).dt.tz_convert("Asia/Seoul").dt.tz_localize(None)
    if not (raw["base_time"].dt.minute.isin([0, 30]) & (raw["base_time"].dt.second == 0)).all():
        raise ValueError("Stock observations must lie on the 30-minute grid")
    report = {"source": str(source), "timezone": "Asia/Seoul", "source_rows": len(raw),
              "targets": ["y_stock30", "y_stock60"], "label_crosscheck": {}}
    lookup = raw.set_index(["station_id", "base_time"])["stock_now"]
    for horizon in (30, 60):
        label_col, time_col = f"gt_stock_{horizon}m", f"gt_scheduled_at_{horizon}m"
        labels = pd.to_numeric(raw.pop(label_col), errors="raise")
        future = raw["base_time"] + pd.Timedelta(minutes=horizon)
        target_times = pd.to_datetime(raw.pop(time_col), utc=True).dt.tz_convert("Asia/Seoul").dt.tz_localize(None)
        has_label = labels.notna()
        if (target_times[has_label] != future[has_label]).any():
            raise ValueError(f"{horizon}m label timestamp is not an exact future slot")
        keys = pd.MultiIndex.from_arrays([raw["station_id"], future], names=["station_id", "base_time"])
        observed = lookup.reindex(keys).to_numpy(dtype="float64")
        values = labels.to_numpy(dtype="float64")
        mismatch = int(np.sum(~np.isclose(values, observed, equal_nan=True)))
        if mismatch:
            raise ValueError(f"{horizon}m labels disagree with future observed stock: {mismatch}")
        if (labels.dropna() < 0).any():
            raise ValueError("Negative inventory label")
        raw[f"y_stock{horizon}"] = labels.astype("float32")
        report["label_crosscheck"][str(horizon)] = {"present": int(has_label.sum()), "missing": int((~has_label).sum()), "mismatches": mismatch}
    df = inventory_features(raw)
    coords, coord_sources = first_seen_coordinates(project_root, set(df["station_id"]))
    df["stock_latitude"] = df["station_id"].map(lambda s: coords.get(s, (np.nan, np.nan))[0]).astype("float32")
    df["stock_longitude"] = df["station_id"].map(lambda s: coords.get(s, (np.nan, np.nan))[1]).astype("float32")
    before = len(df)
    df = enrich_context(df, project_root, timecol="base_time")
    if len(df) != before or df.duplicated(["station_id", "base_time"]).any():
        raise ValueError("Context enrichment changed inventory keys or row count")
    feature_cols = [c for c in df.columns if c.startswith(("stock_", "ctx_"))]
    invalid = [c for c in feature_cols if not pd.api.types.is_numeric_dtype(df[c])]
    if invalid:
        raise ValueError("Non-numeric model features: " + repr(invalid))
    if any(c.startswith("gt_") for c in df.columns):
        raise ValueError("Future GT metadata reached the feature table")
    report.update({"rows": len(df), "station_count": df["station_id"].nunique(),
                   "base_time_min": df["base_time"].min().isoformat(),
                   "base_time_max": df["base_time"].max().isoformat(),
                   "feature_columns": feature_cols, "feature_count": len(feature_cols),
                   "missing_features": {c: int(df[c].isna().sum()) for c in feature_cols},
                   "coordinate_source_files": coord_sources,
                   "feature_policy": "Current and exact past stock only; coordinates from first observed station; context uses common causal availability policy. No station ID numeric encoding.",
                   "split_policy": "No random partition made here. Training runner must split unique base_time groups chronologically and purge target horizons."})
    output_path.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(output_path, index=False)
    (output_path.parent / "stock_feature_columns.json").write_text(json.dumps(feature_cols, ensure_ascii=False, indent=2) + "\n")
    (output_path.parent / "stock_feature_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({"output": str(output_path), "rows": len(df), "features": len(feature_cols), "station_count": report["station_count"]}, ensure_ascii=False), flush=True)
    return df, report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    build(args.project_root, args.output or args.project_root / "modeling/data/stock_features.parquet")


if __name__ == "__main__":
    main()
