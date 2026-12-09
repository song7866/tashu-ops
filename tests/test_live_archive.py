"""Long-term persistence, causal weather lookup and snapshot recovery tests."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timedelta, timezone
import gzip
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from backend.live_archive import KST, StockHistory


BASE = datetime(2026, 11, 18, 10, 0, tzinfo=KST)


def packet(at=BASE, stocks=None, **extra):
    if stocks is None:
        stocks = {"ST0001": 0, "ST0002": 7}
    return {"receivedAt": at.isoformat(), "stations": [
        {"id": key, "stock": value, "name": "대여소 " + str(key),
         "lat": 36.35, "lng": 127.38, "address": "대전", "district": "서구",
         "forecast30": 999, "privateToken": "SECRET-NOT-FOR-ARCHIVE"}
        for key, value in stocks.items()], **extra}


def observation(observed=None, received=None, **extra):
    observed = observed or BASE - timedelta(hours=1)
    received = received or BASE
    return {"status": "live", "observedAt": observed.isoformat(),
            "receivedAt": received.isoformat(), "modelAvailableAt": (observed + timedelta(hours=1)).isoformat(),
            "temperature": 13.5, "humidity": 63, "windMs": 1.8, "rainMm": 0,
            "precipitationType": 0, "snowDepthCm": None, "snowNew3hCm": None,
            "grid": {"nx": 67, "ny": 100}, **extra}


class ArchiveTests(unittest.TestCase):
    def test_daily_activity_keeps_only_observed_changes_within_the_korean_day(self):
        with tempfile.TemporaryDirectory() as folder:
            history = StockHistory(Path(folder) / "history.sqlite")
            history.append(packet(BASE.replace(hour=23, minute=59) - timedelta(days=1), {"A": 30}))
            history.append(packet(BASE, {"A": 8, "B": 0, "C": 3}))
            self.assertEqual(history.today_activity(BASE)["status"], "insufficient")
            history.append(packet(BASE + timedelta(minutes=1), {"A": 3, "B": 4, "D": 50}))
            history.append(packet(BASE + timedelta(minutes=7), {"A": 20, "B": 10, "D": 49}))
            history.append(packet(BASE + timedelta(minutes=8), {"A": 23, "B": 8, "D": 49}))
            now = BASE + timedelta(minutes=9)
            result = history.today_activity(now)
            self.assertEqual((result["observedDecrease"], result["observedIncrease"]), (7, 7))
            self.assertIsNone(result["rentalCount"])
            self.assertEqual(result["excludedGaps"], 1)
            self.assertEqual([(row["id"], row["movement"], row["name"]) for row in result["topStations"]],
                             [("A", 8, "대여소 A"), ("B", 6, "대여소 B")])
            history.append(packet(BASE + timedelta(seconds=30), {"A": 10, "B": 0, "C": 3}))
            updated = history.today_activity(now)
            self.assertEqual((updated["observedDecrease"], updated["observedIncrease"]), (9, 9))
            self.assertIsNone(history.today_activity(now + timedelta(days=1))["observedDecrease"])

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.path = self.root / "history.sqlite"
        self.snapshots = self.root / "snapshots"
        self.history = StockHistory(self.path, self.snapshots, now=lambda: BASE)

    def tearDown(self):
        self.tmp.cleanup()

    def files(self, kind):
        return sorted((self.snapshots / kind).rglob("*.json.gz"))

    @staticmethod
    def read(path):
        with gzip.open(path, "rt", encoding="utf-8") as stream:
            return json.load(stream)

    def test_retains_old_observations_and_preserves_zero_after_reopen(self):
        old = BASE - timedelta(days=370)
        self.history.append(packet(old, {"ST0001": 0}))
        self.history.append(packet())
        reopened = StockHistory(self.path, self.snapshots)
        with reopened.connect() as db:
            rows = db.execute("SELECT epoch,payload FROM samples ORDER BY epoch").fetchall()
        self.assertEqual(len(rows), 2)
        self.assertEqual(json.loads(rows[0][1]), {"ST0001": 0})
        self.assertEqual(reopened.status()["retention"], "append_only")
        self.assertIsNone(reopened.status()["retentionDays"])

    def test_duplicate_receipt_keeps_original_db_and_snapshot(self):
        epoch = self.history.append(packet(stocks={"ST0001": 2}))
        first_bytes = self.files("stock")[0].read_bytes()
        changed = packet(stocks={"ST0001": 999})
        changed["stations"][0]["name"] = "different"
        self.history.append(changed)
        with self.history.connect() as db:
            saved = json.loads(db.execute("SELECT payload FROM samples WHERE epoch=?", (epoch,)).fetchone()[0])
        self.assertEqual(saved, {"ST0001": 2})
        self.assertEqual(self.files("stock")[0].read_bytes(), first_bytes)
        snapshot = self.read(self.files("stock")[0])
        self.assertEqual(snapshot["stations"][0]["parking_count"], 2)
        self.assertEqual(snapshot["stations"][0]["name"], "대여소 ST0001")
        self.assertEqual(self.history.status()["stock"]["count"], 1)

    def test_stock_snapshot_has_whitelisted_actual_fields_and_receipt_time(self):
        received = BASE.replace(microsecond=321000)
        original = packet(received, apiKey="SECRET-NOT-FOR-ARCHIVE", sourceUrl="https://x.invalid/?key=SECRET-NOT-FOR-ARCHIVE")
        self.history.append(original)
        file = self.files("stock")[0]
        snapshot = self.read(file)
        encoded = json.dumps(snapshot, ensure_ascii=False)
        self.assertEqual(snapshot["schemaVersion"], "tashu-receipt-v1")
        self.assertEqual(snapshot["timeBasis"], "server_received_at")
        self.assertEqual(datetime.fromisoformat(snapshot["receivedAt"]), received)
        self.assertEqual(snapshot["stationCount"], 2)
        self.assertNotIn("scheduled_at", snapshot)
        self.assertNotIn("forecast30", encoded)
        self.assertNotIn("SECRET-NOT-FOR-ARCHIVE", encoded)
        self.assertIn("2026-11-18", file.parts)
        self.assertEqual(original["stations"][0]["forecast30"], 999)

    def test_new_stock_metadata_is_compressed_and_roundtrips(self):
        self.history.append(packet())
        with self.history.connect() as db:
            blob, encoding = db.execute("SELECT payload,encoding FROM sample_metadata").fetchone()
        self.assertEqual(encoding, "gzip-json")
        self.assertIsInstance(blob, bytes)
        metadata = json.loads(gzip.decompress(blob))
        self.assertEqual(metadata, self.read(self.files("stock")[0]))
        self.assertLess(len(blob), len(json.dumps(metadata, ensure_ascii=False).encode("utf-8")))

    def test_invalid_stock_and_receipt_are_not_committed(self):
        invalid = [packet(stocks={"A": value}) for value in (-1, True, 1.5, float("nan"), "2")]
        invalid += [packet(BASE.replace(tzinfo=None)), {"receivedAt": BASE.isoformat(), "stations": []}]
        duplicate_ids = packet()
        duplicate_ids["stations"].append(dict(duplicate_ids["stations"][0]))
        invalid.append(duplicate_ids)
        for value in invalid:
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.history.append(value)
        self.assertEqual(self.history.status()["stock"]["count"], 0)

    def test_lags_use_only_past_observations_within_tolerance(self):
        target = BASE - timedelta(minutes=30)
        for seconds, value in ((-121, 1), (-120, 2), (-5, 3), (1, 99)):
            self.history.append(packet(target + timedelta(seconds=seconds), {"A": value}))
        slots, first = self.history.lag_samples(BASE)
        self.assertEqual(slots[30][1], {"A": 3})
        self.assertLessEqual(slots[30][0], target.timestamp())
        self.assertIsNone(slots[60])
        self.assertEqual(first, int((target - timedelta(seconds=121)).timestamp()))

    def test_future_samples_can_be_saved_but_not_used_as_lags(self):
        self.history.append(packet(BASE + timedelta(hours=2), {"A": 99}))
        slots, _ = self.history.lag_samples(BASE)
        self.assertTrue(all(value is None for value in slots.values()))

    def test_legacy_database_migration_is_non_destructive_and_bounded(self):
        legacy_path = self.root / "old.sqlite"
        with closing(sqlite3.connect(legacy_path)) as db, db:
            db.execute("CREATE TABLE samples (epoch INTEGER PRIMARY KEY,payload TEXT NOT NULL)")
            for hours in (100, 90, 80):
                db.execute("INSERT INTO samples VALUES (?,?)", (int((BASE - timedelta(hours=hours)).timestamp()), '{"A":0}'))
        old = StockHistory(legacy_path, self.root / "legacy_snapshots", now=lambda: BASE)
        self.assertEqual(old.status()["stock"]["count"], 3)
        self.assertEqual(old.status()["pendingExports"], 3)
        self.assertEqual(old.export_pending(limit=1), 1)
        self.assertEqual(old.status()["pendingExports"], 2)
        exported = list((self.root / "legacy_snapshots").rglob("*.gz"))
        snapshot = self.read(exported[0])
        self.assertTrue(snapshot["legacyMetadata"])
        self.assertEqual(snapshot["source"], "legacy_runtime_history")
        self.assertEqual(snapshot["stations"], [{"id": "A", "parking_count": 0}])
        self.assertNotIn("scheduled_at", snapshot)
        reopened = StockHistory(legacy_path, self.root / "legacy_snapshots")
        self.assertEqual(reopened.status()["pendingExports"], 2)
        self.assertEqual(reopened.export_pending(limit=120), 2)
        self.assertEqual(reopened.status()["stock"]["count"], 3)

    def test_legacy_plain_json_metadata_migrates_without_rewrite(self):
        path = self.root / "old_metadata.sqlite"
        epoch, values, metadata = StockHistory._stock_packet(packet())
        encoded = json.dumps(metadata, ensure_ascii=False)
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("CREATE TABLE samples (epoch INTEGER PRIMARY KEY,payload TEXT NOT NULL)")
            db.execute("CREATE TABLE sample_metadata (epoch INTEGER PRIMARY KEY,payload TEXT NOT NULL)")
            db.execute("INSERT INTO samples VALUES (?,?)", (epoch, json.dumps(values)))
            db.execute("INSERT INTO sample_metadata VALUES (?,?)", (epoch, encoded))
        archive = StockHistory(path, self.root / "old_metadata_snapshots")
        with archive.connect() as db:
            payload, encoding = db.execute("SELECT payload,encoding FROM sample_metadata").fetchone()
        self.assertEqual(payload, encoded)
        self.assertEqual(encoding, "json")
        self.assertEqual(archive.export_pending(), 1)
        actual = self.read(next((self.root / "old_metadata_snapshots").rglob("*.gz")))
        self.assertEqual(actual, metadata)

    def test_export_failure_does_not_lose_committed_observation(self):
        with patch.object(self.history, "_write_snapshot", side_effect=OSError("SECRET-PATH-DETAIL")):
            self.history.append(packet())
        status = self.history.status()
        self.assertEqual(status["stock"]["count"], 1)
        self.assertEqual(status["pendingExports"], 1)
        self.assertEqual(status["lastArchiveError"], "snapshot_export_failed")
        self.assertNotIn("SECRET", json.dumps(status))
        self.assertEqual(self.files("stock"), [])
        reopened = StockHistory(self.path, self.snapshots, now=lambda: BASE)
        self.assertEqual(reopened.export_pending(), 1)
        self.assertEqual(reopened.status()["pendingExports"], 0)
        self.assertEqual(len(self.files("stock")), 1)

    def test_atomic_failure_cleans_partial_files_and_retry_succeeds(self):
        with patch("backend.live_archive.os.replace", side_effect=OSError("replace failed")):
            self.history.append(packet())
        self.assertEqual(self.files("stock"), [])
        self.assertFalse(any(path.name.endswith(".tmp") for path in self.snapshots.rglob("*")))
        self.assertEqual(self.history.export_pending(), 1)
        self.assertEqual(self.history.status()["pendingExports"], 0)
        self.assertIsNone(self.history.status()["lastArchiveError"])

    def test_concurrent_conflicting_receipts_keep_one_consistent_observation(self):
        with ThreadPoolExecutor(max_workers=6) as pool:
            list(pool.map(lambda stock: self.history.append(packet(stocks={"A": stock})), range(12)))
        self.assertEqual(self.history.status()["stock"]["count"], 1)
        with self.history.connect() as db:
            stock = json.loads(db.execute("SELECT payload FROM samples").fetchone()[0])["A"]
        snapshot = self.read(self.files("stock")[0])
        self.assertEqual(snapshot["stations"][0]["parking_count"], stock)
        self.assertEqual(self.history.status()["pendingExports"], 0)

    def test_weather_cache_repeats_are_deduplicated_but_revisions_preserved(self):
        weather = observation()
        self.assertTrue(self.history.append_weather(weather))
        self.assertFalse(self.history.append_weather(dict(weather, cached=True)))
        revision = observation(received=BASE + timedelta(minutes=1), temperature=15)
        self.assertTrue(self.history.append_weather(revision))
        self.assertEqual(self.history.status()["weather"]["count"], 2)
        self.assertEqual(len(self.files("weather")), 2)
        self.assertEqual(self.history.weather_at(BASE)["temperature"], 13.5)
        self.assertEqual(self.history.weather_at(BASE, BASE + timedelta(minutes=1))["temperature"], 15)

    def test_weather_received_later_cannot_leak_into_historical_prediction(self):
        older = observation(observed=BASE - timedelta(hours=2), received=BASE - timedelta(hours=1), temperature=8)
        newer = observation(received=BASE + timedelta(seconds=10), temperature=18)
        self.history.append_weather(older)
        self.history.append_weather(newer)
        self.assertEqual(self.history.weather_at(BASE)["temperature"], 8)
        self.assertEqual(self.history.weather_at(BASE, BASE + timedelta(seconds=10))["temperature"], 18)

    def test_conflicting_weather_receipt_keeps_first_capture_and_snapshot(self):
        self.assertTrue(self.history.append_weather(observation(temperature=13)))
        original = self.files("weather")[0].read_bytes()
        self.assertFalse(self.history.append_weather(observation(temperature=25)))
        self.assertEqual(self.history.status()["weather"]["count"], 1)
        self.assertEqual(self.history.weather_at(BASE)["temperature"], 13)
        self.assertEqual(self.files("weather")[0].read_bytes(), original)

    def test_weather_age_and_availability_boundaries(self):
        for observed_delta, received_delta, expected in [
            (timedelta(minutes=59), timedelta(), False),
            (timedelta(hours=1), timedelta(), True),
            (timedelta(hours=3), timedelta(), True),
            (timedelta(hours=3, seconds=1), timedelta(), False),
        ]:
            with self.subTest(delta=observed_delta):
                separate = StockHistory(self.root / (str(observed_delta.total_seconds()) + ".sqlite"), self.root / "boundary")
                separate.append_weather(observation(observed=BASE - observed_delta, received=BASE - received_delta))
                self.assertEqual(separate.weather_at(BASE) is not None, expected)

    def test_explicit_later_model_availability_is_respected(self):
        self.history.append_weather(observation(modelAvailableAt=(BASE + timedelta(seconds=1)).isoformat()))
        self.assertIsNone(self.history.weather_at(BASE))
        self.assertIsNotNone(self.history.weather_at(BASE + timedelta(seconds=1)))

    def test_latest_eligible_observation_wins_not_latest_fetch_of_old_observation(self):
        self.history.append_weather(observation(temperature=13))
        self.history.append_weather(observation(observed=BASE - timedelta(hours=2), received=BASE + timedelta(minutes=1), temperature=7))
        self.assertEqual(self.history.weather_at(BASE, BASE + timedelta(minutes=2))["temperature"], 13)

    def test_weather_snapshot_and_database_do_not_include_secrets_or_urls(self):
        raw = observation(sourceUrl="https://weather.invalid/?serviceKey=SECRET-NOT-FOR-ARCHIVE", apiKey="SECRET-NOT-FOR-ARCHIVE", message="SECRET-NOT-FOR-ARCHIVE")
        self.history.append_weather(raw)
        snapshot = self.read(self.files("weather")[0])
        self.assertEqual(snapshot["schemaVersion"], "tashu-weather-receipt-v1")
        self.assertEqual(snapshot["rainMm"], 0)
        self.assertIsNone(snapshot["snowDepthCm"])
        self.assertEqual(snapshot["grid"], {"nx": 67, "ny": 100})
        with self.history.connect() as db:
            encoded = db.execute("SELECT payload FROM weather_samples").fetchone()[0]
        for value in (encoded, json.dumps(snapshot)):
            self.assertNotIn("SECRET", value)
            self.assertNotIn("sourceUrl", value)
            self.assertNotIn("serviceKey", value)

    def test_unavailable_or_empty_weather_is_not_fabricated(self):
        self.assertFalse(self.history.append_weather(observation(status="unavailable")))
        self.assertFalse(self.history.append_weather(observation(temperature=None, humidity=None, windMs=None, rainMm=None, precipitationType=None)))
        self.assertEqual(self.history.status()["weather"]["count"], 0)
        self.assertIsNone(self.history.weather_at(BASE))

    def test_invalid_weather_times_values_and_grid_are_rejected(self):
        cases = [observation(receivedAt=BASE.replace(tzinfo=None).isoformat()),
                 observation(observedAt=(BASE + timedelta(seconds=1)).isoformat()),
                 observation(temperature=float("nan")), observation(humidity=True),
                 observation(rainMm=-1), observation(precipitationType=1.5),
                 observation(grid={"nx": 67, "ny": True})]
        for value in cases:
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.history.append_weather(value)
        self.assertEqual(self.history.status()["weather"]["count"], 0)

    def test_weather_export_failure_remains_recoverable(self):
        with patch.object(self.history, "_write_snapshot", side_effect=OSError("disk full")):
            self.assertTrue(self.history.append_weather(observation()))
        self.assertEqual(self.history.weather_at(BASE)["temperature"], 13.5)
        self.assertEqual(self.history.status()["pendingExports"], 1)
        self.assertEqual(self.history.export_pending(), 1)
        self.assertEqual(len(self.files("weather")), 1)

    def test_status_is_serializable_and_does_not_expose_local_paths(self):
        self.history.append(packet())
        self.history.append_weather(observation())
        status = self.history.status()
        self.assertEqual(status["stock"]["snapshotCount"], 1)
        self.assertEqual(status["weather"]["snapshotCount"], 1)
        self.assertNotIn(str(self.root), json.dumps(status))
        self.assertEqual(datetime.fromisoformat(status["stock"]["lastReceivedAt"]), BASE)

    def test_custom_database_uses_sibling_snapshot_root(self):
        custom = StockHistory(self.root / "custom" / "archive.sqlite")
        self.assertEqual(custom.snapshot_root, self.root / "custom" / "live_snapshots")

    def test_export_limit_validation_and_zero_work(self):
        self.assertEqual(self.history.export_pending(0), 0)
        for limit in (-1, 1.5, True, 10001):
            with self.subTest(limit=limit), self.assertRaises(ValueError):
                self.history.export_pending(limit)


if __name__ == "__main__":
    unittest.main()
