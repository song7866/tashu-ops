"""Residual inventory experiment; select on existing validation, not test.

The earlier holdout has already been inspected. Results here are development
comparisons; a new data period is necessary for independent confirmation.
"""
from pathlib import Path
import json
import time
import joblib
import numpy as np
import pandas as pd
import lightgbm as lgb
from sklearn.ensemble import HistGradientBoostingRegressor
from threadpoolctl import threadpool_limits
from train_models import assign_stock_partition, model_features, metrics

ROOT=Path(__file__).resolve().parent
OUT=ROOT/'runs/improvement_v2/stock'


def new_shortage(y, pred, now):
    eligible=now>3
    actual=(y<=3)&eligible
    alert=(pred<=3)&eligible
    tp=int(np.sum(actual&alert))
    return {'new_shortage_cases':int(actual.sum()),'new_shortage_alerts':int(alert.sum()),
            'new_shortage_recall':tp/max(int(actual.sum()),1),
            'new_shortage_precision':tp/max(int(alert.sum()),1)}


def run():
    OUT.mkdir(parents=True,exist_ok=True)
    frame=assign_stock_partition(pd.read_parquet(ROOT/'data/stock_features.parquet'))
    results=[];cards=[]
    for horizon in [30,60]:
        target=f'y_stock{horizon}'
        df=frame[frame[target].notna()].copy()
        features,_=model_features(df,'stock')
        sets={s:df[df.partition==s] for s in ['train','valid','test']}
        train,valid=sets['train'],sets['valid']
        x=train[features].to_numpy(dtype='float32')
        delta=(train[target]-train.stock_now).to_numpy()
        target_out=OUT/target;target_out.mkdir(exist_ok=True)
        fitted={};candidate_scores=[]
        for name in ['delta_hgb','delta_lgbm']:
            if name=='delta_hgb':
                model=HistGradientBoostingRegressor(loss='squared_error',max_iter=200,
                    max_leaf_nodes=15,min_samples_leaf=150,l2_regularization=10,
                    learning_rate=.03,early_stopping=False,random_state=2026)
            else:
                model=lgb.LGBMRegressor(objective='regression',n_estimators=200,
                    num_leaves=15,min_child_samples=150,reg_lambda=10,
                    learning_rate=.03,n_jobs=4,random_state=2026,verbosity=-1,
                    deterministic=True,force_col_wise=True)
            began=time.perf_counter()
            with threadpool_limits(limits=4):
                model.fit(x,delta)
                dv=model.predict(valid[features].to_numpy(dtype='float32'))
            fitted[name]=model
            for alpha in [0.0,.1,.25,.5,1.0]:
                p=np.maximum(0,valid.stock_now.to_numpy()+alpha*dv)
                score=metrics(valid[target],p,valid.station_id,'stock')
                candidate_scores.append({'model':name,'alpha':alpha,'validation_rmse':score['rmse']})
            joblib.dump({'model':model,'features':features,'transform':'predict delta; add current stock; clip >=0'},target_out/f'{name}.joblib',compress=3)
            print(json.dumps({'target':target,'model':name,'fit_seconds':time.perf_counter()-began}),flush=True)
        best=min(candidate_scores,key=lambda r:(r['validation_rmse'],r['alpha']))
        selected={'candidate':'residual','target':target,'model':fitted[best['model']],
                  'feature_columns':features,'alpha':best['alpha'],
                  'base_column':'stock_now','postprocess':'max(0, stock_now + alpha*model.predict(X))',
                  'selection':'existing validation RMSE only; alpha0 = persistence',
                  'evaluation_status':'reused holdout, development result'}
        joblib.dump(selected,target_out/'selected.joblib',compress=3)
        for part in ['valid','test']:
            sub=sets[part];now=sub.stock_now.to_numpy();y=sub[target].to_numpy()
            with threadpool_limits(limits=4):d=fitted[best['model']].predict(sub[features].to_numpy(dtype='float32'))
            p=np.maximum(0,now+best['alpha']*d)
            baseline=metrics(y,now,sub.station_id,'stock')
            row={'target':target,'partition':part,**best,**metrics(y,p,sub.station_id,'stock'),
                 **new_shortage(y,p,now),'baseline_rmse':baseline['rmse']}
            results.append(row)
            out=sub[['station_id','base_time',target,'stock_now']].copy()
            out['prediction']=p;out.to_parquet(target_out/f'predictions_{part}.parquet',index=False)
        restored=joblib.load(target_out/'selected.joblib')
        test=sets['test'].head(100)
        with threadpool_limits(limits=4):
            a=np.maximum(0,test.stock_now.to_numpy()+best['alpha']*fitted[best['model']].predict(test[features].to_numpy(dtype='float32')))
            b=np.maximum(0,test.stock_now.to_numpy()+restored['alpha']*restored['model'].predict(test[features].to_numpy(dtype='float32')))
        np.testing.assert_array_equal(a,b)
        cards.append({'target':target,'selected':best,'candidates':candidate_scores,'roundtrip_rows':100})
    pd.DataFrame(results).to_csv(OUT/'metrics.csv',index=False,encoding='utf-8-sig')
    (OUT/'summary.json').write_text(json.dumps({'cards':cards,'results':results},ensure_ascii=False,indent=2)+'\n')
    print(json.dumps({'complete':True,'selected':[c['selected'] for c in cards]}),flush=True)


if __name__=='__main__':run()
