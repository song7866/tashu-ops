"""Append-only observed stock/weather history and recoverable gzip snapshots.

SQLite is the source of truth. Snapshot failures leave a durable export queue;
they never discard an observation. No credentials or request URLs are stored.
"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import gzip
import hashlib
import json
import math
from numbers import Integral, Real
import os
from pathlib import Path
import sqlite3
import tempfile
import threading


from .paths import ROOT

KST = timezone(timedelta(hours=9))
LAGS = (30, 60, 90, 120)
ACTIVITY_MAX_GAP_SECONDS = 180


def _date(value, name):
    try:
        parsed = datetime.fromisoformat(value) if isinstance(value, str) else value
    except (ValueError, TypeError):
        raise ValueError(f"{name} must be an ISO timestamp with timezone") from None
    if not isinstance(parsed, datetime) or parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{name} must carry a timezone")
    return parsed.astimezone(timezone.utc)


def _epoch(value, name="epoch"):
    if isinstance(value, datetime):
        return _date(value, name).timestamp()
    if isinstance(value, bool) or not isinstance(value, Real) or not math.isfinite(value):
        raise ValueError(f"{name} must be a finite epoch or timezone-aware datetime")
    return float(value)


def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _iso(epoch):
    return datetime.fromtimestamp(epoch, timezone.utc).isoformat() if epoch is not None else None


class StockHistory:
    """Backward-compatible stock history plus long-term weather observations.

    A custom database path gets a sibling ``live_snapshots`` folder unless an
    explicit snapshot root is supplied. This keeps isolated tests independent.
    """

    def __init__(self, path=None, snapshot_root=None, now=None):
        default_path = path is None
        self.path = Path(path or ROOT / "runtime/stock_history.sqlite")
        self.snapshot_root = Path(snapshot_root) if snapshot_root is not None else (
            ROOT / "dataset/live_snapshots" if default_path else self.path.parent / "live_snapshots")
        self.now = now or (lambda: datetime.now(timezone.utc))
        self._export_lock = threading.RLock()
        self._last_error = None
        self._activity_lock = threading.Lock()
        self._activity_cache = None
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS samples (
                    epoch INTEGER PRIMARY KEY, payload TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS sample_metadata (
                    epoch INTEGER PRIMARY KEY, payload BLOB NOT NULL,
                    encoding TEXT NOT NULL DEFAULT 'json'
                );
                CREATE TABLE IF NOT EXISTS weather_samples (
                    record_key TEXT PRIMARY KEY,
                    observed_epoch REAL NOT NULL,
                    received_epoch REAL NOT NULL,
                    model_available_epoch REAL NOT NULL,
                    payload TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS weather_observed_received
                    ON weather_samples(observed_epoch DESC, received_epoch DESC);
                CREATE INDEX IF NOT EXISTS weather_received_key
                    ON weather_samples(received_epoch DESC, record_key DESC);
                CREATE TABLE IF NOT EXISTS archive_exports (
                    kind TEXT NOT NULL, record_key TEXT NOT NULL,
                    relative_path TEXT NOT NULL, exported_at TEXT NOT NULL,
                    PRIMARY KEY(kind, record_key)
                );
                CREATE TABLE IF NOT EXISTS export_queue (
                    sequence INTEGER PRIMARY KEY AUTOINCREMENT,
                    kind TEXT NOT NULL, record_key TEXT NOT NULL,
                    UNIQUE(kind, record_key)
                );
                CREATE TABLE IF NOT EXISTS archive_metadata (
                    key TEXT PRIMARY KEY, value TEXT NOT NULL
                );
            """)
            metadata_columns = {row[1] for row in db.execute("PRAGMA table_info(sample_metadata)")}
            if "encoding" not in metadata_columns:
                # Existing text metadata remains readable without rewriting it.
                db.execute("ALTER TABLE sample_metadata ADD COLUMN encoding TEXT NOT NULL DEFAULT 'json'")
            # One-time migration; routine appends never rescan the stock table.
            if db.execute("SELECT 1 FROM archive_metadata WHERE key='stock_export_backfill_v1'").fetchone() is None:
                db.execute("""INSERT OR IGNORE INTO export_queue(kind,record_key)
                    SELECT 'stock',CAST(epoch AS TEXT) FROM samples
                    WHERE NOT EXISTS (SELECT 1 FROM archive_exports e
                        WHERE e.kind='stock' AND e.record_key=CAST(samples.epoch AS TEXT))
                    ORDER BY epoch""")
                db.execute("INSERT OR IGNORE INTO archive_metadata VALUES ('stock_export_backfill_v1','done')")

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=15)
        db.execute("PRAGMA busy_timeout=15000")
        try:
            with db:
                yield db
        finally:
            db.close()

    @staticmethod
    def _stock_packet(packet):
        if not isinstance(packet, dict):
            raise ValueError("Stock packet must be an object")
        received = _date(packet.get("receivedAt"), "Receipt timestamp")
        entries = packet.get("stations")
        if not isinstance(entries, list) or not entries:
            raise ValueError("Stock packet requires observed stations")
        stocks, stations = {}, []
        for raw in entries:
            if not isinstance(raw, dict):
                raise ValueError("Invalid station observation")
            raw_id = raw.get("id")
            if isinstance(raw_id, bool) or not isinstance(raw_id, (str, Integral)):
                raise ValueError("Station ID must be a string or integer")
            station_id = str(raw_id).strip()
            if not station_id or len(station_id) > 128 or station_id in stocks:
                raise ValueError("Station IDs must be nonempty and unique")
            stock = raw.get("stock")
            if isinstance(stock, bool) or not isinstance(stock, Integral) or stock < 0:
                raise ValueError("Observed stock must be a nonnegative integer")
            stocks[station_id] = int(stock)
            entry = {"id": station_id, "parking_count": int(stock)}
            for name in ("name", "address", "district"):
                if isinstance(raw.get(name), str):
                    entry[name] = raw[name]
            for name, lower, upper in (("lat", -90, 90), ("lng", -180, 180)):
                value = raw.get(name)
                if value is not None:
                    if isinstance(value, bool) or not isinstance(value, Real) or not math.isfinite(value) or not lower <= value <= upper:
                        raise ValueError("Invalid station coordinates")
                    entry[name] = float(value)
            stations.append(entry)
        normalized = {"schemaVersion": "tashu-receipt-v1", "receivedAt": received.isoformat(),
                      "timeBasis": "server_received_at", "source": "Tashu OpenAPI",
                      "stationCount": len(stations), "stations": stations,
                      "legacyMetadata": False}
        return int(received.timestamp()), stocks, normalized

    def append(self, packet):
        epoch, values, normalized = self._stock_packet(packet)
        key = str(epoch)
        with self.connect() as db:
            inserted = db.execute("INSERT OR IGNORE INTO samples VALUES (?,?)", (epoch, _json(values))).rowcount
            if inserted:
                compressed = gzip.compress(_json(normalized).encode("utf-8"), mtime=0)
                db.execute("INSERT INTO sample_metadata(epoch,payload,encoding) VALUES (?,?,'gzip-json')",
                           (epoch, sqlite3.Binary(compressed)))
                db.execute("INSERT OR IGNORE INTO export_queue(kind,record_key) VALUES ('stock',?)", (key,))
        self._export_record("stock", key)
        return epoch

    def lag_samples(self, epoch):
        epoch = _epoch(epoch)
        result = {}
        with self.connect() as db:
            for lag in LAGS:
                target = epoch - lag * 60
                row = db.execute("SELECT epoch,payload FROM samples WHERE epoch BETWEEN ? AND ? ORDER BY epoch DESC LIMIT 1",
                                 (target - 120, target)).fetchone()
                result[lag] = (row[0], json.loads(row[1])) if row else None
            first = db.execute("SELECT min(epoch) FROM samples").fetchone()[0]
        return result, first

    @staticmethod
    def _weather_packet(weather):
        if not isinstance(weather, dict) or weather.get("status") != "live":
            return None
        observed = _date(weather.get("observedAt"), "Weather observation timestamp")
        received = _date(weather.get("receivedAt"), "Weather receipt timestamp")
        if observed > received:
            raise ValueError("Weather observation must not follow its receipt")
        model_available = observed + timedelta(hours=1)
        if weather.get("modelAvailableAt") is not None:
            model_available = max(model_available, _date(weather["modelAvailableAt"], "Weather model availability"))
        payload = {"status": "live", "source": "기상청 초단기실황",
                   "observedAt": observed.isoformat(), "receivedAt": received.isoformat(),
                   "availableAt": received.isoformat(), "modelAvailableAt": model_available.isoformat(),
                   "historicalSourceEquivalent": False}
        limits = {"temperature": (-80, 60), "humidity": (0, 100), "windMs": (0, 150),
                  "rainMm": (0, 1000), "precipitationType": (0, 7),
                  "snowDepthCm": (0, 2000), "snowNew3hCm": (0, 2000)}
        for name, (lower, upper) in limits.items():
            value = weather.get(name)
            if value is None:
                payload[name] = None
            elif isinstance(value, bool) or not isinstance(value, Real) or not math.isfinite(value) or not lower <= value <= upper:
                raise ValueError("Weather values must be finite observations in range")
            elif name == "precipitationType" and not float(value).is_integer():
                raise ValueError("Precipitation type must be an integer")
            else:
                payload[name] = int(value) if name == "precipitationType" else float(value)
        if all(payload[field] is None for field in ("temperature", "humidity", "windMs", "rainMm", "precipitationType")):
            return None
        grid = weather.get("grid")
        if isinstance(grid, dict):
            nx, ny = grid.get("nx"), grid.get("ny")
            if any(isinstance(v, bool) or not isinstance(v, Integral) for v in (nx, ny)) or not (1 <= nx <= 149 and 1 <= ny <= 253):
                raise ValueError("Invalid weather grid")
            payload["grid"] = {"nx": int(nx), "ny": int(ny)}
        return observed, received, model_available, payload

    def append_weather(self, weather):
        normalized = self._weather_packet(weather)
        if normalized is None:
            return False
        observed, received, model_available, payload = normalized
        encoded = _json(payload)
        # Receipt identity is immutable, including a conflicting duplicate.
        # A later receivedAt is a distinct revision; changed values alone are not.
        identity = {"observedAt": payload["observedAt"], "receivedAt": payload["receivedAt"],
                    "grid": payload.get("grid")}
        key = hashlib.sha256(_json(identity).encode("utf-8")).hexdigest()
        with self.connect() as db:
            inserted = db.execute("INSERT OR IGNORE INTO weather_samples VALUES (?,?,?,?,?)",
                                  (key, observed.timestamp(), received.timestamp(), model_available.timestamp(), encoded)).rowcount
            if inserted:
                db.execute("INSERT OR IGNORE INTO export_queue(kind,record_key) VALUES ('weather',?)", (key,))
        self._export_record("weather", key)
        return bool(inserted)

    def weather_at(self, epoch, available_at=None):
        epoch = _epoch(epoch)
        cutoff = epoch if available_at is None else _epoch(available_at, "available_at")
        with self.connect() as db:
            row = db.execute("""SELECT payload FROM weather_samples
                WHERE observed_epoch BETWEEN ? AND ?
                  AND received_epoch<=? AND model_available_epoch<=?
                ORDER BY observed_epoch DESC,received_epoch DESC,record_key DESC LIMIT 1""",
                (epoch - 3 * 3600, epoch - 3600, cutoff, epoch)).fetchone()
        return json.loads(row[0]) if row else None

    def stored_stock_at(self, start, end):
        """Latest receipt in the requested interval, using the immutable archive."""
        start, end = _date(start, "Start"), _date(end, "End")
        with self.connect() as db:
            rows = db.execute("""SELECT epoch FROM samples WHERE epoch BETWEEN ? AND ?
                ORDER BY epoch DESC LIMIT 2""", (math.floor(start.timestamp()), end.timestamp()))
            for (epoch,) in rows:
                _, packet = self._snapshot(db, "stock", str(epoch))
                if start <= _date(packet["receivedAt"], "Receipt") <= end:
                    return packet
        return None

    def latest_stock(self):
        """Return the newest archived stock observation with its original timestamp."""
        with self.connect() as db:
            row = db.execute("SELECT epoch FROM samples ORDER BY epoch DESC LIMIT 1").fetchone()
            return self._snapshot(db, "stock", str(row[0]))[1] if row else None

    def snapshot_page(self, kind, before=None, limit=20):
        """List receipt and export timestamps from the archive without loading payloads."""
        max_epoch = 2**63 - 1
        with self.connect() as db:
            if kind == 'stock':
                rows = db.execute("""
                    SELECT CAST(s.epoch AS TEXT), s.epoch, NULL, e.exported_at
                    FROM samples s LEFT JOIN archive_exports e
                        ON e.kind='stock' AND e.record_key=CAST(s.epoch AS TEXT)
                    WHERE s.epoch < ? ORDER BY s.epoch DESC LIMIT ?
                    """, (int(before) if before else max_epoch, limit + 1)).fetchall()
            elif kind == 'weather':
                boundary = max_epoch
                if before:
                    row = db.execute("SELECT received_epoch FROM weather_samples WHERE record_key=?", (before,)).fetchone()
                    if not row:
                        raise ValueError('이전 조회 위치를 찾을 수 없습니다. 처음부터 다시 조회하세요.')
                    boundary = row[0]
                rows = db.execute("""
                    SELECT s.record_key, s.received_epoch, s.observed_epoch, e.exported_at
                    FROM weather_samples s LEFT JOIN archive_exports e
                        ON e.kind='weather' AND e.record_key=s.record_key
                    WHERE (s.received_epoch, s.record_key) < (?, ?)
                    ORDER BY s.received_epoch DESC, s.record_key DESC LIMIT ?
                    """, (boundary, before or '', limit + 1)).fetchall()
            else:
                raise ValueError('재고 또는 날씨 스냅샷을 선택하세요.')
        return {
            'items': [{'receivedAt': _iso(received), 'observedAt': _iso(observed), 'exportedAt': exported}
                      for _, received, observed, exported in rows[:limit]],
            'nextBefore': rows[limit - 1][0] if len(rows) > limit else None,
        }

    def stored_weather_at(self, start, end):
        """Latest observation in the interval, separate from model input cutoffs."""
        with self.connect() as db:
            row = db.execute("""SELECT payload FROM weather_samples
                WHERE observed_epoch BETWEEN ? AND ?
                ORDER BY observed_epoch DESC,received_epoch DESC,record_key DESC LIMIT 1""",
                (_epoch(start), _epoch(end))).fetchone()
        return json.loads(row[0]) if row else None

    def today_activity(self, now=None):
        """Summarize visible inventory changes in today's KST receipt archive."""
        now = _date(now or self.now(), "Now").astimezone(KST)
        midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
        return self._stock_activity(midnight, now, cache=True)

    def activity_between(self, start, end):
        """Summarize changes between observations both inside the requested range."""
        start, end = _date(start, "Start"), _date(end, "End")
        if end < start:
            raise ValueError("End must not precede start")
        return self._stock_activity(start, end)

    def _stock_activity(self, start, end, *, cache=False):
        bounds = (start.timestamp(), end.timestamp())
        with self._activity_lock, self.connect() as db:
            db.execute("BEGIN")
            count, latest = db.execute(
                "SELECT count(*),max(epoch) FROM samples WHERE epoch BETWEEN ? AND ?", bounds).fetchone()
            key = bounds[0], count, latest
            if cache and self._activity_cache and self._activity_cache[0] == key:
                return self._activity_cache[1]
            rows = db.execute("SELECT epoch,payload FROM samples WHERE epoch BETWEEN ? AND ? ORDER BY epoch", bounds)
            previous, previous_at = {}, None
            compared_from = compared_through = None
            gaps = intervals = 0
            changes = {}
            for epoch, payload in rows:
                current = json.loads(payload)
                if previous_at is not None:
                    if epoch - previous_at > ACTIVITY_MAX_GAP_SECONDS:
                        gaps += 1
                    else:
                        matching = current.keys() & previous.keys()
                        if matching:
                            compared_from = previous_at if compared_from is None else compared_from
                            compared_through = epoch
                            intervals += 1
                        for station_id in matching:
                            difference = current[station_id] - previous[station_id]
                            if difference:
                                totals = changes.setdefault(station_id, [0, 0])
                                if difference < 0:
                                    totals[0] -= difference
                                else:
                                    totals[1] += difference
                previous, previous_at = current, epoch

            ranking = sorted(changes.items(), key=lambda item: (-sum(item[1]), item[0]))[:3]
            names = {}
            if ranking and latest is not None:
                _, snapshot = self._snapshot(db, "stock", str(latest))
                names = {row["id"]: row.get("name") or row["id"] for row in snapshot["stations"]}
            result = {
                "date": start.astimezone(KST).date().isoformat(), "rentalCount": None,
                "status": "ready" if intervals else "insufficient",
                "observedDecrease": sum(totals[0] for totals in changes.values()) if intervals else None,
                "observedIncrease": sum(totals[1] for totals in changes.values()) if intervals else None,
                "observedFrom": _iso(compared_from), "observedThrough": _iso(compared_through),
                "snapshotCount": count, "excludedGaps": gaps,
                "topStations": [{"id": station_id, "name": names.get(station_id, station_id),
                                 "decrease": totals[0], "increase": totals[1], "movement": sum(totals)}
                                for station_id, totals in ranking],
            }
            if cache:
                self._activity_cache = key, result
            return result

    def _snapshot(self, db, kind, key):
        if kind == "stock":
            epoch = int(key)
            row = db.execute("SELECT payload,encoding FROM sample_metadata WHERE epoch=?", (epoch,)).fetchone()
            if row:
                if row[1] == "gzip-json":
                    payload = json.loads(gzip.decompress(row[0]).decode("utf-8"))
                elif row[1] == "json":
                    payload = json.loads(row[0])
                else:
                    raise ValueError("Unknown stock metadata encoding")
            else:
                raw = db.execute("SELECT payload FROM samples WHERE epoch=?", (epoch,)).fetchone()
                if raw is None:
                    raise ValueError("Missing stock observation")
                values = json.loads(raw[0])
                payload = {"schemaVersion": "tashu-receipt-v1", "receivedAt": _iso(epoch),
                           "timeBasis": "server_received_at", "source": "legacy_runtime_history",
                           "legacyMetadata": True, "stationCount": len(values),
                           "stations": [{"id": str(sid), "parking_count": stock} for sid, stock in sorted(values.items())]}
        elif kind == "weather":
            row = db.execute("SELECT payload,received_epoch FROM weather_samples WHERE record_key=?", (key,)).fetchone()
            if row is None:
                raise ValueError("Missing weather observation")
            payload = {"schemaVersion": "tashu-weather-receipt-v1", "timeBasis": "observation_and_server_received_at",
                       **json.loads(row[0])}
            epoch = row[1]
        else:
            raise ValueError("Unknown archive kind")
        day = datetime.fromtimestamp(epoch, KST).strftime("%Y-%m-%d")
        return Path(kind) / day / (key + ".json.gz"), payload

    @staticmethod
    def _write_snapshot(path, payload):
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(dir=path.parent, prefix="." + path.name + ".", suffix=".tmp", delete=False) as stream:
                temporary = Path(stream.name)
                with gzip.GzipFile(filename="", fileobj=stream, mode="wb", mtime=0) as compressed:
                    compressed.write(_json(payload).encode("utf-8"))
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, path)
            temporary = None
            descriptor = os.open(path.parent, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
            try:
                os.fsync(descriptor)
            finally:
                os.close(descriptor)
        finally:
            if temporary is not None:
                try:
                    temporary.unlink()
                except FileNotFoundError:
                    pass

    def _export_record(self, kind, key):
        with self._export_lock:
            try:
                with self.connect() as db:
                    if db.execute("SELECT 1 FROM export_queue WHERE kind=? AND record_key=?", (kind, key)).fetchone() is None:
                        return False
                    relative, payload = self._snapshot(db, kind, key)
                self._write_snapshot(self.snapshot_root / relative, payload)
                with self.connect() as db:
                    db.execute("""INSERT INTO archive_exports VALUES (?,?,?,?)
                        ON CONFLICT(kind,record_key) DO UPDATE SET
                        relative_path=excluded.relative_path,exported_at=excluded.exported_at""",
                        (kind, key, relative.as_posix(), _date(self.now(), "Clock").isoformat()))
                    db.execute("DELETE FROM export_queue WHERE kind=? AND record_key=?", (kind, key))
                    remaining = db.execute("SELECT 1 FROM export_queue LIMIT 1").fetchone()
                if remaining is None:
                    self._last_error = None
                return True
            except Exception:
                # File-system/database exceptions can expose paths or inputs.
                self._last_error = "snapshot_export_failed"
                return False

    def export_pending(self, limit=120):
        if isinstance(limit, bool) or not isinstance(limit, Integral) or not 0 <= limit <= 10000:
            raise ValueError("Export limit must be an integer from 0 to 10000")
        with self.connect() as db:
            pending = db.execute("SELECT kind,record_key FROM export_queue ORDER BY sequence LIMIT ?", (int(limit),)).fetchall()
        exported = 0
        for kind, key in pending:
            if self._export_record(kind, key):
                exported += 1
            else:
                # Retry on the next collection cycle, without an unbounded loop.
                break
        return exported

    def status(self):
        with self.connect() as db:
            stock = db.execute("SELECT count(*),min(epoch),max(epoch) FROM samples").fetchone()
            weather = db.execute("SELECT count(*),min(received_epoch),max(received_epoch),min(observed_epoch),max(observed_epoch) FROM weather_samples").fetchone()
            pending = db.execute("SELECT count(*) FROM export_queue").fetchone()[0]
            exported = dict(db.execute("SELECT kind,count(*) FROM archive_exports GROUP BY kind"))
        return {"retention": "append_only", "retentionDays": None,
                "stock": {"count": stock[0], "firstReceivedAt": _iso(stock[1]), "lastReceivedAt": _iso(stock[2]),
                          "snapshotCount": exported.get("stock", 0)},
                "weather": {"count": weather[0], "firstReceivedAt": _iso(weather[1]), "lastReceivedAt": _iso(weather[2]),
                            "firstObservedAt": _iso(weather[3]), "lastObservedAt": _iso(weather[4]),
                            "snapshotCount": exported.get("weather", 0)},
                "pendingExports": pending, "lastArchiveError": self._last_error}
