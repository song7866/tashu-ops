"""Turn historical observed-trip profiles into reviewable inventory proposals.

This policy does not estimate lost demand during stockouts. Its service levels
refer to empirical, conservatively ordered 30-minute observed-trip samples.
"""
from __future__ import annotations

import math
import threading
from datetime import datetime, timedelta, timezone

import numpy as np

from .paths import ROOT

KST = timezone(timedelta(hours=9))
SERVICE_LEVEL = 0.8
RETAIN_LEVEL = 0.9
MIN_SAMPLES = 12


def _same_instant(left, right):
    try:
        a, b = datetime.fromisoformat(left), datetime.fromisoformat(right)
        return a.tzinfo is not None and b.tzinfo is not None and a == b
    except (TypeError, ValueError):
        return False


def missing(horizon, reason):
    return {"status": "unavailable", "horizonMinutes": horizon, "targetStock": None,
            "replenish": None, "collectable": 0, "reason": reason,
            "source": "historical_completed_trip_profile", "sampleCount": 0}


class DemandPolicy:
    def __init__(self, profiles=None, root=ROOT, model_engine=None):
        if profiles is None:
            from .demand_profiles import get_profiles
            profiles = get_profiles(root)
        self.profiles = profiles
        self.model_engine = model_engine

    def recommend(self, station, when, horizon, forecast=None, model_target=None, model_attempted=False):
        profile = self.profiles.lookup(station['id'], when, horizon, q=SERVICE_LEVEL)
        if profile.get('status') != 'ready':
            return missing(horizon, profile.get('reason', 'insufficient_covered_history'))
        samples = np.asarray(profile.get('drawSamples', []), dtype=float)
        if (len(samples) < MIN_SAMPLES or not np.isfinite(samples).all() or
                (samples < 0).any()):
            return missing(horizon, 'invalid_profile_samples')
        stock = station['stock']
        if not isinstance(stock, int) or isinstance(stock, bool) or stock < 0:
            return missing(horizon, 'invalid_current_stock')
        historical_target = int(np.quantile(samples, SERVICE_LEVEL, method='higher'))
        historical_retain = max(historical_target, int(np.quantile(samples, RETAIN_LEVEL, method='higher')))
        target, retain = historical_target, historical_retain
        target_source = 'historical_fallback' if model_attempted else 'historical'
        fallback_reason = None
        model_target = model_target or {}
        usable_model = (model_target.get('status') == 'ready' and
                        isinstance(model_target.get('targetStock'), int) and not isinstance(model_target.get('targetStock'), bool) and
                        isinstance(model_target.get('retainStock'), int) and not isinstance(model_target.get('retainStock'), bool) and
                        0 <= model_target['targetStock'] <= model_target['retainStock'] <= 100000 and
                        model_target.get('modelWindowMinutes') == profile['profileWindowMinutes'] and
                        _same_instant(model_target.get('modelWindowStart'), profile['alignedStart']) and
                        _same_instant(model_target.get('modelWindowEnd'), profile['alignedEnd']))
        if usable_model:
            target = model_target['targetStock']
            # Experimental model collection can never discard the empirical
            # retain guard used before activation.
            retain = max(target, historical_retain, model_target['retainStock'])
            target_source = 'model'
        elif model_attempted:
            fallback_reason = model_target.get('reason') or 'model_unavailable_or_invalid'
        replenish = max(0, target-stock)
        before = float(np.maximum(samples-stock, 0).mean())
        after = float(np.maximum(samples-max(stock, target), 0).mean())
        exact = profile.get('profileLevel') == 'exact_weekday'
        collectable = max(0, stock-retain) if exact else 0
        guard = ('model_and_historical_q90' if usable_model else 'historical_q90') if exact else 'limited_profile_no_pickup'
        forecast = forecast or {}
        # A stock forecast can veto collection, never manufacture extra supply.
        values = [forecast.get('forecast'+str(h)) for h in (30, 60) if h <= horizon]
        values = [v for v in values if isinstance(v, (int, float)) and math.isfinite(v) and v >= 0]
        if forecast.get('modelStatus') != 'unavailable' and values:
            collectable = min(collectable, max(0, math.floor(min(values)-retain)))
            guard = ('model_historical_q90_and_stock_forecast' if usable_model else 'historical_q90_and_stock_forecast') if exact else guard
        if any(forecast.get('riskAlert'+str(h)) is True for h in (30, 60) if h <= horizon):
            collectable = 0
            guard = 'stock_shortage_alert_no_pickup'
        end = datetime.fromisoformat(profile['sourceEndExclusive'])
        result = {
            'status': 'ready' if exact else 'limited', 'horizonMinutes': horizon,
            'targetStock': target, 'retainStock': retain, 'replenish': replenish,
            'collectable': int(collectable), 'expectedRentals': profile['meanRentals'],
            'expectedReturns': profile['meanReturns'], 'unservedBefore': before,
            'unservedAfter': after, 'priorityScore': max(0.0, before-after),
            'sampleCount': len(samples), 'source': 'context_required_stock_model' if usable_model else profile['source'],
            'coveredSampleCount': int(np.count_nonzero(samples <= target)),
            'activeSampleCount': int(np.count_nonzero(samples > 0)),
            'profileLevel': profile['profileLevel'], 'profileVersion': profile['profileVersion'],
            'serviceLevel': SERVICE_LEVEL, 'retainServiceLevel': RETAIN_LEVEL,
            'referenceEnd': (end-timedelta(days=1)).date().isoformat(),
            'dataAgeDays': profile.get('dataAgeDays'),
            'profileWindowMinutes': profile['profileWindowMinutes'],
            'alignedStart': profile['alignedStart'], 'alignedEnd': profile['alignedEnd'],
            'alignmentPolicy': profile['alignmentPolicy'], 'pickupGuard': guard,
            'targetSource': target_source, 'fallbackReason': fallback_reason,
            'historicalTargetStock': historical_target, 'historicalRetainStock': historical_retain,
            'historicalProfileVersion': profile['profileVersion'],
            'prioritySource': 'historical_empirical_shortfall_reduction',
            'evidenceKind': 'historical_support_for_model_target' if usable_model else 'historical_quantile',
        }
        if usable_model:
            for name in ('modelFamily', 'modelVersion', 'modelTrainEnd', 'modelReferenceEnd',
                         'modelWindowMinutes', 'modelWindowStart', 'modelWindowEnd',
                         'featureAvailableAt', 'weatherUsed', 'weatherObservedAt', 'weatherReceivedAt'):
                result[name] = model_target.get(name)
            result['modelRetainStock'] = model_target['retainStock']
            result['profileVersion'] = profile['profileVersion']+'|'+str(model_target.get('modelVersion'))+'|demo'
        return result

    def apply(self, packet, model_result, now=None):
        """Return a fresh response; never mutate cached model predictions."""
        result = dict(model_result)
        at = datetime.fromisoformat(packet['receivedAt'])
        now = now or datetime.now(timezone.utc)
        stale = at.tzinfo is None or not -30 <= (now-at).total_seconds() <= 180
        batch = {}
        model_attempted = self.model_engine is not None
        if model_attempted and not stale:
            try:
                batch = self.model_engine.predict_batch(packet['stations'], at, model_result.get('weather'), decision_time=now)
            except Exception:
                batch = {'status': 'degraded', 'errors': {'30': 'model_unavailable', '60': 'model_unavailable'}}
        indexed = {str(s['id']): s for s in model_result.get('stations', [])}
        rows = []
        for station in packet['stations']:
            original = indexed.get(station['id'], {})
            aligned = (model_result.get('asOf') == packet['receivedAt'] and
                       original.get('asOf') == packet['receivedAt'] and
                       original.get('stockNow') == station['stock'])
            row = dict(original) if aligned else {
                'forecast30': None, 'forecast60': None, 'risk30': None, 'risk60': None,
                'riskAlert30': None, 'riskAlert60': None, 'modelStatus': 'unavailable',
                'historySlots': 0,
            }
            row.update(id=station['id'], stockNow=station['stock'], asOf=packet['receivedAt'])
            for horizon in (30, 60):
                row['demand'+str(horizon)] = (missing(horizon, 'stale_stock') if stale else
                                             self.recommend(station, at, horizon, row,
                                                 batch.get('recommendations', {}).get(horizon, {}).get(str(station['id'])),
                                                 model_attempted=model_attempted))
            rows.append(row)
        result['stations'] = rows
        result['asOf'] = packet['receivedAt']
        result['demandGeneratedAt'] = now.isoformat()
        meta = self.profiles.metadata
        end = datetime.fromisoformat(meta['source_end_exclusive'])
        result['demandPolicy'] = {
            'status': 'unavailable' if stale else 'ready',
            'source': 'historical_completed_trip_profile',
            'profileVersion': meta['profile_version'],
            'referenceEnd': (end-timedelta(days=1)).date().isoformat(),
            'serviceLevel': SERVICE_LEVEL, 'retainServiceLevel': RETAIN_LEVEL,
            'method': 'weekday_time_empirical_peak_draw',
            'message': '요일·시간대별 관측 대여이력 기반 제안입니다. 실제 미충족 수요와는 다를 수 있습니다.',
            'limitations': ['observed_completed_trips_not_latent_demand',
                            'conservative_containing_half_hour_windows',
                            'historical_weekday_profile_not_weather_adjusted'],
        }
        if model_attempted:
            counts = {str(h): sum(r['demand'+str(h)].get('targetSource') == 'model' for r in rows) for h in (30, 60)}
            fallback = {str(h): sum(r['demand'+str(h)].get('targetSource') == 'historical_fallback' for r in rows) for h in (30, 60)}
            model_rows = [r['demand'+str(h)] for r in rows for h in (30, 60) if r['demand'+str(h)].get('targetSource') == 'model']
            first_model = model_rows[0] if model_rows else {}
            active = bool(model_rows)
            result['demandPolicy'].update({
                'mode': 'experimental_model', 'experimental': True,
                'source': 'context_required_stock_model' if active else 'historical_completed_trip_profile',
                'modelStatus': batch.get('status', 'unavailable'),
                'modelVersion': batch.get('modelVersion'),
                'profileVersion': meta['profile_version']+'|'+str(batch.get('modelVersion', 'unavailable'))+'|demo',
                'historicalReferenceEnd': (end-timedelta(days=1)).date().isoformat(),
                'modelReferenceEnd': first_model.get('modelReferenceEnd'),
                'modelCounts': counts, 'fallbackCounts': fallback,
                'method': 'context_quantile_model_with_empirical_collection_guard',
                'message': ('시범 모델로 권장 재고를 계산하고 과거 수요와 재고 예측으로 수거량을 제한합니다. 성능 검증 중입니다.' if active else
                            '시범 모델을 사용할 수 없어 과거 수요 통계를 참고합니다. 성능 검증 중입니다.'),
                'limitations': ['experimental_model_not_proven_superior', 'observed_completed_trips_not_latent_demand',
                    'conservative_containing_half_hour_windows', 'historical_empirical_priority',
                    'historical_asos_and_live_grid_weather_differ'],
            })
        return result


_policy = None
_lock = threading.Lock()


def attach_demand(packet, model_result):
    global _policy
    try:
        with _lock:
            if _policy is None:
                from .demand_model_runtime import DemandModelRuntime
                _policy = DemandPolicy(model_engine=DemandModelRuntime())
        return _policy.apply(packet, model_result)
    except Exception:
        result = dict(model_result)
        result['stations'] = [dict(row, demand30=missing(30, 'profile_unavailable'),
                                   demand60=missing(60, 'profile_unavailable'))
                              for row in model_result.get('stations', [])]
        result['demandPolicy'] = {'status': 'unavailable',
                                  'message': '수요 통계를 불러올 수 없습니다.'}
        return result
