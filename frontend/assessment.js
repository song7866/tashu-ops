/* Inventory assessment: current rules, explicit assumptions, and server model outputs.
   Model values are consumed here; this module never invents a prediction. */
(function (root, factory) {
  'use strict';
  var api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  if (root) root.TashuAssessment = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';
  function integer(value, fallback, min, max, name) {
    var n = value === undefined ? fallback : value;
    if (!Number.isInteger(n) || n < min || n > max) throw new Error(name + ' 값을 확인하세요.');
    return n;
  }
  function validStation(station) {
    return station && typeof station.id === 'string' && station.id.trim() &&
      Number.isInteger(station.stock) && station.stock >= 0 && station.stock <= 100000 &&
      Number.isFinite(station.lat) && station.lat >= -90 && station.lat <= 90 &&
      Number.isFinite(station.lng) && station.lng >= -180 && station.lng <= 180;
  }
  function validDemand(profile, station, horizon) {
    if (!profile || (profile.status !== 'ready' && profile.status !== 'limited') || profile.horizonMinutes !== horizon) return false;
    if (!Number.isInteger(profile.targetStock) || profile.targetStock < 0 || profile.targetStock > 100000 ||
        !Number.isInteger(profile.replenish) || profile.replenish !== Math.max(0, profile.targetStock - station.stock) ||
        !Number.isInteger(profile.collectable) || profile.collectable < 0 || profile.collectable > Math.max(0, station.stock - profile.targetStock) ||
        !Number.isInteger(profile.sampleCount) || profile.sampleCount < 1 ||
        typeof profile.source !== 'string' || !profile.source.trim()) return false;
    var fields = ['expectedRentals', 'expectedReturns', 'priorityScore', 'unservedBefore', 'unservedAfter'];
    if (!fields.every(function (name) { return Number.isFinite(profile[name]) && profile[name] >= 0; })) return false;
    return profile.unservedAfter <= profile.unservedBefore + 0.000001;
  }
  function evaluate(stations, settings) {
    if (!Array.isArray(stations)) throw new Error('대여소 목록이 필요합니다.');
    settings = settings || {};
    var mode = settings.mode === undefined ? 'rules' : settings.mode;
    if (mode !== 'rules' && mode !== 'manual' && mode !== 'model' && mode !== 'demand') throw new Error('지원하지 않는 평가 방식입니다.');
    var threshold = mode === 'demand' ? null : integer(settings.shortageThreshold, 3, 0, 200, '부족 판단 기준');
    var target = mode === 'demand' ? null : integer(settings.targetStock, 6, 0, 200, '목표 재고');
    var reserve = mode === 'demand' ? null : integer(settings.reserveStock, 3, 0, 200, '공급지 최소 재고');
    var horizon = settings.horizonMinutes === undefined ? 30 : settings.horizonMinutes;
    var includeRiskAlerts = settings.includeRiskAlerts === true;
    if ((mode === 'model' || mode === 'demand') && horizon !== 30 && horizon !== 60) throw new Error('예측 시점은 30분 또는 60분이어야 합니다.');
    var district = settings.district === undefined ? '전체 지역' : settings.district;
    if (typeof district !== 'string' || !district.trim()) throw new Error('지역 값을 확인하세요.');
    var warnings = [], byId = Object.create(null), seen = Object.create(null), skipped = 0;
    if (mode === 'model' && includeRiskAlerts && threshold !== 3) warnings.push('새 부족 경보 모델의 기준은 3대 이하입니다. 현재 설정에서는 재고 예측 기준만 적용합니다.');
    var valid = stations.filter(function (station) {
      if (station && typeof station.id === 'string' && station.id.trim()) {
        if (seen[station.id]) throw new Error('대여소 ID가 중복되었습니다: ' + station.id);
        seen[station.id] = true;
      }
      if (!validStation(station)) { skipped += 1; return false; }
      byId[station.id] = station;
      return true;
    });
    if (skipped) warnings.push('재고 또는 좌표가 유효하지 않은 대여소 ' + skipped + '개를 평가에서 제외했습니다.');
    var regional = valid.filter(function (station) { return district === '전체 지역' || station.district === district; });
    if (district !== '전체 지역' && !regional.length) warnings.push('선택한 지역에 평가 가능한 대여소가 없습니다.');
    var rows = [], missingForecasts = 0, forecastCount = 0, warmingForecasts = 0;
    var demandCount = 0, missingDemand = 0, limitedDemand = 0, collectableCount = 0, totalCollectable = 0, modelDemandCount = 0, fallbackDemandCount = 0;
    function row(station, baseline, targetStock, deadline, source) {
      var required = Math.ceil(Math.max(0, targetStock - baseline));
      if (!required) return;
      rows.push({
        stationId: station.id, name: String(station.name || station.id), district: String(station.district || '미분류'),
        lat: station.lat, lng: station.lng, actualStock: station.stock, baselineStock: baseline,
        targetStock: targetStock, required: required, deadlineMinutes: deadline, source: source,
        modelStatus: source.indexOf('model-') === 0 ? String(station.modelStatus || 'ready') : null,
        forecastSource: source.indexOf('model-') === 0 ? String(station.forecastSource || '학습 모델') : null,
        riskScore: source.indexOf('model-') === 0 && Number.isFinite(station['risk' + horizon]) &&
          station['risk' + horizon] >= 0 && station['risk' + horizon] <= 1 ? station['risk' + horizon] : null,
        priority: baseline === 0 && deadline === 0 ? '긴급' : baseline <= threshold ? '주의' : '보충',
        selected: false
      });
    }
    if (mode === 'demand') {
      regional.forEach(function (station) {
        var profile = station['demand' + horizon];
        if (!validDemand(profile, station, horizon)) { missingDemand += 1; return; }
        demandCount += 1;
        if (profile.targetSource === 'model') modelDemandCount += 1;
        if (profile.targetSource === 'historical_fallback') fallbackDemandCount += 1;
        if (profile.status === 'limited') limitedDemand += 1;
        if (profile.collectable > 0) { collectableCount += 1; totalCollectable += profile.collectable; }
        var required = Math.max(0, profile.targetStock - station.stock);
        if (!required) return;
        rows.push({
          stationId: station.id, name: String(station.name || station.id), district: String(station.district || '미분류'),
          lat: station.lat, lng: station.lng, actualStock: station.stock, baselineStock: station.stock,
          targetStock: profile.targetStock, required: required, deadlineMinutes: horizon, source: 'demand-profile',
          demandStatus: profile.status, demandSource: profile.source, sampleCount: profile.sampleCount,
          targetSource: profile.targetSource, modelFamily: profile.modelFamily, modelVersion: profile.modelVersion,
          expectedRentals: profile.expectedRentals, expectedReturns: profile.expectedReturns,
          unservedBefore: profile.unservedBefore, unservedAfter: profile.unservedAfter,
          priorityScore: profile.priorityScore, collectable: profile.collectable,
          priority: '수요', selected: false
        });
      });
      if (missingDemand) warnings.push('수요 근거를 확인할 수 없는 대여소 ' + missingDemand + '곳은 자동 보충·수거 판단에서 제외했습니다.');
      if (limitedDemand) warnings.push('과거 수요 자료가 제한적인 대여소 ' + limitedDemand + '곳이 포함되어 있습니다.');
    } else if (mode === 'rules') {
      regional.forEach(function (station) {
        if (station.stock <= threshold) row(station, station.stock, target, 0, 'current-rule');
      });
    } else if (mode === 'model') {
      regional.forEach(function (station) {
        // A current shortage remains urgent even if future inference is unavailable.
        if (station.stock <= threshold) {
          row(station, station.stock, target, 0, 'current-rule');
          return;
        }
        var forecast = station['forecast' + horizon];
        if (!Number.isFinite(forecast) || forecast < 0 || forecast > 100000 || station.modelStatus === 'unavailable') {
          missingForecasts += 1;
          return;
        }
        forecastCount += 1;
        if (station.modelStatus === 'warming_up') warmingForecasts += 1;
        if (forecast <= threshold) row(station, forecast, target, horizon, 'model-forecast');
        else if (includeRiskAlerts && threshold === 3 && station['riskAlert' + horizon] === true) {
          row(station, forecast, target, horizon, 'model-risk-alert');
        }
      });
      if (missingForecasts) warnings.push('예측값을 확인할 수 없는 대여소 ' + missingForecasts + '개는 미래 부족 평가에서 제외했습니다. 현재 부족은 별도로 포함합니다.');
      if (warmingForecasts) warnings.push('과거 재고를 수집 중인 대여소 ' + warmingForecasts + '개의 예측이 포함되어 있습니다.');
    } else {
      if (!Array.isArray(settings.demands)) throw new Error('직접 설정한 부족 대상 목록이 필요합니다.');
      var demandIds = Object.create(null);
      settings.demands.forEach(function (demand) {
        if (!demand || typeof demand.stationId !== 'string' || !demand.stationId.trim()) throw new Error('부족 대상 대여소 ID를 확인하세요.');
        if (demandIds[demand.stationId]) throw new Error('부족 대상 대여소가 중복되었습니다.');
        demandIds[demand.stationId] = true;
        var baseline = integer(demand.baselineStock, undefined, 0, 100000, '가정 재고');
        var itemTarget = integer(demand.targetStock, target, 0, 200, '대상 목표 재고');
        var deadline = integer(demand.deadlineMinutes, 0, 0, 1440, '공급 목표 시간');
        var station = byId[demand.stationId];
        if (!station) { warnings.push('실제 재고와 좌표를 확인할 수 없는 대상 ' + demand.stationId + '를 제외했습니다.'); return; }
        if (district !== '전체 지역' && station.district !== district) return;
        row(station, baseline, itemTarget, deadline, 'manual-assumption');
      });
    }
    rows.sort(function (a, b) {
      if (mode === 'demand') return b.priorityScore - a.priorityScore ||
        (b.unservedBefore - b.unservedAfter) - (a.unservedBefore - a.unservedAfter) ||
        b.required - a.required || a.stationId.localeCompare(b.stationId);
      return a.deadlineMinutes - b.deadlineMinutes || a.baselineStock - b.baselineStock || b.required - a.required || a.stationId.localeCompare(b.stationId);
    });
    return {
      mode: mode,
      sourceLabel: mode === 'demand' ? (modelDemandCount ? '시범 수요 모델 · ' : '과거 요일·시간대 수요 · ') + horizon + '분 기준' : mode === 'rules' ? '현재 재고 · 운영자 설정 규칙' : mode === 'model' ?
        '학습 모델 · ' + horizon + '분 뒤 재고 예측 (현재 부족 포함)' : '직접 설정한 재고 가정 · 모델 예측 아님',
      rows: rows,
      summary: {
        count: rows.length, affectedCount: rows.length, totalRequired: rows.reduce(function (n, item) { return n + item.required; }, 0),
        zeroCount: rows.filter(function (item) { return item.baselineStock === 0; }).length,
        urgentCount: rows.filter(function (item) { return item.priority === '긴급'; }).length,
        stationCount: stations.length, evaluatedCount: regional.length, skippedCount: skipped,
        forecastCount: forecastCount, missingForecastCount: missingForecasts,
        demandCount: demandCount, missingDemandCount: missingDemand, limitedDemandCount: limitedDemand,
        collectableCount: collectableCount, totalCollectable: totalCollectable,
        modelDemandCount: modelDemandCount, fallbackDemandCount: fallbackDemandCount
      },
      settings: mode === 'demand' ? {mode:mode,district:district,horizonMinutes:horizon} :
        Object.assign({mode:mode,district:district,shortageThreshold:threshold,targetStock:target,reserveStock:reserve},
          mode === 'model' ? {horizonMinutes:horizon,includeRiskAlerts:includeRiskAlerts} : {}),
      warnings: warnings
    };
  }
  return {evaluate: evaluate};
}));
