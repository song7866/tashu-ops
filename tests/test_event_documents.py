import unittest

from backend.event_documents import search_events


class EventDocumentsTests(unittest.TestCase):
    def test_search_places_kbo_schedule_and_source(self):
        result = search_events({'date': '2026-03-12', 'q': '한화 삼성', 'lat': '36.3163', 'lng': '127.4311'})
        self.assertEqual(result['total'], 1)
        self.assertEqual(result['radiusKm'], 1.0)
        event = result['events'][0]
        self.assertEqual((event['startTime'], event['endTime'], event['timePrecision']), ('13:00', '16:25', 'time'))
        self.assertIn('koreabaseball.com', event['sourceUrl'])
        self.assertIn('11,481명', event['text'])
        distant = search_events({'date': '2026-03-12', 'q': '한화 삼성', 'lat': '36.36', 'lng': '127.34'})
        self.assertEqual(distant['events'], [])

    def test_time_filter_uses_korean_time_and_half_open_intervals(self):
        params = {'q': '한화 삼성', 'from': '2026-03-12T04:00:00Z', 'to': '2026-03-12T04:30:00Z'}
        self.assertEqual(search_events(params)['total'], 1)
        params.update({'from': '2026-03-12T07:25:00Z', 'to': '2026-03-12T08:00:00Z'})
        self.assertEqual(search_events(params)['total'], 0)

    def test_festivals_respect_recurrence_and_date_only(self):
        self.assertEqual(search_events({'date': '2026-11-18', 'q': '토토즐'})['events'], [])
        event = search_events({'date': '2026-11-20', 'q': '토토즐'})['events'][0]
        self.assertEqual((event['startTime'], event['endTime']), ('18:00', '22:00'))
        self.assertEqual(search_events({'date': '2026-09-25', 'q': '토토즐 푸드페스타'})['events'], [])
        festival = search_events({'date': '2026-12-04', 'q': '크리스마스'})['events'][0]
        self.assertEqual(festival['timePrecision'], 'date')
        self.assertIsNone(festival['startTime'])

    def test_cancelled_and_reference_records_are_not_events(self):
        self.assertEqual(search_events({'date': '2026-08-07', 'q': '0시 축제'})['events'], [])
        self.assertEqual(search_events({'date': '2026-05-20', 'q': '한화 롯데'})['events'], [])
        self.assertEqual(search_events({'date': '2027-03-12', 'q': '한화'})['events'], [])

    def test_simulated_schedule_is_opt_in_and_has_no_official_citation(self):
        params = {'date': '2026-12-12', 'q': '한화 보문', 'lat': '36.3163', 'lng': '127.4311'}
        self.assertEqual(search_events(params)['events'], [])
        results = search_events({**params, 'include_simulated': '1'})['events']
        self.assertEqual(len(results), 1)
        event = results[0]
        self.assertTrue(event['simulated'])
        self.assertIsNone(event['sourceUrl'])
        self.assertEqual(event['startTime'], '16:00')

    def test_monthly_search_covers_the_entire_month_and_returns_all_matches(self):
        august = search_events({'month': '2026-08'})
        events = august['events']
        self.assertGreater(len(events), 12)
        self.assertEqual(len(events), august['total'])
        dates = [event['date'] for event in events]
        self.assertEqual(dates, sorted(dates))
        self.assertTrue(all(day.startswith('2026-08-') for day in dates))
        self.assertEqual(search_events({'month': '2028-02'})['to'], '2028-03-01T00:00:00+09:00')

    def test_monthly_search_preserves_simulation_opt_in(self):
        params = {'month': '2026-12', 'q': '보문 레이븐스'}
        self.assertEqual(search_events(params)['events'], [])
        demo = search_events({**params, 'include_simulated': '1'})
        self.assertEqual(demo['to'], '2027-01-01T00:00:00+09:00')
        self.assertEqual([event['date'] for event in demo['events']], ['2026-12-12', '2026-12-27'])

    def test_invalid_filters_are_rejected(self):
        for params in ({'date': 'invalid'}, {'lat': '36'}, {'lat': 'nan', 'lng': '127'},
                       {'month': '2026-2'}, {'month': '2026-13'}, {'month': '9999-12'},
                       {'month': '2026-02', 'date': '2026-02-01'},
                       {'from': '2026-03-12T13:00', 'to': '2026-03-12T14:00'},
                       {'from': '2026-03-12T13:00+09:00', 'to': '2026-03-20T13:00+09:00'}):
            with self.subTest(params=params), self.assertRaises(ValueError):
                search_events(params)
