"""Retrieve Daejeon event evidence for the control center and future LLM tools."""

import json
import math
import re
import unicodedata
from calendar import monthrange
from datetime import date, datetime, time, timedelta, timezone
from functools import lru_cache
from urllib.parse import urlsplit

from .paths import ROOT


CORPUS = ROOT / 'rag/daejeon_events_hanwha_2026_2027_rag.json'
SIMULATED_CORPUS = CORPUS.with_name('daejeon_events_hanwha_2026_yearend_simulated_rag.json')
KST = timezone(timedelta(hours=9), 'KST')
EVENT_TYPES = {'축제', '행사', '프로야구'}
WEEKDAYS = '월화수목금토일'
RADIUS_KM = 1.0
RESULT_LIMIT = 12
SPARSE_NGRAMS = (2, 4)
SPARSE_MIN_SCORE = 0.18
SPARSE_RELATIVE_SCORE = 0.60


@lru_cache(maxsize=1)
def load_corpus():
    data = json.loads(CORPUS.read_text(encoding='utf-8-sig'))
    return data['collected_as_of'], tuple(data['documents'])


@lru_cache(maxsize=1)
def _load_simulated_documents():
    try:
        data = json.loads(SIMULATED_CORPUS.read_text(encoding='utf-8-sig'))
    except FileNotFoundError:
        return ()
    return tuple(data['documents'])


def _date(value):
    return date.fromisoformat(value) if value else None


def _instant(value):
    result = datetime.fromisoformat(value)
    if result.tzinfo is None:
        raise ValueError('검색 시각에 시간대를 포함하세요.')
    return result.astimezone(KST)


def _query_window(params):
    if 'month' in params:
        if any(key in params for key in ('date', 'from', 'to')):
            raise ValueError('월 검색은 날짜나 시간 범위와 함께 지정할 수 없습니다.')
        month = params['month']
        if not re.fullmatch(r'[0-9]{4}-[0-9]{2}', month):
            raise ValueError('검색할 월을 YYYY-MM 형식으로 지정하세요.')
        try:
            day = date.fromisoformat(month + '-01')
            start = datetime.combine(day, time.min, KST)
            return start, start + timedelta(days=monthrange(day.year, day.month)[1])
        except (ValueError, OverflowError):
            raise ValueError('검색할 연도와 월을 확인하세요.') from None
    day = params.get('date')
    start, end = params.get('from'), params.get('to')
    if start or end:
        if day or not (start and end):
            raise ValueError('조회 날짜 또는 시작·종료 시각을 지정하세요.')
        start, end = _instant(start), _instant(end)
    else:
        start = datetime.combine(_date(day) or datetime.now(KST).date(), time.min, KST)
        end = start + timedelta(days=1)
    if not start < end <= start + timedelta(days=7):
        raise ValueError('검색 기간을 7일 이내로 지정하세요.')
    return start, end


def _coordinates(params):
    lat, lng = params.get('lat'), params.get('lng')
    if lat is None and lng is None:
        return None
    if lat is None or lng is None:
        raise ValueError('위도와 경도를 함께 지정하세요.')
    lat, lng = float(lat), float(lng)
    if not -90 <= lat <= 90 or not -180 <= lng <= 180:
        raise ValueError('위도와 경도를 확인하세요.')
    return lat, lng


def _distance_km(origin, destination):
    lat1, lon1 = map(math.radians, origin)
    lat2, lon2 = map(math.radians, destination)
    squared = math.sin((lat2-lat1)/2)**2
    squared += math.cos(lat1)*math.cos(lat2)*math.sin((lon2-lon1)/2)**2
    return 6371 * 2 * math.asin(min(1, math.sqrt(squared)))


def _terms(value):
    value = unicodedata.normalize('NFKC', value).casefold()
    return re.findall(r'[\w]+', value)


def _relevance(record, terms):
    title = ' '.join(_terms(' '.join([record['title'], *record.get('aliases', [])])))
    text = ' '.join(_terms(f"{record['event_type']} {record['text']}"))
    if not all(term in title or term in text for term in terms):
        return -1
    return sum(term in title for term in terms)


@lru_cache(maxsize=1)
def event_acronyms():
    matches = {}
    for row in load_corpus()[1]:
        if row['event_type'] in EVENT_TYPES:
            for acronym in re.findall(r'\(([A-Z]{2,8})\)', row['title']):
                matches.setdefault(acronym.casefold(), set()).add(row['id'])
    return matches


@lru_cache(maxsize=6)
def _sparse_index(include_simulated, ngram_range):
    from sklearn.feature_extraction.text import TfidfVectorizer

    _, documents = load_corpus()
    if include_simulated:
        documents += _load_simulated_documents()
    records = [row for row in documents if row['event_type'] in EVENT_TYPES]
    if not records:
        return None, None, ()
    # Dates and operational status are checked separately. Index the names and
    # places without the boilerplate shared by the schedule and status text.
    passages = [
        ' '.join(_terms(' '.join(str(value or '') for value in (
            re.sub(r'^(?:\[가상·시연용\]\s*)?(?:20\d{2}(?:-\d{2}-\d{2}|년)?\s+)?', '', row['title']),
            *row.get('aliases', []), row.get('venue'), *row.get('districts', []), row.get('away_team'),
        ))))
        for row in records
    ]
    vectorizer = TfidfVectorizer(analyzer='char', ngram_range=ngram_range, norm='l2')
    return vectorizer, vectorizer.fit_transform(passages), tuple(row['id'] for row in records)


def _sparse_scores(query, include_simulated, ngram_range):
    vectorizer, matrix, ids = _sparse_index(include_simulated, ngram_range)
    if vectorizer is None:
        return {}
    terms = _terms(query)
    query_vector = vectorizer.transform([' '.join(terms)])
    scores = (matrix @ query_vector.T).tocoo()
    ranked = {ids[i]: float(score) for i, score in zip(scores.row, scores.data)}
    acronyms = event_acronyms()
    for term in terms:
        for doc_id in acronyms.get(term, ()):
            ranked[doc_id] = 1.0
    return ranked


def _hours(record, recurring):
    if isinstance(recurring, dict):
        return recurring.get('start_time'), recurring.get('end_time')
    if isinstance(recurring, str):
        match = re.fullmatch(r'(?:행사 기간 )?(\d{2}:\d{2})[~–](\d{2}:\d{2})', recurring)
        if match:
            return match.groups()
    if record['start_date'] == record['end_date']:
        return record.get('start_time'), record.get('end_time')
    return None, None


def _matching_schedule(record, start, end):
    actual_start, actual_end = record.get('actual_start_at'), record.get('actual_end_at')
    if actual_start and actual_end:
        opens, closes = _instant(actual_start), _instant(actual_end)
        if opens < end and start < closes:
            return opens.date().isoformat(), opens.strftime('%H:%M'), closes.strftime('%H:%M'), 'time'
        return None
    periods = record.get('scheduled_periods') or [record]
    recurring = record.get('recurrence')
    weekdays = recurring.get('weekdays', WEEKDAYS) if isinstance(recurring, dict) else WEEKDAYS
    opens_at, closes_at = _hours(record, recurring)
    day = start.date()
    if opens_at and closes_at and closes_at < opens_at and day > date.min:
        day -= timedelta(days=1)
    day = max(day, _date(min(period['start_date'] for period in periods)))
    last_day = _date(max(period['end_date'] for period in periods))
    while day <= last_day and datetime.combine(day, time.min, KST) < end:
        key = day.isoformat()
        if (WEEKDAYS[day.weekday()] in weekdays and key not in record.get('closed_dates', []) and
                any(period['start_date'] <= key <= period['end_date'] for period in periods)):
            if not (opens_at and closes_at):
                return key, opens_at, closes_at, 'date'
            opens = datetime.combine(day, time.fromisoformat(opens_at), KST)
            closes = datetime.combine(day, time.fromisoformat(closes_at), KST)
            if closes < opens:
                closes += timedelta(days=1)
            if opens < end and start < closes:
                return key, opens_at, closes_at, 'time'
        day += timedelta(days=1)
    return None


def search_events(params, *, upcoming_from=None, event_type=None, event_types=None,
                  all_dates=False, year=None, sparse_query=None, simulated_only=False,
                  ngram_range=SPARSE_NGRAMS, min_score=SPARSE_MIN_SCORE,
                  relative_score=SPARSE_RELATIVE_SCORE):
    """Return ranked passages with their matched schedule and citation."""
    monthly = 'month' in params
    chronological = monthly or upcoming_from is not None
    if upcoming_from is None and not all_dates:
        start, end = _query_window(params)
    origin = _coordinates(params)
    query = params.get('q', '').strip()
    if len(query) > 80:
        raise ValueError('검색어를 80자 이내로 입력하세요.')
    terms = _terms(query)
    if query and not terms:
        raise ValueError('행사명, 장소 또는 지역을 검색어로 입력하세요.')

    collected_as_of, documents = load_corpus()
    records = [(record, False) for record in documents]
    include_simulated = params.get('include_simulated') == '1'
    if include_simulated:
        records.extend((record, True) for record in _load_simulated_documents())
    if upcoming_from is not None:
        start = upcoming_from.astimezone(KST)
        last_day = max((record['end_date'] for record, _ in records if record.get('end_date')),
                       default=start.date().isoformat())
        end = datetime.combine(max(start.date(), _date(last_day)) + timedelta(days=1), time.min, KST)
    elif all_dates:
        dates = [record['start_date'] for record, _ in records if record['start_date']]
        start = datetime(year, 1, 1, tzinfo=KST) if year else datetime.combine(
            _date(min(dates, default=collected_as_of)), time.min, KST)
        dates = [record['end_date'] for record, _ in records if record['end_date']]
        end = datetime(year + 1, 1, 1, tzinfo=KST) if year else datetime.combine(
            _date(max(dates, default=collected_as_of)) + timedelta(days=1), time.min, KST)
    scores = _sparse_scores(sparse_query, include_simulated, ngram_range) if sparse_query else {}
    results = []
    for record, simulated in records:
        if (record['event_type'] not in EVENT_TYPES or not (record['start_date'] and record['end_date'])
                or 'cancelled' in (record.get('status'), record.get('status_as_of_date'))):
            continue
        if ((event_type and record['event_type'] != event_type)
                or (event_types and record['event_type'] not in event_types)
                or (simulated_only and not simulated)):
            continue
        relevance = scores.get(record['id'], 0.0) if sparse_query else _relevance(record, terms)
        if relevance < (min_score if sparse_query else 0):
            continue
        distance = None
        if origin:
            if not record.get('map_eligible'):
                continue
            distance = _distance_km(origin, (record['latitude'], record['longitude']))
            if distance > RADIUS_KM:
                continue
        schedule = _matching_schedule(record, start, end)
        if schedule is None:
            continue
        source_url = None
        if not simulated:
            source_url = record['source_url']
            source = urlsplit(source_url)
            if source.scheme not in {'http', 'https'} or not source.hostname:
                continue
        day, opens, closes, precision = schedule
        result = {
            'id': record['id'], 'title': record['title'], 'eventType': record['event_type'],
            'venue': record['venue'], 'date': day, 'startTime': opens, 'endTime': closes,
            'timePrecision': precision, 'distanceKm': round(distance, 2) if distance is not None else None,
            'sourceUrl': source_url, 'simulated': simulated, 'text': record['text'],
        }
        if chronological:
            order = (day, opens or '24:00', -relevance, distance or 0, record['id'])
        else:
            order = (-relevance, precision != 'time', distance or 0, day, opens or '', record['id'])
        results.append((order, result, relevance))
    if sparse_query and results:
        cutoff = max(relevance for _, _, relevance in results) * relative_score
        results = [row for row in results if row[2] >= cutoff]
    results.sort(key=lambda item: item[0])
    return {
        'collectedAsOf': collected_as_of, 'timezone': 'Asia/Seoul',
        'from': start.isoformat(), 'to': end.isoformat(), 'radiusKm': RADIUS_KM if origin else None,
        'total': len(results), 'events': [event for _, event, _ in (results if monthly else results[:RESULT_LIMIT])],
    }
