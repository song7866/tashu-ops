import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from shutil import copy2
from tempfile import TemporaryDirectory

import numpy as np
import pandas as pd

from modeling.required_stock_model import FEATURES, CONTEXT_NAMES, PRIOR_NAMES, WEATHER_MAP, prior_features, requirement_labels, recommend, runtime_features, required_window
from modeling.common import context_table, enrich_context


def source():
    n=400*48
    times=np.arange(n,dtype=np.int64)*1800
    return {"times":times,"slots":np.asarray((pd.to_datetime(times,unit="s").day_of_week*48)+np.arange(n)%48),
            "stations":pd.DataFrame({"station_id":["A"],"first_seen_seconds":[-1]}),
            "valid":np.ones((3,n),dtype=bool),
            "rent":np.zeros((1,n+2),dtype=np.int16),"ret":np.zeros((1,n+2),dtype=np.int16)}


class RequiredStockTests(unittest.TestCase):
    def test_peak_draw_rentals_before_returns(self):
        data=source();data["rent"][0,:3]=[3,6,2];data["ret"][0,:3]=[8,0,0]
        self.assertEqual(requirement_labels(data,30)[0,0],3)
        self.assertEqual(requirement_labels(data,60)[0,0],3)
        self.assertEqual(requirement_labels(data,90)[0,0],3)

    def test_training_prior_excludes_current_and_future_labels(self):
        data=source();labels=np.ones((1,len(data["times"])),dtype=np.int16)
        p=np.array([300*48],dtype=np.int32);s=np.array([0],dtype=np.int32)
        first=prior_features(data,labels,30,s,p)
        labels[:,p[0]:]=999
        second=prior_features(data,labels,30,s,p)
        np.testing.assert_allclose(first,second,equal_nan=True)
        self.assertEqual(first[0,0],1)

    def test_frozen_prior_excludes_validation_period(self):
        data=source();labels=np.ones((1,len(data["times"])),dtype=np.int16)
        cutoff=200*48;p=np.array([300*48],dtype=np.int32);s=np.array([0],dtype=np.int32)
        first=prior_features(data,labels,60,s,p,cutoff)
        labels[:,cutoff-1:]=888  # 60-min label at cutoff-1 has not ended by cutoff.
        second=prior_features(data,labels,60,s,p,cutoff)
        np.testing.assert_allclose(first,second,equal_nan=True)

    def test_missing_coverage_never_becomes_zero_history(self):
        data=source();labels=np.full((1,len(data["times"])),9,dtype=np.int16)
        data["valid"][:]=False
        prior=prior_features(data,labels,30,np.array([0]),np.array([300*48]))
        self.assertTrue(np.isnan(prior[0,0]))
        self.assertEqual(prior[0,4],0)

    def test_recommendation_is_nonnegative_and_ordered(self):
        a,b=recommend(np.array([-2,1.2,3]),np.array([-3,.8,2]))
        np.testing.assert_array_equal(a,[0,2,3]);np.testing.assert_array_equal(b,[0,2,3])

    def test_runtime_weather_future_or_unavailable_stays_missing(self):
        at=datetime(2026,11,18,10,tzinfo=timezone(timedelta(hours=9)))
        bundle={"priors":{"station_ids":["A"],"values":np.zeros((1,336,len(PRIOR_NAMES)))},"feature_columns":FEATURES}
        stations=[{"id":"A"}]
        weather={"status":"live","observedAt":(at-timedelta(hours=1)).isoformat(),"temperature":15,
                 "receivedAt":(at+timedelta(seconds=1)).isoformat()}
        actual=runtime_features(bundle,stations,at,weather,Path(__file__).resolve().parents[1])
        self.assertTrue(np.isnan(actual.ctx_temperature.iloc[0]))
        self.assertEqual(actual.ctx_temperature_missing.iloc[0],1)
        self.assertFalse(any("lag" in col for col in FEATURES))

    def test_runtime_context_matches_offline_boundary_features(self):
        project = Path(__file__).resolve().parents[1]
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        calendar = 'dataset/calendar/calendar_daily_2024_2026.csv'
        (root / calendar).parent.mkdir(parents=True)
        copy2(project / calendar, root / calendar)
        weather_file = root / 'dataset/weather/observations.csv'
        weather_file.parent.mkdir()
        pd.DataFrame({
            '일시': ['2025-11-18 15:00'], '기온(°C)': [12.5], '기온 QC플래그': [0],
            '강수량(mm)': [1.0], '강수량 QC플래그': [0], '풍속(m/s)': [2.0],
            '풍속 QC플래그': [0], '습도(%)': [65], '습도 QC플래그': [0],
            '적설(cm)': [0], '3시간신적설(cm)': [0],
        }).to_csv(weather_file, index=False, encoding='cp949')
        at=datetime(2025,11,18,16,tzinfo=timezone(timedelta(hours=9)))
        table,_=context_table(str(root))
        past=table.loc[table.available_at<=pd.Timestamp(at.replace(tzinfo=None))].iloc[-1]
        weather={"status":"live","observedAt":past.observed_at.tz_localize("Asia/Seoul").isoformat(),
                 "receivedAt":past.available_at.tz_localize("Asia/Seoul").isoformat()}
        weather.update({src:past["ctx_"+dest] for src,dest in WEATHER_MAP.items()})
        bundle={"priors":{"station_ids":["A"],"values":np.zeros((1,336,len(PRIOR_NAMES)))},"feature_columns":FEATURES}
        live=runtime_features(bundle,[{"id":"A"}],at,weather,root)
        offline=enrich_context(pd.DataFrame({"base_time":[pd.Timestamp(at.replace(tzinfo=None))]}),root)
        np.testing.assert_allclose(live[CONTEXT_NAMES].to_numpy(),offline[CONTEXT_NAMES].to_numpy(),equal_nan=True,rtol=1e-6)

    def test_containing_window_is_explicit(self):
        at=datetime(2026,11,18,17,12,tzinfo=timezone(timedelta(hours=9)))
        start,horizon=required_window(at,30)
        self.assertEqual((start.minute,horizon),(0,60))
        self.assertEqual(required_window(at,60)[1],90)


if __name__=="__main__":unittest.main()
