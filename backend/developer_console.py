"""Read-only collection inspection and validated retry settings for the local console."""

import os
import re

from .api_client import APIError, configured_key, read_key, station_quota
from .model_runtime import collection_status, runtime
from .weather_client import WeatherError, read_weather_key


def _key_information(variable, reader, *, show_details):
    try:
        value = reader()
        if not show_details:
            return {'configured': True}
        if os.environ.get(variable, '').strip():
            source = '환경 변수'
        elif configured_key(variable):
            source = '서버 자격 증명'
        else:
            source = '로컬 키 파일'
    except (APIError, WeatherError, OSError, UnicodeError):
        return {'configured': False}
    visible = 4 if len(value) >= 12 else 2
    return {'configured': True, 'masked': '••••••••' + value[-visible:], 'source': source}


def developer_status(*, can_edit):
    collector = collection_status()
    providers = []
    for kind, name, variable, reader in (
        ('stock', '타슈 재고 API', 'TASHU_API_KEY', read_key),
        ('weather', '기상청 날씨 API', 'KMA_API_KEY', read_weather_key),
    ):
        state = collector.get(kind, {})
        credential = _key_information(variable, reader, show_details=can_edit)
        providers.append({'id': kind, 'name': name, 'credential': credential,
                          'status': state.get('status', 'waiting'), 'error': state.get('error'),
                          'lastAttemptAt': state.get('lastAttemptAt'), 'lastSuccessAt': state.get('lastSuccessAt')})
    return {'canEdit': can_edit, 'collector': {'running': collector['running'], 'lastCycleAt': collector.get('lastCycleAt'),
                          'intervalSeconds': collector.get('intervalSeconds')},
            'archive': runtime().history.status(), 'providers': providers, 'quota': station_quota.status()}


def snapshot_page(kind, before=None):
    patterns = {'stock': r'[0-9]{1,12}', 'weather': r'[0-9a-f]{64}'}
    if kind not in patterns:
        raise ValueError('재고 또는 날씨 스냅샷을 선택하세요.')
    if before and not re.fullmatch(patterns[kind], before):
        raise ValueError('스냅샷 조회 위치를 확인하세요.')
    return runtime().history.snapshot_page(kind, before)
