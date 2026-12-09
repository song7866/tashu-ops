"""Causal calendar and historical weather features for offline experiments."""
from functools import lru_cache
from pathlib import Path
import numpy as np
import pandas as pd


@lru_cache(maxsize=2)
def calendar_table(root):
    calendar = pd.read_csv(Path(root) / 'dataset/calendar/calendar_daily_2024_2026.csv')
    calendar['date'] = pd.to_datetime(calendar['date'])
    return calendar


@lru_cache(maxsize=2)
def context_table(root):
    root = Path(root)
    frames = []
    for path in sorted((root / 'dataset/weather').glob('*.csv')):
        frame = pd.read_csv(path, encoding='cp949')
        frames.append(frame)
    weather = pd.concat(frames, ignore_index=True)
    weather['observed_at'] = pd.to_datetime(weather['일시'])
    if weather.duplicated('observed_at').any():
        raise ValueError('Weather timestamps are not unique')
    fields = [('기온(°C)', 'temperature', '기온 QC플래그'),
              ('강수량(mm)', 'rain_mm', '강수량 QC플래그'),
              ('풍속(m/s)', 'wind_ms', '풍속 QC플래그'),
              ('습도(%)', 'humidity', '습도 QC플래그'),
              ('적설(cm)', 'snow_depth_cm', None),
              ('3시간신적설(cm)', 'snow_new3h_cm', None)]
    result = weather[['observed_at']].copy()
    for source, dest, qc in fields:
        values = pd.to_numeric(weather[source], errors='coerce')
        if qc:
            flags = pd.to_numeric(weather[qc], errors='coerce')
            values = values.mask(flags.isin([1, 9]))
        # An empty precipitation/snow field is not assumed to be zero.
        result['ctx_' + dest] = values.astype('float32')
        result['ctx_' + dest + '_missing'] = values.isna().astype('float32')
    # Offline assumption: observations available after one hour. No future weather.
    result['available_at'] = result['observed_at'] + pd.Timedelta(hours=1)
    return result.sort_values('available_at'), calendar_table(root)


def enrich_context(df, project_root, timecol='base_time'):
    weather, calendar = context_table(str(Path(project_root).resolve()))
    result = df.copy()
    result['_row_order'] = np.arange(len(result))
    result = pd.merge_asof(result.sort_values(timecol), weather,
                          left_on=timecol, right_on='available_at',
                          direction='backward', tolerance=pd.Timedelta(hours=2))
    result['ctx_weather_age_hours'] = ((result[timecol] - result['observed_at']).dt.total_seconds()/3600).astype('float32')
    result['date'] = result[timecol].dt.normalize()
    names = ['is_weekend', 'is_public_holiday', 'is_substitute_holiday',
             'is_temporary_holiday', 'is_election_day', 'is_labor_day',
             'is_day_off', 'is_day_before_day_off', 'is_day_after_day_off',
             'day_off_block_length', 'day_off_block_day']
    result = result.merge(calendar[['date'] + names].rename(columns={c:'ctx_' + c for c in names}), on='date', how='left', validate='many_to_one')
    if result['ctx_is_weekend'].isna().any():
        raise ValueError('Calendar coverage missing')
    hour = result[timecol].dt.hour + result[timecol].dt.minute/60
    weekday = result[timecol].dt.dayofweek
    result['ctx_hour_sin'] = np.sin(2*np.pi*hour/24)
    result['ctx_hour_cos'] = np.cos(2*np.pi*hour/24)
    result['ctx_weekday_sin'] = np.sin(2*np.pi*weekday/7)
    result['ctx_weekday_cos'] = np.cos(2*np.pi*weekday/7)
    result['ctx_month'] = result[timecol].dt.month
    result['ctx_weekday'] = weekday
    result['ctx_slot'] = result[timecol].dt.hour*2 + result[timecol].dt.minute//30
    for c in result:
        if c.startswith('ctx_'):
            result[c] = result[c].astype('float32')
    result = result.sort_values('_row_order').drop(columns=['_row_order','available_at','observed_at','date']).reset_index(drop=True)
    return result
