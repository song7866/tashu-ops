"""Conditional new-shortage classifier; development experiment, not calibrated risk.

Population: stock_now > 3. Label: observed stock at t+h <= 3. This is an
endpoint event and does not describe any shortage within the whole interval.
Candidate and decision threshold are selected only on validation F1.
"""
from pathlib import Path
import json
import time
import joblib
import numpy as np
import pandas as pd
import lightgbm as lgb
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.metrics import (average_precision_score, roc_auc_score,
                             precision_recall_curve, precision_recall_fscore_support,
                             confusion_matrix)
from threadpoolctl import threadpool_limits
from train_models import assign_stock_partition, model_features

ROOT = Path(__file__).resolve().parent
OUT = ROOT / 'runs/improvement_v2/shortage'


def classification_metrics(y, score, threshold):
    y = np.asarray(y, dtype=int)
    score = np.asarray(score, dtype=float)
    predicted = (score >= threshold).astype(int)
    precision, recall, f1, _ = precision_recall_fscore_support(
        y, predicted, average='binary', zero_division=0)
    tn, fp, fn, tp = confusion_matrix(y, predicted, labels=[0, 1]).ravel()
    return {'rows':len(y), 'positive_cases':int(y.sum()),
            'prevalence':float(y.mean()), 'alerts':int(predicted.sum()),
            'true_positives':int(tp), 'false_positives':int(fp),
            'false_negatives':int(fn), 'true_negatives':int(tn),
            'precision':float(precision), 'recall':float(recall), 'f1':float(f1),
            'average_precision':float(average_precision_score(y, score)) if y.sum() else None,
            'roc_auc':float(roc_auc_score(y, score)) if len(np.unique(y)) == 2 else None,
            'threshold':float(threshold)}


def choose_threshold(y, score):
    if not np.any(y):
        return 1.000001
    precision, recall, thresholds = precision_recall_curve(y, score)
    f1 = np.divide(2*precision[:-1]*recall[:-1],precision[:-1]+recall[:-1],
                   out=np.zeros(len(thresholds)),where=(precision[:-1]+recall[:-1])>0)
    best = np.flatnonzero(np.isclose(f1, f1.max(), atol=1e-12, rtol=0))
    # Equal F1: favor precision, then the higher decision threshold.
    selected = max(best, key=lambda i:(precision[i],thresholds[i]))
    return float(thresholds[selected])


def run():
    OUT.mkdir(parents=True,exist_ok=True)
    frame = assign_stock_partition(pd.read_parquet(ROOT/'data/stock_features.parquet'))
    all_metrics=[];cards=[]
    for horizon in [30,60]:
        target=f'y_stock{horizon}'
        df=frame[(frame.stock_now>3)&frame[target].notna()].copy()
        features,_=model_features(df,'stock')
        sets={p:df[df.partition==p] for p in ['train','valid','test']}
        labels={p:(sub[target].to_numpy()<=3).astype(int) for p,sub in sets.items()}
        if any(len(np.unique(labels[p]))<2 for p in ['train','valid']):
            raise ValueError('Both classes required in training and validation')
        x={p:sub[features].to_numpy(dtype='float32') for p,sub in sets.items()}
        target_out=OUT/f'new_shortage_{horizon}m';target_out.mkdir(exist_ok=True)
        candidates={};validation=[]
        for kind in ['hgb','lightgbm']:
            for balanced in [False,True]:
                name=kind+('_balanced' if balanced else '_unweighted')
                if kind=='hgb':
                    model=HistGradientBoostingClassifier(max_iter=150,max_leaf_nodes=15,
                        min_samples_leaf=80,l2_regularization=5,learning_rate=.05,
                        early_stopping=False,random_state=2026)
                else:
                    model=lgb.LGBMClassifier(n_estimators=200,num_leaves=15,
                        min_child_samples=80,reg_lambda=5,learning_rate=.05,
                        n_jobs=2,random_state=2026,verbosity=-1,
                        deterministic=True,force_col_wise=True)
                y=labels['train']
                counts=np.bincount(y,minlength=2)
                weights=len(y)/(2*counts[y]) if balanced else None
                started=time.perf_counter()
                with threadpool_limits(limits=2):
                    model.fit(x['train'],y,sample_weight=weights)
                    score=model.predict_proba(x['valid'])[:,1]
                threshold=choose_threshold(labels['valid'],score)
                metric={'horizon':horizon,'candidate':name,'partition':'valid',
                        'fit_seconds':time.perf_counter()-started,
                        **classification_metrics(labels['valid'],score,threshold)}
                validation.append(metric)
                candidates[name]=(model,threshold)
                all_metrics.append(metric)
                print(json.dumps(metric),flush=True)
        chosen=max(validation,key=lambda v:(v['f1'],v['precision']))
        model,threshold=candidates[chosen['candidate']]
        artifact={'model':model,'feature_columns':features,'threshold':threshold,
                  'horizon_minutes':horizon,'eligible_if':'stock_now > 3',
                  'label':f'observed stock at +{horizon}m <= 3',
                  'score_meaning':'uncalibrated classifier score; not calibrated probability',
                  'selection':'candidate and threshold by validation F1 only',
                  'candidate':chosen['candidate']}
        joblib.dump(artifact,target_out/'selected.joblib',compress=3)
        for part in ['valid','test']:
            with threadpool_limits(limits=2):score=model.predict_proba(x[part])[:,1]
            if part=='test':
                all_metrics.append({'horizon':horizon,'candidate':chosen['candidate'],
                                    'partition':part,'selected':True,
                                    **classification_metrics(labels[part],score,threshold)})
            out=sets[part][['station_id','base_time','stock_now',target]].copy()
            out['new_shortage_label']=labels[part]
            out['risk_score']=score;out['alert']=(score>=threshold).astype(int)
            out.to_parquet(target_out/f'predictions_{part}.parquet',index=False)
            for baseline,baseline_score in [('current_4_rule',(sets[part].stock_now.to_numpy()<=4).astype(float)),
                                            ('no_alert',np.zeros(len(score)))]:
                all_metrics.append({'horizon':horizon,'candidate':baseline,'partition':part,
                                    **classification_metrics(labels[part],baseline_score,.5)})
        restored=joblib.load(target_out/'selected.joblib')
        with threadpool_limits(limits=2):
            np.testing.assert_array_equal(model.predict_proba(x['test'][:100]),
                                          restored['model'].predict_proba(x['test'][:100]))
        cards.append({'horizon_minutes':horizon,'selected':chosen,'feature_columns':features,
                      'partitions':{p:{'rows':len(v),'positive_cases':int(labels[p].sum()),
                                       'start':str(v.base_time.min()),'end':str(v.base_time.max())}
                                    for p,v in sets.items()},'roundtrip_rows':100})
    pd.DataFrame(all_metrics).to_csv(OUT/'metrics.csv',index=False,encoding='utf-8-sig')
    report={'status':'development_experiment_completed','cards':cards,'metrics':all_metrics,
            'limitations':['Previously inspected holdout reused: not independent confirmation.',
                           'Only approximately three days of stock observations.',
                           'Validation has few positives and mostly overnight/morning coverage.',
                           'Balanced classifier scores are not calibrated probabilities.',
                           'Endpoint shortage conditional on current >3, not any-within-horizon event.',
                           'New alert model is separate from stock regression and is not deployed.']}
    (OUT/'summary.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps({'completed':True,'chosen':[c['selected']['candidate'] for c in cards]}),flush=True)


if __name__=='__main__':run()
