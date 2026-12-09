(function () {
  'use strict';
  var assessment = typeof TashuAssessment !== 'undefined' ? TashuAssessment : require('../frontend/assessment.js');
  var passed = 0;
  function assert(ok, name) { if (!ok) throw new Error(name); passed += 1; }
  function rejects(fn, name) { var failed=false; try {fn();} catch (_) {failed=true;} assert(failed,name); }
  function fixture() { return [
    {id:'A',name:'대전역',district:'동구',lat:36.33,lng:127.43,stock:0},
    {id:'B',name:'충남대',district:'유성구',lat:36.36,lng:127.34,stock:3},
    {id:'C',name:'공급지',district:'서구',lat:36.35,lng:127.38,stock:10},
    {id:'D',name:'낮은 재고',district:'서구',lat:36.34,lng:127.39,stock:1}
  ]; }
  var result=assessment.evaluate(fixture());
  assert(result.rows.length===3,'기본 기준은 3대 이하');
  assert(result.summary.totalRequired===14,'필요량은 목표 재고와 현재 재고 차이');
  assert(result.rows[0].stationId==='A'&&result.rows[0].priority==='긴급','0대 우선');
  assert(result.rows.every(function(r){return r.deadlineMinutes===0&&r.source==='current-rule';}),'기본 규칙은 현재 재고만 사용');
  assert(result.summary.zeroCount===1,'0대 대상 수');
  assert(result.rows[0].actualStock===0&&result.rows[0].baselineStock===0,'0을 유효 재고로 보존');
  result=assessment.evaluate(fixture(),{district:'유성구'});
  assert(result.rows.length===1&&result.rows[0].required===3,'지역 필터');
  result=assessment.evaluate(fixture(),{district:'없는 지역'});
  assert(result.rows.length===0&&result.warnings.length===1,'알 수 없는 지역에 대상 조작 없음');
  result=assessment.evaluate(fixture(),{targetStock:1});
  assert(result.rows.length===1&&result.rows[0].required===1,'목표 충족 대상 제외');
  var unknown=fixture();unknown.push({id:'E',name:'미수신',lat:36,lng:127,stock:null});
  result=assessment.evaluate(unknown);
  assert(result.rows.length===3&&result.summary.skippedCount===1,'null은 0대로 처리하지 않음');
  var invalid=fixture();invalid[0].lat=NaN;
  result=assessment.evaluate(invalid);
  assert(result.summary.skippedCount===1&&result.rows.every(function(r){return r.stationId!=='A';}),'NaN 좌표 제외');
  var copy=fixture(),before=JSON.stringify(copy);assessment.evaluate(copy);
  assert(JSON.stringify(copy)===before,'입력 데이터 불변');
  result=assessment.evaluate(fixture(),{mode:'manual',demands:[{stationId:'B',baselineStock:0,deadlineMinutes:30,targetStock:8},{stationId:'A',baselineStock:1,deadlineMinutes:0,targetStock:6}]});
  assert(result.rows[0].stationId==='A'&&result.rows[1].stationId==='B','기한 먼저 정렬');
  assert(result.rows[1].actualStock===3&&result.rows[1].baselineStock===0,'실제 재고와 수동 가정 분리');
  assert(result.rows.every(function(r){return r.source==='manual-assumption';})&&/모델 예측 아님/.test(result.sourceLabel),'가정 출처 표시');
  assert(result.summary.totalRequired===13,'수동 목표별 필요량');
  result=assessment.evaluate(fixture(),{mode:'manual',demands:[{stationId:'missing',baselineStock:0}]});
  assert(result.rows.length===0&&result.warnings.length===1,'없는 대여소는 생성하지 않음');
  var duplicated=fixture();duplicated.push(duplicated[0]);
  rejects(function(){assessment.evaluate(duplicated);},'대여소 중복 거부');
  rejects(function(){assessment.evaluate(fixture(),{shortageThreshold:Infinity});},'무한 기준 거부');
  rejects(function(){assessment.evaluate(fixture(),{targetStock:-1});},'음수 목표 거부');
  rejects(function(){assessment.evaluate(fixture(),{reserveStock:3.5});},'소수 최소 재고 거부');
  rejects(function(){assessment.evaluate(fixture(),{mode:'forecast'});},'알 수 없는 모드 거부');
  rejects(function(){assessment.evaluate(fixture(),{mode:'manual',demands:[{stationId:'A',baselineStock:null}]});},'null 가정 거부');
  rejects(function(){assessment.evaluate(fixture(),{mode:'manual',demands:[{stationId:'A',baselineStock:0,deadlineMinutes:1441}]});},'기한 상한');
  rejects(function(){assessment.evaluate(fixture(),{mode:'manual',demands:[{stationId:'A',baselineStock:0},{stationId:'A',baselineStock:0}]});},'수동 대상 중복 거부');
  var predicted=fixture();
  predicted[2].forecast30=2.7;predicted[2].forecast60=0.2;predicted[2].risk30=.6;predicted[2].modelStatus='warming_up';
  var predictedBefore=JSON.stringify(predicted);
  result=assessment.evaluate(predicted,{mode:'model',horizonMinutes:30});
  var modeled=result.rows.filter(function(r){return r.stationId==='C';})[0];
  assert(modeled.baselineStock===2.7&&modeled.required===4,'소수 예측은 보충 수량만 올림');
  assert(modeled.source==='model-forecast'&&modeled.deadlineMinutes===30,'예측 출처와 시점');
  assert(modeled.riskScore===.6&&modeled.modelStatus==='warming_up','위험 점수 및 수집 상태 보존');
  assert(result.rows.filter(function(r){return r.source==='current-rule';}).length===3,'현재 부족은 즉시 처리');
  assert(result.settings.horizonMinutes===30&&/30분/.test(result.sourceLabel),'모델 시점 설정 보존');
  assert(result.warnings.some(function(w){return /수집 중/.test(w);}), '초기 수집 경고');
  assert(JSON.stringify(predicted)===predictedBefore,'모델 평가 입력 불변');
  result=assessment.evaluate(predicted,{mode:'model',horizonMinutes:60});
  assert(result.rows.filter(function(r){return r.stationId==='C';})[0].required===6,'60분 예측 선택');
  predicted[2].forecast60=null;
  result=assessment.evaluate(predicted,{mode:'model',horizonMinutes:60});
  assert(result.rows.every(function(r){return r.stationId!=='C';})&&result.summary.missingForecastCount===1,'누락 예측을 0으로 바꾸지 않음');
  predicted[2].forecast60=NaN;
  result=assessment.evaluate(predicted,{mode:'model',horizonMinutes:60});
  assert(result.summary.missingForecastCount===1,'NaN 예측 제외');
  predicted[2].forecast60=2;predicted[2].modelStatus='unavailable';
  result=assessment.evaluate(predicted,{mode:'model',horizonMinutes:60});
  assert(result.summary.missingForecastCount===1,'사용 불가 모델은 남은 예측값도 제외');
  var alerted=fixture();
  alerted[2].forecast30=4.2;alerted[2].forecast60=4.8;alerted[2].riskAlert30=true;alerted[2].riskAlert60=false;alerted[2].risk30=.71;alerted[2].modelStatus='ready';
  result=assessment.evaluate(alerted,{mode:'model',horizonMinutes:30,includeRiskAlerts:true});
  var alertRow=result.rows.filter(function(r){return r.stationId==='C';})[0];
  assert(alertRow&&alertRow.source==='model-risk-alert'&&alertRow.required===2,'재고 예측이 3대보다 높아도 분류 경보가 있으면 보충량 올림');
  assert(alertRow.baselineStock===4.2&&alertRow.riskScore===.71&&alertRow.deadlineMinutes===30,'분류 경보는 회귀 예측 재고와 원래 점수를 보존');
  assert(result.settings.includeRiskAlerts===true,'분류 경보 포함 설정 보존');
  result=assessment.evaluate(alerted,{mode:'model',horizonMinutes:30,includeRiskAlerts:false});
  assert(result.rows.every(function(r){return r.stationId!=='C';}),'분류 경보 포함을 끄면 회귀 기준만 적용');
  result=assessment.evaluate(alerted,{mode:'model',horizonMinutes:30,shortageThreshold:2,includeRiskAlerts:true});
  assert(result.rows.every(function(r){return r.stationId!=='C';}),'3대 기준 이외에서는 분류 경보를 다른 기준으로 재사용하지 않음');
  result=assessment.evaluate(alerted,{mode:'model',horizonMinutes:60,includeRiskAlerts:true});
  assert(result.rows.every(function(r){return r.stationId!=='C';}),'분류 경보는 선택한 예측 시점만 사용');
  alerted[2].forecast30=6.2;
  result=assessment.evaluate(alerted,{mode:'model',horizonMinutes:30,includeRiskAlerts:true});
  assert(result.rows.every(function(r){return r.stationId!=='C';})&&result.summary.totalRequired===14,'경보가 있어도 예측 재고가 목표 이상이면 보충 작업을 만들지 않음');
  rejects(function(){assessment.evaluate(fixture(),{mode:'model',horizonMinutes:45});},'지원하지 않는 모델 시점 거부');
  function demand(stock,target,score,overrides) {
    return Object.assign({status:'ready',targetStock:target,replenish:Math.max(0,target-stock),
      collectable:Math.max(0,stock-target),expectedRentals:target,expectedReturns:0,
      priorityScore:score,source:'weekday-slot-profile',sampleCount:24,horizonMinutes:30,
      unservedBefore:Math.max(0,target-stock),unservedAfter:0},overrides||{});
  }
  var demandStations=fixture();
  demandStations[0].demand30=demand(0,0,0); // Empty but historically quiet.
  demandStations[1].stock=4;demandStations[1].demand30=demand(4,10,4);
  demandStations[2].stock=15;demandStations[2].demand30=demand(15,5,0);
  demandStations[3].stock=0;demandStations[3].demand30=demand(0,1,.2,{status:'limited'});
  var demandBefore=JSON.stringify(demandStations);
  result=assessment.evaluate(demandStations,{mode:'demand',horizonMinutes:30});
  assert(result.rows.length===2&&result.rows.every(function(r){return r.stationId!=='A';}),'수요 없는 빈 대여소에 고정 수량 보충하지 않음');
  assert(result.rows[0].stationId==='B'&&result.rows[0].required===6,'현재 재고가 있어도 높은 수요에 따른 부족량을 우선 보충');
  assert(result.rows[1].stationId==='D'&&result.rows[1].required===1,'제한적인 자료도 출처를 보존하며 동적 수량 적용');
  assert(result.rows.every(function(r){return r.deadlineMinutes===30&&r.source==='demand-profile';}),'재고 0을 무조건 즉시 긴급으로 바꾸지 않음');
  assert(result.rows[0].actualStock===4&&result.rows[0].baselineStock===4&&result.rows[0].targetStock===10,'실제 재고와 수요 기반 목표 분리');
  assert(result.summary.totalRequired===7&&result.summary.totalCollectable===10&&result.summary.collectableCount===1,'동적 보충량 및 수거 가능량 합계');
  assert(result.summary.demandCount===4&&result.summary.missingDemandCount===0&&result.summary.limitedDemandCount===1,'수요 자료 사용 범위 집계');
  assert(result.rows[0].sampleCount===24&&result.rows[0].expectedRentals===10&&result.rows[0].priorityScore===4,'수요 판단 근거 보존');
  assert(result.rows[1].demandStatus==='limited'&&result.warnings.some(function(w){return /제한/.test(w);}), '제한된 수요 자료 표시');
  assert(!Object.prototype.hasOwnProperty.call(result.settings,'targetStock')&&!Object.prototype.hasOwnProperty.call(result.settings,'reserveStock'),'수요 모드 설정에 고정 목표와 최소 재고를 넣지 않음');
  assert(JSON.stringify(demandStations)===demandBefore,'수요 평가가 API 재고와 입력 근거를 수정하지 않음');
  result=assessment.evaluate(demandStations,{mode:'demand',horizonMinutes:30,targetStock:999,reserveStock:-1,shortageThreshold:NaN});
  assert(result.summary.totalRequired===7,'수요 모드는 이전 화면의 고정 기준을 사용하지 않음');
  result=assessment.evaluate(demandStations,{mode:'demand',horizonMinutes:30,district:'유성구'});
  assert(result.rows.length===1&&result.rows[0].stationId==='B','수요 모드 지역 필터');
  result=assessment.evaluate(demandStations,{mode:'demand',horizonMinutes:60});
  assert(result.rows.length===0&&result.summary.missingDemandCount===4,'30분 자료를 60분 자료 대신 사용하지 않음');
  var sixty=demandStations.map(function(s){return Object.assign({},s,{demand60:Object.assign({},s.demand30,{horizonMinutes:60})});});
  result=assessment.evaluate(sixty,{mode:'demand',horizonMinutes:60});
  assert(result.rows.length===2&&result.rows[0].deadlineMinutes===60,'60분 수요 자료 적용');
  var invalidProfiles=[null,{status:'unavailable'},
    demand(0,2,1,{targetStock:null}),demand(0,2,1,{replenish:6}),
    demand(0,2,1,{collectable:1}),demand(0,2,1,{expectedRentals:NaN}),
    demand(0,2,1,{expectedReturns:-1}),demand(0,2,1,{priorityScore:Infinity}),
    demand(0,2,1,{sampleCount:0}),demand(0,2,1,{source:''}),
    demand(0,2,1,{unservedAfter:3}),demand(0,2,1,{horizonMinutes:60})];
  invalidProfiles.forEach(function(profile,index){
    var one=Object.assign({},fixture()[0],{demand30:profile});
    var check=assessment.evaluate([one],{mode:'demand',horizonMinutes:30});
    assert(check.rows.length===0&&check.summary.missingDemandCount===1&&check.warnings.length===1,'불완전·불일치 수요 자료 제외 '+index);
  });
  rejects(function(){assessment.evaluate(demandStations,{mode:'demand',horizonMinutes:45});},'지원하지 않는 수요 시점 거부');
  var message='PASS: '+passed+' assessment checks';
  if(typeof console!=='undefined'&&console.log)console.log(message);else if(typeof print==='function')print(message);
}());
