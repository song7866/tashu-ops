/* Headless contracts for demand-based UI; no browser, API, or external writes. */
'use strict';
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

module.exports = async function run() {
  const root = path.resolve(__dirname, '..', 'frontend');
  const html = fs.readFileSync(path.join(root, 'index.html'), 'utf8');
  const source = fs.readFileSync(path.join(root, 'app.js'), 'utf8');
  const idList = [...html.matchAll(/\bid="([^"]+)"/g)].map(m => m[1]);
  const ids = new Set(idList);
  const dynamicIds = new Set([...source.matchAll(/\bid="([^"]+)"/g)].map(m => m[1]));
  let passed = 0;
  const assert = (ok, name) => { if (!ok) throw new Error(name); passed++; };
  assert(idList.length === ids.size, 'Duplicate HTML ids');
  for (const match of source.matchAll(/\$\(['"]#([\w-]+)['"]\)/g)) {
    assert(ids.has(match[1]) || dynamicIds.has(match[1]), 'Missing DOM target: '+match[1]);
  }
  for (const id of ['rulesForm','manualForm','evaluateRules','evaluateManual','includeRiskAlerts','modelThreshold','modelTarget','modelReserve']) {
    assert(!ids.has(id), 'Removed fixed-rule control still present: '+id);
  }
  function element(initial = '') {
    let value=String(initial);
    const classes = new Set();
    const attributes = new Map();
    return {get value(){return value;},set value(next){value=String(next);}, hidden:false, disabled:false, textContent:'', innerHTML:'', title:'',
      classList:{add:x=>classes.add(x),remove:x=>classes.delete(x),contains:x=>classes.has(x),
        toggle:(x,yes)=>yes?classes.add(x):classes.delete(x)},
      getAttribute:key=>attributes.get(key)??null, setAttribute:(key,value)=>attributes.set(key,String(value)), closest:()=>({textContent:'설정'}), append(child){child.parentElement=this;},
      firstElementChild:{innerHTML:''}, showModal:()=>{}, close:()=>{}, focus:()=>{}};
  }
  const elements = new Map([...new Set([...ids,...dynamicIds])].map(id=>['#'+id,element()]));
  const contextRow = element(), searchBox=element();
  for (const [id,value] of Object.entries({'#modelHorizon':'30','#modelDistrict':'전체 지역','#initialLoad':'0','#vehicleCapacity':'20'})) elements.get(id).value=value;
  const storage = new Map();
  const context = vm.createContext({
    console, Date, Set, Map, Number, String, JSON, Math, AbortSignal, AbortController, URL, URLSearchParams,
    localStorage:{getItem:k=>storage.get(k)??null,setItem:(k,v)=>storage.set(k,v),removeItem:k=>storage.delete(k)},
    document:{querySelector:s=>s==='.context-row'?contextRow:s==='.search-box'?searchBox:elements.get(s)||null,
      querySelectorAll:()=>[],body:{dataset:{}}},
    window:{},location:{protocol:'http:'},
    setTimeout:()=>1,clearTimeout:()=>{},requestAnimationFrame:fn=>fn(),
  });
  for (const [file,name] of [['assessment.js','TashuAssessment'],['planner.js','TashuPlanner'],['workflow.js','TashuWorkflow']]) {
    vm.runInContext(fs.readFileSync(path.join(root,file),'utf8'),context);
    context.window[name]=context[name];
  }
  const hook = `globalThis.uiTest={
    evaluateConditions,conditionsChanged,currentSettings,loadPredictions,loadStations,restoreJob,prepareJob,calculateJob,showStation,transition,renderExecution,dynamicStartBlocker,
    resetJob,jobStation,renderMap,switchTab,visibleStations,renderModelStatus,executionEdited,openAssistant,askAssistant,loadTodayActivity,
    updateEventPeriod,submitEventSearch,refreshDeveloper,loadDeveloperSnapshots,saveDeveloperSettings,
    set(s){if(s.stations)stations=s.stations;if(s.receivedAt)receivedAt=s.receivedAt;
      if(s.selected)selected=new Set(s.selected);if(s.page)page=s.page;if('job' in s)job=s.job;if('predictions' in s)predictions=s.predictions;if('pendingEdits' in s)pendingEdits=s.pendingEdits;if('calculating' in s)calculating=s.calculating;
      if('tab' in s)tab=s.tab;if('map' in s)map=s.map;},
    get(){return {stations,receivedAt,predictions,loading,tab,assessment,selected:[...selected],page,predictionError,conditionsDirty,job,pendingEdits,pendingReason,calculating,calcId};}
  };`;
  assert(source.includes('  init();'), 'UI entry point changed: update test hook');
  vm.runInContext(source.replace('  init();',hook),context);
  const ui=context.uiTest, at=new Date().toISOString();
  function profile(stock,horizon,target) {
    const retainStock=target+1;
    return {status:'ready',horizonMinutes:horizon,targetStock:target,retainStock,
      replenish:Math.max(0,target-stock),collectable:Math.max(0,stock-retainStock),
      expectedRentals:target,expectedReturns:0,priorityScore:Math.max(0,target-stock),
      unservedBefore:Math.max(0,target-stock),unservedAfter:0,sampleCount:40,source:'test-profile',
      serviceLevel:.8,retainServiceLevel:.9,referenceEnd:'2026-03-31',profileLevel:'exact_weekday',
      alignedStart:at,alignedEnd:'2026-11-17T07:00:00+00:00'};
  }
  const fixtures=()=>{
    const list=Array.from({length:13},(_,i)=>{
      const stock=i===0||i===3?0:7, target=i===0?0:i===1?15:i===3?1:10;
      return {id:'S'+i,name:'대여소 '+i,district:'서구',lat:36.35,lng:127.38,stock,
        forecast30:2.5,forecast60:8,risk30:.2,risk60:.2,riskAlert30:false,riskAlert60:false,modelStatus:'ready',
        demand30:profile(stock,30,target),demand60:profile(stock,60,i===2?10:0)};
    });
    list.push({id:'D',name:'공급 후보',district:'서구',lat:36.35,lng:127.38,stock:30,
      forecast30:29,forecast60:28,modelStatus:'ready',demand30:profile(30,30,2),demand60:profile(30,60,3)});
    return list;
  };
  let stations=fixtures();
  ui.set({stations,receivedAt:at});ui.evaluateConditions();
  assert(ui.currentSettings().mode==='demand', 'UI uses demand mode only');
  assert(!('targetStock' in ui.currentSettings()), 'No fixed target leaks into assessment');
  assert(!ui.get().assessment.rows.some(r=>r.stationId==='S0'), 'Quiet empty station does not get fixed six-bike refill');
  assert(ui.get().assessment.rows[0].stationId==='S1', 'Busy nonempty station outranks low-demand empty station');
  assert(ui.get().assessment.rows[0].required===8, 'Quantity uses station demand target minus current stock');
  ui.set({stations,selected:['S1','S2'],page:2});ui.evaluateConditions(true,true);
  assert(ui.get().selected.join(',')==='S1,S2'&&ui.get().page===2, 'Refresh retains eligible selection and page');
  elements.get('#modelHorizon').value='60';ui.conditionsChanged();
  assert(ui.get().assessment.settings.horizonMinutes===60, 'Horizon auto-applies');
  assert(ui.get().selected.join(',')==='S2'&&ui.get().page===1, 'Changed horizon removes ineligible selection and clamps page');
  elements.get('#modelHorizon').value='';ui.conditionsChanged();
  assert(ui.get().conditionsDirty&&ui.get().assessment===null, 'Empty horizon is rejected');
  elements.get('#modelHorizon').value='30';ui.conditionsChanged();
  assert(!ui.get().conditionsDirty&&ui.get().assessment, 'Corrected settings re-evaluate');

  const payload={status:'degraded',asOf:at,demandPolicy:{referenceEnd:'2026-03-31',profileVersion:'test-profile-v1'},stations:stations.map(s=>({...s,
    stockNow:s.stock,asOf:at,forecast30:2.3,forecast60:1.1,modelStatus:'ready'}))};
  context.fetch=async()=>({ok:true,json:async()=>payload});
  await ui.loadPredictions();
  assert(ui.get().stations[1].stock===7&&ui.get().stations[1].forecast30===2.3, 'Forecast merge preserves observed stock');
  assert(ui.get().stations[1].demand30.targetStock===15, 'Valid aligned demand joins');
  assert(elements.get('#demandReference').textContent.includes('2026.03.31'), 'Historical reference date visible');
  payload.stations[1].modelStatus='unavailable';await ui.loadPredictions();
  assert(ui.get().stations[1].forecast30===null&&ui.get().stations[1].demand30.targetStock===15, 'Demand profile remains usable without residual-stock model');
  const fresh=()=>fixtures().map(s=>({...s,forecast30:null,forecast60:null,demand30:null,demand60:null}));
  ui.set({stations:fresh()});payload.stations[1].stockNow=999;await ui.loadPredictions();
  assert(ui.get().stations[1].forecast30===null&&ui.get().stations[1].demand30===null&&ui.get().stations[1].stock===7, 'Per-station stock mismatch withholds both predictions');
  payload.stations[1].stockNow=7;payload.stations[1].demand30={...profile(7,30,15),replenish:999};
  await ui.loadPredictions();assert(ui.get().stations[1].demand30===null, 'Inconsistent demand quantity rejected');
  payload.stations[1].demand30={...profile(7,30,2),status:'limited'};
  await ui.loadPredictions();assert(ui.get().stations[1].demand30===null, 'Limited profile may not donate bikes');
  ui.set({stations:fresh()});payload.asOf='2026-11-17T07:00:00+00:00';await ui.loadPredictions();
  assert(ui.get().stations.every(s=>s.forecast30===null&&s.demand30===null)&&/갱신/.test(ui.get().predictionError), 'Global timestamp mismatch withheld');
  context.fetch=async()=>{throw new Error('연결 실패');};await ui.loadPredictions();
  assert(ui.get().stations[1].stock===7&&elements.get('#modelConnection').textContent==='수요 근거 없음', 'Failure keeps inventory and exposes unavailable demand');
  await ui.loadStations();
  assert(contextRow.classList.contains('has-error')&&elements.get('#dataStatus').textContent==='연결 실패', 'Station failure visible');

  // Empty-vehicle plans must actually collect from a demand-safe donor.
  stations=fixtures();ui.set({stations,receivedAt:at,selected:['S2'],job:null,predictions:{demandPolicy:{profileVersion:'test-profile-v1',referenceEnd:'2026-03-31'}}});ui.evaluateConditions(true,true);
  context.fetch=async()=>({ok:false,json:async()=>({})});ui.prepareJob();
  await new Promise(resolve=>setImmediate(resolve));
  assert(elements.get('#initialLoad').value==='0', 'New demand plan starts with explicit zero load');
  assert(ui.get().job?.plan?.options.dynamicDemand===true&&ui.get().job.plan.options.horizonMinutes===30, 'Planner receives dynamic-demand mode and horizon');
  assert(ui.get().job.steps.some(s=>s.type==='pickup'&&s.stationId==='D'), 'New empty vehicle gets bikes from demand-safe donor');
  assert(ui.get().job.meta.demands[0].priorityScore===3, 'Priority score reaches saved demand');
  assert(ui.get().job.meta.demands[0].targetStock===10, 'Dynamic target reaches saved demand');
  assert(ui.get().job.meta.demandProfileVersion==='test-profile-v1', 'Prepared plan records exact demand profile version');
  ui.showStation('S2');
  assert(elements.get('#detailContent').innerHTML.includes('보충·수거 근거')&&elements.get('#detailContent').innerHTML.includes('40건'), 'Drawer exposes evidence and sample count');
  assert(ui.get().job.plan.demandWindowValid===true, 'Short pickup/dropoff plan is within demand horizon');
  assert(!elements.get('#startJob').disabled, 'Fresh valid dynamic plan can start');
  const clone=value=>JSON.parse(JSON.stringify(value)),freshJob=clone(ui.get().job);
  for (const sourceAt of [new Date(Date.now()-190000).toISOString(),new Date(Date.now()+60000).toISOString()]) {
    const badAgeJob=clone(freshJob);badAgeJob.meta.receivedAt=sourceAt;
    ui.set({stations:fixtures(),receivedAt:sourceAt,job:badAgeJob,pendingEdits:false,calculating:false});ui.renderExecution();
    assert(elements.get('#startJob').disabled, 'Stale or future inventory disables start');
    ui.transition('start');assert(ui.get().job.status==='ready', 'Start handler independently rejects invalid source age');
  }
  ui.set({stations:fixtures(),receivedAt:at,job:clone(freshJob),pendingEdits:false,calculating:false});
  const refreshedAt=new Date(Date.parse(at)+1000).toISOString();
  const refreshPayload={status:'ready',asOf:refreshedAt,demandPolicy:{profileVersion:'test-profile-v2'},stations:fixtures().map(s=>({...s,stockNow:s.stock,asOf:refreshedAt,modelStatus:'ready'}))};
  context.fetch=async url=>({ok:true,json:async()=>url==='/api/stations'?{receivedAt:refreshedAt,stations:fixtures()}:refreshPayload});
  const beforeRefreshToken=ui.get().calcId;await ui.loadStations();
  assert(ui.get().pendingEdits&&!ui.get().calculating&&ui.get().calcId>beforeRefreshToken, 'New stock invalidates a ready dynamic plan');
  assert(/재고/.test(ui.get().pendingReason)&&elements.get('#startJob').disabled, 'Inventory refresh has distinct revalidation warning');
  ui.transition('start');assert(ui.get().job.status==='ready', 'Start cannot use stale donor inventory');
  context.fetch=async()=>({ok:false,json:async()=>({})});await ui.calculateJob();
  assert(ui.get().job.meta.receivedAt===refreshedAt&&!ui.get().pendingEdits, 'Explicit recalc uses the latest inventory');
  assert(!elements.get('#startJob').disabled, 'Revalidated plan can start');
  assert(ui.get().job.meta.demandProfileVersion==='test-profile-v2', 'Recalculation records current profile version');

  // Real road times can invalidate an otherwise feasible straight-line route.
  const withDonorOffset=()=>fixtures().map(s=>s.id==='D'?{...s,lat:36.351}:s);
  const road={distanceMeters:1000,geometry:{type:'LineString',coordinates:[[127.38,36.35],[127.38,36.351],[127.38,36.35]]},legs:[{durationSeconds:3000},{durationSeconds:3000}]};
  ui.set({stations:withDonorOffset(),receivedAt:refreshedAt,selected:['S2'],job:null,pendingEdits:false,calculating:false});ui.evaluateConditions(true,true);
  context.fetch=async()=>({ok:true,json:async()=>road});ui.prepareJob();await new Promise(resolve=>setImmediate(resolve));
  assert(ui.get().job.plan.demandWindowValid===false, 'OSRM time beyond demand horizon invalidates collection plan');
  assert(elements.get('#startJob').disabled&&/수요 판단 범위/.test(elements.get('#routeWarnings').innerHTML), 'Road-time rejection is visible and disables start');
  ui.transition('start');assert(ui.get().job.status==='ready', 'Start handler rejects invalid demand window');

  // A response from an old asynchronous route request must not overwrite new stock.
  let resolveRoad;
  ui.set({stations:withDonorOffset(),receivedAt:refreshedAt,selected:['S2'],job:null,pendingEdits:false,calculating:false});ui.evaluateConditions(true,true);
  context.fetch=()=>new Promise(resolve=>{resolveRoad=resolve;});ui.prepareJob();
  assert(ui.get().calculating, 'Deferred road request is in progress');
  const nextAt=new Date(Date.parse(refreshedAt)+1000).toISOString();
  const nextPayload={status:'ready',asOf:nextAt,stations:withDonorOffset().map(s=>({...s,stockNow:s.stock,asOf:nextAt,modelStatus:'ready'}))};
  context.fetch=async url=>({ok:true,json:async()=>url==='/api/stations'?{receivedAt:nextAt,stations:withDonorOffset()}:nextPayload});
  await ui.loadStations();resolveRoad({ok:true,json:async()=>road});await new Promise(resolve=>setImmediate(resolve));
  assert(ui.get().job.status==='draft'&&!ui.get().job.plan&&ui.get().pendingEdits&&!ui.get().calculating, 'Refresh discards old route response and retains pending draft');
  assert(/재고/.test(ui.get().pendingReason), 'Late-response invalidation retains inventory reason');

  // Independent snapshot check also catches a source change outside loadStations.
  ui.set({stations:withDonorOffset(),receivedAt:nextAt,selected:['S2'],job:null,pendingEdits:false,calculating:false});ui.evaluateConditions(true,true);
  context.fetch=()=>new Promise(resolve=>{resolveRoad=resolve;});ui.prepareJob();
  ui.set({receivedAt:new Date(Date.parse(nextAt)+1000).toISOString()});resolveRoad({ok:true,json:async()=>road});await new Promise(resolve=>setImmediate(resolve));
  assert(ui.get().job.status==='draft'&&ui.get().pendingEdits&&!ui.get().calculating, 'Route acceptance independently checks snapshot timestamp');

  // Running/paused workflows remain manual records; refresh does not reset them.
  const running=clone(freshJob);running.status='running';
  ui.set({stations:fixtures(),receivedAt:at,job:running,pendingEdits:false,calculating:false});
  context.fetch=async url=>({ok:true,json:async()=>url==='/api/stations'?{receivedAt:nextAt,stations:fixtures()}:{...nextPayload,stations:fixtures().map(s=>({...s,stockNow:s.stock,asOf:nextAt,modelStatus:'ready'}))}});
  await ui.loadStations();assert(ui.get().job.status==='running'&&!ui.get().pendingEdits, 'Refresh does not invalidate already running job');
  ui.transition('pause');assert(ui.get().job.status==='paused', 'Running job can still pause');
  await ui.loadStations();ui.transition('resume');assert(ui.get().job.status==='running', 'Paused job can still resume after refresh');

  const legacyReady=clone(freshJob);legacyReady.meta.mode='model';legacyReady.meta.receivedAt='2000-01-01T00:00:00Z';legacyReady.plan.demandWindowValid=false;
  ui.set({job:legacyReady,pendingEdits:false,calculating:false});ui.transition('start');
  assert(ui.get().job.status==='running', 'Demand guards do not change legacy ready workflow');
  const oldJob={id:'legacy',status:'paused',cursor:1,steps:[{stationId:'S0'}],
    meta:{demands:[{stationId:'S0'}],source:'직접 설정 · 가정 재고'},plan:{options:{}}};
  storage.set('tashu-ui.activeWorkV3',JSON.stringify(oldJob));ui.restoreJob();
  assert(ui.get().job.id==='legacy'&&ui.get().job.meta.source===oldJob.meta.source, 'Legacy paused job survives demand-mode switch');

  // A model-driven quantity must stay labelled as such through the work plan.
  const demoStations=fixtures();
  demoStations.forEach(s=>Object.assign(s.demand30,{targetSource:'model',modelFamily:'lightgbm',modelReferenceEnd:'2025-10-31',modelVersion:'demo-v1'}));
  ui.set({stations:demoStations,receivedAt:at,selected:['S2'],job:null,predictions:{demandPolicy:{mode:'experimental_model',profileVersion:'demo-v1'}}});
  ui.evaluateConditions(true,true);
  assert(ui.get().assessment.sourceLabel.includes('시범 수요 모델'), 'Model quantities do not claim to be historical quantiles');
  ui.showStation('S2');
  assert(elements.get('#detailContent').innerHTML.includes('LightGBM · 시범 모델')&&elements.get('#detailContent').innerHTML.includes('2025.10.31'), 'Model evidence exposes method and actual training cutoff');
  assert(elements.get('#detailContent').innerHTML.includes('날씨 입력 없이'), 'Missing model weather is not presented as weather-adjusted');
  demoStations[2].demand30.weatherUsed=true;ui.showStation('S2');
  assert(elements.get('#detailContent').innerHTML.includes('과 날씨를 반영한'), 'Valid weather input is distinguished in model explanation');
  context.fetch=async()=>({ok:false,json:async()=>({})});ui.prepareJob();
  await new Promise(resolve=>setImmediate(resolve));
  assert(ui.get().job.meta.source.includes('시범 수요 모델')&&ui.get().job.meta.demands[0].targetSource==='model', 'Model provenance reaches redistribution work plan');
  ui.set({predictions:{demandPolicy:{profileVersion:'replacement-model'}}});ui.renderExecution();
  assert(elements.get('#startJob').disabled, 'Changing model version invalidates an already prepared plan');
  demoStations[2].demand30.targetSource='historical_fallback';ui.set({stations:demoStations,tab:'risk'});ui.showStation('S2');
  assert(elements.get('#detailContent').innerHTML.includes('통계 보완'), 'Fallback quantities are visibly distinguished from model quantities');

  // A live refresh and a work plan have separate ownership: do not restore old
  // vehicle controls, combine old routes with current inventory, or use the
  // shortage tab's newly selected horizon to explain a previously created job.
  const flush=()=>new Promise(resolve=>setImmediate(resolve));
  const predictionFor=(rows,stamp,version='snapshot-v1')=>({status:'ready',asOf:stamp,
    demandPolicy:{profileVersion:version,referenceEnd:'2026-03-31'},
    stations:rows.map(s=>({...s,stockNow:s.stock,asOf:stamp,modelStatus:'ready'}))});
  const liveFixtures=changes=>withDonorOffset().map(row=>{
    const updated={...row,...(changes[row.id]||{})};
    for(const h of [30,60])updated['demand'+h]=profile(updated.stock,h,row['demand'+h].targetStock);
    return updated;
  });
  const prepareFresh=async(horizon=30,target='S2')=>{
    const rows=withDonorOffset();
    ui.set({stations:rows,receivedAt:at,selected:[target],job:null,pendingEdits:false,calculating:false,tab:'risk',map:null,
      predictions:predictionFor(rows,at)});
    elements.get('#modelHorizon').value=String(horizon);
    ui.evaluateConditions(true,true);
    context.fetch=async()=>({ok:false,json:async()=>({})});
    ui.prepareJob();await flush();
    assert(ui.get().job?.status==='ready','Regression fixture produces a ready work plan');
    return clone(ui.get().job);
  };
  const mapCalls={clear:0,route:0,fit:0,sets:[],highlights:0};
  const mapSpy={clearRoute(){mapCalls.clear++;},setRoute(){mapCalls.route++;},
    setStations(rows,horizon,threshold,options){mapCalls.sets.push({rows:clone(rows),horizon,options:clone(options||{})});},
    fitStations(){mapCalls.fit++;},highlightStep(){mapCalls.highlights++;},invalidate(){},closeStationPopup(){}};

  await prepareFresh();
  elements.get('#startStation').value='D';elements.get('#initialLoad').value='3';elements.get('#vehicleCapacity').value='25';
  ui.executionEdited();
  const editRefreshAt=new Date(Date.parse(at)+4000).toISOString(),editRows=liveFixtures({D:{stock:35}});
  context.fetch=async url=>({ok:true,json:async()=>url==='/api/stations'?{receivedAt:editRefreshAt,stations:editRows}:predictionFor(editRows,editRefreshAt)});
  await ui.loadStations();
  assert(elements.get('#startStation').value==='D'&&elements.get('#initialLoad').value==='3'&&elements.get('#vehicleCapacity').value==='25',
    'Live refresh preserves unsaved start station, load, and capacity controls');
  assert(ui.get().pendingEdits,'Preserving edited controls does not mark the old plan fresh');

  const missingOrigin=await prepareFresh();missingOrigin.plan.options.startStationId='MISSING';
  storage.set('tashu-ui.activeWorkV3',JSON.stringify(missingOrigin));ui.restoreJob();
  context.fetch=async url=>({ok:true,json:async()=>url==='/api/stations'?{receivedAt:editRefreshAt,stations:editRows}:predictionFor(editRows,editRefreshAt)});
  await ui.loadStations();
  assert(elements.get('#startStation').value==='MISSING'&&elements.get('#startStation').innerHTML.includes('현재 조회 없음'),
    'Restoring a removed departure station preserves its identity instead of selecting a different origin');
  await ui.calculateJob();
  assert(ui.get().pendingReason.includes('출발 대여소')&&ui.get().job.plan.options.startStationId==='MISSING',
    'Recalculation requires an explicit replacement for an unavailable departure station');

  const atomicJob=await prepareFresh();
  const atomicRows=liveFixtures({S2:{stock:2},D:{stock:50}}),atomicAt=new Date(Date.parse(at)+5000).toISOString();
  let releasePrediction;
  context.fetch=async url=>url==='/api/stations'?{ok:true,json:async()=>({receivedAt:atomicAt,stations:atomicRows})}:
    new Promise(resolve=>{releasePrediction=resolve;});
  const atomicRefresh=ui.loadStations();await flush();
  assert(ui.get().loading&&ui.get().receivedAt===at&&ui.get().stations.find(s=>s.id==='S2').stock===7,
    'New station packet is not published before its matching prediction finishes');
  assert(ui.get().stations.find(s=>s.id==='S2').demand30!==null,
    'Pending refresh does not temporarily strip the old coherent demand data');
  ui.set({selected:['S3']});ui.prepareJob();
  assert(ui.get().job.id===atomicJob.id&&ui.get().job.meta.demands[0].stationId==='S2',
    'Preparing a job during refresh cannot replace the existing work plan with partial data');
  assert(elements.get('#startJob').disabled,'A pending inventory refresh blocks work start');
  ui.transition('start');await ui.calculateJob();
  assert(ui.get().job.id===atomicJob.id&&ui.get().job.status==='ready'&&!ui.get().calculating,
    'Start and recalculate handlers also reject a partially received refresh');
  releasePrediction({ok:true,json:async()=>predictionFor(atomicRows,atomicAt)});await atomicRefresh;
  assert(ui.get().receivedAt===atomicAt&&ui.get().stations.find(s=>s.id==='S2').stock===2&&ui.get().stations.find(s=>s.id==='S2').demand30.replenish===8,
    'The matching stock and demand packet becomes visible together');

  const snapshotJob=await prepareFresh(60);
  assert(snapshotJob.meta.stationSnapshots&&ui.jobStation('S2').stock===7,
    'A work plan stores the inventory snapshot used by its route');
  const snapshotDonorId=snapshotJob.steps.find(s=>s.type==='pickup').stationId;
  const snapshotDonorStock=ui.jobStation(snapshotDonorId).stock;
  // Change the monitoring horizon and live packet without editing this 60m job.
  elements.get('#modelHorizon').value='30';ui.set({tab:'rebalance',map:mapSpy});ui.renderMap(true);
  const beforeMap={clear:mapCalls.clear,route:mapCalls.route,fit:mapCalls.fit};
  const snapshotRefreshAt=new Date(Date.parse(at)+6000).toISOString(),snapshotRows=liveFixtures({S2:{stock:1},[snapshotDonorId]:{stock:60}});
  context.fetch=async url=>({ok:true,json:async()=>url==='/api/stations'?{receivedAt:snapshotRefreshAt,stations:snapshotRows}:predictionFor(snapshotRows,snapshotRefreshAt)});
  await ui.loadStations();
  assert(ui.visibleStations().find(s=>s.id==='S2').stock===7&&ui.jobStation(snapshotDonorId).stock===snapshotDonorStock,
    'Old work route markers retain planned inventory instead of mixing in latest live stock');
  const plotted=mapCalls.sets[mapCalls.sets.length-1];
  assert(plotted.rows.find(s=>s.id==='S2').stock===7&&plotted.options.inventoryLabel==='계획 당시 재고',
    'Map markers explicitly identify the work-plan inventory snapshot');
  assert(mapCalls.clear===beforeMap.clear&&mapCalls.route===beforeMap.route&&mapCalls.fit===beforeMap.fit,
    'Live refresh does not clear, redraw, or refit an unchanged work route');
  ui.showStation('S2');
  assert(elements.get('#detailContent').innerHTML.includes('60분 대응')&&elements.get('#detailContent').innerHTML.includes('계획 당시 7'),
    'Work-route detail uses the 60m job context and planned stock after the monitoring tab changes to 30m');

  // Two asynchronous route requests may finish in reverse order; only the
  // current job owns the response, even when both use the same stock timestamp.
  ui.set({map:null});await prepareFresh();
  const routeReplies=[];
  context.fetch=()=>new Promise(resolve=>routeReplies.push(resolve));
  ui.set({selected:['S2'],job:null,pendingEdits:false,calculating:false,tab:'risk'});ui.evaluateConditions(true,true);ui.prepareJob();
  assert(routeReplies.length===1&&ui.get().calculating,'Route A starts an asynchronous road request');
  ui.set({selected:['S3']});ui.evaluateConditions(true,true);ui.prepareJob();
  assert(routeReplies.length===2&&ui.get().job.meta.demands[0].stationId==='S3','Route B replaces A with a different selected target');
  const fastRoad={...road,legs:[{durationSeconds:30},{durationSeconds:30}],marker:'B'};
  routeReplies[1]({ok:true,json:async()=>fastRoad});await flush();
  const acceptedB=clone(ui.get().job);
  routeReplies[0]({ok:true,json:async()=>({...fastRoad,marker:'A'})});await flush();
  assert(ui.get().job.id===acceptedB.id&&ui.get().job.meta.demands[0].stationId==='S3'&&ui.get().job.plan.road.marker==='B',
    'A late route A response cannot overwrite the newer route B job');

  let releaseVersionRoad;
  ui.set({selected:['S2'],job:null,pendingEdits:false,calculating:false,tab:'risk',predictions:predictionFor(withDonorOffset(),at)});
  ui.evaluateConditions(true,true);
  context.fetch=()=>new Promise(resolve=>{releaseVersionRoad=resolve;});ui.prepareJob();
  ui.set({predictions:predictionFor(withDonorOffset(),at,'replacement-policy')});
  releaseVersionRoad({ok:true,json:async()=>fastRoad});await flush();
  assert(ui.get().job.status==='draft'&&!ui.get().job.plan&&ui.get().pendingEdits&&!ui.get().calculating,
    'A policy change rejects an in-flight route even when the inventory receipt time is unchanged');
  assert(/모델/.test(ui.get().pendingReason),'Policy-change invalidation is identified separately from stock refresh');

  // Clearing a draft also invalidates its pending network request, while an
  // in-progress work record remains protected from reset.
  let releaseResetRoad;
  ui.set({selected:['S2'],job:null,pendingEdits:false,calculating:false,tab:'risk'});ui.evaluateConditions(true,true);
  context.fetch=()=>new Promise(resolve=>{releaseResetRoad=resolve;});ui.prepareJob();
  const resetToken=ui.get().calcId;ui.resetJob();
  assert(ui.get().job===null&&!ui.get().calculating&&ui.get().calcId>resetToken,
    'Reset clears an unfinished job and invalidates its pending route request');
  releaseResetRoad({ok:true,json:async()=>fastRoad});await flush();
  assert(ui.get().job===null,'A late response cannot resurrect a reset work route');
  const protectedJob=await prepareFresh();ui.transition('start');const runningId=ui.get().job.id;
  ui.resetJob();
  assert(ui.get().job.id===runningId&&ui.get().job.status==='running','Reset preserves an active work record');
  ui.transition('pause');ui.resetJob();
  assert(ui.get().job.id===runningId&&ui.get().job.status==='paused','Reset preserves a paused work record');
  ui.transition('cancel');ui.resetJob();
  assert(ui.get().job===null,'A cancelled work plan can be cleared for a new selection');

  let eventQuery;
  context.fetch = async url => {
    eventQuery = new URLSearchParams(url.split('?')[1]);
    return {ok:true,json:async()=>({collectedAsOf:'2026-11-18',total:1,events:[
      {title:'<대전 행사>',date:'2026-11-20',eventType:'축제',venue:'중앙시장',distanceKm:0.4,sourceUrl:'https://example.com/event'},
    ]})};
  };
  const eventAt = '2026-11-20T09:00:00.000Z';
  ui.set({stations:fixtures(),receivedAt:eventAt,tab:'risk'});
  elements.get('#modelHorizon').value = '60';
  ui.showStation('S2');
  elements.get('#nearbyEvents').onclick();
  await flush();
  assert(eventQuery.get('lat')==='36.35' && eventQuery.get('from')===eventAt &&
    eventQuery.get('to')==='2026-11-20T10:00:00.000Z', 'Station event search uses the station and selected horizon');
  const eventMarkup = elements.get('#eventResults').innerHTML;
  assert(eventMarkup.includes('&lt;대전 행사&gt;') && eventMarkup.includes('시간 미확인') &&
    eventMarkup.includes('https://example.com/event'), 'Event results show escaped titles, schedule precision, and citation');

  elements.get('#eventMonthly').checked = true;
  elements.get('#eventMonth').value = '2026-11';
  elements.get('#eventQuery').value = '대전';
  elements.get('#eventIncludeSimulated').checked = true;
  ui.updateEventPeriod();
  assert(elements.get('#eventDate').disabled && !elements.get('#eventMonthField').hidden, 'Month mode enables only the month input');
  await ui.submitEventSearch({preventDefault() {}});
  assert(eventQuery.get('month')==='2026-11' && !eventQuery.has('date') && eventQuery.get('q')==='대전' &&
    eventQuery.get('include_simulated')==='1', 'Month search submits the selected calendar month and filters');
  assert(elements.get('#eventStatus').textContent.includes('2026년 11월'), 'Month results show the selected period');

  const assistantCalls = [];
  context.fetch = async (url, options) => {
    assistantCalls.push({url, body:JSON.parse(options.body), method:options.method});
    return {ok:true,json:async()=>({answer:'<b>기본 5대</b>', generated:false, asOf:eventAt,
      stationEvidence:{baseReplenish:5, additionalBikes:null, suggestedReplenish:5},
      sources:[{title:'<행사 안내>',url:'https://example.com/event'}, {title:'위험 주소',url:'javascript:alert(1)'}]})};
  };
  await elements.get('#explainStationBtn').onclick();
  assert(assistantCalls[0].url==='/api/assistant' && assistantCalls[0].method==='POST' &&
    assistantCalls[0].body.stationId==='S2' && assistantCalls[0].body.horizonMinutes===60, 'Station assistant uses the selected station and horizon');
  assert(elements.get('#stationAssistantAnswer').textContent==='<b>기본 5대</b>', 'Assistant answer renders as text');
  assert(elements.get('#stationAssistantMetrics').innerHTML.includes('근거 부족') &&
    elements.get('#stationAssistantStatus').textContent.includes('AI 답변 미생성'), 'Missing uplift and fallback answer are labeled');
  assert(elements.get('#stationAssistantSources').innerHTML.includes('&lt;행사 안내&gt;') &&
    !elements.get('#stationAssistantSources').innerHTML.includes('javascript:'), 'Assistant citations use escaped HTTP links');

  ui.set({job:protectedJob});
  await ui.openAssistant('briefing');
  await ui.openAssistant('work_summary');
  elements.get('#rebalanceChatInput').value = ' 이 작업안의 다음 방문은? ';
  await ui.askAssistant({preventDefault() {}});
  assert(assistantCalls.slice(1).map(call=>call.body.mode).join(',')==='briefing,work_summary,chat', 'Assistant supports briefing, work summary and Q&A modes');
  const chat = assistantCalls.at(-1).body;
  assert(chat.question==='이 작업안의 다음 방문은?' &&
    chat.plan.steps[0].type===protectedJob.steps[0].type &&
    chat.plan.steps[0].loadAfter===protectedJob.steps[0].loadAfter &&
    chat.plan.completedSteps===protectedJob.cursor, 'Q&A sends actual work plan steps and progress');
  assert(!ids.has('rebalanceQuestionBtn') && elements.get('#rebalanceChatMessages').innerHTML.includes('이 작업안의 다음 방문은?') &&
    elements.get('#rebalanceChatMessages').innerHTML.includes('&lt;b&gt;기본 5대&lt;/b&gt;'), 'Inline chat renders escaped question and answer');
  elements.get('#rebalanceChatInput').value = '어제 오후 6시 재고는?';
  await ui.askAssistant({preventDefault() {}});
  assert(elements.get('#rebalanceChatMessages').innerHTML.includes('이 작업안의 다음 방문은?') &&
    elements.get('#rebalanceChatMessages').innerHTML.includes('어제 오후 6시 재고는?'), 'Inline chat preserves previous turns');
  ui.set({job:null});ui.renderExecution();
  assert(elements.get('#rebalanceChat').parentElement===elements.get('#emptyChatHost'), 'Chat is available before planning a route');
  ui.set({job:protectedJob});ui.renderExecution();
  assert(elements.get('#rebalanceChat').parentElement===elements.get('#executionChatHost') &&
    html.indexOf('id="executionMapHost"')<html.indexOf('id="executionChatHost"'), 'Chat moves beneath the route map');

  const dialogReplies = [];
  context.fetch = () => new Promise(resolve => {dialogReplies.push(resolve);});
  const previousAnswer = ui.openAssistant('briefing');
  const latestAnswer = ui.openAssistant('work_summary');
  dialogReplies[1]({ok:true,json:async()=>({answer:'현재 작업 요약'})});
  await latestAnswer;
  dialogReplies[0]({ok:true,json:async()=>({answer:'이전 브리핑'})});
  await previousAnswer;
  assert(elements.get('#assistantAnswer').textContent==='현재 작업 요약', 'A late briefing cannot overwrite the current summary');
  context.fetch = async url => {
    assert(url==='/api/activity/today', 'Daily overview uses the activity endpoint');
    return {ok:true,json:async()=>({date:'2026-11-18',status:'ready',rentalCount:null,observedDecrease:20,observedIncrease:16,
      observedFrom:'2026-11-18T09:00:00Z',observedThrough:'2026-11-18T09:30:00Z',excludedGaps:1,
      topStations:[{id:'ST1',name:'<대전역>',movement:7,decrease:4,increase:3},
        {id:'ST2',name:'시청',movement:3,decrease:0,increase:3}]})};
  };
  await ui.loadTodayActivity();
  assert(elements.get('#dailyRentals').textContent==='실시간 집계 미제공' &&
    elements.get('#dailyStockDecrease').textContent==='20대', 'Daily overview keeps exact rental count distinct from inventory decreases');
  assert(elements.get('#dailyTopStations').innerHTML.includes('&lt;대전역&gt;') &&
    elements.get('#dailyActivityWindow').textContent.includes('수집 공백 1구간 제외'), 'Ranking and collection coverage are displayed');
  assert(!elements.get('#dailyActivityMix').hidden && elements.get('#dailyActivityMix').innerHTML.includes('55.56%') &&
    elements.get('#dailyTopStations').innerHTML.includes('42.86%'), 'Mix bar shows global proportions and ranking bars share the top station scale');
  context.fetch = async () => ({ok:true,json:async()=>({status:'insufficient',topStations:[]})});
  await ui.loadTodayActivity();
  assert(elements.get('#dailyActivityMix').hidden && !elements.get('#dailyActivityEmpty').hidden &&
    elements.get('#dailyStockDecrease').textContent==='—', 'Insufficient observations hide the bars and show the collection state');

  const requestsDuringLimit = [];
  const snapshotPacket = {dataMode:'snapshot',receivedAt:eventAt,stations:fixtures(),notice:'타슈 API의 일일 호출 한도를 초과했습니다.'};
  ui.set({tab:'overview',job:null});
  context.fetch = async url => {
    requestsDuringLimit.push(url);
    if(url==='/api/stations')return {ok:true,json:async()=>snapshotPacket};
    if(url==='/api/weather')return {ok:true,json:async()=>({status:'live',temperature:9})};
    throw Error('Unexpected request during stock fallback');
  };
  await ui.loadStations();
  await flush();
  assert(requestsDuringLimit.includes('/api/weather') && !requestsDuringLimit.includes('/api/predictions') &&
    elements.get('#weatherTemperature').textContent==='9.0°C', 'Archive fallback keeps current weather and skips stock predictions');
  assert(elements.get('#mapCaption').textContent==='마지막 저장 재고' &&
    elements.get('#dataStatus').textContent===snapshotPacket.notice &&
    elements.get('#dataFreshness').textContent.includes('2026-11-20'), 'Archive stock is labeled with its original receipt time');
  assert(elements.get('#prepareJob').disabled && ui.get().assessment===null &&
    ui.get().stations[0].demand30===null, 'Archive fallback cannot prepare a new rebalancing plan');
  context.fetch = async url => {
    if(url==='/api/stations')return {ok:true,json:async()=>({...snapshotPacket,dataMode:'live'})};
    if(url==='/api/predictions')return {ok:true,json:async()=>({status:'ready',asOf:eventAt,stations:[]})};
    throw Error('Unexpected recovery request');
  };
  await ui.loadStations();
  assert(elements.get('#mapCaption').textContent==='현재 재고' &&
    !contextRow.classList.contains('has-error'), 'Fresh live inventory clears the archive mode');

  const quota = {retryMinutes:15,maxRetries:0,quotaLimited:false};
  const archivedPacket = {receivedAt:eventAt,observedAt:eventAt,exportedAt:eventAt};
  let developerPost,developerList,developerEditable=false;
  elements.get('#developerSnapshotKind').value='stock';
  context.fetch = async (url, options) => {
    if(url.endsWith('/status'))return {ok:true,json:async()=>({quota,canEdit:developerEditable,
      collector:{running:true,intervalSeconds:60,lastCycleAt:eventAt},
      archive:{stock:{count:7,lastReceivedAt:eventAt},weather:{count:1,lastReceivedAt:eventAt},pendingExports:0},
      providers:[{name:'타슈 재고 API',status:'ok',credential:developerEditable
        ? {configured:true,masked:'••••••••ABCD',source:'서버 자격 증명'} : {configured:true}}]})};
    if(url.includes('/snapshots')){
      developerList=new URLSearchParams(url.split('?')[1]);
      return {ok:true,json:async()=>({items:[archivedPacket],nextBefore:'next'})};
    }
    developerPost=JSON.parse(options.body);
    return {ok:true,json:async()=>({...quota,...developerPost})};
  };
  context.location.hash='#developerOperations';
  ui.switchTab('developer');
  await flush();
  assert(!elements.get('#developerContent').hidden && elements.get('#developerSnapshotRows').innerHTML.includes('저장 완료') &&
    elements.get('#developerProviders').innerHTML.includes('설정됨'), 'Public developer tab renders snapshots and provider status');
  await ui.saveDeveloperSettings({preventDefault() {}});
  assert(developerPost===undefined && elements.get('#developerSaveActions').hidden &&
    elements.get('#developerRetryMinutes').readOnly, 'Public developer tab cannot change retry settings');
  developerEditable=true;
  await ui.refreshDeveloper(true);
  await flush();
  assert(!elements.get('#developerContent').hidden && elements.get('#developerProviders').innerHTML.includes('••••••••ABCD') &&
    elements.get('#developerSnapshotRows').innerHTML.includes('저장 완료'), 'Private developer tab renders archive, service state, and the masked key');
  await ui.loadDeveloperSnapshots(false);
  assert(developerList.get('before')==='next', 'Load more uses the archive cursor');
  elements.get('#developerRetryMinutes').value='20';
  elements.get('#developerMaxRetries').value='2';
  await ui.saveDeveloperSettings({preventDefault() {}});
  assert(developerPost.retryMinutes===20&&developerPost.maxRetries===2&&
    elements.get('#developerSaveStatus').textContent==='설정을 저장했습니다.', 'Retry settings can be changed and saved');
  console.log('PASS: '+passed+' UI contract checks');
  return passed;
};

if (require.main === module) module.exports().catch(error=>{console.error(error);process.exitCode=1;});
