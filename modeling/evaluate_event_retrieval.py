"""Measure the event documents ranked by the actual rebalancing chat lookup."""

import argparse
from collections import Counter
from contextlib import ExitStack
from datetime import datetime
from functools import partial
from hashlib import sha256
from itertools import product
import json
from pathlib import Path
from statistics import mean
from unittest.mock import patch

from backend import event_documents
from backend import ops_assistant


CASES = Path(__file__).with_name('event_retrieval_cases.json')
TEST_CASES = CASES.with_name('event_retrieval_test_cases.json')
EXPANDED_CASES = CASES.with_name('event_retrieval_expanded_cases.json')
SEARCH_CONFIGS = tuple(product(((2, 4), (2, 3), (3, 5)), (0.18, 0.10, 0.25)))
K_VALUES = (1, 3, 5)
GROUP_LABELS = {'official': '공식 일정', 'simulated': '가상 일정', 'multiple': '복수 문서'}
NO_MATCH_REASONS = {'cancelled', 'not_announced', 'simulated_only', 'closed_date', 'date_mismatch', 'out_of_corpus'}


def _identity(event):
    # The chat response carries these fields through from the retrieved document.
    return event['title'], event['text']


def _corpus_index():
    by_id, by_identity, fingerprints = {}, {}, {}
    for path in (event_documents.CORPUS, event_documents.SIMULATED_CORPUS):
        raw = path.read_bytes()
        fingerprints[path.name] = sha256(raw).hexdigest()
        for row in json.loads(raw.decode('utf-8-sig'))['documents']:
            doc_id = row['id']
            identity = _identity(row)
            if doc_id in by_id or identity in by_identity:
                raise ValueError(f'행사 문서를 고유하게 식별할 수 없습니다. {doc_id}')
            by_id[doc_id] = row
            by_identity[identity] = doc_id
    return by_id, by_identity, fingerprints


def _validate_labels(case, by_id):
    case_id, group, gold = case['id'], case['group'], case['gold']
    if 'reference_answer' in case:
        excerpts = case.get('reference_evidence', [])
        if (not case['reference_answer'].strip() or [item['id'] for item in excerpts] != gold
                or any(not item['quote'] or item['id'] not in by_id
                       or item['quote'] not in by_id[item['id']]['text'] for item in excerpts)):
            raise ValueError(f'정답 문장과 근거 인용을 확인하세요. {case_id}')
    if group == 'no_match':
        reason = case.get('no_match_reason')
        evidence = case.get('evidence_ids', [])
        if (gold or reason not in NO_MATCH_REASONS or not case.get('note')
                or bool(evidence) != (reason != 'out_of_corpus')
                or any(doc_id not in by_id for doc_id in evidence)):
            raise ValueError(f'일정 없음 라벨과 출처를 확인하세요. {case_id}')
        return
    if (group not in GROUP_LABELS or len(gold) < 1 or len(gold) != len(set(gold))
            or (len(gold) > 1) != (group == 'multiple')):
        raise ValueError(f'질문 유형과 정답 문서 수를 확인하세요. {case_id}')
    for doc_id in gold:
        row = by_id.get(doc_id)
        if (not row or not row.get('start_date') or not row.get('end_date')
                or row['event_type'] not in event_documents.EVENT_TYPES
                or 'cancelled' in (row.get('status'), row.get('status_as_of_date'))
                or (group != 'multiple' and bool(row.get('is_synthetic')) != (group == 'simulated'))):
            raise ValueError(f'정답 일정 문서를 확인하세요. {case_id}: {doc_id}')


def _document_evidence(row):
    fields = ('id', 'title', 'event_type', 'venue', 'source_url', 'start_date', 'end_date',
              'planned_start_date', 'status', 'status_as_of_date', 'recurrence',
              'scheduled_periods', 'closed_dates', 'is_synthetic')
    return {field: row[field] for field in fields if field in row}


def _baseline(question, now):
    """Reproduce the chat event lookup before natural-language ranking."""
    demo = any(word in question for word in ('가상', '시연'))
    if not demo and not any(word in question for word in ('행사', '축제', '야구', '경기', '토토즐', '한화', '브리핑')):
        return False, []
    day = ops_assistant._date_requested(question, now)
    query = next((keyword for trigger, keyword in (
        ('토토즐', '토토즐'), ('한화', '한화'), ('야구', '한화'), ('크리스마스', '크리스마스'), ('축제', '축제')
    ) if trigger in question), '')
    upcoming = any(word in question for word in ('가까운', '다가오는', '예정된', '앞으로', '다음 축제', '다음 경기'))
    count = ops_assistant._EVENT_COUNT.search(question)
    limit = int(count[1]) if count else 5 if upcoming else 6
    params = {'q': query, 'include_simulated': '1' if demo else '0'}
    if upcoming:
        start = max(now, datetime.combine(day, datetime.min.time(), event_documents.KST))
        event_type = '축제' if '축제' in question else '프로야구' if '야구' in question else None
        packet = event_documents.search_events(params, upcoming_from=start, event_type=event_type)
    else:
        packet = event_documents.search_events({**params, 'date': day.isoformat()})
    return True, packet['events'][:limit]


def _run_case(case, now, index, by_id, *, baseline=False, collect_answers=False):
    _validate_labels(case, by_id)
    gold = case['gold']
    answer_details = {}
    if baseline:
        searched, events = _baseline(case['question'], now)
    else:
        payload = {'mode': 'chat', 'question': case['question']}
        if collect_answers:
            generate = ops_assistant._generate

            def capture(model, mode, question, context):
                answer_details['llm_context'] = json.loads(ops_assistant._summary_facts(context))
                answer_details['generated_summary'] = generate(model, mode, question, context)
                return answer_details['generated_summary']

            with patch.object(ops_assistant, '_generate', capture):
                result = ops_assistant.answer_assistant(payload, now=now)
            answer_details.update(answer=result['answer'], generated=result['generated'], model=result['model'])
        else:
            result = ops_assistant.answer_assistant(payload, now=now)
        searched = 'event_search' in result['tools']
        events = result['data'].get('events')
    if searched and events is None:
        raise RuntimeError(f'행사 문서 조회에 실패했습니다. {case["id"]}')
    retrieved = [index[_identity(event)] for event in events or []]
    return {
        **case, **answer_details, 'searched': searched, 'retrieved': retrieved,
        'retrieved_titles': [by_id[doc_id]['title'] for doc_id in retrieved],
        'gold_titles': [by_id[doc_id]['title'] for doc_id in gold],
        'label_evidence': [_document_evidence(by_id[doc_id]) for doc_id in (gold or case['evidence_ids'])],
        'ranks': {doc_id: retrieved.index(doc_id) + 1 for doc_id in gold if doc_id in retrieved},
    }


def _metrics(rows):
    if not rows:
        return {}
    scores = {}
    for k in K_VALUES:
        matched = [len(set(row['gold']).intersection(row['retrieved'][:k])) for row in rows]
        first_ranks = [min(row['ranks'].values(), default=k + 1) for row in rows]
        hits = sum(count > 0 for count in matched)
        scores[k] = {
            'hits': hits, 'hit_rate': hits / len(rows),
            'recall': mean(count / len(row['gold']) for count, row in zip(matched, rows)),
            'mrr': mean(1 / rank if rank <= k else 0 for rank in first_ranks),
            'full_hits': sum(count == len(row['gold']) for count, row in zip(matched, rows)),
        }
    return scores


def _unexpected_lookup(*args, **kwargs):
    raise RuntimeError('행사 평가 중 행사 외 조회가 호출됐습니다. 질문과 평가 범위를 확인하세요.')


def evaluate(cases_path=CASES, *, baseline=False, config=None, collect_answers=False):
    raw = cases_path.read_bytes()
    fixture = json.loads(raw)
    now = datetime.fromisoformat(fixture['as_of'])
    if now.tzinfo is None:
        raise ValueError('평가 기준 시각에 시간대를 지정하세요.')
    identifiers = Counter(case['id'] for case in fixture['cases'])
    if any(count > 1 for count in identifiers.values()):
        raise ValueError('평가 질문 ID가 중복됐습니다.')
    by_id, index, fingerprints = _corpus_index()
    with ExitStack() as stack:
        if not collect_answers:
            stack.enter_context(patch.object(ops_assistant, 'model_name', return_value=''))
        for name in ('stations', 'current_weather', 'runtime', 'predictions'):
            stack.enter_context(patch.object(ops_assistant, name, side_effect=_unexpected_lookup))
        if config:
            ngrams, minimum = config
            stack.enter_context(patch.object(ops_assistant, 'search_events', partial(
                event_documents.search_events, ngram_range=ngrams, min_score=minimum)))
        rows = [_run_case(case, now, index, by_id, baseline=baseline, collect_answers=collect_answers)
                for case in fixture['cases']]

    positives = [row for row in rows if row['gold']]
    negatives = [row for row in rows if not row['gold']]
    empty = sum(row['searched'] and not row['retrieved'] for row in negatives)
    return {
        'split': fixture.get('split', 'dev'), 'label_version': fixture['label_version'], 'as_of': fixture['as_of'],
        'case_hash': sha256(raw).hexdigest(), 'corpus_hashes': fingerprints,
        'questions': len(rows), 'positive_questions': len(positives), 'metrics': _metrics(positives),
        'groups': {name: _metrics([row for row in positives if row['group'] == name])
                   for name in GROUP_LABELS},
        'no_match': {'correct_empty': empty, 'questions': len(negatives)},
        'rows': rows,
    }


def compare(cases_path=EXPANDED_CASES):
    tuning = []
    for config in SEARCH_CONFIGS:
        score = evaluate(config=config)
        tuning.append({'config': config, 'top5': score['metrics'][5], 'no_match': score['no_match']})
    best = max(tuning, key=lambda row: (
        row['top5']['recall'], row['no_match']['correct_empty'], row['top5']['mrr']))
    return {
        'chosen': best['config'],
        'deployed': (event_documents.SPARSE_NGRAMS, event_documents.SPARSE_MIN_SCORE),
        'tuning': tuning,
        'dev_baseline': evaluate(baseline=True),
        'test_baseline': evaluate(cases_path, baseline=True),
        'test_selected': evaluate(cases_path),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--json', action='store_true', help='기록별 결과까지 JSON으로 출력합니다.')
    group = parser.add_mutually_exclusive_group()
    group.add_argument('--compare', action='store_true', help='개발용 설정 비교와 현재 배포 설정의 시험 결과를 출력합니다.')
    group.add_argument('--test', action='store_true', help='현재 배포 설정으로 시험 문항을 평가합니다.')
    parser.add_argument('--test-set', choices=('expanded', 'pilot'), default='expanded',
                        help='확장 60문항 또는 기존 점검 14문항을 사용합니다.')
    parser.add_argument('--answers', action='store_true', help='시험 세트와 실제 Ollama 답변을 수동 채점용 JSON으로 출력합니다.')
    args = parser.parse_args()
    test_cases = EXPANDED_CASES if args.test_set == 'expanded' else TEST_CASES
    if args.compare:
        result = compare(test_cases)
        if args.json:
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return
        for row in result['tuning']:
            ngrams, minimum = row['config']
            print(f"개발 세트  문자 {ngrams[0]}–{ngrams[1]}그램 · 기준 {minimum:.2f}"
                  f"  Recall@5 {row['top5']['recall']:.1%}  MRR@5 {row['top5']['mrr']:.3f}"
                  f"  일정 없음 {row['no_match']['correct_empty']}/{row['no_match']['questions']}")
        print(f"개발 선택 설정 {result['chosen']} · 배포 설정 {result['deployed']}")
        for key, label in (('test_baseline', '기존 검색'), ('test_selected', '배포 설정')):
            score = result[key]['metrics'][5]
            empty = result[key]['no_match']
            print(f"시험 세트  {label}  Hit@5 {score['hit_rate']:.1%}  Recall@5 {score['recall']:.1%}"
                  f"  MRR@5 {score['mrr']:.3f}  일정 없음 {empty['correct_empty']}/{empty['questions']}")
        return
    value = evaluate(test_cases if args.test or args.answers else CASES, collect_answers=args.answers)
    if args.json or args.answers:
        print(json.dumps(value, ensure_ascii=False, indent=2))
        return
    print(f"평가 기준 {value['as_of']} · 질문 {value['questions']}건 · 정답 문서가 있는 질문 {value['positive_questions']}건")
    for k, score in value['metrics'].items():
        print(f"Top-{k}  Hit@{k} {score['hit_rate']:.1%} ({score['hits']}/{value['positive_questions']})"
              f"  Recall@{k} {score['recall']:.1%}  MRR@{k} {score['mrr']:.3f}"
              f"  전체 정답 {score['full_hits']}/{value['positive_questions']}")
    for group, label in GROUP_LABELS.items():
        score = value['groups'][group].get(5)
        if score:
            print(f"{label}  Hit@5 {score['hit_rate']:.1%}  Recall@5 {score['recall']:.1%}")
    empty = value['no_match']
    print(f"일정 없음 질문에서 빈 검색 결과 {empty['correct_empty']}/{empty['questions']}")
    for row in value['rows']:
        if row['gold'] and len(set(row['retrieved'][:5]).intersection(row['gold'])) < len(row['gold']):
            print(f"{row['id']}  Top-5 일부 또는 전체 누락 · {row['question']}")
        if not row['gold'] and (not row['searched'] or row['retrieved']):
            print(f"{row['id']}  일정 없음 처리 실패 · {row['question']}")


if __name__ == '__main__':
    main()
