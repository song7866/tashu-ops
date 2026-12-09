"""Summarize the finished first run; no model selection uses test labels."""
from pathlib import Path
import json
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
RUN = ROOT / 'runs/first_run'
NAMES = {'y_stock30':'30분 뒤 재고','y_stock60':'60분 뒤 재고',
         'y_rentals30':'30분 대여 건수','y_rentals60':'60분 대여 건수',
         'y_returns30':'30분 반납 건수','y_returns60':'60분 반납 건수'}


def main():
    summary = json.loads((RUN/'summary.json').read_text())
    rows=[]
    for card in summary['models']:
        target,chosen=card['target'],card['selected_candidate']
        selected=next(x for x in summary['metrics'] if x['target']==target and x['candidate']==chosen and x['partition']=='test')
        base=next(x for x in summary['metrics'] if x['target']==target and x['candidate']=='persistence' and x['partition']=='test')
        rows.append({'target':target,'name':NAMES[target],'selected':chosen,'test_rows':selected['rows'],
                     'test_mae':selected['mae'],'test_rmse':selected['rmse'],
                     'baseline_rmse':base['rmse'],
                     'rmse_improvement_percent':100*(base['rmse']-selected['rmse'])/base['rmse'],
                     'positive_target_mae':selected['positive_target_mae'],
                     'zero_target_percent':100*selected['zero_target_fraction']})
    pd.DataFrame(rows).to_csv(RUN/'selected_results.csv',index=False,encoding='utf-8-sig')
    consistency={}
    for side in ['rentals','returns']:
        for partition in ['test','shift']:
            a=pd.read_parquet(RUN/f'y_{side}30/predictions_{partition}.parquet')
            b=pd.read_parquet(RUN/f'y_{side}60/predictions_{partition}.parquet')
            m=a[['station_id','base_time','pred_selected']].merge(b[['station_id','base_time','pred_selected']],on=['station_id','base_time'],suffixes=('_30','_60'),validate='one_to_one')
            consistency[side+'_'+partition]={'rows':len(m),'fraction_60m_less_than_30m':float((m.pred_selected_60+1e-9<m.pred_selected_30).mean())}
    (RUN/'consistency.json').write_text(json.dumps(consistency,ensure_ascii=False,indent=2)+'\n')
    # Artifact predictions already roundtrip-checked by training runner.
    expected={c['target'] for c in summary['models']}
    assert expected==set(NAMES)
    assert all(c['roundtrip_verified_rows']==1024 for c in summary['models'])
    assert np.isfinite(pd.DataFrame(rows)[['test_mae','test_rmse']].to_numpy()).all()
    print(json.dumps({'targets':len(rows),'restored_prediction_checks':6*1024,'results':rows,'consistency':consistency},ensure_ascii=False,indent=2))


if __name__=='__main__':main()
