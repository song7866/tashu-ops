import copy
from datetime import datetime, timedelta
import unittest

from backend.demand_policy import DemandPolicy, KST
from tests.test_demand_policy import FakeProfiles, station


AT = datetime(2026, 11, 18, 10, 30, tzinfo=KST)


def model_target(target=7, reserve=10, horizon=30):
    return {'status': 'ready', 'targetStock': target, 'retainStock': reserve,
            'modelWindowMinutes': horizon, 'modelWindowStart': AT.isoformat(),
            'modelWindowEnd': (AT+timedelta(minutes=horizon)).isoformat(),
            'modelVersion': 'test-model', 'modelFamily': 'test',
            'modelTrainEnd': '2025-11-01', 'modelReferenceEnd': '2025-10-31'}


class FakeEngine:
    def __init__(self):
        self.calls = 0

    def predict_batch(self, stations, when, weather, decision_time):
        self.calls += 1
        return {'status': 'ready', 'modelVersion': 'test-model', 'recommendations': {
            h: {s['id']: model_target(horizon=h) for s in stations} for h in (30, 60)}}


class DemoPolicyTests(unittest.TestCase):
    def test_model_target_drives_replenishment_while_history_guards_collection(self):
        policy = DemandPolicy(FakeProfiles())
        row = policy.recommend(station(3), AT, 30, model_target=model_target(), model_attempted=True)
        self.assertEqual(row['targetStock'], 7)
        self.assertEqual(row['replenish'], 4)
        self.assertEqual(row['retainStock'], 18)
        self.assertEqual(row['modelRetainStock'], 10)
        self.assertEqual(row['historicalTargetStock'], 16)
        self.assertEqual(row['targetSource'], 'model')
        self.assertEqual(row['source'], 'context_required_stock_model')
        self.assertEqual(row['prioritySource'], 'historical_empirical_shortfall_reduction')

    def test_model_can_raise_reserve_and_never_bypass_stock_alert(self):
        policy = DemandPolicy(FakeProfiles())
        row = policy.recommend(station(30), AT, 30, model_target=model_target(20, 25), model_attempted=True)
        self.assertEqual(row['collectable'], 5)
        guarded = policy.recommend(station(30), AT, 30, {'riskAlert30': True}, model_target(20, 25), True)
        self.assertEqual(guarded['collectable'], 0)

    def test_invalid_or_unknown_model_outputs_are_honest_fallbacks(self):
        policy = DemandPolicy(FakeProfiles())
        wrong_time = model_target()
        wrong_time['modelWindowStart'] = (AT-timedelta(days=1)).isoformat()
        for prediction in [model_target(-1, 10), model_target(True, 10), model_target(7, 3),
                           model_target(horizon=60), wrong_time, {'status': 'unavailable', 'reason': 'unknown_station'}]:
            with self.subTest(prediction=prediction):
                row = policy.recommend(station(3), AT, 30, model_target=prediction, model_attempted=True)
                self.assertEqual(row['targetSource'], 'historical_fallback')
                self.assertEqual(row['targetStock'], 16)
                self.assertTrue(row['fallbackReason'])
                self.assertNotIn('modelFamily', row)

    def test_missing_evidence_is_not_manufactured_and_limited_profiles_cannot_supply(self):
        row = DemandPolicy(FakeProfiles(status='unavailable')).recommend(station(3), AT, 30, model_target=model_target(), model_attempted=True)
        self.assertEqual(row['status'], 'unavailable')
        self.assertIsNone(row['targetStock'])
        row = DemandPolicy(FakeProfiles(level='same_day_type')).recommend(station(30), AT, 30, model_target=model_target(), model_attempted=True)
        self.assertEqual(row['targetSource'], 'model')
        self.assertEqual(row['collectable'], 0)

    def test_apply_batches_once_and_preserves_inputs_and_actual_stock(self):
        engine = FakeEngine()
        policy = DemandPolicy(FakeProfiles(), model_engine=engine)
        packet = {'receivedAt': AT.isoformat(), 'stations': [station(3)]}
        source = {'asOf': AT.isoformat(), 'weather': {}, 'stations': []}
        before = copy.deepcopy((packet, source))
        result = policy.apply(packet, source, now=AT)
        self.assertEqual((packet, source), before)
        self.assertEqual(engine.calls, 1)
        self.assertEqual(result['stations'][0]['stockNow'], 3)
        self.assertEqual(result['stations'][0]['demand30']['replenish'], 4)
        top = result['demandPolicy']
        self.assertEqual(top['mode'], 'experimental_model')
        self.assertTrue(top['experimental'])
        self.assertEqual(top['modelCounts'], {'30': 1, '60': 1})
        self.assertEqual(top['fallbackCounts'], {'30': 0, '60': 0})
        self.assertIn('test-model', top['profileVersion'])

    def test_stale_receipt_skips_models(self):
        engine = FakeEngine()
        result = DemandPolicy(FakeProfiles(), model_engine=engine).apply(
            {'receivedAt': AT.isoformat(), 'stations': [station(3)]}, {'stations': []}, now=AT+timedelta(minutes=4))
        self.assertEqual(engine.calls, 0)
        self.assertEqual(result['demandPolicy']['status'], 'unavailable')

    def test_engine_failure_keeps_historical_functionality(self):
        class Broken:
            def predict_batch(self, *args, **kwargs):
                raise RuntimeError('secret path')
        result = DemandPolicy(FakeProfiles(), model_engine=Broken()).apply(
            {'receivedAt': AT.isoformat(), 'stations': [station(3)]}, {'stations': []}, now=AT)
        self.assertEqual(result['stations'][0]['demand30']['targetSource'], 'historical_fallback')
        self.assertNotIn('secret path', repr(result))


if __name__ == '__main__':
    unittest.main()
