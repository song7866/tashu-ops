(function () {
  'use strict';
  var planner = typeof TashuPlanner !== 'undefined' ? TashuPlanner : require('../frontend/planner.js');
  var passed = 0;
  function assert(ok, message) { if (!ok) throw new Error(message); passed += 1; }
  function rejects(callback, message) { var failed=false; try {callback();} catch (_) {failed=true;} assert(failed,message); }
  function fixture() { return [
    {id:'D',name:'대전역',lat:36.332,lng:127.434,stock:0},
    {id:'C',name:'충남대 정문',lat:36.362,lng:127.365,stock:5},
    {id:'S',name:'공급 대여소',lat:36.349,lng:127.388,stock:30},
    {id:'N',name:'소량 대여소',lat:36.343,lng:127.417,stock:3}
  ]; }
  function demands() {return [{stationId:'C',deadlineMinutes:30,targetStock:5,predictedStock:0},{stationId:'D',deadlineMinutes:0,targetStock:5}];}
  var p = planner.plan({stations:fixture(),demands:demands()});
  assert(p.steps[0].stationId==='D'&&p.steps[0].type==='start','대전역 출발');
  assert(p.steps[1].stationId==='D'&&p.steps[1].bikes===5,'즉시 부족 우선');
  assert(p.steps[2].stationId==='C'&&p.steps[2].bikes===5,'충남대 다음 공급');
  assert(p.stats.deliveredBikes===10&&p.stats.finalLoad===0,'초기 적재량 보존');
  assert(p.unserved.length===0&&p.stats.lateTargets===0,'기본 시나리오 충족');
  assert(p.route.estimated===true&&p.assumptionBased===true&&!p.globallyOptimal,'추정 표기');
  p=planner.plan({stations:fixture(),demands:demands(),options:{initialLoad:0}});
  assert(p.steps.some(function(s){return s.type==='pickup'&&s.stationId==='S';}),'공급지 추가 수거');
  assert(p.donorStocksAfter.every(function(s){return s.after>=3;}),'공급지 최소 재고 보호');
  assert(p.steps.every(function(s){return s.loadAfter>=0&&s.loadAfter<=20;}),'차량 적재 한도');
  assert(!p.steps.some(function(s){return s.type==='pickup'&&['D','C'].indexOf(s.stationId)>=0;}),'부족 대상은 공급지 제외');
  var noSupply=fixture();noSupply[2].stock=3;
  p=planner.plan({stations:noSupply,demands:demands(),options:{initialLoad:2}});
  assert(p.stats.deliveredBikes===2&&p.stats.unservedBikes===8,'부족 재고를 만들지 않음');
  p=planner.plan({stations:fixture(),demands:[{stationId:'C',deadlineMinutes:1,predictedStock:0}],options:{initialLoad:0}});
  assert(p.stats.deliveredBikes===0&&p.unserved.length===1,'미래 마감 불가능 시 미충족 표시');
  p=planner.plan({stations:fixture(),demands:[{stationId:'C',deadlineMinutes:1,predictedStock:0}],options:{initialLoad:5}});
  assert(p.stats.deliveredBikes===5&&p.stats.lateTargets===1,'이미 적재된 재고의 지연 배송 표시');
  var original=fixture();var copy=JSON.stringify(original);planner.plan({stations:original,demands:demands(),options:{initialLoad:0}});
  assert(JSON.stringify(original)===copy,'입력 불변');
  var duplicate=fixture();duplicate.push(duplicate[0]);rejects(function(){planner.plan({stations:duplicate,demands:[]});},'중복 ID 검증');
  var bad=fixture();bad[0].lat=NaN;rejects(function(){planner.plan({stations:bad,demands:[]});},'좌표 검증');
  rejects(function(){planner.plan({stations:fixture(),demands:demands(),options:{capacity:4,initialLoad:5}});},'초기 과적 검증');
  rejects(function(){planner.plan({stations:fixture(),demands:[{stationId:'missing'}]});},'대상 ID 검증');
  p=planner.plan({stations:fixture(),demands:[{stationId:'C',deadlineMinutes:30,targetStock:6,predictedStock:2.7}],options:{initialLoad:4}});
  assert(p.stats.requiredBikes===4&&p.stats.deliveredBikes===4,'모델 소수 재고의 보충량을 정수로 올림');
  assert(p.steps.every(function(s){return Number.isInteger(s.bikes)&&Number.isInteger(s.loadAfter);}), '실제 적재와 공급량은 정수');
  rejects(function(){planner.plan({stations:fixture(),demands:[{stationId:'C',predictedStock:NaN}]});},'NaN 예상 재고 거부');
  function profile(target, collectable, horizon, status) {
    return {status:status||'ready',targetStock:target,collectable:collectable,horizonMinutes:horizon||30};
  }
  function demandFixture() {
    return [
      {id:'A',name:'보충 A',lat:36.35,lng:127.38,stock:0},
      {id:'B',name:'보충 B',lat:36.3501,lng:127.3801,stock:0},
      {id:'P',name:'곧 혼잡',lat:36.3502,lng:127.3802,stock:10,demand30:profile(10,0)},
      {id:'S',name:'여유 공급지',lat:36.3503,lng:127.3803,stock:12,demand30:profile(8,4)},
      {id:'U',name:'수요 이력 없음',lat:36.3501,lng:127.3801,stock:99}
    ];
  }
  function demandOptions(extra) { return Object.assign({dynamicDemand:true,horizonMinutes:30,initialLoad:0,startStationId:'A'},extra||{}); }
  var dynamic=demandFixture();
  var dynamicBefore=JSON.stringify(dynamic);
  p=planner.plan({stations:dynamic,demands:[{stationId:'A',targetStock:6,deadlineMinutes:0}],options:demandOptions()});
  assert(p.stats.pickedUpBikes===4&&p.stats.unservedBikes===2,'미래 수요 유지량을 남기고 4대까지만 수거');
  assert(p.steps.filter(function(s){return s.type==='pickup';}).every(function(s){return s.stationId==='S';}),'곧 필요한 공급지와 이력 없는 공급지는 제외');
  assert(p.donorStocksAfter[0].after===8&&p.donorStocksAfter[0].targetStock===8,'수거 후 동적 목표 재고 보호');
  assert(p.donorStocksAfter[0].removed===4&&p.donorStocksAfter[0].collectableBudget===4,'수거 근거 반환');
  assert(p.steps.find(function(s){return s.type==='pickup';}).demandHorizonMinutes===30,'수거의 수요 판단 시간 반환');
  assert(p.algorithm==='demand-constrained-nearest-supply'&&p.options.dynamicDemand,'동적 수요 계획 방식 표시');
  assert(JSON.stringify(dynamic)===dynamicBefore,'수요 입력 데이터 불변');
  dynamic=demandFixture();dynamic[3].demand30=profile(8,99);
  p=planner.plan({stations:dynamic,demands:[{stationId:'A',targetStock:6}],options:demandOptions()});
  assert(p.stats.pickedUpBikes===4,'과장된 수거 가능량보다 실제 목표 잔량 우선');
  dynamic=demandFixture();dynamic[3].demand30=profile(8,2);
  p=planner.plan({stations:dynamic,demands:[{stationId:'A',targetStock:1,deadlineMinutes:0},{stationId:'B',targetStock:3,deadlineMinutes:0}],options:demandOptions({capacity:1})});
  assert(p.stats.pickedUpBikes===2&&p.stats.unservedBikes===2,'재방문과 여러 작업에도 수거 한도 중복 사용 금지');
  assert(p.donorStocksAfter[0].after===10,'선언된 수거 한도를 모두 쓰면 목표 초과 잔량도 보존');
  dynamic=demandFixture();dynamic[3].demand60=profile(11,1,60);
  p=planner.plan({stations:dynamic,demands:[{stationId:'A',targetStock:6}],options:demandOptions({horizonMinutes:60})});
  assert(p.stats.pickedUpBikes===1&&p.donorStocksAfter[0].after===11,'선택한 60분 수요만 사용');
  dynamic=demandFixture();dynamic[3].demand30.horizonMinutes=60;
  p=planner.plan({stations:dynamic,demands:[{stationId:'A',targetStock:6}],options:demandOptions()});
  assert(p.stats.pickedUpBikes===0,'수요 자료의 시간 불일치 거부');
  dynamic=demandFixture();dynamic[3].demand30.status='unavailable';
  p=planner.plan({stations:dynamic,demands:[{stationId:'A',targetStock:6}],options:demandOptions()});
  assert(p.stats.pickedUpBikes===0,'사용 불가 수요에는 고정 3대 기준으로 돌아가지 않음');
  dynamic=demandFixture();dynamic[3].demand30.collectable=NaN;
  p=planner.plan({stations:dynamic,demands:[{stationId:'A',targetStock:6}],options:demandOptions()});
  assert(p.stats.pickedUpBikes===0,'잘못된 수거량을 공급 가능으로 간주하지 않음');
  dynamic=demandFixture();dynamic[3].demand30=profile(8,4,30,'limited');
  p=planner.plan({stations:dynamic,demands:[{stationId:'A',targetStock:4}],options:demandOptions()});
  assert(p.stats.pickedUpBikes===4,'제한된 이력도 명시적 유효 수요와 수거량이 있을 때 사용');
  p=planner.plan({stations:demandFixture(),demands:[{stationId:'A',targetStock:1,priorityScore:1},{stationId:'B',targetStock:1,priorityScore:8}],options:demandOptions({initialLoad:1})});
  assert(p.demands[0].stationId==='B'&&p.demands[0].priorityScore===8,'같은 기한이면 수요 우선순위가 높은 대상부터');
  dynamic=demandFixture();dynamic[3].lat=38;
  p=planner.plan({stations:dynamic,demands:[{stationId:'A',targetStock:4,deadlineMinutes:0}],options:demandOptions()});
  assert(p.stats.pickedUpBikes===0,'수요 판단 시간 이후에 도착하는 수거 경로 제외');
  rejects(function(){planner.plan({stations:demandFixture(),demands:[],options:demandOptions({horizonMinutes:45})});},'지원하지 않는 수요 판단 시간 거부');
  rejects(function(){planner.plan({stations:demandFixture(),demands:[],options:{dynamicDemand:'true'}});},'문자열 동적 설정을 고정 모드로 오인하지 않음');
  rejects(function(){planner.plan({stations:demandFixture(),demands:[{stationId:'A'}],options:demandOptions()});},'동적 목표 누락 시 임의 고정 재고로 보충하지 않음');
  p=planner.plan({stations:demandFixture(),demands:[{stationId:'A',targetStock:4,predictedStock:99}],options:demandOptions()});
  assert(p.demands[0].baselineStock===0&&p.demands[0].required===4&&!p.demands[0].assumedPrediction,'수요 목표에는 현재 재고를 적용해 미래 변화량 중복 계산 방지');
  dynamic=demandFixture();dynamic[3].demand30.retainStock=10;
  p=planner.plan({stations:dynamic,demands:[{stationId:'A',targetStock:6}],options:demandOptions()});
  assert(p.stats.pickedUpBikes===2&&p.donorStocksAfter[0].after===10,'수거는 보충 목표보다 보수적인 유지 재고를 보호');
  assert(p.donorStocksAfter[0].targetStock===8&&p.donorStocksAfter[0].retainStock===10,'목표 재고와 수거 유지 재고를 구분해 반환');
  assert(p.steps.find(function(s){return s.type==='pickup';}).donorRetainStock===10,'수거 단계에 유지 재고 근거 포함');
  dynamic=demandFixture();dynamic[3].demand30.retainStock=7;
  p=planner.plan({stations:dynamic,demands:[{stationId:'A',targetStock:6}],options:demandOptions()});
  assert(p.stats.pickedUpBikes===0,'보충 목표보다 낮은 유지 재고는 잘못된 입력으로 제외');
  var message='PASS: '+passed+' planner checks';
  if(typeof console!=='undefined'&&console.log)console.log(message);else if(typeof print==='function')print(message);
}());
