# 운영 지침 검색 평가

## 라벨 범위

`operations_cases_labeled.json`은 원본 **operations_assistant_cases.json**의 40문항에 검색 라벨을 덧붙인 파일입니다. 원본의 질문, 요청값, `expected.tools`, `expected.fields`, `expected.answer_contains`는 모두 유지했습니다. 운영 지침 검색 대상은 6문항입니다.

| 문항 | 운영 규칙 | 관련 문서 ID |
|---|---|---|
| O19 | 기본 보충량 산정 | `ops_replenishment` |
| O21 | 수거 후 유지 재고 기준 | `ops_retention` |
| O23 | 기본 보충과 행사 보정 | `ops_replenishment`, `ops_event_adjustment` |
| O24 | 보충 후보 순위 기준 | `ops_priority` |
| O28 | 수거 순서 변경 제약 | `ops_route_order` |
| O29 | 공급 순서 변경 제약 | `ops_route_order` |

`reference_evidence`의 인용은 운영 문서에서 찾을 수 있는 직접 근거입니다. 원래 시나리오의 재고·날씨·적재 수량은 `expected.fields`를 사용합니다. 운영 지침 검색 대상 외의 34문항은 검색 실패로 점수화하지 않습니다. 브리핑의 행사 검색에는 별도의 행사 정답 ID가 필요합니다.

## 문서와 결과

- [운영 문서 목록과 출처](operations_policy_corpus.json)에는 팀 구현·설계 문서 8건과 타슈 공식 공개 안내 2건이 있습니다. 계산식과 시범 모델의 보충 기준은 팀 관제 구현에서 확인했습니다. 공식 안내는 대여소 조회·이용에 대한 공개 출처입니다.
- [검색 성능 요약](retrieval_summary.csv), [문항별 순위](retrieval_runs.jsonl), [평가 범위와 재현용 해시](retrieval_report.json)가 있습니다.
- 교수님 예제의 Sparse 문자 2–4그램 TF-IDF를 사용했습니다. 운영 문서 1건은 청크 1개이며 겹침은 0입니다. 정답 인용을 포함하는 청크와 문서가 일대일이라 이 범위에서는 문서와 청크 단위 수치가 같습니다.

| 비교 범위 | Precision@3 | Recall@3 | Hit@3 | MRR@3 |
|---|---:|---:|---:|---:|
| 운영 문서 10건 | 38.9% | 100% | 100% | 0.917 |
| 운영 문서 10건 + 기존 실제 행사 검색 대상 169건 | 38.9% | 100% | 100% | 0.833 |

통합 검색은 위 두 종류 문서를 함께 넘긴 오프라인 검증입니다. 이 경우 Top-1은 정답 문항 6개 중 4개에서 적중했고 Top-3에서는 6개에서 적중했습니다. O23은 응답에 필요한 기본 보충과 행사 보정 문서 두 개가 각각 2·3위에 나왔습니다. Top-5로 늘려도 Recall은 그대로이고 Precision은 23.3%였습니다. 표본은 6문항이며 같은 데이터에서 낸 지표라 실제 운영 질문 전체의 성능으로 확대 해석할 수 없습니다.

## PyCharm에서 운영 문서 검색

프로젝트 루트에서 교수님이 제공한 `Sparse_RAG_Final` 폴더를 찾아, 아래 `COURSE` 값에 그 경로를 넣습니다. Python 환경은 기존 프로젝트의 `.venv-model`을 사용합니다.

```sh
COURSE="/실제/경로/Sparse_RAG_Final"
.venv-model/bin/python "$COURSE/rag.py" \
  --settings rag/operations/settings.json \
  --chunks rag/operations/chunks.jsonl --interactive
```

기존 채팅 연결 위치는 `backend/ops_assistant.py`의 `_policy_facts()`와 각 도구에서 답변 문맥을 만드는 분기입니다. 운영 문서 검색을 연결할 때는 조회된 수량·시각은 기존 도구 응답을 사용하고, 정책 설명에는 검색된 운영 문서의 ID와 근거를 붙인 뒤 같은 라벨로 검증합니다. 공개 서버에 운영 문서 검색이 연결돼 있습니다. 실제 응답의 순위와 지표는 [공개 서버 실측](../../reports/배포_운영_RAG_실측.json)에서 확인할 수 있습니다.
