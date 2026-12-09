#!/usr/bin/env python3
"""Sample a causal feature table from the audited completed-trip GT database.

Sampling is uniform over eligible station/time pairs without inspecting targets.
Unknown history is NaN; an observed zero stays zero. Dates are Korean wall time.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
from pathlib import Path

import numpy as np
import pandas as pd

try:
    from .common import enrich_context
except ImportError:
    from common import enrich_context

SEED = 2026
BIN_SECONDS = 1800
SPLITS = {
    'train': ('2024-08-01', '2025-10-01', 400_000),
    'valid': ('2025-10-01', '2025-11-01', 80_000),
    'test': ('2025-11-01', '2025-12-01', 120_000),
    'shift': ('2026-03-01', '2026-04-01', 80_000),
}


def seconds(timestamp):
    return int(pd.Timestamp(timestamp).value // 1_000_000_000)


def sample_pairs(origins, first_seen, lower, upper, limit, seed):
    """Station positions are ordered by first appearance, enabling true uniformity."""
    times = origins['bin_idx'].to_numpy(dtype=np.int64) * BIN_SECONDS
    eligible = ((times >= seconds(lower)) & (times + 3600 <= seconds(upper)) &
                origins[['valid_rentals_30m', 'valid_returns_30m']].any(axis=1).to_numpy())
    positions = np.flatnonzero(eligible)
    known = np.searchsorted(first_seen, times[positions], side='left')
    keep = known > 0
    positions, known = positions[keep], known[keep]
    cumulative = np.cumsum(known, dtype=np.int64)
    total = int(cumulative[-1]) if len(cumulative) else 0
    if not total:
        raise ValueError(f'No eligible pairs in {lower} .. {upper}')
    chosen = np.sort(np.random.default_rng(seed).choice(total, size=min(limit, total), replace=False))
    slots = np.searchsorted(cumulative, chosen, side='right')
    offsets = chosen - np.where(slots > 0, cumulative[np.maximum(slots - 1, 0)], 0)
    return offsets.astype(np.int32), positions[slots].astype(np.int32), total


def exact_history(matrix, valid, station, index, lag, first_seen, start_bin):
    previous = index - lag
    within = previous >= 0
    safe = np.maximum(previous, 0)
    known = first_seen[station] < (start_bin + previous) * BIN_SECONDS
    good = within & valid[safe] & known
    out = matrix[station, safe].astype('float32')
    out[~good] = np.nan
    return out


def rolling_history(matrix, valid, station, index, width, first_seen, start_bin):
    """A complete trailing interval [t-width*30m,t) is required."""
    out = np.zeros(len(index), dtype='float32')
    good = index >= width
    for lag in range(1, width + 1):
        previous = np.maximum(index - lag, 0)
        good &= valid[previous]
        out += matrix[station, previous]
    good &= first_seen[station] < (start_bin + index - width) * BIN_SECONDS
    out[~good] = np.nan
    return out


def profile_history(matrix, valid, station, index, first_seen, start_bin):
    """Prefix sums are computed one station at a time to bound RAM use."""
    historic = np.full(len(index), np.nan, dtype='float32')
    weekly = historic.copy()
    available_week = np.zeros(len(index), dtype='float32')
    sort = np.argsort(station, kind='stable')
    sorted_stations = station[sort]
    boundaries = np.r_[0, np.flatnonzero(np.diff(sorted_stations)) + 1, len(sort)]
    all_time = (start_bin + np.arange(matrix.shape[1])) * BIN_SECONDS
    for a, b in zip(boundaries[:-1], boundaries[1:]):
        selected = sort[a:b]
        sid = int(station[selected[0]])
        availability = valid & (all_time > first_seen[sid])
        count = np.r_[0, np.cumsum(availability, dtype=np.int32)]
        total = np.r_[0, np.cumsum(matrix[sid] * availability, dtype=np.int64)]
        t = index[selected]
        n = count[t]
        historic[selected] = np.divide(total[t], n, out=np.full(len(t), np.nan), where=n>0)
        left = np.maximum(t - 336, 0)
        n_week = count[t] - count[left]
        weekly[selected] = np.divide(total[t]-total[left], n_week,
                                    out=np.full(len(t), np.nan), where=n_week>0)
        available_week[selected] = n_week / 336
    return historic, weekly, available_week


def self_checks():
    origins = pd.DataFrame({'bin_idx': np.arange(0, 8),
                            'valid_rentals_30m': [1]*8, 'valid_returns_30m': [1]*8})
    s,t,n = sample_pairs(origins, np.array([-1, 3*1800]), '1970-01-01',
                          '1970-01-01 04:00', 100, SEED)
    assert n == len(s) == 10  # bins 0..6: first station 7, second station bins4..6
    assert not np.any((s == 1) & (t <= 3))
    matrix = np.array([[1,2,3,4,5,6,7,8]], dtype=np.int32)
    valid = np.array([True,False,True,True,True,True,True,True])
    values = exact_history(matrix,valid,np.array([0,0]),np.array([2,4]),1,np.array([-1]),0)
    assert np.isnan(values[0]) and values[1] == 4
    value = rolling_history(matrix,valid,np.array([0]),np.array([4]),2,np.array([-1]),0)
    assert value[0] == 7
    value2 = rolling_history(matrix,valid,np.array([0]),np.array([3]),2,np.array([-1]),0)
    assert np.isnan(value2[0])
    # No value at t or after t enters a profile at t.
    a = profile_history(matrix, np.ones(8,dtype=bool),np.array([0]),np.array([4]),np.array([-1]),0)
    matrix[:,4:] = 999
    b = profile_history(matrix,np.ones(8,dtype=bool),np.array([0]),np.array([4]),np.array([-1]),0)
    assert np.allclose(a[0], b[0]) and a[0][0] == 2.5


def build(project_root, output):
    self_checks()
    project_root, output = Path(project_root).resolve(), Path(output).resolve()
    db_path = project_root/'dataset/trip_ground_truth/trip_ground_truth.sqlite'
    db = sqlite3.connect(f'file:{db_path}?mode=ro', uri=True)
    origins = pd.read_sql_query('SELECT * FROM origins ORDER BY bin_idx',db)
    stations = pd.read_sql_query('SELECT * FROM stations ORDER BY first_seen_seconds,station_id',db)
    first_seen = stations['first_seen_seconds'].to_numpy(dtype=np.int64)
    station_lookup = {s:i for i,s in enumerate(stations['station_id'])}
    start_bin = int(origins['bin_idx'].iloc[0])
    ntime = len(origins)+1
    if not np.array_equal(origins['bin_idx'], np.arange(start_bin,start_bin+len(origins))):
        raise ValueError('Origin grid has gaps')
    rentals = np.zeros((len(stations),ntime),dtype=np.int32)
    returns = np.zeros_like(rentals)
    loaded = ignored = 0
    cur = db.execute('SELECT station_id,bin_idx,rentals,returns FROM counts')
    while chunk := cur.fetchmany(100_000):
        sid = np.fromiter((station_lookup[x[0]] for x in chunk),dtype=np.int32,count=len(chunk))
        bins = np.fromiter((x[1]-start_bin for x in chunk),dtype=np.int32,count=len(chunk))
        rent = np.fromiter((x[2] for x in chunk),dtype=np.int32,count=len(chunk))
        ret = np.fromiter((x[3] for x in chunk),dtype=np.int32,count=len(chunk))
        good = (bins>=0)&(bins<ntime)
        rentals[sid[good],bins[good]] = rent[good]
        returns[sid[good],bins[good]] = ret[good]
        loaded += int(good.sum()); ignored += int((~good).sum())
    db.close()
    print(json.dumps({'event_bins_loaded':loaded,'outside_feature_grid':ignored,
                      'matrix_megabytes':(rentals.nbytes+returns.nbytes)/1e6}),flush=True)
    valid_rental = np.r_[origins['valid_rentals_30m'].to_numpy(dtype=bool),False]
    valid_return = np.r_[origins['valid_returns_30m'].to_numpy(dtype=bool),False]
    station_parts=[];time_parts=[];partitions=[];report_parts={}
    for k,(lower,upper,limit) in SPLITS.items():
        ss,tt,total = sample_pairs(origins,first_seen,lower,upper,limit,SEED+len(partitions))
        station_parts.append(ss);time_parts.append(tt);partitions.extend([k]*len(ss))
        report_parts[k]={'start':lower,'exclusive_end':upper,'eligible_population':total,'sample_rows':len(ss)}
    station,index=np.concatenate(station_parts),np.concatenate(time_parts)
    base = pd.to_datetime((start_bin+index.astype(np.int64))*BIN_SECONDS,unit='s')
    df = pd.DataFrame({'station_id':stations['station_id'].to_numpy()[station],
                       'base_time':base,'partition':partitions})
    for side, matrix, valid in [('rentals',rentals,valid_rental),('returns',returns,valid_return)]:
        for horizon,width in [(30,1),(60,2)]:
            y = matrix[station,index].astype('float32')
            if width==2: y += matrix[station,index+1]
            mask = origins[f'valid_{side}_{horizon}m'].to_numpy(dtype=bool)[index]
            y[~mask] = np.nan
            df[f'y_{side}{horizon}']=y
        for lag in (1,2,4,48,336):
            df[f'trip_lag_{lag}_{side}']=exact_history(matrix,valid,station,index,lag,first_seen,start_bin)
        for width in (2,4,12):
            df[f'trip_past_{width*30}m_{side}']=rolling_history(matrix,valid,station,index,width,first_seen,start_bin)
        mean,week,availability=profile_history(matrix,valid,station,index,first_seen,start_bin)
        df[f'trip_historical_mean_{side}']=mean
        df[f'trip_past7d_mean_{side}']=week
        df[f'trip_past7d_available_fraction_{side}']=availability
    del rentals,returns
    if df.duplicated(['station_id','base_time']).any():
        raise ValueError('Duplicate sample station/time')
    df = enrich_context(df,project_root,timecol='base_time')
    features=[c for c in df if c.startswith(('trip_','ctx_'))]
    if any(not pd.api.types.is_numeric_dtype(df[c]) for c in features):
        raise TypeError('Feature must be numeric')
    df = df.sort_values(['base_time','station_id']).reset_index(drop=True)
    report={'source':str(db_path),'timezone':'Asia/Seoul','sampling_seed':SEED,
            'sampling_policy':'Uniform without replacement over known-station/eligible-origin pairs; independent of target count, keeps zero targets. Separate fixed chronological partitions.',
            'split_policy':'All targets use at least 60-minute purge: base_time+60m<=partition exclusive end. Same timestamps never mix partitions.',
            'context_policy':'Weather available at observation+1h, max2h asof tolerance. No future observed weather; missing precipitation/snow not zero-filled.',
            'history_policy':'Exact past bins only; incomplete history becomes NaN. Means use only earlier eligible bins. Completed-trip reconstruction is an offline feature experiment; real-time event availability not guaranteed.',
            'station_policy':'Only station first observed strictly before origin; ID metadata not a numeric feature. No future station coordinates.',
            'rows':len(df),'station_count':int(df['station_id'].nunique()),
            'partitions':report_parts,'feature_count':len(features),'feature_columns':features,
            'target_nonmissing_by_partition':df.groupby('partition')[[c for c in df if c.startswith('y_')]].count().to_dict(),
            'missing_features':{c:int(df[c].isna().sum()) for c in features},
            'checks':'passed: uniform pair selection, strict first-seen, exact-history masks, rolling masks, prefix-causality, unique sample keys'}
    output.parent.mkdir(parents=True,exist_ok=True)
    df.to_parquet(output,index=False)
    (output.parent/'trip_feature_report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    (output.parent/'trip_feature_columns.json').write_text(json.dumps(features,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps({'output':str(output),'rows':len(df),'features':len(features),
                      'partitions':report_parts},ensure_ascii=False),flush=True)
    return df,report


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--project-root',type=Path,default=Path(__file__).resolve().parents[1])
    parser.add_argument('--output',type=Path)
    args=parser.parse_args()
    build(args.project_root,args.output or args.project_root/'modeling/data/trip_features.parquet')


if __name__=='__main__':
    main()
