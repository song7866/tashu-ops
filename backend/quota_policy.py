"""Persist the retry policy and current daily-limit state for the station API."""

import json
import os
import tempfile
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .paths import ROOT


KST = timezone(timedelta(hours=9))
DEFAULT_SETTINGS = {'retryMinutes': 15, 'maxRetries': 0}
SETTINGS_PATH = ROOT / 'runtime/station_quota.json'


def _settings(value):
    if (not isinstance(value, dict) or value.keys() != DEFAULT_SETTINGS.keys()
            or type(value['retryMinutes']) is not int or not 1 <= value['retryMinutes'] <= 1440
            or type(value['maxRetries']) is not int or not 0 <= value['maxRetries'] <= 1440):
        raise ValueError('재시도 간격은 1~1,440분, 최대 횟수는 0~1,440회로 입력하세요.')
    return dict(value)


def _iso(stamp):
    return datetime.fromtimestamp(stamp, timezone.utc).isoformat() if stamp is not None else None


class QuotaPolicy:
    def __init__(self, path=SETTINGS_PATH, *, clock=time.time):
        self.path = Path(path)
        self.clock = clock
        self.lock = threading.Lock()
        self.state = None
        self.save_failed = False

    def _load(self):
        if self.state is not None:
            return
        self.state = {'settings': dict(DEFAULT_SETTINGS), 'limit': None}
        try:
            saved = json.loads(self.path.read_text(encoding='utf-8'))
            self.state['settings'] = _settings(saved['settings'])
            limit = saved.get('limit')
            if (isinstance(limit, dict) and type(limit.get('retries')) is int and limit['retries'] >= 0
                    and all(type(limit.get(key)) in (int, float) and 0 < limit[key] <= self.clock()
                            for key in ('limitedAt', 'lastAttemptAt'))):
                self.state['limit'] = limit
        except FileNotFoundError:
            pass
        except (OSError, ValueError, TypeError, KeyError):
            self.save_failed = True

    def _persist(self, state):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=self.path.parent,
                                             prefix='.station-quota-', delete=False) as stream:
                temporary = Path(stream.name)
                json.dump(state, stream)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, self.path)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)

    def _remember_limit(self, limit):
        self.state['limit'] = limit
        try:
            self._persist(self.state)
            self.save_failed = False
        except OSError:
            self.save_failed = True

    def _active(self, now):
        limit = self.state['limit']
        if limit and datetime.fromtimestamp(limit['limitedAt'], KST).date() == datetime.fromtimestamp(now, KST).date():
            return limit
        return None

    def _next_attempt(self, limit, now):
        settings = self.state['settings']
        if settings['maxRetries'] and limit['retries'] >= settings['maxRetries']:
            tomorrow = datetime.fromtimestamp(now, KST).replace(hour=0, minute=0, second=0, microsecond=0)
            return (tomorrow + timedelta(days=1)).timestamp(), True
        return limit['lastAttemptAt'] + 60 * settings['retryMinutes'], False

    def allow_request(self):
        """Count only upstream requests made after an actual quota response."""
        with self.lock:
            self._load()
            now = self.clock()
            limit = self._active(now)
            if limit is None:
                return True
            if now < self._next_attempt(limit, now)[0]:
                return False
            self._remember_limit({**limit, 'lastAttemptAt': now, 'retries': limit['retries'] + 1})
            return True

    def reached_limit(self):
        with self.lock:
            self._load()
            now = self.clock()
            if self._active(now) is None:
                self._remember_limit({'limitedAt': now, 'lastAttemptAt': now, 'retries': 0})

    def recovered(self):
        with self.lock:
            self._load()
            if self.state['limit'] is not None:
                self._remember_limit(None)

    def _status(self):
        now = self.clock()
        limit = self._active(now)
        next_at, paused = self._next_attempt(limit, now) if limit else (None, False)
        return {**self.state['settings'], 'quotaLimited': bool(limit), 'retryCount': limit['retries'] if limit else 0,
                'limitedAt': _iso(limit['limitedAt']) if limit else None, 'nextRetryAt': _iso(next_at),
                'pausedForDay': paused, 'saveWarning': self.save_failed}

    def status(self):
        with self.lock:
            self._load()
            return self._status()

    def update(self, value):
        settings = _settings(value)
        with self.lock:
            self._load()
            state = {**self.state, 'settings': settings}
            self._persist(state)
            self.state = state
            self.save_failed = False
            return self._status()
