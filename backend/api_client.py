"""Fixed-destination clients. Secrets stay in this server process."""
import json
import math
import os
import re
import subprocess
import threading
import time
import urllib.request
from urllib.error import HTTPError
from datetime import datetime, timezone
from pathlib import Path
from .paths import ROOT
from .quota_policy import QuotaPolicy

TASHU_URL = 'https://bikeapp.tashu.or.kr:50041/v1/openapi/station'
ROUTE_URL = 'https://router.project-osrm.org/route/v1/driving/'
STATION_LIMIT_NOTICE = '타슈 API의 일일 호출 한도를 초과했습니다.'
_cache = {}
_lock = threading.Lock()
station_quota = QuotaPolicy()

class APIError(Exception):
    pass


class StationDailyLimitError(APIError):
    pass


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

def configured_key(name):
    value = os.environ.get(name, '').strip()
    directory = os.environ.get('CREDENTIALS_DIRECTORY')
    if not value and directory:
        try:
            value = (Path(directory) / name).read_text(encoding='ascii').strip()
        except FileNotFoundError:
            pass
    return value

def read_key():
    try:
        value = configured_key('TASHU_API_KEY')
    except (OSError, UnicodeError):
        raise APIError('타슈 서버의 인증 키를 읽을 수 없습니다.') from None
    if not value:
        path = ROOT / 'APIKEY.rtf'
        if not path.is_file():
            raise APIError('서버에 타슈 API 키가 없습니다.')
        try:
            value = subprocess.run(['/usr/bin/textutil', '-convert', 'txt', '-stdout', str(path)],capture_output=True, text=True, check=True, timeout=5).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            raise APIError('APIKEY.rtf를 읽을 수 없습니다. TASHU_API_KEY 환경 변수를 사용하세요.') from None
        # A shared file can contain keys for several services. Never select
        # the last value in the file: it may belong to the weather service.
        lines = [line.strip().lstrip('\ufeff') for line in value.splitlines() if line.strip()]
        candidates = []
        for index, line in enumerate(lines):
            parts = re.split('[:：]', line, maxsplit=1)
            if len(parts) == 2 and re.search(r'타슈|\btashu\b', parts[0], re.IGNORECASE):
                candidate = parts[1].strip()
                if not candidate and index + 1 < len(lines) and not re.search('[:：]', lines[index + 1]):
                    candidate = lines[index + 1]
                candidates.append(candidate.strip('"\' \r\n'))
        if candidates:
            if len(set(candidates)) != 1 or not candidates[0]:
                raise APIError('APIKEY.rtf의 타슈 키 항목을 하나로 정리하세요.')
            value = candidates[0]
        elif len(lines) == 1 and not re.search('[:：]', lines[0]):
            value = lines[0]
        else:
            raise APIError('APIKEY.rtf에 타슈 API 키 항목이 없습니다.')
    value = value.strip('"\' \r\n')
    if not re.fullmatch(r'[A-Za-z0-9_+./=\-]{8,512}', value):
        raise APIError('타슈 API 키 파일의 형식을 확인하세요.')
    return value

def get_json(url, headers=None):
    request = urllib.request.Request(url, headers={'User-Agent':'TashuOpsLocal/0.2', **(headers or {})})
    try:
        with urllib.request.build_opener(NoRedirect()).open(request, timeout=15) as response:
            raw = response.read(8_000_001)
            if len(raw) > 8_000_000:
                raise APIError('외부 응답이 너무 큽니다.')
            return json.loads(raw)
    except APIError:
        raise
    except HTTPError as error:
        if url == TASHU_URL and error.code in (400, 429):
            try:
                with error:
                    payload = json.loads(error.read(4096))
            except (ValueError, OSError):
                payload = None
            message = payload.get('message') if isinstance(payload, dict) else None
            if isinstance(message, str) and '일일호출제한' in re.sub(r'\s+', '', message) and '초과' in message:
                raise StationDailyLimitError(STATION_LIMIT_NOTICE) from None
        error.close()
        raise APIError('외부 API 응답을 받지 못했습니다. 연결과 인증 설정을 확인하세요.') from None
    except Exception:
        raise APIError('외부 API 응답을 받지 못했습니다. 연결과 인증 설정을 확인하세요.') from None

def stations():
    with _lock:
        if 'stations' in _cache and time.monotonic() - _cache['stations'][0] < 60:
            return {**_cache['stations'][1], 'cached':True}
        key = read_key()
        if not station_quota.allow_request():
            raise StationDailyLimitError(STATION_LIMIT_NOTICE)
        try:
            raw = get_json(TASHU_URL, {'api-token':key})
        except StationDailyLimitError:
            station_quota.reached_limit()
            raise
        if not isinstance(raw, dict) or not isinstance(raw.get('results'), list):
            raise APIError('타슈 대여소 응답 형식이 예상과 다릅니다.')
        if raw.get('next'):
            raise APIError('타슈 API가 페이지 응답으로 변경되어 전체 조회 처리가 필요합니다.')
        received = datetime.now(timezone.utc).isoformat()
        items, seen = [], set()
        for s in raw['results']:
            try:
                lat, lng, stock = float(s['x_pos']), float(s['y_pos']), int(s['parking_count'])
                station_id = str(s['id'])
                if station_id in seen or not (33 <= lat <= 39.5 and 124 <= lng <= 132) or stock < 0:
                    continue
                address = str(s.get('address') or '')
                match = re.search(r'(유성구|서구|중구|동구|대덕구)', address)
                items.append({'id':station_id, 'name':str(s.get('name') or station_id).strip(), 'address':address, 'district':match.group(1) if match else '미분류', 'lat':lat, 'lng':lng, 'stock':stock, 'forecast30':None, 'forecast60':None, 'observedAt':None, 'receivedAt':received})
                seen.add(station_id)
            except (KeyError, ValueError, TypeError):
                continue
        if not items:
            raise APIError('유효한 타슈 대여소가 없습니다.')
        result = {'dataMode':'live','source':'Tashu OpenAPI','receivedAt':received,'count':len(items),'sourceCount':raw.get('count'), 'skippedCount':len(raw['results'])-len(items),'stations':items,'cached':False,'cacheSeconds':60}
        _cache['stations'] = (time.monotonic(), result)
        station_quota.recovered()
        return result

def route(points_text):
    try:
        points = [tuple(map(float, pair.split(','))) for pair in points_text.split(';')]
        if not 2 <= len(points) <= 12:
            raise ValueError()
        for p in points:
            if len(p) != 2 or not all(math.isfinite(x) for x in p) or not (124 <= p[0] <= 132 and 33 <= p[1] <= 39.5):
                raise ValueError()
    except (TypeError, ValueError):
        raise APIError('경로에는 한국 범위의 경도,위도 2~12개가 필요합니다.') from None
    canonical = ';'.join('%.6f,%.6f' % p for p in points)
    key = 'route:' + canonical
    with _lock:
        cached = _cache.get(key)
        if cached and time.monotonic()-cached[0] < 300:
            return cached[1]
    raw = get_json(ROUTE_URL + canonical + '?overview=full&geometries=geojson&steps=false')
    if raw.get('code') != 'Ok' or not raw.get('routes'):
        raise APIError('해당 지점을 연결하는 도로 경로를 찾지 못했습니다.')
    r = raw['routes'][0]
    result = {'geometry':r['geometry'],'distanceMeters':r['distance'],'durationSeconds':r['duration'],'legs':[{'durationSeconds':leg['duration'],'distanceMeters':leg['distance']} for leg in r['legs']], 'source':'OSRM / OpenStreetMap', 'trafficAware':False}
    with _lock:
        if len(_cache)>150:
            for k in list(_cache):
                if k.startswith('route:'):
                    del _cache[k]
        _cache[key]=(time.monotonic(),result)
    return result
