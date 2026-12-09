import copy
import csv
from datetime import datetime, timedelta
from pathlib import Path
import tempfile
import unittest

import numpy as np

from backend.demand_model_runtime import DemandModelRuntime, MODEL_VERSION, known_weather
from modeling.required_stock_model import CALENDAR_NAMES, FEATURES, KST, PRIOR_NAMES, runtime_features


AT = datetime(2026, 11, 18, 10, 30, tzinfo=KST)


class ConstantModel:
    def __init__(self, value):
        self.value = value
        self.calls = 0
        self.frame = None

    def predict(self, frame):
        self.calls += 1
        self.frame = frame.copy()
        return np.full(len(frame), self.value)


def toy_bundle(horizon, value=4.1, reserve=6.1):
    return {'version': MODEL_VERSION, 'horizon_minutes': horizon,
            'feature_columns': FEATURES, 'models': {'0.8': ConstantModel(value), '0.9': ConstantModel(reserve)},
            'priors': {'station_ids': ['A'], 'values': np.zeros((1, 336, len(PRIOR_NAMES)), dtype=np.float32)},
            'family': 'test', 'train_end_exclusive': '2025-11-01'}


def weather(received=AT):
    return {'status': 'live', 'observedAt': (AT-timedelta(hours=1)).isoformat(),
            'receivedAt': received.isoformat(), 'modelAvailableAt': AT.isoformat(),
            'temperature': 8.5, 'rainMm': 0., 'windMs': 2., 'humidity': 50.}


class DemandRuntimeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        folder = self.root/'dataset/calendar'
        folder.mkdir(parents=True)
        with (folder/'calendar_daily_2024_2026.csv').open('w') as stream:
            writer = csv.DictWriter(stream, fieldnames=['date', *CALENDAR_NAMES])
            writer.writeheader()
            writer.writerow({'date': AT.date().isoformat(), **{k: 0 for k in CALENDAR_NAMES}})
        self.bundles = {h: toy_bundle(h) for h in (30, 60, 90)}
        self.runtime = DemandModelRuntime(self.root, self.bundles)

    def tearDown(self):
        self.tmp.cleanup()

    def test_batch_and_cache_do_not_predict_per_station(self):
        stations = [{'id': 'A', 'stock': 2}, {'id': 'UNKNOWN', 'stock': 3}]
        result = self.runtime.predict_batch(stations, AT, weather(), AT)
        repeated = self.runtime.predict_batch(stations, AT, weather(), AT)
        self.assertIs(result, repeated)
        for h in (30, 60):
            self.assertEqual(self.bundles[h]['models']['0.8'].calls, 1)
            self.assertEqual(result['recommendations'][h]['A']['targetStock'], 5)
            self.assertEqual(result['recommendations'][h]['A']['retainStock'], 7)
            self.assertEqual(result['recommendations'][h]['UNKNOWN']['status'], 'unavailable')
        self.assertEqual(self.bundles[90]['models']['0.8'].calls, 0)

    def test_non_boundary_uses_correct_model_and_aligned_features(self):
        decision = AT+timedelta(minutes=12)
        result = self.runtime.predict_batch([{'id': 'A', 'stock': 2}], decision, weather(), decision)
        for request, window in [(30, 60), (60, 90)]:
            row = result['recommendations'][request]['A']
            self.assertEqual(row['modelWindowMinutes'], window)
            self.assertEqual(row['modelWindowStart'], AT.isoformat())
            self.assertEqual(row['featureAvailableAt'], decision.isoformat())
            self.assertTrue(row['weatherUsed'])
            self.assertEqual(float(self.bundles[window]['models']['0.8'].frame.ctx_slot.iloc[0]), 21.)

    def test_weather_receipt_and_model_availability_are_not_relabelled(self):
        late = weather(AT+timedelta(minutes=5))
        original = copy.deepcopy(late)
        result = self.runtime.predict_batch([{'id': 'A', 'stock': 2}], AT, late, AT)
        self.assertFalse(result['recommendations'][30]['A']['weatherUsed'])
        self.assertEqual(late, original)
        later = self.runtime.predict_batch([{'id': 'A', 'stock': 2}], AT, late, AT+timedelta(minutes=6))
        self.assertTrue(later['recommendations'][30]['A']['weatherUsed'])
        late['modelAvailableAt'] = (AT+timedelta(hours=2)).isoformat()
        self.assertFalse(known_weather(late, AT, AT)[0])
        unavailable = weather()
        unavailable['availableAt'] = (AT+timedelta(minutes=1)).isoformat()
        self.assertFalse(known_weather(unavailable, AT, AT)[0])

    def test_invalid_output_and_missing_calendar_fail_without_details(self):
        self.bundles[30]['models']['0.8'].value = float('nan')
        result = self.runtime.predict_batch([{'id': 'A', 'stock': 2}], AT, weather(), AT)
        self.assertEqual(result['errors']['30'], 'model_unavailable')
        self.assertEqual(result['recommendations'][30], {})
        next_day = AT+timedelta(days=1)
        result = self.runtime.predict_batch([{'id': 'A', 'stock': 2}], next_day, {}, next_day)
        self.assertEqual(result['status'], 'degraded')
        self.assertNotIn(str(self.root), repr(result))

    def test_monotone_nonnegative_integer_operating_rule(self):
        self.bundles[30]['models']['0.8'].value = 5.3
        self.bundles[30]['models']['0.9'].value = -1.3
        result = self.runtime.predict_batch([{'id': 'A', 'stock': 2}], AT, weather(), AT)
        row = result['recommendations'][30]['A']
        self.assertEqual(row['targetStock'], 6)
        self.assertEqual(row['retainStock'], 6)


class SavedModelTests(unittest.TestCase):
    def test_real_artifacts_and_training_feature_parity(self):
        root = Path(__file__).resolve().parents[1]
        runtime = DemandModelRuntime(root)
        at = datetime(2026, 11, 18, 10, 30, tzinfo=KST)
        obs = {'status': 'live', 'observedAt': (at-timedelta(hours=1)).isoformat(),
               'receivedAt': at.isoformat(), 'temperature': 8.5, 'rainMm': 0., 'windMs': 2., 'humidity': 50.}
        stations = [{'id': 'ST0001', 'stock': 2}, {'id': 'UNKNOWN', 'stock': 0}]
        result = runtime.predict_batch(stations, at, obs, at)
        self.assertEqual(result['status'], 'ready')
        for h in (30, 60):
            row = result['recommendations'][h]['ST0001']
            self.assertEqual(row['status'], 'ready')
            self.assertGreaterEqual(row['retainStock'], row['targetStock'])
            self.assertEqual(row['modelReferenceEnd'], '2025-10-31')
        bundle = runtime._load(30)
        actual, _ = runtime.features(bundle, stations, at, obs, at)
        expected = runtime_features(bundle, stations, at, obs, root)
        np.testing.assert_allclose(actual.to_numpy(), expected.to_numpy(), equal_nan=True, rtol=1e-6)


if __name__ == '__main__':
    unittest.main()
