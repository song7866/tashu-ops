#!/usr/bin/env python3
"""Constrained, paired retrospective simulation on completed-trip requests.

Initial station stock is synthetic, shared across policies and never inferred
from future requests. A single truck plans at time zero from that stock and
forecast quantities only. Realized requests are read by the simulator after
planning. Successful rentals generate their paired returns; failed rentals do
not. Incoming trips started before the scenario/outside its station universe
are a fixed, common boundary flow. This is not an estimate of latent demand.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import heapq
import json
import math
import re
import sqlite3
import sys
from dataclasses import dataclass, asdict
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
SEED = 20261118


@dataclass(frozen=True)
class Limits:
    capacity: int = 20
    speed_kmh: float = 22.0
    road_factor: float = 1.3
    stop_minutes: float = 2.0
    recipients: int = 4


def distances(coords):
    """All-pair great-circle km. Coordinates must already have been known."""
    a = np.radians(np.asarray(coords, dtype=float))
    lat = a[:, 0]
    dl = lat[:, None] - lat[None, :]
    dn = a[:, 1, None] - a[None, :, 1]
    h = np.sin(dl / 2) ** 2 + np.cos(lat[:, None]) * np.cos(lat[None, :]) * np.sin(dn / 2) ** 2
    return 6371 * 2 * np.arcsin(np.sqrt(np.clip(h, 0, 1)))


def initial_stock(n, bikes_per_station, scenario_key, seed=SEED):
    """The seed depends only on the predeclared clock and budget, not demand."""
    digest = hashlib.sha256(f'{seed}|{scenario_key}|{bikes_per_station}'.encode()).digest()
    rng = np.random.default_rng(int.from_bytes(digest[:8], 'little'))
    return rng.multinomial(int(round(n * bikes_per_station)), np.full(n, 1 / n))


def policy_targets(group, include_guarded=False):
    """Quantity policies only; every policy keeps the same route generator.

    The opt-in guarded policy isolates the current service's reserve maximum.
    It does not replay its historical priority score or stock-alert models.
    """
    targets = {
        'fixed6': (np.full(len(group), 6), np.full(len(group), 3)),
        'historical_q80': (group.baseline_q80.to_numpy(), group.baseline_q90.to_numpy()),
        'context_model_q80': (group.model_q80.to_numpy(), group.model_q90.to_numpy()),
    }
    if include_guarded:
        target = group.model_q80.to_numpy()
        reserve = np.maximum.reduce((target, group.model_q90.to_numpy(), group.baseline_q90.to_numpy()))
        targets['context_model_guarded_q80'] = (target, reserve)
    return targets


def plan_route(initial, targets, reserves, distance, horizon, depot, limits=Limits(), donor_allowed=None):
    """A fixed-at-origin route; this function never receives realized trips."""
    stock = np.asarray(initial, dtype=int).copy()
    target = np.maximum(0, np.ceil(targets)).astype(int)
    reserve = np.maximum(0, np.ceil(reserves)).astype(int)
    donor_allowed = np.ones(len(stock), dtype=bool) if donor_allowed is None else np.asarray(donor_allowed, dtype=bool)
    if donor_allowed.shape != stock.shape:
        raise ValueError('Donor eligibility length differs from station stock')
    need = np.maximum(0, target - stock)
    recipients = sorted(np.flatnonzero(need), key=lambda i: (-need[i], int(i)))[:limits.recipients]
    excluded = set(recipients)
    time, load, here = 0.0, 0, int(depot)
    steps = []
    km = 0.0

    def travel(a, b):
        return float(distance[a, b]) * limits.road_factor

    def add(kind, station, amount):
        nonlocal time, load, here, km
        leg = travel(here, station)
        time += leg / limits.speed_kmh * 60 + limits.stop_minutes
        km += leg
        load += amount if kind == 'pickup' else -amount
        stock[station] += -amount if kind == 'pickup' else amount
        steps.append({'kind': kind, 'station': int(station), 'quantity': int(amount),
                      'completed_minute': time, 'planned_load': load, 'leg_km': leg})
        here = int(station)

    for dest in recipients:
        while stock[dest] < target[dest]:
            required = int(target[dest] - stock[dest])
            if load >= min(required, limits.capacity):
                end = time + travel(here, dest) / limits.speed_kmh * 60 + limits.stop_minutes
                if end <= horizon + 1e-9:
                    add('dropoff', dest, min(required, load))
                    continue
                break
            donors = [int(i) for i in np.flatnonzero((stock > reserve) & donor_allowed) if int(i) not in excluded]
            donors = [i for i in donors if time + (travel(here, i) + travel(i, dest)) /
                      limits.speed_kmh * 60 + 2 * limits.stop_minutes <= horizon + 1e-9]
            if not donors:
                if load:
                    end = time + travel(here, dest) / limits.speed_kmh * 60 + limits.stop_minutes
                    if end <= horizon + 1e-9:
                        add('dropoff', dest, min(required, load))
                break
            donor = min(donors, key=lambda i: (travel(here, i) + travel(i, dest), i))
            amount = min(required - load, limits.capacity - load, int(stock[donor] - reserve[donor]))
            if amount <= 0:
                break
            add('pickup', donor, amount)
    assert all(0 <= s['planned_load'] <= limits.capacity for s in steps)
    assert not steps or steps[-1]['completed_minute'] <= horizon + 1e-8
    return {'steps': steps, 'reserves': reserve, 'recipients': recipients,
            'recipient_requirements': {int(i):int(need[i]) for i in recipients},
            'distance_km': km, 'planned_minutes': time}


def simulate(initial, requests, plan, horizon, limits=Limits()):
    """Replay exact completed-trip times with counterfactual fulfillment.

    Requests are (identity, rental minute, origin index or -1,
    return minute, destination index or -1). All actions are preplanned.
    """
    stock = np.asarray(initial, dtype=int).copy()
    if (stock < 0).any():
        raise ValueError('Negative initial stock')
    request_map = {r[0]: r for r in requests}
    if len(request_map) != len(requests):
        raise ValueError('Duplicate request identities')
    events, sequence = [], 0
    incoming = 0
    for ident, rental, origin, returned, dest in requests:
        if 0 <= rental < horizon and origin >= 0:
            heapq.heappush(events, (float(rental), 0, sequence, 'rental', ident))
            sequence += 1
        elif dest >= 0 and 0 <= returned < horizon:
            # A trip from outside the managed stations, or started earlier.
            incoming += 1
            heapq.heappush(events, (float(returned), 1, sequence, 'return', ident))
            sequence += 1
    for index, step in enumerate(plan['steps']):
        if step['completed_minute'] > horizon + 1e-9:
            raise ValueError('Truck action exceeds deadline')
        heapq.heappush(events, (step['completed_minute'], 2, sequence, 'truck', index))
        sequence += 1
    load, transit, outbound = 0, incoming, 0
    total = int(stock.sum()) + incoming
    unmet, fulfilled, donor_stations = set(), set(), set()
    pickups = delivered = completed_dropoffs = clipped_pickups = 0
    delivered_by_station = {}
    while events:
        minute, _, _, kind, ident = heapq.heappop(events)
        if kind == 'rental':
            _, rental, origin, returned, dest = request_map[ident]
            if stock[origin] <= 0:
                unmet.add(ident)
            else:
                stock[origin] -= 1
                transit += 1
                fulfilled.add(ident)
                if returned >= rental and returned < horizon:
                    heapq.heappush(events, (max(float(returned), minute), 1, sequence, 'return', ident))
                    sequence += 1
        elif kind == 'return':
            dest = request_map[ident][4]
            transit -= 1
            if dest >= 0:
                stock[dest] += 1
            else:
                outbound += 1
        else:
            step = plan['steps'][ident]
            station, amount = step['station'], step['quantity']
            if step['kind'] == 'pickup':
                actual = max(0, min(amount, int(stock[station] - plan['reserves'][station]), limits.capacity - load))
                clipped_pickups += int(actual < amount)
                stock[station] -= actual
                load += actual
                pickups += actual
                if actual:
                    donor_stations.add(station)
            else:
                actual = min(amount, load)
                load -= actual
                stock[station] += actual
                delivered += actual
                delivered_by_station[station] = delivered_by_station.get(station,0)+actual
                completed_dropoffs += int(actual > 0)
        if (stock < 0).any() or not 0 <= load <= limits.capacity or transit < 0:
            raise AssertionError('Negative stock/transit or capacity violation')
        if int(stock.sum()) + load + transit + outbound != total:
            raise AssertionError('Bike conservation failed')
    return {'unmet_ids': unmet, 'fulfilled_ids': fulfilled, 'donors': donor_stations,
            'requests': len(unmet) + len(fulfilled), 'unmet_requests': len(unmet),
            'fulfilled_requests': len(fulfilled), 'picked_up_bikes': pickups,
            'delivered_bikes': delivered, 'positive_dropoff_stops': completed_dropoffs,
            'clipped_pickups': clipped_pickups, 'distance_km': plan['distance_km'],
            'planned_minutes': plan['planned_minutes'], 'on_time_steps': len(plan['steps']),
            'planned_steps': len(plan['steps']), 'final_station_bikes': int(stock.sum()),
            'selected_targets':len(plan.get('recipient_requirements',{})),
            'fully_supplied_targets':sum(delivered_by_station.get(i,0)>=n for i,n in plan.get('recipient_requirements',{}).items()),
            'requested_delivery_bikes':sum(plan.get('recipient_requirements',{}).values()),
            'final_truck_bikes': load, 'final_transit_bikes': transit,
            'outbound_bikes': outbound, 'initial_station_bikes': int(np.sum(initial)),
            'incoming_bikes': incoming, 'bike_conservation_ok': True}


def source_files(root):
    folder = root / 'dataset/대전시 공영자전거 타슈 대여이력 정보(24년8월~26년03월).'
    result = []
    for p in folder.glob('*.csv'):
        m = re.search(r'\((\d{2})년(\d{2})월\)', p.name)
        if m:
            result.append((f'20{m[1]}-{m[2]}', p))
    return sorted(result)


def load_geometry(root, cutoff, wanted):
    """Take first available coordinate from the latest pre-cutoff month backward."""
    from dataset.trip_ground_truth.build_trip_gt import detect_encoding
    found = {}
    used = []
    cutoff = pd.Timestamp(cutoff)
    for month, p in reversed(source_files(root)):
        if pd.Timestamp(month + '-01') >= cutoff:
            continue
        used.append(p.name)
        cols = [f'{side}_{field}' for side in ['대여', '반납']
                for field in ['대여소ID', 'X좌표', 'Y좌표']]
        cols += ['대여일시', '반납일시']
        for chunk in pd.read_csv(p, encoding=detect_encoding(p), usecols=cols, chunksize=100000):
            for side, timecol in [('대여', '대여일시'), ('반납', '반납일시')]:
                ids = chunk[f'{side}_대여소ID'].astype(str)
                part = chunk[ids.isin(wanted - found.keys())]
                part = part[pd.to_datetime(part[timecol], errors='coerce') < cutoff].drop_duplicates(f'{side}_대여소ID')
                for _, row in part.iterrows():
                    lat, lng = float(row[f'{side}_X좌표']), float(row[f'{side}_Y좌표'])
                    if 35.9 < lat < 36.7 and 126.9 < lng < 127.9:
                        found[str(row[f'{side}_대여소ID'])] = (lat, lng)
            if wanted <= found.keys():
                break
        if wanted <= found.keys():
            break
    return found, used


def load_trips(root, start, end):
    """Use the same identity and validity rules as the audited count builder."""
    from dataset.trip_ground_truth.build_trip_gt import detect_encoding, parse_timestamp
    start_s = int(pd.Timestamp(start).timestamp())
    end_s = int(pd.Timestamp(end).timestamp())
    trips, source = [], []
    for month, p in source_files(root):
        # Prior file may carry returns into the first scenario month.
        if pd.Timestamp(month+'-01') >= pd.Timestamp(end) or pd.Timestamp(month+'-01') < pd.Timestamp(start).replace(day=1)-pd.DateOffset(months=1):
            continue
        source.append(p.name)
        seen, cache = set(), {}
        with p.open(encoding=detect_encoding(p), newline='') as stream:
            reader = csv.DictReader(stream)
            for row in reader:
                rental, returned = parse_timestamp(row['대여일시'], cache), parse_timestamp(row['반납일시'], cache)
                if returned < rental:
                    continue
                key = '\x1f'.join((row['자전거번호'].strip(), str(rental), row['대여_대여소ID'].strip(),
                                  str(returned), row['반납_대여소ID'].strip(),
                                  row.get('이용시간(분)', '').strip(), row.get('이용거리(km)', '').strip()))
                sig = hashlib.blake2b(key.encode(), digest_size=16).digest()
                if sig in seen:
                    continue
                seen.add(sig)
                if (start_s <= rental < end_s) or (start_s <= returned < end_s):
                    trips.append((rental, row['대여_대여소ID'].strip(), returned, row['반납_대여소ID'].strip()))
    return pd.DataFrame(trips, columns=['rental', 'origin', 'returned', 'destination']), source


def run(root=ROOT, predictions=None, bikes_per_station=(1.0, 2.0, 4.0), limits=Limits(),
        output_dir=None, include_guarded=False):
    root = Path(root)
    source_dir = root / 'modeling/runs/required_stock_v1'
    out = Path(output_dir) if output_dir is not None else source_dir
    predictions = Path(predictions or source_dir/'heldout_predictions.parquet')
    panel = pd.read_parquet(predictions)
    required = {'station_id','base_time','horizon_minutes','baseline_q80','baseline_q90','model_q80','model_q90'}
    if not required <= set(panel):
        raise ValueError('Prediction columns missing: '+str(sorted(required-set(panel))))
    panel['base_time'] = pd.to_datetime(panel.base_time)
    panel = panel[panel.horizon_minutes.isin([30, 60])].copy()
    # These timestamps are Korean wall time throughout the historical dataset.
    if panel.base_time.dt.tz is not None:
        panel['base_time'] = panel.base_time.dt.tz_convert('Asia/Seoul').dt.tz_localize(None)
    if panel.duplicated(['station_id','base_time','horizon_minutes']).any():
        raise ValueError('Duplicate panel rows')
    geometry_cache = source_dir/'rebalance_geometry.json'
    cached_geometry = json.loads(geometry_cache.read_text()) if geometry_cache.exists() else {}
    if cached_geometry.get('known_before') == '2025-11-01':
        geometry, geometry_sources = cached_geometry['coordinates'], cached_geometry['source_files']
    else:
        geometry, geometry_sources = load_geometry(root, '2025-11-01', set(panel.station_id.astype(str)))
    eligible = panel.station_id.astype(str).isin(geometry)
    finite = np.isfinite(panel[['baseline_q80','baseline_q90','model_q80','model_q90']]).all(axis=1)
    omitted = int((~eligible | ~finite).sum())
    panel = panel[eligible & finite].copy()
    trips, trip_sources = load_trips(root, panel.base_time.min(), panel.base_time.max()+pd.Timedelta(minutes=90))
    rows = []
    trace_checks = []
    db_path = root/'dataset/trip_ground_truth/trip_ground_truth.sqlite'
    db = sqlite3.connect(db_path.resolve().as_uri()+'?mode=ro',uri=True)
    for scenario, ((when, horizon), group) in enumerate(panel.groupby(['base_time','horizon_minutes'], sort=True)):
        group = group.sort_values('station_id')
        ids = group.station_id.astype(str).tolist()
        index = {s:i for i,s in enumerate(ids)}
        coords = np.array([geometry[s] for s in ids])
        distance = distances(coords)
        depot = int(np.argmin(np.sum((coords - np.median(coords, axis=0))**2, axis=1)))
        epoch = int(when.timestamp())
        stop = epoch + int(horizon)*60
        active = trips[((trips.rental >= epoch) & (trips.rental < stop)) |
                       ((trips.returned >= epoch) & (trips.returned < stop))]
        requests = [(int(i), (r.rental-epoch)/60, index.get(r.origin,-1),
                     (r.returned-epoch)/60, index.get(r.destination,-1)) for i,r in active.iterrows()]
        raw_rentals = int(((active.rental>=epoch)&(active.rental<stop)&active.origin.isin(index)).sum())
        raw_returns = int(((active.returned>=epoch)&(active.returned<stop)&active.destination.isin(index)).sum())
        expected = [0,0]
        for sid, rents, returns in db.execute('SELECT station_id,sum(rentals),sum(returns) FROM counts WHERE bin_idx>=? AND bin_idx<? GROUP BY station_id',(epoch//1800,stop//1800)):
            if sid in index:
                expected[0] += rents
                expected[1] += returns
        if [raw_rentals,raw_returns] != expected:
            raise ValueError(f'Raw trace does not match audited GT at {when}: {[raw_rentals,raw_returns]} != {expected}')
        trace_checks.append({'base_time':when.isoformat(),'horizon_minutes':int(horizon),
                             'rental_events':raw_rentals,'return_events':raw_returns,'matched':True})
        context = {c: group[c].iloc[0] for c in ['ctx_rain_mm','ctx_is_weekend','ctx_is_public_holiday'] if c in group}
        rain = context.get('ctx_rain_mm', float('nan'))
        context['rain_condition'] = 'unknown' if not pd.notna(rain) else 'wet' if rain > 0 else 'dry'
        context['day_type'] = 'weekend' if when.weekday() >= 5 else 'weekday'
        context['time_band'] = ('morning' if 7 <= when.hour < 10 else
                                'daytime' if 10 <= when.hour < 16 else
                                'evening' if 16 <= when.hour < 20 else 'night')
        targets = policy_targets(group, include_guarded=include_guarded)
        donor_allowed = group.baseline_status.eq('ready').to_numpy() if 'baseline_status' in group else np.ones(len(ids),dtype=bool)
        for budget in bikes_per_station:
            initial = initial_stock(len(ids), budget, str(when))
            no_plan = {'steps':[],'reserves':np.zeros(len(ids)),'distance_km':0.,'planned_minutes':0.}
            reference = simulate(initial, requests, no_plan, int(horizon), limits)
            for policy in ['no_rebalance',*targets]:
                plan = no_plan if policy == 'no_rebalance' else plan_route(initial,*targets[policy],distance,int(horizon),depot,limits,donor_allowed)
                result = reference if policy == 'no_rebalance' else simulate(initial,requests,plan,int(horizon),limits)
                new_unmet = result['unmet_ids'] - reference['unmet_ids']
                donor_new = sum(request[2] in result['donors'] for request in requests if request[0] in new_unmet)
                row = {k:v for k,v in result.items() if k not in ['unmet_ids','fulfilled_ids','donors']}
                row.update(base_time=when.isoformat(),horizon_minutes=int(horizon),station_count=len(ids),
                           bikes_per_station=budget,policy=policy,donor_new_unmet_requests=donor_new,
                           newly_unmet_requests=len(new_unmet),avoided_unmet_requests=len(reference['unmet_ids']-result['unmet_ids']),
                           **context)
                rows.append(row)
        if scenario % 24 == 0:
            print(json.dumps({'rebalance_scenarios_completed':scenario+1,'rows':len(rows)}),flush=True)
    db.close()
    results = pd.DataFrame(rows)
    out.mkdir(parents=True,exist_ok=True)
    results.to_csv(out/'rebalance_scenarios.csv',index=False)
    metrics = ['requests','unmet_requests','donor_new_unmet_requests','newly_unmet_requests',
               'avoided_unmet_requests','picked_up_bikes','delivered_bikes','distance_km','planned_minutes',
               'on_time_steps','planned_steps','clipped_pickups','selected_targets',
               'fully_supplied_targets','requested_delivery_bikes','positive_dropoff_stops']
    summary = results.groupby(['horizon_minutes','bikes_per_station','policy'])[metrics].sum().reset_index()
    summary['unmet_request_fraction'] = summary.unmet_requests / summary.requests.replace(0,np.nan)
    summary['selected_targets_fully_supplied_fraction'] = summary.fully_supplied_targets / summary.selected_targets.replace(0,np.nan)
    summary['requested_delivery_filled_fraction'] = summary.delivered_bikes / summary.requested_delivery_bikes.replace(0,np.nan)
    summary['scenario_count'] = results.groupby(['horizon_minutes','bikes_per_station','policy']).size().to_numpy()
    summary.to_csv(out/'rebalance_summary.csv',index=False)
    condition_summary = results.groupby(['horizon_minutes','bikes_per_station','policy','day_type','time_band','rain_condition'])[metrics].sum().reset_index()
    condition_summary['unmet_request_fraction'] = condition_summary.unmet_requests / condition_summary.requests.replace(0,np.nan)
    condition_summary.to_csv(out/'rebalance_condition_summary.csv',index=False)
    pairs = []
    for (horizon,budget), subset in results.groupby(['horizon_minutes','bikes_per_station']):
        pivot = subset.pivot(index='base_time',columns='policy',values='unmet_requests')
        difference = pivot.context_model_q80-pivot.historical_q80
        pairs.append({'horizon_minutes':int(horizon),'bikes_per_station':float(budget),
                      'model_minus_historical_unmet_total':int(difference.sum()),
                      'improved_scenarios':int((difference<0).sum()),'worsened_scenarios':int((difference>0).sum()),
                      'tied_scenarios':int((difference==0).sum())})
    pd.DataFrame(pairs).to_csv(out/'rebalance_paired_comparison.csv',index=False)
    pd.DataFrame(trace_checks).to_csv(out/'rebalance_trace_audit.csv',index=False)
    report = {'status':'completed','scenario_rows':len(results),'clock_horizon_pairs':results[['base_time','horizon_minutes']].drop_duplicates().shape[0],
              'retrospective_not_independent_confirmation':True,'limits':asdict(limits),'seed':SEED,
              'bikes_per_station':list(bikes_per_station),'omitted_prediction_rows_missing_geometry_or_profile':omitted,
              'geometry_known_before':'2025-11-01','geometry_source_files':geometry_sources,'trip_source_files':trip_sources,
              'all_bike_conservation_checks_passed':bool(results.bike_conservation_ok.all()),
              'all_raw_trace_counts_match_audited_gt':all(r['matched'] for r in trace_checks),
              'paired_model_vs_historical':pairs,
              'scenario_coverage':results.drop_duplicates(['base_time','horizon_minutes'])[['base_time','horizon_minutes','day_type','time_band','rain_condition']].to_dict('records'),
              'assumptions':['Synthetic multinomial initial inventory; same seed, clock and total bikes for every policy.',
                  'One initially empty truck; same fixed depot, capacity20, 22km/h, great-circle distance x1.3, 2min per stop.',
                  'fixed6 fills recipients to6 and retains3 at donors, matching the earlier simple operating rule.',
                  'A shared deficit-priority route generator isolates target/reserve policy changes; this is not a byte-for-byte reproduction of production priorityScore routing.',
                  'Historical stock regressors and shortage-alert vetoes are not replayed: matching historical inventory inputs are unavailable.',
                  'Forecast targets and fixed-at-origin route never receive realized future requests.',
                  'At execution, pickup is clipped to actual stock minus policy retain threshold; no negative inventory.',
                  'Exact completed-trip timestamps are replayed; successful rentals generate paired returns and failed requests do not.',
                  'Trips already underway or originating outside the scenario network supply common exogenous incoming bikes.',
                  'No dock capacity is assumed; no traffic, repositioning labor or real dispatch observations available.',
                  'Station universe is common to all policies within each clock; missing historical profiles/geometry excluded.',
                  'All policies share donor eligibility: pooled/limited historical profiles cannot supply bikes.',
                  'Recorded completed rentals serve as request proxies; latent unfulfilled demand absent.'],
              'summary':summary.replace({np.nan:None}).to_dict('records')}
    report['policy_definitions'] = {
        'no_rebalance': {'target': None, 'reserve': None, 'route': 'none'},
        'fixed6': {'target': '6', 'reserve': '3'},
        'historical_q80': {'target': 'baseline_q80', 'reserve': 'baseline_q90'},
        'context_model_q80': {'target': 'model_q80', 'reserve': 'model_q90'},
    }
    report['include_guarded'] = bool(include_guarded)
    if include_guarded:
        report['policy_definitions']['context_model_guarded_q80'] = {
            'target': 'model_q80',
            'reserve': 'max(model_q80, model_q90, baseline_q90)',
            'scope': 'Reserve-maximum sensitivity only; not a replay of the full v0.8 service.',
        }
        report['assumptions'].append(
            'context_model_guarded_q80 adds the service reserve maximum only. It keeps the shared '
            'deficit-priority route, not production historical priorityScore; stock regression and '
            'shortage-classifier vetoes remain unavailable. This is not full v0.8 reproduction.')
    (out/'rebalance_report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    lines = ['# 동일 자원 조건의 재배치 모의 비교', '',
             '**실제 운영 성능이 아닌, 기록된 완료 이용을 요청으로 간주한 후향적 시뮬레이션입니다.**', '',
             '실제 당시 재고는 없어 초기 재고를 고정 시드의 다항분포로 생성했습니다. 각 시각·재고 예산에서 모든 방법이 같은 초기 재고, 빈 차량 1대, 적재 한도 20대, 출발 위치, 대응 시간을 사용합니다. 새 요청을 못 처리하면 그 요청의 반납도 생성하지 않습니다.', '',
             '경로는 수량 정책을 비교하기 위한 공통 부족량 우선 규칙이며, 운영 화면의 priorityScore와는 다릅니다. 학습 시점 이전 좌표, 직선거리×1.3, 평균 22km/h, 정차당 2분을 사용합니다. 과거 실재고가 없어 재고 모델·부족 경보의 추가 수거 제한은 재현하지 못했습니다.', '',
             '고정 6대 기준은 보충 목표 6대·수거 후 최소 3대 유지입니다. 통계·새 모델은 각자 계산한 Q80 보충 목표와 Q90 유지 기준을 사용합니다. 모든 방법에서 제한된 과거 표본의 대여소는 수거지로 쓰지 않습니다.', '',
             f'- 평가 시각: {results.base_time.min()} ~ {results.base_time.max()}',
             f'- 시각·대응 시간 조합: {report["clock_horizon_pairs"]}개',
             f'- 모든 자전거 보존 검사: {report["all_bike_conservation_checks_passed"]}',
             f'- 원천 요청·반납 건수와 감사된 GT 일치: {report["all_raw_trace_counts_match_audited_gt"]}', '',
             '| 대응(분) | 대여소당 초기 예산 | 방법 | 기록 요청 미처리율 | 운반(대) | 거리 합계(km) | 수거지 새 미처리 |',
             '|---:|---:|---|---:|---:|---:|---:|']
    if include_guarded:
        lines[4:4] = [
            '**추가 정책 `context_model_guarded_q80`:** 보충 목표는 `model_q80`, 유지 기준은 '
            '`max(model_q80, model_q90, baseline_q90)`입니다. 유지 기준 최대값의 영향만 비교합니다. '
            '공통 부족량 우선 경로를 유지하며, 운영 화면의 과거 priorityScore 및 재고 회귀·부족 분류 보호는 '
            '재현하지 않으므로 v0.8 서비스 전체 검증이 아닙니다.', '']
    for _,r in summary.iterrows():
        lines.append(f'| {int(r.horizon_minutes)} | {r.bikes_per_station:g} | {r.policy} | {r.unmet_request_fraction:.4%} | {int(r.delivered_bikes)} | {r.distance_km:.2f} | {int(r.donor_new_unmet_requests)} |')
    lines += ['', '## 새 모델과 기존 통계의 짝지은 비교', '',
              '음수는 새 모델의 기록 요청 미처리가 더 적다는 뜻입니다. 시나리오 반복은 상관되어 있으므로 독립 표본처럼 통계적 유의성을 주장하지 않습니다.', '',
              '| 대응(분) | 초기 예산 | 새 모델−기존 통계 미처리 수 | 개선 시각 | 악화 시각 | 동일 시각 |',
              '|---:|---:|---:|---:|---:|---:|']
    for r in pairs:
        lines.append(f'| {r["horizon_minutes"]} | {r["bikes_per_station"]:g} | {r["model_minus_historical_unmet_total"]} | {r["improved_scenarios"]} | {r["worsened_scenarios"]} | {r["tied_scenarios"]} |')
    lines += ['', '## 해석 범위', '',
              '- 관측되지 않은 잠재 미충족 수요, 실제 차량·교통·정차 시간·대여소 수용량은 확인하지 못합니다.',
              '- 비교 대상에 같은 시각별 대여소 집합을 사용하지만, 좌표 또는 과거 통계가 없는 대여소는 제외합니다.',
              '- 모든 선택과 경로 생성은 미래 요청을 보지 않습니다. 결과 평가는 완료 이용의 실제 시각을 사용합니다.',
              '- 임의 초기 재고에 대한 모의 결과이므로, 운영 적용 전 새로 수집하는 실제 재고 기간의 전향 검증이 필요합니다.', '']
    (out/'rebalance_REPORT.md').write_text('\n'.join(lines),encoding='utf-8')
    return report


if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--project-root',type=Path,default=ROOT)
    parser.add_argument('--predictions',type=Path)
    parser.add_argument('--output-dir',type=Path,help='Write comparison outputs here; original predictions and geometry remain the inputs.')
    parser.add_argument('--include-guarded',action='store_true',help='Add the reserve-maximum sensitivity policy, not a full service replay.')
    args=parser.parse_args()
    report=run(args.project_root,args.predictions,output_dir=args.output_dir,include_guarded=args.include_guarded)
    print(json.dumps({'rebalance_status':report['status'],'scenario_rows':report['scenario_rows']},ensure_ascii=False),flush=True)
