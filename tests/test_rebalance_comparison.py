import unittest

import numpy as np
import pandas as pd

from modeling.evaluate_rebalance import Limits, initial_stock, plan_route, policy_targets, simulate


class RebalanceComparisonTests(unittest.TestCase):
    def test_guarded_policy_is_opt_in_and_preserves_existing_quantity_policies(self):
        frame = pd.DataFrame({'baseline_q80': [1, 3, 2], 'baseline_q90': [4, 3, 2],
                              'model_q80': [2, 3, 5], 'model_q90': [1, 2, 4]})
        original = frame.copy(deep=True)
        legacy = policy_targets(frame)
        guarded = policy_targets(frame, include_guarded=True)
        self.assertEqual(list(legacy), ['fixed6', 'historical_q80', 'context_model_q80'])
        for name, (target, reserve) in legacy.items():
            np.testing.assert_array_equal(target, guarded[name][0])
            np.testing.assert_array_equal(reserve, guarded[name][1])
        np.testing.assert_array_equal(guarded['context_model_guarded_q80'][0], [2, 3, 5])
        np.testing.assert_array_equal(guarded['context_model_guarded_q80'][1], [4, 3, 5])
        pd.testing.assert_frame_equal(frame, original)

    def test_guarded_reserve_reduces_pickup_without_adding_bikes(self):
        frame = pd.DataFrame({'baseline_q80': [1, 3], 'baseline_q90': [4, 3],
                              'model_q80': [2, 3], 'model_q90': [1, 2]})
        policies = policy_targets(frame, include_guarded=True)
        distances = np.array([[0, .1], [.1, 0]])
        legacy = plan_route([6, 0], *policies['context_model_q80'], distances, 30, 0)
        guarded = plan_route([6, 0], *policies['context_model_guarded_q80'], distances, 30, 0)
        before = simulate([6, 0], [], legacy, 30)
        after = simulate([6, 0], [], guarded, 30)
        self.assertEqual(before['picked_up_bikes'], 3)
        self.assertEqual(after['picked_up_bikes'], 2)
        self.assertEqual(after['final_station_bikes'] + after['final_truck_bikes'], 6)
        self.assertTrue(after['bike_conservation_ok'])

    def test_same_clock_and_budget_produce_identical_initial_inventory(self):
        a = initial_stock(40, 2, '2026-03-01T08:00')
        b = initial_stock(40, 2, '2026-03-01T08:00')
        np.testing.assert_array_equal(a, b)
        self.assertEqual(int(a.sum()), 80)
        self.assertTrue((a >= 0).all())

    def test_plan_respects_capacity_reserve_and_full_service_deadline(self):
        initial = np.array([10, 0, 0])
        d = np.array([[0, .1, .2], [.1, 0, .1], [.2, .1, 0]])
        limits = Limits(capacity=4, stop_minutes=2, recipients=2)
        plan = plan_route(initial, [3, 7, 4], [3, 7, 4], d, 30, 0, limits)
        self.assertTrue(plan['steps'])
        for step in plan['steps']:
            self.assertGreaterEqual(step['planned_load'], 0)
            self.assertLessEqual(step['planned_load'], 4)
            self.assertLessEqual(step['completed_minute'], 30)
        removed = sum(s['quantity'] for s in plan['steps'] if s['kind'] == 'pickup')
        self.assertLessEqual(removed, 7)
        impossible = plan_route(initial, [3, 7, 4], [3, 7, 4], d, 3, 0, limits)
        self.assertEqual(impossible['steps'], [])

    def test_unserved_rental_does_not_generate_a_phantom_return(self):
        plan = {'steps': [], 'reserves': np.array([0, 0]), 'distance_km': 0, 'planned_minutes': 0}
        result = simulate([0, 0], [(1, 1, 0, 2, 1)], plan, 30)
        self.assertEqual(result['unmet_requests'], 1)
        self.assertEqual(result['final_station_bikes'], 0)
        self.assertEqual(result['final_transit_bikes'], 0)
        self.assertTrue(result['bike_conservation_ok'])

    def test_incoming_and_outgoing_trips_are_accounted_at_boundary(self):
        plan = {'steps': [], 'reserves': np.array([0, 0]), 'distance_km': 0, 'planned_minutes': 0}
        # The incoming trip was already underway; then one bike exits the network.
        result = simulate([0, 0], [(1, -5, -1, 2, 0), (2, 3, 0, 6, -1)], plan, 30)
        self.assertEqual(result['incoming_bikes'], 1)
        self.assertEqual(result['outbound_bikes'], 1)
        self.assertEqual(result['fulfilled_requests'], 1)
        self.assertTrue(result['bike_conservation_ok'])

    def test_truck_execution_clips_pickup_after_observed_demand(self):
        plan = {'steps': [{'kind': 'pickup', 'station': 0, 'quantity': 3, 'completed_minute': 5},
                          {'kind': 'dropoff', 'station': 1, 'quantity': 3, 'completed_minute': 10}],
                'reserves': np.array([1, 0]), 'distance_km': .2, 'planned_minutes': 10}
        requests = [(1, 1, 0, 40, 1), (2, 2, 0, 40, 1), (3, 11, 1, 40, 0)]
        result = simulate([4, 0], requests, plan, 30)
        self.assertEqual(result['picked_up_bikes'], 1)
        self.assertEqual(result['delivered_bikes'], 1)
        self.assertEqual(result['clipped_pickups'], 1)
        self.assertEqual(result['fulfilled_requests'], 3)
        self.assertTrue(result['bike_conservation_ok'])

    def test_future_trace_cannot_change_plan(self):
        # Planning has no trace parameter; these counterfactual traces share one plan.
        d = np.array([[0, .1], [.1, 0]])
        p1 = plan_route([5, 0], [1, 3], [1, 3], d, 30, 0)
        p2 = plan_route([5, 0], [1, 3], [1, 3], d, 30, 0)
        self.assertEqual(p1['steps'], p2['steps'])
        a = simulate([5, 0], [(1, 1, 1, 20, 0)], p1, 30)
        b = simulate([5, 0], [(1, 15, 1, 20, 0)], p2, 30)
        self.assertNotEqual(a['unmet_requests'], b['unmet_requests'])

    def test_limited_profiles_are_not_used_as_donors(self):
        d = np.array([[0, .1], [.1, 0]])
        plan = plan_route([8, 0], [1, 3], [1, 3], d, 30, 0,
                          donor_allowed=[False, True])
        self.assertEqual(plan['steps'], [])

    def test_fixed_six_can_source_above_its_three_bike_reserve(self):
        d = np.array([[0, .1], [.1, 0]])
        plan = plan_route([5, 0], [6, 6], [3, 3], d, 30, 0,
                          limits=Limits(recipients=1))
        pickups = [s for s in plan['steps'] if s['kind']=='pickup']
        self.assertEqual(sum(s['quantity'] for s in pickups), 2)

    def test_late_action_rejected_and_same_second_rental_is_conservative(self):
        p = {'steps': [{'kind': 'dropoff', 'station': 0, 'quantity': 1, 'completed_minute': 31}],
             'reserves': np.array([0]), 'distance_km': 0, 'planned_minutes': 31}
        with self.assertRaises(ValueError):
            simulate([0], [], p, 30)
        p['steps'] = []
        result = simulate([0], [(1, -1, -1, 2, 0), (2, 2, 0, 5, -1)], p, 30)
        self.assertEqual(result['unmet_requests'], 1)


if __name__ == '__main__':
    unittest.main()
