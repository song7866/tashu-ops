#!/usr/bin/env python3
"""Build coverage-aware station/day/time empirical inventory requirements.

The source stores 30-minute aggregate counts, so rentals precede returns within
each bin for a conservative requirement. These are completed observed trips;
empty-station lost demand and station operating status are not observed.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

BIN = 1800
HORIZONS = (30, 60, 90)
ROOT = Path(__file__).resolve().parents[1]


def timestamp(value):
    return int(pd.Timestamp(value).value // 1_000_000_000)


def read_source(root, start, end):
    path = root / "dataset/trip_ground_truth/trip_ground_truth.sqlite"
    lower, upper = timestamp(start) // BIN, timestamp(end) // BIN
    with closing(sqlite3.connect(f"file:{path.resolve()}?mode=ro", uri=True)) as db:
        stations = pd.read_sql_query("SELECT * FROM stations ORDER BY station_id", db)
        origins = pd.read_sql_query("SELECT * FROM origins WHERE bin_idx>=? AND bin_idx<? ORDER BY bin_idx", db, params=(lower, upper))
        if not np.array_equal(origins.bin_idx, np.arange(lower, upper)):
            raise ValueError("Missing origin rows in requested source period")
        count = upper - lower
        rent = np.zeros((len(stations), count + 2), dtype=np.int16)
        ret = np.zeros_like(rent)
        last = np.full(len(stations), -1, dtype=np.int64)
        ids = {str(s): i for i, s in enumerate(stations.station_id)}
        cursor = db.execute("SELECT station_id,bin_idx,rentals,returns FROM counts WHERE bin_idx>=? AND bin_idx<?", (lower, upper))
        loaded = 0
        while rows := cursor.fetchmany(100_000):
            sid = np.fromiter((ids[r[0]] for r in rows), dtype=np.int32)
            pos = np.fromiter((r[1] - lower for r in rows), dtype=np.int32)
            rentals = np.fromiter((r[2] for r in rows), dtype=np.int32)
            returns = np.fromiter((r[3] for r in rows), dtype=np.int32)
            if max(int(rentals.max()), int(returns.max())) > np.iinfo(np.int16).max:
                raise ValueError("Counts exceed int16 storage")
            rent[sid, pos] = rentals
            ret[sid, pos] = returns
            np.maximum.at(last, sid, (pos + lower) * BIN)
            loaded += len(rows)
        coverage = json.loads(db.execute("SELECT value FROM metadata WHERE key='coverage_policy'").fetchone()[0])
    valid = np.zeros((3, count), dtype=bool)
    valid[0] = (origins.valid_rentals_30m & origins.valid_returns_30m).to_numpy(bool)
    valid[1] = (origins.valid_rentals_60m & origins.valid_returns_60m).to_numpy(bool)
    valid[1, -1:] = False
    valid[2, :-2] = valid[0, :-2] & valid[0, 1:-1] & valid[0, 2:]
    times = np.arange(lower, upper, dtype=np.int64) * BIN
    dates = pd.to_datetime(times, unit="s")
    slots = np.asarray(dates.day_of_week * 48 + dates.hour * 2 + dates.minute // 30, dtype=np.int16)
    return {"stations": stations, "rent": rent, "ret": ret, "last": last,
            "valid": valid, "times": times, "slots": slots,
            "source_path": path, "coverage": coverage, "sparse_rows_loaded": loaded}


def requirements(rent, ret, positions, width):
    """Required starting stock when rentals precede returns inside each bin."""
    net = np.zeros((rent.shape[0], len(positions)), dtype=np.int32)
    peak = np.zeros_like(net)
    total_rent = np.zeros_like(net)
    total_ret = np.zeros_like(net)
    for step in range(width):
        r, b = rent[:, positions + step], ret[:, positions + step]
        peak = np.maximum(peak, net + r)
        net += r.astype(np.int32) - b
        total_rent += r
        total_ret += b
    return peak, total_rent, total_ret


def build_arrays(source, cutoff, days=365):
    times, slots = source["times"], source["slots"]
    end = timestamp(cutoff)
    start = end - days * 86400
    positions = np.flatnonzero((times >= start) & (times < end))
    groups = [positions[slots[positions] == slot] for slot in range(336)]
    max_samples = max(map(len, groups))
    nstations = len(source["stations"])
    shape = (3, nstations, 336)
    samples = np.full(shape + (max_samples,), -1, dtype=np.int16)
    counts = np.zeros(shape, dtype=np.uint16)
    mean_rent = np.full(shape, np.nan, dtype=np.float32)
    mean_ret = np.full(shape, np.nan, dtype=np.float32)
    first_seen = source["stations"].first_seen_seconds.to_numpy(np.int64)
    for slot, pos in enumerate(groups):
        for hi, horizon in enumerate(HORIZONS):
            valid = source["valid"][hi, pos] & (times[pos] + horizon * 60 <= end)
            keep = valid[None, :] & (first_seen[:, None] < times[pos][None, :])
            peak, rents, returns = requirements(source["rent"], source["ret"], pos, horizon // 30)
            if peak.max(initial=0) > np.iinfo(np.int16).max:
                raise ValueError("Requirement exceeds int16 storage")
            samples[hi, :, slot, :len(pos)] = np.where(keep, peak, -1)
            n = keep.sum(axis=1)
            counts[hi, :, slot] = n
            np.divide(np.sum(rents * keep, axis=1), n, out=mean_rent[hi, :, slot], where=n > 0)
            np.divide(np.sum(returns * keep, axis=1), n, out=mean_ret[hi, :, slot], where=n > 0)
    # Inference uses an empirical distribution, not the historical order.
    # Sorting preserves it exactly and substantially improves compression.
    samples.sort(axis=-1)
    return {"station_ids": source["stations"].station_id.to_numpy(dtype="U6"),
            "draw_samples": samples, "counts": counts, "mean_rentals": mean_rent,
            "mean_returns": mean_ret,
            "last_event_seconds": source["last"].copy()}


def quantile_table(arrays, q=0.8, minimum=12):
    target = np.full(arrays["counts"].shape, np.nan, dtype=np.float32)
    exact = arrays["counts"] >= minimum
    for hi in range(3):
        for slot in range(336):
            raw = arrays["draw_samples"][hi, :, slot]
            n = arrays["counts"][hi, :, slot].astype(int)
            ordered = np.sort(raw, axis=-1)
            index = raw.shape[-1] - n + np.ceil((n - 1) * q).astype(int)
            safe_index = np.clip(index, 0, raw.shape[-1] - 1)
            vals = ordered[np.arange(len(n)), safe_index]
            target[hi, :, slot] = np.where(exact[hi, :, slot], vals, np.nan)
    return target


def evaluate(source, arrays, start, end, q=0.8):
    target = quantile_table(arrays, q)
    times, slots = source["times"], source["slots"]
    first = source["stations"].first_seen_seconds.to_numpy(np.int64)
    output = {}
    for hi, horizon in enumerate(HORIZONS):
        totals = {"rows": 0, "covered": 0, "fixed6_covered": 0, "target_sum": 0.0,
                  "shortfall_sum": 0.0, "fixed6_shortfall_sum": 0.0,
                  "surplus_sum": 0.0, "fixed6_surplus_sum": 0.0,
                  "equal_budget_covered": 0, "equal_budget_shortfall_sum": 0.0,
                  "equal_budget_surplus_sum": 0.0, "equal_budget_target_sum": 0}
        for slot in range(336):
            pos = np.flatnonzero((times >= timestamp(start)) &
                                 (times + horizon * 60 <= timestamp(end)) &
                                 (slots == slot) & source["valid"][hi])
            if not len(pos):
                continue
            need, _, _ = requirements(source["rent"], source["ret"], pos, horizon // 30)
            predicted = np.broadcast_to(target[hi, :, slot, None], need.shape)
            keep = np.isfinite(predicted) & (first[:, None] < times[pos][None, :])
            observed, predicted = need[keep], predicted[keep]
            n = len(observed)
            totals["rows"] += n
            totals["covered"] += int(np.sum(observed <= predicted))
            totals["fixed6_covered"] += int(np.sum(observed <= 6))
            totals["target_sum"] += float(predicted.sum())
            totals["shortfall_sum"] += float(np.maximum(observed - predicted, 0).sum())
            totals["fixed6_shortfall_sum"] += float(np.maximum(observed - 6, 0).sum())
            totals["surplus_sum"] += float(np.maximum(predicted - observed, 0).sum())
            totals["fixed6_surplus_sum"] += float(np.maximum(6 - observed, 0).sum())
            # Diagnostic only: proportional target allocation with fixed6's
            # total stock, exact integer largest-remainder rounding. This is
            # not an optimal fleet plan and does not impose station capacities.
            for col in range(len(pos)):
                mask = keep[:, col]
                weights = target[hi, mask, slot].astype(float)
                obs = need[mask, col]
                budget = len(obs) * 6
                if not len(obs):
                    continue
                if weights.sum() <= 0:
                    allocation = np.full(len(obs), 6, dtype=int)
                else:
                    scaled = weights / weights.sum() * budget
                    allocation = np.floor(scaled).astype(int)
                    leftover = budget - int(allocation.sum())
                    if leftover:
                        order = np.argsort(-(scaled - allocation), kind="stable")
                        allocation[order[:leftover]] += 1
                assert int(allocation.sum()) == budget
                totals["equal_budget_covered"] += int(np.sum(obs <= allocation))
                totals["equal_budget_shortfall_sum"] += float(np.maximum(obs - allocation, 0).sum())
                totals["equal_budget_surplus_sum"] += float(np.maximum(allocation - obs, 0).sum())
                totals["equal_budget_target_sum"] += int(allocation.sum())
        n = totals["rows"]
        output[str(horizon)] = {
            "rows": n,
            "dynamic": {"empirical_requirement_covered_fraction": totals["covered"] / n,
                        "mean_target_stock": totals["target_sum"] / n,
                        "mean_requirement_shortfall": totals["shortfall_sum"] / n,
                        "mean_requirement_surplus": totals["surplus_sum"] / n},
            "fixed6": {"empirical_requirement_covered_fraction": totals["fixed6_covered"] / n,
                       "mean_target_stock": 6.0,
                       "mean_requirement_shortfall": totals["fixed6_shortfall_sum"] / n,
                       "mean_requirement_surplus": totals["fixed6_surplus_sum"] / n},
            "equal_budget_proportional_diagnostic": {
                "empirical_requirement_covered_fraction": totals["equal_budget_covered"] / n,
                "mean_target_stock": totals["equal_budget_target_sum"] / n,
                "mean_requirement_shortfall": totals["equal_budget_shortfall_sum"] / n,
                "mean_requirement_surplus": totals["equal_budget_surplus_sum"] / n},
        }
    return output


def build(root, cutoff="2026-04-01", days=365, q=0.8):
    root = Path(root).resolve()
    cutoff_dt = datetime.fromisoformat(cutoff)
    validation_start = cutoff_dt.replace(day=1) - timedelta(days=1)
    validation_start = validation_start.replace(day=1)
    train_start = validation_start - timedelta(days=days)
    source = read_source(root, train_start.isoformat(), cutoff_dt.isoformat())
    print(json.dumps({"stage": "source_loaded", "stations": len(source["stations"]),
                      "sparse_rows": source["sparse_rows_loaded"]}), flush=True)
    training = build_arrays(source, validation_start.isoformat(), days)
    metrics = evaluate(source, training, validation_start.isoformat(), cutoff_dt.isoformat(), q)
    del training
    arrays = build_arrays(source, cutoff_dt.isoformat(), days)
    out = root / "modeling/demand_profiles"
    out.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(out / "profiles.npz", **arrays)
    digest = hashlib.sha256()
    with source["source_path"].open("rb") as stream:
        while chunk := stream.read(1 << 20):
            digest.update(chunk)
    metadata = {
        "profile_version": "weekday-observed-draw-v1", "timezone": "Asia/Seoul",
        "source": "dataset/trip_ground_truth/trip_ground_truth.sqlite",
        "source_sha256": digest.hexdigest(), "source_end_exclusive": cutoff_dt.isoformat() + "+09:00",
        "profile_start_inclusive": (cutoff_dt - timedelta(days=days)).isoformat() + "+09:00",
        "profile_horizons_minutes": list(HORIZONS), "minimum_samples": 12,
        "default_service_quantile": q, "station_count": len(arrays["station_ids"]),
        "profile_axes": ["horizon", "station", "weekday*48+half_hour", "sorted_requirement_sample"],
        "array_samples": int(np.sum(arrays["counts"])),
        "exact_profiles_ready": int(np.sum(arrays["counts"] >= 12)),
        "exact_profile_ready_fraction": float(np.mean(arrays["counts"] >= 12)),
        "covered_origin_fraction_by_horizon": {str(h): float(np.mean(source["valid"][i])) for i,h in enumerate(HORIZONS)},
        "requirements": "max cumulative rentals minus earlier returns; all rentals precede returns inside each 30-minute bin",
        "alignment": "Non-boundary queries use a containing 60/90-minute window for requested 30/60 minutes. Elapsed current-bin events are conservatively included.",
        "fallback": "Same station and time, pooled Mon-Fri or Sat-Sun only if exact weekday has fewer than 12 covered dates; no spatial or fixed-stock fallback.",
        "coverage": "Both rental and return intervals must be covered; station first_seen strictly before origin; windows must end by build cutoff.",
        "limitations": ["Completed observed trips only: unfulfilled demand at empty stations is absent.",
                        "Station operating/closure status is unknown after first appearance.",
                        "No within-bin event order: requirement is deliberately conservative.",
                        "Profile may be stale and seasonal/event/weather shifts are not modeled.",
                        "Weekday bins include public holidays; no holiday-specific profile is claimed.",
                        "80th percentile is an operating choice, not a calibrated service guarantee."],
    }
    (out / "metadata.json").write_text(json.dumps(metadata, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    report = {"evaluation": "Chronological last-month holdout, profiles fitted using strictly earlier bins; exact-weekday profiles with >=12 samples only.",
              "train_end_exclusive": validation_start.isoformat(),
              "test_start_inclusive": validation_start.isoformat(), "test_end_exclusive": cutoff_dt.isoformat(),
              "service_quantile": q, "horizons": metrics,
              "interpretation": "Inventory requirement coverage and stock burden on observed-trip traces, not measured service or causal rebalancing benefit.",
              "equal_budget_diagnostic": "At each valid origin, allocate fixed6's total inventory in proportion to fitted q80 targets with integer largest remainder; all-zero weights use uniform6. No station capacity, routes, truck limits or optimality claim.",
              "artifact_bytes": (out / "profiles.npz").stat().st_size}
    (out / "validation.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False), flush=True)
    return metadata, report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, default=ROOT)
    parser.add_argument("--cutoff", default="2026-04-01")
    parser.add_argument("--days", type=int, default=365)
    args = parser.parse_args()
    build(args.project_root, args.cutoff, args.days)
