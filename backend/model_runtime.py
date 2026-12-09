"""Local, read-only model inference and a persistent receipt-time stock history."""
import csv
import json
import math
import threading
from datetime import datetime, timedelta, timezone

from .live_archive import StockHistory
from .paths import ROOT

KST = timezone(timedelta(hours=9))
MODEL_VERSION = 'stock-residual-v2+shortage-v2'
LAGS = (30, 60, 90, 120)


class ModelRuntime:
    def __init__(self, history=None):
        self.history = history or StockHistory()
        self.lock = threading.Lock()
        self.artifacts = None
        self.cache = None
        self.last_error = None

    def load(self):
        if self.artifacts is not None:
            return
        import joblib
        artifacts = {}
        for horizon in (30,60):
            base=ROOT/'modeling/runs/improvement_v2'
            stock=joblib.load(base/'stock'/f'y_stock{horizon}'/'selected.joblib')
            risk=joblib.load(base/'shortage'/f'new_shortage_{horizon}m'/'selected.joblib')
            if stock.get('target')!=f'y_stock{horizon}' or risk.get('horizon_minutes')!=horizon:
                raise ValueError('Model artifact target mismatch')
            artifacts[horizon]=(stock,risk)
        self.artifacts=artifacts

    def features(self, packet, epoch, samples, weather):
        import numpy as np
        import pandas as pd
        from modeling.stock_features import inventory_features
        current_time=pd.Timestamp(datetime.fromtimestamp(epoch,KST).replace(tzinfo=None))
        records=[]
        for station in packet['stations']:
            records.append({'station_id':station['id'],'base_time':current_time,'stock_now':station['stock']})
            for lag,sample in samples.items():
                if sample and station['id'] in sample[1]:
                    records.append({'station_id':station['id'],'base_time':current_time-pd.Timedelta(minutes=lag),
                                    'stock_now':sample[1][station['id']]})
        frame=inventory_features(pd.DataFrame(records))
        frame=frame[frame.base_time==current_time].copy().set_index('station_id')
        # Reuse the exact training inventory feature implementation. Each lag
        # represents the nearest past live receipt (up to 120 seconds early).
        for station in packet['stations']:
            frame.loc[station['id'],'stock_latitude']=station['lat']
            frame.loc[station['id'],'stock_longitude']=station['lng']
        dt=datetime.fromtimestamp(epoch,KST)
        hour=dt.hour+dt.minute/60
        values={'ctx_hour_sin':math.sin(2*math.pi*hour/24),'ctx_hour_cos':math.cos(2*math.pi*hour/24),
                'ctx_weekday_sin':math.sin(2*math.pi*dt.weekday()/7),'ctx_weekday_cos':math.cos(2*math.pi*dt.weekday()/7),
                'ctx_weekday':dt.weekday(),'ctx_slot':dt.hour*2+dt.minute//30,'ctx_month':dt.month}
        mapping={'temperature':'temperature','rainMm':'rain_mm','windMs':'wind_ms','humidity':'humidity',
                 'snowDepthCm':'snow_depth_cm','snowNew3hCm':'snow_new3h_cm'}
        observed=None
        try:observed=datetime.fromisoformat(weather.get('observedAt') or '')
        except (TypeError,ValueError):pass
        usable=(weather.get('status')=='live' and observed is not None and observed.tzinfo is not None
                and 3600 <= epoch-observed.timestamp() <= 3*3600)
        for source,dest in mapping.items():
            value=weather.get(source) if usable else None
            ok=isinstance(value,(int,float)) and math.isfinite(value)
            values['ctx_'+dest]=float(value) if ok else np.nan
            values['ctx_'+dest+'_missing']=0.0 if ok else 1.0
        values['ctx_weather_age_hours']=(epoch-observed.timestamp())/3600 if usable else np.nan
        with (ROOT/'dataset/calendar/calendar_daily_2024_2026.csv').open(encoding='utf-8-sig') as stream:
            calendar=next((r for r in csv.DictReader(stream) if r['date']==dt.date().isoformat()),None)
        for name in ('is_weekend','is_public_holiday','is_substitute_holiday','is_temporary_holiday',
                     'is_election_day','is_labor_day','is_day_off','is_day_before_day_off',
                     'is_day_after_day_off','day_off_block_length','day_off_block_day'):
            raw=calendar.get(name) if calendar else None
            values['ctx_'+name]=float(raw) if raw not in (None,'') else np.nan
        for name,value in values.items():frame[name]=value
        return frame.reset_index(),usable,calendar is not None

    def predict(self, packet, weather=None, now=None):
        from .weather_client import current_weather
        with self.lock:
            epoch=self.history.append(packet)
            clock_supplied = now is not None
            now=now or datetime.now(timezone.utc)
            age=now.timestamp()-epoch
            if age>180 or age < -30:
                return self.unavailable(packet,'재고 수신 시각이 오래되어 새 예측을 만들지 않았습니다.')
            if weather is None:
                candidate = current_weather()
                self.history.append_weather(candidate)
                available_at = now.timestamp() if clock_supplied else datetime.now(timezone.utc).timestamp()
                weather = self.history.weather_at(epoch, available_at=available_at)
                if weather is None:
                    weather = {'status': 'unavailable', 'observedAt': None,
                               'message': '예측 시점에 사용할 수 있는 보관 날씨가 없습니다.'}
            key=(packet['receivedAt'],weather.get('observedAt'),weather.get('status'))
            if self.cache and self.cache[0]==key:return self.cache[1]
            samples,first=self.history.lag_samples(epoch)
            warnings=[]
            try:
                self.load()
                import numpy as np
                from threadpoolctl import threadpool_limits
                frame,weather_ok,calendar_ok=self.features(packet,epoch,samples,weather)
                if not weather_ok:warnings.append('날씨를 사용할 수 없어 해당 입력을 결측값으로 처리했습니다.')
                if not calendar_ok:warnings.append('이 날짜의 공휴일 정보가 없습니다.')
                output={}
                with threadpool_limits(limits=2):
                    for horizon,(stock,risk) in self.artifacts.items():
                        x=frame[stock['feature_columns']].to_numpy(dtype='float32')
                        forecast=np.maximum(0,frame.stock_now.to_numpy()+stock['alpha']*stock['model'].predict(x))
                        score=np.full(len(frame),np.nan)
                        eligible=frame.stock_now.to_numpy()>3
                        if eligible.any():
                            xr=frame.loc[eligible,risk['feature_columns']].to_numpy(dtype='float32')
                            score[eligible]=risk['model'].predict_proba(xr)[:,1]
                        output[horizon]=(forecast,score)
                rows=[]
                for i,row in frame.iterrows():
                    slots=sum(samples[lag] is not None and row.station_id in samples[lag][1] for lag in LAGS)
                    item={'id':row.station_id,'stockNow':int(row.stock_now),'historySlots':slots,'modelStatus':'ready' if slots==4 else 'warming_up',
                          'forecastSource':'residual_hgb','asOf':packet['receivedAt']}
                    for h,(forecast,score) in output.items():
                        item['forecast'+str(h)]=float(forecast[i])
                        item['risk'+str(h)]=float(score[i]) if np.isfinite(score[i]) else None
                        item['riskAlert'+str(h)]=bool(np.isfinite(score[i]) and score[i]>=self.artifacts[h][1]['threshold'])
                    rows.append(item)
                available=sum(sample is not None for sample in samples.values())
                status='warming_up' if any(r['historySlots']<4 for r in rows) else 'ready'
                if not weather_ok or not calendar_ok:status='degraded'
                if available<4:warnings.append('과거 재고 이력을 수집 중입니다. 초기 예측으로 확인하세요.')
                result={'status':status,'mode':'live','generatedAt':datetime.now(timezone.utc).isoformat(),
                        'asOf':packet['receivedAt'],'modelVersion':MODEL_VERSION,'weather':weather,
                        'history':{'availableSlots':available,'totalSlots':4,'firstCollectedAt':datetime.fromtimestamp(first,timezone.utc).isoformat() if first else None,
                                   'lagToleranceSeconds':120,'timeBasis':'server_received_at'},
                        'warnings':warnings,'stations':rows,
                        'riskMeaning':'현재 3대 초과인 대여소의 미래 3대 이하 여부를 위한 비보정 점수',
                        'tripModelStatus':'unavailable_live_event_history',
                        'tripModelMessage':'대여·반납 건수 모델은 실시간 대여·반납 이력 연결 후 활성화됩니다.'}
                self.last_error=None;self.cache=(key,result)
                return result
            except Exception:
                # Never expose artifact paths, values or secrets through failures.
                self.last_error='모델 또는 입력 데이터를 확인할 수 없습니다.'
                return self.unavailable(packet,self.last_error,weather)

    def unavailable(self, packet, message, weather=None):
        return {'status':'degraded','mode':'live','generatedAt':datetime.now(timezone.utc).isoformat(),
                'asOf':packet.get('receivedAt'),'modelVersion':MODEL_VERSION,'weather':weather or {},
                'history':{'availableSlots':0,'totalSlots':4},'warnings':[message],
                'stations':[{'id':s['id'],'stockNow':s['stock'],'asOf':packet.get('receivedAt'),
                             'forecast30':None,'forecast60':None,'risk30':None,'risk60':None,
                             'modelStatus':'unavailable','historySlots':0} for s in packet['stations']]}


_runtime=None
_runtime_lock=threading.Lock()
_collector=None
_collector_lock=threading.Lock()


def runtime():
    global _runtime
    with _runtime_lock:
        if _runtime is None:_runtime=ModelRuntime()
    return _runtime


def predictions():
    from .api_client import stations
    from .demand_policy import attach_demand
    packet = stations()
    return attach_demand(packet, runtime().predict(packet))


def start_collector():
    """Capture both sources without a browser; keep observations permanently."""
    global _collector
    with _collector_lock:
        if _collector is None:
            from .live_collector import LiveCollector
            from .weather_client import current_weather
            from .api_client import stations
            history = runtime().history
            def export_mature_gt():
                from modeling.build_live_ground_truth import build_live_ground_truth
                today = datetime.now(KST).date()
                return build_live_ground_truth(source=history.path,
                    start=(today-timedelta(days=1)).isoformat(),
                    end=(today+timedelta(days=1)).isoformat())
            _collector = LiveCollector(history, stations, current_weather, gt_export=export_mature_gt)
        return _collector.start()


def stop_collector():
    if _collector is not None:
        _collector.stop()


def collection_status():
    if _collector is not None:
        return _collector.status()
    return {'status': 'not_started', 'running': False}
