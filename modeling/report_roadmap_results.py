"""Summarize saved model experiments and the new paired reserve-guard comparison.

This report does not train models, alter their weights, or deploy a policy.
"""
from __future__ import annotations

import argparse
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
NAMES = {'no_rebalance': '재배치 없음', 'fixed6': '고정 6대',
         'historical_q80': '과거 통계', 'context_model_q80': '필요 재고 모델',
         'context_model_guarded_q80': '모델 + 유지 재고 보호'}
ORDER = list(NAMES)


def table(headers, rows):
    return '\n'.join(['| ' + ' | '.join(headers) + ' |',
                      '| ' + ' | '.join(['---'] * len(headers)) + ' |',
                      *['| ' + ' | '.join(map(str, row)) + ' |' for row in rows]])


def fraction(numerator, denominator):
    return f'{int(numerator):,}/{int(denominator):,} ({numerator/denominator:.2%})' if denominator else '해당 없음'


def render(out):
    source = ROOT/'modeling/runs/required_stock_v1'
    model = json.loads((source/'summary.json').read_text())
    diagnostics = json.loads((out/'step2_diagnostics.json').read_text())
    comparison = json.loads((out/'rebalance_report.json').read_text())
    frame = pd.read_csv(out/'rebalance_summary.csv')
    cases = pd.read_csv(out/'rebalance_scenarios.csv')
    required = set(ORDER)
    assert set(frame.policy) == required
    assert len(cases) == 2880
    assert comparison['all_bike_conservation_checks_passed']
    assert comparison['all_raw_trace_counts_match_audited_gt']
    paired = []
    for (horizon, budget), group in cases.groupby(['horizon_minutes','bikes_per_station']):
        pivot = group.pivot(index='base_time', columns='policy', values='unmet_requests')
        for reference in ['historical_q80','context_model_q80']:
            delta = pivot.context_model_guarded_q80-pivot[reference]
            paired.append({'horizon_minutes':int(horizon),'bikes_per_station':float(budget),
                           'reference':reference,'guard_minus_reference_unmet':int(delta.sum()),
                           'improved':int((delta<0).sum()),'worsened':int((delta>0).sum()),
                           'tied':int((delta==0).sum())})
    pd.DataFrame(paired).to_csv(out/'guarded_paired_comparison.csv',index=False)
    budget2 = frame[frame.bikes_per_station.eq(2)].copy()
    report_rows=[]
    for h in [30,60]:
        part=budget2[budget2.horizon_minutes.eq(h)].set_index('policy')
        baseline=part.loc['no_rebalance','unmet_requests']
        for name in ORDER:
            r=part.loc[name]
            report_rows.append([h,NAMES[name],f'{int(r.unmet_requests):,}',f'{int(baseline-r.unmet_requests):+,}',
                                int(r.donor_new_unmet_requests),f'{r.distance_km:.2f}',
                                fraction(r.fully_supplied_targets,r.selected_targets),
                                fraction(r.delivered_bikes,r.requested_delivery_bikes)])
    make_figure(budget2,out)
    stamp=datetime.now(timezone(timedelta(hours=9))).isoformat(timespec='seconds')
    text=['# 2·3단계 실행 결과: 필요 재고 모델과 동일 자원 재배치 비교',
          f'작성: {stamp} · 대상 서비스 v0.8 · 산출물 폴더 `{out.relative_to(ROOT)}`',
          '## 실행한 범위',
          '2단계의 필요 재고 모델 학습·날씨/달력 입력 제거 실험은 이미 완료되어 있어 저장 결과와 모델을 재사용했다. 이번에는 추가 학습 없이 입력 가용성·활동량별 성능을 재점검하고, 3단계에 현재 서비스의 유지 재고 보호 기준을 추가한 5개 정책 비교를 실제로 다시 실행했다. 원래 모델과 원래 실험 결과 파일은 변경하지 않았다.',
          table(['단계','완료 내용'],[
              ['2. 필요 재고 모델','30/60/90분 Q80·Q90 모델, 통계 비교, 날씨/달력 제거 실험 + 이번 입력 가용성·구간별 진단'],
              ['3. 같은 자원 재배치','192개 시각·대응 조합 × 재고 예산 3개 × 정책 5개 = 2,880개 비교'],
              ['4. AWS','이번 작업 범위에 포함하지 않음. 기존 로컬 v0.8 시범 모델 연결 유지']]),
          '## 2단계: 어떤 모델을 사용했나',
          table(['창','모델','학습 행','검증 행','검증 손실 합: 모델','검증 손실 합: 통계'],[
              [c['horizon_minutes'],{'hgb':'HistGradientBoosting','lightgbm':'LightGBM'}[c['selected_family']],
               f"{c['train_rows']:,}",f"{c['validation_rows']:,}",
               f"{c['validation_scores'][c['selected_family']]:.6f}",f"{c['baseline_validation_pinball_sum']:.6f}"]
              for c in model['cards']]),
          '손실은 Q80+Q90 pinball loss 합이며 낮을수록 좋다. 검증에서는 세 모델 모두 통계 기준선을 근소하게 이기지 못했다. 현재 연결은 중간평가 시연을 위한 것이며 성능 우위가 확인되어 자동 승격한 것이 아니다.',
          '### 평가 구간의 재고 제안과 부족량',
          table(['창','방법','Q80 손실','평균 권장 재고','평균 계산상 부족량'],[
              [r['horizon_minutes'],{'selected_model':'모델','historical_profile':'통계'}[r['candidate']],
               f"{r['pinball']:.6f}",f"{r['mean_target_stock']:.3f}",f"{r['mean_shortfall']:.3f}"]
              for r in model['decision_metrics'] if float(r['quantile'])==.8]),
          '3월 평가에서 모델은 계산상 부족을 줄였지만 더 많은 재고를 제안했다. 따라서 같은 자전거·차량 조건의 3단계 비교가 필요하다. Pinball은 정수 올림 전의 연속 예측, 평균 권장 재고와 부족량은 올림한 정수 기준이다.',
          '### 이번 입력 가용성·구간별 점검',
          '평가 시점에는 공휴일이 없고, 강수값도 대부분 결측이다. 기온 등 일부 날씨가 있다는 `weather_available` 표시와 강수값의 가용성은 다르다. 날씨·달력을 입력으로 연결한 것과 그 효과를 통계적으로 입증한 것을 구분해야 한다.',
          '자세한 시점별 가용성, 비음수·중복 점검, 활동량·요일·시각별 결과는 [step2_DIAGNOSTICS.md](step2_DIAGNOSTICS.md)와 [step2_slices.csv](step2_slices.csv)에 있다. 활동량별 분류는 실제 정답을 사용한 사후 진단이며 실시간 판단 입력이 아니다.',
          '## 3단계: 같은 조건에서 비교한 정책',
          table(['정책','보충 목표','수거 후 유지'],[
              ['재배치 없음','이동 없음','이동 없음'],['고정 6대','6대','3대'],
              ['과거 통계','통계 Q80','통계 Q90'],['필요 재고 모델','모델 Q80','모델 Q90'],
              ['모델 + 유지 재고 보호','모델 Q80','max(모델 Q80, 모델 Q90, 통계 Q90)']]),
          '마지막 정책은 이번에 추가한 비교다. 현재 v0.8의 유지량 보호를 적용하지만, 운영 화면 전체의 완전한 재현은 아니다. 모든 정책에 같은 큰 부족량 우선 경로를 사용했고, 실제 운영의 과거 표본 기반 priorityScore와 과거 재고 모델·새 부족 경보는 재현하지 않았다. 당시 실제 과거 재고 입력이 없기 때문이다.',
          table(['공통 조건','설정'],[
              ['초기 자전거','대여소당 평균 1/2/4대 예산. 시각·예산마다 고정 시드 다항분포로 합성; 같은 시각의 모든 정책이 동일 재고 사용'],
              ['차량','빈 차량 1대, 적재 한도 20대, 공통 출발점'],
              ['시간','30분 또는 60분; 상하차 정차당 2분'],
              ['이동','직선거리 ×1.3, 평균 22km/h 근사. OSRM 실시간 도로/교통 재현이 아님'],
              ['대상','최대 4개 보충지, 각 시각에 동일 대여소 집합'],
              ['수요 재생','과거 완료 대여·반납 시각. 대여 실패 시 대응 반납도 만들지 않음'],
              ['계획 정보','시작 시점의 예측·초기 재고만 사용. 미래 실제 요청은 평가 재생 단계에서만 사용']]),
          '### 4개 요청 지표의 정의',
          table(['지표','계산','해석'],[
              ['부족 감소량','재배치 없음의 미처리 건수 − 해당 정책 미처리 건수','플러스가 개선. 과거 완료 이용을 요청으로 간주한 모의 결과'],
              ['수거지 추가 부족','재배치 없음에서는 처리됐으나 해당 정책에서는 실패한 요청 중 실제 수거지 요청','재배치 결과 수거지에서 추가 발생한 미처리. 반납 흐름 변화도 영향을 줄 수 있음'],
              ['이동거리','모든 계획 구간의 근사거리 합','아래 표는 96개 경로의 합계, 한 경로 길이가 아님'],
              ['기한 내 보충 완료율','시작 시 계산한 요구 보충량을 기한 안에 모두 공급한 선택 대여소 / 선택 대여소, 실제 공급량 / 요구 공급량','최종 재고가 목표 이상인지와는 다른 지표. 정책별 분모도 함께 표시']]),
          '계획 단계의 시간 준수율은 늦는 구간을 미리 제외하기 때문에 설계상 100%다. 이를 성능 개선으로 내세우지 않고, 선택한 대상과 요구 수량을 얼마나 채웠는지를 완료 지표로 사용한다.',
          '### 대여소당 평균 2대 예산: 96개 시나리오 합계',
          table(['대응','정책','미처리 요청','순감소량','수거지 추가 부족','거리 합계 km','목표 완전 보충','요구 수량 공급'],report_rows),
          '![같은 자원 재배치 비교](comparison_budget2.png)',
          '그래프: 부족 순감소량·수거지 추가 부족은 96개 시나리오 합계, 거리는 시나리오당 평균, 목표 완료율은 전체 분자/분모로 집계했다. 초기 재고와 요청은 정책 간 같지만 보충 목표가 달라 완료율의 분모는 정책마다 다르다.',
          '### 추가 유지 재고 보호의 짝지은 비교',
          table(['대응','초기 평균 예산','비교 대상','보호 정책 − 비교 대상 미처리','개선 시각','악화 시각','동일 시각'],[
              [r['horizon_minutes'],r['bikes_per_station'],NAMES[r['reference']],f"{r['guard_minus_reference_unmet']:+d}",
               r['improved'],r['worsened'],r['tied']] for r in paired]),
          '음수이면 유지 보호 정책의 미처리가 적다. 서로 겹치는 시나리오가 있으므로 독립 표본으로 유의확률을 계산하거나 합계를 고유 이용자 수로 해석하지 않는다.',
          '## 검증과 판단',
          f"- 자전거 보존 검사: **{comparison['all_bike_conservation_checks_passed']}**.",
          f"- 원천 완료 대여·반납 건수와 GT 대조: **{comparison['all_raw_trace_counts_match_audited_gt']}**.",
          '- 모의 결과를 실제 운영 개선율이나 잠재 미충족 수요 예측 성능으로 주장하지 않는다.',
          '- 원래 모델은 검증 기준선보다 우세하지 않았고 정책별 결과도 조건에 따라 다르다. 중간평가에서는 구현한 판단·경로 흐름과 이 비교 결과를 함께 보여주는 것이 적절하다.',
          '- 실제 수거지 유지 기준은 그대로 보수적으로 둔다. 이 실험 결과만으로 현재 서비스의 보호 장치를 낮추거나 모델을 자동 교체하지 않는다.',
          '## 산출물 및 재현',
          table(['파일','내용'],[
              ['step2_DIAGNOSTICS.md / step2_diagnostics.json / step2_slices.csv','모델 입력 가용성·활동량/시각별 진단'],
              ['rebalance_report.json / rebalance_summary.csv','5개 정책의 설정과 전체 예산 집계'],
              ['rebalance_scenarios.csv','2,880개 시나리오·정책별 상세 결과'],
              ['guarded_paired_comparison.csv','보호 정책 vs 통계·기존 모델의 짝지은 비교'],
              ['rebalance_trace_audit.csv','원천 요청·반납과 GT 대조'],
              ['source_files_sha256.json / source_integrity.json','원래 실험 파일 보존 확인'],
              ['comparison_budget2.png','4개 지표 비교 그래프']]),
          '프로젝트 루트에서 실행한다. 아래 명령은 기존 학습 모델을 다시 학습하지 않는다.',
          '```sh\n.venv-model/bin/python -m modeling.audit_required_stock\n.venv-model/bin/python -m modeling.evaluate_rebalance \\\n  --include-guarded \\\n  --output-dir modeling/runs/roadmap_2_3_v1\n.venv-model/bin/python -m modeling.report_roadmap_results\n```',
          '기존 전체 모델 명세는 `docs/MODEL_SPECIFICATION_v0.8.md`, 시연 절차는 `docs/MIDTERM_DEMO.md`를 참고한다.']
    (out/'RESULTS.md').write_text('\n\n'.join(text)+'\n',encoding='utf-8')
    original=json.loads((out/'source_files_sha256.json').read_text())
    import hashlib
    modified=[path for path,old in original.items() if hashlib.sha256((ROOT/path).read_bytes()).hexdigest()!=old]
    integrity={'checked_files':len(original),'changed_original_files':modified,'unchanged':not modified}
    (out/'source_integrity.json').write_text(json.dumps(integrity,indent=2)+'\n')
    assert not modified, modified
    print(json.dumps({'report':str(out/'RESULTS.md'),'scenario_rows':len(cases),'source_integrity':integrity}))


def make_figure(frame,out):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    from matplotlib import font_manager
    korean_font=Path('/System/Library/Fonts/AppleSDGothicNeo.ttc')
    korean=korean_font.is_file()
    if korean:
        font_manager.fontManager.addfont(str(korean_font))
        plt.rcParams['font.family']=font_manager.FontProperties(fname=str(korean_font)).get_name()
        plt.rcParams['axes.unicode_minus']=False
    labels={'fixed6':'Fixed 6','historical_q80':'Historical','context_model_q80':'Model','context_model_guarded_q80':'Model + reserve guard'}
    if korean:
        labels={key:NAMES[key] for key in labels}
    colors=['#94a3b8','#3b82f6','#a78bfa','#10b981']
    fig,axes=plt.subplots(2,2,figsize=(13,8),layout='constrained')
    fig.suptitle('동일 자원 재배치 모의 비교 | 대여소당 평균 2대' if korean else
                 'Equal-resource retrospective comparison | 2 bikes per station',fontsize=16,weight='bold')
    metrics=[('avoided','Net fewer unfulfilled requests','Total across 96 scenarios'),
             ('donor_new_unmet_requests','Additional unfulfilled requests at donors','Total across 96 scenarios'),
             ('distance','Average route distance','km per scenario'),
             ('completion','Selected targets fully supplied by deadline','Percent (policy-specific target count)')]
    if korean:
        metrics=[('avoided','재배치 없음 대비 미처리 순감소','96개 시나리오 합계 · 건'),
                 ('donor_new_unmet_requests','수거지에서 추가 발생한 미처리','96개 시나리오 합계 · 건'),
                 ('distance','평균 이동거리','시나리오당 km'),
                 ('completion','기한 내 요구 보충량을 모두 공급한 대상','% · 정책별 선택 대상 수 기준')]
    for ax,(metric,title,ylabel) in zip(axes.flat,metrics):
        for i,(key,label) in enumerate(labels.items()):
            y=[]
            for h in [30,60]:
                part=frame[frame.horizon_minutes.eq(h)].set_index('policy');r=part.loc[key]
                y.append(part.loc['no_rebalance','unmet_requests']-r.unmet_requests if metric=='avoided' else
                         r.distance_km/r.scenario_count if metric=='distance' else
                         100*r.fully_supplied_targets/r.selected_targets if metric=='completion' else r[metric])
            bars=ax.bar(np.arange(2)+(i-1.5)*.18,y,.17,label=label,color=colors[i])
            ax.bar_label(bars,fmt='%.1f' if metric in ['distance','completion'] else '%d',padding=3,fontsize=8)
        ax.set_xticks([0,1],['30분','60분'] if korean else ['30 min','60 min']);ax.set_title(title,fontsize=11,weight='bold')
        ax.set_ylabel(ylabel,fontsize=9);ax.grid(axis='y',alpha=.18);ax.set_axisbelow(True)
        ax.spines[['right','top']].set_visible(False)
        low,high=ax.get_ylim();ax.set_ylim(min(0,low),high*1.18)
    handles,legend=axes[0,0].get_legend_handles_labels()
    fig.legend(handles,legend,loc='outside lower center',ncol=4,frameon=False)
    fig.savefig(out/'comparison_budget2.png',dpi=160,facecolor='white');plt.close(fig)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output-dir',type=Path,default=ROOT/'modeling/runs/roadmap_2_3_v1')
    args=parser.parse_args();render(args.output_dir.resolve())
