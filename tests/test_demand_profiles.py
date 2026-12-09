import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np

from backend.demand_profiles import DemandProfiles
from modeling.build_demand_profiles import requirements, quantile_table, build_arrays
import pandas as pd


KST = timezone(timedelta(hours=9))


class DemandProfileTests(unittest.TestCase):
    def test_ordered_bin_requirement_keeps_early_rentals(self):
        rent = np.array([[8, 4, 1]], dtype=np.int16)
        ret = np.array([[10, 0, 0]], dtype=np.int16)
        need, rentals, returns = requirements(rent, ret, np.array([0]), 2)
        self.assertEqual(int(need[0, 0]), 8)
        self.assertEqual(int(rentals[0, 0]), 12)
        self.assertEqual(int(returns[0, 0]), 10)

    def test_quantile_ignores_sentinel_not_real_zeros(self):
        samples = np.full((3, 1, 336, 15), -1, dtype=np.int16)
        samples[:, 0, 0, :12] = [0] * 10 + [8, 9]
        counts = np.sum(samples >= 0, axis=-1).astype(np.uint16)
        table = quantile_table({"draw_samples": samples, "counts": counts})
        self.assertEqual(float(table[0, 0, 0]), 0)
        self.assertTrue(np.isnan(table[0, 0, 1]))

    def test_build_excludes_future_uncovered_and_not_yet_known(self):
        n = 14 * 7 * 48
        times = np.arange(n, dtype=np.int64) * 1800
        dates = pd.to_datetime(times, unit="s")
        rent = np.ones((1, n + 2), dtype=np.int16)
        ret = np.zeros_like(rent)
        valid = np.ones((3, n), dtype=bool)
        valid[:, 1] = False
        source = {"times": times, "slots": np.asarray(dates.day_of_week * 48 + dates.hour * 2 + dates.minute // 30),
                  "rent": rent, "ret": ret, "valid": valid, "last": np.array([int(times[-1])]),
                  "stations": pd.DataFrame({"station_id": ["ST0003"], "first_seen_seconds": [1800]})}
        cutoff = pd.Timestamp(times[13 * 7 * 48], unit="s").isoformat()
        before = build_arrays(source, cutoff, days=91)
        rent[:, 13 * 7 * 48:] = 999
        after = build_arrays(source, cutoff, days=91)
        np.testing.assert_array_equal(before["draw_samples"], after["draw_samples"])
        # At the first bin station did not exist yet; second bin was uncovered.
        first_slot = int(source["slots"][0])
        second_slot = int(source["slots"][1])
        self.assertEqual(int(before["counts"][0, 0, first_slot]), 12)
        self.assertEqual(int(before["counts"][0, 0, second_slot]), 12)

    def fake_profiles(self, root):
        folder = root / "modeling/demand_profiles"
        folder.mkdir(parents=True)
        samples = np.full((3, 2, 336, 12), -1, dtype=np.int16)
        # Tuesday 15:00, samples including legitimate zeros.
        slot = 48 + 30
        samples[:, 0, slot] = np.arange(12)
        # Monday and Wednesday alone cannot support exact day but day-type can.
        samples[:, 1, 30, :7] = 2
        samples[:, 1, 96 + 30, :7] = 4
        counts = np.sum(samples >= 0, axis=-1).astype(np.uint16)
        means = np.where(counts > 0, 3.0, np.nan).astype(np.float32)
        np.savez_compressed(folder / "profiles.npz", station_ids=np.array(["ST0003", "ST0004"]),
                            draw_samples=samples, counts=counts, mean_rentals=means,
                            mean_returns=means / 2, last_event_seconds=np.array([1, 2]))
        metadata = {"profile_version": "test", "profile_horizons_minutes": [30, 60, 90],
                    "minimum_samples": 12, "source_end_exclusive": "2026-04-01T00:00:00+09:00",
                    "profile_start_inclusive": "2025-04-01T00:00:00+09:00"}
        (folder / "metadata.json").write_text(json.dumps(metadata))
        return DemandProfiles(root)

    def test_exact_lookup_and_containing_window(self):
        with tempfile.TemporaryDirectory() as tmp:
            profiles = self.fake_profiles(Path(tmp))
            at = datetime(2026, 11, 17, 15, 0, tzinfo=KST)
            aligned = profiles.lookup("ST0003", at, 30)
            self.assertEqual(aligned["profileWindowMinutes"], 30)
            self.assertEqual(aligned["profileLevel"], "exact_weekday")
            self.assertEqual(aligned["sampleCount"], 12)
            self.assertEqual(aligned["targetStock"], 9)
            covering = profiles.lookup("ST0003", at + timedelta(seconds=1), 60)
            self.assertEqual(covering["profileWindowMinutes"], 90)
            self.assertEqual(covering["alignedEnd"], "2026-11-17T16:30:00+09:00")

    def test_same_station_fallback_and_unknown(self):
        with tempfile.TemporaryDirectory() as tmp:
            profiles = self.fake_profiles(Path(tmp))
            at = datetime(2026, 11, 17, 15, 0, tzinfo=KST)
            pooled = profiles.lookup("ST0004", at, 30)
            self.assertEqual(pooled["profileLevel"], "same_day_type")
            self.assertEqual(pooled["sampleCount"], 14)
            self.assertEqual(pooled["targetStock"], 4)
            missing = profiles.lookup("ST9999", at, 30)
            self.assertEqual(missing["status"], "unavailable")
            self.assertIsNone(missing["targetStock"])
            self.assertEqual(missing["drawSamples"], [])
            sparse = profiles.lookup("ST0003", at.replace(hour=14), 30)
            self.assertEqual(sparse["status"], "unavailable")

    def test_bad_queries_are_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            profiles = self.fake_profiles(Path(tmp))
            at = datetime(2026, 11, 17, 15, 0, tzinfo=KST)
            with self.assertRaises(ValueError):
                profiles.lookup("ST0003", at.replace(tzinfo=None), 30)
            with self.assertRaises(ValueError):
                profiles.lookup("ST0003", at, 120)
            with self.assertRaises(ValueError):
                profiles.lookup("ST0003", at, 30, q=1.2)


if __name__ == "__main__":
    unittest.main()
