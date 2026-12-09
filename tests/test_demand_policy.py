"""Dynamic inventory proposals: empirical quantities and safe collection caps."""
import copy
import math
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from backend.demand_policy import DemandPolicy, KST, attach_demand


AT = datetime(2026, 11, 17, 16, 30, tzinfo=KST)


class FakeProfiles:
    metadata = {
        'source_end_exclusive': '2026-04-01T00:00:00+09:00',
        'profile_version': 'test-profile',
    }

    def __init__(self, samples=None, level='exact_weekday', status='ready'):
        self.samples = list(range(20)) if samples is None else samples
        self.level, self.status = level, status
        self.calls = []

    def lookup(self, station_id, when, horizon, q):
        self.calls.append((station_id, when, horizon, q))
        return {
            'status': self.status, 'reason': 'insufficient_covered_history',
            'drawSamples': list(self.samples), 'profileLevel': self.level,
            'meanRentals': 5.0, 'meanReturns': 1.0,
            'source': 'historical_completed_trip_profile',
            'profileVersion': 'test-profile', 'dataAgeDays': 230,
            'sourceEndExclusive': self.metadata['source_end_exclusive'],
            'profileWindowMinutes': horizon,
            'alignedStart': when.isoformat(),
            'alignedEnd': (when+timedelta(minutes=horizon)).isoformat(),
            'alignmentPolicy': 'containing_half_hour_window_rentals_before_returns',
        }


def station(stock=3, station_id='ST0001'):
    return {'id': station_id, 'stock': stock, 'lat': 36.35, 'lng': 127.38}


def packet(stock=3):
    return {'receivedAt': AT.isoformat(), 'stations': [station(stock)]}


def model(stock=3):
    return {'asOf': AT.isoformat(), 'status': 'ready', 'stations': [
        {'id': 'ST0001', 'stockNow': stock, 'asOf': AT.isoformat(),
         'forecast30': 19.0, 'forecast60': 20.0, 'riskAlert30': False,
         'riskAlert60': False, 'modelStatus': 'ready'}]}


class DemandPolicyTests(unittest.TestCase):
    def test_quiet_empty_station_has_no_arbitrary_six_bike_target(self):
        result = DemandPolicy(FakeProfiles([0]*20)).recommend(station(0), AT, 30)
        self.assertEqual(result['targetStock'], 0)
        self.assertEqual(result['replenish'], 0)
        self.assertEqual(result['priorityScore'], 0)

    def test_target_and_collection_reserve_use_separate_quantiles(self):
        result = DemandPolicy(FakeProfiles()).recommend(station(20), AT, 30)
        self.assertEqual(result['targetStock'], 16)
        self.assertEqual(result['retainStock'], 18)
        self.assertEqual(result['collectable'], 2)
        self.assertEqual(result['serviceLevel'], .8)
        self.assertEqual(result['retainServiceLevel'], .9)

    def test_replenishment_and_priority_are_derived_from_draw_distribution(self):
        result = DemandPolicy(FakeProfiles()).recommend(station(3), AT, 60)
        self.assertEqual(result['replenish'], 13)
        self.assertGreater(result['unservedBefore'], result['unservedAfter'])
        self.assertAlmostEqual(result['priorityScore'], result['unservedBefore']-result['unservedAfter'])
        self.assertEqual(result['collectable'], 0)

    def test_busy_nonempty_station_outranks_quiet_empty_station(self):
        quiet = DemandPolicy(FakeProfiles([0]*20)).recommend(station(0), AT, 30)
        busy = DemandPolicy(FakeProfiles([8]*20)).recommend(station(4), AT, 30)
        self.assertGreater(busy['priorityScore'], quiet['priorityScore'])
        self.assertEqual(busy['replenish'], 4)

    def test_stock_forecast_can_reduce_but_not_expand_donor_budget(self):
        policy = DemandPolicy(FakeProfiles())
        base = policy.recommend(station(20), AT, 30)
        low = policy.recommend(station(20), AT, 30,
                               {'forecast30': 19.2, 'modelStatus': 'ready'})
        high = policy.recommend(station(20), AT, 30,
                                {'forecast30': 100.0, 'modelStatus': 'ready'})
        self.assertEqual(base['collectable'], 2)
        self.assertEqual(low['collectable'], 1)
        self.assertEqual(high['collectable'], 2)

    def test_sixty_minute_guard_checks_intermediate_forecast(self):
        guard = {'forecast30': 0, 'forecast60': 30, 'modelStatus': 'ready'}
        self.assertEqual(DemandPolicy(FakeProfiles()).recommend(station(20), AT, 60, guard)['collectable'], 0)

    def test_later_forecast_and_alert_do_not_affect_thirty_minute_window(self):
        guard = {'forecast30': 30, 'forecast60': 0,
                 'riskAlert60': True, 'modelStatus': 'ready'}
        self.assertEqual(DemandPolicy(FakeProfiles()).recommend(station(20), AT, 30, guard)['collectable'], 2)

    def test_shortage_alert_vetoes_collection(self):
        result = DemandPolicy(FakeProfiles()).recommend(station(20), AT, 60, {'riskAlert30': True})
        self.assertEqual(result['collectable'], 0)
        self.assertEqual(result['pickupGuard'], 'stock_shortage_alert_no_pickup')

    def test_unavailable_stock_model_does_not_override_valid_history(self):
        result = DemandPolicy(FakeProfiles()).recommend(station(20), AT, 30,
                    {'forecast30': 0, 'modelStatus': 'unavailable'})
        self.assertEqual(result['collectable'], 2)

    def test_pooled_profile_can_recommend_but_never_supply(self):
        result = DemandPolicy(FakeProfiles(level='same_day_type')).recommend(station(30), AT, 30)
        self.assertEqual(result['status'], 'limited')
        self.assertEqual(result['targetStock'], 16)
        self.assertEqual(result['collectable'], 0)

    def test_missing_or_invalid_samples_are_not_zero_demand(self):
        result = DemandPolicy(FakeProfiles(status='unavailable')).recommend(station(0), AT, 30)
        self.assertEqual(result['status'], 'unavailable')
        self.assertIsNone(result['targetStock'])
        for samples in ([1]*11, [1]*19+[float('nan')], [1]*19+[-1]):
            with self.subTest(samples=samples):
                result = DemandPolicy(FakeProfiles(samples)).recommend(station(0), AT, 30)
                self.assertEqual(result['status'], 'unavailable')
                self.assertIsNone(result['replenish'])

    def test_invalid_current_stock_cannot_produce_collection(self):
        for value in (-1, True, 3.5):
            with self.subTest(stock=value):
                self.assertEqual(DemandPolicy(FakeProfiles()).recommend(station(value), AT, 30)['collectable'], 0)

    def test_apply_is_immutable_and_preserves_actual_stock(self):
        p, m = packet(3), model(3)
        before_p, before_m = copy.deepcopy(p), copy.deepcopy(m)
        profiles = FakeProfiles()
        result = DemandPolicy(profiles).apply(p, m, now=AT)
        self.assertEqual(p, before_p)
        self.assertEqual(m, before_m)
        self.assertEqual(result['stations'][0]['stockNow'], 3)
        self.assertEqual(result['stations'][0]['demand30']['horizonMinutes'], 30)
        self.assertEqual(result['stations'][0]['demand60']['horizonMinutes'], 60)
        self.assertEqual([call[2] for call in profiles.calls], [30, 60])
        self.assertEqual(result['demandPolicy']['referenceEnd'], '2026-03-31')

    def test_stale_future_or_naive_receipt_has_no_proposals(self):
        for now, received in [(AT+timedelta(seconds=181), AT),
                              (AT-timedelta(seconds=31), AT),
                              (AT, AT.replace(tzinfo=None))]:
            p = packet()
            p['receivedAt'] = received.isoformat()
            profiles = FakeProfiles()
            result = DemandPolicy(profiles).apply(p, model(), now=now)
            self.assertEqual(result['demandPolicy']['status'], 'unavailable')
            self.assertEqual(result['stations'][0]['demand30']['reason'], 'stale_stock')
            self.assertEqual(profiles.calls, [])

    def test_mismatched_model_row_is_not_relabelled_as_current(self):
        for field, value in [('asOf', (AT-timedelta(minutes=1)).isoformat()), ('stockNow', 999)]:
            m = model()
            m['stations'][0][field] = value
            result = DemandPolicy(FakeProfiles()).apply(packet(), m, now=AT)
            row = result['stations'][0]
            self.assertIsNone(row.get('forecast30'))
            self.assertEqual(row['modelStatus'], 'unavailable')
            self.assertEqual(row['demand30']['status'], 'ready')

    def test_mismatched_global_model_time_or_absent_row_keeps_statistics_only(self):
        outdated = model()
        outdated['asOf'] = (AT-timedelta(minutes=5)).isoformat()
        absent = model()
        absent['stations'] = []
        for source in (outdated, absent):
            with self.subTest(source=source):
                row = DemandPolicy(FakeProfiles()).apply(packet(), source, now=AT)['stations'][0]
                self.assertEqual(row['stockNow'], 3)
                self.assertEqual(row['asOf'], AT.isoformat())
                self.assertIsNone(row['forecast30'])
                self.assertIsNone(row['riskAlert60'])
                self.assertEqual(row['modelStatus'], 'unavailable')
                self.assertEqual(row['demand60']['targetStock'], 16)

    def test_artifact_error_is_explained_without_details(self):
        with patch('backend.demand_policy._policy', None), patch('backend.demand_policy.DemandPolicy', side_effect=RuntimeError('secret/path')):
            result = attach_demand(packet(), model())
        self.assertEqual(result['demandPolicy']['status'], 'unavailable')
        self.assertNotIn('secret', repr(result))


class ActualProfileIntegrationTests(unittest.TestCase):
    def test_saved_profile_supports_live_station_ids_and_conservative_windows(self):
        from backend.demand_profiles import DemandProfiles
        profiles = DemandProfiles()
        policy = DemandPolicy(profiles)
        for horizon in (30, 60):
            result = policy.recommend(station(3, 'ST0003'), AT+timedelta(minutes=7), horizon)
            self.assertIn(result['status'], ('ready', 'limited'))
            self.assertEqual(result['horizonMinutes'], horizon)
            self.assertEqual(result['profileWindowMinutes'], horizon+30)
            self.assertGreaterEqual(result['sampleCount'], 12)
            self.assertEqual(result['referenceEnd'], '2026-03-31')
            for field in ('expectedRentals', 'expectedReturns', 'priorityScore'):
                self.assertTrue(math.isfinite(result[field]))
        missing_station = policy.recommend(station(3, 'ST999999'), AT, 30)
        self.assertEqual(missing_station['status'], 'unavailable')
        self.assertEqual(missing_station['collectable'], 0)


if __name__ == '__main__':
    unittest.main()
