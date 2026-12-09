import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend import api_client
from backend.weather_client import read_weather_key


class APIKeyTests(unittest.TestCase):
    def read_file_text(self, text):
        result = subprocess.CompletedProcess([], 0, stdout=text, stderr='')
        with patch.dict(os.environ, {'TASHU_API_KEY': ''}), \
             patch.object(Path, 'is_file', return_value=True), \
             patch.object(api_client.subprocess, 'run', return_value=result):
            return api_client.read_key()

    def test_shared_file_selects_tashu_not_last_weather_key(self):
        self.assertEqual(self.read_file_text(
            '타슈 openapi key : fake-tashu-key\n\n기상청 단기예보 키 : fake-weather-key'),
            'fake-tashu-key')

    def test_english_label_and_fullwidth_colon(self):
        self.assertEqual(self.read_file_text(
            'weather: fake-weather-key\nTASHU API KEY： "fake-tashu-key"'),
            'fake-tashu-key')

    def test_key_can_follow_label_on_next_line(self):
        self.assertEqual(self.read_file_text(
            '타슈 API 키:\nfake-tashu-key\n기상청 API 키: fake-weather-key'),
            'fake-tashu-key')

    def test_single_unlabelled_key_stays_supported(self):
        self.assertEqual(self.read_file_text('  fake-tashu-key\n'), 'fake-tashu-key')

    def test_missing_tashu_label_does_not_use_weather_key(self):
        with self.assertRaises(api_client.APIError):
            self.read_file_text('기상청 단기예보 키: fake-weather-key')

    def test_multiple_unlabelled_or_conflicting_keys_are_rejected(self):
        for text in ('fake-first-key\nfake-second-key',
                     '타슈: fake-first-key\n타슈: fake-second-key'):
            with self.subTest(text=text), self.assertRaises(api_client.APIError):
                self.read_file_text(text)

    def test_environment_override_does_not_read_file(self):
        with patch.dict(os.environ, {'TASHU_API_KEY': 'fake-env-tashu-key'}), \
             patch.object(api_client.subprocess, 'run') as read:
            self.assertEqual(api_client.read_key(), 'fake-env-tashu-key')
            read.assert_not_called()

    def test_systemd_credentials_are_read_without_the_local_rtf(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {
            'CREDENTIALS_DIRECTORY': folder, 'TASHU_API_KEY': '', 'KMA_API_KEY': '',
        }):
            Path(folder, 'TASHU_API_KEY').write_text('fake-systemd-tashu-key\n', encoding='ascii')
            Path(folder, 'KMA_API_KEY').write_text('fake-systemd-kma-key\n', encoding='ascii')
            self.assertEqual(api_client.read_key(), 'fake-systemd-tashu-key')
            self.assertEqual(read_weather_key(), 'fake-systemd-kma-key')


if __name__ == '__main__':
    unittest.main()
