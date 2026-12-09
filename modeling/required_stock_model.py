"""Retrospective, live-input-compatible inventory requirement quantile experiment.

Targets reconstruct conservative initial stock from completed observed trips.
They are not latent demand or measured unmet requests. All training priors only
use windows that have ended before that row; validation/test priors are frozen
at the training cutoff. This module never changes the service's active policy.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import time
import warnings
import importlib.metadata
from datetime import datetime, timedelta, timezone
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.metrics import mean_pinball_loss
from threadpoolctl import threadpool_limits

from modeling.build_demand_profiles import read_source, timestamp
from modeling.common import calendar_table, enrich_context

ROOT = Path(__file__).resolve().parents[1]
KST = timezone(timedelta(hours=9))
SEED = 20261118
BIN = 1800
QUANTILES = (0.8, 0.9)
TRAIN_END = "2025-11-01"
VALID_START, VALID_END = "2025-11-01", "2025-12-01"
TEST_START, TEST_END = "2026-03-01", "2026-04-01"
PRIOR_NAMES = ["profile_q80", "profile_q90", "profile_mean", "profile_active_fraction",
               "profile_count", "profile_pooled", "station_mean", "station_active_fraction"]
WEATHER_MAP = {"temperature": "temperature", "rainMm": "rain_mm", "windMs": "wind_ms", "humidity": "humidity"}
CALENDAR_NAMES = ["is_weekend", "is_public_holiday", "is_substitute_holiday",
                  "is_temporary_holiday", "is_election_day", "is_labor_day", "is_day_off",
                  "is_day_before_day_off", "is_day_after_day_off", "day_off_block_length", "day_off_block_day"]
TIME_NAMES = ["ctx_hour_sin", "ctx_hour_cos", "ctx_weekday_sin", "ctx_weekday_cos",
              "ctx_month", "ctx_weekday", "ctx_slot"]
CONTEXT_NAMES = [name for key in WEATHER_MAP.values() for name in ("ctx_"+key, "ctx_"+key+"_missing")] + ["ctx_weather_age_hours"] + ["ctx_"+name for name in CALENDAR_NAMES] + TIME_NAMES
FEATURES = PRIOR_NAMES + CONTEXT_NAMES


def log(message):
    print(message, flush=True)


def requirement_labels(source, horizon):
    """Within each half-hour, assume all rentals precede that bin's returns."""
    n = len(source["times"])
    net = np.zeros((len(source["stations"]), n), dtype=np.int32)
    peak = np.zeros_like(net)
    for step in range(horizon // 30):
        rentals = source["rent"][:, step:step+n]
        returns = source["ret"][:, step:step+n]
        peak = np.maximum(peak, net + rentals)
        net += rentals.astype(np.int32) - returns
    if peak.max(initial=0) > np.iinfo(np.int16).max:
        raise ValueError("Requirement labels exceed int16")
    return peak.astype(np.int16)


def eligible_positions(source, horizon, start, end):
    times = source["times"]
    return np.flatnonzero((times >= timestamp(start)) &
                         (times + horizon*60 <= timestamp(end)) &
                         source["valid"][horizon//30-1])


def sample_pairs(source, positions, limit, seed):
    first = source["stations"].first_seen_seconds.to_numpy(np.int64)
    order = np.argsort(first, kind="stable")
    known = np.searchsorted(first[order], source["times"][positions], side="left")
    positions, known = positions[known > 0], known[known > 0]
    cumulative = np.cumsum(known, dtype=np.int64)
    if not len(cumulative):
        raise ValueError("No covered station/time pairs in partition")
    chosen = np.sort(np.random.default_rng(seed).choice(int(cumulative[-1]), min(limit, int(cumulative[-1])), replace=False))
    which = np.searchsorted(cumulative, chosen, side="right")
    offsets = chosen - np.where(which > 0, cumulative[np.maximum(which-1, 0)], 0)
    return order[offsets].astype(np.int32), positions[which].astype(np.int32)


def panel_pairs(source, positions, limit, seed):
    """Sample origins before labels are inspected, then include all known stations."""
    selected = np.sort(np.random.default_rng(seed).choice(positions, min(limit, len(positions)), replace=False))
    first = source["stations"].first_seen_seconds.to_numpy(np.int64)
    sid, pos = [], []
    for origin in selected:
        known = np.flatnonzero(first < source["times"][origin])
        sid.append(known)
        pos.append(np.full(len(known), origin, dtype=np.int32))
    return np.concatenate(sid).astype(np.int32), np.concatenate(pos)


def _summary(samples):
    count = np.sum(np.isfinite(samples), axis=1)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        q80, q90 = np.nanquantile(samples, QUANTILES, axis=1, method="higher")
        mean = np.nanmean(samples, axis=1)
    active = np.divide(np.sum(samples > 0, axis=1), count,
                       out=np.full(len(count), np.nan), where=count > 0)
    return q80, q90, mean, active, count.astype(float)


def prior_features(source, labels, horizon, sid, pos, cutoff=None):
    """Causal 365-day profile plus station-wide past activity; bounded RAM chunks."""
    n = len(pos)
    out = np.full((n, len(PRIOR_NAMES)), np.nan, dtype=np.float32)
    first = source["stations"].first_seen_seconds.to_numpy(np.int64)
    valid = source["valid"][horizon//30-1]
    times = source["times"]
    # Pooled levels are fallback only, matching the current policy's minimum 12.
    for lo in range(0, n, 4096):
        hi = min(n, lo+4096)
        s, p = sid[lo:hi], pos[lo:hi]
        end = p if cutoff is None else np.minimum(p, cutoff)
        lag_week = np.maximum(0, (p-end)//336)
        hist = p[:, None] - 336*(1 + lag_week[:, None] + np.arange(52)[None, :])
        safe = np.clip(hist, 0, labels.shape[1]-1)
        allowed = (hist >= 0) & (hist + horizon//30 <= end[:, None]) & valid[safe] & (first[s, None] < times[safe])
        samples = labels[s[:, None], safe].astype(np.float32)
        samples[~allowed] = np.nan
        q80,q90,mean,active,count = _summary(samples)
        pooled = count < 12
        if pooled.any():
            idx = np.flatnonzero(pooled)
            s2,p2,end2 = s[idx],p[idx],end[idx]
            lag_day = np.maximum(0, (p2-end2)//48)
            hist2 = p2[:,None]-48*(1+lag_day[:,None]+np.arange(365)[None,:])
            safe2 = np.clip(hist2, 0, labels.shape[1]-1)
            daytype = source["slots"][safe2]//48 < 5
            querytype = (source["slots"][p2]//48 < 5)[:,None]
            ok2 = (hist2>=0) & (hist2+horizon//30<=end2[:,None]) & valid[safe2] & (first[s2,None]<times[safe2]) & (daytype==querytype)
            pooled_samples = labels[s2[:,None],safe2].astype(np.float32)
            pooled_samples[~ok2]=np.nan
            new = _summary(pooled_samples)
            for target,values in zip((q80,q90,mean,active,count),new):
                target[idx]=values
        out[lo:hi,:6] = np.column_stack((q80,q90,mean,active,count,pooled.astype(float)))
        bad=count<12
        out[lo:hi,:4][bad]=np.nan
    # Station-wide priors use only windows completed before the query/cutoff.
    for s in np.unique(sid):
        rows=np.flatnonzero(sid==s)
        known=valid & (times>first[s])
        count=np.r_[0,np.cumsum(known,dtype=np.int32)]
        total=np.r_[0,np.cumsum(labels[s]*known,dtype=np.float64)]
        active=np.r_[0,np.cumsum((labels[s]>0)&known,dtype=np.int32)]
        end=np.maximum(0,pos[rows]-horizon//30+1)
        if cutoff is not None:end=np.minimum(end,max(0,cutoff-horizon//30+1))
        out[rows,6]=np.divide(total[end],count[end],out=np.full(len(rows),np.nan),where=count[end]>0)
        out[rows,7]=np.divide(active[end],count[end],out=np.full(len(rows),np.nan),where=count[end]>0)
    return out


def feature_frame(source, labels, horizon, sid, pos, root, cutoff=None):
    frame=pd.DataFrame({"base_time":pd.to_datetime(source["times"][pos],unit="s")})
    frame=enrich_context(frame,root)
    prior=prior_features(source,labels,horizon,sid,pos,cutoff)
    for i,name in enumerate(PRIOR_NAMES):frame[name]=prior[:,i]
    return frame[FEATURES].astype(np.float32),prior


def recommend(raw80,raw90):
    first=np.maximum(0,np.asarray(raw80,dtype=float))
    second=np.maximum(first,np.asarray(raw90,dtype=float))
    return np.ceil(first-1e-8).astype(np.int32),np.ceil(second-1e-8).astype(np.int32)


def metrics(y, raw, q, prior_mean):
    raw=np.maximum(0,np.asarray(raw,dtype=float))
    target=np.ceil(raw-1e-8)
    result={"rows":len(y),"pinball":float(mean_pinball_loss(y,raw,alpha=q)),
            "mean_target_stock":float(np.mean(target)),
            "requirement_coverage":float(np.mean(y<=target)),
            "mean_shortfall":float(np.mean(np.maximum(y-target,0))),
            "mean_surplus":float(np.mean(np.maximum(target-y,0)))}
    for name,mask in [("positive",y>0),("busy",prior_mean>=1.0)]:
        result[name+"_rows"]=int(mask.sum())
        result[name+"_pinball"]=float(mean_pinball_loss(y[mask],raw[mask],alpha=q)) if mask.any() else None
        result[name+"_shortfall"]=float(np.maximum(y[mask]-target[mask],0).mean()) if mask.any() else None
    return result


def _models(family,q,threads):
    if family=="hgb":
        return HistGradientBoostingRegressor(loss="quantile",quantile=q,max_iter=140,
            max_leaf_nodes=23,max_depth=7,min_samples_leaf=100,l2_regularization=3.0,
            learning_rate=.06,early_stopping=False,random_state=SEED)
    from lightgbm import LGBMRegressor
    return LGBMRegressor(objective="quantile",alpha=q,n_estimators=240,num_leaves=31,
        max_depth=-1,min_child_samples=100,learning_rate=.045,reg_lambda=3.0,
        verbosity=-1,n_jobs=threads,random_state=SEED,deterministic=True,force_col_wise=True)


def frozen_priors(source,labels,horizon,cutoff):
    """Build station/weekday tables at one cutoff for read-only live inference."""
    nstations=len(source["stations"])
    # First query date per weekday at or after cutoff; the cutoff masks newer rows.
    base=np.arange(cutoff,cutoff+336)
    base=base[base<labels.shape[1]]
    byslot={int(source["slots"][p]):int(p) for p in base}
    positions=np.array([byslot[s] for s in range(336)],dtype=np.int32)
    sid=np.repeat(np.arange(nstations,dtype=np.int32),336)
    pos=np.tile(positions,nstations)
    values=prior_features(source,labels,horizon,sid,pos,cutoff).reshape(nstations,336,len(PRIOR_NAMES))
    return {"station_ids":source["stations"].station_id.astype(str).tolist(),"values":values}


def runtime_features(bundle,stations,when,weather,root=ROOT):
    """Use the same fixed priors and only available current weather/calendar."""
    if not isinstance(when,datetime) or when.tzinfo is None:
        raise ValueError("A timezone-aware prediction time is required")
    at=when.astimezone(KST)
    ids={s:i for i,s in enumerate(bundle["priors"]["station_ids"])}
    slot=at.weekday()*48+at.hour*2+at.minute//30
    rows=[]
    calendar=calendar_table(str(Path(root).resolve()))
    matches=calendar.loc[calendar.date==pd.Timestamp(at.date())]
    cal=matches.iloc[0] if len(matches) else {}
    observed=None
    try:observed=datetime.fromisoformat(weather.get("observedAt") or "")
    except (TypeError,ValueError):pass
    age=(when-observed).total_seconds()/3600 if observed is not None and observed.tzinfo else None
    usable=weather.get("status")=="live" and age is not None and 1<=age<=3
    available=weather.get("availableAt") or weather.get("receivedAt")
    if available:
        try:
            received=datetime.fromisoformat(available)
            usable=usable and received.tzinfo is not None and received<=when
        except (TypeError,ValueError):usable=False
    for station in stations:
        sid=ids.get(str(station["id"]))
        values=bundle["priors"]["values"][sid,slot] if sid is not None else np.full(len(PRIOR_NAMES),np.nan)
        row=dict(zip(PRIOR_NAMES,values))
        for source,dest in WEATHER_MAP.items():
            value=weather.get(source) if usable else None
            ok=isinstance(value,(int,float,np.number)) and not isinstance(value,bool) and math.isfinite(value)
            row["ctx_"+dest]=float(value) if ok else np.nan
            row["ctx_"+dest+"_missing"]=0.0 if ok else 1.0
        row["ctx_weather_age_hours"]=age if usable else np.nan
        for name in CALENDAR_NAMES:row["ctx_"+name]=float(cal.get(name,np.nan))
        hour=at.hour+at.minute/60
        row.update(ctx_hour_sin=math.sin(2*math.pi*hour/24),ctx_hour_cos=math.cos(2*math.pi*hour/24),
            ctx_weekday_sin=math.sin(2*math.pi*at.weekday()/7),ctx_weekday_cos=math.cos(2*math.pi*at.weekday()/7),
            ctx_month=at.month,ctx_weekday=at.weekday(),ctx_slot=at.hour*2+at.minute//30)
        rows.append(row)
    return pd.DataFrame(rows,columns=bundle["feature_columns"]).astype(np.float32)


def predict_required_stock(bundle,stations,when,weather,root=ROOT):
    frame=runtime_features(bundle,stations,when,weather,root)
    with threadpool_limits(limits=2):
        q80,q90=recommend(bundle["models"]["0.8"].predict(frame),bundle["models"]["0.9"].predict(frame))
    prior=bundle["priors"]
    known={station_id for i,station_id in enumerate(prior["station_ids"])
           if np.isfinite(prior["values"][i,:,6]).any()}
    return [{"id":str(s["id"]),"horizonMinutes":bundle["horizon_minutes"],
             "status":"ready" if str(s["id"]) in known else "unavailable",
             "targetStock":int(a) if str(s["id"]) in known else None,
             "retainStock":int(b) if str(s["id"]) in known else None}
            for s,a,b in zip(stations,q80,q90)]


def required_window(when,requested_horizon):
    """Select the same containing window as the existing half-hour policy."""
    if requested_horizon not in (30,60) or when.tzinfo is None:
        raise ValueError("30/60 minutes and an aware time are required")
    at=when.astimezone(KST)
    start=at.replace(minute=at.minute//30*30,second=0,microsecond=0)
    return start,requested_horizon+(0 if start==at else 30)


def finish_report(root=ROOT):
    """Recompute operating metrics from saved predictions, never refit on test."""
    root=Path(root).resolve();out=root/"modeling/runs/required_stock_v1"
    panel=pd.read_parquet(out/"heldout_predictions.parquet")
    # Append scenario slicing context; these values existed at each prediction time.
    context=enrich_context(panel[["base_time"]].drop_duplicates().reset_index(drop=True),root)
    cols=["base_time","ctx_rain_mm","ctx_is_weekend","ctx_is_public_holiday"]
    for name in cols[1:]:
        if name in panel:panel=panel.drop(columns=name)
    panel=panel.merge(context[cols],on="base_time",how="left",validate="many_to_one")
    panel.to_parquet(out/"heldout_predictions.parquet",index=False)
    summary=json.loads((out/"summary.json").read_text())
    summary["versions"]={name:importlib.metadata.version(name) for name in ["numpy","pandas","scikit-learn","lightgbm","joblib"]}
    summary["operating_rule"]="q80=max(0,raw80);q90=max(q80,raw90);integer targets=ceil(value-1e-8)"
    decision=[]
    for card in summary["cards"]:
        h=card["horizon_minutes"];data=panel.loc[panel.horizon_minutes==h]
        data=data.loc[data.baseline_status!="unavailable"]
        y=data.y_required.to_numpy()
        raw80=np.maximum(0,data.model_raw_q80.to_numpy())
        raw90=np.maximum(raw80,data.model_raw_q90.to_numpy())
        card["raw_quantile_crossing_fraction"]=float(np.mean(data.model_raw_q90<data.model_raw_q80))
        for name,p80,p90 in [("selected_model",raw80,raw90),("historical_profile",data.baseline_q80.to_numpy(),data.baseline_q90.to_numpy())]:
            for q,pred in zip(QUANTILES,[p80,p90]):
                decision.append({"horizon_minutes":h,"candidate":name,"quantile":q,"split":"test",
                                 **metrics(y,pred,q,data.prior_mean.to_numpy())})
        valrows=[r for r in summary["metrics"] if r["horizon_minutes"]==h and r["split"]=="validation"]
        valbase=sum(r["pinball"] for r in valrows if r["candidate"]=="historical_profile")
        card["baseline_validation_pinball_sum"]=valbase
        card["model_validation_better_than_profile"]=card["validation_scores"][card["selected_family"]]<valbase
        selected=[r for r in decision if r["horizon_minutes"]==h and r["candidate"]=="selected_model"]
        base=[r for r in decision if r["horizon_minutes"]==h and r["candidate"]=="historical_profile"]
        card["test_pinball_improvement_percent"]={str(q):100*(b["pinball"]-s["pinball"])/b["pinball"] if b["pinball"] else None
                                                 for q,s,b in zip(QUANTILES,selected,base)}
    pd.DataFrame(decision).to_csv(out/"decision_metrics.csv",index=False)
    summary["decision_metrics"]=decision
    summary["deployment_recommendation"]="Do not switch the live policy automatically. Review equal-resource simulation, source shift, cold starts, and retrospective limitations first."
    (out/"summary.json").write_text(json.dumps(summary,ensure_ascii=False,indent=2)+"\n")
    metadata=json.loads((out/"metadata.json").read_text());metadata["versions"]=summary["versions"]
    metadata["source_sha256"]=hashlib.file_digest((root/"dataset/trip_ground_truth/trip_ground_truth.sqlite").open("rb"),"sha256").hexdigest()
    (out/"metadata.json").write_text(json.dumps(metadata,ensure_ascii=False,indent=2)+"\n")
    return summary


def run_ablations(root=ROOT,threads=3):
    """One predeclared 30m comparison: remove weather or holiday-calendar inputs."""
    root=Path(root).resolve();out=root/"modeling/runs/required_stock_v1"
    summary=json.loads((out/"summary.json").read_text());card=next(c for c in summary["cards"] if c["horizon_minutes"]==30)
    source=read_source(root,"2024-08-01",TEST_END);horizon=30
    labels=requirement_labels(source,horizon);cutoff=int(np.searchsorted(source["times"],timestamp(TRAIN_END)))
    ts,tp=sample_pairs(source,eligible_positions(source,horizon,"2024-08-01",TRAIN_END),card["train_rows"],SEED+horizon)
    vs,vp=sample_pairs(source,eligible_positions(source,horizon,VALID_START,VALID_END),card["validation_rows"],SEED+horizon+1)
    es,ep=panel_pairs(source,eligible_positions(source,horizon,TEST_START,TEST_END),card["test_origins"],SEED+99)
    xt,pt=feature_frame(source,labels,horizon,ts,tp,root)
    xv,pv=feature_frame(source,labels,horizon,vs,vp,root,cutoff)
    xe,pe=feature_frame(source,labels,horizon,es,ep,root,cutoff)
    yt,yv,ye=(labels[s,p].astype(np.float32) for s,p in [(ts,tp),(vs,vp),(es,ep)])
    excluded={"without_weather":[n for n in CONTEXT_NAMES if any(k in n for k in ["temperature","rain_mm","wind_ms","humidity","weather_age"])],
              "without_holiday_calendar":["ctx_"+name for name in CALENDAR_NAMES]}
    rows=[]
    full=joblib.load(out/"h30/selected.joblib")
    for split,x,y,prior in [("validation",xv,yv,pv),("test",xe,ye,pe)]:
        mask=prior[:,4]>=12
        with threadpool_limits(limits=threads):
            first=np.maximum(0,full["models"]["0.8"].predict(x))
            second=np.maximum(first,full["models"]["0.9"].predict(x))
        for q,pred in zip(QUANTILES,[first,second]):
            rows.append({"ablation":"full_context","horizon_minutes":30,"quantile":q,"split":split,
                         **metrics(y[mask],pred[mask],q,prior[mask,6])})
    for name,drop in excluded.items():
        features=[f for f in FEATURES if f not in drop]
        fitted={};predictions={}
        for q in QUANTILES:
            log(f"Ablation {name} {card['selected_family']} q{q:g}")
            model=_models(card["selected_family"],q,threads)
            with threadpool_limits(limits=threads):
                model.fit(xt[features],yt)
                predictions[q]=(np.maximum(0,model.predict(xv[features])),np.maximum(0,model.predict(xe[features])))
            fitted[str(q)]=model
        for idx,(split,y,prior) in enumerate([("validation",yv,pv),("test",ye,pe)]):
            mask=prior[:,4]>=12
            first=predictions[.8][idx];second=np.maximum(first,predictions[.9][idx])
            for q,pred in zip(QUANTILES,[first,second]):
                rows.append({"ablation":name,"horizon_minutes":30,"quantile":q,"split":split,
                             **metrics(y[mask],pred[mask],q,prior[mask,6])})
        joblib.dump({"family":card["selected_family"],"feature_columns":features,"models":fitted},out/f"ablation_{name}.joblib",compress=3)
    result={"purpose":"Retrospective input ablation diagnostic; no selection or tuning based on test outcomes.",
            "horizon_minutes":30,"same_training_sampling_seed":SEED+30,"same_test_origins":True,
            "notes":"Removing calendar retains weekday/time/month. Removing weather removes its values, missing flags and age.","metrics":rows}
    (out/"ablation.json").write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n")
    pd.DataFrame(rows).to_csv(out/"ablation.csv",index=False)
    log("Ablations complete.")
    return result


def run(root=ROOT,train_rows=300_000,valid_rows=100_000,test_origins=96,horizons=(30,60,90),threads=3):
    root=Path(root).resolve();out=root/"modeling/runs/required_stock_v1";out.mkdir(parents=True,exist_ok=True)
    started=time.monotonic()
    log("Loading audited completed-trip counts; missing coverage stays excluded.")
    source=read_source(root,"2024-08-01",TEST_END)
    cutoff=int(np.searchsorted(source["times"],timestamp(TRAIN_END)))
    month=pd.DataFrame({"month":pd.to_datetime(source["times"],unit="s").strftime("%Y-%m"),"valid":source["valid"][0].astype(int)}).groupby("month").agg(total=("valid","size"),joint_covered=("valid","sum")).reset_index().to_dict("records")
    metadata={"version":"required-stock-context-v1","seed":SEED,"threads":threads,
        "train_end_exclusive":TRAIN_END,"validation_start":VALID_START,"validation_end_exclusive":VALID_END,
        "test_start":TEST_START,"test_end_exclusive":TEST_END,"test_status":"retrospective; November/March periods were inspected in prior project experiments",
        "split_adjustment":"Requested Dec/Jan/Feb partitions have zero jointly covered rental and return origins. Train through Oct2025, validate Nov2025, test only covered March2026 origins.",
        "coverage_by_month":month,"feature_columns":FEATURES,"horizons_minutes":list(horizons),
        "target":"Conservative peak initial stock for completed observed trips; all rentals precede returns within each 30-minute bin.",
        "priors":"Training-row priors use only completed earlier windows. Validation/test/runtime priors frozen before training cutoff; 365-day weekday/time profiles, same-day-type fallback below12 samples.",
        "limitations":["No latent unmet demand in completed-trip labels.","Unknown station status/closure and capacity.","Historical ASOS station133 weather differs from live grid observations.","No recent rental/return lag features; no unavailable real-time inputs.","Non-boundary runtime requires containing60/90-minute windows; not exact rolling30/60.","No automatic deployment or production performance guarantee."]}
    (out/"metadata.json").write_text(json.dumps(metadata,ensure_ascii=False,indent=2)+"\n")
    rows=[];panels=[];cards=[]
    for horizon in horizons:
        log(f"Building {horizon}m causal labels/features.")
        labels=requirement_labels(source,horizon)
        ts,tp=sample_pairs(source,eligible_positions(source,horizon,"2024-08-01",TRAIN_END),train_rows,SEED+horizon)
        vs,vp=sample_pairs(source,eligible_positions(source,horizon,VALID_START,VALID_END),valid_rows,SEED+horizon+1)
        es,ep=panel_pairs(source,eligible_positions(source,horizon,TEST_START,TEST_END),test_origins,SEED+99)
        xtrain,ptrain=feature_frame(source,labels,horizon,ts,tp,root)
        xvalid,pvalid=feature_frame(source,labels,horizon,vs,vp,root,cutoff)
        xtest,ptest=feature_frame(source,labels,horizon,es,ep,root,cutoff)
        ytrain,yvalid,ytest=(labels[s,p].astype(np.float32) for s,p in [(ts,tp),(vs,vp),(es,ep)])
        common_valid=pvalid[:,4]>=12;common_test=ptest[:,4]>=12
        model_predictions={};models={};scores={}
        for family in ("hgb","lightgbm"):
            models[family]={};model_predictions[family]={};scores[family]=0.0
            for qi,q in enumerate(QUANTILES):
                model=_models(family,q,threads);tic=time.monotonic()
                log(f"Fitting {horizon}m {family} q{q:g}, rows={len(xtrain)}")
                with threadpool_limits(limits=threads):
                    model.fit(xtrain,ytrain)
                    pv=np.maximum(0,model.predict(xvalid));pe=np.maximum(0,model.predict(xtest))
                models[family][str(q)]=model
                model_predictions[family][str(q)]=pe
                for split,y,pred,mask,prior in [("validation",yvalid,pv,common_valid,pvalid),("test",ytest,pe,common_test,ptest)]:
                    record={"horizon_minutes":horizon,"candidate":family,"quantile":q,"split":split,
                            "fit_seconds":round(time.monotonic()-tic,3),**metrics(y[mask],pred[mask],q,prior[mask,6])}
                    rows.append(record)
                    if split=="validation":scores[family]+=record["pinball"]
                log(f"Finished {family} q{q:g}: validation pinball={rows[-2]['pinball']:.5f}")
        for split,y,prior,mask in [("validation",yvalid,pvalid,common_valid),("test",ytest,ptest,common_test)]:
            for i,q in enumerate(QUANTILES):
                rows.append({"horizon_minutes":horizon,"candidate":"historical_profile","quantile":q,"split":split,"fit_seconds":0.0,
                             **metrics(y[mask],prior[mask,i],q,prior[mask,6])})
        selected=min(scores,key=scores.get)
        log(f"Selected {horizon}m family by validation only: {selected}")
        priors=frozen_priors(source,labels,horizon,cutoff)
        bundle={"version":metadata["version"],"horizon_minutes":horizon,"feature_columns":FEATURES,
                "models":models[selected],"priors":priors,"family":selected,"train_end_exclusive":TRAIN_END,
                "target_definition":metadata["target"],"weather_source":"historical ASOS133; live grid has source shift"}
        folder=out/f"h{horizon}";folder.mkdir(exist_ok=True)
        joblib.dump(bundle,folder/"selected.joblib",compress=3)
        raw80=model_predictions[selected]["0.8"];raw90=model_predictions[selected]["0.9"]
        p80,p90=recommend(raw80,raw90)
        panel=pd.DataFrame({"station_id":source["stations"].station_id.to_numpy()[es],"base_time":pd.to_datetime(source["times"][ep],unit="s"),
            "horizon_minutes":horizon,"y_required":ytest.astype(int),"baseline_q80":ptest[:,0],"baseline_q90":ptest[:,1],
            "model_q80":p80,"model_q90":p90,"model_raw_q80":raw80,"model_raw_q90":raw90,
            "baseline_sample_count":ptest[:,4].astype(int),
            "baseline_status":np.where(common_test,np.where(ptest[:,5]>0,"limited","ready"),"unavailable"),
            "prior_mean":ptest[:,6],"weather_available":xtest.ctx_temperature.notna().to_numpy(),
            "selected_family":selected})
        for feature in ("ctx_rain_mm","ctx_is_weekend","ctx_is_public_holiday"):
            panel[feature]=xtest[feature].to_numpy()
        for family in model_predictions:
            a,b=recommend(model_predictions[family]["0.8"],model_predictions[family]["0.9"])
            panel[family+"_q80"]=a;panel[family+"_q90"]=b
        panels.append(panel)
        card={"horizon_minutes":horizon,"selected_family":selected,"validation_scores":scores,
              "train_rows":len(ts),"validation_rows":len(vs),"test_rows":len(es),
              "test_origins":int(len(np.unique(ep))),"common_test_rows":int(common_test.sum()),
              "model_path":str((folder/"selected.joblib").relative_to(root))}
        cards.append(card)
        pd.DataFrame(rows).to_csv(out/"metrics.csv",index=False)
        pd.concat(panels,ignore_index=True).to_parquet(out/"heldout_predictions.parquet",index=False)
        (out/"summary.json").write_text(json.dumps({**metadata,"cards":cards,"metrics":rows,"elapsed_seconds":time.monotonic()-started},ensure_ascii=False,indent=2)+"\n")
        del labels,xtrain,xvalid,xtest,models,model_predictions
    log(f"Experiment complete: {out}")
    return out


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root",type=Path,default=ROOT)
    parser.add_argument("--train-rows",type=int,default=300_000)
    parser.add_argument("--valid-rows",type=int,default=100_000)
    parser.add_argument("--test-origins",type=int,default=96)
    parser.add_argument("--horizons",type=int,nargs="+",default=[30,60,90],choices=[30,60,90])
    parser.add_argument("--threads",type=int,default=3)
    parser.add_argument("--report-only",action="store_true",help="Rebuild operating metrics from completed saved predictions")
    parser.add_argument("--ablate",action="store_true",help="Run the predeclared 30-minute weather/calendar ablations")
    args=parser.parse_args()
    if not args.report_only:
        run(args.project_root,args.train_rows,args.valid_rows,args.test_origins,tuple(args.horizons),args.threads)
    finish_report(args.project_root)
    if args.ablate:run_ablations(args.project_root,args.threads)
