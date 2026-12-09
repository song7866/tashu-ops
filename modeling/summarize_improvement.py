"""Create a candid diagnosis and v2 development comparison report."""
from pathlib import Path
import json
import pandas as pd

ROOT=Path(__file__).resolve().parent
OUT=ROOT/'runs/improvement_v2'
NAMES={'y_stock30':'30분 재고','y_stock60':'60분 재고','y_rentals30':'30분 대여',
       'y_rentals60':'60분 대여','y_returns30':'30분 반납','y_returns60':'60분 반납'}


def main():
    first=pd.read_csv(ROOT/'runs/first_run/selected_results.csv').set_index('target')
    stock=pd.read_csv(OUT/'stock/metrics.csv')
    trip=json.loads((OUT/'trip/summary.json').read_text())
    risk=json.loads((OUT/'shortage/summary.json').read_text())
    if len(trip['cards'])!=4:raise ValueError('Trip experiments have not finished')
    results=[]
    for target,name in NAMES.items():
        old=first.loc[target]
        if target.startswith('y_stock'):
            row=stock[(stock.target==target)&(stock.partition=='test')].iloc[0]
            mae,rmse=float(row.mae),float(row.rmse)
            candidate=str(row.model)+';alpha='+str(row.alpha)
        else:
            card=next(c for c in trip['cards'] if c['target']==target)
            candidate=card['selected_candidate']
            row=next(r for r in trip['metrics'] if r['target']==target and r['partition']=='test' and r['candidate']==candidate)
            mae,rmse=row['mae'],row['rmse']
        results.append({'target':target,'name':name,'candidate':candidate,
                        'previous_mae':float(old.test_mae),'new_mae':mae,
                        'previous_rmse':float(old.test_rmse),'new_rmse':rmse,
                        'rmse_improvement_percent':100*(1-rmse/float(old.test_rmse))})
    pd.DataFrame(results).to_csv(OUT/'comparison.csv',index=False,encoding='utf-8-sig')
    lines=['# 성능 진단과 2차 개발 실험','',
           '2026-11-17. 기존 결과의 약점을 원인별로 확인하고 세 가지 변경을 실제 학습했다. 원본과 first_run은 보존했다. 후보 선택은 기존 검증 구간만 사용했지만, 테스트를 이미 확인한 뒤 설계를 바꿨으므로 이 결과는 **재사용 평가 구간에서의 개발 비교**다. 새로운 미사용 기간에서 검증하기 전 일반화 개선으로 확정하지 않는다.','',
           '## 확인된 약점','',
           '- 재고 검증 구간의 재고 불변 비율은 30분91.65%·60분86.60%였지만 테스트는72.52%·64.07%였다. 검증이 야간·오전에 치우쳐 변화가 적은 기준 예측에 유리할 수 있다.','- 기존 전체 부족 재현율97~98%는 이미 부족한 대여소의 지속까지 포함한다. 현재3대초과에서 미래3대이하로 새로 부족해지는 사례만 보면 기존 회귀모델의 탐지율은약0.9~4.3%였다. 전체부족탐지율은 조기경보성능이 아니다.','- 대여·반납 테스트의72~82%가0건이다. 실제5건이상 구간 MAE는3.43~4.02건으로, 전체평가에 비해혼잡구간오차가크다.','',
           '## 변경과 결과','',
           '재고: 미래재고 자체 대신 현재 대비 변화량을 학습하고, 검증에서 보정강도0/0.1/0.25/0.5/1을 비교했다. 두 목표 모두0.25가 선택됐다. 이용량: 학습에 등장한 대여소만 범주 사전으로 만들고 LightGBM의 대여소 범주 입력과400/600회 학습·leaf31/63후보를 비교했다. 새 부족: 현재3대초과인 사례를 대상으로 별도 이진분류를 시도했다.','',
           '| 대상 | 이전 RMSE | 2차 RMSE | 감소율 | 이전 MAE | 2차 MAE |','| --- | ---: | ---: | ---: | ---: | ---: |']
    for r in results:lines.append(f'| {r["name"]} | {r["previous_rmse"]:.4f} | {r["new_rmse"]:.4f} | {r["rmse_improvement_percent"]:.2f}% | {r["previous_mae"]:.4f} | {r["new_mae"]:.4f} |')
    lines+=['','재고는 RMSE가 소폭 줄었지만 MAE는 악화됐다. 단순 변경으로 전반 성능이 크게 좋아졌다고 평가할 수 없다. 이용량도 목표별 개선 폭이 다르며, 세부 양상은 trip/metrics.csv에 남겼다.','',
            '## 새로 부족해질 대여소 탐지','',
            '대상은 현재재고>3, 정답은 정확히30/60분 뒤재고<=3이다. 도중한번이라도부족해지는사건은아니다. 분류 임계값은 검증F1로선택했다. 균형가중치로 학습한 출력은 **보정된 확률이 아닌 점수**다.','',
            '| 예측 | 방식 | 정밀도 | 재현율 | F1 |','| --- | --- | ---: | ---: | ---: |']
    for r in risk['metrics']:
        if r['partition']=='test' and r['candidate']!='no_alert':
            name='현재4대면경보' if r['candidate']=='current_4_rule' else r['candidate']
            lines.append(f'| {r["horizon"]}분 | {name} | {r["precision"]:.1%} | {r["recall"]:.1%} | {r["f1"]:.1%} |')
    lines+=['','새 분류기는 기존 회귀값 임계처리보다 많은 새 부족을 잡지만 오경보가 남아 있다. 현재4대경보규칙과 비교하면 정밀도는 높아지고 재현율은 낮아지는 교환관계이며 F1 차이도 제한적이다. 모델의 필요성은 이 단순규칙과 비용 기준으로 판단해야 한다.','',
            '## 다음 판단','',
            '1. 최종목표를 재고오차와 새부족조기경보로 나누고, 새부족재현율·정밀도·알림건수 및 혼잡구간오차를 별도로 평가한다.','2. 재고 스냅샷 수집기간을 늘려 여러 요일·시간대가 포함된 시간순검증을 구성한다. 반복사용한 현재테스트를 새최종평가처럼 주장하지 않는다.','3. 대여·반납로그의 실제 실시간입력가용성을 확보하고, 가능하면재배치·회수 기록을 추가한다.','4. 고정훈련표본 확대, 과거동일요일시간패턴, 누수없는범주처리, 30/60분일관성 등 변경을 하나씩 비교한다. 무작위행분할로 점수를 높이지 않는다.','',
            '## 산출물','',
            '- comparison.csv: 6개목표 이전/2차평가 비교.','- stock/: 변화량회귀모델, 검증후보 및예측.','- trip/: 대여소범주 LightGBM 모델과 검증선택·예측.','- shortage/: 새부족분류모델, 임계값, 예측·혼란행렬지표.','- ../performance_diagnosis/diagnosis.json: 최초모형상태의조건별상세오차.','',
            '여러지표중하나만좋아졌다고최적모델로확정하지않았다. UI 및AWS에자동배포하지않았다.']
    (OUT/'RESULTS.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')
    print(json.dumps(results,ensure_ascii=False,indent=2))


if __name__=='__main__':main()
