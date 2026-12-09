"""Collect independent live sources while the server runs, without UI requests."""
from __future__ import annotations

import copy
import json
import os
from pathlib import Path
import threading
import time
from datetime import datetime, timezone

from .api_client import StationDailyLimitError


class LiveCollector:
    def __init__(self, history, stock_fetch, weather_fetch, interval=60, state_path=None,
                 gt_export=None, gt_interval=1800):
        self.history = history
        self.stock_fetch = stock_fetch
        self.weather_fetch = weather_fetch
        self.interval = max(1, float(interval))
        self.gt_export = gt_export
        self.gt_interval = max(60, float(gt_interval))
        self._last_gt_export = None
        self.state_path = Path(state_path or history.path.parent / "collector_status.json")
        self._stop = threading.Event()
        self._guard = threading.Lock()
        self._cycle_guard = threading.Lock()
        self._thread = None
        self._state = {"status": "not_started", "stock": {}, "weather": {}}

    def collect_once(self):
        """One source failing must not stop capture of the other source."""
        with self._cycle_guard:
            at = datetime.now(timezone.utc).isoformat()
            state = copy.deepcopy(self._state)
            state.pop('cycleError', None)
            state.update(status="running", lastCycleAt=at, intervalSeconds=self.interval)
            for source, fetch, append in (
                ("weather", self.weather_fetch, self.history.append_weather),
                ("stock", self.stock_fetch, self.history.append),
            ):
                previous = state.get(source, {})
                try:
                    value = fetch()
                    append(value)
                    if source == "weather" and value.get("status") != "live":
                        state[source] = {**previous, "status": "unavailable", "error": "source_unavailable", "lastAttemptAt": at}
                    else:
                        state[source] = {"status": "ok", "lastAttemptAt": at,
                                         "lastSuccessAt": at}
                except StationDailyLimitError:
                    state[source] = {**previous, "status": "limited", "error": "daily_quota", "lastAttemptAt": at}
                except Exception:
                    # Exceptions from a provider can contain URLs or credentials.
                    state[source] = {**previous, "status": "error", "error": "capture_failed", "lastAttemptAt": at}
            try:
                self.history.export_pending(limit=120)
                state["archive"] = self.history.status()
            except Exception:
                state["archive"] = {"status": "error", "error": "archive_status_failed"}
            if any(state[name]["status"] != "ok" for name in ("stock", "weather")):
                state["status"] = "degraded"
            if state.get('archive', {}).get('lastArchiveError') or state.get('archive', {}).get('status') == 'error':
                state['status'] = 'degraded'
            if self.gt_export is not None and (self._last_gt_export is None or time.monotonic()-self._last_gt_export >= self.gt_interval):
                try:
                    exported = self.gt_export()
                    state['groundTruth'] = {'status': 'ok', 'lastExportAt': at,
                        'rows': exported.get('rows'), 'validStock30Rows': exported.get('valid_stock30_rows'),
                        'validStock60Rows': exported.get('valid_stock60_rows')}
                    self._last_gt_export = time.monotonic()
                except Exception:
                    state['groundTruth'] = {'status': 'error', 'error': 'gt_export_failed', 'lastAttemptAt': at}
                    state['status'] = 'degraded'
            self._state = state
            self._save_status()
            return self.status()

    def _save_status(self):
        temporary = self.state_path.with_name(self.state_path.name + ".tmp")
        self._state.pop('statusFileError', None)
        try:
            self.state_path.parent.mkdir(parents=True, exist_ok=True)
            with temporary.open("w", encoding="utf-8") as stream:
                json.dump(self._state, stream, ensure_ascii=False, indent=2)
                stream.write("\n")
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, self.state_path)
        except OSError:
            self._state["statusFileError"] = "status_write_failed"
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass

    def status(self):
        result = copy.deepcopy(self._state)
        result["running"] = self._thread is not None and self._thread.is_alive()
        return result

    def start(self):
        with self._guard:
            if self._thread is not None and self._thread.is_alive():
                return self._thread
            self._stop.clear()
            self._thread = threading.Thread(target=self._run, name="tashu-live-archive", daemon=True)
            self._thread.start()
            return self._thread

    def _run(self):
        while not self._stop.is_set():
            started = time.monotonic()
            try:
                self.collect_once()
            except Exception:
                self._state.update(status='degraded', cycleError='collector_cycle_failed')
            self._stop.wait(max(1, self.interval - (time.monotonic() - started)))

    def stop(self, timeout=5):
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=timeout)

