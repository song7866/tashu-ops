import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from backend.live_collector import LiveCollector


class CollectorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.history = Mock()
        self.history.path = Path(self.tmp.name) / 'history.sqlite'
        self.history.status.return_value = {'retention': 'append_only', 'pendingExports': 0}

    def tearDown(self):
        self.tmp.cleanup()

    def test_stock_failure_does_not_drop_weather_and_errors_are_safe(self):
        service = LiveCollector(self.history, Mock(side_effect=RuntimeError('secret-key-url')),
                                Mock(return_value={'status': 'live'}))
        state = service.collect_once()
        self.history.append_weather.assert_called_once()
        self.assertEqual(state['weather']['status'], 'ok')
        self.assertEqual(state['stock']['status'], 'error')
        self.assertNotIn('secret-key', service.state_path.read_text())

    def test_weather_failure_does_not_drop_stock(self):
        service = LiveCollector(self.history, Mock(return_value={'stations': []}),
                                Mock(side_effect=RuntimeError('private-key')))
        state = service.collect_once()
        self.history.append.assert_called_once()
        self.assertEqual(state['stock']['status'], 'ok')
        self.assertEqual(state['weather']['status'], 'error')

    def test_unavailable_weather_is_not_reported_as_success(self):
        service = LiveCollector(self.history, Mock(return_value={}),
                                Mock(return_value={'status': 'unavailable'}))
        self.assertEqual(service.collect_once()['weather']['status'], 'unavailable')

    def test_start_is_idempotent_and_can_be_stopped(self):
        service = LiveCollector(self.history, Mock(return_value={}),
                                Mock(return_value={'status': 'live'}), interval=3600)
        first = service.start()
        try:
            self.assertIs(service.start(), first)
            self.assertTrue(first.is_alive())
        finally:
            service.stop()
        self.assertFalse(first.is_alive())

    def test_gt_export_is_periodic_and_does_not_retrain(self):
        export = Mock(return_value={'rows': 5, 'valid_stock30_rows': 3, 'valid_stock60_rows': 2})
        service = LiveCollector(self.history, Mock(return_value={}),
                                Mock(return_value={'status': 'live'}), gt_export=export)
        service.collect_once()
        state = service.collect_once()
        export.assert_called_once()
        self.assertEqual(state['groundTruth']['validStock30Rows'], 3)

    def test_gt_failure_does_not_prevent_observation_capture(self):
        service = LiveCollector(self.history, Mock(return_value={}),
                                Mock(return_value={'status': 'live'}),
                                gt_export=Mock(side_effect=RuntimeError('secret-path')))
        state = service.collect_once()
        self.assertEqual(state['stock']['status'], 'ok')
        self.assertEqual(state['groundTruth']['error'], 'gt_export_failed')
        self.assertNotIn('secret-path', service.state_path.read_text())


if __name__ == '__main__':
    unittest.main()
