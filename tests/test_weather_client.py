import os
import subprocess
import sys
import unittest
import urllib.parse
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend import weather_client as weather


def response(values=None, code='00', date='20261117', hour='1100'):
    values = values if values is not None else {'T1H': '12.1', 'REH': '72', 'WSD': '2.4', 'RN1': '0', 'PTY': '0'}
    return {'response': {'header': {'resultCode': code}, 'body': {'items': {'item': [
        {'baseDate': date, 'baseTime': hour, 'category': key, 'obsrValue': value}
        for key, value in values.items()
    ]}}}}


class WeatherKeyTests(unittest.TestCase):
    def file_key(self, text):
        result = subprocess.CompletedProcess([], 0, stdout=text, stderr='')
        with patch.dict(os.environ, {'KMA_API_KEY': ''}), \
             patch.object(Path, 'is_file', return_value=True), \
             patch.object(weather.subprocess, 'run', return_value=result):
            return weather.read_weather_key()

    def test_shared_file_uses_weather_label_not_tashu(self):
        self.assertEqual(self.file_key('타슈 openapi key : fake-tashu-key\n기상청 단기예보 키 : fake-weather-key'), 'fake-weather-key')

    def test_following_line_and_fullwidth_colon(self):
        self.assertEqual(self.file_key('기상청 단기예보 키：\n"fake-weather-key"\n타슈: fake-tashu-key'), 'fake-weather-key')

    def test_missing_and_conflicting_weather_labels_fail_closed(self):
        for text in ('타슈: fake-tashu-key', 'fake-unlabelled-key', '기상청: fake-one-key\nweather: fake-two-key'):
            with self.subTest(text=text), self.assertRaises(weather.WeatherError):
                self.file_key(text)

    def test_environment_precedence_and_encoded_key(self):
        with patch.dict(os.environ, {'KMA_API_KEY': 'fake%2Bweather%2Fkey%3D'}), \
             patch.object(weather.subprocess, 'run') as read:
            self.assertEqual(weather.read_weather_key(), 'fake+weather/key=')
            read.assert_not_called()


class WeatherClientTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 11, 17, 12, 25, tzinfo=weather.KST)
        self.tick = 100
        self.calls = []

    def client(self, transport=None):
        def default_transport(url):
            self.calls.append(url)
            return response()
        return weather.WeatherClient(
            transport=transport or default_transport, now=lambda: self.now,
            monotonic=lambda: self.tick, key_reader=lambda: 'fake+weather/key=',
        )

    def test_query_values_provenance_and_observation_lag(self):
        data = self.client().current()
        query = urllib.parse.parse_qs(urllib.parse.urlsplit(self.calls[0]).query)
        self.assertEqual(query['serviceKey'], ['fake+weather/key='])
        self.assertEqual(query['base_date'], ['20261117'])
        self.assertEqual(query['base_time'], ['1100'])
        self.assertEqual(query['nx'], ['67'])
        self.assertEqual(query['ny'], ['100'])
        self.assertEqual(data['status'], 'live')
        self.assertEqual(data['temperature'], 12.1)
        self.assertEqual(data['rainMm'], 0)
        self.assertEqual(data['precipitationType'], 0)
        self.assertIsNone(data['snowDepthCm'])
        self.assertFalse(data['historicalSourceEquivalent'])
        self.assertEqual(data['observedAt'], '2026-11-17T11:00:00+09:00')
        self.assertLessEqual(datetime.fromisoformat(data['modelAvailableAt']), self.now)
        self.assertNotIn('serviceKey', data['sourceUrl'])

    def test_midnight_uses_previous_date(self):
        self.now = datetime(2026, 11, 17, 0, 5, tzinfo=weather.KST)
        def transport(url):
            self.calls.append(url)
            return response(date='20261116', hour='2300')
        data = self.client(transport).current()
        query = urllib.parse.parse_qs(urllib.parse.urlsplit(self.calls[0]).query)
        self.assertEqual(query['base_date'], ['20261116'])
        self.assertEqual(query['base_time'], ['2300'])
        self.assertEqual(data['observedAt'], '2026-11-16T23:00:00+09:00')

    def test_no_data_retries_previous_hour(self):
        def transport(url):
            self.calls.append(url)
            return response(code='03') if len(self.calls) == 1 else response(hour='1000')
        data = self.client(transport).current()
        self.assertEqual(len(self.calls), 2)
        self.assertEqual(data['status'], 'live')
        self.assertEqual(data['fallbackHours'], 1)
        self.assertEqual(data['observedAt'], '2026-11-17T10:00:00+09:00')

    def test_no_data_stops_after_three_queries_without_zeros(self):
        def transport(url):
            self.calls.append(url)
            return response(code='03')
        data = self.client(transport).current()
        self.assertEqual(len(self.calls), 3)
        self.assertEqual(data['status'], 'unavailable')
        self.assertIsNone(data['observedAt'])
        for field in weather.CORE_FIELDS:
            self.assertIsNone(data[field])

    def test_missing_invalid_and_sentinel_values_are_not_zero(self):
        data = self.client(lambda url: response({'T1H': '-2.3', 'REH': '-99', 'RN1': '-999', 'WSD': 'NaN', 'PTY': '1.5'})).current()
        self.assertEqual(data['temperature'], -2.3)
        for field in ('humidity', 'rainMm', 'windMs', 'precipitationType'):
            self.assertIsNone(data[field])
        self.assertEqual(len(data['missingFields']), 4)

    def test_auth_error_does_not_retry_or_expose_upstream_message(self):
        def transport(url):
            self.calls.append(url)
            return {'response': {'header': {'resultCode': '30', 'resultMsg': url}}}
        data = self.client(transport).current()
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(data['status'], 'unavailable')
        self.assertNotIn('fake', str(data))
        self.assertNotIn('serviceKey', str(data))

    def test_transport_error_does_not_expose_url_or_key(self):
        def transport(url):
            raise OSError('request failed: ' + url)
        data = self.client(transport).current()
        self.assertEqual(data['status'], 'unavailable')
        self.assertNotIn('fake', str(data))
        self.assertNotIn('serviceKey', str(data))

    def test_success_cache_isolated_expires_and_force_refreshes(self):
        client = self.client()
        first = client.current()
        first['grid']['nx'] = 1
        self.tick += 599
        cached = client.current()
        self.assertTrue(cached['cached'])
        self.assertEqual(cached['grid']['nx'], 67)
        self.assertEqual(len(self.calls), 1)
        self.tick += 1
        self.assertFalse(client.current()['cached'])
        self.assertEqual(len(self.calls), 2)
        client.current(force=True)
        self.assertEqual(len(self.calls), 3)

    def test_expired_success_is_not_returned_live_on_outage(self):
        client = self.client()
        self.assertEqual(client.current()['status'], 'live')
        self.tick += 601
        client.transport = lambda url: response(code='30')
        failed = client.current()
        self.assertEqual(failed['status'], 'unavailable')
        self.assertIsNone(failed['temperature'])

    def test_redirects_are_disabled(self):
        self.assertIsNone(weather.NoRedirect().redirect_request(None, None, 302, '', {}, 'https://example.com'))


if __name__ == '__main__':
    unittest.main()
