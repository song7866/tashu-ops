"""Server-side KMA observations for a representative Daejeon grid cell.

This is a grid observation product, not historical ASOS station 133.  Secrets
never leave this client except in the HTTPS request to the fixed KMA endpoint.
"""
import copy
import json
import math
import os
import re
import subprocess
import threading
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from .api_client import configured_key
from .paths import ROOT

KMA_URL = 'https://apis.data.go.kr/1360000/VilageFcstInfoService_2.0/getUltraSrtNcst'
KST = timezone(timedelta(hours=9), 'KST')
DEFAULT_GRID = (67, 100)
CORE_FIELDS = ('temperature', 'humidity', 'windMs', 'rainMm', 'precipitationType')


class WeatherError(Exception):
    """A safe error message that contains no request URL or credential."""


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # A redirect must never forward the serviceKey to another destination.
        return None


def read_weather_key():
    """Read only the KMA key from service configuration or labelled shared RTF."""
    try:
        value = configured_key('KMA_API_KEY')
    except (OSError, UnicodeError):
        raise WeatherError('기상청 서버의 인증 키를 읽을 수 없습니다.') from None
    if not value:
        path = ROOT / 'APIKEY.rtf'
        if not path.is_file():
            raise WeatherError('기상청 API 키가 없습니다. KMA_API_KEY를 설정하세요.')
        try:
            raw = subprocess.run(
                ['/usr/bin/textutil', '-convert', 'txt', '-stdout', str(path)],
                capture_output=True, text=True, check=True, timeout=5,
            ).stdout
        except (OSError, subprocess.SubprocessError):
            raise WeatherError('기상청 키 파일을 읽을 수 없습니다. KMA_API_KEY를 설정하세요.') from None
        lines = [line.strip().lstrip('\ufeff') for line in raw.splitlines() if line.strip()]
        candidates = []
        for index, line in enumerate(lines):
            parts = re.split('[:：]', line, maxsplit=1)
            if len(parts) != 2 or not re.search(r'기상청|\bkma\b|\bweather\b', parts[0], re.I):
                continue
            candidate = parts[1].strip()
            if not candidate and index + 1 < len(lines) and not re.search('[:：]', lines[index + 1]):
                candidate = lines[index + 1]
            candidates.append(candidate.strip('\"\' \r\n'))
        if len(set(candidates)) != 1 or not candidates[0]:
            raise WeatherError('APIKEY.rtf의 기상청 API 키 항목을 하나로 정리하세요.')
        value = candidates[0]
    # Both portal key displays are accepted; urlencode below always encodes once.
    value = urllib.parse.unquote(value.strip('\"\' \r\n'))
    if not re.fullmatch(r'[A-Za-z0-9_+./=\-]{8,512}', value):
        raise WeatherError('기상청 API 키의 형식을 확인하세요.')
    return value


def _fetch_json(url):
    request = urllib.request.Request(url, headers={'User-Agent': 'TashuOpsLocal/0.2'})
    try:
        with urllib.request.build_opener(NoRedirect()).open(request, timeout=12) as response:
            raw = response.read(1_000_001)
            if len(raw) > 1_000_000:
                raise WeatherError('기상청 응답 크기가 예상 범위를 벗어났습니다.')
            return json.loads(raw)
    except WeatherError:
        raise
    except Exception:
        raise WeatherError('기상청 API 연결 또는 응답을 확인할 수 없습니다.') from None


def _number(value, minimum=None, maximum=None):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number):
        return None
    if minimum is not None and number < minimum:
        return None
    if maximum is not None and number > maximum:
        return None
    return number


class WeatherClient:
    """Cache successful observations for ten minutes; briefly cache failures.

    Optional callables make clocks, credentials and transport independently
    testable. ``transport(url)`` must return an already-decoded JSON object.
    """

    def __init__(self, transport=None, now=None, monotonic=None, key_reader=None,
                 grid=DEFAULT_GRID, cache_seconds=600, error_cache_seconds=30):
        self.transport = transport or _fetch_json
        self.now = now or (lambda: datetime.now(timezone.utc))
        self.monotonic = monotonic or time.monotonic
        self.key_reader = key_reader or read_weather_key
        nx, ny = grid
        if not (isinstance(nx, int) and isinstance(ny, int) and 1 <= nx <= 149 and 1 <= ny <= 253):
            raise ValueError('기상청 격자 좌표가 유효하지 않습니다.')
        self.grid = {'nx': nx, 'ny': ny}
        self.cache_seconds = cache_seconds
        self.error_cache_seconds = error_cache_seconds
        self._cache = None
        self._lock = threading.Lock()

    def _empty(self, received):
        return {
            'status': 'unavailable', 'observedAt': None,
            'receivedAt': received.isoformat(), 'availableAt': received.isoformat(),
            'modelAvailableAt': None,
            **{field: None for field in CORE_FIELDS},
            'snowDepthCm': None, 'snowNew3hCm': None,
            'source': '기상청 초단기실황', 'sourceUrl': KMA_URL,
            'grid': dict(self.grid), 'spatialScope': '대전 대표 격자',
            'historicalSourceEquivalent': False,
            'unsupportedFields': ['snowDepthCm', 'snowNew3hCm'],
            'missingFields': list(CORE_FIELDS), 'cached': False,
            'cacheSeconds': self.cache_seconds,
            'availabilityPolicy': 'availableAt=수신 시각; modelAvailableAt=관측 시각+1시간(학습 정렬 가정)',
            'message': '',
        }

    def current(self, force=False):
        with self._lock:
            tick = self.monotonic()
            if not force and self._cache is not None:
                cached_tick, cached = self._cache
                ttl = self.cache_seconds if cached['status'] == 'live' else self.error_cache_seconds
                if tick - cached_tick < ttl:
                    result = copy.deepcopy(cached)
                    result['cached'] = True
                    return result
            received = self.now()
            if received.tzinfo is None:
                raise ValueError('WeatherClient.now must return a timezone-aware datetime.')
            received = received.astimezone(KST)
            result = self._empty(received)
            try:
                key = self.key_reader()
                # Match the one-hour observation availability lag used for
                # training. This also covers the normal publication delay.
                base = (received - timedelta(hours=1)).replace(minute=0, second=0, microsecond=0)
                # A no-data result
                # can fall back two further hours, never to a fabricated value.
                for hours_back in range(3):
                    observed = base - timedelta(hours=hours_back)
                    params = {
                        'serviceKey': key, 'pageNo': 1, 'numOfRows': 1000,
                        'dataType': 'JSON', 'base_date': observed.strftime('%Y%m%d'),
                        'base_time': observed.strftime('%H00'), **self.grid,
                    }
                    raw = self.transport(KMA_URL + '?' + urllib.parse.urlencode(params))
                    if not isinstance(raw, dict) or not isinstance(raw.get('response'), dict):
                        raise WeatherError('기상청 응답 형식이 예상과 다릅니다.')
                    response = raw['response']
                    code = str(response.get('header', {}).get('resultCode', ''))
                    if code in ('03', '3'):
                        continue
                    if code not in ('00', '0'):
                        raise WeatherError('기상청 API 인증 또는 서비스 응답을 확인하세요.')
                    items = response.get('body', {}).get('items', {})
                    items = items.get('item', []) if isinstance(items, dict) else []
                    if isinstance(items, dict):
                        items = [items]
                    if not isinstance(items, list) or not items:
                        continue
                    values = {}
                    for item in items:
                        if not isinstance(item, dict):
                            continue
                        if str(item.get('baseDate', params['base_date'])) != params['base_date']:
                            continue
                        if str(item.get('baseTime', params['base_time'])).zfill(4) != params['base_time']:
                            continue
                        values[item.get('category')] = item.get('obsrValue')
                    rain = values.get('RN1')
                    precipitation = _number(values.get('PTY'), 0, 7)
                    result.update({
                        'temperature': _number(values.get('T1H'), -80, 60),
                        'humidity': _number(values.get('REH'), 0, 100),
                        'windMs': _number(values.get('WSD'), 0, 150),
                        'rainMm': 0.0 if rain == '강수없음' else _number(rain, 0, 1000),
                        'precipitationType': int(precipitation) if precipitation is not None and precipitation.is_integer() else None,
                    })
                    if all(result[field] is None for field in CORE_FIELDS):
                        raise WeatherError('기상청 응답에 유효한 관측값이 없습니다.')
                    result.update({
                        'status': 'live', 'observedAt': observed.isoformat(),
                        'modelAvailableAt': (observed + timedelta(hours=1)).isoformat(),
                        'missingFields': [field for field in CORE_FIELDS if result[field] is None],
                        'fallbackHours': hours_back,
                        'message': '학습 조건에 맞춰 1시간 이상 지난 대전 대표 격자의 실제 관측값을 사용합니다. 적설·신적설은 이 API에서 제공하지 않습니다.',
                    })
                    break
                if result['status'] != 'live':
                    result['message'] = '최근 기상청 관측값이 아직 제공되지 않았습니다.'
            except WeatherError as error:
                result['message'] = str(error)
            except Exception:
                # Transport exceptions may contain serviceKey. Never stringify.
                result['message'] = '기상청 관측값을 불러오지 못했습니다.'
            self._cache = (self.monotonic(), copy.deepcopy(result))
            return result


_client = WeatherClient()


def current_weather(force=False):
    return _client.current(force=force)
