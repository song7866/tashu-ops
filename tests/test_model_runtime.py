"""Causal live-input checks and inference smoke tests against saved artifacts."""
import math
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pandas as pd

from backend.model_runtime import KST, LAGS, ModelRuntime, StockHistory
from modeling.stock_features import inventory_features


BASE = datetime(2026, 11, 17, 15, 0, tzinfo=KST)


def packet(at=BASE, stocks=None):
    stocks = stocks or {"B": 0, "A": 7}
    return {"receivedAt": at.isoformat(), "stations": [
        {"id": station_id, "stock": stock, "lat": 36.35, "lng": 127.38}
        for station_id, stock in stocks.items()
    ]}


def weather(at=BASE, **overrides):
    result = {"status": "live", "observedAt": (at-timedelta(hours=1)).isoformat(),
              "temperature": 14.5, "humidity": 62.0, "windMs": 1.8, "rainMm": 0.0,
              "snowDepthCm": None, "snowNew3hCm": None}
    result.update(overrides)
    return result


class HistoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.history = StockHistory(Path(self.tmp.name)/"history.sqlite")

    def tearDown(self):
        self.tmp.cleanup()

    def test_only_past_samples_within_tolerance_are_selected(self):
        # A sample one second after the requested slot must not replace its past value.
        for seconds, stock in [(-121, 1), (-120, 2), (-5, 3), (1, 99)]:
            self.history.append(packet(BASE-timedelta(minutes=30)+timedelta(seconds=seconds), {"A": stock}))
        epoch = self.history.append(packet())
        samples, _ = self.history.lag_samples(epoch)
        self.assertEqual(samples[30][1]["A"], 3)
        self.assertLessEqual(samples[30][0], epoch-30*60)
        self.assertIsNone(samples[60])

    def test_tolerance_boundary_and_old_sample_rejection(self):
        self.history.append(packet(BASE-timedelta(minutes=30, seconds=120), {"A": 2}))
        self.history.append(packet(BASE-timedelta(minutes=60, seconds=121), {"A": 4}))
        samples, _ = self.history.lag_samples(int(BASE.timestamp()))
        self.assertEqual(samples[30][1]["A"], 2)
        self.assertIsNone(samples[60])

    def test_duplicate_receipts_are_immutable_and_survive_reopen(self):
        self.history.append(packet(stocks={"A": 3}))
        self.history.append(packet(stocks={"A": 999}))
        reopened = StockHistory(self.history.path)
        samples, _ = reopened.lag_samples(int((BASE+timedelta(minutes=30)).timestamp()))
        self.assertEqual(samples[30][1]["A"], 3)

    def test_long_term_retention_and_timezone_requirement(self):
        self.history.append(packet(BASE-timedelta(hours=49)))
        self.history.append(packet(BASE-timedelta(hours=48)))
        epoch = self.history.append(packet())
        with self.history.connect() as db:
            saved = [row[0] for row in db.execute("SELECT epoch FROM samples ORDER BY epoch")]
        self.assertEqual(saved, [epoch-49*3600, epoch-48*3600, epoch])
        with self.assertRaisesRegex(ValueError, "timezone"):
            self.history.append(packet(BASE.replace(tzinfo=None)))


class FeatureTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.history = StockHistory(Path(self.tmp.name)/"history.sqlite")
        self.runtime = ModelRuntime(self.history)

    def tearDown(self):
        self.tmp.cleanup()

    def test_stock_features_match_training_pipeline_and_ignore_future(self):
        records = []
        for lag, stocks in [(120, {"A": 3, "B": 8}), (90, {"A": 8, "B": 6}),
                            (60, {"A": 4, "B": 4}), (30, {"A": 6, "B": 2}),
                            (0, {"A": 7, "B": 0})]:
            at = BASE-timedelta(minutes=lag)
            self.history.append(packet(at, stocks))
            for station_id, stock in stocks.items():
                records.append({"station_id": station_id, "base_time": pd.Timestamp(at.replace(tzinfo=None)),
                                "stock_now": stock})
        self.history.append(packet(BASE+timedelta(minutes=30), {"A": 9999, "B": 9999}))
        epoch = int(BASE.timestamp())
        samples, _ = self.history.lag_samples(epoch)
        actual, weather_ok, calendar_ok = self.runtime.features(packet(), epoch, samples, weather())
        expected = inventory_features(pd.DataFrame(records))
        expected = expected[expected.base_time == pd.Timestamp(BASE.replace(tzinfo=None))]
        columns = [name for name in expected if name.startswith("stock_")]
        pd.testing.assert_frame_equal(actual.set_index("station_id")[columns].sort_index(),
                                      expected.set_index("station_id")[columns].sort_index())
        self.assertTrue(weather_ok)
        self.assertTrue(calendar_ok)
        indexed = actual.set_index("station_id")
        self.assertEqual(indexed.loc["A", "stock_change_30m"], 1)
        self.assertEqual(indexed.loc["B", "stock_change_30m"], -2)
        self.assertEqual(indexed.loc["A", "ctx_temperature"], 14.5)
        self.assertEqual(indexed.loc["A", "ctx_temperature_missing"], 0)
        self.assertEqual(indexed.loc["A", "ctx_snow_depth_cm_missing"], 1)
        self.assertEqual(indexed.loc["A", "ctx_weekday"], 1)  # Tuesday in Korea.
        self.assertEqual(indexed.loc["A", "ctx_slot"], 30)

    def test_missing_station_lags_are_not_borrowed_from_other_stations(self):
        self.history.append(packet(BASE-timedelta(minutes=30), {"A": 4}))
        samples, _ = self.history.lag_samples(int(BASE.timestamp()))
        actual, _, _ = self.runtime.features(packet(), int(BASE.timestamp()), samples, weather())
        actual = actual.set_index("station_id")
        self.assertEqual(actual.loc["A", "stock_lag_30m_available"], 1)
        self.assertEqual(actual.loc["B", "stock_lag_30m_available"], 0)
        self.assertTrue(math.isnan(actual.loc["B", "stock_lag_30m"]))
        self.assertEqual(actual.loc["B", "stock_past_120m_available_count"], 1)

    def test_unavailable_too_new_or_old_weather_stays_missing(self):
        samples, _ = self.history.lag_samples(int(BASE.timestamp()))
        for bad in [weather(status="unavailable"),
                    weather(observedAt=(BASE+timedelta(hours=1)).isoformat()),
                    weather(observedAt=(BASE-timedelta(minutes=59)).isoformat()),
                    weather(observedAt=(BASE-timedelta(hours=3, seconds=1)).isoformat()),
                    weather(observedAt="2026-11-17T14:00:00")]:
            with self.subTest(weather=bad):
                actual, usable, _ = self.runtime.features(packet(), int(BASE.timestamp()), samples, bad)
                self.assertFalse(usable)
                self.assertTrue(actual.ctx_temperature.isna().all())
                self.assertTrue((actual.ctx_temperature_missing == 1).all())

    def test_stale_and_future_receipts_do_not_run_inference(self):
        for now in [BASE+timedelta(seconds=181), BASE-timedelta(seconds=31)]:
            with self.subTest(now=now), patch.object(self.runtime, "load", side_effect=AssertionError("inference called")):
                result = self.runtime.predict(packet(), weather=weather(), now=now)
                self.assertEqual(result["status"], "degraded")
                self.assertTrue(all(row["modelStatus"] == "unavailable" for row in result["stations"]))
                self.assertTrue(all(row["forecast30"] is None for row in result["stations"]))

    def test_artifact_failure_returns_safe_unavailable_response(self):
        with patch.object(self.runtime, "load", side_effect=RuntimeError("secret/path/credential")):
            result = self.runtime.predict(packet(), weather=weather(), now=BASE)
        self.assertEqual(result["status"], "degraded")
        self.assertNotIn("secret", repr(result))
        self.assertTrue(all(row["forecast30"] is None for row in result["stations"]))


class SavedArtifactTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as tmp:
            runtime = ModelRuntime(StockHistory(Path(tmp)/"history.sqlite"))
            runtime.load()
            cls.artifacts = runtime.artifacts

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.runtime = ModelRuntime(StockHistory(Path(self.tmp.name)/"history.sqlite"))
        self.runtime.artifacts = self.artifacts

    def tearDown(self):
        self.tmp.cleanup()

    def check_predictions(self, result, status, slots):
        self.assertEqual(result["status"], status)
        rows = {row["id"]: row for row in result["stations"]}
        self.assertEqual(set(rows), {"A", "B"})
        for station_id, row in rows.items():
            self.assertEqual(row["historySlots"], slots)
            self.assertEqual(row["asOf"], BASE.isoformat())
            for horizon in (30, 60):
                self.assertTrue(math.isfinite(row[f"forecast{horizon}"]))
                self.assertGreaterEqual(row[f"forecast{horizon}"], 0)
                if station_id == "B":
                    self.assertIsNone(row[f"risk{horizon}"])
                    self.assertFalse(row[f"riskAlert{horizon}"])
                else:
                    score = row[f"risk{horizon}"]
                    self.assertGreaterEqual(score, 0)
                    self.assertLessEqual(score, 1)
                    self.assertEqual(row[f"riskAlert{horizon}"], score >= self.artifacts[horizon][1]["threshold"])
        self.assertEqual(result["tripModelStatus"], "unavailable_live_event_history")

    def test_cold_start_predicts_with_explicit_warmup_status(self):
        result = self.runtime.predict(packet(), weather=weather(), now=BASE)
        self.check_predictions(result, "warming_up", 0)
        self.assertTrue(any("초기 예측" in note for note in result["warnings"]))
        self.assertTrue(all(row["modelStatus"] == "warming_up" for row in result["stations"]))

    def test_weather_received_after_prediction_is_not_used(self):
        known = weather(temperature=9.5, receivedAt=(BASE-timedelta(seconds=10)).isoformat())
        self.runtime.history.append_weather(known)
        future = weather(temperature=35.0, receivedAt=(BASE+timedelta(seconds=1)).isoformat())
        with patch('backend.weather_client.current_weather', return_value=future):
            result = self.runtime.predict(packet(), now=BASE)
        self.assertEqual(result['weather']['temperature'], 9.5)
        self.assertLessEqual(datetime.fromisoformat(result['weather']['receivedAt']), BASE)

    def test_full_live_history_enables_ready_and_preserves_station_alignment(self):
        for lag in LAGS:
            self.runtime.history.append(packet(BASE-timedelta(minutes=lag), {"A": lag//30, "B": 8-lag//30}))
        result = self.runtime.predict(packet(), weather=weather(), now=BASE)
        self.check_predictions(result, "ready", 4)
        self.assertTrue(all(row["modelStatus"] == "ready" for row in result["stations"]))
        samples, _ = self.runtime.history.lag_samples(int(BASE.timestamp()))
        frame, _, _ = self.runtime.features(packet(), int(BASE.timestamp()), samples, weather())
        rows = {row["id"]: row for row in result["stations"]}
        from threadpoolctl import threadpool_limits
        with threadpool_limits(limits=2):
            for horizon, (stock, _) in self.artifacts.items():
                residual = stock["model"].predict(frame[stock["feature_columns"]].to_numpy(dtype="float32"))
                expected = np.maximum(0, frame.stock_now.to_numpy()+stock["alpha"]*residual)
                for i, station_id in enumerate(frame.station_id):
                    self.assertAlmostEqual(rows[station_id][f"forecast{horizon}"], expected[i])

    def test_weather_failure_degrades_state_without_substituting_fake_weather(self):
        result = self.runtime.predict(packet(), weather={"status": "unavailable"}, now=BASE)
        self.check_predictions(result, "degraded", 0)
        self.assertTrue(any("날씨" in note for note in result["warnings"]))


if __name__ == "__main__":
    unittest.main()
