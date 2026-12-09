# TASHU OPS 서버 모델 명세서 · v0.8

작성·확인일: **2026-11-18, 한국 시간(KST)**  
프로젝트: `tashu-control-center`  
범위: 현재 서버에 연결된 **모델 파일 7개 / 개별 학습 추정기 10개**의 역할, 입력, 출력, 하이퍼파라미터, 학습·평가, 운영 연결.

이 문서는 실제 `selected.joblib`의 모델 클래스·`feature_columns`·`get_params(deep=False)`와 학습/추론 코드, 저장된 평가 결과를 대조해 작성했다. 예시 코드의 기본값이나 과거 `first_run` 결과를 현재 모델 설정으로 취급하지 않았다. 인증키는 포함하지 않는다.

## 목차

1. [모델 전체 목록](#1-모델-전체-목록)
2. [데이터와 GT의 구분](#2-데이터와-gt의-구분)
3. [필요 재고 모델 3개](#3-필요-재고-모델-3개)
4. [미래 재고 모델 2개](#4-미래-재고-모델-2개)
5. [새 부족 분류 모델 2개](#5-새-부족-분류-모델-2개)
6. [학습·검증·평가 방법과 결과](#6-학습검증평가-방법과-결과)
7. [서버·UI에서 사용하는 계산과 변수](#7-서버ui에서-사용하는-계산과-변수)
8. [운영 제약과 미연결 기능](#8-운영-제약과-미연결-기능)
9. [전체 하이퍼파라미터 원문](#9-전체-하이퍼파라미터-원문)
10. [파일·버전·재현 근거](#10-파일버전재현-근거)

## 1. 모델 전체 목록

**필요 재고**는 앞으로 이용에 대응하기 위해 시작 시점에 확보할 양이고, **미래 재고**는 실제 현재 재고에서 출발해 나중에 남을 양이다. 서로 다른 정답으로 학습한 모델이다.

| ID | 종류 | 예측 대상 | 직접 출력 또는 서버 필드 | 역할 |
| --- | --- | --- | --- | --- |
| N30 | LightGBM 회귀 | 30분 구간 필요 시작 재고 | Q80 권장량 / Q90 유지 후보 | 보충·수거 기준 |
| N60 | HistGradientBoosting 회귀 | 60분 구간 필요 시작 재고 | Q80 권장량 / Q90 유지 후보 | 보충·수거 기준 |
| N90 | LightGBM 회귀 | 90분 구간 필요 시작 재고 | Q80 권장량 / Q90 유지 후보 | 비정각 60분 대응 포함 구간 |
| S30 | HistGradientBoosting 회귀 | 정확히 30분 뒤 재고 | forecast30 | 재고 참고·수거량 제한 |
| S60 | HistGradientBoosting 회귀 | 정확히 60분 뒤 재고 | forecast60 | 재고 참고·수거량 제한 |
| C30 | LightGBM 분류 | 정확히 30분 뒤 새 부족 | risk30 / riskAlert30 | 공급지 수거 제한 |
| C60 | HistGradientBoosting 분류 | 정확히 60분 뒤 새 부족 | risk60 / riskAlert60 | 공급지 수거 제한 |

- N30/N60/N90는 파일마다 Q80·Q90 추정기가 각각 1개씩 있어 총 6개다.
- S30/S60/C30/C60은 파일마다 추정기 1개씩, 총 4개다.
- 필요 재고 버전: `required-stock-context-v1`. 기존 재고·분류 버전: `stock-residual-v2+shortage-v2`.
- 필요 재고 모델은 중간평가용 **시범 활성화** 상태다. 검증에서 통계 기준선보다 우수했기 때문에 승격한 모델은 아니다.
- 7개 파일이 연결되어 있어도 모든 파일을 매 요청 동시에 추론하지는 않는다. 필요 재고는 현재 시각에 맞는 2개 구간 파일을 지연 로딩하고, 각 파일의 Q80/Q90를 추론한다. 기존 재고·분류 4개는 별도로 사용한다.

## 2. 데이터와 GT의 구분

| 대상 | 주요 데이터 | 학습 정답(GT) | 해석 |
| --- | --- | --- | --- |
| N30/N60/N90 | 공공 대여·반납 이력의 대여소별 30분 집계 + 과거 날씨 + 달력 | 관측 완료 이용을 처리하는 데 필요한 보수적 시작 재고 | 실제 미충족 수요, 미래 잔여 재고와 다름 |
| S30/S60 | 직접 수집한 재고 스냅샷 GT + 과거 재고·좌표·환경 특징 | 미래 관측 재고 − 현재 관측 재고 | API 관측 재고의 변화량 |
| C30/C60 | 동일한 재고 스냅샷 GT 중 현재 재고 >3인 행 | 미래 관측 재고 ≤3이면 1, 아니면 0 | 현재 충분한 곳이 미래 시점에 부족해지는지 |

필요 재고 자료는 `dataset/trip_ground_truth/trip_ground_truth.sqlite`, 재고 GT는 `dataset/tashu_ground_truth/ground_truth/tashu_gt_all.csv`를 바탕으로 한다. 원천이 없는 구간을 0건·0대로 메우지 않는다. 실제 관측 0과 결측을 구분한다.

### 2.1 필요 시작 재고 GT 수식

30분 구간 j의 완료 대여 건수를 Rj, 완료 반납 건수를 Bj라고 하면, H분 창의 필요 시작 재고 YH는 다음과 같다.

```text
YH = max(0, max_j [ Σ(i<j)(Ri − Bi) + Rj ])
30분: Y30 = R0
60분: Y60 = max(0, R0, R0 − B0 + R1)
90분: Y90 = max(0, R0, R0 − B0 + R1, R0 − B0 + R1 − B1 + R2)
```

구간 안의 정확한 대여·반납 순서를 모르므로 **각 30분 안에서는 대여가 먼저, 반납이 나중**이라고 가정한다. 이미 완료된 이용 이력에서 재구성한 값이며, 자전거가 없어 이용하지 못한 사람 수는 포함하지 않는다.

## 3. 필요 재고 모델 3개

### 3.1 역할·출력과 선택 방식

- N30: `LGBMRegressor`, 30분 필요 재고의 Q80/Q90.
- N60: `HistGradientBoostingRegressor`, 60분 필요 재고의 Q80/Q90.
- N90: `LGBMRegressor`, 90분 필요 재고의 Q80/Q90.
- 학습 목적은 각 분위수의 **pinball loss(분위수 손실)** 최소화다.
- 동일 구간의 HGB와 LightGBM을 비교하고, 검증 Q80 손실 + Q90 손실이 더 작은 계열을 선택했다. Q80과 Q90에 서로 다른 계열을 혼합하지 않았다.

```text
모델 원시 출력: raw80, raw90
비음수 보정:   q80 = max(0, raw80)
순서 보정:     q90 = max(q80, raw90)
정수 권장량:   targetStock = ceil(q80 − 1e-8)
정수 유지 후보: modelRetainStock = ceil(q90 − 1e-8)
```

Q80/Q90는 조건부 분위수의 학습 목표다. ‘미래 대여 수요를 정확히 80%/90% 확률로 충족한다’는 검증된 서비스 보장 확률은 아니다. Q90는 최종 수거 후 유지량 후보이며, 실제 정책은 과거 Q90 및 미래 재고 경보를 추가 적용한다.

### 3.2 주요 하이퍼파라미터

| 항목 | N30 / N90: LightGBM | N60: HistGradientBoosting |
| --- | --- | --- |
| 손실 | objective="quantile" | loss="quantile" |
| 분위수 | alpha=0.8 / 0.9 | quantile=0.8 / 0.9 |
| 학습률 | learning_rate=0.045 | learning_rate=0.06 |
| 반복 수 | n_estimators=240 | max_iter=140 |
| 최대 리프 수 | num_leaves=31 | max_leaf_nodes=23 |
| 최대 깊이 | max_depth=-1 (명시적 제한 없음) | max_depth=7 |
| 리프 최소 표본 | min_child_samples=100 | min_samples_leaf=100 |
| L2 정규화 | reg_lambda=3 | l2_regularization=3 |
| 조기 종료 | 별도 early stopping 미사용 | early_stopping=False |
| 난수 시드 | random_state=20261118 | random_state=20261118 |
| 학습 병렬 설정 | n_jobs=3 | 학습 threadpool 제한 3 |
| 추론 병렬 제한 | 실시간 threadpool 제한 2 | 실시간 threadpool 제한 2 |

### 3.3 실제 입력 변수 35개 — 저장 순서

모든 입력은 `float32`다. 아래 35개가 세 구간·두 분위수에 공통으로 들어간다. 표의 통계는 해당 구간 길이에 맞춰 만들어진다.

**현재 재고·대여소 ID·위도·경도는 이 35개 입력에 없다.** ID는 해당 대여소의 과거 특성을 찾는 키이고, 현재 재고는 추론 후 보충량 계산 및 운영 검증에 쓰인다. 현재 실시간 대여·반납 건수도 입력하지 않는다.

| 순서 | 변수명 | 단위/범위 | 의미 |
| --- | --- | --- | --- |
| 1 | `profile_q80` | 대 | 같은 대여소·요일·30분 시각의 과거 필요 재고 80백분위수. 표본 부족 시 평일/주말 묶음 |
| 2 | `profile_q90` | 대 | 같은 조건의 과거 필요 재고 90백분위수 |
| 3 | `profile_mean` | 대 | 해당 과거 표본의 필요 재고 평균 |
| 4 | `profile_active_fraction` | 0~1 | 해당 과거 표본에서 필요 재고가 0보다 큰 비율 |
| 5 | `profile_count` | 표본 수 | 선택한 시간대 프로필에 사용된 유효 표본 수 |
| 6 | `profile_pooled` | 0/1 | 같은 요일 표본 대신 같은 시각의 평일/주말 묶음을 사용했는지 |
| 7 | `station_mean` | 대 | 대여소 전체 과거 완료 창의 필요 재고 평균 |
| 8 | `station_active_fraction` | 0~1 | 대여소 전체 과거 완료 창에서 필요 재고가 양수인 비율 |
| 9 | `ctx_temperature` | °C | 사용 가능한 과거 기온 |
| 10 | `ctx_temperature_missing` | 0/1 | 앞의 날씨 값이 결측이면 1, 유효하면 0 |
| 11 | `ctx_rain_mm` | mm | 사용 가능한 과거 강수량 |
| 12 | `ctx_rain_mm_missing` | 0/1 | 앞의 날씨 값이 결측이면 1, 유효하면 0 |
| 13 | `ctx_wind_ms` | m/s | 사용 가능한 과거 풍속 |
| 14 | `ctx_wind_ms_missing` | 0/1 | 앞의 날씨 값이 결측이면 1, 유효하면 0 |
| 15 | `ctx_humidity` | % | 사용 가능한 과거 상대습도 |
| 16 | `ctx_humidity_missing` | 0/1 | 앞의 날씨 값이 결측이면 1, 유효하면 0 |
| 17 | `ctx_weather_age_hours` | 시간 | 판단 창 시작 시각과 날씨 관측 시각의 차이 |
| 18 | `ctx_is_weekend` | 0/1 | 토요일 또는 일요일 |
| 19 | `ctx_is_public_holiday` | 0/1 | 달력 자료상 이름 있는 전국 공휴일 |
| 20 | `ctx_is_substitute_holiday` | 0/1 | 대체공휴일 |
| 21 | `ctx_is_temporary_holiday` | 0/1 | 임시공휴일 |
| 22 | `ctx_is_election_day` | 0/1 | 달력 자료에 반영된 선거일 |
| 23 | `ctx_is_labor_day` | 0/1 | 5월 1일 근로자의 날 표시. 공휴일 여부와 별도 |
| 24 | `ctx_is_day_off` | 0/1 | 주말 또는 이름 있는 공휴일. 실제 전 국민 휴무 여부는 아님 |
| 25 | `ctx_is_day_before_day_off` | 0/1 | 다음 날짜가 is_day_off인지 여부 |
| 26 | `ctx_is_day_after_day_off` | 0/1 | 직전 날짜가 is_day_off인지 여부 |
| 27 | `ctx_day_off_block_length` | 일 | 연속 주말·공휴일 묶음 길이. 근무일은 0, 불완전한 경계 묶음은 결측 |
| 28 | `ctx_day_off_block_day` | 순번 | 연속 휴일 안에서 1부터 시작하는 순번. 근무일은 0 |
| 29 | `ctx_hour_sin` | −1~1 | sin(2π × 소수 시각 / 24) |
| 30 | `ctx_hour_cos` | −1~1 | cos(2π × 소수 시각 / 24) |
| 31 | `ctx_weekday_sin` | −1~1 | sin(2π × 요일 / 7) |
| 32 | `ctx_weekday_cos` | −1~1 | cos(2π × 요일 / 7) |
| 33 | `ctx_month` | 1~12 | 월 |
| 34 | `ctx_weekday` | 0~6 | 월요일=0, 일요일=6 |
| 35 | `ctx_slot` | 0~47 | 시×2 + 분//30 |

### 3.4 과거 특성 및 결측 처리

- 시간대 프로필은 같은 요일·시각의 이전 52주 표본을 우선 사용한다. 12개 미만이면 같은 시각의 평일/주말을 모은 과거 365일 표본으로 보완한다.
- 학습 행의 과거 프로필·대여소 통계 특성은 그 행 이전에 **완료된 창**만 사용한다. 검증·평가·실시간의 이 8개 과거 통계 특성은 학습 종료 기준(2025-11-01 미만)으로 동결했다. 날씨·달력·시간 특성은 동결하지 않고 각 판단 시점에 맞는 값을 사용한다.
- 저장된 대여소별 특성 배열은 각 구간 모델마다 `(1424, 336, 8)`이며, 336은 7요일×48개 시각이다. 대여소 특성 8개와 대응한다.
- 표준화, MinMax 스케일링, 원핫 인코딩, 임베딩을 별도로 적용하지 않았다. 트리 모델이 결측 `NaN`을 처리한다.
- 과거 날씨는 ASOS 대전 133 지점이다. 실시간 날씨는 기상청 초단기실황 대전 대표 격자 `(67,100)`이므로 출처가 동일하지 않다.
- 날씨는 창 시작 기준 1~3시간 전 관측이고 실제 수신/가용 시각이 판단 시각 이전인 경우만 사용한다. 그 외에는 `NaN`과 결측 표시를 사용한다. 과거 관측을 현재 날씨인 것처럼 읽거나 수신 시각을 과거로 바꾸지 않는다.
- 강수·기온·바람·습도는 입력에 있지만 눈은 이 모델의 입력에 없다.

### 3.5 요청 시간과 실제 사용 모델

| API 재고 수신 시각 예시(KST) | 화면 선택 | 실제 판단 창 | 사용 파일 |
| --- | --- | --- | --- |
| 11:00:00 | 30분 대응 | 11:00–11:30 | N30 |
| 11:00:00 | 60분 대응 | 11:00–12:00 | N60 |
| 11:12:00 | 30분 대응 | 11:00–12:00 | N60 |
| 11:12:00 | 60분 대응 | 11:00–12:30 | N90 |

30분 집계 자료에 맞춰 현재가 정확한 00/30분 경계가 아니면 요청 구간을 포함하는 더 긴 창을 사용한다. 따라서 **정확한 이동식 앞으로 30/60분 예측이 아니다.** 지나간 현재 30분 구간의 일부도 포함되며, UI 상세의 판단 구간을 함께 봐야 한다.

## 4. 미래 재고 모델 2개

### 4.1 학습 정답·실제 출력

S30과 S60은 동일 계열·동일 하이퍼파라미터의 별도 학습 모델이다.

```text
학습용 원래 GT: y_stock30 = 30분 뒤 API 관측 재고
                y_stock60 = 60분 뒤 API 관측 재고
모델 학습 정답: delta_H = y_stockH − stock_now
모델 직접 출력: 예측 변화량 delta_pred
서버 최종 출력: forecastH = max(0, stock_now + 0.25 × delta_pred)
```

예를 들어 현재 10대이고 직접 예측 변화량이 −4이면, 서버 출력은 `10 + 0.25×(−4) = 9대`다. 0.25는 분위수가 아니라 **변화량 보정 계수**다. 출력은 소수 재고 참고값이며 정수 보충량과 다르다.

### 4.2 주요 하이퍼파라미터

| 파라미터 | S30 | S60 |
| --- | --- | --- |
| 모델 | HistGradientBoostingRegressor | HistGradientBoostingRegressor |
| loss | squared_error | squared_error |
| learning_rate | 0.03 | 0.03 |
| max_iter | 200 | 200 |
| max_leaf_nodes | 15 | 15 |
| min_samples_leaf | 150 | 150 |
| l2_regularization | 10 | 10 |
| max_depth | null (제한 없음) | null (제한 없음) |
| early_stopping | false | false |
| random_state | 2026 | 2026 |
| 외부 보정 계수 alpha | 0.25 | 0.25 |

### 4.3 실제 입력 변수 38개 — S30/S60/C30/C60 공통

아래 순서를 저장 파일에서 직접 확인했다. C30/C60도 완전히 같은 순서의 38개 입력을 사용한다. 자료형은 `float32`이며 별도 스케일러가 없다.

| 순서 | 변수명 | 단위/범위 | 의미 |
| --- | --- | --- | --- |
| 1 | `stock_now` | 대 | 현재 API 관측 재고 |
| 2 | `stock_lag_30m` | 대 | 30분 전 재고 |
| 3 | `stock_lag_30m_available` | 0/1 | 30분 전 유효 재고가 있으면 1 |
| 4 | `stock_change_30m` | 대 | 현재 재고 − 30분 전 재고 |
| 5 | `stock_lag_60m` | 대 | 60분 전 재고 |
| 6 | `stock_lag_60m_available` | 0/1 | 60분 전 유효 재고가 있으면 1 |
| 7 | `stock_change_60m` | 대 | 현재 재고 − 60분 전 재고 |
| 8 | `stock_lag_90m` | 대 | 90분 전 재고 |
| 9 | `stock_lag_90m_available` | 0/1 | 90분 전 유효 재고가 있으면 1 |
| 10 | `stock_change_90m` | 대 | 현재 재고 − 90분 전 재고 |
| 11 | `stock_lag_120m` | 대 | 120분 전 재고 |
| 12 | `stock_lag_120m_available` | 0/1 | 120분 전 유효 재고가 있으면 1 |
| 13 | `stock_change_120m` | 대 | 현재 재고 − 120분 전 재고 |
| 14 | `stock_past_60m_mean` | 대 | 현재 포함 과거 60분의 30분 간격 최대 3개 관측 평균. 결측 제외 |
| 15 | `stock_past_60m_min` | 대 | 현재 포함 과거 60분의 30분 간격 최대 3개 관측 최솟값. 결측 제외 |
| 16 | `stock_past_60m_max` | 대 | 현재 포함 과거 60분의 30분 간격 최대 3개 관측 최댓값. 결측 제외 |
| 17 | `stock_past_60m_std` | 대 | 현재 포함 과거 60분의 30분 간격 최대 3개 관측 모표준편차(ddof=0). 결측 제외 |
| 18 | `stock_past_60m_available_count` | 관측 수 | 현재 포함 과거 60분의 30분 간격 최대 3개 관측 유효 관측 수. 결측 제외 |
| 19 | `stock_past_120m_mean` | 대 | 현재 포함 과거 120분의 30분 간격 최대 5개 관측 평균. 결측 제외 |
| 20 | `stock_past_120m_min` | 대 | 현재 포함 과거 120분의 30분 간격 최대 5개 관측 최솟값. 결측 제외 |
| 21 | `stock_past_120m_max` | 대 | 현재 포함 과거 120분의 30분 간격 최대 5개 관측 최댓값. 결측 제외 |
| 22 | `stock_past_120m_std` | 대 | 현재 포함 과거 120분의 30분 간격 최대 5개 관측 모표준편차(ddof=0). 결측 제외 |
| 23 | `stock_past_120m_available_count` | 관측 수 | 현재 포함 과거 120분의 30분 간격 최대 5개 관측 유효 관측 수. 결측 제외 |
| 24 | `stock_latitude` | 위도 ° | 대여소 위도 |
| 25 | `stock_longitude` | 경도 ° | 대여소 경도 |
| 26 | `ctx_temperature` | °C | 사용 가능한 과거 기온 |
| 27 | `ctx_temperature_missing` | 0/1 | 앞의 날씨 값이 결측이면 1, 유효하면 0 |
| 28 | `ctx_wind_ms` | m/s | 사용 가능한 과거 풍속 |
| 29 | `ctx_wind_ms_missing` | 0/1 | 앞의 날씨 값이 결측이면 1, 유효하면 0 |
| 30 | `ctx_humidity` | % | 사용 가능한 과거 상대습도 |
| 31 | `ctx_humidity_missing` | 0/1 | 앞의 날씨 값이 결측이면 1, 유효하면 0 |
| 32 | `ctx_weather_age_hours` | 시간 | 판단 창 시작 시각과 날씨 관측 시각의 차이 |
| 33 | `ctx_hour_sin` | −1~1 | sin(2π × 소수 시각 / 24) |
| 34 | `ctx_hour_cos` | −1~1 | cos(2π × 소수 시각 / 24) |
| 35 | `ctx_weekday_sin` | −1~1 | sin(2π × 요일 / 7) |
| 36 | `ctx_weekday_cos` | −1~1 | cos(2π × 요일 / 7) |
| 37 | `ctx_weekday` | 0~6 | 월요일=0, 일요일=6 |
| 38 | `ctx_slot` | 0~47 | 시×2 + 분//30 |

**중요: 이 4개 모델의 실제 입력에는 강수·눈·공휴일·월이 없다.** 전체 특징 생성 과정에는 이 변수가 있지만, 짧은 학습 구간에서 상수이거나 사용할 수 없어 최종 모델 입력에서 제거됐다. 서버가 계산하는 전체 환경 값과 모델이 실제 사용하는 값은 구분해야 한다. `station_id`, 미래 GT, `stock_elapsed_hours`도 입력하지 않는다.

### 4.4 실시간 과거 관측 연결

- 현재 재고와 30/60/90/120분 전 재고를 사용한다.
- 학습에서는 30분 정시 격자의 정확한 과거 관측을 연결했다.
- 실시간에서는 각 목표 과거 시각보다 미래가 아닌 관측 중 최대 120초 일찍 수신된 가장 가까운 값을 사용한다. 없으면 결측 처리한다.
- 4개 과거 시점이 다 확보되기 전에는 `warming_up` 초기 예측 상태다. 첫 실행 후 대략 2시간이 필요할 수 있다.
- 보관 시각은 API 원천의 측정 시각이라고 가정하지 않고 **서버 수신 시각**으로 기록한다.
- 좌표는 학습 시 대여소의 최초 확인 스냅샷에서, 실시간에는 현재 API 응답에서 읽는다.
- 현재 재고는 예측값으로 덮어쓰지 않는다.

## 5. 새 부족 분류 모델 2개

### 5.1 분류 대상·정답·출력

```text
분류 대상: 현재 stock_now > 3인 대여소
정답:      yH = 1 if 정확히 H분 뒤 관측 재고 <= 3 else 0
직접 출력: predict_proba(X)[:, 1]의 클래스 1 점수
서버 출력: risk30 / risk60
경보:      riskAlertH = (riskH >= thresholdH)
```

현재 0~3대인 대여소는 ‘새롭게 부족해질 대여소’ 분류 대상이 아니므로 점수는 `null`, 새 부족 경보는 `false`다. 이는 현재 부족하지 않다는 뜻이 아니다. 또한 ‘앞으로 30분 중 한 번이라도 부족’이 아니라 **정확히 미래 시점의 상태**다.

출력 점수는 class-balanced 학습의 **미보정 점수**다. 0.8을 곧바로 ‘80% 확률’이라고 설명하지 않는다. Platt scaling이나 isotonic calibration은 적용하지 않았다.

### 5.2 주요 하이퍼파라미터·분류 기준

| 항목 | C30 | C60 |
| --- | --- | --- |
| 모델 | LGBMClassifier | HistGradientBoostingClassifier |
| 손실 | objective=null, 실제 binary 목적함수 | loss=log_loss |
| 학습률 | 0.05 | 0.05 |
| 반복 수 | n_estimators=200 | max_iter=150 |
| 리프 수 | num_leaves=15 | max_leaf_nodes=15 |
| 최소 리프 표본 | min_child_samples=80 | min_samples_leaf=80 |
| L2 정규화 | reg_lambda=5 | l2_regularization=5 |
| 난수 시드 | 2026 | 2026 |
| 분류 임계값 | 0.7849770004607834 | 0.7770123689435533 |
| 훈련 클래스 0 가중치 | 0.5658687866 | 0.6070759138 |
| 훈련 클래스 1 가중치 | 4.2954244032 | 2.8347921225 |

두 분류 모델 모두 `sample_weight = N / (2 × 해당 클래스 표본 수)`를 `fit`에 넘겨 클래스 불균형을 보정했다. 따라서 저장 모델의 `class_weight=null`은 ‘가중치 미사용’을 뜻하지 않는다. 표본 가중치는 추론 시 입력하지 않는다.

입력 변수는 4.3절의 38개와 같다. 후보 계열 선택은 검증 F1, 동률이면 정밀도 순서다. 각 후보 안에서 임계값은 F1, 정밀도, 더 높은 임계값 순서로 정했다. 비교 후보는 HGB/LightGBM 각각 비가중·균형 가중 학습이며, 선택 후 학습과 검증을 합친 재학습은 하지 않았다.

## 6. 학습·검증·평가 방법과 결과

### 6.1 필요 재고 모델의 분할

날짜는 KST, `[시작, 종료)`는 종료일 미포함이다.

| 구분 | 범위 | 샘플 구성 |
| --- | --- | --- |
| 학습 | [2024-08-01, 2025-11-01) | 구간별 유효 대여소·시점 쌍 300,000행 |
| 검증 | [2025-11-01, 2025-12-01) | 구간별 유효 대여소·시점 쌍 100,000행 |
| 회고 평가 | [2026-03-01, 2026-04-01) | 구간별 유효 시점 96개 × 해당 시점에 알려진 모든 대여소 = 136,702행 |

- 표본 추출은 시드 20261118에 기반하며 학습은 `seed+H`, 검증은 `seed+H+1`, 평가 시점은 `seed+99`를 사용한다.
- 원천 대여·반납 자료가 동시에 있는 유효 창만 사용한다. 2025년 12월~2026년 2월은 공동 가용 구간이 없어 제외했다.
- 평가 명목 기간 안에서도 원천 가용 범위 때문에 실제 추출 시점은 3월 11~23일에 분포한다. 전체 3월 모든 시각을 평가한 것은 아니다.
- 과거 프로필의 최소 표본 기준을 만족하는 공통 평가 행은 아래와 같다. 모델 예측을 저장한 전체 패널 136,702행과 혼동하지 않는다. 아래 비교 지표는 이 공통 평가 행에서 계산했다.

| 구간 | 학습 행 | 검증 행 | 평가 패널 행 | 통계와 공통 평가 행 | 선택 |
| --- | --- | --- | --- | --- | --- |
| 30 | 300000 | 100000 | 136702 | 127447 | lightgbm |
| 60 | 300000 | 100000 | 136702 | 127448 | hgb |
| 90 | 300000 | 100000 | 136702 | 127450 | lightgbm |

검증의 선택 기준은 원시 Q80/Q90 pinball loss 합이다. 낮을수록 좋다.

| 구간 | HGB 합 | LightGBM 합 | 통계 기준선 합 | 선택 모델이 통계보다 좋은가 |
| --- | --- | --- | --- | --- |
| 30 | 0.350885996 | 0.256501091 | 0.255820908 | 아니오 |
| 60 | 0.338649504 | 0.339027387 | 0.337489499 | 아니오 |
| 90 | 0.394510091 | 0.392251831 | 0.390631540 | 아니오 |

**세 구간 모두 검증에서 통계 기준선보다 좋지 않았다.** 모델 간 비교에서는 각각 최선인 계열을 골랐지만, 기준선 대비 우수성은 입증되지 않았다. 중간평가 시연을 완성하자는 사용자 결정으로 v0.8에서 시범 연결했다. 원래 실험 보고서의 ‘자동 승격 안 함’ 기록은 당시 판단으로 보존했다.

아래는 `decision_metrics.csv`의 회고 평가다. Pinball은 **비음수·Q90 순서 보정 후, 정수 올림 전의 연속 예측값**으로 계산했다. GT 포함 비율·평균 제안 재고·평균 부족량은 **정수 올림한 제안량**을 사용한다. 평균 부족량은 `mean(max(정답 필요 재고 − 정수 제안 재고, 0))`이며 실제 관측 미충족 이용자 수가 아니다.

| 구간 | 출력 | Pinball | GT 포함 비율 | 평균 제안 재고 | 평균 계산상 부족량 |
| --- | --- | --- | --- | --- | --- |
| 30 | Q80 | 0.148950 | 94.19% | 0.701052 | 0.079029 |
| 30 | Q90 | 0.115410 | 98.25% | 1.514018 | 0.026042 |
| 60 | Q80 | 0.206565 | 94.45% | 1.367334 | 0.091433 |
| 60 | Q90 | 0.154094 | 97.03% | 1.738482 | 0.047408 |
| 90 | Q80 | 0.242317 | 94.16% | 1.565743 | 0.099874 |
| 90 | Q90 | 0.177480 | 97.17% | 2.111165 | 0.049180 |

3월 Q80 손실은 통계보다 약 2% 작았지만 모델이 제안하는 평균 재고도 증가했다. 같은 총재고·차량 조건에서의 실효성이 자동으로 좋아졌다는 뜻은 아니다. 30분 날씨 입력 제거 실험도 11월 검증과 3월 평가에서 방향이 달랐다. 날씨·달력의 안정적인 인과 효과를 입증한 결과가 아니다.

11월·3월은 앞선 개발 과정에서 확인한 기간이다. 이 결과는 **회고적 시간 분리 평가**이며 완전히 새로운 독립 테스트의 최종 성능이 아니다.

### 6.2 미래 재고·부족 분류의 분할

원본 재고 특징 표: 1,379개 대여소, 198,527행, 2026-11-03 17:30~11-06 17:00. 30분 GT가 있는 행은 197,148개, 60분 GT는 195,769개다. 전체 원본 행 수와 아래 모델별 학습·검증·테스트 행 수는 구분한다.

| 분할 | 시작(KST) | 마지막 기준 시각(KST) | 재고 행 수 | 분류 행 수(현재 >3) |
| --- | --- | --- | --- | --- |
| 학습 공통 | 2026-11-03 17:30 | 2026-11-04 23:00 | 82,740 | 12,955 |
| 검증 공통 | 2026-11-05 00:00 | 2026-11-05 11:00 | 31,717 | 5,911 |
| 30분 테스트 | 2026-11-05 12:00 | 2026-11-06 16:30 | 79,933 | 12,764 |
| 60분 테스트 | 2026-11-05 12:00 | 2026-11-06 16:00 | 78,554 | 12,568 |

11월 4일 23:30과 11월 5일 11:30의 총 2,758행은 최대 60분 정답이 다음 분할로 넘어가는 것을 막기 위한 공통 경계 제거(purge)로 제외했다. 무작위 행 분할을 사용하지 않았다.

재고 모델은 HGB와 LightGBM의 변화량 회귀에 보정 계수 `{0, 0.1, 0.25, 0.5, 1}`을 비교하고 **검증 RMSE 최소**를 선택했다. 두 구간 모두 HGB + 0.25다. 실제 원시 학습 반복 수는 두 모델 모두 200이다.

### 6.3 미래 재고 선택 모델 성능

| 모델 | 분할 | 행 수 | MAE(대) | RMSE(대) | R² |
| --- | --- | --- | --- | --- | --- |
| y_stock30 | valid | 31717 | 0.122034 | 0.373359 | 0.990329 |
| y_stock30 | test | 79933 | 0.410459 | 0.906935 | 0.943884 |
| y_stock60 | valid | 31717 | 0.203104 | 0.510510 | 0.981806 |
| y_stock60 | test | 78554 | 0.601397 | 1.256251 | 0.892626 |

테스트에서 현재 재고를 그대로 미래 재고로 보는 지속 기준선 RMSE는 30분 0.923683대, 60분 1.288634대다. 선택 모델 RMSE는 각각 약 1.81%·2.51% 작다. 그러나 앞선 모델과 비교할 때 MAE가 나빠진 항목도 있어 전반 성능 향상으로 단정하지 않는다.

R² 0.94를 ‘자전거 수 94%를 맞혔다’라고 해석하면 안 된다. 실제 수량 오차는 MAE·RMSE로 확인한다. 또한 재고 불변·이미 빈 대여소가 많아 전체 수량 지표가 좋아도 새 부족 탐지에는 약할 수 있다.

### 6.4 새 부족 분류 선택 모델 성능

| 구간 | 분할 | 평가 행 | 실제 새 부족 | 정밀도 | 재현율 | F1 | AP | ROC-AUC |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 30 | valid | 5911 | 118 | 0.167464 | 0.296610 | 0.214067 | 0.118647 | 0.876734 |
| 30 | test | 12764 | 1270 | 0.409542 | 0.520472 | 0.458391 | 0.414796 | 0.886816 |
| 60 | valid | 5911 | 202 | 0.221910 | 0.391089 | 0.283154 | 0.179734 | 0.868703 |
| 60 | test | 12568 | 1886 | 0.500286 | 0.463415 | 0.481145 | 0.476255 | 0.868096 |

예를 들어 30분 테스트 재현율 0.520472는 실제 새 부족 1,270건 중 661건을 경고했다는 뜻이다. 정밀도 0.409542는 경고 1,614건 중 661건이 실제 새 부족이었다는 뜻이다. 60분 테스트는 실제 새 부족 1,886건 중 874건을 경고했다.

위 네 모델은 약 3일의 재고 관측을 사용했고, 이미 확인한 평가 구간을 재사용한 개발 실험이다. 최종 독립 일반화 성능으로 제시하지 않는다. 분류 지표를 현재 부족을 포함한 전체 부족 탐지율과 섞지 않는다.

### 6.5 저장·복원 및 기능 검증

- S30/S60/C30/C60은 각각 저장·복원 후 100행 출력 일치를 검증했다.
- N30/N60/N90는 각 64행, 총 192행에서 학습 측 후처리와 실시간 추론 정수 출력의 일치를 검증했다.
- v0.8 기능 검사: Python 153개, UI 계약 214개 통과. 이는 정확도 지표와 별개의 연결·처리 검증이다.
- 동일 자원 재배치 회고 모의 실험도 수행했지만 정책별 개선은 일관되지 않았다. 실제 트럭 운영 효과를 측정한 결과가 아니며 상세는 `modeling/runs/required_stock_v1/rebalance_REPORT.md`에 있다.

## 7. 서버·UI에서 사용하는 계산과 변수

### 7.1 보충량·유지량·수거량

```text
S = 현재 API 재고
T = 모델 Q80 정수 권장 재고 (모델 불가 시 과거 통계 Q80)
R = max(T, 모델 Q90 정수 유지 후보, 과거 통계 Q90)

보충 제안       = max(0, T − S)
기본 수거 가능  = max(0, S − R)
```

같은 요일·시간의 충분한 과거 근거가 있는 공급지만 수거 후보로 사용한다. 평일/주말 묶음 참고 상태는 보충에는 사용할 수 있지만 수거량은 0이다. 모델 실패·미등록 대여소는 이용 가능한 통계로 보완하고, 통계 근거마저 부족하면 자동 보충·수거에서 제외한다.

미래 재고 참고값이 있으면 수거량을 다음 값 이하로 줄인다. 30분 대응은 S30, 60분 대응은 S30과 S60 중 작은 예측을 사용한다.

```text
수거 가능 = min(기본 수거 가능,
                max(0, floor(대응 시간 내 최소 예측 재고 − R)))
새 부족 경보가 있으면 수거 가능 = 0
```

미래 재고 모델을 써서 수거 가능량을 더 늘리지 않는다. 실제 대여소 수용량·운영 중단 여부가 없는 상태이므로 권장 재고가 물리적 수용량에 맞는지 보장하지는 않는다.

### 7.2 우선순위와 과거 평균은 모델의 직접 출력이 아님

과거 필요 재고 표본 D로 다음 참고값을 계산한다.

```text
unservedBefore = mean(max(D − S, 0))
unservedAfter  = mean(max(D − max(S,T), 0))
priorityScore  = max(0, unservedBefore − unservedAfter)
```

이는 보충으로 줄일 수 있는 **과거 표본상 계산된 부족량**이다. 실제 관측된 미충족 대여 수나 별도 우선순위 ML의 출력은 아니다. UI의 과거 평균 대여·반납도 이력 통계이며 실시간 대여·반납 건수 예측이 아니다.

### 7.3 API 응답의 핵심 출력

`GET /api/predictions`에서 대여소별로 다음을 제공한다.

| 필드 | 자료형/단위 | 의미 |
| --- | --- | --- |
| id | 문자열 | 대여소 연결 키 |
| stockNow | 정수·대 | 현재 관측 재고 |
| asOf | 시각 | 사용한 현재 재고의 수신 시각 |
| forecast30 / forecast60 | 소수·대 또는 null | 현재 재고 + 0.25×모델 변화량 |
| risk30 / risk60 | 0~1 점수 또는 null | 현재 >3일 때 새 부족의 비보정 분류 점수 |
| riskAlert30 / riskAlert60 | boolean | 분류 임계값 이상인지 |
| modelStatus | 상태 | ready / warming_up / unavailable 등 |
| demand30 / demand60 | 객체 | 화면에서 선택한 대응 시간에 대한 판단 |
| demand*.targetStock | 정수·대 또는 null | 권장 재고 |
| demand*.replenish | 정수·대 또는 null | 현재 대비 보충 제안 |
| demand*.retainStock | 정수·대 | 정책이 요구하는 최종 수거 후 유지 기준 |
| demand*.modelRetainStock | 정수·대 | 모델 Q90 후보. 최종 retainStock과 다를 수 있음 |
| demand*.collectable | 정수·대 | 여러 보호 조건을 적용한 수거 가능량 |
| demand*.priorityScore | 소수 | 과거 표본상 부족 감소량 |
| demand*.expectedRentals / expectedReturns | 소수·건 | 해당 창의 과거 평균 대여·반납 |
| demand*.sampleCount / coveredSampleCount | 정수 | 참고 표본 수 / 그중 권장량 이하 필요 재고 표본 수 |
| demand*.targetSource | 문자열 | model 또는 historical_fallback |
| demand*.modelFamily / modelVersion | 문자열 | 실제 선택 계열·버전 |
| demand*.modelWindowMinutes | 분 | 실제로 사용한 30/60/90분 구간 |
| demand*.modelWindowStart / modelWindowEnd | 시각 | 실제 판단 창 시작·종료 |
| demand*.modelReferenceEnd | 날짜 | 모델 학습 마지막 포함일: 2025-10-31 |
| demand*.referenceEnd | 날짜 | 별도 참고 통계 마지막 포함일: 2026-03-31 |
| demand*.weatherUsed | boolean | 유효 날씨 입력을 사용할 수 있었는지 |
| demand*.fallbackReason | 문자열 또는 null | 모델 대신 통계를 쓴 이유 |

최상위 `demandPolicy.mode="experimental_model"`, `experimental=true`로 시범 사용을 표시한다. 구간별 `modelCounts`와 `fallbackCounts`는 실제 모델/통계 사용 대여소 수다. 현재 재고 시각과 모델 응답의 `asOf`·`stockNow`가 맞지 않으면 유효한 연결로 사용하지 않는다.

## 8. 운영 제약과 미연결 기능

### 8.1 모델 파라미터와 별개인 운영 설정

| 항목 | 현재 동작 | 분류 |
| --- | --- | --- |
| 권장 분위수 | 0.8 | 필요 재고 학습 목표·운영 선택 |
| 유지 분위수 | 0.9 | 필요 재고 학습 목표·수거 보호 선택 |
| 통계 최소 표본 | 12개 | 운영 품질 기준 |
| 새 부족 기준 | 현재 >3, 미래 ≤3 | 분류 GT·적용 기준 |
| 변화량 보정 | 0.25 | 재고 추론 후처리 |
| 재고 유효성 | 수신 후 180초 초과 또는 미래 30초 초과면 새 판단 차단 | 운영 시각 검사 |
| 재고 수집·UI 갱신 | 약 60초 | 수집/화면 주기 |
| 과거 재고 연결 오차 | 최대 120초 이전 | 관측 연결 허용 범위 |
| 실시간 추론 스레드 | threadpool_limits(2) | 실행 자원 제한. 학습 하이퍼파라미터와 다름 |
| 차량 기본 시작 적재 | 현재 UI 신규 작업 0대 | 관리자 입력값 |
| 차량 기본 적재 한도 | 20대 | 관리자 입력값 |
| 선택 보충 대상 | 최대 4곳 | UI 제약 |
| 상하차 | 정차당 2분 | 경로 시간 가정 |
| 경로 휴리스틱 초기 추정 | 평균 22km/h, 직선거리 보정 1.3배 | 탐색 가정. 이후 OSRM 도로 거리·시간 사용 |
| 장기 저장 | SQLite + 날짜별 압축 재고/날씨 스냅샷 | 데이터 수집 |
| 관측 GT 갱신 | 시작 시·약 30분마다 최근 이틀의 성숙한 30/60분 정답 | 데이터 준비. 모델 자동 재학습 아님 |

공급지 선택·방문 순서는 `demand-constrained-nearest-supply` 휴리스틱이며 OSRM의 차량 도로 경로를 지도에 표시한다. ML/LLM이 최적 경로를 생성하는 구조가 아니다. 전체 차량의 전역 최적해·실시간 교통을 보장하지 않는다. 재고 또는 정책 버전이 바뀐 준비 계획은 재계산해야 한다. 작업 시작·완료는 브라우저의 수동 기록이며 실제 배차·GPS·원천 재고 변경을 실행하지 않는다.

### 8.2 데이터 누적과 모델 갱신의 구분

서버가 실행되는 동안 수집된 과거 재고·날씨는 다음 추론 입력으로 재사용한다. 충분히 시간이 지나 실제 미래 관측이 생기면 GT도 생성한다. 그러나 새 GT를 만들었다고 저장 모델의 가중치가 자동 갱신되지는 않는다. 자동 재학습·모델 자동 승격은 구현하지 않았다.

### 8.3 현재 미연결 또는 미확인

- 실시간 대여·반납 건수 예측: 로컬에 관련 실험이 있어도 서버의 최근 실제 사건 이력이 없어 비활성(`unavailable_live_event_history`). 본 명세의 활성 7개 파일에 포함하지 않는다.
- LLM·RAG: 사용자 요청대로 후반 단계로 보류, 현재 판단·경로 계산에는 사용하지 않는다.
- 잠재 미충족 수요, 대여소 운영 중단·철거·수용량, 행사·학사 일정, 실제 차량 위치·교통: 현재 모델이 충분히 관측하지 못하는 정보다.
- 운영상 사용 범위: 중간평가 시연용 제안이다. 모델 출력의 표시·전달 기능 완성과 현장 효과의 검증은 별개다.

## 9. 전체 하이퍼파라미터 원문

개발자 탭의 **기계학습 모델** 화면에는 [배포 설정과 주요 평가 집계](../frontend/assets/model-evaluation.json)를 표시한다. 설정은 배포 모델 파일의 `get_params()`에서 가져오고, 기준선 비교는 기존 실험의 결과 파일을 사용한다.

아래는 저장 모델 객체에서 읽은 `get_params(deep=False)` 전체다. 명시적으로 조정하지 않은 라이브러리 기본값도 포함한다. `null`은 Python `None`, `false`는 `False`다. `n_iter_` 등은 학습 결과 속성이며 하이퍼파라미터와 따로 기록한다. HGB의 `validation_fraction`, `n_iter_no_change`, `tol`은 저장되어 있어도 `early_stopping=false`이므로 내부 조기 종료에 사용하지 않는다. 모든 입력을 숫자 배열로 넘기므로 `categorical_features="from_dtype"`가 저장되어 있어도 문자열 ID의 범주 학습을 뜻하지 않는다.

주의할 이름 충돌: N30/N90의 LightGBM `alpha=0.8/0.9`는 **분위수**이고, S30/S60 번들 바깥 `alpha=0.25`는 **변화량 보정 계수**다.

### N30 · 30분 · LightGBM 회귀

파일: `modeling/runs/required_stock_v1/h30/selected.joblib`  

Q80과 Q90를 별개로 학습했다. 두 객체의 모든 저장 파라미터를 아래에 각각 기록한다.

**Q80** — `lightgbm.sklearn.LGBMRegressor`

```json
{
  "boosting_type": "gbdt",
  "class_weight": null,
  "colsample_bytree": 1.0,
  "importance_type": "split",
  "learning_rate": 0.045,
  "max_depth": -1,
  "min_child_samples": 100,
  "min_child_weight": 0.001,
  "min_split_gain": 0.0,
  "n_estimators": 240,
  "n_jobs": 3,
  "num_leaves": 31,
  "objective": "quantile",
  "random_state": 20261118,
  "reg_alpha": 0.0,
  "reg_lambda": 3.0,
  "subsample": 1.0,
  "subsample_for_bin": 200000,
  "subsample_freq": 0,
  "alpha": 0.8,
  "verbosity": -1,
  "deterministic": true,
  "force_col_wise": true
}
```

학습 결과 속성: `n_iter_`=`240`, `n_estimators_`=`240`, `n_features_in_`=`35`.

**Q90** — `lightgbm.sklearn.LGBMRegressor`

```json
{
  "boosting_type": "gbdt",
  "class_weight": null,
  "colsample_bytree": 1.0,
  "importance_type": "split",
  "learning_rate": 0.045,
  "max_depth": -1,
  "min_child_samples": 100,
  "min_child_weight": 0.001,
  "min_split_gain": 0.0,
  "n_estimators": 240,
  "n_jobs": 3,
  "num_leaves": 31,
  "objective": "quantile",
  "random_state": 20261118,
  "reg_alpha": 0.0,
  "reg_lambda": 3.0,
  "subsample": 1.0,
  "subsample_for_bin": 200000,
  "subsample_freq": 0,
  "alpha": 0.9,
  "verbosity": -1,
  "deterministic": true,
  "force_col_wise": true
}
```

학습 결과 속성: `n_iter_`=`240`, `n_estimators_`=`240`, `n_features_in_`=`35`.



### N60 · 60분 · HistGradientBoosting 회귀

파일: `modeling/runs/required_stock_v1/h60/selected.joblib`  

Q80과 Q90를 별개로 학습했다. 두 객체의 모든 저장 파라미터를 아래에 각각 기록한다.

**Q80** — `sklearn.ensemble._hist_gradient_boosting.gradient_boosting.HistGradientBoostingRegressor`

```json
{
  "categorical_features": "from_dtype",
  "early_stopping": false,
  "interaction_cst": null,
  "l2_regularization": 3.0,
  "learning_rate": 0.06,
  "loss": "quantile",
  "max_bins": 255,
  "max_depth": 7,
  "max_features": 1.0,
  "max_iter": 140,
  "max_leaf_nodes": 23,
  "min_samples_leaf": 100,
  "monotonic_cst": null,
  "n_iter_no_change": 10,
  "quantile": 0.8,
  "random_state": 20261118,
  "scoring": "loss",
  "tol": 1e-07,
  "validation_fraction": 0.1,
  "verbose": 0,
  "warm_start": false
}
```

학습 결과 속성: `n_iter_`=`140`, `n_features_in_`=`35`.

**Q90** — `sklearn.ensemble._hist_gradient_boosting.gradient_boosting.HistGradientBoostingRegressor`

```json
{
  "categorical_features": "from_dtype",
  "early_stopping": false,
  "interaction_cst": null,
  "l2_regularization": 3.0,
  "learning_rate": 0.06,
  "loss": "quantile",
  "max_bins": 255,
  "max_depth": 7,
  "max_features": 1.0,
  "max_iter": 140,
  "max_leaf_nodes": 23,
  "min_samples_leaf": 100,
  "monotonic_cst": null,
  "n_iter_no_change": 10,
  "quantile": 0.9,
  "random_state": 20261118,
  "scoring": "loss",
  "tol": 1e-07,
  "validation_fraction": 0.1,
  "verbose": 0,
  "warm_start": false
}
```

학습 결과 속성: `n_iter_`=`140`, `n_features_in_`=`35`.



### N90 · 90분 · LightGBM 회귀

파일: `modeling/runs/required_stock_v1/h90/selected.joblib`  

Q80과 Q90를 별개로 학습했다. 두 객체의 모든 저장 파라미터를 아래에 각각 기록한다.

**Q80** — `lightgbm.sklearn.LGBMRegressor`

```json
{
  "boosting_type": "gbdt",
  "class_weight": null,
  "colsample_bytree": 1.0,
  "importance_type": "split",
  "learning_rate": 0.045,
  "max_depth": -1,
  "min_child_samples": 100,
  "min_child_weight": 0.001,
  "min_split_gain": 0.0,
  "n_estimators": 240,
  "n_jobs": 3,
  "num_leaves": 31,
  "objective": "quantile",
  "random_state": 20261118,
  "reg_alpha": 0.0,
  "reg_lambda": 3.0,
  "subsample": 1.0,
  "subsample_for_bin": 200000,
  "subsample_freq": 0,
  "alpha": 0.8,
  "verbosity": -1,
  "deterministic": true,
  "force_col_wise": true
}
```

학습 결과 속성: `n_iter_`=`240`, `n_estimators_`=`240`, `n_features_in_`=`35`.

**Q90** — `lightgbm.sklearn.LGBMRegressor`

```json
{
  "boosting_type": "gbdt",
  "class_weight": null,
  "colsample_bytree": 1.0,
  "importance_type": "split",
  "learning_rate": 0.045,
  "max_depth": -1,
  "min_child_samples": 100,
  "min_child_weight": 0.001,
  "min_split_gain": 0.0,
  "n_estimators": 240,
  "n_jobs": 3,
  "num_leaves": 31,
  "objective": "quantile",
  "random_state": 20261118,
  "reg_alpha": 0.0,
  "reg_lambda": 3.0,
  "subsample": 1.0,
  "subsample_for_bin": 200000,
  "subsample_freq": 0,
  "alpha": 0.9,
  "verbosity": -1,
  "deterministic": true,
  "force_col_wise": true
}
```

학습 결과 속성: `n_iter_`=`240`, `n_estimators_`=`240`, `n_features_in_`=`35`.



### S30 · 30분 · HistGradientBoosting 회귀

파일: `modeling/runs/improvement_v2/stock/y_stock30/selected.joblib`  

**추정기** — `sklearn.ensemble._hist_gradient_boosting.gradient_boosting.HistGradientBoostingRegressor`

```json
{
  "categorical_features": "from_dtype",
  "early_stopping": false,
  "interaction_cst": null,
  "l2_regularization": 10,
  "learning_rate": 0.03,
  "loss": "squared_error",
  "max_bins": 255,
  "max_depth": null,
  "max_features": 1.0,
  "max_iter": 200,
  "max_leaf_nodes": 15,
  "min_samples_leaf": 150,
  "monotonic_cst": null,
  "n_iter_no_change": 10,
  "quantile": null,
  "random_state": 2026,
  "scoring": "loss",
  "tol": 1e-07,
  "validation_fraction": 0.1,
  "verbose": 0,
  "warm_start": false
}
```

학습 결과 속성: `n_iter_`=`200`, `n_features_in_`=`38`.

번들 외부 후처리 설정: `alpha=0.25`, `base_column="stock_now"`, `postprocess="max(0, stock_now + alpha*model.predict(X))"`.



### S60 · 60분 · HistGradientBoosting 회귀

파일: `modeling/runs/improvement_v2/stock/y_stock60/selected.joblib`  

**추정기** — `sklearn.ensemble._hist_gradient_boosting.gradient_boosting.HistGradientBoostingRegressor`

```json
{
  "categorical_features": "from_dtype",
  "early_stopping": false,
  "interaction_cst": null,
  "l2_regularization": 10,
  "learning_rate": 0.03,
  "loss": "squared_error",
  "max_bins": 255,
  "max_depth": null,
  "max_features": 1.0,
  "max_iter": 200,
  "max_leaf_nodes": 15,
  "min_samples_leaf": 150,
  "monotonic_cst": null,
  "n_iter_no_change": 10,
  "quantile": null,
  "random_state": 2026,
  "scoring": "loss",
  "tol": 1e-07,
  "validation_fraction": 0.1,
  "verbose": 0,
  "warm_start": false
}
```

학습 결과 속성: `n_iter_`=`200`, `n_features_in_`=`38`.

번들 외부 후처리 설정: `alpha=0.25`, `base_column="stock_now"`, `postprocess="max(0, stock_now + alpha*model.predict(X))"`.



### C30 · 30분 · LightGBM 분류

파일: `modeling/runs/improvement_v2/shortage/new_shortage_30m/selected.joblib`  

**추정기** — `lightgbm.sklearn.LGBMClassifier`

```json
{
  "boosting_type": "gbdt",
  "class_weight": null,
  "colsample_bytree": 1.0,
  "importance_type": "split",
  "learning_rate": 0.05,
  "max_depth": -1,
  "min_child_samples": 80,
  "min_child_weight": 0.001,
  "min_split_gain": 0.0,
  "n_estimators": 200,
  "n_jobs": 2,
  "num_leaves": 15,
  "objective": null,
  "random_state": 2026,
  "reg_alpha": 0.0,
  "reg_lambda": 5,
  "subsample": 1.0,
  "subsample_for_bin": 200000,
  "subsample_freq": 0,
  "verbosity": -1,
  "deterministic": true,
  "force_col_wise": true
}
```

학습 결과 속성: `n_iter_`=`200`, `n_estimators_`=`200`, `n_features_in_`=`38`.

번들 외부 분류 임계값: `0.7849770004607834`; 적용 대상 `stock_now > 3`. 학습 sample_weight는 5.2절 참조.



### C60 · 60분 · HistGradientBoosting 분류

파일: `modeling/runs/improvement_v2/shortage/new_shortage_60m/selected.joblib`  

**추정기** — `sklearn.ensemble._hist_gradient_boosting.gradient_boosting.HistGradientBoostingClassifier`

```json
{
  "categorical_features": "from_dtype",
  "class_weight": null,
  "early_stopping": false,
  "interaction_cst": null,
  "l2_regularization": 5,
  "learning_rate": 0.05,
  "loss": "log_loss",
  "max_bins": 255,
  "max_depth": null,
  "max_features": 1.0,
  "max_iter": 150,
  "max_leaf_nodes": 15,
  "min_samples_leaf": 80,
  "monotonic_cst": null,
  "n_iter_no_change": 10,
  "random_state": 2026,
  "scoring": "loss",
  "tol": 1e-07,
  "validation_fraction": 0.1,
  "verbose": 0,
  "warm_start": false
}
```

학습 결과 속성: `n_iter_`=`150`, `n_features_in_`=`38`.

번들 외부 분류 임계값: `0.7770123689435533`; 적용 대상 `stock_now > 3`. 학습 sample_weight는 5.2절 참조.



## 10. 파일·버전·재현 근거

### 10.1 모델 파일과 확인용 SHA-256

아래 경로는 프로젝트 루트 기준 상대 경로다. SHA-256은 문서 작성 시 실제 모델 파일의 해시다.

| ID | 모델 파일 | SHA-256 |
| --- | --- | --- |
| N30 | `modeling/runs/required_stock_v1/h30/selected.joblib` | `3e9a318b071ab11bde7476ac811fa255af18b8f1cf3f18f2211e43c48cdf0a4c` |
| N60 | `modeling/runs/required_stock_v1/h60/selected.joblib` | `34e064e8ff4cabdb6252b8ce17bf620ec0565ccc1c75b4aafe143c2d80d3d549` |
| N90 | `modeling/runs/required_stock_v1/h90/selected.joblib` | `0f79e17d6764e6c0c2c400744a001918a3ac0889e6f63f78e9e5556058172875` |
| S30 | `modeling/runs/improvement_v2/stock/y_stock30/selected.joblib` | `63f1b0fd78fb4ceb20c5bc8e3822d820775a066b94eb5749bdd41d34c648b703` |
| S60 | `modeling/runs/improvement_v2/stock/y_stock60/selected.joblib` | `78802dbb39778f372824bddd67438d9018f355f15013e9b5caaeb3be72b12d2f` |
| C30 | `modeling/runs/improvement_v2/shortage/new_shortage_30m/selected.joblib` | `8b9dd9a3e6ce9de69aaf7657ab7a36174e8e8afa55bf0b81722f6e5e0027f3c5` |
| C60 | `modeling/runs/improvement_v2/shortage/new_shortage_60m/selected.joblib` | `b9c80e4255fd85a812fee0bf90fc23278a4819e7afee288bd39c57fb7f635d91` |

### 10.2 실행 환경 확인값

| 구성 | 버전 |
| --- | --- |
| python | 3.13.2 |
| numpy | 2.5.5 |
| pandas | 3.1.1 |
| scikit-learn | 1.9.1 |
| lightgbm | 4.7.0 |
| joblib | 1.6.0 |
| threadpoolctl | 3.8.0 |

의존성 전체 고정 목록은 `modeling/requirements.lock.txt`에 있다. 버전이 다른 환경에서 동일한 joblib 파일을 읽을 때는 호환성을 별도로 확인해야 한다.

### 10.3 권위 있는 구현·결과 파일

| 파일 | 내용 |
| --- | --- |
| demand_model_runtime.py | 필요 재고 모델 로딩·35개 입력·실시간 시각 조건·후처리 |
| demand_policy.py | 모델/통계 연결·보충·수거·우선순위 |
| model_runtime.py | 기존 재고·분류 로딩·38개 입력 선택·후처리·경보 |
| modeling/required_stock_model.py | 필요 재고 GT·학습·선택·분위수 평가 |
| modeling/improve_stock_models.py | 변화량 회귀·alpha 비교·선택 |
| modeling/shortage_risk_experiment.py | 새 부족 분류 학습·균형 가중치·임계값 선택 |
| modeling/stock_features.py / modeling/common.py | 재고 파생 입력·과거 날씨와 달력 결합 |
| dataset/calendar/build_calendar.py | 휴일 파생 변수 정의 |
| modeling/runs/required_stock_v1/summary.json | 필요 재고 후보 선택·분할·실험 요약 |
| modeling/runs/required_stock_v1/decision_metrics.csv | 실제 후처리 규칙을 적용한 회고 평가 |
| modeling/runs/required_stock_v1/runtime_parity.json | 필요 재고 저장·실시간 출력 일치 |
| modeling/runs/improvement_v2/stock/summary.json | 현재 재고 모델 선택과 검증·테스트 결과 |
| modeling/runs/improvement_v2/shortage/summary.json | 현재 분류 모델 선택과 검증·테스트 결과 |
| app.js / assessment.js / planner.js | 화면 연결·부족 후보·공급지와 경로 계산 |
| docs/MIDTERM_DEMO.md / docs/QA.md | 시연 절차·기능 검사 기록 |

과거 결과의 `not deployed`, `not_promoted` 같은 문구는 실험 완료 당시 기록이다. 현재 연결 여부는 v0.8의 `model_runtime.py`, `demand_policy.py` 및 실시간 API 응답을 기준으로 확인한다. 평가 결과를 현재 연결에 맞춰 더 좋게 바꾸지는 않았다.

### 10.4 발표용 설명

> 대여소별 과거 이용 특성, 시간, 날씨와 공휴일로 필요한 시작 재고를 예측합니다. 이 권장 재고에서 현재 재고를 빼 보충량을 구하고, 여유 대여소에서도 미래에 부족해지지 않도록 별도 재고 예측과 분류 모델로 수거량을 제한합니다. 이후 차량 용량과 이동 시간을 고려한 알고리즘으로 공급지와 경로를 제안합니다. 현재는 중간평가용 시범 구현이며, 데이터가 부족한 구간은 통계 보완 또는 제외하고 성능 한계를 함께 표시합니다.
