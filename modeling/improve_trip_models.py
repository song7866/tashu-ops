"""Validation-selected trip model revision with native station categories.

Does not modify first_run. November 2025 test has been reported before, so its
results are a repeated holdout check, not a fresh unseen final test.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import time

import joblib
import lightgbm as lgb
import numpy as np
import pandas as pd
from threadpoolctl import threadpool_limits

from train_models import metrics, model_features, predict_artifact


TARGETS = ('y_rentals30', 'y_rentals60', 'y_returns30', 'y_returns60')
CONFIGS = {
    'category_400_leaf31': dict(n_estimators=400, num_leaves=31, min_child_samples=80, reg_lambda=1.0),
    'category_600_leaf31': dict(n_estimators=600, num_leaves=31, min_child_samples=80, reg_lambda=1.0),
    'category_400_leaf63': dict(n_estimators=400, num_leaves=63, min_child_samples=100, reg_lambda=5.0),
}


def log(event, **kwargs):
    print(json.dumps({'event':event, **kwargs}, ensure_ascii=False, allow_nan=False), flush=True)


def categorical_input(frame, features, categories):
    out = frame[features].astype('float32').copy()
    values = frame.station_id.astype(str)
    values = values.where(values.isin(categories), np.nan)
    out['station_id'] = pd.Categorical(values, categories=categories)
    return out


def predict_bundle(bundle, frame):
    if bundle['kind'] != 'lgbm_categorical':
        return predict_artifact(bundle, frame)
    x = categorical_input(frame, bundle['feature_columns'], bundle['station_categories'])
    return np.maximum(bundle['model'].predict(x), 0.0)


def run_target(frame, target, root, output, threads):
    df = frame[np.isfinite(frame[target])].copy()
    split = {part:df[df.partition==part].copy() for part in ('train','valid','test','shift')}
    train, valid = split['train'], split['valid']
    if any(split[p].empty for p in ('train','valid','test')):
        raise ValueError('Empty partition for ' + target)
    horizon = 30 if target.endswith('30') else 60
    assert train.base_time.max()+pd.Timedelta(minutes=horizon) <= valid.base_time.min()
    assert valid.base_time.max()+pd.Timedelta(minutes=horizon) <= split['test'].base_time.min()
    features,dropped = model_features(df,'trip')
    categories = sorted(train.station_id.astype(str).unique())
    xtrain = categorical_input(train,features,categories)
    xvalid = categorical_input(valid,features,categories)
    path = output/target
    path.mkdir(parents=True,exist_ok=True)
    old = joblib.load(root/'runs/first_run'/target/'selected.joblib')
    artifacts = {'first_run_selected':old}
    validation, timings = [], {'first_run_selected':0.0}
    with threadpool_limits(limits=threads):
        old_prediction = predict_bundle(old,valid)
    validation.append({'target':target,'candidate':'first_run_selected',
                       **metrics(valid[target],old_prediction,valid.station_id,'trip')})
    log('target_start',target=target,train_rows=len(train),valid_rows=len(valid),
        categories=len(categories),features=len(features),old_validation_rmse=validation[0]['rmse'])
    for name,config in CONFIGS.items():
        start=time.perf_counter()
        model=lgb.LGBMRegressor(objective='poisson',learning_rate=.05,
                               random_state=2026,deterministic=True,force_col_wise=True,
                               n_jobs=threads,verbosity=-1,**config)
        with threadpool_limits(limits=threads):
            model.fit(xtrain,train[target],categorical_feature=['station_id'])
            prediction=np.maximum(model.predict(xvalid),0)
        timings[name]=time.perf_counter()-start
        bundle={'kind':'lgbm_categorical','candidate':name,'target':target,
                'model':model,'feature_columns':features,'station_categories':categories,
                'unknown_station':'missing native category','horizon_minutes':horizon,
                'config':config,'fit_partition':'train only'}
        artifacts[name]=bundle
        joblib.dump(bundle,path/(name+'.joblib'),compress=3)
        result={'target':target,'candidate':name,
                **metrics(valid[target],prediction,valid.station_id,'trip')}
        validation.append(result)
        log('candidate',target=target,candidate=name,validation_rmse=result['rmse'],fit_seconds=timings[name])
    # Fix selection before evaluating either of the later periods.
    chosen=min(validation,key=lambda row:row['rmse'])['candidate']
    selected=artifacts[chosen]
    card={'target':target,'selected_candidate':chosen,'selection':'validation RMSE only',
          'category_fit_scope':'training station IDs only; unknown IDs become missing category',
          'train_rows':len(train),'valid_rows':len(valid),'test_rows':len(split['test']),
          'feature_columns':features,'dropped_constants':dropped,
          'configs':CONFIGS,'seed':2026,'threads':threads,
          'test_status':'repeated November 2025 holdout already seen in first_run',
          'deployment_status':'offline completed-trip features; live input availability unverified'}
    joblib.dump(selected,path/'selected.joblib',compress=3)
    restored=joblib.load(path/'selected.joblib')
    evaluations=[]
    for part in ('valid','test','shift'):
        subset=split[part]
        if subset.empty:continue
        saved=subset[['station_id','base_time',target]].reset_index(drop=True)
        for name in dict.fromkeys(('first_run_selected',chosen)):
            with threadpool_limits(limits=threads):
                pred=predict_bundle(artifacts[name],subset)
            row={'target':target,'candidate':name,'partition':part,
                 'fit_seconds':timings[name],**metrics(subset[target],pred,subset.station_id,'trip')}
            evaluations.append(row)
            saved['pred_'+name]=pred
        with threadpool_limits(limits=threads):
            pred=predict_bundle(selected,subset)
        saved['pred_selected']=pred
        if part=='test':
            with threadpool_limits(limits=threads):
                reloaded=predict_bundle(restored,subset.iloc[:1024])
            np.testing.assert_allclose(reloaded,pred[:len(reloaded)],rtol=1e-12,atol=1e-12)
            card['roundtrip_rows']=len(reloaded)
        saved.to_parquet(path/f'predictions_{part}.parquet',index=False)
    (path/'validation_candidates.json').write_text(json.dumps(validation,indent=2,ensure_ascii=False)+'\n')
    (path/'model_card.json').write_text(json.dumps(card,indent=2,ensure_ascii=False)+'\n')
    (path/'metrics.json').write_text(json.dumps(evaluations,indent=2,ensure_ascii=False)+'\n')
    log('target_complete',target=target,selected=chosen)
    return card,validation,evaluations


def main():
    root=Path(__file__).resolve().parent
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,default=root/'runs/improvement_v2/trip')
    parser.add_argument('--threads',type=int,default=4)
    args=parser.parse_args()
    df=pd.read_parquet(root/'data/trip_features.parquet')
    df.base_time=pd.to_datetime(df.base_time)
    cards=[];validation=[];evaluations=[]
    for target in TARGETS:
        card,val,ev=run_target(df,target,root,args.output,args.threads)
        cards.append(card);validation.extend(val);evaluations.extend(ev)
        (args.output/'summary.json').write_text(json.dumps({'cards':cards,'validation':validation,'metrics':evaluations},ensure_ascii=False,indent=2)+'\n')
        pd.DataFrame(evaluations).to_csv(args.output/'metrics.csv',index=False,encoding='utf-8-sig')
    log('complete',output=str(args.output))


if __name__=='__main__':main()
