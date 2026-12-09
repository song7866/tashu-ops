"""Evaluate operations questions with fixed inputs and the live assistant code."""

import argparse
from contextlib import ExitStack
from datetime import datetime
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from backend import ops_assistant
from backend.api_client import APIError
from backend.live_archive import StockHistory

CASES = Path(__file__).with_name('operations_assistant_cases.json')
CATEGORIES = {
    'history': '재고 스냅샷',
    'activity': '이용·재고 변동',
    'nearby': '주변 대여소',
    'replenishment': '보충·수거 근거',
    'plan': '재배치 작업',
    'weather': '날씨 관측',
    'briefing': '통합 브리핑',
}
MISSING = object()


def _field(value, path):
    for key in path.split('.'):
        if isinstance(value, dict):
            value = value.get(key, MISSING)
        elif isinstance(value, list) and key.isdecimal() and int(key) < len(value):
            value = value[int(key)]
        else:
            return MISSING
    return value


def _stock_packet(station_rows, observation):
    received = observation['receivedAt']
    counts = observation['stock_by_station']
    return {'receivedAt': received, 'stations': [
        {**row, 'receivedAt': received, 'stock': counts[row['id']]} for row in station_rows
    ]}


def _score_case(case, result):
    expected = case['expected']
    found_tools = result['tools']
    missing_fields = [name for name, value in expected['fields'].items() if _field(result, name) != value]
    missing_text = [text for text in expected['answer_contains'] if text not in result['answer']]
    correct_tools = set(found_tools) == set(expected['tools'])
    return {
        'id': case['id'], 'group': case['group'], 'question': case['question'],
        'correct_tools': correct_tools, 'correct_answer': correct_tools and not (missing_fields or missing_text),
        'tools': found_tools, 'expected_tools': expected['tools'],
        'missing_fields': missing_fields, 'missing_text': missing_text,
        'answer': result['answer'], 'generated': result['generated'], 'model': result['model'],
    }


def evaluate(cases_path=CASES, *, collect_answers=False):
    raw = cases_path.read_bytes()
    fixture = json.loads(raw)
    cases = fixture['cases']
    now = datetime.fromisoformat(fixture['as_of'])
    if (not now.tzinfo or len({item['id'] for item in cases}) != len(cases)
            or {item['group'] for item in cases} != set(CATEGORIES)):
        raise ValueError('평가 시각, 문항 ID, 문항 그룹을 확인하세요.')
    packets = [_stock_packet(fixture['stations'], row) for row in fixture['stock_history']]
    rows = []
    with TemporaryDirectory(prefix='tashu-ops-eval-') as temp, ExitStack() as stack:
        history = StockHistory(Path(temp) / 'stock.sqlite', now=lambda: now)
        for packet in packets:
            history.append(packet)
        for weather in fixture['weather_history']:
            history.append_weather(weather)
        stack.enter_context(patch.object(ops_assistant, 'runtime', return_value=SimpleNamespace(history=history)))
        stack.enter_context(patch.object(ops_assistant, 'predictions', return_value=fixture['predictions']))
        stack.enter_context(patch.object(ops_assistant, 'current_weather', return_value=fixture['current_weather']))
        if not collect_answers:
            stack.enter_context(patch.object(ops_assistant, 'model_name', return_value=''))
        generate = ops_assistant._generate
        for case in cases:
            request = {'mode': 'chat', 'question': case['question'], 'plan': fixture['plan'],
                       **case.get('request', {})}
            source = {'side_effect': APIError('시연용 API 응답 없음')} if case.get('stock_unavailable') else {
                'return_value': packets[-1]
            }
            generation = {}

            def capture(model, mode, question, context):
                generation['llm_context'] = json.loads(ops_assistant._summary_facts(context))
                generation['generated_summary'] = generate(model, mode, question, context)
                return generation['generated_summary']

            with patch.object(ops_assistant, 'stations', **source), \
                    patch.object(ops_assistant, '_generate', capture):
                result = ops_assistant.answer_assistant(request, now=now)
            rows.append({**_score_case(case, result), **generation})

    groups = []
    for key, label in CATEGORIES.items():
        group = [row for row in rows if row['group'] == key]
        groups.append({
            'group': key, 'label': label, 'questions': len(group),
            'correct_tools': sum(row['correct_tools'] for row in group),
            'correct_answers': sum(row['correct_answer'] for row in group),
        })
    return {
        'as_of': fixture['as_of'], 'case_hash': sha256(raw).hexdigest(),
        'questions': len(rows), 'correct_tools': sum(row['correct_tools'] for row in rows),
        'correct_answers': sum(row['correct_answer'] for row in rows),
        'groups': groups, 'rows': rows,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--json', action='store_true', help='문항별 채점 결과를 출력합니다.')
    parser.add_argument('--answers', action='store_true', help='실제 Ollama의 안내 문장을 포함해 출력합니다.')
    args = parser.parse_args()
    result = evaluate(collect_answers=args.answers)
    if args.json or args.answers:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return
    size = result['questions']
    print(f"기준 {result['as_of']} · 도구 일치 {result['correct_tools']}/{size}"
          f" · 정답 근거·화면 확인 {result['correct_answers']}/{size}")
    for row in result['groups']:
        print(f"{row['label']}  도구 {row['correct_tools']}/{row['questions']}"
              f"  응답 {row['correct_answers']}/{row['questions']}")
    for row in result['rows']:
        if not row['correct_answer']:
            print(f"{row['id']}  {row['question']}")


if __name__ == '__main__':
    main()
