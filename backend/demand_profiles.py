"""Read-only empirical demand profiles built from covered completed-trip bins.

The samples are conservative initial-stock requirements, not observed unmet
demand. Rentals are ordered before returns within each 30-minute source bin.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path

import numpy as np

from .paths import ROOT

KST = timezone(timedelta(hours=9))


class DemandProfiles:
    def __init__(self, root=ROOT):
        self.root = Path(root)
        folder = self.root / "modeling/demand_profiles"
        self.metadata = json.loads((folder / "metadata.json").read_text(encoding="utf-8"))
        with np.load(folder / "profiles.npz", allow_pickle=False) as data:
            self.station_ids = data["station_ids"].astype(str)
            self.draw = data["draw_samples"]
            self.counts = data["counts"]
            self.mean_rentals = data["mean_rentals"]
            self.mean_returns = data["mean_returns"]
            self.last_event = data["last_event_seconds"]
        self.by_id = {station: i for i, station in enumerate(self.station_ids)}
        self.horizons = list(self.metadata["profile_horizons_minutes"])

    def lookup(self, station_id, when, horizon_minutes, q=0.8):
        if horizon_minutes not in (30, 60):
            raise ValueError("Requested horizon must be 30 or 60 minutes")
        if not 0 < q <= 1:
            raise ValueError("Service quantile must be in (0,1]")
        if not isinstance(when, datetime) or when.tzinfo is None:
            raise ValueError("Profile timestamp must carry a timezone")
        when = when.astimezone(KST)
        start = when.replace(minute=when.minute // 30 * 30, second=0, microsecond=0)
        window = horizon_minutes + (0 if start == when else 30)
        slot = start.weekday() * 48 + start.hour * 2 + start.minute // 30
        end = start + timedelta(minutes=window)
        source_end = datetime.fromisoformat(self.metadata["source_end_exclusive"])
        result = {
            "status": "unavailable", "stationId": str(station_id),
            "source": "historical_completed_trip_profile",
            "profileVersion": self.metadata["profile_version"],
            "requestedHorizonMinutes": horizon_minutes, "profileWindowMinutes": window,
            "alignedStart": start.isoformat(), "alignedEnd": end.isoformat(),
            "alignmentPolicy": "containing_half_hour_window_rentals_before_returns",
            "profileLevel": "unavailable", "sampleCount": 0,
            "sourceStart": self.metadata["profile_start_inclusive"],
            "sourceEndExclusive": self.metadata["source_end_exclusive"],
            "dataAgeDays": max(0, (when.date() - (source_end - timedelta(microseconds=1)).date()).days),
            "targetStock": None, "meanRentals": None, "meanReturns": None,
            "drawSamples": [], "serviceQuantile": q,
        }
        sid = self.by_id.get(str(station_id))
        if sid is None:
            result["reason"] = "station_not_in_history"
            return result
        h = self.horizons.index(window)
        groups = [slot]
        count = int(self.counts[h, sid, slot])
        level = "exact_weekday"
        minimum = self.metadata["minimum_samples"]
        if count < minimum:
            weekday_group = range(5) if start.weekday() < 5 else range(5, 7)
            groups = [day * 48 + slot % 48 for day in weekday_group]
            count = int(self.counts[h, sid, groups].sum())
            level = "same_day_type"
        if count < minimum:
            result["reason"] = "insufficient_covered_history"
            result["sampleCount"] = count
            return result
        raw = self.draw[h, sid, groups].reshape(-1)
        samples = raw[raw >= 0]
        if len(samples) != count:
            raise ValueError("Profile sample counts disagree")
        weights = self.counts[h, sid, groups].astype(float)
        rentals = np.nan_to_num(self.mean_rentals[h, sid, groups], nan=0.0)
        returns = np.nan_to_num(self.mean_returns[h, sid, groups], nan=0.0)
        last = int(self.last_event[sid])
        result.update({
            "status": "ready", "profileLevel": level, "sampleCount": count,
            "targetStock": int(np.quantile(samples, q, method="higher")),
            "activeSampleCount": int(np.sum(samples > 0)),
            "positiveDemandFraction": float(np.mean(samples > 0)),
            "meanRentals": float(np.dot(rentals, weights) / count),
            "meanReturns": float(np.dot(returns, weights) / count),
            "drawSamples": samples.astype(int).tolist(),
            "lastObservedEvent": datetime.fromtimestamp(last, timezone.utc).replace(tzinfo=KST).isoformat() if last >= 0 else None,
            "reason": None,
        })
        return result


@lru_cache(maxsize=2)
def get_profiles(root=ROOT):
    return DemandProfiles(root)
