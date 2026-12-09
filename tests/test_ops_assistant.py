from datetime import datetime, timedelta
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from backend.api_client import APIError
from backend.event_adjustment import get_adjustment
from backend.event_documents import KST, search_events
from backend.live_archive import StockHistory
from backend.ops_assistant import AssistantInputError, _generate, _wants_nearby_stations, answer_assistant

NOW = datetime(2026, 11, 20, 18, 0, tzinfo=KST)
STATION = {'id': 'ST1', 'name': '테스트 대여소', 'lat': 36.3300, 'lng': 127.4313,
           'stock': 1, 'receivedAt': NOW.isoformat()}
PLAN = {'title': '재배치 작업안', 'status': 'ready', 'completedSteps': 1, 'durationMinutes': 18,
        'steps': [{'name': '차고', 'type': 'start', 'bikes': 0, 'loadAfter': 0, 'etaMinutes': 0},
                  {'name': '수거소', 'type': 'pickup', 'bikes': 4, 'loadAfter': 4, 'etaMinutes': 4},
                  {'name': '공급소', 'type': 'dropoff', 'bikes': 4, 'loadAfter': 0, 'etaMinutes': 15}]}
ROUTE_PLAN = {
    'status': 'running', 'completedSteps': 0, 'capacity': 20, 'durationMinutes': 26,
    'steps': [
        {'name': name, 'type': kind, 'bikes': bikes, 'loadAfter': load, 'etaMinutes': eta}
        for name, kind, bikes, load, eta in (
            ('둔산동 향촌아파트(101동)', 'start', 0, 0, 0),
            ('갈마동 갈마네거리(갈마초방면) 정류장', 'pickup', 4, 4, 2),
            ('둔산동 향촌아파트(101동)', 'dropoff', 4, 0, 5),
            ('둔산동 정부청사 입구(대덕대로)', 'pickup', 5, 5, 9),
            ('만년동 한밭수목원(서원)', 'dropoff', 5, 0, 14),
            ('만년동 만년네거리 상록수아파트 104동', 'pickup', 3, 3, 20),
            ('만년동 초원아파트105동 육교 밑', 'dropoff', 3, 0, 24),
        )
    ],
}
NEARBY = [
    {'id': 'ST1485', 'name': '관저동 건양대학교 청림학사', 'lat': 36.305223, 'lng': 127.344718, 'stock': 0},
    {'id': 'ST0817', 'name': '관저동 건양대학교병원', 'lat': 36.306045, 'lng': 127.340833, 'stock': 7},
    {'id': 'ST0246', 'name': '관저동 느리울마을 11단지 정류장(1114동)', 'lat': 36.302792, 'lng': 127.343594, 'stock': 3},
    {'id': 'ST0032', 'name': '관저동 관저더샵(109동)', 'lat': 36.293563, 'lng': 127.32834, 'stock': 4},
]


class OpsAssistantTests(unittest.TestCase):
    def test_nearby_station_requests_use_location_when_a_plan_exists(self):
        with patch('backend.ops_assistant.stations', return_value={'receivedAt': NOW.isoformat(), 'stations': NEARBY}), \
             patch('backend.ops_assistant._generate', side_effect=AssertionError('Nearby output uses verified facts')):
            result = answer_assistant({'mode': 'chat', 'question': '건양대 근처 대여소가 뭐뭐 있지',
                                       'plan': PLAN}, now=NOW)
            hospital = answer_assistant({'mode': 'chat', 'question': '건양대병원에서 가까운 타슈 대여소',
                                         'plan': PLAN}, now=NOW)
        self.assertEqual(result['tools'], ['nearby_stations'])
        self.assertNotIn('작업안', result['answer'])
        nearby = result['data']['nearbyStations']
        self.assertEqual(nearby['reference']['id'], 'ST1485')
        self.assertEqual(nearby['radiusM'], 1000)
        self.assertEqual([row['id'] for row in nearby['stations']], ['ST1485', 'ST0246', 'ST0817'])
        self.assertEqual(nearby['stations'][0]['stock'], 0)
        self.assertEqual(hospital['data']['nearbyStations']['reference']['id'], 'ST0817')
        self.assertFalse(_wants_nearby_stations('정동 대전역 대여소 주변 행사 알려줘'))

    def test_unresolved_location_and_explicit_work_plan_are_separate(self):
        with patch('backend.ops_assistant.stations', return_value={'stations': NEARBY}), \
             patch('backend.ops_assistant.model_name', return_value=''):
            for question in ('논산 건양대 근처 대여소 어디야?', '없는 대여소 재고 알려줘.'):
                result = answer_assistant({'mode': 'chat', 'question': question, 'plan': PLAN}, now=NOW)
                self.assertNotIn('work_plan', result['tools'])
                self.assertIn('찾지 못했습니다', result['answer'])
            plan = answer_assistant({'mode': 'chat', 'question': '다음 단계는 어디야?', 'plan': PLAN}, now=NOW)
        self.assertEqual(plan['tools'], ['work_plan'])
        self.assertIn('다음 단계 · 수거소', plan['answer'])

    def test_nearby_station_lookup_labels_stored_stock_on_api_failure(self):
        saved = {'receivedAt': NOW.isoformat(), 'stations': [
            {'id': row['id'], 'name': row['name'], 'lat': row['lat'], 'lng': row['lng'],
             'parking_count': row['stock']} for row in NEARBY
        ]}
        archive = SimpleNamespace(latest_stock=lambda: saved)
        with patch('backend.ops_assistant.stations', side_effect=APIError('unavailable')), \
             patch('backend.ops_assistant.runtime', return_value=SimpleNamespace(history=archive)):
            result = answer_assistant({'mode': 'chat', 'question': 'ST1485 주변에 있는 대여소'}, now=NOW)
        nearby = result['data']['nearbyStations']
        self.assertEqual(nearby['source'], 'snapshot')
        self.assertEqual(nearby['receivedAt'], saved['receivedAt'])
        self.assertIn('마지막 저장 재고', result['answer'])

    def test_station_amount_and_unsupported_event_are_explicit(self):
        prediction = {'asOf': NOW.isoformat(), 'stations': [{'id': 'ST1', 'demand30': {
            'targetStock': 6, 'replenish': 5, 'targetSource': 'model', 'sampleCount': 20,
            'collectable': 0, 'retainStock': 6}}]}
        with patch('backend.ops_assistant.stations', return_value={'stations': [STATION]}), \
             patch('backend.ops_assistant.predictions', return_value=prediction), \
             patch('backend.ops_assistant._generate', return_value='행사 자료를 참고해 주세요.'):
            result = answer_assistant({'mode': 'station', 'stationId': 'ST1'}, now=NOW)
        self.assertTrue(result['generated'])
        self.assertEqual(result['stationEvidence']['baseReplenish'], 5)
        self.assertIsNone(result['stationEvidence']['additionalBikes'])
        self.assertEqual(result['stationEvidence']['adjustmentStatus'], 'insufficient')
        self.assertIn('행사 추가량 미산정', result['answer'])
        self.assertIn('토토즐', result['sources'][0]['title'])

    def test_briefing_joins_cited_events_observed_weather_and_plan(self):
        weather = {'status': 'live', 'temperature': 7, 'observedAt': NOW.isoformat()}
        with patch('backend.ops_assistant.current_weather', return_value=weather), \
             patch('backend.ops_assistant._generate', side_effect=OSError):
            result = answer_assistant({'mode': 'briefing', 'plan': PLAN}, now=NOW)
        self.assertFalse(result['generated'])
        self.assertIn('기온 7℃', result['answer'])
        self.assertIn('수거 4대 · 공급 4대', result['answer'])
        self.assertIn('날씨누리', ' '.join(source['title'] for source in result['sources']))

    def test_chat_can_retrieve_simulated_events_with_provenance(self):
        date = '12월 12일'
        with patch('backend.ops_assistant.model_name', return_value='test-model'), \
             patch('backend.ops_assistant._generate', return_value='') as generate:
            normal = answer_assistant({'mode': 'chat', 'question': f'{date} 한화 경기'}, now=NOW)
            demo = answer_assistant({'mode': 'chat', 'question': f'{date} 가상 한화 경기'}, now=NOW)
        self.assertEqual(normal['data']['events'], [])
        self.assertIn('가상 시연 포함', demo['answer'])
        self.assertIn('보문 레이븐스', demo['answer'])
        self.assertEqual(demo['sources'], [])
        self.assertTrue(generate.call_args.args[3]['events'][0]['simulated'])

    def test_recent_activity_ranks_only_comparable_archive_samples(self):
        with TemporaryDirectory() as folder:
            history = StockHistory(Path(folder) / 'history.sqlite')
            observed = [(-11, 90, 2), (-9, 9, 2), (-8, 5, 3), (-2, 20, 8), (-1, 17, 9), (1, 100, 90)]
            for minute, first, second in observed:
                at = NOW + timedelta(minutes=minute)
                history.append({'receivedAt': at.isoformat(), 'stations': [
                    {'id': 'ST1', 'name': '정동 대전역', 'stock': first},
                    {'id': 'ST2', 'name': '시청', 'stock': second},
                ]})
            with patch('backend.ops_assistant.runtime', return_value=SimpleNamespace(history=history)), \
                 patch('backend.ops_assistant.stations', side_effect=AssertionError('No live station lookup')), \
                 patch('backend.ops_assistant.model_name', return_value=''):
                result = answer_assistant(
                    {'mode': 'chat', 'question': '10분전 이용이력이 가장 많은 대여소가 어디야'}, now=NOW)
                short = answer_assistant(
                    {'mode': 'chat', 'question': '최근 1분간 재고 변동이 가장 큰 대여소'}, now=NOW)
        self.assertEqual(result['tools'], ['stock_activity'])
        activity = result['data']['stockActivity']
        self.assertEqual(activity['snapshotCount'], 4)
        self.assertEqual(activity['excludedGaps'], 1)
        self.assertEqual([(row['id'], row['movement']) for row in activity['topStations']], [('ST1', 7)])
        self.assertIn('1위. 정동 대전역 · 총 변동 7대', result['answer'])
        self.assertIn('실제 대여 건수 미제공', result['answer'])
        self.assertIn('비교 가능한 연속 관측이 부족합니다', short['answer'])

    def test_upcoming_festival_request_returns_confirmed_dates_and_counts(self):
        now = NOW.replace(day=18)
        with patch('backend.ops_assistant.model_name', return_value='test-model'), \
             patch('backend.ops_assistant._generate', return_value='수집된 축제 일정을 참고해 주세요.'):
            result = answer_assistant({'mode': 'chat', 'question': '가장 가까운 축제 일정 5건'}, now=now)
            one = answer_assistant({'mode': 'chat', 'question': '다가오는 축제 일정 1건'}, now=now)
        self.assertEqual(result['tools'], ['event_search'])
        self.assertEqual([event['date'] for event in result['data']['events']],
                         ['2026-11-18', '2026-11-20', '2026-12-04'])
        self.assertTrue(all(event['eventType'] == '축제' and not event['simulated']
                            for event in result['data']['events']))
        self.assertEqual(len(result['sources']), 3)
        self.assertTrue(result['answer'].startswith('2026-11-18부터 대전 축제 일정 · 요청 5건 · 확인 3건'))
        self.assertIn('2026-12-04 · 2026 유성온천 크리스마스축제', result['answer'])
        self.assertEqual(len(one['data']['events']), 1)
        self.assertEqual(len(one['sources']), 1)

    def test_event_chat_ranks_named_festival_and_looks_up_acronym(self):
        with patch('backend.ops_assistant.model_name', return_value=''):
            bread = answer_assistant({'mode': 'chat', 'question': '10월 17일 대전 빵축제는 어디야?'}, now=NOW)
            design = answer_assistant({'mode': 'chat', 'question': 'DDF는 어디서 열려?'}, now=NOW)
        self.assertEqual(bread['data']['events'][0]['title'], '2026 대전 빵축제')
        self.assertEqual(design['tools'], ['event_search'])
        self.assertIn('한남대학교', design['data']['events'][0]['venue'])
        self.assertTrue(design['sources'])

    def test_event_chat_keeps_date_and_status_filters_with_sparse_queries(self):
        with patch('backend.ops_assistant.model_name', return_value=''):
            closed = answer_assistant({'mode': 'chat', 'question': '9월 25일 토토즐 푸드페스타 야시장'}, now=NOW)
            both = answer_assistant({'mode': 'chat', 'question': '12월 12일 가상 축제와 가상 야구 경기 둘 다'}, now=NOW)
        self.assertEqual(closed['data']['events'], [])
        self.assertEqual({row['eventType'] for row in both['data']['events']}, {'축제', '프로야구'})
        self.assertTrue(all(row['simulated'] for row in both['data']['events']))

    def test_event_chat_discards_model_claim_about_missing_venue(self):
        raw = json.dumps({'message': {'content': json.dumps({'summary': '행사 장소는 미공개입니다.'})}}).encode()
        with patch('backend.ops_assistant.model_name', return_value='test-model'), patch('backend.ops_assistant.build_opener') as opener:
            opener.return_value.open.return_value.__enter__.return_value.read.return_value = raw
            result = answer_assistant({'mode': 'chat', 'question': '5월 30일 대청호 장미 전시회 행사 장소가 어디야?'}, now=NOW)
        self.assertFalse(result['generated'])
        self.assertIn('대청호자연생태관', result['answer'])
        self.assertNotIn('행사 장소는 미공개', result['answer'])

    def test_model_receives_numbers_in_the_question(self):
        question = '10분 전부터 기록된 상위 대여소 1곳'
        response = {'message': {'content': json.dumps({'summary': '재고 변동 순위를 확인했습니다.'})}}
        with patch('backend.ops_assistant.build_opener') as opener:
            opener.return_value.open.return_value.__enter__.return_value.read.return_value = json.dumps(response).encode()
            _generate('test-model', 'chat', question, {'stockActivity': {'status': 'insufficient', 'topStations': []}})
        request = opener.return_value.open.call_args.args[0]
        self.assertEqual(question, json.loads(request.data)['messages'][1]['content'])

    def test_next_stop_and_policy_are_read_only(self):
        with patch('backend.ops_assistant._generate', return_value='계획에 따른 작업입니다.'):
            result = answer_assistant({'mode': 'chat', 'question': '이 작업안의 다음 방문은?', 'plan': PLAN}, now=NOW)
            summary = answer_assistant({'mode': 'work_summary', 'plan': PLAN}, now=NOW)
            policy = answer_assistant({'mode': 'chat', 'question': '수거 기준이 뭐야?'}, now=NOW)
        self.assertEqual(result['tools'], ['work_plan'])
        self.assertIn('다음 단계 · 수거소 · 수거', result['answer'])
        self.assertIn('1/3단계 완료', summary['answer'])
        self.assertIn('유지 재고', policy['answer'])

    def test_work_order_question_answers_directly_and_distinguishes_departure(self):
        with patch('backend.ops_assistant.stations', side_effect=AssertionError('Work order uses the active plan')), \
             patch('backend.ops_assistant._generate', side_effect=AssertionError('Work order uses verified facts')):
            result = answer_assistant({'mode': 'chat', 'question': '지금 작업 1순위가 둔산동 향촌아파트 맞지?',
                                       'plan': ROUTE_PLAN}, now=NOW)
            next_stop = answer_assistant({'mode': 'chat', 'question': '다음 단계는 수거야 공급이야?',
                                          'plan': {**ROUTE_PLAN, 'completedSteps': 2}}, now=NOW)
            first_pickup = answer_assistant({'mode': 'chat', 'question': '어디부터 먼저 수거해?',
                                             'plan': ROUTE_PLAN}, now=NOW)
        self.assertEqual(result['tools'], ['work_plan'])
        self.assertTrue(result['answer'].startswith('네. 현재 작업안의 보충 1순위는 둔산동 향촌아파트(101동)'))
        self.assertIn('공급 4대', result['answer'])
        self.assertIn('실제 다음 단계는 둔산동 향촌아파트(101동) · 출발', result['answer'])
        self.assertNotIn('계획 합계', result['answer'])
        self.assertIn('다음 단계 · 둔산동 향촌아파트(101동) · 공급 4대', next_stop['answer'])
        self.assertIn('다음 단계 · 갈마동 갈마네거리(갈마초방면) 정류장 · 수거 4대', first_pickup['answer'])

    def test_plan_move_resolves_neighborhood_and_checks_new_load(self):
        question = '만년동을 만저 수거하면 안될까'
        with patch('backend.ops_assistant.stations', side_effect=AssertionError('Work order uses the active plan')), \
             patch('backend.ops_assistant._generate', side_effect=AssertionError('Work order uses verified facts')):
            result = answer_assistant({'mode': 'chat', 'question': question, 'plan': ROUTE_PLAN}, now=NOW)
            limited = answer_assistant({'mode': 'chat', 'question': question,
                                         'plan': {**ROUTE_PLAN, 'capacity': 7}}, now=NOW)
            old_plan = {key: value for key, value in ROUTE_PLAN.items() if key != 'capacity'}
            without_capacity = answer_assistant({'mode': 'chat', 'question': question, 'plan': old_plan}, now=NOW)
            supply_first = answer_assistant({'mode': 'chat', 'question': '한밭수목원에 먼저 공급하면 안될까?',
                                              'plan': ROUTE_PLAN}, now=NOW)
        self.assertEqual(result['tools'], ['work_plan'])
        self.assertIn('만년동 만년네거리 상록수아파트 104동의 수거 3대는 현재 6단계', result['answer'])
        self.assertIn('최대 8대가 실려 차량 한도 20대 이내', result['answer'])
        self.assertIn('둔산동 향촌아파트(101동)에 공급하려면 1대가 더 필요', result['answer'])
        self.assertIn('이동 시간과 공급 마감은 경로를 다시 계산', result['answer'])
        self.assertIn('차량 한도 7대를 초과', limited['answer'])
        self.assertIn('차량 적재 한도가 최소 8대인지 확인', without_capacity['answer'])
        self.assertIn('한밭수목원(서원)의 공급에 5대가 부족', supply_first['answer'])

    def test_plan_move_handles_ambiguous_missing_and_completed_work(self):
        def ask(question, plan):
            return answer_assistant({'mode': 'chat', 'question': question, 'plan': plan}, now=NOW)['answer']

        with patch('backend.ops_assistant.stations', side_effect=AssertionError('Work order uses the active plan')):
            ambiguous = ask('만년동부터 먼저 공급하면 가능해?', ROUTE_PLAN)
            completed = ask('만년동 먼저 수거하면 가능해?', {**ROUTE_PLAN, 'completedSteps': 6})
            no_pickup = ask('만년동 한밭수목원에서 먼저 수거하면 가능해?', ROUTE_PLAN)
            no_plan = ask('만년동 먼저 수거하면 안될까?', None)
        self.assertIn('남은 공급 후보가 2단계', ambiguous)
        self.assertIn('수거는 이미 완료', completed)
        self.assertIn('그곳에서 수거하는 단계는 없습니다', no_pickup)
        self.assertIn('현재 화면에 확인할 작업안이 없습니다', no_plan)

    def test_adjusted_target_does_not_double_count_the_base(self):
        event = search_events({'date': '2026-03-12', 'q': '한화 삼성'})['events'][0]
        sample = {'period': '2026-03', 'rows': {'ST1': {'exhibition|weekday|start|0|60': [3, 4, 5, 8, 5, 2]}}}
        with patch('backend.event_adjustment._load_evidence', return_value=sample):
            result = get_adjustment('ST1', 60, [event], datetime(2026, 3, 12, 13, tzinfo=KST), 5)
            high = get_adjustment('ST1', 60, [event], datetime(2026, 3, 12, 13, tzinfo=KST), 9)
        self.assertEqual((result['additionalBikes'], result['adjustedTarget']), (3, 8))
        self.assertEqual(high['additionalBikes'], 0)

    def test_request_validation(self):
        for payload in ({'mode': []}, {'mode': 'chat', 'question': ' '},
                        {'mode': 'station', 'stationId': '../ST1'}, {'mode': 'briefing', 'horizonMinutes': 90}):
            with self.subTest(payload=payload), self.assertRaises(AssistantInputError):
                answer_assistant(payload, now=NOW)

    def test_history_observations_use_korean_time_without_falling_back_to_live_data(self):
        wanted = NOW - timedelta(days=1)
        receipt = wanted - timedelta(minutes=1)
        with TemporaryDirectory() as folder:
            history = StockHistory(Path(folder) / 'history.sqlite')
            history.append({'receivedAt': receipt.isoformat(), 'stations': [
                {'id': 'ST1234', 'name': '정동 대전역', 'stock': 7}]})
            history.append({'receivedAt': (wanted + timedelta(minutes=2)).isoformat(), 'stations': [
                {'id': 'ST1234', 'name': '정동 대전역', 'stock': 19}]})
            history.append_weather({'status': 'live', 'observedAt': (wanted - timedelta(hours=1)).isoformat(),
                                    'receivedAt': wanted.isoformat(), 'temperature': 8.5})
            with patch('backend.ops_assistant.runtime', return_value=SimpleNamespace(history=history)), \
                 patch('backend.ops_assistant.stations', side_effect=AssertionError('Live lookup should not happen')), \
                 patch('backend.ops_assistant.current_weather', side_effect=AssertionError('Live weather should not happen')), \
                 patch('backend.ops_assistant.model_name', return_value=''):
                exact = answer_assistant({'mode': 'chat', 'question': '어제 오후 6시 정동 대전역 재고 몇 대였어?'}, now=NOW)
                both = answer_assistant({'mode': 'chat', 'question': '11월 19일 18:00 ST1234의 재고와 날씨'}, now=NOW)
                missing = answer_assistant({'mode': 'chat', 'question': '어제 오후 5시 대전역 재고는?'}, now=NOW)
                latest = answer_assistant({'mode': 'chat', 'question': '어제 대전역 재고는?'}, now=NOW)
                future = answer_assistant({'mode': 'chat', 'question': '내일 오후 6시 대전역 재고는?'}, now=NOW)
        self.assertIn('재고 7대 · 실제 수신 2026-11-19 17:59:00', exact['answer'])
        self.assertEqual(both['tools'], ['weather_snapshot', 'stock_snapshot'])
        self.assertIn('기온 8.5℃', both['answer'])
        self.assertEqual(both['data']['snapshot']['재고']['stationId'], 'ST1234')
        self.assertIn('저장된 재고 관측이 없습니다', missing['answer'])
        self.assertIn('재고 19대', latest['answer'])
        self.assertIn('아직 지나지 않아', future['answer'])
