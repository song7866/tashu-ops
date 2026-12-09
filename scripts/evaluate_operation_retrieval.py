"""Measure operation-document rankings returned by the deployed chat."""

import argparse
import json
from pathlib import Path
from statistics import mean
from time import perf_counter, sleep
from urllib.error import URLError
from urllib.request import Request, urlopen

from backend.paths import ROOT


DEFAULT_CASES = ROOT / 'rag/operations/operations_cases_labeled.json'
DEFAULT_BASE_URL = 'http://127.0.0.1:8766'
TOP_K_VALUES = (1, 3)


def request_documents(endpoint, payload):
    request = Request(
        endpoint,
        data=json.dumps(payload, ensure_ascii=False).encode(),
        headers={'Content-Type': 'application/json'},
    )
    started = perf_counter()
    with urlopen(request, timeout=36) as response:
        result = json.load(response)
    elapsed = perf_counter() - started
    documents = result['data'].get('operationDocuments', [])
    return list(dict.fromkeys(document['id'] for document in documents)), elapsed


def score_documents(gold, ranked, k):
    ranks = [rank for rank, doc_id in enumerate(ranked[:k], start=1) if doc_id in gold]
    return {
        'precision': len(ranks) / k,
        'recall': len(ranks) / len(gold),
        'hit': int(bool(ranks)),
        'rr': 1 / ranks[0] if ranks else 0,
    }


def evaluate(fixture, endpoint):
    cases = [case for case in fixture['cases'] if case['policy_rag']['include_in_retrieval']]
    if not cases:
        raise ValueError('운영 문서 검색 라벨이 없습니다.')
    rows = []
    for case in cases:
        payload = {'mode': 'chat', 'question': case['question'], **case.get('request', {})}
        if case['group'] == 'plan':
            payload.setdefault('plan', fixture['plan'])
        try:
            ranked, elapsed = request_documents(endpoint, payload)
        except URLError as error:
            raise RuntimeError(f"{case['id']}의 서버 응답을 받지 못했습니다. {error}") from error
        gold = set(case['policy_rag']['relevant_document_ids'])
        rows.append({
            'id': case['id'],
            'question': case['question'],
            'gold': sorted(gold),
            'ranked': ranked,
            'response_seconds': round(elapsed, 3),
            'scores': {str(k): score_documents(gold, ranked, k) for k in TOP_K_VALUES},
        })
        print(f"{case['id']}  정답 {', '.join(sorted(gold))}  검색 {', '.join(ranked) or '없음'}", flush=True)
        if case is not cases[-1]:
            sleep(2)

    summary = []
    for k in TOP_K_VALUES:
        scores = [row['scores'][str(k)] for row in rows]
        summary.append({
            'k': k,
            'questions': len(rows),
            'precision': mean(score['precision'] for score in scores),
            'recall': mean(score['recall'] for score in scores),
            'hit': mean(score['hit'] for score in scores),
            'mrr': mean(score['rr'] for score in scores),
        })
    return {'endpoint': endpoint, 'summary': summary, 'results': rows}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base-url', default=DEFAULT_BASE_URL)
    parser.add_argument('--cases', type=Path, default=DEFAULT_CASES)
    parser.add_argument('--out', type=Path, help='문항별 결과와 평균 지표를 JSON으로 저장합니다.')
    args = parser.parse_args()
    fixture = json.loads(args.cases.read_text(encoding='utf-8-sig'))
    result = evaluate(fixture, args.base_url.rstrip('/') + '/api/assistant')
    for row in result['summary']:
        print(f"Top-{row['k']} · Precision {row['precision']:.1%} · Recall {row['recall']:.1%}"
              f" · Hit {row['hit']:.1%} · MRR {row['mrr']:.3f}")
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
