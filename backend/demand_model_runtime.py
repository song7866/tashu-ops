"""Read-only, batched inference for the midterm's experimental demand model.

The model uses an aligned historical window, while weather availability is
checked against the actual decision time. No timestamp is rewritten to make a
late observation appear available earlier. Historical weather CSVs are not
required to serve this model; only the packaged calendar and trained priors are.
"""
from __future__ import annotations

import csv
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import threading

import joblib
import numpy as np
import pandas as pd
from threadpoolctl import threadpool_limits

from modeling.required_stock_model import (
    CALENDAR_NAMES, FEATURES, KST, PRIOR_NAMES, WEATHER_MAP, recommend, required_window,
)

from .paths import ROOT

MODEL_VERSION = 'required-stock-context-v1'


def _aware(value):
    try:
        parsed = datetime.fromisoformat(value) if isinstance(value, str) else value
    except (TypeError, ValueError):
        return None
    return parsed if isinstance(parsed, datetime) and parsed.tzinfo is not None else None


def known_weather(weather, anchor, decision_time):
    weather = weather if isinstance(weather, dict) else {}
    observed = _aware(weather.get('observedAt'))
    received = _aware(weather.get('receivedAt') or weather.get('availableAt'))
    available = _aware(weather.get('availableAt'))
    model_available = _aware(weather.get('modelAvailableAt'))
    age = (anchor-observed).total_seconds()/3600 if observed is not None else None
    usable = (weather.get('status') == 'live' and observed is not None and
              received is not None and received <= decision_time and
              (available is None or available <= decision_time) and
              age is not None and 1 <= age <= 3 and
              (model_available is None or model_available <= decision_time))
    return bool(usable), age


class DemandModelRuntime:
    def __init__(self, root=ROOT, bundles=None):
        self.root = Path(root)
        self.bundles = {} if bundles is None else dict(bundles)
        self._calendar = None
        self._lock = threading.Lock()
        self._cache = None

    def _load(self, horizon):
        if horizon not in self.bundles:
            path = self.root/'modeling/runs/required_stock_v1'/f'h{horizon}'/'selected.joblib'
            bundle = joblib.load(path)
            self.bundles[horizon] = bundle
        bundle = self.bundles[horizon]
        priors = bundle.get('priors', {})
        values = np.asarray(priors.get('values'))
        ids = priors.get('station_ids', [])
        if (bundle.get('version') != MODEL_VERSION or bundle.get('horizon_minutes') != horizon or
                bundle.get('feature_columns') != FEATURES or
                values.shape != (len(ids), 336, len(PRIOR_NAMES)) or len(set(ids)) != len(ids) or
                set(bundle.get('models', {})) != {'0.8', '0.9'}):
            raise ValueError('Demand model contract mismatch')
        return bundle

    def _calendar_rows(self):
        if self._calendar is None:
            with (self.root/'dataset/calendar/calendar_daily_2024_2026.csv').open(encoding='utf-8-sig') as stream:
                self._calendar = {row['date']: row for row in csv.DictReader(stream)}
        return self._calendar

    def features(self, bundle, stations, anchor, weather, decision_time):
        """Numerically identical to training's builder at an aligned boundary."""
        at = anchor.astimezone(KST)
        slot = at.weekday()*48+at.hour*2+at.minute//30
        calendar = self._calendar_rows().get(at.date().isoformat())
        if calendar is None:
            raise ValueError('Calendar unavailable for decision date')
        ids = {station_id: index for index, station_id in enumerate(bundle['priors']['station_ids'])}
        usable, age = known_weather(weather, anchor, decision_time)
        rows = []
        for station in stations:
            sid = ids.get(str(station['id']))
            prior = bundle['priors']['values'][sid, slot] if sid is not None else np.full(len(PRIOR_NAMES), np.nan)
            row = dict(zip(PRIOR_NAMES, prior))
            for source, dest in WEATHER_MAP.items():
                value = weather.get(source) if usable else None
                ok = isinstance(value, (int, float, np.number)) and not isinstance(value, bool) and np.isfinite(value)
                row['ctx_'+dest] = float(value) if ok else np.nan
                row['ctx_'+dest+'_missing'] = 0.0 if ok else 1.0
            row['ctx_weather_age_hours'] = age if usable else np.nan
            for name in CALENDAR_NAMES:
                value = calendar.get(name)
                row['ctx_'+name] = float(value) if value not in (None, '') else np.nan
            hour = at.hour+at.minute/60
            row.update(ctx_hour_sin=np.sin(2*np.pi*hour/24), ctx_hour_cos=np.cos(2*np.pi*hour/24),
                       ctx_weekday_sin=np.sin(2*np.pi*at.weekday()/7), ctx_weekday_cos=np.cos(2*np.pi*at.weekday()/7),
                       ctx_month=at.month, ctx_weekday=at.weekday(), ctx_slot=slot % 48)
            rows.append(row)
        return pd.DataFrame(rows, columns=bundle['feature_columns']).astype(np.float32), usable

    def predict_batch(self, stations, when, weather=None, decision_time=None):
        when = _aware(when)
        decision_time = _aware(decision_time) if decision_time is not None else datetime.now(timezone.utc)
        if when is None or decision_time is None:
            raise ValueError('Aware prediction and decision times are required')
        weather = weather if isinstance(weather, dict) else {}
        # Include the availability decision in the key: an observation received
        # after one decision can become eligible for a later decision.
        anchors = [required_window(when, h)[0] for h in (30, 60)]
        eligibility = tuple(known_weather(weather, a, decision_time)[0] for a in anchors)
        weather_key = json.dumps({k: weather.get(k) for k in [
            'status', 'observedAt', 'receivedAt', 'availableAt', 'modelAvailableAt', *WEATHER_MAP,
        ]}, sort_keys=True, default=str)
        cache_key = (when.isoformat(), tuple((str(s['id']), s.get('stock')) for s in stations), weather_key, eligibility)
        with self._lock:
            if self._cache is not None and self._cache[0] == cache_key:
                return self._cache[1]
            result = {'modelVersion': MODEL_VERSION, 'status': 'ready', 'recommendations': {},
                      'decisionAt': decision_time.isoformat(), 'errors': {}}
            for requested in (30, 60):
                anchor, horizon = required_window(when, requested)
                predictions = {}
                try:
                    bundle = self._load(horizon)
                    if stations:
                        frame, weather_used = self.features(bundle, stations, anchor, weather, decision_time)
                        with threadpool_limits(limits=2):
                            raw80 = np.asarray(bundle['models']['0.8'].predict(frame))
                            raw90 = np.asarray(bundle['models']['0.9'].predict(frame))
                        if raw80.shape != (len(stations),) or raw90.shape != (len(stations),) or not np.isfinite(raw80).all() or not np.isfinite(raw90).all():
                            raise ValueError('Invalid model output')
                        targets, reserves = recommend(raw80, raw90)
                        if (targets > 100000).any() or (reserves > 100000).any():
                            raise ValueError('Model output outside inventory range')
                        prior = bundle['priors']
                        known = {str(sid) for i, sid in enumerate(prior['station_ids'])
                                 if np.isfinite(prior['values'][i, :, 6]).any()}
                        cutoff = str(bundle['train_end_exclusive'])
                        reference = (datetime.fromisoformat(cutoff)-timedelta(days=1)).date().isoformat()
                        for station, target, reserve in zip(stations, targets, reserves):
                            sid = str(station['id'])
                            predictions[sid] = {
                                'status': 'ready' if sid in known else 'unavailable',
                                'reason': None if sid in known else 'station_not_in_model_history',
                                'targetStock': int(target) if sid in known else None,
                                'retainStock': int(reserve) if sid in known else None,
                                'modelFamily': bundle['family'], 'modelVersion': MODEL_VERSION,
                                'modelTrainEnd': cutoff, 'modelReferenceEnd': reference,
                                'modelWindowMinutes': horizon, 'modelWindowStart': anchor.isoformat(),
                                'modelWindowEnd': (anchor+timedelta(minutes=horizon)).isoformat(),
                                'featureAvailableAt': decision_time.isoformat(), 'weatherUsed': weather_used,
                                'weatherObservedAt': weather.get('observedAt') if weather_used else None,
                                'weatherReceivedAt': weather.get('receivedAt') if weather_used else None,
                            }
                except Exception:
                    result['status'] = 'degraded'
                    result['errors'][str(requested)] = 'model_unavailable'
                result['recommendations'][requested] = predictions
            self._cache = (cache_key, result)
            return result
