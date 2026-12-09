"""Audit saved required-stock predictions without fitting or changing any model.

Activity slices use future GT only for retrospective evaluation. They are never
model inputs or allocation rules. Rainfall missingness remains unknown.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT = ROOT / 'modeling/runs/roadmap_2_3_v1'
QUANTILE_EPSILON = 1e-8


def file_hash(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def integer_targets(values):
    values = np.asarray(values, dtype=float)
    if not np.isfinite(values).all() or (values < 0).any():
        raise ValueError('A target is missing, negative, or nonfinite')
    return np.ceil(values - QUANTILE_EPSILON).astype(np.int64)


def rain_status(values):
    values = pd.Series(values)
    result = pd.Series('unknown', index=values.index, dtype='str')
    result.loc[values.notna() & np.isfinite(values) & (values == 0)] = 'dry'
    result.loc[values.notna() & np.isfinite(values) & (values > 0)] = 'wet'
    if (values.dropna() < 0).any():
        raise ValueError('Negative rainfall is not a dry observation')
    return result


def metric_row(part, horizon, method, dimension, label):
    row = {'horizon_minutes': int(horizon), 'method': method, 'slice_dimension': dimension,
           'slice': label, 'rows': len(part), 'unique_origins': int(part.base_time.nunique())}
    names = ['gt_mean', 'gt_positive_fraction', 'target_mean', 'mae_integer_target_vs_gt',
             'requirement_coverage', 'mean_shortfall', 'mean_surplus']
    if not len(part):
        return {**row, **dict.fromkeys(names)}
    y = part.y_required.to_numpy(dtype=float)
    target = integer_targets(part.model_q80 if method == 'selected_model' else part.baseline_q80)
    row.update(gt_mean=float(y.mean()), gt_positive_fraction=float((y > 0).mean()),
               target_mean=float(target.mean()), mae_integer_target_vs_gt=float(np.abs(target-y).mean()),
               requirement_coverage=float((y <= target).mean()),
               mean_shortfall=float(np.maximum(y-target, 0).mean()),
               mean_surplus=float(np.maximum(target-y, 0).mean()))
    # These are elementwise identities; a mixed positive/negative error sample
    # still has MAE = average shortfall + average surplus.
    if not np.isclose(row['mae_integer_target_vs_gt'], row['mean_shortfall']+row['mean_surplus']):
        raise AssertionError('Metric identity mismatch')
    return row


def build_slices(common):
    result = []
    for horizon, group in common.groupby('horizon_minutes', sort=True):
        y = group.y_required
        hour = group.base_time.dt.hour
        public = group.ctx_is_public_holiday
        weekend = group.ctx_is_weekend
        slices = [('all', 'all', pd.Series(True, index=group.index)),
                  ('activity_gt', 'zero', y == 0),
                  ('activity_gt', 'one_to_four', y.between(1, 4)),
                  ('activity_gt', 'five_or_more', y >= 5),
                  ('day_type', 'public_holiday', public == 1),
                  ('day_type', 'regular_weekday', (public == 0) & (weekend == 0)),
                  ('day_type', 'weekend_nonholiday', (public == 0) & (weekend == 1)),
                  ('day_type', 'unknown', public.isna() | weekend.isna()),
                  ('time_band', '00_05', hour.between(0, 5)),
                  ('time_band', '06_09', hour.between(6, 9)),
                  ('time_band', '10_15', hour.between(10, 15)),
                  ('time_band', '16_19', hour.between(16, 19)),
                  ('time_band', '20_23', hour.between(20, 23))]
        for method in ['selected_model', 'historical_profile']:
            for dimension, label, mask in slices:
                result.append(metric_row(group.loc[mask], horizon, method, dimension, label))
    return result


def self_check():
    sample = pd.DataFrame({'base_time': pd.to_datetime(['2026-01-01']*3),
                           'y_required': [0, 2, 5], 'model_q80': [1, 2, 3],
                           'baseline_q80': [0, 1, 7]})
    actual = metric_row(sample, 30, 'selected_model', 'all', 'all')
    assert actual['rows'] == 3 and actual['target_mean'] == 2
    assert actual['mae_integer_target_vs_gt'] == 1
    assert actual['mean_shortfall'] == 2/3 and actual['mean_surplus'] == 1/3
    assert actual['requirement_coverage'] == 2/3
    assert metric_row(sample.iloc[:0], 30, 'selected_model', 'all', 'none')['target_mean'] is None
    assert rain_status([np.nan, 0, 2]).tolist() == ['unknown', 'dry', 'wet']
    assert integer_targets([0, 2.000000001, 2.01]).tolist() == [0, 2, 3]
    try:
        integer_targets([np.nan])
    except ValueError:
        pass
    else:
        raise AssertionError('Missing targets must not be filled with zero')


def percent(v):
    return '—' if v is None else f'{100*v:.2f}%'


def decimal(v):
    return '—' if v is None else f'{v:.4f}'


def markdown_table(header, rows):
    lines = ['| ' + ' | '.join(header) + ' |', '| ' + ' | '.join(['---']*len(header)) + ' |']
    lines.extend('| ' + ' | '.join(str(v) for v in row) + ' |' for row in rows)
    return '\n'.join(lines)


def write_markdown(report, slices, target):
    lines = ['# 2단계 추가 진단: 저장된 필요 재고 예측 재검증',
             '기존 모델과 원본 결과는 바꾸지 않고 저장된 평가 예측을 재집계했습니다. 새 학습은 수행하지 않았습니다.',
             '## 검증 범위',
             '- 30·60·90분 평가 패널의 대여소·시점 키, GT·정수 출력, 비음수, 분위수 순서 및 기존 지표 일치 확인.',
             '- 강수·공휴일 조건의 평가 표본 수를 대여소 행 수와 구분하여 **시점 단위**로 확인.',
             '- 미래 GT가 0 / 1~4 / 5대 이상인 구간, 요일 종류, 시간대에 따라 Q80 정수 권장량 진단.',
             '**MAE는 정수 권장량과 필요 재고 GT의 절대 차이입니다. 미래 잔여 재고 예측 MAE가 아니며 Q80 학습 목적 함수(pinball loss)와도 다릅니다. GT 기반 활동 구간은 사후 분석용이고 모델·경로의 선택 입력이 아닙니다.**',
             '## 자료 무결성',
             markdown_table(['구간','전체 행','공통 평가 행','시점','중복','정수 출력 순서 위반','원시 분위수 교차'],
                            [[h['horizon_minutes'],h['panel_rows'],h['common_rows'],h['origins'],
                              h['duplicate_keys'],h['processed_quantile_crossings'],h['raw_quantile_crossings']]
                             for h in report['horizons']]),
             '원시 Q90<Q80 교차는 학습 모델의 원래 결과입니다. 기존 후처리로 순서를 보정한 정수 출력은 모두 Q90≥Q80인지 별도로 확인했습니다.',
             '## 평가 시점의 날씨·공휴일 지원 범위',
             markdown_table(['구간','시점','기온 유효','강수 wet','강수 dry','강수 unknown','공휴일','주말'],
                            [[h['horizon_minutes'],h['origins'],h['origin_conditions']['temperature_available'],
                              h['origin_conditions']['rain']['wet'],h['origin_conditions']['rain']['dry'],
                              h['origin_conditions']['rain']['unknown'],h['origin_conditions']['public_holiday'],
                              h['origin_conditions']['weekend']] for h in report['horizons']]),
             '`weather_available`는 원래 패널에서 **기온의 결측 여부**로 기록된 값입니다. 강수까지 유효하다는 뜻이 아닙니다. 빈 강수는 건조 0mm로 바꾸지 않았습니다.',
             '검증 월 달력: ' + str(report['validation_calendar']['start']) + ' ~ ' + str(report['validation_calendar']['end']) +
             f"; {report['validation_calendar']['days']}일 중 공휴일 {report['validation_calendar']['public_holiday_days']}일, 주말 {report['validation_calendar']['weekend_days']}일입니다.",
             '**2025년 11월 검증 달력과 3월 평가 시점에 공휴일 표본이 없습니다. 공휴일 입력을 학습에 포함한 사실과 공휴일 효과를 평가로 입증한 사실은 구분해야 합니다. 강수도 알려진 시점이 매우 적어 wet/dry 우열을 신뢰성 있게 주장하기 어렵습니다.**',
             '## 전체 및 실제 필요량 구간별 비교',
             '통계와 비교 가능한 동일한 대여소·시점 행만 사용했습니다. `zero`, `one_to_four`, `five_or_more`는 해당 창의 정답 필요 재고가 각각 0, 1~4, 5대 이상인 경우입니다.',
             markdown_table(['구간','GT 구간','방법','행 수','정수 권장 MAE','포함률','평균 제안','평균 부족'],
                            [[r['horizon_minutes'],r['slice'],r['method'],r['rows'],decimal(r['mae_integer_target_vs_gt']),
                              percent(r['requirement_coverage']),decimal(r['target_mean']),decimal(r['mean_shortfall'])]
                             for r in slices if r['slice_dimension'] in {'all','activity_gt'}]),
             '## 해석',
             '- 모든 구간에 0대 필요 GT가 많이 포함되므로 전체 평균만으로 수요가 큰 구간의 성능을 대표할 수 없습니다.',
             '- Q80 모델은 상대적으로 높은 필요 재고를 제안하도록 학습했습니다. MAE만으로 최종 모델을 선택하면 원래 분위수 목적과 충돌할 수 있어 진단 지표로만 사용합니다.',
             '- 모델의 부족량 감소와 평균 권장 재고 증가를 함께 봐야 합니다. 실제 같은 자전거 총수와 차량 제약에서의 효과는 3단계 재배치 비교가 따로 필요합니다.',
             '- 같은 대여소와 겹치는 미래 구간이 반복됩니다. 표의 행을 독립 표본으로 보고 통계적 유의성을 주장하지 않습니다.',
             '- 시간대·요일 종류의 모든 집계와 지원이 없는 빈 구간은 `step2_slices.csv`에 있습니다. 빈 집계의 지표는 공란이며 0으로 대체하지 않습니다.',
             '- 기존 데이터가 이미 검토된 회고 기간이라는 점은 바뀌지 않았습니다. 이번 진단은 새 독립 검증을 만든 것이 아닙니다.',
             '## 산출물',
             '- `step2_diagnostics.json`: 원본 해시, 무결성 검사, 시점별 날씨·달력 지원 범위, 기존 Q80 지표 대조.',
             '- `step2_slices.csv`: 모델/통계의 같은 평가 행에 대한 전체·GT 활동량·요일 종류·시간대 집계.',
             '- `step2_DIAGNOSTICS.md`: 사람이 읽기 쉬운 진단 요약.',
             '재실행: `.venv-model/bin/python modeling/audit_required_stock.py`']
    target.write_text('\n\n'.join(lines)+'\n', encoding='utf-8')


def run(root=ROOT, output=DEFAULT_OUTPUT):
    self_check()
    root, output = Path(root).resolve(), Path(output).resolve()
    source = root/'modeling/runs/required_stock_v1'
    paths = [source/'heldout_predictions.parquet', source/'summary.json', source/'decision_metrics.csv',
             source/'metadata.json', source/'ablation.json', source/'validation.json', source/'runtime_parity.json',
             root/'dataset/calendar/calendar_daily_2024_2026.csv',
             *[source/f'h{h}/selected.joblib' for h in [30,60,90]]]
    before = {str(p.relative_to(root)): file_hash(p) for p in paths}
    panel = pd.read_parquet(paths[0])
    expected = {'station_id','base_time','horizon_minutes','y_required','model_q80','model_q90',
                'model_raw_q80','model_raw_q90','baseline_q80','baseline_q90','baseline_status',
                'weather_available','ctx_rain_mm','ctx_is_weekend','ctx_is_public_holiday'}
    if not expected.issubset(panel):
        raise ValueError('Missing prediction panel columns: '+repr(sorted(expected-set(panel))))
    if set(panel.horizon_minutes) != {30,60,90}:
        raise ValueError('Unexpected evaluation horizon set')
    panel['base_time'] = pd.to_datetime(panel.base_time)
    if panel.base_time.isna().any() or panel.base_time.dt.tz is not None:
        raise ValueError('Expected complete timezone-naive KST origin times')
    report = {'created_at_utc': datetime.now(timezone.utc).isoformat(),
              'purpose': 'Read-only audit of saved predictions; no refit or source mutation',
              'time_basis': 'Asia/Seoul (timezone-naive KST panel)',
              'metric_definition': 'MAE/coverage/shortfall/surplus use integer Q80 recommendation vs required-starting-stock GT',
              'activity_definition': 'Retrospective GT-only diagnostic; never a prediction or allocation input',
              'source_sha256': before, 'horizons': []}
    official = pd.read_csv(source/'decision_metrics.csv')
    summary = json.loads((source/'summary.json').read_text())
    for horizon, group in panel.groupby('horizon_minutes', sort=True):
        duplicate = int(group.duplicated(['station_id','base_time','horizon_minutes']).sum())
        if duplicate:
            raise AssertionError('Duplicate evaluation keys')
        numeric = group[['y_required','model_q80','model_q90','model_raw_q80','model_raw_q90']].to_numpy(dtype=float)
        if not np.isfinite(numeric).all() or (numeric < 0).any():
            raise AssertionError('Missing, negative or nonfinite GT/model output')
        if not np.equal(group.y_required, np.floor(group.y_required)).all():
            raise AssertionError('GT is not an integer stock requirement')
        p80 = integer_targets(group.model_raw_q80)
        p90 = integer_targets(np.maximum(group.model_raw_q80,group.model_raw_q90))
        if not np.array_equal(p80,group.model_q80) or not np.array_equal(p90,group.model_q90):
            raise AssertionError('Saved integer outputs disagree with recorded postprocessing')
        processed_cross = int((group.model_q90 < group.model_q80).sum())
        if processed_cross:
            raise AssertionError('Postprocessed quantile crossing')
        context = ['weather_available','ctx_rain_mm','ctx_is_weekend','ctx_is_public_holiday']
        if (group.groupby('base_time')[context].nunique(dropna=False) > 1).any().any():
            raise AssertionError('Context differs between stations at same origin')
        origins = group.drop_duplicates('base_time')
        counts = rain_status(origins.ctx_rain_mm).value_counts()
        conditions = {'temperature_available': int(origins.weather_available.sum()),
                      'rain': {k:int(counts.get(k,0)) for k in ['wet','dry','unknown']},
                      'public_holiday': int((origins.ctx_is_public_holiday == 1).sum()),
                      'public_holiday_unknown': int(origins.ctx_is_public_holiday.isna().sum()),
                      'weekend': int((origins.ctx_is_weekend == 1).sum())}
        common = group[group.baseline_status != 'unavailable']
        if not common.baseline_status.isin(['ready','limited']).all():
            raise AssertionError('Unknown baseline availability status')
        if not np.isfinite(common[['baseline_q80','baseline_q90']].to_numpy(dtype=float)).all():
            raise AssertionError('Common comparison rows have missing baseline values')
        comparisons = []
        for method in ['selected_model','historical_profile']:
            row = metric_row(common,horizon,method,'all','all')
            ref = official[(official.horizon_minutes == horizon) & (official.candidate == method) &
                           (official['quantile'] == .8)]
            if len(ref) != 1:
                raise AssertionError('Ambiguous official Q80 reference')
            ref = ref.iloc[0]
            for computed, saved in [('target_mean','mean_target_stock'),('requirement_coverage','requirement_coverage'),
                                    ('mean_shortfall','mean_shortfall'),('mean_surplus','mean_surplus')]:
                if not np.isclose(row[computed],ref[saved],rtol=1e-10,atol=1e-12):
                    raise AssertionError('Recomputed Q80 metric mismatch: '+computed)
            comparisons.append(row)
        card = next(c for c in summary['cards'] if c['horizon_minutes'] == horizon)
        if len(common) != card['common_test_rows'] or len(group) != card['test_rows'] or len(origins) != card['test_origins']:
            raise AssertionError('Panel support differs from original summary')
        report['horizons'].append({'horizon_minutes':int(horizon), 'panel_rows':len(group), 'common_rows':len(common),
                                  'origins':len(origins), 'first_time':str(origins.base_time.min()),
                                  'last_time':str(origins.base_time.max()), 'duplicate_keys':duplicate,
                                  'model_nonnegative':True,'gt_nonnegative_integer':True,
                                  'raw_quantile_crossings':int((group.model_raw_q90 < group.model_raw_q80).sum()),
                                  'processed_quantile_crossings':processed_cross,
                                  'postprocessing_exact':True,'origin_conditions':conditions,
                                  'q80_official_metrics_reproduced':True,'q80_comparison':comparisons})
    calendar = pd.read_csv(root/'dataset/calendar/calendar_daily_2024_2026.csv')
    dates = pd.to_datetime(calendar.date)
    month = calendar.loc[(dates >= '2025-11-01') & (dates < '2025-12-01')]
    if len(month) != 30 or month.date.duplicated().any() or month[['is_weekend','is_public_holiday']].isna().any().any():
        raise AssertionError('Incomplete validation calendar')
    report['validation_calendar'] = {'start':str(month.date.min()),'end':str(month.date.max()),'days':len(month),
                                     'public_holiday_days':int(month.is_public_holiday.sum()),
                                     'weekend_days':int(month.is_weekend.sum()),
                                     'interpretation':'Calendar day counts; validation sample holiday labels were not saved separately.'}
    common = panel[panel.baseline_status != 'unavailable']
    slices = build_slices(common)
    for horizon, group in common.groupby('horizon_minutes'):
        for method in ['selected_model','historical_profile']:
            for dimension in ['activity_gt','day_type','time_band']:
                if sum(r['rows'] for r in slices if r['horizon_minutes']==horizon and r['method']==method and r['slice_dimension']==dimension) != len(group):
                    raise AssertionError('Slice partition does not cover common rows exactly')
    after = {str(p.relative_to(root)): file_hash(p) for p in paths}
    if before != after:
        raise AssertionError('A source artifact changed during read-only audit')
    report['self_validation'] = {'synthetic_edge_cases_passed':True,'slice_partitions_exact':True,
                                 'saved_metrics_reproduced':True,'source_artifacts_unchanged':True}
    output.mkdir(parents=True,exist_ok=True)
    (output/'step2_diagnostics.json').write_text(json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf-8')
    pd.DataFrame(slices).to_csv(output/'step2_slices.csv',index=False,encoding='utf-8-sig')
    write_markdown(report,slices,output/'step2_DIAGNOSTICS.md')
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--project-root',type=Path,default=ROOT)
    parser.add_argument('--output',type=Path,default=DEFAULT_OUTPUT)
    options = parser.parse_args()
    result = run(options.project_root,options.output)
    print(json.dumps({'output':str(options.output),'horizons':len(result['horizons']),
                      'self_validation':result['self_validation']},ensure_ascii=False))
