/* Vehicle planning from assessed demand and current inventory. No network requests. */
(function (root, factory) {
  'use strict';
  var api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  if (root) root.TashuPlanner = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';
  var EPSILON = 0.000001;
  function round(value) { return Math.round(value * 100) / 100; }
  function number(value, name, fallback, min, max, integer) {
    var n = value === undefined ? fallback : value;
    if (typeof n !== 'number' || !Number.isFinite(n) || n < min || n > max || (integer && !Number.isInteger(n))) {
      throw new Error(name + ' 값이 올바르지 않습니다.');
    }
    return n;
  }
  function distanceKm(a, b) {
    var radians = Math.PI / 180;
    var lat1 = a.lat * radians, lat2 = b.lat * radians;
    var dLat = (b.lat - a.lat) * radians, dLng = (b.lng - a.lng) * radians;
    var h = Math.sin(dLat / 2) * Math.sin(dLat / 2) + Math.cos(lat1) * Math.cos(lat2) * Math.sin(dLng / 2) * Math.sin(dLng / 2);
    return 6371 * 2 * Math.atan2(Math.sqrt(h), Math.sqrt(Math.max(0, 1 - h)));
  }
  function plan(input) {
    if (!input || !Array.isArray(input.stations) || !input.stations.length || !Array.isArray(input.demands)) {
      throw new Error('대여소와 부족 대상 목록이 필요합니다.');
    }
    var opts = input.options || {};
    if (opts.dynamicDemand !== undefined && typeof opts.dynamicDemand !== 'boolean') throw new Error('수요 기반 계획 설정이 올바르지 않습니다.');
    var options = {
      capacity: number(opts.capacity, '차량 적재 한도', 20, 1, 200, true),
      initialLoad: number(opts.initialLoad, '시작 적재량', 10, 0, 200, true),
      targetStock: number(opts.targetStock, '목표 재고', 5, 0, 200, true),
      reserveStock: number(opts.reserveStock, '공급지 최소 재고', 3, 0, 200, true),
      serviceMinutes: number(opts.serviceMinutes, '상하차 시간', 2, 0, 60, false),
      speedKmh: number(opts.speedKmh, '평균 차량 속도', 22, 1, 150, false),
      distanceFactor: number(opts.distanceFactor, '거리 보정 배수', 1.3, 1, 3, false),
      dynamicDemand: opts.dynamicDemand === true,
      horizonMinutes: number(opts.horizonMinutes, '수요 판단 시간', 30, 30, 60, true)
    };
    if (options.horizonMinutes !== 30 && options.horizonMinutes !== 60) throw new Error('수요 판단 시간은 30분 또는 60분이어야 합니다.');
    if (options.initialLoad > options.capacity) throw new Error('시작 적재량이 차량 적재 한도를 초과합니다.');
    var byId = Object.create(null);
    var stations = input.stations.map(function (s) {
      if (!s || typeof s.id !== 'string' || !s.id.trim() || byId[s.id]) throw new Error('대여소 ID가 없거나 중복되었습니다.');
      var item = {
        id: s.id, name: String(s.name || s.id),
        lat: number(s.lat, '대여소 위도', undefined, -90, 90, false),
        lng: number(s.lng, '대여소 경도', undefined, -180, 180, false),
        stock: number(s.stock, '대여소 재고', undefined, 0, 100000, true)
      };
      if (options.dynamicDemand) {
        var demand = s['demand' + options.horizonMinutes];
        // A missing, stale-horizon, or malformed demand profile never makes a
        // station into a donor merely because its current inventory is high.
        var usable = demand && (demand.status === 'ready' || demand.status === 'limited') &&
          demand.horizonMinutes === options.horizonMinutes &&
          Number.isInteger(demand.targetStock) && demand.targetStock >= 0 && demand.targetStock <= 100000 &&
          Number.isInteger(demand.collectable) && demand.collectable >= 0 && demand.collectable <= 100000 &&
          (demand.retainStock === undefined || (Number.isInteger(demand.retainStock) &&
            demand.retainStock >= demand.targetStock && demand.retainStock <= 100000));
        item.demandTargetStock = usable ? demand.targetStock : null;
        item.demandRetainStock = usable ? (demand.retainStock === undefined ? demand.targetStock : demand.retainStock) : null;
        item.collectableBudget = usable ? Math.min(demand.collectable, Math.max(0, item.stock - item.demandRetainStock)) : 0;
        item.demandStatus = usable ? demand.status : 'unavailable';
      }
      byId[item.id] = item;
      return item;
    });
    var targetIds = Object.create(null);
    var tasks = input.demands.map(function (d, index) {
      if (!d || !byId[d.stationId] || targetIds[d.stationId]) throw new Error('부족 대상 대여소 ID가 없거나 중복되었습니다.');
      targetIds[d.stationId] = true;
      var station = byId[d.stationId];
      if (options.dynamicDemand && d.targetStock === undefined) throw new Error('수요 기반 목표 재고가 필요합니다.');
      var baseline = options.dynamicDemand || d.predictedStock === undefined || d.predictedStock === null ? station.stock : number(d.predictedStock, '예상 재고', undefined, 0, 100000, false);
      var target = number(d.targetStock, '대상 목표 재고', options.targetStock, 0, options.dynamicDemand ? 100000 : 200, true);
      var priorityScore = number(d.priorityScore, '수요 우선순위', 0, 0, 1000000, false);
      return {
        stationId: station.id, station: station, deadlineMinutes: number(d.deadlineMinutes, '도착 목표 시간', 30, 0, 1440, false),
        targetStock: target, baselineStock: baseline, required: Math.ceil(Math.max(0, target - baseline)), delivered: 0,
        priorityScore: priorityScore, inputIndex: index, assumedPrediction: !options.dynamicDemand && d.predictedStock !== undefined && d.predictedStock !== null
      };
    }).sort(function (a, b) { return a.deadlineMinutes - b.deadlineMinutes || b.priorityScore - a.priorityScore || a.inputIndex - b.inputIndex; });
    var startId = opts.startStationId;
    if (!startId) {
      var daejeon = stations.find(function (s) { return s.name.indexOf('대전역') !== -1; });
      startId = daejeon ? daejeon.id : (tasks.length ? tasks[0].stationId : stations[0].id);
    }
    if (!byId[startId]) throw new Error('차량 출발 대여소를 찾을 수 없습니다.');
    options.startStationId = startId;
    var remainingStock = Object.create(null), removedStock = Object.create(null);
    stations.forEach(function (s) { remainingStock[s.id] = s.stock; removedStock[s.id] = 0; });
    var here = byId[startId], load = options.initialLoad, time = 0, totalDistance = 0;
    var steps = [], segments = [], warnings = [], unserved = [];
    var lateIds = Object.create(null), pickedUp = 0, delivered = 0;
    function travel(a, b) { return distanceKm(a, b) * options.distanceFactor; }
    function availableToCollect(station) {
      if (!options.dynamicDemand) return Math.max(0, remainingStock[station.id] - options.reserveStock);
      if (station.demandRetainStock === null) return 0;
      return Math.max(0, Math.min(station.collectableBudget - removedStock[station.id],
        remainingStock[station.id] - station.demandRetainStock));
    }
    function addStep(station, type, bikes, task) {
      var segmentDistance = travel(here, station);
      var travelMinutes = segmentDistance / options.speedKmh * 60;
      var arrival = time + travelMinutes;
      if (type !== 'start') {
        segments.push({fromStationId: here.id, toStationId: station.id, distanceKm: round(segmentDistance), durationMinutes: round(travelMinutes), estimated: true});
        totalDistance += segmentDistance;
      }
      if (type === 'pickup') { load += bikes; remainingStock[station.id] -= bikes; removedStock[station.id] += bikes; pickedUp += bikes; }
      if (type === 'dropoff') { load -= bikes; delivered += bikes; task.delivered += bikes; }
      time = arrival + (type === 'start' ? 0 : options.serviceMinutes);
      var step = {
        stationId: station.id, name: station.name, type: type, bikes: bikes, loadAfter: load,
        etaMinutes: round(arrival), completedAtMinutes: round(time), lat: station.lat, lng: station.lng,
        estimated: true
      };
      if (type === 'pickup' && options.dynamicDemand) {
        step.donorTargetStock = station.demandTargetStock;
        step.donorRetainStock = station.demandRetainStock;
        step.donorStockAfter = remainingStock[station.id];
        step.donorCollectableRemaining = availableToCollect(station);
        step.demandHorizonMinutes = options.horizonMinutes;
      }
      if (task) {
        step.deadlineMinutes = task.deadlineMinutes;
        step.onTime = arrival <= task.deadlineMinutes + EPSILON;
        step.shortfall = task.required - task.delivered;
        if (!step.onTime) lateIds[station.id] = true;
      }
      steps.push(step); here = station;
    }
    addStep(here, 'start', 0, null);
    tasks.forEach(function (task) {
      var needed = task.required;
      if (!needed) return;
      // Serve a current shortage immediately using what is already on the vehicle.
      if (task.deadlineMinutes === 0 && here.id === task.stationId && load > 0) {
        addStep(task.station, 'dropoff', Math.min(needed, load), task);
      }
      while (task.delivered < needed) {
        var left = needed - task.delivered;
        if (load >= left) {
          addStep(task.station, 'dropoff', left, task);
          break;
        }
        // If one delivery exceeds capacity, first empty the full vehicle at the target.
        if (load === options.capacity) {
          addStep(task.station, 'dropoff', Math.min(left, load), task);
          continue;
        }
        var candidates = stations.filter(function (s) {
          return !targetIds[s.id] && availableToCollect(s) > 0;
        }).map(function (s) {
          var toDonor = travel(here, s), toTarget = travel(s, task.station);
          var arrivalAtTarget = time + (toDonor + toTarget) / options.speedKmh * 60 + options.serviceMinutes;
          return {station: s, cost: toDonor + toTarget, arrivalAtTarget: arrivalAtTarget};
        }).filter(function (c) {
          if (options.dynamicDemand && c.arrivalAtTarget > options.horizonMinutes + EPSILON) return false;
          // "Now" is an urgency tier. Future shortages have a real deadline constraint.
          return task.deadlineMinutes === 0 || c.arrivalAtTarget <= task.deadlineMinutes + EPSILON;
        }).sort(function (a, b) { return a.cost - b.cost || a.station.id.localeCompare(b.station.id); });
        if (!candidates.length) {
          if (load > 0) addStep(task.station, 'dropoff', Math.min(left, load), task);
          break;
        }
        var donor = candidates[0].station;
        var amount = Math.min(left - load, options.capacity - load, availableToCollect(donor));
        if (amount <= 0) break;
        addStep(donor, 'pickup', amount, null);
      }
      if (task.delivered < task.required) {
        var missing = task.required - task.delivered;
        var reason = task.deadlineMinutes === 0 ? '공급 가능한 재고 또는 차량 적재 여유 부족' : '목표 시간 안에 확보할 수 있는 공급 재고 부족';
        unserved.push({stationId: task.stationId, name: task.station.name, required: task.required, delivered: task.delivered, remaining: missing, reason: reason});
        warnings.push(task.station.name + ': ' + missing + '대 추가 확보가 필요합니다. ' + reason + '.');
      }
    });
    Object.keys(lateIds).forEach(function (id) { warnings.push(byId[id].name + ': 목표 도착 시간을 초과하는 작업이 있습니다.'); });
    if (options.dynamicDemand) warnings.push('수거량은 선택한 ' + options.horizonMinutes + '분 수요 기준의 여유 재고로 제한합니다. 이후 수요와 도착 시점의 재고는 별도 확인이 필요합니다.');
    warnings.push('직선거리 × ' + options.distanceFactor + ', 평균 ' + options.speedKmh + 'km/h와 정차당 ' + options.serviceMinutes + '분을 사용한 추정입니다. 도로·교통·실제 차량 상태는 반영하지 않았습니다.');
    return {
      algorithm: options.dynamicDemand ? 'demand-constrained-nearest-supply' : 'deadline-first-nearest-supply', globallyOptimal: false, assumptionBased: true,
      options: options, steps: steps, segments: segments,
      route: {coordinates: steps.map(function (s) { return [s.lng, s.lat]; }), distanceKm: round(totalDistance), durationMinutes: round(time), estimated: true, trafficAware: false},
      distanceKm: round(totalDistance), durationMinutes: round(time),
      demands: tasks.map(function (t) { return {stationId:t.stationId,name:t.station.name,deadlineMinutes:t.deadlineMinutes,targetStock:t.targetStock,baselineStock:t.baselineStock,required:t.required,delivered:t.delivered,remaining:t.required-t.delivered,priorityScore:t.priorityScore,assumedPrediction:t.assumedPrediction}; }),
      stats: {requiredBikes: tasks.reduce(function (n,t) { return n+t.required; },0), deliveredBikes: delivered, pickedUpBikes: pickedUp, initialLoad: options.initialLoad, finalLoad: load, stops: steps.length-1, lateTargets: Object.keys(lateIds).length, unservedBikes: unserved.reduce(function (n,u) { return n+u.remaining; },0)},
      unserved: unserved, warnings: warnings,
      donorStocksAfter: stations.filter(function(s){return remainingStock[s.id]!==s.stock;}).map(function(s){
        var result={stationId:s.id,before:s.stock,after:remainingStock[s.id]};
        if (options.dynamicDemand) { result.targetStock=s.demandTargetStock;result.retainStock=s.demandRetainStock;result.collectableBudget=s.collectableBudget;result.removed=removedStock[s.id]; }
        return result;
      })
    };
  }
  return {plan: plan, distanceKm: distanceKm};
}));
