import csv
from contextlib import closing
from datetime import datetime, timedelta, timezone
import gzip
import hashlib
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest

from modeling.build_live_ground_truth import build_live_ground_truth, parse_boundary


KST = timezone(timedelta(hours=9))
BASE = int(datetime(2026, 11, 18, 10, 0, tzinfo=KST).timestamp())


class LiveGroundTruthTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.source = self.root / 'source.sqlite'
        self.output = self.root / 'gt'
        with closing(sqlite3.connect(self.source)) as db, db:
            db.execute('CREATE TABLE samples(epoch INTEGER PRIMARY KEY,payload TEXT NOT NULL)')

    def tearDown(self):
        self.tmp.cleanup()

    def insert(self, epoch, values):
        with closing(sqlite3.connect(self.source)) as db, db:
            db.execute('INSERT INTO samples VALUES (?,?)', (epoch, json.dumps(values)))

    def build(self, **kwargs):
        return build_live_ground_truth(self.source, self.output, **kwargs)

    def rows(self):
        result = []
        for path in sorted(self.output.rglob('*.csv.gz')):
            with gzip.open(path, 'rt', encoding='utf-8', newline='') as stream:
                result.extend(csv.DictReader(stream))
        return result

    def test_actual_receipts_zero_and_origin_station_universe(self):
        self.insert(BASE + 15, {'A': 5, 'B': 0})
        self.insert(BASE + 1815, {'A': 0, 'C': 9})
        self.insert(BASE + 3615, {'A': 7, 'B': 1, 'C': 8})
        self.build()
        first = {r['station_id']: r for r in self.rows() if int(r['base_epoch']) == BASE + 15}
        self.assertEqual(set(first), {'A', 'B'})
        self.assertEqual(first['A']['y_stock30'], '0')
        self.assertEqual(first['A']['valid_stock30'], '1')
        self.assertEqual(first['B']['y_stock30'], '')
        self.assertEqual(first['B']['valid_stock30'], '0')
        self.assertEqual(first['B']['label_time30'], '')
        self.assertEqual(first['B']['y_stock60'], '1')
        self.assertEqual(first['A']['base_delay_seconds'], '15')
        self.assertEqual(first['A']['base_time'], '2026-11-18T10:00:15+09:00')
        self.assertEqual(first['A']['label_time30'], '2026-11-18T10:30:15+09:00')

    def test_first_anchor_receipt_and_future_tolerance_inclusive(self):
        self.insert(BASE + 120, {'A': 3})
        self.insert(BASE + 125, {'A': 999})
        self.insert(BASE + 120 + 1800 - 1, {'A': 88})
        self.insert(BASE + 120 + 1800 + 120, {'A': 4})
        self.insert(BASE + 120 + 3600 + 121, {'A': 5})
        self.build()
        first = next(r for r in self.rows() if int(r['base_epoch']) == BASE + 120)
        self.assertEqual(first['stock_now'], '3')
        self.assertEqual(first['y_stock30'], '4')
        self.assertEqual(first['label_delay_seconds30'], '120')
        self.assertEqual(first['valid_stock60'], '0')

    def test_immature_and_early_future_remain_null(self):
        self.insert(BASE, {'A': 2})
        self.insert(BASE + 1799, {'A': 0})
        self.build()
        first = next(r for r in self.rows() if int(r['base_epoch']) == BASE)
        self.assertEqual(first['y_stock30'], '')
        self.assertEqual(first['y_stock60'], '')
        self.assertEqual(first['valid_stock30'], '0')

    def test_receipts_outside_anchor_tolerance_are_not_origins(self):
        self.insert(BASE + 121, {'A': 2})
        result = self.build()
        self.assertEqual(result['origins'], 0)
        self.assertEqual(result['rows'], 0)
        self.assertEqual(self.rows(), [])

    def test_weather_requires_actual_receipt_and_availability(self):
        self.insert(BASE, {'A': 2})
        with closing(sqlite3.connect(self.source)) as db, db:
            db.execute('''CREATE TABLE weather_samples(record_key TEXT PRIMARY KEY,
                observed_epoch REAL,received_epoch REAL,model_available_epoch REAL,payload TEXT)''')
            for key, observed, received, temp in [
                ('older', BASE-7200, BASE-100, 3),
                ('eligible', BASE-3600, BASE-10, 4),
                ('received_later', BASE-3600, BASE+1, 99),
                ('too_recent', BASE-60, BASE-1, 88),
            ]:
                payload = {'temperature': temp, 'rainMm': 0,
                           'observedAt': datetime.fromtimestamp(observed, KST).isoformat(),
                           'receivedAt': datetime.fromtimestamp(received, KST).isoformat()}
                db.execute('INSERT INTO weather_samples VALUES (?,?,?,?,?)',
                           (key, observed, received, observed+3600, json.dumps(payload)))
        result = self.build()
        first = self.rows()[0]
        self.assertEqual(first['temperature'], '4')
        self.assertEqual(first['rain_mm'], '0')
        self.assertEqual(first['weather_age_minutes'], '60.0')
        self.assertEqual(result['rows_with_weather'], 1)

    def test_repeated_export_deterministic_data_and_source_unchanged(self):
        self.insert(BASE, {'A': 0})
        self.insert(BASE + 1800, {'A': 8})
        before = hashlib.sha256(self.source.read_bytes()).hexdigest()
        self.build()
        exported = next(self.output.rglob('*.csv.gz'))
        content = exported.read_bytes()
        self.build()
        self.assertEqual(exported.read_bytes(), content)
        self.assertEqual(hashlib.sha256(self.source.read_bytes()).hexdigest(), before)

    def test_empty_archive_writes_valid_empty_manifest(self):
        result = self.build()
        self.assertEqual(result['source_receipt_count'], 0)
        self.assertEqual(result['partitions'], [])
        self.assertEqual(json.loads((self.output/'manifest.json').read_text())['rows'], 0)

    def test_boundary_dates_kst_and_naive_datetime_rejection(self):
        self.assertEqual(parse_boundary('2026-11-18'), BASE-36000)
        with self.assertRaises(ValueError):
            parse_boundary('2026-11-18T10:00:00')
        self.insert(BASE, {'A': 2})
        self.insert(BASE+1800, {'A': 3})
        self.build(start='2026-11-18T10:30:00+09:00', end='2026-11-18T11:00:00+09:00')
        self.assertEqual([int(r['base_epoch']) for r in self.rows()], [BASE+1800])

    def test_invalid_stock_is_not_silently_accepted(self):
        self.insert(BASE, {'A': True})
        with self.assertRaises(ValueError):
            self.build()
        self.assertEqual(list(self.output.rglob('*.tmp')), [])


if __name__ == '__main__':
    unittest.main()
