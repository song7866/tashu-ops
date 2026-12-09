import json
from io import BytesIO
import unittest
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from urllib.error import HTTPError
from unittest.mock import Mock, patch
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend import api_client
from backend.live_archive import StockHistory
from backend.paths import FRONTEND_ROOT
from backend.quota_policy import DEFAULT_SETTINGS, QuotaPolicy
from backend.serve import PUBLIC, station_display


class APIContractTests(unittest.TestCase):
    def setUp(self):
        api_client._cache.clear()
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.quota_clock = Mock(return_value=1_800_000_000)
        policy = patch.object(api_client, 'station_quota',
                              QuotaPolicy(Path(temporary.name) / 'quota.json', clock=self.quota_clock))
        policy.start()
        self.addCleanup(policy.stop)

    def test_normalization_no_invented_forecast(self):
        raw = {'count':1,'next':None,'results':[{'id':'ST1','name':'대여소','address':'대전광역시 유성구 궁동','x_pos':'36.36','y_pos':'127.34','parking_count':0}]}
        with patch.object(api_client,'read_key',return_value='unit-test-key'), patch.object(api_client,'get_json',return_value=raw) as get:
            a=api_client.stations();b=api_client.stations()
        self.assertEqual(get.call_count,1)
        self.assertTrue(b['cached'])
        self.assertEqual(a['stations'][0]['district'],'유성구')
        self.assertEqual(a['stations'][0]['stock'],0)
        self.assertIsNone(a['stations'][0]['forecast30'])
        self.assertIsNone(a['stations'][0]['observedAt'])

    def test_secret_files_never_public(self):
        for name in ('APIKEY.rtf','.env','api_client.py','serve.py','docs/INTEGRATION.md'):
            self.assertNotIn(name,PUBLIC)

    def test_public_files_are_available_from_frontend_directory(self):
        for name in PUBLIC:
            with self.subTest(name=name):
                self.assertTrue((FRONTEND_ROOT / name).is_file())

    def test_provider_daily_limit_is_recognized_and_throttled(self):
        body = '{"message": "일일 호출 제한 수를 초과하였습니다."}'.encode()
        error = HTTPError(api_client.TASHU_URL, 400, 'Bad Request', {}, BytesIO(body))
        raw = {'results': [{'id': 'ST1', 'name': '대여소', 'x_pos': 36.36, 'y_pos': 127.34, 'parking_count': 0}]}
        with patch.object(api_client, 'read_key', return_value='unit-test-key'), \
             patch.object(api_client.urllib.request, 'build_opener') as opener:
            opener.return_value.open.side_effect = error
            for _ in range(3):
                with self.assertRaisesRegex(api_client.StationDailyLimitError, '일일 호출 한도'):
                    api_client.stations()
            self.assertEqual(opener.return_value.open.call_count, 1)
            self.quota_clock.return_value += DEFAULT_SETTINGS['retryMinutes'] * 60
            opener.return_value.open.side_effect = None
            opener.return_value.open.return_value = BytesIO(json.dumps(raw).encode())
            self.assertEqual(api_client.stations()['dataMode'], 'live')
            self.assertEqual(opener.return_value.open.call_count, 2)

    def test_dashboard_falls_back_to_original_archive_receipt_only_for_quota(self):
        at = datetime(2026, 11, 18, 12, 14, tzinfo=timezone.utc).isoformat()
        with TemporaryDirectory() as folder:
            history = StockHistory(Path(folder) / 'history.sqlite')
            quota = api_client.StationDailyLimitError('타슈 API의 일일 호출 한도를 초과했습니다.')
            with patch('backend.serve.stations', side_effect=quota), \
                 patch('backend.model_runtime.runtime', return_value=SimpleNamespace(history=history)):
                with self.assertRaises(api_client.StationDailyLimitError):
                    station_display()
                history.append({'receivedAt': at, 'stations': [
                    {'id': 'ST1', 'name': '대전역', 'stock': 0, 'lat': 36.33, 'lng': 127.43},
                ]})
                result = station_display()
            self.assertEqual(result['dataMode'], 'snapshot')
            self.assertEqual(result['receivedAt'], at)
            self.assertEqual((result['stations'][0]['name'], result['stations'][0]['stock']), ('대전역', 0))
            self.assertEqual(history.status()['stock']['count'], 1)
        with patch('backend.serve.stations', side_effect=api_client.APIError('다른 오류')):
            with self.assertRaisesRegex(api_client.APIError, '다른 오류'):
                station_display()

    def test_route_rejects_outside_coordinates_and_urls(self):
        for points in ('http://example.com','0,0;1,1','NaN,36;127,36','127,36'):
            with self.assertRaises(api_client.APIError):
                api_client.route(points)

    def test_route_legs_and_no_traffic_claim(self):
        raw={'code':'Ok','routes':[{'distance':1000,'duration':120,'geometry':{'type':'LineString','coordinates':[[127.4,36.3],[127.3,36.4]]},'legs':[{'distance':1000,'duration':120}]}]}
        with patch.object(api_client,'get_json',return_value=raw):
            result=api_client.route('127.4,36.3;127.3,36.4')
        self.assertFalse(result['trafficAware'])
        self.assertEqual(result['legs'][0]['durationSeconds'],120)


if __name__=='__main__':
    unittest.main()
