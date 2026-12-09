from datetime import datetime, timedelta
from email.message import Message
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

from backend.developer_console import _key_information
from backend.live_archive import StockHistory
from backend.quota_policy import KST, QuotaPolicy
from backend.serve import DeveloperHandler, Handler


class DeveloperConsoleTests(TestCase):
    def test_public_and_forwarded_handlers_allow_only_read_access(self):
        for cls, forwarded in ((Handler, None), (DeveloperHandler, '203.0.113.5')):
            with self.subTest(handler=cls):
                handler = self.handler(cls, forwarded=forwarded)
                with patch('backend.developer_console.developer_status') as status, \
                     patch('backend.developer_console.snapshot_page') as snapshots:
                    handler.path = '/api/developer/status'
                    handler.do_GET()
                    status.assert_called_once_with(can_edit=False)
                    self.assertEqual(handler.json.call_args.args[0], 200)
                    handler.path = '/api/developer/snapshots?kind=stock'
                    handler.do_GET()
                    snapshots.assert_called_once_with('stock', None)
                    self.assertEqual(handler.json.call_args.args[0], 200)
                handler.path = '/api/developer/settings'
                handler.do_POST()
                self.assertEqual(handler.json.call_args.args[0], 403)

    def test_settings_require_the_developer_page_origin(self):
        handler = self.handler(DeveloperHandler)
        handler.path = '/api/developer/settings'
        handler.headers['Origin'] = 'http://localhost:8766'
        handler.do_POST()
        self.assertEqual(handler.json.call_args.args[0], 403)
        handler.headers.replace_header('Origin', 'http://localhost:8767')
        payload = b'{"retryMinutes":30,"maxRetries":2}'
        handler.headers['Content-Type'] = 'application/json'
        handler.headers['Content-Length'] = str(len(payload))
        handler.rfile = BytesIO(payload)
        with patch('backend.api_client.station_quota') as quota:
            quota.update.return_value = {'retryMinutes': 30, 'maxRetries': 2}
            handler.do_POST()
            quota.update.assert_called_once_with({'retryMinutes': 30, 'maxRetries': 2})
            self.assertEqual(handler.json.call_args.args[0], 200)

    def test_credential_status_returns_only_a_masked_suffix(self):
        key = 'test-key-identifier-ABCD'
        with patch.dict('os.environ', {'TASHU_API_KEY': key}):
            info = _key_information('TASHU_API_KEY', lambda: key, show_details=True)
            public = _key_information('TASHU_API_KEY', lambda: key, show_details=False)
        self.assertEqual(info, {'configured': True, 'masked': '••••••••ABCD', 'source': '환경 변수'})
        self.assertNotIn(key, repr(info))
        self.assertEqual(public, {'configured': True})

    def test_snapshot_pagination_is_stable_while_new_receipts_arrive(self):
        now = datetime(2026, 11, 19, 10, tzinfo=KST)
        with TemporaryDirectory() as folder:
            history = StockHistory(Path(folder) / 'history.sqlite')
            for offset in (0, 1, 2):
                self.append_stock(history, now + timedelta(minutes=offset))
            first = history.snapshot_page('stock', limit=2)
            self.assertTrue(first['nextBefore'])
            self.assertTrue(first['items'][0]['exportedAt'])
            self.append_stock(history, now + timedelta(minutes=3))
            second = history.snapshot_page('stock', first['nextBefore'], limit=2)
        self.assertEqual(len(second['items']), 1)
        self.assertEqual(datetime.fromisoformat(second['items'][0]['receivedAt']), now)
        self.assertIsNone(second['nextBefore'])

    def test_quota_settings_and_retry_count_survive_restart(self):
        now = datetime(2026, 11, 19, 10, tzinfo=KST)
        clock = Mock(return_value=now.timestamp())
        with TemporaryDirectory() as folder:
            path = Path(folder) / 'quota.json'
            quota = QuotaPolicy(path, clock=clock)
            quota.update({'retryMinutes': 2, 'maxRetries': 1})
            quota.reached_limit()
            self.assertFalse(quota.allow_request())
            clock.return_value += 120
            self.assertTrue(quota.allow_request())
            quota.reached_limit()
            restored = QuotaPolicy(path, clock=clock)
            self.assertEqual(restored.status()['retryMinutes'], 2)
            self.assertEqual(restored.status()['retryCount'], 1)
            self.assertTrue(restored.status()['pausedForDay'])
            self.assertFalse(restored.allow_request())
            clock.return_value += 86400
            self.assertTrue(restored.allow_request())
            self.assertEqual(restored.status()['retryCount'], 0)

    @staticmethod
    def append_stock(history, instant):
        history.append({'receivedAt': instant.isoformat(), 'stations': [{'id': 'ST1', 'stock': 0}]})

    @staticmethod
    def handler(cls, forwarded=None):
        node = cls.__new__(cls)
        node.json = Mock()
        node.connection = Mock()
        node.client_address = ('127.0.0.1', 45231)
        node.headers = Message()
        node.headers['Host'] = 'localhost:8767'
        if forwarded:
            node.headers['X-Forwarded-For'] = forwarded
        return node
