#!/usr/bin/env python3
"""Fit six Tashu forecasting targets with chronological holdouts.

Training tables are prepared separately. Model selection uses validation RMSE
only; test and temporal-shift labels never choose models or hyperparameters.
Saved baseline artifacts are plain dictionaries, not custom estimator classes.
"""
from __future__ import annotations

import argparse
import json
import platform
import time
from pathlib import Path

import joblib
import lightgbm as lgb
import numpy as np
import pandas as pd
import sklearn
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.metrics import mean_absolute_error, mean_squared_error, precision_recall_fscore_support, r2_score
from threadpoolctl import threadpool_limits


TARGETS = {
    "y_stock30": ("stock", 30), "y_stock60": ("stock", 60),
    "y_rentals30": ("trip", 30), "y_rentals60": ("trip", 60),
    "y_returns30": ("trip", 30), "y_returns60": ("trip", 60),
}
SEED = 2026


def log(event, **values):
    print(json.dumps({"event": event, **values}, ensure_ascii=False, allow_nan=False), flush=True)


def assign_stock_partition(frame):
    """Keep a common 60-minute purge for both stock horizons."""
    df = frame.copy()
    t = pd.to_datetime(df["base_time"])
    if t.dt.tz is not None:
        raise ValueError("base_time must be timezone-naive Korean local time")
    cut1 = pd.Timestamp("2026-11-05 00:00:00")
    cut2 = pd.Timestamp("2026-11-05 12:00:00")
    df["partition"] = "purged"
    df.loc[t + pd.Timedelta(hours=1) <= cut1, "partition"] = "train"
    df.loc[(t >= cut1) & (t + pd.Timedelta(hours=1) <= cut2), "partition"] = "valid"
    df.loc[t >= cut2, "partition"] = "test"
    return df


def finite_number(value):
    return None if not np.isfinite(value) else float(value)


def metrics(y_true, y_pred, stations, group):
    y, p = np.asarray(y_true, dtype=float), np.asarray(y_pred, dtype=float)
    if not len(y) or not np.isfinite(y).all() or not np.isfinite(p).all():
        raise ValueError("Metrics require nonempty finite targets and predictions")
    error = np.abs(y - p)
    station_error = pd.DataFrame({"station": np.asarray(stations), "error": error}).groupby("station", observed=True)["error"].mean()
    result = {
        "rows": int(len(y)), "mae": float(mean_absolute_error(y, p)),
        "rmse": float(np.sqrt(mean_squared_error(y, p))),
        "r2": finite_number(r2_score(y, p)) if len(y) > 1 else None,
        "positive_target_mae": float(error[y > 0].mean()) if np.any(y > 0) else None,
        "station_macro_mae": float(station_error.mean()),
        "actual_mean": float(y.mean()), "predicted_mean": float(p.mean()),
        "predicted_to_actual_sum_ratio": float(p.sum() / y.sum()) if y.sum() > 0 else None,
        "zero_target_fraction": float(np.mean(y == 0)),
    }
    if group == "stock":
        precision, recall, f1, _ = precision_recall_fscore_support(y <= 3, p <= 3, average="binary", zero_division=0)
        result.update(shortage_threshold=3, shortage_precision=float(precision),
                      shortage_recall=float(recall), shortage_f1=float(f1),
                      shortage_actual_count=int(np.sum(y <= 3)))
    return result


def fit_baseline(frame, target, kind):
    y = frame[target].to_numpy(dtype=float)
    group, horizon = TARGETS[target]
    artifact = {"artifact_version": 1, "kind": kind, "target": target,
                "group": group, "horizon_minutes": horizon, "mean": float(y.mean())}
    if kind == "persistence":
        if group == "stock":
            artifact.update(column="stock_now", multiplier=1.0)
        else:
            side = "rentals" if "rentals" in target else "returns"
            expected = f"trip_lag_1_{side}"
            if expected not in frame:
                raise ValueError(f"Missing persistence baseline feature: {expected}")
            artifact.update(column=expected, multiplier=horizon / 30.0)
    elif kind == "seasonal_mean":
        times = pd.to_datetime(frame["base_time"])
        groups = pd.DataFrame({"station": frame["station_id"].astype(str).to_numpy(),
                               "weekday": times.dt.weekday.to_numpy(),
                               "slot": (times.dt.hour * 2 + times.dt.minute // 30).to_numpy(), "y": y})
        artifact["station_means"] = groups.groupby("station", observed=True)["y"].mean().to_dict()
        artifact["seasonal_means"] = groups.groupby(["station", "weekday", "slot"], observed=True)["y"].mean().to_dict()
    else:
        raise ValueError("Unknown baseline: " + kind)
    return artifact


def predict_artifact(artifact, frame):
    kind = artifact["kind"]
    if kind == "persistence":
        values = frame[artifact["column"]].to_numpy(dtype=float) * artifact["multiplier"]
        prediction = np.where(np.isfinite(values), values, artifact["mean"])
    elif kind == "seasonal_mean":
        times = pd.to_datetime(frame["base_time"])
        keys = zip(frame["station_id"].astype(str), times.dt.weekday,
                   times.dt.hour * 2 + times.dt.minute // 30)
        station_means, seasonal = artifact["station_means"], artifact["seasonal_means"]
        prediction = np.fromiter((seasonal.get((s, int(w), int(slot)), station_means.get(s, artifact["mean"]))
                                  for s, w, slot in keys), dtype=float, count=len(frame))
    elif kind == "estimator":
        prediction = artifact["model"].predict(frame[artifact["feature_columns"]].to_numpy(dtype=np.float32))
    else:
        raise ValueError("Unknown artifact kind: " + kind)
    return np.maximum(np.asarray(prediction, dtype=float), 0)


def model_features(frame, group):
    prefix = "stock_" if group == "stock" else "trip_"
    candidates = [c for c in frame if c.startswith((prefix, "ctx_")) and c != "stock_elapsed_hours"]
    train = frame.loc[frame["partition"] == "train"]
    selected, dropped = [], []
    for c in candidates:
        if not pd.api.types.is_numeric_dtype(frame[c]):
            raise ValueError("Non-numeric model feature: " + c)
        if train[c].nunique(dropna=True) <= 1:
            dropped.append(c)
        else:
            selected.append(c)
    if not selected:
        raise ValueError("No nonconstant numeric model features")
    return selected, dropped


def estimator_for(name, group, iterations, threads):
    leaves = 15 if group == "stock" else 31
    if name == "hgb":
        return HistGradientBoostingRegressor(
            loss="squared_error" if group == "stock" else "poisson",
            max_iter=iterations, learning_rate=0.05, max_leaf_nodes=leaves,
            min_samples_leaf=80, l2_regularization=1.0,
            early_stopping=False, random_state=SEED,
        )
    if name == "lightgbm":
        return lgb.LGBMRegressor(
            objective="regression" if group == "stock" else "poisson",
            n_estimators=iterations, learning_rate=0.05, num_leaves=leaves,
            min_child_samples=80, reg_lambda=1.0, n_jobs=threads,
            random_state=SEED, deterministic=True, force_col_wise=True, verbosity=-1,
        )
    raise ValueError(name)


def train_target(frame, target, output_dir, iterations=150, threads=4):
    group, horizon = TARGETS[target]
    df = frame.loc[np.isfinite(frame[target].to_numpy(dtype=float))].copy()
    sets = {p: df.loc[df["partition"] == p] for p in ("train", "valid", "test", "shift")}
    if any(sets[p].empty for p in ("train", "valid", "test")):
        raise ValueError(f"{target}: nonempty train, validation, and test labels are required")
    if (df[target] < 0).any():
        raise ValueError("Negative count or stock label")
    train, valid = sets["train"], sets["valid"]
    if not train["base_time"].max() < valid["base_time"].min() <= valid["base_time"].max() < sets["test"]["base_time"].min():
        raise ValueError("Partitions do not follow chronological order")
    # The table's partition must not allow training labels across validation start.
    if train["base_time"].max() + pd.Timedelta(minutes=horizon) > valid["base_time"].min():
        raise ValueError("Training target horizon overlaps validation")
    if valid["base_time"].max() + pd.Timedelta(minutes=horizon) > sets["test"]["base_time"].min():
        raise ValueError("Validation target horizon overlaps test")
    features, dropped = model_features(df, group)
    output_dir.mkdir(parents=True, exist_ok=True)
    evaluations, artifacts, predictions, fit_seconds = [], {}, {}, {}
    log("target_start", target=target, rows={p: len(v) for p, v in sets.items()}, features=len(features))
    for candidate in ("persistence", "seasonal_mean", "hgb", "lightgbm"):
        began = time.perf_counter()
        with threadpool_limits(limits=threads):
            if candidate in ("persistence", "seasonal_mean"):
                artifact = fit_baseline(train, target, candidate)
            else:
                estimator = estimator_for(candidate, group, iterations, threads)
                estimator.fit(train[features].to_numpy(dtype=np.float32), train[target].to_numpy(dtype=float))
                artifact = {"artifact_version": 1, "kind": "estimator", "model": estimator,
                            "target": target, "group": group, "horizon_minutes": horizon,
                            "feature_columns": features}
        fit_seconds[candidate] = time.perf_counter() - began
        artifacts[candidate] = artifact
        artifact["candidate"] = candidate
        joblib.dump(artifact, output_dir / f"{candidate}.joblib", compress=3)
        predictions[candidate] = {}
        for partition, subset in sets.items():
            if partition == "train" or subset.empty:
                continue
            began = time.perf_counter()
            with threadpool_limits(limits=threads):
                p = predict_artifact(artifact, subset)
            infer_seconds = time.perf_counter() - began
            predictions[candidate][partition] = p
            result = {"target": target, "candidate": candidate, "partition": partition,
                      "fit_seconds": fit_seconds[candidate], "predict_seconds": infer_seconds,
                      **metrics(subset[target], p, subset["station_id"], group)}
            evaluations.append(result)
        valid_result = next(r for r in evaluations if r["candidate"] == candidate and r["partition"] == "valid")
        log("candidate_complete", target=target, candidate=candidate,
            validation_rmse=valid_result["rmse"], fit_seconds=fit_seconds[candidate])
    chosen = min((r for r in evaluations if r["partition"] == "valid"), key=lambda r: r["rmse"])["candidate"]
    selected_path = output_dir / "selected.joblib"
    joblib.dump(artifacts[chosen], selected_path, compress=3)
    restored = joblib.load(selected_path)
    restored_pred = predict_artifact(restored, sets["test"].iloc[:1024])
    reference = predictions[chosen]["test"][:len(restored_pred)]
    np.testing.assert_allclose(restored_pred, reference, rtol=1e-12, atol=1e-12)
    card = {
        "target": target, "group": group, "horizon_minutes": horizon,
        "selected_candidate": chosen, "selection_metric": "validation RMSE, lower is better",
        "model_fit_partition": "train only; no post-selection refit",
        "feature_columns": features, "dropped_constant_features": dropped,
        "excluded_features": ["station_id as ordinal", "stock_elapsed_hours", "future GT metadata"],
        "partitions": {p: {"rows": len(v), "start": str(v["base_time"].min()), "end": str(v["base_time"].max())}
                       for p, v in sets.items() if len(v)},
        "seed": SEED, "iterations": iterations, "threads": threads,
        "roundtrip_verified_rows": len(restored_pred),
        "prediction_postprocess": "clip below zero; continuous expected counts, no rounding",
        "versions": {"python": platform.python_version(), "numpy": np.__version__,
                     "pandas": pd.__version__, "sklearn": sklearn.__version__, "lightgbm": lgb.__version__,
                     "joblib": joblib.__version__},
        "deployment_status": "offline experiment; online feature availability not established",
    }
    for partition in ("test", "shift"):
        subset = sets[partition]
        if subset.empty:
            continue
        out = subset[["station_id", "base_time", target]].reset_index(drop=True)
        for candidate in predictions:
            out[f"pred_{candidate}"] = predictions[candidate][partition]
        out["pred_selected"] = predictions[chosen][partition]
        out.to_parquet(output_dir / f"predictions_{partition}.parquet", index=False)
    (output_dir / "model_card.json").write_text(json.dumps(card, ensure_ascii=False, indent=2, allow_nan=False) + "\n")
    (output_dir / "metrics.json").write_text(json.dumps(evaluations, ensure_ascii=False, indent=2, allow_nan=False) + "\n")
    pd.DataFrame(evaluations).to_csv(output_dir / "metrics.csv", index=False, encoding="utf-8-sig")
    log("target_complete", target=target, selected_candidate=chosen, roundtrip_verified_rows=len(restored_pred))
    return evaluations, card


def main(argv=None):
    here = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=here / "data")
    parser.add_argument("--run-dir", type=Path, default=here / "runs/first_run")
    parser.add_argument("--group", choices=("all", "stock", "trip"), default="all")
    parser.add_argument("--target", choices=tuple(TARGETS), action="append")
    parser.add_argument("--iterations", type=int, default=150)
    parser.add_argument("--threads", type=int, default=4)
    args = parser.parse_args(argv)
    if args.iterations < 1 or args.threads < 1:
        parser.error("iterations and threads must be positive")
    targets = args.target or [t for t, (group, _) in TARGETS.items() if args.group in ("all", group)]
    args.run_dir.mkdir(parents=True, exist_ok=True)
    frames, results, cards = {}, [], []
    for target in targets:
        group = TARGETS[target][0]
        if group not in frames:
            frames[group] = pd.read_parquet(args.data_dir / f"{group}_features.parquet")
            frames[group]["base_time"] = pd.to_datetime(frames[group]["base_time"])
            if group == "stock":
                frames[group] = assign_stock_partition(frames[group])
            elif "partition" not in frames[group]:
                raise ValueError("Trip table must provide reviewed chronological partitions")
        result, card = train_target(frames[group], target, args.run_dir / target, args.iterations, args.threads)
        results.extend(result)
        cards.append(card)
    # Each target's files are authoritative; merging permits separate group runs.
    all_rows, all_cards = [], []
    for path in sorted(args.run_dir.glob("y_*/metrics.json")):
        all_rows.extend(json.loads(path.read_text()))
        all_cards.append(json.loads((path.parent / "model_card.json").read_text()))
    pd.DataFrame(all_rows).to_csv(args.run_dir / "metrics.csv", index=False, encoding="utf-8-sig")
    (args.run_dir / "summary.json").write_text(json.dumps({"models": all_cards, "metrics": all_rows}, ensure_ascii=False, indent=2, allow_nan=False) + "\n")
    log("run_complete", targets=targets, run_dir=str(args.run_dir))


if __name__ == "__main__":
    main()
