(() => {
  'use strict';
  const icons = {
    dashboard:'<rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/>',
    chart:'<path d="M4 4v16h17M7 15l4-5 4 2 6-8"/><path d="M17 4h4v4"/>',
    route:'<circle cx="6" cy="5" r="2"/><circle cx="18" cy="19" r="2"/><path d="M8 5h8a4 4 0 0 1 0 8H8a3 3 0 0 0 0 6h8"/>',
    history:'<path d="M3 11a9 9 0 1 1 2 7M3 5v6h6M12 7v5l3 2"/>',
    settings:'<path d="m10 3-.5 2.3-2 .9-2-.8-2 3.4 1.7 1.5V13l-1.7 1.5 2 3.4 2-.8 2 .9.5 2.3h4l.5-2.3 2-.9 2 .8 2-3.4-1.7-1.5v-2.7L21 8.8l-2-3.4-2 .8-2-.9L14 3z"/><circle cx="12" cy="11.7" r="3"/>',
    help:'<circle cx="12" cy="12" r="9"/><path d="M9 9a3 3 0 0 1 6 .5c0 2-3 2-3 4M12 17h.01"/>',
    bell:'<path d="M18 8a6 6 0 0 0-12 0c0 7-3 7-3 9h18c0-2-3-2-3-9M10 21h4"/>',
    search:'<circle cx="10.5" cy="10.5" r="6.5"/><path d="m16 16 5 5"/>',
    refresh:'<path d="M20 8a8 8 0 0 0-14-3L3 8M3 3v5h5M4 16a8 8 0 0 0 14 3l3-3M16 16h5v5"/>',
    pin:'<path d="M19 10c0 5-7 11-7 11S5 15 5 10a7 7 0 1 1 14 0Z"/><circle cx="12" cy="10" r="2.5"/>',
    bike:'<circle cx="5.5" cy="16.5" r="4"/><circle cx="18.5" cy="16.5" r="4"/><path d="m5.5 16.5 5-9 4 9h-9l4-7H17m1.5 7-3-13h-3M8 5h4"/>',
    alert:'<path d="m10.2 4-8 14a2 2 0 0 0 1.7 3h16.2a2 2 0 0 0 1.7-3l-8-14a2 2 0 0 0-3.6 0ZM12 9v5M12 17h.01"/>',
    clock:'<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
    layers:'<path d="m12 3 10 5-10 5L2 8zM2 12l10 5 10-5M2 16l10 5 10-5"/>',
    map:'<path d="m3 5 6-2 6 2 6-2v16l-6 2-6-2-6 2zM9 3v16M15 5v16"/>',
    list:'<path d="M9 5h12M9 12h12M9 19h12M3 5h.01M3 12h.01M3 19h.01"/>',
    chevron:'<path d="m6 9 6 6 6-6"/>',
    locate:'<circle cx="12" cy="12" r="6"/><circle cx="12" cy="12" r="2"/><path d="M12 2v3M12 19v3M2 12h3M19 12h3"/>',
    download:'<path d="M12 3v12m-5-5 5 5 5-5M4 16v5h16v-5"/>',
    left:'<path d="m15 6-6 6 6 6"/>',right:'<path d="m9 6 6 6-6 6"/>',
    close:'<path d="m6 6 12 12M6 18 18 6"/>',check:'<path d="m5 12 4 4L20 5"/>',
    sun:'<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M2 12h2M20 12h2M5 5l1 1M18 18l1 1M5 19l1-1M18 6l1-1"/>',
    moon:'<path d="M20 15.5A9 9 0 0 1 8.5 4 9 9 0 1 0 20 15.5Z"/>',
    thermometer:'<path d="M9 14.8V5a3 3 0 0 1 6 0v9.8a5 5 0 1 1-6 0Z"/><path d="M12 8v9"/><circle cx="12" cy="18" r="1"/>',
    rain:'<path d="M7 14a4 4 0 1 1 .7-7.9A5 5 0 0 1 17 7a3.5 3.5 0 1 1 .5 7H7Z"/><path d="m8 17-1 3m6-3-1 3m6-3-1 3"/>',
    wind:'<path d="M3 8h12a3 3 0 1 0-3-3M2 12h17a2 2 0 1 1-2 2M4 16h7a3 3 0 1 1-3 3"/>',
    droplet:'<path d="M12 3c-2 3-7 7-7 11a7 7 0 0 0 14 0c0-4-5-8-7-11Z"/><path d="M8 14a4 4 0 0 0 4 4"/>',
    info:'<circle cx="12" cy="12" r="9"/><path d="M12 11v6M12 7h.01"/>'
  };
  const $=s=>document.querySelector(s), $$=s=>[...document.querySelectorAll(s)];
  const icon=name=>`<svg class="icon" viewBox="0 0 24 24" aria-hidden="true">${icons[name]||icons.info}</svg>`;
  const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const read=(key,fallback)=>{try{const raw=localStorage.getItem('tashu-ui.'+key);return raw===null?fallback:JSON.parse(raw);}catch{return fallback;}};
  const write=(key,value)=>{try{localStorage.setItem('tashu-ui.'+key,JSON.stringify(value));}catch{toast('이 브라우저에서는 기록을 저장할 수 없습니다.');}};
  const fmt=v=>Number.isFinite(v)?`${v}대`:'—';
  const forecastFmt=v=>Number.isFinite(v)?`${v.toFixed(1)}대`:'—';
  let stations=[], receivedAt=null, lastSuccessAt=null, loading=false, map=null;
  let predictions=null, predictionError='', predictionLoading=false;
  let snapshotInventory=false, snapshotWeather=null;
  const mode='demand';
  let tab='overview', district='전체 지역', status='all', query='', page=1;
  let assessment=null, selected=new Set(), selectionSnapshot=null, conditionsDirty=false, job=null, calculating=false, calcId=0, pendingEdits=false, pendingReason='';
  let restoreVehicleInputs=false, renderedMap=null, renderedRouteKey=null, renderedStationKey=null;
  let archived=read('workHistory',[]);if(!Array.isArray(archived))archived=[];
  let threshold=Number(read('threshold',3));if(![2,3,5].includes(threshold))threshold=3;
  const savedSettings=read('predictionSettings',{district:'전체 지역',horizonMinutes:30});
  let theme=read('theme','dark');if(!['dark','light'].includes(theme))theme='dark';
  const byId=id=>stations.find(s=>s.id===id);
  function jobStation(id){
    const saved=job?.meta?.stationSnapshots?.find(s=>s.id===id);if(saved)return saved;
    const step=job?.steps?.find(s=>s.stationId===id);if(!step)return null;
    const demand=job.meta?.demands?.find(d=>d.stationId===id);
    // Old saved jobs did not store station evidence. Do not fill that gap with
    // today's stock or manufacture a zero for a historical donor.
    return {id,name:step.name,lat:step.lat,lng:step.lng,district:'저장된 작업안',address:'',
      stock:Number.isInteger(demand?.baselineStock)?demand.baselineStock:null,modelStatus:'unavailable'};
  }
  const kind=value=>value===0?'empty':value<=threshold?'low':'normal';
  const jobStatus={ready:'준비',running:'진행 중',paused:'일시 정지',completed:'완료',cancelled:'취소'};
  let toastTimer;
  function toast(message){$('#toastText').textContent=message;$('#toast').hidden=false;clearTimeout(toastTimer);toastTimer=setTimeout(()=>$('#toast').hidden=true,4200);}
  function openDialog(id){const d=$(id);if(!d.open)d.showModal();}
  function int(id,min=0,max=200){const raw=$(id).value.trim(),v=Number(raw);if(!raw||!Number.isInteger(v)||v<min||v>max)throw Error(`${$(id).getAttribute('aria-label')||$(id).closest('label')?.textContent||'입력값'}을 ${min}~${max}의 정수로 입력하세요.`);return v;}
  function applyTheme(value){theme=value;document.body.dataset.theme=value;$('#themeSelect').value=value;$('#themeLabel').textContent=value==='dark'?'라이트':'다크';$('#themeToggle').setAttribute('aria-label',value==='dark'?'라이트 모드로 전환':'다크 모드로 전환');$('#themeToggle').firstElementChild.innerHTML=icon(value==='dark'?'sun':'moon');document.querySelector('meta[name="theme-color"]').content=value==='dark'?'#0c121c':'#f3f6fa';write('theme',theme);}
  function visibleStations(){
    if(tab==='risk')return assessment?assessment.rows.map(r=>byId(r.stationId)).filter(Boolean):[];
    if(tab==='rebalance')return job?.steps?[...new Set(job.steps.map(s=>s.stationId))].map(jobStation).filter(Boolean):[];
    return stations.filter(s=>(district==='전체 지역'||s.district===district)&&(status==='all'||kind(s.stock)===status)&&(!query||`${s.name} ${s.id} ${s.district}`.toLowerCase().includes(query)));
  }
  function updateMonitor(){
    const region=stations.filter(s=>district==='전체 지역'||s.district===district);
    const total=region.length, stock=region.reduce((n,s)=>n+s.stock,0);
    const empty=region.filter(s=>s.stock===0).length, low=region.filter(s=>s.stock>0&&s.stock<=threshold).length, normal=total-empty-low;
    const percent=count=>total?100*count/total:0;
    $('#totalStations').textContent=stations.length?total.toLocaleString():'—';$('#totalStock').textContent=stations.length?stock.toLocaleString():'—';
    $('#emptyCount').textContent=stations.length?empty.toLocaleString():'—';$('#lowCount').textContent=stations.length?low.toLocaleString():'—';$('#thresholdLabel').textContent=`1–${threshold}대`;
    $('#averageStock').textContent=total?`${(stock/total).toFixed(1)}대`:'—';
    $('#stationMix').innerHTML=total?[[empty,'empty'],[low,'low'],[normal,'normal']].map(([count,name])=>`<span class="mix-${name}" style="width:${percent(count).toFixed(3)}%"></span>`).join(''):'';
    $('#stationMix').setAttribute('aria-label',total?`대여소 ${total}곳 중 자전거 없음 ${empty}곳, 부족 주의 ${low}곳, 정상 ${normal}곳`:'대여소 재고 상태 분포: 수신 대기');
    for(const [id,count,label] of [['emptyGauge',empty,'자전거 없는 대여소'],['lowGauge',low,'부족 주의 대여소']]){
      const share=percent(count), display=total?`${share.toFixed(1)}%`:'—';
      $('#'+id).innerHTML=`<svg class="stat-ring" viewBox="0 0 64 64" aria-hidden="true"><circle class="ring-track" cx="32" cy="32" r="26"/><circle class="ring-value" cx="32" cy="32" r="26" pathLength="100" stroke-dasharray="${share.toFixed(3)} 100" stroke-opacity="${share>0?1:0}"/></svg><span class="stat-percent">${display}</span>`;
      $('#'+id).setAttribute('aria-label',total?`${label} 비율 ${display}`:`${label} 비율: 수신 대기`);
    }
  }
  function activitySegments(decrease, increase, scale) {
    const valid = value => Number.isInteger(value) && value >= 0;
    if (!valid(decrease) || !valid(increase) || scale <= 0 || decrease + increase > scale) return '';
    const width = value => (100 * value / scale).toFixed(2);
    return `<span class="daily-bar-down" style="width:${width(decrease)}%"></span><span class="daily-bar-up" style="width:${width(increase)}%"></span>`;
  }
  let dailyActivityPending = false;
  async function loadTodayActivity() {
    if (dailyActivityPending || location.protocol === 'file:') return;
    dailyActivityPending = true;
    const period = $('#dailyActivityWindow'), top = $('#dailyTopStations'), empty = $('#dailyActivityEmpty');
    const mix = $('#dailyActivityMix');
    try {
      const response = await fetch('/api/activity/today', {signal:AbortSignal.timeout(8000)});
      if (!response.ok) throw Error();
      const activity = await response.json();
      if (!Array.isArray(activity.topStations)) throw Error();
      const count = (value, unit) => Number.isInteger(value) && value >= 0 ? value.toLocaleString('ko-KR') + unit : '—';
      $('#dailyRentals').textContent = activity.rentalCount == null ? '실시간 집계 미제공' : count(activity.rentalCount, '건');
      $('#dailyStockDecrease').textContent = count(activity.observedDecrease, '대');
      $('#dailyStockIncrease').textContent = count(activity.observedIncrease, '대');
      const from = new Date(activity.observedFrom), through = new Date(activity.observedThrough);
      const date = typeof activity.date === 'string' ? activity.date + ' · ' : '';
      const hasWindow = activity.observedFrom && activity.observedThrough && Number.isFinite(+from) && Number.isFinite(+through);
      const window = activity.status === 'ready' && hasWindow ? `관측 ${eventTimeFormat.format(from)}–${eventTimeFormat.format(through)}` : '비교할 관측 구간 부족';
      const gaps = activity.excludedGaps ? ` · 수집 공백 ${activity.excludedGaps}구간 제외` : '';
      period.textContent = `대전 전체 · ${date}${window}${gaps}`;
      const decrease = activity.observedDecrease, increase = activity.observedIncrease;
      mix.innerHTML = activitySegments(decrease, increase, decrease + increase);
      mix.hidden = !mix.innerHTML;
      const ranking = activity.topStations.filter(station => Number.isInteger(station.movement) && station.movement > 0);
      const maxMovement = Math.max(1, ...ranking.map(station => station.movement));
      top.innerHTML = ranking.map(station => {
        const breakdown = station.decrease + station.increase === station.movement
          ? activitySegments(station.decrease, station.increase, maxMovement) : '';
        const width = (100 * station.movement / maxMovement).toFixed(2);
        const bars = breakdown || `<span class="daily-bar-neutral" style="width:${width}%"></span>`;
        const detail = breakdown ? `<span class="sr-only">감소 ${count(station.decrease, '대')}, 증가 ${count(station.increase, '대')}</span>` : '';
        return `<li><span class="daily-rank-name">${esc(station.name)}</span><strong>${count(station.movement, '대')}</strong>${detail}<div class="daily-bar" aria-hidden="true">${bars}</div></li>`;
      }).join('');
      empty.hidden = ranking.length > 0;
      empty.textContent = activity.status === 'ready' ? '비교 구간에서 재고 변동이 관측되지 않았습니다.' : '관측이 두 번 이상 쌓이면 순위를 표시합니다.';
    } catch {
      period.textContent = '대전 전체 · 이용 요약 갱신 실패';
      if (!top.innerHTML) {
        empty.hidden = false;
        empty.textContent = '이용 요약을 불러오지 못했습니다.';
      }
    } finally {
      dailyActivityPending = false;
    }
  }
  function renderMap(fit=false){
    const list=visibleStations();$('#mapCount').textContent=new Set(list.map(s=>s.id)).size.toLocaleString('ko-KR');
    $('#mapEmpty').hidden=list.length>0||loading;$('#mapEmpty').textContent=tab==='risk'?'조건에 맞는 보충 대상이 없습니다.':'표시할 대여소가 없습니다.';
    const inventoryLabel=tab==='rebalance'?'계획 당시 재고':snapshotInventory?'마지막 저장 재고':'현재 재고';
    if(tab==='overview'){
      $('#mapLegendNote').textContent=snapshotInventory?'마지막 저장 재고':'현재 API 재고';
      $('#mapCaption').textContent=inventoryLabel;
      $('#mapBottomNote').textContent=snapshotInventory?'대여소 선택 시 저장 재고 보기':'대여소 선택 시 이름 · 대여 가능 수';
    }
    if(!map)return;
    if(renderedMap!==map){renderedMap=map;renderedRouteKey=null;renderedStationKey=null;}
    const route=tab==='rebalance'?job?.plan?.mapRoute:null;
    const key=tab==='rebalance'?`plan:${job?.id||job?.meta?.createdAt||'empty'}`:tab;
    const stationKey=`${key}:${threshold}`;
    if(tab!=='rebalance'||renderedStationKey!==stationKey){
      map.setStations(list,'now',threshold,{inventoryLabel});
      renderedStationKey=stationKey;
    }
    if(renderedRouteKey!==key){
      if(route)map.setRoute(route,{fit});else map.clearRoute();
      renderedRouteKey=key;
    }else if(fit&&route)map.setRoute(route,{fit:true});
    if(route&&(job.status==='running'||job.status==='paused')){const step=job.steps[job.cursor];if(step)map.highlightStep(step);}
    else if(!route&&fit&&list.length)map.fitStations(list);
  }
  function switchTab(value){
    const pages=['overview','risk','rebalance','developer'];
    if(!pages.includes(value))return;
    const previous=tab;tab=value;document.body.dataset.tab=value;
    if(value!=='overview')map?.closeStationPopup?.();
    for(const name of pages)$('#'+name+'Page').hidden=name!==value;
    $$('[data-nav]').forEach(b=>{const current=b.dataset.nav===value;b.classList.toggle('active',current);if(current)b.setAttribute('aria-current','page');else b.removeAttribute('aria-current');});
    const info={overview:['','타슈 통합 관제',''],risk:['','부족 예측',''],rebalance:['FIELD OPERATIONS','경로를 따라, 작업을 하나씩.','확정할 작업안을 확인하고 수거·공급 진행 상태를 기록하세요.'],developer:['','개발자','']}[value];
    $('#pageEyebrow').textContent=info[0];$('#pageEyebrow').hidden=!info[0];$('#pageTitle').textContent=info[1];$('#pageSubtitle').textContent=info[2];$('#pageSubtitle').hidden=!info[2];
    $('.search-box').hidden=value!=='overview';
    if(value==='developer'){showDeveloperSection();return;}
    map?.setMode?.(value);
    $('#mapDistrictWrap').hidden=value!=='overview';$('#mapFilters').hidden=value!=='overview';
    $('#mapTitle').textContent=value==='overview'?'대여소 모니터링':value==='risk'?'보충 대상 위치':'재배치 작업 경로';
    $('#mapLegendNote').textContent=value==='risk'?'위치와 실제 재고 표시':value==='rebalance'?'계획 당시 재고 · 방문 순서':'현재 API 재고';
    $('#inventoryLegend').hidden=value==='rebalance';$('#routeActionLegend').hidden=value!=='rebalance';
    $('#mapCaption').textContent=value==='rebalance'?'작업 경로':value==='risk'?'보충 대상':'현재 재고';
    $('#mapBottomNote').textContent=value==='overview'?'대여소 선택 시 이름 · 대여 가능 수':'대여소 선택 시 상세 보기 ↗';
    const host=$({overview:'#overviewMapHost',risk:'#riskMapHost',rebalance:'#executionMapHost'}[value]);host.append($('#sharedMapPanel'));
    renderModelStatus();if(value==='rebalance')renderExecution();
    requestAnimationFrame(()=>{map?.invalidate();renderMap(true);});
    if(previous==='developer'){
      if(developerSections.has(location.hash))history.replaceState(null,'',location.pathname+location.search);
      loadStations();
      if(value==='overview')loadTodayActivity();
    }
  }
  function currentSettings(){
    return {mode:'demand',horizonMinutes:int('#modelHorizon',30,60),district:$('#modelDistrict').value};
  }
  function evaluateConditions(silent=false,preserveSelection=false,appliedSettings=null){
    try{
      if(snapshotInventory)throw Error('최신 재고 수신 후 부족 예측을 사용할 수 있습니다.');
      if(!stations.length)throw Error('먼저 실제 재고를 불러와야 합니다.');
      const settings=appliedSettings||currentSettings(),previousSelection=new Set(selected),previousPage=page;
      assessment=window.TashuAssessment.evaluate(stations,settings);selectionSnapshot=JSON.parse(JSON.stringify(settings));conditionsDirty=false;
      selected=preserveSelection?new Set(assessment.rows.filter(r=>previousSelection.has(r.stationId)).map(r=>r.stationId)):new Set();page=preserveSelection?previousPage:1;
      $('#assessmentSource').textContent=assessment.sourceLabel;renderAssessment();renderSelection();if(tab==='risk')renderMap(!preserveSelection);
    }catch(e){if(!silent)toast(e.message);}
  }
  function conditionsChanged(){
    try{
      const settings=currentSettings();write('predictionSettings',settings);
      conditionsDirty=false;
      if(stations.length)evaluateConditions(false,true,settings);renderModelStatus();
    }catch(e){
      conditionsDirty=true;assessment=null;selectionSnapshot=null;selected.clear();page=1;
      renderAssessment();renderSelection();if(tab==='risk')renderMap();toast(e.message);
    }
  }
  function renderAssessment(){
    const rows=assessment?.rows||[],pages=Math.max(1,Math.ceil(rows.length/8));page=Math.min(page,pages);const start=(page-1)*8;
    $('#assessmentInventoryHeading').textContent='권장 재고';
    $('#assessmentSummary').innerHTML=assessment?`<div class="metric"><strong>${rows.length}</strong><span>곳</span></div><div class="metric"><span>보충 제안</span><strong>${assessment.summary.totalRequired}</strong><span>대</span></div><div class="metric supply"><span>수거 가능</span><strong>${assessment.summary.totalCollectable||0}</strong><span>대</span></div>`:'';
    const missing=assessment?.summary?.missingDemandCount||0,limited=assessment?.summary?.limitedDemandCount||0;
    const fallback=assessment?.summary?.fallbackDemandCount||0;
    const warnings=[missing?`수요 근거 미확인 ${missing}곳 제외`:'',fallback?`통계 보완 ${fallback}곳`:'',limited?`참고 자료가 제한적인 ${limited}곳 포함`:''].filter(Boolean);
    $('#assessmentWarnings').hidden=!warnings.length;$('#assessmentWarnings').textContent=warnings.join(' · ');$('#assessmentWarnings').title=(assessment?.warnings||[]).join(' ');
    $('#assessmentRows').innerHTML=rows.slice(start,start+8).map((r,i)=>{
      const evidence=`${r.targetSource==='model'?'시범 수요 모델':r.targetSource==='historical_fallback'?'통계 보완':'과거 수요 통계'} · 참고 관측 ${r.sampleCount}건 · 보충 권고 근거 보기`;
      const limited=r.demandStatus==='limited'?'<span class="risk-alert-badge">참고 제한</span>':'';
      return `<tr><td><input type="checkbox" data-select="${esc(r.stationId)}" aria-label="${esc(r.name)} 보충 대상으로 선택" ${selected.has(r.stationId)?'checked':''}></td><td><button data-station="${esc(r.stationId)}" title="${esc(evidence)}"><span class="station-name">${esc(r.name)}</span></button><small>${esc(r.district)}</small>${limited}</td><td>${fmt(r.actualStock)}</td><td><strong title="${esc(evidence)}">${fmt(r.targetStock)}</strong></td><td><strong class="teal">+${r.required}대</strong></td><td><span class="demand-rank">${start+i+1}</span></td></tr>`;
    }).join('');
    $('#assessmentEmpty').hidden=rows.length>0;$('#assessmentEmpty').textContent=snapshotInventory?'최신 재고 수신 후 부족 예측을 사용할 수 있습니다.':assessment?'수요 기준 보충 제안이 없습니다.':conditionsDirty?'설정을 확인하세요.':'수요 근거를 불러오는 중입니다.';
    $('#assessmentRange').textContent=rows.length?`${start+1}–${Math.min(start+8,rows.length)} / ${rows.length}개소`:'0개소';$('#riskPageNumber').textContent=page;$('#riskPrev').disabled=page<=1;$('#riskNext').disabled=page>=pages;
  }
  function selectedRows(){return (assessment?.rows||[]).filter(r=>selected.has(r.stationId));}
  function renderSelection(){
    const rows=selectedRows();$('#selectedCount').textContent=rows.length;
    $('#selectedSummary').innerHTML=rows.length?`<strong>${rows.reduce((n,r)=>n+r.required,0)}대</strong> 보충`:'대여소를 선택하세요.';
    $('#selectedTargetList').innerHTML=rows.map(r=>`<div class="selected-target"><div><strong>${esc(r.name)}</strong><small>현재 ${r.actualStock}대 → 권장 ${r.targetStock}대</small></div><span class="teal">+${r.required}</span><button data-remove="${esc(r.stationId)}" aria-label="${esc(r.name)} 선택 해제">${icon('close')}</button></div>`).join('');
    $('#prepareJob').disabled=!rows.length||loading||predictionLoading;
  }
  function populateStations(){
    const previous=restoreVehicleInputs&&job?.plan?.options?job.plan.options.startStationId:$('#startStation').value;
    $('#startStation').innerHTML=stations.slice().sort((a,b)=>a.name.localeCompare(b.name,'ko')).map(s=>`<option value="${esc(s.id)}">${esc(s.name)}</option>`).join('');
    if(previous&&!byId(previous))$('#startStation').innerHTML+=`<option value="${esc(previous)}">${esc(jobStation(previous)?.name||previous)} · 현재 조회 없음</option>`;
    if(previous)$('#startStation').value=previous;
  }
  function saveJob(){write('activeWorkV3',job);}
  function restoreJob(){
    const stored=read('activeWorkV3',null);try{if(stored&&stored.plan&&stored.meta?.demands?.length&&Array.isArray(stored.steps)&&stored.steps.length){if(['ready','running','paused','completed','cancelled'].includes(stored.status)&&Number.isInteger(stored.cursor)){job=stored;restoreVehicleInputs=true;}}}catch{job=null;}
  }
  function prepareJob(){
    if(loading||predictionLoading){toast('최신 재고와 예측을 확인 중입니다. 잠시 후 계획을 만드세요.');return;}
    if(job&&['running','paused'].includes(job.status)){toast('진행 중인 작업을 먼저 완료하거나 취소하세요.');switchTab('rebalance');return;}
    const rows=selectedRows();if(!rows.length)return;
    if(job&&['completed','cancelled'].includes(job.status))archiveJob();
    job=null;pendingEdits=true;pendingReason='수거·보충 수량과 경로를 계산하세요.';
    const demands=rows.map(r=>({stationId:r.stationId,baselineStock:r.baselineStock,deadlineMinutes:r.deadlineMinutes,targetStock:r.targetStock,required:r.required,name:r.name,priorityScore:r.priorityScore,demandSource:r.demandSource,sampleCount:r.sampleCount,targetSource:r.targetSource,modelFamily:r.modelFamily}));
    const sourceLabel=rows.some(r=>r.targetSource==='model')?'시범 수요 모델':'요일·시간대 수요';
    const draft={meta:{demands,source:`${sourceLabel} · ${selectionSnapshot.horizonMinutes}분`,mode,conditions:selectionSnapshot,receivedAt,generatedAt:predictions?.generatedAt,modelVersion:predictions?.modelVersion,demandReferenceEnd:predictions?.demandPolicy?.referenceEnd,demandProfileVersion:predictions?.demandPolicy?.profileVersion,createdAt:new Date().toISOString()},status:'draft',steps:[]};
    job=draft;restoreVehicleInputs=false;$('#startStation').value=demands[0].stationId;$('#initialLoad').value='0';$('#vehicleCapacity').value='20';switchTab('rebalance');calculateJob();
  }
  function executionEdited(){if(job?.status==='ready'||job?.status==='draft'){restoreVehicleInputs=false;pendingEdits=true;pendingReason='차량 조건이 변경됐습니다. 경로를 다시 계산하세요.';calcId++;calculating=false;renderExecution();}}
  function resetJob(){
    if(job&&['running','paused'].includes(job.status)){toast('진행 중인 작업을 먼저 완료하거나 취소하세요.');return;}
    if(job&&['completed','cancelled'].includes(job.status))archiveJob();
    calcId++;job=null;calculating=false;pendingEdits=false;pendingReason='';restoreVehicleInputs=false;
    selected.clear();saveJob();renderSelection();renderAssessment();renderExecution();renderMap();
    toast('계획을 초기화했습니다. 부족 예측에서 대여소를 다시 선택하세요.');
  }
  function dynamicStartBlocker(){
    if(job?.meta?.mode!=='demand')return '';
    if(snapshotInventory)return '최신 재고 수신 후 경로를 다시 계산하세요.';
    if(loading||predictionLoading)return '최신 재고와 예측을 확인 중입니다.';
    if(calculating)return '경로 계산을 완료해야 합니다.';
    if(pendingEdits)return pendingReason||'수거·보충 수량과 경로를 다시 계산하세요.';
    const source=Date.parse(job.meta.receivedAt),current=Date.parse(receivedAt);
    if(!Number.isFinite(source)||source!==current)return '재고가 갱신됐습니다. 수거·보충 수량과 경로를 다시 계산하세요.';
    const version=predictions?.demandPolicy?.profileVersion;
    if(version&&job.meta.demandProfileVersion!==version)return '판단 모델이 변경됐습니다. 경로를 다시 계산하세요.';
    const age=Date.now()-source;
    if(age>180000||age < -30000)return '재고 수신 시각이 오래됐거나 올바르지 않습니다. 새로고침 후 경로를 다시 계산하세요.';
    if(job.plan?.demandWindowValid!==true)return '이동·작업 시간이 수요 판단 범위를 넘습니다. 대상을 줄이거나 대응 시간을 늘려 다시 계산하세요.';
    return '';
  }
  async function calculateJob(){
    if(!job||['running','paused','completed','cancelled'].includes(job.status)){toast('새 작업안에서 경로를 계산하세요.');return;}
    if(loading||predictionLoading){toast('최신 재고와 예측 확인이 끝난 뒤 경로를 계산하세요.');return;}
    if(!stations.length||snapshotInventory){toast('최신 재고를 불러온 뒤 계산하세요.');return;}
    const token=++calcId,sourceJob=job,meta=JSON.parse(JSON.stringify(job.meta)),snapshotReceivedAt=receivedAt,snapshotVersion=predictions?.demandPolicy?.profileVersion;calculating=true;renderExecution();
    try{
      const options={startStationId:$('#startStation').value,initialLoad:int('#initialLoad',0,100),capacity:int('#vehicleCapacity',1,100),reserveStock:meta.conditions.reserveStock??3,serviceMinutes:2,speedKmh:22,dynamicDemand:meta.mode==='demand',horizonMinutes:meta.conditions.horizonMinutes??30};
      if(!byId(options.startStationId))throw Error('출발 대여소를 현재 재고에서 찾을 수 없습니다. 출발 지점을 다시 선택하세요.');
      const snapshot=JSON.parse(JSON.stringify(stations));
      meta.demands.forEach(d=>{const s=snapshot.find(s=>s.id===d.stationId);if(!s)throw Error('선택 대여소를 현재 API에서 찾을 수 없습니다.');if(options.dynamicDemand){const profile=s['demand'+options.horizonMinutes];if(!profile)throw Error('선택 대여소의 수요 근거를 다시 확인하세요.');d.targetStock=profile.targetStock;d.baselineStock=s.stock;d.required=profile.replenish;d.priorityScore=profile.priorityScore;d.demandSource=profile.source;d.sampleCount=profile.sampleCount;d.targetSource=profile.targetSource;d.modelFamily=profile.modelFamily;}});
      if(options.dynamicDemand){meta.receivedAt=snapshotReceivedAt;meta.generatedAt=predictions?.generatedAt;meta.demandReferenceEnd=predictions?.demandPolicy?.referenceEnd;meta.demandProfileVersion=predictions?.demandPolicy?.profileVersion;meta.source=`${meta.demands.some(d=>d.targetSource==='model')?'시범 수요 모델':'요일·시간대 수요'} · ${options.horizonMinutes}분`;}
      const plan=window.TashuPlanner.plan({stations:snapshot,options,demands:meta.demands.map(d=>({stationId:d.stationId,targetStock:d.targetStock,deadlineMinutes:d.deadlineMinutes,predictedStock:d.baselineStock,priorityScore:d.priorityScore}))});
      const points=plan.route.coordinates.filter((p,i,a)=>!i||p[0]!==a[i-1][0]||p[1]!==a[i-1][1]);let road=null,routeError='';
      if(points.length>=2&&points.length<=12){try{const response=await fetch('/api/routes?points='+encodeURIComponent(points.map(p=>p.join(',')).join(';')),{signal:AbortSignal.timeout(20000)});const value=await response.json();if(!response.ok)throw Error();road=value;}catch{routeError='도로 조회 실패 · 점선은 직선 연결이며 시간은 추정입니다.';}}
      else if(points.length>12)routeError='경유지가 많아 직선 연결선으로 표시합니다.';
      if(token!==calcId||job!==sourceJob)return;
      if(options.dynamicDemand&&Date.parse(snapshotReceivedAt)!==Date.parse(receivedAt)){pendingEdits=true;pendingReason='재고가 갱신됐습니다. 수거·보충 수량과 경로를 다시 계산하세요.';return;}
      if(options.dynamicDemand&&snapshotVersion!==predictions?.demandPolicy?.profileVersion){pendingEdits=true;pendingReason='판단 모델이 변경됐습니다. 경로를 다시 계산하세요.';return;}
      if(road&&road.legs?.length===points.length-1){let elapsed=0,index=0;plan.steps.forEach((s,i)=>{if(i){const prev=plan.steps[i-1];if(s.lat!==prev.lat||s.lng!==prev.lng)elapsed+=road.legs[index++].durationSeconds/60;}s.etaMinutes=elapsed;elapsed+=s.type==='start'?0:options.serviceMinutes;s.completedAtMinutes=elapsed;if(s.deadlineMinutes!==undefined)s.onTime=s.etaMinutes<=s.deadlineMinutes;});plan.durationMinutes=elapsed;}
      if(options.dynamicDemand)plan.demandWindowValid=plan.steps.filter(s=>s.type==='pickup'||s.type==='dropoff').every(s=>Number.isFinite(s.completedAtMinutes)&&s.completedAtMinutes<=options.horizonMinutes+1e-6);
      plan.road=road;plan.routeError=routeError;plan.mapRoute={geometry:road?.geometry,coordinates:plan.route.coordinates,steps:plan.steps,estimated:!road};
      const visited=new Set(plan.steps.map(s=>s.stationId));meta.stationSnapshots=snapshot.filter(s=>visited.has(s.id));
      job=window.TashuWorkflow.create(plan,meta);pendingEdits=false;pendingReason='';saveJob();renderExecution();if(tab==='rebalance')renderMap(true);
    }catch(e){if(token!==calcId||job!==sourceJob)return;toast(e.message);pendingEdits=true;pendingReason=e.message;}
    finally{if(token===calcId){calculating=false;renderExecution();}}
  }
  function renderExecution(){
    $('#workSummaryBtn').disabled=!job?.steps?.length;
    const chat = $('#rebalanceChat'), chatHost = job ? $('#executionChatHost') : $('#emptyChatHost');
    if (chat.parentElement !== chatHost) chatHost.append(chat);
    $('#executionEmpty').hidden=!!job;$('#executionContent').hidden=!job;if(!job)return;
    const draft=job.status==='draft',plan=job.plan,locked=['running','paused','completed','cancelled'].includes(job.status);
    $('#jobTitle').textContent=`${job.meta.demands.length}개 대여소 보충 작업`;$('#jobSource').textContent=job.meta.source;
    $('#jobFreshness').textContent=`계획 기준 ${job.meta.receivedAt?new Date(job.meta.receivedAt).toLocaleTimeString('ko-KR'):'—'}`;
    $('#jobStatus').textContent=locked?jobStatus[job.status]:calculating?'경로 계산 중':loading||predictionLoading?'현황 확인 중':pendingEdits||dynamicStartBlocker()?'재계산 필요':jobStatus[job.status]||'초안';
    $('#resetJob').disabled=['running','paused'].includes(job.status);
    $('#startStation').disabled=locked||calculating;$('#initialLoad').disabled=locked||calculating;$('#vehicleCapacity').disabled=locked||calculating;$('#calculateRoute').disabled=locked||calculating||loading||predictionLoading||snapshotInventory||!stations.length;
    $('#calculateRoute').innerHTML=calculating?'경로 계산 중…':icon('refresh')+'경로 계산';
    if(!draft&&plan){
      $('#executionStats').innerHTML=`<span><strong>${(plan.road?plan.road.distanceMeters/1000:plan.distanceKm).toFixed(1)}</strong>km</span><span><strong>${Math.ceil(plan.durationMinutes)}</strong>분</span><span><strong>${plan.stats.deliveredBikes}</strong>대 공급</span>`;
      const warnings=[plan.routeError,...plan.unserved.map(u=>`${u.name}: ${u.remaining}대 미충족`),...job.steps.filter(s=>s.deadlineMinutes>0&&s.etaMinutes>s.deadlineMinutes).map(s=>`${s.name}: 목표보다 약 ${Math.ceil(s.etaMinutes-s.deadlineMinutes)}분 늦음`)];
      const blockReason=!locked?dynamicStartBlocker():'';
      if(blockReason)warnings.unshift(blockReason);else if(pendingEdits&&!locked)warnings.unshift(pendingReason||'차량 조건이 변경됐습니다. 경로를 다시 계산하세요.');
      $('#routeWarnings').innerHTML=warnings.filter(Boolean).map(t=>`<p>${esc(t)}</p>`).join('');
      $('#executionNotice').textContent=`${plan.road?'실제 도로 경로':'직선거리 보정 추정'} · 실시간 교통 미반영 · 정차당 상하차 2분 가정. 차량 시작 위치와 적재량은 관리자 입력입니다.`;
      $('#jobProgress').max=job.steps.length;$('#jobProgress').value=job.cursor;$('#progressLabel').textContent=`${job.cursor} / ${job.steps.length} 단계 완료`;
      let visit=0,prev=null;
      $('#executionSteps').innerHTML=job.steps.map((s,i)=>{if(prev!==s.stationId)visit++;prev=s.stationId;const role=['start','pickup','dropoff'].includes(s.type)?s.type:'start';return `<button class="execution-step step-${role} ${i<job.cursor?'done':i===job.cursor&&job.status==='running'?'current':''}" data-focus-step="${i}"><span class="step-index">${i<job.cursor?'✓':visit}</span><span class="step-main"><strong>${esc(s.name)}</strong><small><span class="step-role">${{start:'차량 출발',pickup:'수거',dropoff:'공급'}[s.type]}${s.bikes?' '+s.bikes+'대':''}</span> · 이후 적재 ${s.loadAfter}대</small></span><span class="step-action">${i<job.cursor?'완료':`+${Math.ceil(s.etaMinutes)}분`}</span></button>`;}).join('');
    }else{$('#executionStats').innerHTML='';$('#routeWarnings').innerHTML='';$('#executionSteps').innerHTML='<div class="empty-state">차량 조건에 맞춰 경로를 계산합니다.</div>';$('#progressLabel').textContent='경로 계산 대기';$('#jobProgress').value=0;}
    $('#startJob').hidden=locked;$('#startJob').disabled=draft||pendingEdits||calculating||!plan?.stats.deliveredBikes||!!dynamicStartBlocker();
    $('#completeStep').hidden=job.status!=='running';$('#pauseJob').hidden=job.status!=='running';$('#resumeJob').hidden=job.status!=='paused';$('#cancelJob').hidden=!['ready','running','paused'].includes(job.status);
    if(job.status==='completed')$('#progressLabel').textContent='모든 단계를 완료했습니다.';
    if(job.status==='cancelled')$('#progressLabel').textContent='취소된 작업입니다.';
  }
  function archiveJob(){if(!job||!['completed','cancelled'].includes(job.status))return;archived=archived.filter(j=>j.id!==job.id);archived.unshift(job);archived=archived.slice(0,12);write('workHistory',archived);}
  function transition(action){
    if(action==='start'||(action==='advance'&&job?.status==='ready')){const reason=dynamicStartBlocker();if(reason){toast(reason);renderExecution();return;}}
    try{job=window.TashuWorkflow[action](job);saveJob();archiveJob();renderExecution();if(tab==='rebalance')renderMap();if(job.status==='completed')toast('모든 작업 단계를 완료로 기록했습니다.');}catch(e){toast(e.message);}
  }
  function showHistory(){
    const list=[...(job&&job.status!=='draft'?[job]:[]),...archived.filter(j=>j.id!==job?.id)];
    $('#historyContent').innerHTML=list.length?list.map(j=>`<article class="history-entry"><strong>${jobStatus[j.status]} · ${j.meta.demands.length}개 대여소</strong><p>${esc(j.meta.source)} · ${j.cursor}/${j.steps.length}단계 완료</p><small>${new Date(j.createdAt).toLocaleString('ko-KR')} · 브라우저 수동 기록</small></article>`).join(''):'<div class="empty-state">아직 작업 기록이 없습니다.</div>';openDialog('#historyDialog');
  }
  function referenceDate(value){return typeof value==='string'?value.slice(0,10).replace(/-/g,'.'):'—';}
  function rangeTime(value){const date=new Date(value);return Number.isFinite(date.getTime())?date.toLocaleTimeString('ko-KR',{hour:'2-digit',minute:'2-digit'}):'—';}
  const eventDateFormat = new Intl.DateTimeFormat('sv-SE', {timeZone:'Asia/Seoul', year:'numeric', month:'2-digit', day:'2-digit'});
  const eventTimeFormat = new Intl.DateTimeFormat('ko-KR', {timeZone:'Asia/Seoul', hour:'2-digit', minute:'2-digit'});
  const assistantRequests = {dialog:null, station:null};
  const assistantTitles = {briefing:'오늘 브리핑', work_summary:'작업 요약'};
  const chatTurns = [];

  function planForAssistant() {
    if (!job?.steps?.length) return null;
    return {
      title: `${job.meta.demands.length}개 대여소 보충 작업`,
      status: job.status,
      completedSteps: job.cursor,
      durationMinutes: job.plan?.durationMinutes,
      capacity: job.plan?.options?.capacity,
      steps: job.steps.map(({stationId, name, type, bikes, loadAfter, etaMinutes, status}) =>
        ({stationId, name, type, bikes, loadAfter, etaMinutes, status})),
    };
  }

  function cancelAssistant(kind) {
    const request = assistantRequests[kind];
    assistantRequests[kind] = null;
    request?.abort();
  }

  function assistantSources(sources) {
    return (Array.isArray(sources) ? sources : []).slice(0, 12).map(source => {
      if (typeof source?.url !== 'string') return '';
      try {
        const url = source.url.startsWith('/operation-guide#')
          ? new URL(source.url, window.location.origin)
          : new URL(source.url);
        if (!['http:', 'https:'].includes(url.protocol) || url.username || url.password) return '';
        const title = typeof source.title === 'string' ? source.title.slice(0, 180) : url.hostname;
        return `<li><a href="${esc(url.href)}" target="_blank" rel="noopener noreferrer">${esc(title)}</a></li>`;
      } catch {
        return '';
      }
    }).join('');
  }

  function stationMetrics(evidence) {
    if (!evidence || !['baseReplenish', 'additionalBikes', 'suggestedReplenish'].some(key => Number.isInteger(evidence[key]))) return '';
    const fields = [
      ['기본 보충', evidence.baseReplenish],
      ['행사 추가', evidence.additionalBikes],
      ['보충 참고 합계', evidence.suggestedReplenish],
    ];
    return fields.map(([label, value]) => `<div><small>${label}</small><strong>${Number.isInteger(value) && value >= 0 ? fmt(value) : '근거 부족'}</strong></div>`).join('');
  }

  async function fetchAssistant(payload, signal) {
    const response = await fetch('/api/assistant', {
      method:'POST', headers:{'Content-Type':'application/json'},
      body:JSON.stringify(payload), signal,
    });
    if (response.status === 429 || response.status === 503) throw new Error('요청이 몰려 있습니다. 잠시 후 다시 시도해 주세요.');
    if (response.status === 400) {
      const detail = await response.json().catch(() => null);
      throw new Error(typeof detail?.error === 'string' ? detail.error : '질문의 날짜와 입력을 확인해 주세요.');
    }
    if (!response.ok) throw new Error('답변을 가져오지 못했습니다. 다시 시도해 주세요.');
    const result = await response.json();
    if (!result || typeof result.answer !== 'string' || !result.answer.trim()) {
      throw new Error('표시할 수 있는 답변이 없습니다. 다시 시도해 주세요.');
    }
    return result;
  }

  async function requestAssistant(kind, payload) {
    cancelAssistant(kind);
    const station = kind === 'station';
    const state = station ? $('#stationAssistantStatus') : $('#assistantStatus');
    const answer = station ? $('#stationAssistantAnswer') : $('#assistantAnswer');
    const sources = station ? $('#stationAssistantSources') : $('#assistantSources');
    const metrics = station ? $('#stationAssistantMetrics') : null;
    const submit = station ? $('#explainStationBtn') : null;
    const retry = station ? null : $('#assistantRetry');
    const controller = new AbortController();
    assistantRequests[kind] = controller;
    const timeout = setTimeout(() => controller.abort(), 65000);
    if (retry) retry.hidden = true;
    if (submit) submit.disabled = true;
    state.textContent = '근거를 조회하고 답변을 준비하고 있습니다.';
    answer.textContent = '';
    sources.innerHTML = '';
    if (metrics) metrics.innerHTML = '';
    try {
      const result = await fetchAssistant(payload, controller.signal);
      if (assistantRequests[kind] !== controller) return;
      answer.textContent = result.answer.slice(0, 8000);
      sources.innerHTML = assistantSources(result.sources);
      if (metrics) metrics.innerHTML = stationMetrics(result.stationEvidence);
      const time = result.asOf ? new Date(result.asOf) : null;
      const stamp = time && Number.isFinite(time.getTime()) ? ` · 기준 ${eventDateFormat.format(time)} ${eventTimeFormat.format(time)}` : '';
      state.textContent = (result.generated === true ? 'AI 답변' : '조회 근거 요약 · AI 답변 미생성') + stamp;
    } catch (error) {
      if (assistantRequests[kind] !== controller) return;
      state.textContent = controller.signal.aborted ? '응답이 지연됐습니다. 잠시 후 다시 시도해 주세요.' :
        error instanceof Error && error.name === 'Error' ? error.message : '답변을 가져오지 못했습니다. 다시 시도해 주세요.';
      if (retry) retry.hidden = false;
    } finally {
      clearTimeout(timeout);
      if (assistantRequests[kind] === controller) {
        assistantRequests[kind] = null;
        if (submit) submit.disabled = false;
      }
    }
  }

  function openAssistant(mode) {
    cancelAssistant('dialog');
    $('#assistantTitle').textContent = assistantTitles[mode];
    $('#assistantStatus').textContent = '';
    $('#assistantAnswer').textContent = '';
    $('#assistantSources').innerHTML = '';
    $('#assistantRetry').hidden = true;
    openDialog('#assistantDialog');
    const run = () => requestAssistant('dialog', {mode, plan:planForAssistant()});
    $('#assistantRetry').onclick = run;
    return run();
  }

  function renderRebalanceChat() {
    const log = $('#rebalanceChatMessages');
    $('#rebalanceChatHint').hidden = chatTurns.length > 0;
    log.innerHTML = chatTurns.map(turn => {
      const response = turn.result;
      const author = response?.generated ? 'AI 도우미' : '조회 결과';
      const message = response?.answer.slice(0, 8000) || turn.error || '근거를 확인하는 중입니다.';
      const links = response ? assistantSources(response.sources) : '';
      return `<li class="chat-turn"><div class="chat-question"><span class="sr-only">관리자 질문 </span>${esc(turn.question)}</div>
        <div class="chat-reply"><small>${author}</small><div>${esc(message)}</div>
        ${links ? `<ul class="assistant-sources" aria-label="근거 자료">${links}</ul>` : ''}</div></li>`;
    }).join('');
    log.scrollTop = log.scrollHeight;
  }

  async function askAssistant(event) {
    event.preventDefault();
    const input = $('#rebalanceChatInput'), send = $('#rebalanceChatSend');
    const question = input.value.trim();
    if (!question || send.disabled) return;
    const turn = {question};
    chatTurns.push(turn);
    if (chatTurns.length > 24) chatTurns.shift();
    input.value = '';
    send.disabled = true;
    renderRebalanceChat();
    const selectedHorizon = Number($('#modelHorizon').value);
    try {
      turn.result = await fetchAssistant({
        mode:'chat', question, plan:planForAssistant(),
        horizonMinutes:job?.meta?.conditions?.horizonMinutes ?? selectedHorizon,
      }, AbortSignal.timeout(65000));
    } catch (error) {
      turn.error = error?.name === 'TimeoutError' ? '응답이 지연됐습니다. 잠시 후 다시 시도해 주세요.' :
        error instanceof Error ? error.message : '답변을 가져오지 못했습니다.';
    } finally {
      send.disabled = false;
      renderRebalanceChat();
    }
  }

  let eventRequest = 0;
  function updateEventPeriod() {
    const monthly = $('#eventMonthly').checked;
    $('#eventDateField').hidden = monthly;
    $('#eventDate').disabled = monthly;
    $('#eventMonthField').hidden = !monthly;
    $('#eventMonth').disabled = !monthly;
  }

  function submitEventSearch(event) {
    event.preventDefault();
    const filters = {q:$('#eventQuery').value};
    if ($('#eventMonthly').checked) {
      filters.month = $('#eventMonth').value;
    } else {
      filters.date = $('#eventDate').value;
    }
    if ($('#eventIncludeSimulated').checked) filters.include_simulated = '1';
    return loadEvents(filters);
  }

  async function loadEvents(filters) {
    const request = ++eventRequest;
    const status = $('#eventStatus'), results = $('#eventResults');
    status.textContent = '행사 문서를 검색하는 중입니다.';
    results.innerHTML = '';
    try {
      const response = await fetch('/api/events?' + new URLSearchParams(filters), {signal:AbortSignal.timeout(8000)});
      if (!response.ok) throw Error();
      const value = await response.json();
      if (request !== eventRequest) return;
      const shown = value.events.length;
      const count = shown < value.total ? `총 ${value.total}건 중 ${shown}건 표시` : `${shown}건`;
      const [year, month] = (filters.month || '').split('-');
      const period = month ? `${year}년 ${Number(month)}월 · ` : '';
      const scope = month && shown ? ' · 행사별 1건' : '';
      status.textContent = period + (shown ? count + scope : '수집된 문서에서 해당 일정을 찾지 못했습니다.') +
        ' · 자료 기준 ' + referenceDate(value.collectedAsOf);
      results.innerHTML = value.events.map(event => {
        const hours = event.startTime && event.endTime ? `${event.startTime}–${event.endTime}` :
          event.startTime ? `${event.startTime} 시작 · 종료 시각 미확인` :
          event.endTime ? `${event.endTime} 종료 · 시작 시각 미확인` : '시간 미확인';
        const distance = Number.isFinite(event.distanceKm) ? ` · 직선 ${event.distanceKm.toFixed(2)}km` : '';
        const simulation = event.simulated ? ' · 가상 일정' : '';
        const link = /^https?:\/\//.test(event.sourceUrl) ?
          `<a class="text-button" href="${esc(event.sourceUrl)}" target="_blank" rel="noopener noreferrer">원문 보기</a>` : '';
        return `<li class="history-entry"><strong>${esc(event.title)}</strong>
          <p>${referenceDate(event.date)} · ${esc(hours)} · ${esc(event.eventType)}${simulation}</p>
          <small>${esc(event.venue || '장소 미확인')}${distance}</small>${link}</li>`;
      }).join('');
    } catch {
      if (request === eventRequest) status.textContent = '행사 문서를 불러오지 못했습니다. 다시 검색해 주세요.';
    }
  }
  function openEvents(station, at, horizon) {
    const form = $('#eventSearchForm'), scope = $('#eventScope');
    if (station) {
      const start = new Date(at), end = new Date(start.getTime() + horizon * 60000);
      form.hidden = true;
      scope.textContent = `${station.name} 주변 1km · ${eventDateFormat.format(start)} ${eventTimeFormat.format(start)} ~ ${eventTimeFormat.format(end)}`;
      openDialog('#eventDialog');
      loadEvents({lat:station.lat, lng:station.lng, from:start.toISOString(), to:end.toISOString()});
      return;
    }
    form.hidden = false;
    scope.textContent = '대전 축제·행사와 한화 대전 홈경기 일정을 검색합니다.';
    const today = eventDateFormat.format(new Date());
    $('#eventDaily').checked = true;
    $('#eventMonthly').checked = false;
    $('#eventDate').value = today;
    $('#eventMonth').value = today.slice(0, 7);
    updateEventPeriod();
    $('#eventQuery').value = '';
    $('#eventIncludeSimulated').checked = false;
    openDialog('#eventDialog');
    loadEvents({date:today});
  }
  function showStation(id){
    const fromPlan=tab==='rebalance'&&!!job;
    const s=fromPlan?jobStation(id):byId(id);if(!s)return;
    cancelAssistant('station');
    const horizon=fromPlan?(job.meta?.conditions?.horizonMinutes||30):Number($('#modelHorizon').value),d=s['demand'+horizon];
    const evidenceAt=fromPlan?job.meta?.receivedAt:receivedAt;
    const demandReady=d&&['ready','limited'].includes(d.status);
    const usesModel=d?.targetSource==='model', usesFallback=d?.targetSource==='historical_fallback';
    const family={hgb:'HistGradientBoosting',lightgbm:'LightGBM'}[d?.modelFamily]||d?.modelFamily||'학습 모델';
    const method=usesModel?`${family} · 시범 모델`:usesFallback?'통계 보완':'요일·시간대 통계';
    const window=demandReady?`${rangeTime(d.alignedStart)}–${rangeTime(d.alignedEnd)}`:'—';
    const coverage=demandReady&&Number.isInteger(d.coveredSampleCount)&&d.coveredSampleCount>=0&&d.coveredSampleCount<=d.sampleCount?`<p class="evidence-note">과거 ${d.sampleCount}개 유사 구간 중 ${d.coveredSampleCount}개에서 계산상 필요 재고가 ${d.targetStock}대 이하였습니다.</p>`:'';
    const explanation=usesModel?`요일·시간·공휴일${d.weatherUsed?'과 날씨를 반영한':'을 반영하고 날씨 입력 없이 계산한'} 필요 재고 예측입니다. 과거 관측은 우선순위와 수거 유지량을 확인하는 보조 근거입니다.`:usesFallback?'이 대여소는 모델 대신 과거 요일·시간대 통계로 보완합니다.':`과거 관측 수요의 ${Math.round((d?.serviceLevel||.8)*100)}%를 대응하는 재고 기준입니다.`;
    const modelDate=usesModel?`<div><dt>모델 학습 기준</dt><dd>${referenceDate(d.modelReferenceEnd||predictions?.demandPolicy?.modelReferenceEnd)}까지</dd></div>`:'';
    const basis=demandReady?`<section class="demand-evidence"><div class="evidence-heading"><h3>보충·수거 근거</h3><span>${horizon}분 대응</span></div><div class="evidence-main"><div><small>권장 재고</small><strong>${fmt(d.targetStock)}</strong></div><div><small>보충 제안</small><strong class="teal">${fmt(d.replenish)}</strong></div><div><small>수거 가능</small><strong>${fmt(d.collectable)}</strong></div></div><p class="evidence-formula">보충 = max(0, 권장 ${d.targetStock} − ${fromPlan?'계획 당시':'현재'} ${s.stock}) = ${d.replenish}대</p><p class="demand-method">${esc(method)}</p>${coverage}<dl class="detail-meta"><div><dt>과거 평균 대여 / 반납</dt><dd>${Number(d.expectedRentals).toFixed(1)} / ${Number(d.expectedReturns).toFixed(1)}대</dd></div><div><dt>판단 구간</dt><dd>${window}</dd></div><div><dt>참고 관측</dt><dd>${d.sampleCount}건 · ${d.profileLevel==='same_day_type'?'평일·주말 참고':'같은 요일·시간'}${d.status==='limited'?' · 제한':''}</dd></div><div><dt>참고 이력 기준</dt><dd>${referenceDate(d.referenceEnd||(fromPlan?job.meta?.demandReferenceEnd:predictions?.demandPolicy?.referenceEnd))}까지</dd></div>${modelDate}<div><dt>수거 후 유지 기준</dt><dd>${fmt(d.retainStock)}</dd></div></dl><p class="evidence-note">${explanation} 수거는 보수적인 유지 기준과 재고 예측으로 제한합니다. 미래 수요를 보장하는 확률은 아닙니다.</p></section>`:`<p class="condition-note">${fromPlan?'이전 작업안에 저장된 상세 근거가 없습니다. 새 계획을 계산하면 근거도 함께 저장됩니다.':'이 대여소는 수요 근거가 부족해 자동 보충·수거에서 제외합니다.'}</p>`;
    const explanationCard = fromPlan ? '' : `<section class="station-assistant" aria-label="보충 제안 설명">
      <button type="button" id="explainStationBtn" class="button secondary full">${icon('info')}보충 근거와 주변 행사 설명</button>
      <p id="stationAssistantStatus" class="assistant-status" role="status"></p>
      <div id="stationAssistantMetrics" class="evidence-main assistant-metrics"></div>
      <div id="stationAssistantAnswer" class="assistant-answer" aria-live="polite"></div>
      <ul id="stationAssistantSources" class="assistant-sources" aria-label="보충 근거 자료"></ul>
    </section>`;
    $('#detailContent').innerHTML=`<div class="dialog-heading"><span class="eyebrow">${esc(s.id)} · ${esc(s.district)}</span><button class="icon-button close-dialog" aria-label="닫기">${icon('close')}</button></div><div class="detail-location"><h2>${esc(s.name)}</h2><p>${esc(s.address)}</p></div><div class="detail-stock"><span>${fromPlan?'계획 당시 재고':'현재 재고'}</span><div class="detail-number"><strong class="${s.stock===0?'red':'teal'}">${Number.isFinite(s.stock)?s.stock:'—'}</strong><span>대</span></div></div>${basis}${explanationCard}<button type="button" id="nearbyEvents" class="button secondary full" hidden>주변 행사 확인</button><details class="raw-stock-forecast"><summary>${fromPlan?'계획 당시 재고 모델 예측':'재고 모델 예측'}</summary><div class="forecast-grid station-forecasts"><div><span>30분 후</span><strong>${forecastFmt(s.forecast30)}</strong></div><div><span>60분 후</span><strong>${forecastFmt(s.forecast60)}</strong></div></div><p class="evidence-note">${s.modelStatus==='warming_up'?'재고 이력 수집 중인 초기 예측입니다.':'보충량과 별도로 계산한 재고 예측입니다.'}</p></details><dl class="detail-meta"><div><dt>${fromPlan?'계획 기준':'재고 수신'}</dt><dd>${evidenceAt?new Date(evidenceAt).toLocaleTimeString('ko-KR'):'—'}</dd></div></dl><button class="button primary full" id="assessStation">부족 예측 보기</button>`;
    $('#assessStation').onclick=()=>{$('#detailDialog').close();switchTab('risk');};openDialog('#detailDialog');
    if (Number.isFinite(s.lat) && Number.isFinite(s.lng) && Number.isFinite(Date.parse(evidenceAt)) && [30,60].includes(horizon)) {
      $('#nearbyEvents').hidden = false;
      $('#nearbyEvents').onclick = () => openEvents(s, evidenceAt, horizon);
    }
    if (!fromPlan) {
      $('#explainStationBtn').disabled = ![30,60].includes(horizon);
      $('#explainStationBtn').onclick = () => requestAssistant('station', {
        mode:'station', stationId:String(s.id), horizonMinutes:horizon,
      });
    }
  }
  function renderModelStatus(){
    const horizon=tab==='rebalance'&&job?(job.meta?.conditions?.horizonMinutes||30):Number($('#modelHorizon').value),available=stations.filter(s=>s['demand'+horizon]).length;
    const limited=stations.some(s=>s['demand'+horizon]?.status==='limited');
    const experimental=predictions?.demandPolicy?.mode==='experimental_model';
    const modelCount=stations.filter(s=>s['demand'+horizon]?.targetSource==='model').length;
    const fallbackCount=stations.filter(s=>s['demand'+horizon]?.targetSource==='historical_fallback').length;
    const node=$('#modelConnection');node.classList.toggle('warning',!!predictionError||limited||!available);
    node.textContent=predictionLoading?'수요 확인 중':!available?'수요 근거 없음':experimental?(modelCount?`수요 모델 · 시범${fallbackCount?' · 일부 통계 보완':''}`:'통계 보완 · 모델 확인 필요'):limited?'수요 통계 · 일부 참고 제한':'수요 통계 기반';
    node.title=predictionError||predictions?.demandPolicy?.message||'요일·시간대별 과거 대여·반납 기록을 이용한 보충 제안입니다.';
    const reference=experimental&&modelCount?predictions?.demandPolicy?.modelReferenceEnd:predictions?.demandPolicy?.referenceEnd;
    $('#demandReference').textContent=reference?`${experimental&&modelCount?'모델 학습':'자료'} ~${referenceDate(reference)}`:'';
    const weather=snapshotInventory?snapshotWeather:predictions?.weather;
    const weatherReady=weather&&['live','ready','cached'].includes(weather.status)&&Number.isFinite(weather.temperature);
    $('#weatherStatus').textContent=weatherReady?`대전 ${weather.temperature.toFixed(1)}°C · 강수 ${Number.isFinite(weather.rainMm)?weather.rainMm+'mm':'—'} · 바람 ${Number.isFinite(weather.windMs)?weather.windMs+'m/s':'—'}`:predictionLoading?'날씨 확인 중':'날씨 이용 불가';
    $('#weatherStatus').title=weatherReady&&weather.observedAt?`재고 모델 입력 · 관측 ${new Date(weather.observedAt).toLocaleString('ko-KR')}`:'날씨를 받지 못한 경우 재고 모델의 해당 입력을 결측값으로 처리합니다.';
    $('#overviewWeather').classList.toggle('is-unavailable',!weatherReady);
    $('#weatherTemperature').textContent=weatherReady?`${weather.temperature.toFixed(1)}°C`:'—';
    const metric=(value,unit)=>weatherReady&&Number.isFinite(value)?`${value}${unit}`:'—';
    $('#weatherRain').textContent=metric(weather?.rainMm,' mm');
    $('#weatherWind').textContent=metric(weather?.windMs,' m/s');
    $('#weatherHumidity').textContent=metric(weather?.humidity,'%');
    const observed=weatherReady&&weather.observedAt?new Date(weather.observedAt):null;
    $('#weatherObserved').textContent=observed&&Number.isFinite(observed.getTime())?`${observed.toLocaleTimeString('ko-KR',{hour:'2-digit',minute:'2-digit',hour12:false})} 관측 · 기상청`:predictionLoading?'날씨 확인 중':'날씨 수신 대기';
  }
  function normalizedDemand(value,horizon,stock){
    if(!value||!['ready','limited'].includes(value.status)||value.horizonMinutes!==horizon)return null;
    if(!Number.isInteger(value.targetStock)||value.targetStock<0||value.targetStock>100000||!Number.isInteger(value.replenish)||value.replenish!==Math.max(0,value.targetStock-stock)||!Number.isInteger(value.collectable)||value.collectable<0||value.collectable>Math.max(0,stock-value.targetStock)||!Number.isInteger(value.sampleCount)||value.sampleCount<1||typeof value.source!=='string'||!value.source.trim())return null;
    if(value.retainStock!==undefined&&(!Number.isInteger(value.retainStock)||value.retainStock<value.targetStock||value.collectable>Math.max(0,stock-value.retainStock)))return null;
    if(value.status==='limited'&&value.collectable>0)return null;
    if(!['expectedRentals','expectedReturns','priorityScore','unservedBefore','unservedAfter'].every(k=>Number.isFinite(value[k])&&value[k]>=0)||value.unservedAfter>value.unservedBefore+1e-6)return null;
    return {...value};
  }
  async function predictionPacket(packet){
    const base=packet.stations.map(s=>({...s,forecast30:null,forecast60:null,risk30:null,risk60:null,riskAlert30:null,riskAlert60:null,demand30:null,demand60:null,modelStatus:'unavailable',historySlots:0}));
    if(packet.dataMode==='snapshot')return {stations:base,predictions:null,error:packet.notice||'최신 재고 수신 대기'};
    try{
      const response=await fetch('/api/predictions',{signal:AbortSignal.timeout(45000)});
      const value=await response.json();
      if(!response.ok)throw Error(value.error||'예측 응답 실패');
      if(!value||!Array.isArray(value.stations)||!['ready','warming_up','degraded'].includes(value.status))throw Error('예측 응답 형식 확인 필요');
      const sameTime=(a,b)=>typeof a==='string'&&typeof b==='string'&&Number.isFinite(Date.parse(a))&&Date.parse(a)===Date.parse(b);
      if(!sameTime(value.asOf,packet.receivedAt))throw Error('재고가 갱신되어 예측을 다시 불러오세요.');
      const forecasts=new Map(value.stations.map(s=>[String(s.id),s]));
      const joined=base.map(s=>{
        const p=forecasts.get(String(s.id));
        if(!p||p.stockNow!==s.stock||!sameTime(p.asOf,packet.receivedAt))return s;
        const count=value=>Number.isFinite(value)&&value>=0?value:null;
        const score=value=>Number.isFinite(value)&&value>=0&&value<=1?value:null;
        return {...s,demand30:normalizedDemand(p.demand30,30,s.stock),demand60:normalizedDemand(p.demand60,60,s.stock),forecast30:p.modelStatus==='unavailable'?null:count(p.forecast30),forecast60:p.modelStatus==='unavailable'?null:count(p.forecast60),risk30:score(p.risk30),risk60:score(p.risk60),riskAlert30:s.stock>3&&score(p.risk30)!==null?Boolean(p.riskAlert30):null,riskAlert60:s.stock>3&&score(p.risk60)!==null?Boolean(p.riskAlert60):null,modelStatus:p.modelStatus==='unavailable'?'unavailable':p.modelStatus==='warming_up'?'warming_up':'ready',historySlots:Number.isInteger(p.historySlots)?p.historySlots:0,forecastSource:p.forecastSource};
      });
      return {stations:joined,predictions:value,error:''};
    }catch(e){return {stations:base,predictions:null,error:e.message};}
  }
  async function loadPredictions(){
    if(snapshotInventory)return;
    const baseStations=stations,baseAt=receivedAt;
    predictionLoading=true;renderModelStatus();renderSelection();renderExecution();
    try{
      const result=await predictionPacket({stations:baseStations,receivedAt:baseAt});
      if(baseStations!==stations||baseAt!==receivedAt)return;
      stations=result.stations;predictions=result.predictions;predictionError=result.error;
    }finally{predictionLoading=false;renderModelStatus();renderSelection();renderExecution();}
  }
  async function refreshSnapshotWeather(){
    try{
      const response=await fetch('/api/weather',{signal:AbortSignal.timeout(8000)});
      if(!response.ok)return;
      const weather=await response.json();
      if(snapshotInventory){
        snapshotWeather=weather;
        renderModelStatus();
      }
    }catch{}
  }
  async function loadStations(){
    if(loading)return;const initialLoad=!lastSuccessAt;loading=true;$('#refreshBtn').disabled=true;$('#dataStatus').textContent='재고·예측 확인 중';renderSelection();renderExecution();
    try{if(location.protocol==='file:')throw Error('start.command로 서버를 실행한 뒤 localhost:8766에서 접속하세요.');const response=await fetch('/api/stations',{signal:AbortSignal.timeout(30000)});const value=await response.json();if(!response.ok)throw Error(value.error||'API 연결 실패');if(!Array.isArray(value.stations))throw Error('대여소 응답 형식 확인 필요');
      const wasSnapshot=snapshotInventory;
      predictionLoading=value.dataMode!=='snapshot';renderModelStatus();
      const result=await predictionPacket(value);
      // Publish stock and its aligned predictions together. Selection and
      // planning never see a new stock packet with the previous assessment.
      snapshotInventory=value.dataMode==='snapshot';
      if(snapshotInventory&&!wasSnapshot)snapshotWeather=predictions?.weather||null;
      stations=result.stations;receivedAt=value.receivedAt;predictions=result.predictions;predictionError=result.error;predictionLoading=false;
      if(job?.meta?.mode==='demand'&&['ready','draft'].includes(job.status)&&(snapshotInventory||Date.parse(job.meta.receivedAt)!==Date.parse(receivedAt)||job.meta.demandProfileVersion!==predictions?.demandPolicy?.profileVersion)){
        pendingEdits=true;pendingReason=snapshotInventory?'최신 재고 수신 후 경로를 다시 계산하세요.':'재고가 갱신됐습니다. 수거·보충 수량과 경로를 다시 계산하세요.';calcId++;calculating=false;
      }
      lastSuccessAt=Date.now();
      $('.context-row').classList.toggle('has-error',snapshotInventory);
      $('#connectionBadge').innerHTML=snapshotInventory?'저장 재고':'<i></i> TASHU API';
      $('#receivedTime').textContent=new Date(receivedAt).toLocaleString('ko-KR',{timeZone:'Asia/Seoul'});
      $('#dataMode').innerHTML=icon('layers')+(snapshotInventory?' 마지막 저장 재고':' 실제 재고');
      $('#dataStatus').textContent=snapshotInventory?result.error:`${stations.length.toLocaleString()}개 대여소 · API 수신값`;
      populateStations();
      if(snapshotInventory){
        assessment=null;page=1;
        $('#assessmentSource').textContent='최신 재고 수신 대기';
        renderAssessment();
        refreshSnapshotWeather();
      }else if((assessment||wasSnapshot)&&selectionSnapshot&&!conditionsDirty)evaluateConditions(true,true,selectionSnapshot);
      else if((initialLoad||wasSnapshot)&&!conditionsDirty)evaluateConditions(true);
      if(restoreVehicleInputs&&job?.plan?.options){$('#startStation').value=job.plan.options.startStationId;$('#initialLoad').value=job.plan.options.initialLoad;$('#vehicleCapacity').value=job.plan.options.capacity;restoreVehicleInputs=false;}
      updateMonitor();renderMap(initialLoad&&tab!=='rebalance');updateFreshness();
    }catch(e){$('.context-row').classList.add('has-error');$('#connectionBadge').innerHTML='<i></i> 연결 확인';$('#dataStatus').textContent=e.message;$('#dataMode').textContent=stations.length?'이전 수신 재고':'API 미연결';$('#dataFreshness').textContent='새 재고 수신 실패';toast(e.message);}finally{loading=false;predictionLoading=false;$('#refreshBtn').disabled=false;renderModelStatus();renderSelection();renderExecution();}
  }
  function updateFreshness(){
    if(!receivedAt)return;
    const at=new Date(receivedAt),seconds=Math.max(0,Math.floor((Date.now()-at.getTime())/1000));
    $('#dataFreshness').textContent=snapshotInventory
      ? `${eventDateFormat.format(at)} ${eventTimeFormat.format(at)} 수신 기준`
      : `수신 ${seconds<60?seconds+'초':Math.floor(seconds/60)+'분'} 전 · 60초 캐시`;
    $('#dataFreshness').classList.toggle('amber',snapshotInventory||seconds>=120);
    if(job?.status==='ready'&&job.meta?.mode==='demand'&&dynamicStartBlocker()&&!$('#startJob').disabled)renderExecution();
  }

  const developerClock = new Intl.DateTimeFormat('sv-SE', {
    timeZone:'Asia/Seoul', hour:'2-digit', minute:'2-digit', second:'2-digit', hourCycle:'h23',
  });
  function developerTime(value){
    if(!value||!Number.isFinite(Date.parse(value)))return '—';
    const date=new Date(value);
    return `${eventDateFormat.format(date)} ${developerClock.format(date)}`;
  }
  const developerCount = value => Number.isInteger(value) ? value.toLocaleString('ko-KR') : '—';
  let developerRequest=0, developerListRequest=0, developerBefore=null, developerDirty=false, developerSaving=false, developerCanEdit=false;
  const ragPercent = new Intl.NumberFormat('ko-KR', {
    style:'percent', minimumFractionDigits:1, maximumFractionDigits:1,
  });
  const developerSections=new Map([
    ['#developer','#developerRagSection'],
    ['#developerModels','#developerModelSection'],
    ['#developerOperations','#developerOperationsSection'],
  ]);
  const developerReportRequests=new Set();
  let ragReport=null;

  function activeDeveloperSection(){
    return developerSections.has(location.hash)?location.hash:'#developer';
  }

  function showDeveloperSection(reload=false){
    const active=activeDeveloperSection();
    for(const [hash,selector] of developerSections)$(selector).hidden=hash!==active;
    $$('[data-developer-section]').forEach(link=>{
      if(link.hash===active)link.setAttribute('aria-current','location');
      else link.removeAttribute('aria-current');
    });
    if(active==='#developerOperations')refreshDeveloper(true);
    else if(active==='#developerModels')loadDeveloperReport('ml','model-evaluation',renderModelEvaluation,reload);
    else loadDeveloperReport('rag','rag-evaluation',renderRagReport,reload);
  }

  function renderRagTest(report){
    const k=$('#ragTopK').value;
    const {baseline, final, positive_questions:positive}=report.test;
    const before=baseline.metrics[k], after=final.metrics[k];
    const hit=value=>`${ragPercent.format(value.hit_rate)} <small>(${developerCount(value.hits)}/${developerCount(positive)})</small>`;
    const recall=value=>`${ragPercent.format(value.recall)}
      <meter min="0" max="1" value="${Number(value.recall)}" aria-hidden="true"></meter>`;
    const empty=value=>`${developerCount(value.correct_empty)}/${developerCount(value.questions)}`;
    $('#ragTestRows').innerHTML=[
      [`Hit@${k}`,hit(before),hit(after)],
      [`Recall@${k}`,recall(before),recall(after)],
      [`MRR@${k}`,Number(before.mrr).toFixed(3),Number(after.mrr).toFixed(3)],
      ['정답 문서 모두 검색',`${developerCount(before.full_hits)}/${developerCount(positive)}`,`${developerCount(after.full_hits)}/${developerCount(positive)}`],
      ['일정 없음',empty(baseline.no_match),empty(final.no_match)],
    ].map(([label,previous,selected])=>`<tr><th scope="row">${label}</th><td>${previous}</td><td>${selected}</td></tr>`).join('');
  }

  function renderRagReport(report){
    const {development,test,pilot,quality}=report;
    const [ngrams,threshold]=development.chosen;
    const range=ngrams.join('–');
    const before=test.baseline.metrics[5].recall, after=test.final.metrics[5].recall;
    const change=(after-before)*100;
    const count=value=>`${developerCount(value.correct)}/${developerCount(value.total)}`;
    $('#ragReportMetrics').innerHTML=[
      ['행사 검색 Recall@5',ragPercent.format(after),`기존 ${ragPercent.format(before)} · ${change>=0?'+':''}${change.toFixed(1)}%p`],
      ['행사 화면 답변 정확성',ragPercent.format(quality.screen.correct/quality.screen.total),`${count(quality.screen)}문항 일치`],
      ['행사 LLM 안내 근거 충실도',ragPercent.format(quality.faithfulness.correct/quality.faithfulness.total),`${count(quality.faithfulness)}개 생성 문장 통과`],
    ].map(([label,score,note])=>`<article class="panel rag-metric"><h3>${label}</h3><strong>${score}</strong><p>${note}</p></article>`).join('');
    $('#ragTuningScope').textContent=`개발 ${development.questions}문항 · ${development.tuning.length}개 조합`;
    $('#ragChosen').innerHTML=`<span>채택한 설정</span><strong>문자 ${esc(range)}그램 · 최소 유사도 ${Number(threshold).toFixed(2)}</strong>`;
    $('#ragFixedSettings').textContent=`고정 설정 · 최고 유사도의 ${Number(development.fixed.relative_score*100).toFixed(0)}% 이상 · 일반 조회 최대 ${development.fixed.result_limit}건`;
    $('#ragTuningRows').innerHTML=development.tuning.map(row=>{
      const [rowGrams,rowThreshold]=row.config;
      const selected=rowGrams.join('–')===range&&rowThreshold===threshold;
      return `<tr${selected?' class="rag-selected"':''}><th scope="row">${esc(rowGrams.join('–'))}${selected?' <span class="developer-state is-ok">선택</span>':''}</th>
        <td>${Number(rowThreshold).toFixed(2)}</td><td>${ragPercent.format(row.recall)}</td>
        <td>${Number(row.mrr).toFixed(3)}</td><td>${developerCount(row.no_match.correct_empty)}/${developerCount(row.no_match.questions)}</td></tr>`;
    }).join('');
    $('#ragTestScope').textContent=`새 질문 ${test.questions}문항 · 정답 있음 ${test.positive_questions}문항`;
    $('#ragTestComposition').textContent=test.composition.map(({label,questions})=>`${label} ${developerCount(questions)}`).join(' · ');
    $('#ragTestHistory').textContent=`기존 ${pilot.questions}문항은 약칭 보완 전후로 Recall@5 ${ragPercent.format(pilot.first_sparse_recall5)} → ${ragPercent.format(pilot.final.metrics[5].recall)}였습니다. 확장 시험에는 이 문항을 제외하고 기존 설정을 고정했습니다.`;
    $('#ragQualityScope').textContent=`${quality.model} · 확장 시험 ${quality.screen.total}문항 1회 채점`;
    $('#ragQualityMetrics').innerHTML=[
      ['화면 답변 정확성',quality.screen,'정답과 일치하고 무관한 일정이 없는 응답'],
      ['LLM 안내 문장 근거 충실도',quality.faithfulness,'모델이 받은 근거로 생성 문장의 사실을 모두 확인'],
      ['가상 일정 표시',quality.simulation,'가상 일정이 포함된 응답에서 화면 표시 확인'],
    ].map(([label,result,note])=>`<div><dt>${label}<small>${note}</small></dt><dd>${count(result)}</dd></div>`).join('');
    $('#ragExamples').innerHTML=report.examples.map(item=>`<li><strong>${esc(item.title)}</strong>
      <p>${esc(item.note)}</p>${item.quote?`<blockquote>${esc(item.quote)}</blockquote>`:''}</li>`).join('');
    $('#ragEvaluationScope').textContent=`질문 해석 기준 ${developerTime(report.as_of)} KST · 수집 문서를 바탕으로 만든 질문 · 일정 없음은 서버가 직접 안내 · 생성 안내문의 평가 범위는 조회 근거와 가상 여부입니다.`;
    if(report.operations)renderRagOperations(report.operations);
    renderRagTest(report);
    ragReport=report;
  }

  function renderRagOperations(operations){
    const {questions,groups,examples,with_llm:llm}=operations;
    const values=row=>`<td>${developerCount(row.questions)}</td>
      <td>${developerCount(row.correct_tools)}/${developerCount(row.questions)}</td>
      <td>${developerCount(row.correct_answers)}/${developerCount(row.questions)}</td>`;
    $('#ragOperationsScope').textContent=`${groups.length}가지 유형 · ${questions}문항 · 기준 ${developerTime(operations.as_of)} KST`;
    $('#ragOperationsRows').innerHTML=groups.map(row=>`<tr><th scope="row">${esc(row.label)}</th>${values(row)}</tr>`).join('');
    $('#ragOperationsTotal').innerHTML=`<tr><th scope="row">전체</th>${values(operations)}</tr>`;
    $('#ragOperationsLlm').textContent=`${llm.model} 안내를 켜고 1회 실행한 결과, 화면 답변은 ${llm.correct_answers}/${questions}문항이 기준을 충족했습니다. 안내가 표시된 ${llm.generated}건 중 ${llm.conflicts.length}건은 서버 조회 결과와 충돌했습니다.`;
    $('#ragOperationsExamples').innerHTML=examples.map(({id,question,note})=>`<li><strong>${esc(id)} · ${esc(question)}</strong><p>${esc(note)}</p></li>`).join('');
    $('#ragOperationsReport').hidden=false;
  }

  function renderModelEvaluation(report){
    const metric=(value,digits=3)=>Number(value).toFixed(digits);
    $('#mlSettingRows').innerHTML=report.configurations.map(row=>{
      const {alpha,threshold,quantiles}=row.applied;
      const applied=alpha!==undefined?`변화량 반영 ${metric(alpha,2)}`:
        threshold!==undefined?`경보 임계값 ${metric(threshold)}`:
        `Q${quantiles.map(value=>metric(value*100,0)).join(' · Q')}`;
      return `<tr><th scope="row">${esc(row.target)}</th><td>${esc(row.family)}</td><td>${Number(row.rate)}</td>
        <td>${developerCount(row.iterations)}</td><td>${developerCount(row.leaves)}</td>
        <td>${developerCount(row.min_leaf_samples)}</td><td>${Number(row.l2)}</td><td>${applied}</td></tr>`;
    }).join('');
    $('#mlStockRows').innerHTML=report.stock.map(row=>`<tr><th scope="row">${developerCount(row.horizon)}분</th>
      <td>${metric(row.baseline_rmse)}대</td><td>${metric(row.rmse)}대</td></tr>`).join('');
    $('#mlShortageRows').innerHTML=report.shortage.map(row=>`<tr><th scope="row">${developerCount(row.horizon)}분</th>
      <td>${metric(row.baseline_f1)}</td><td>${metric(row.f1)}</td></tr>`).join('');
    const selected=(row,family)=>row.family===family?' <small class="ml-selected">채택</small>':'';
    $('#mlRequiredRows').innerHTML=report.required_stock.map(row=>`<tr><th scope="row">${developerCount(row.horizon)}분</th>
      <td>${metric(row.hgb,5)}${selected(row,'hgb')}</td><td>${metric(row.lightgbm,5)}${selected(row,'lightgbm')}</td>
      <td><strong>${metric(row.baseline,5)}</strong></td></tr>`).join('');
  }

  async function loadDeveloperReport(name,file,render,reload){
    const content=$(`#${name}ReportContent`), status=$(`#${name}ReportStatus`);
    if((!content.hidden&&!reload)||developerReportRequests.has(name))return;
    developerReportRequests.add(name);
    status.textContent='평가 결과를 불러오는 중입니다.';
    try{
      const response=await fetch(`/assets/${file}.json`,{signal:AbortSignal.timeout(8000)});
      if(!response.ok)throw Error();
      render(await response.json());
      content.hidden=false;
      status.textContent='';
    }catch{
      status.textContent='평가 결과를 불러오지 못했습니다. 새로고침으로 다시 확인해 주세요.';
    }finally{
      developerReportRequests.delete(name);
    }
  }

  function renderQuotaSettings(quota){
    if(!developerDirty){
      $('#developerRetryMinutes').value=quota.retryMinutes;
      $('#developerMaxRetries').value=quota.maxRetries;
    }
    const state=quota.pausedForDay?'오늘 재시도 횟수에 도달했습니다.':quota.quotaLimited?'일일 호출 한도에 도달했습니다.':'현재 한도 초과 대기 없음';
    const retry=quota.quotaLimited?` · 재시도 ${developerCount(quota.retryCount)}회 · 다음 확인 ${developerTime(quota.nextRetryAt)}`:'';
    $('#developerQuotaState').textContent=state+retry+(quota.saveWarning?' · 설정 파일 저장 상태 확인 필요':'');
  }

  async function loadDeveloperSnapshots(reset){
    const request=++developerListRequest, kind=$('#developerSnapshotKind').value, rows=$('#developerSnapshotRows');
    const status=$('#developerSnapshotStatus'), more=$('#developerMore'), weather=kind==='weather';
    if(reset){
      developerBefore=null; rows.innerHTML='';
      $('#developerObservedColumn').hidden=!weather;
    }
    const params=new URLSearchParams({kind});
    if(developerBefore)params.set('before',developerBefore);
    more.disabled=true;
    status.textContent='저장 기록을 불러오는 중입니다.';
    try{
      const response=await fetch('/api/developer/snapshots?'+params,{signal:AbortSignal.timeout(8000)});
      if(!response.ok)throw Error();
      const value=await response.json();
      if(request!==developerListRequest)return;
      rows.innerHTML+=value.items.map(item=>`<tr><td>${esc(developerTime(item.receivedAt))}</td>
        ${weather?`<td>${esc(developerTime(item.observedAt))}</td>`:''}
        <td><span class="developer-state ${item.exportedAt?'is-ok':'is-warning'}">${item.exportedAt?'저장 완료':'저장 대기'}</span></td></tr>`).join('');
      status.textContent=reset&&!value.items.length?'저장된 스냅샷이 없습니다.':'';
      developerBefore=value.nextBefore;
      more.hidden=!developerBefore;
    }catch{
      if(request===developerListRequest)status.textContent='저장 기록을 불러오지 못했습니다.';
    }finally{
      if(request===developerListRequest)more.disabled=false;
    }
  }

  async function refreshDeveloper(refreshList){
    if(developerSaving)return;
    const request=++developerRequest, status=$('#developerStatus');
    try{
      const response=await fetch('/api/developer/status',{signal:AbortSignal.timeout(8000)});
      if(request!==developerRequest)return;
      if(!response.ok)throw Error();
      const value=await response.json();
      if(request!==developerRequest)return;
      developerCanEdit=value.canEdit===true;
      $('#developerContent').hidden=false;
      $('#developerRetryMinutes').readOnly=!developerCanEdit;
      $('#developerMaxRetries').readOnly=!developerCanEdit;
      $('#developerReadOnly').hidden=developerCanEdit;
      $('#developerSaveActions').hidden=!developerCanEdit;
      const {collector,archive}=value;
      status.textContent=`${collector.running?'수집기 실행 중':'수집기 중지'} · 수집 간격 ${developerCount(collector.intervalSeconds)}초 · 마지막 확인 ${developerTime(collector.lastCycleAt)}`;
      $('#developerSummary').innerHTML=[
        ['재고 스냅샷',archive.stock.count, `마지막 수신 ${developerTime(archive.stock.lastReceivedAt)}`],
        ['날씨 스냅샷',archive.weather.count, `마지막 수신 ${developerTime(archive.weather.lastReceivedAt)}`],
        ['JSON 파일 저장 대기',archive.pendingExports,archive.lastArchiveError?'최근 파일 저장 오류':'DB에 저장된 관측의 내보내기 대기 건수'],
      ].map(([title,count,note])=>`<article class="panel developer-metric"><h2>${title}</h2><strong>${developerCount(count)}</strong><small>${esc(note)}</small></article>`).join('');
      $('#developerProviders').innerHTML=value.providers.map(item=>{
        const label={ok:'정상',limited:'일일 한도 초과',unavailable:'응답 없음',error:'수집 실패',waiting:'수집 대기'}[item.status]||'상태 확인';
        const badge=item.status==='ok'?'is-ok':item.status==='waiting'?'':'is-warning';
        const credential=item.credential;
        const key=credential.masked
          ? `<code>${esc(credential.masked)}</code> <span>· ${esc(credential.source)}</span>`
          : credential.configured?'설정됨':'미설정';
        return `<article class="developer-provider"><div><h3>${esc(item.name)}</h3><span class="developer-state ${badge}">${label}</span></div>
          <dl><dt>마지막 성공</dt><dd>${esc(developerTime(item.lastSuccessAt))}</dd><dt>최근 시도</dt><dd>${esc(developerTime(item.lastAttemptAt))}</dd>
          <dt>사용 중인 키</dt><dd>${key}</dd></dl></article>`;
      }).join('');
      renderQuotaSettings(value.quota);
      if(refreshList)loadDeveloperSnapshots(true);
    }catch{
      if(request===developerRequest)status.textContent='수집 상태를 불러오지 못했습니다. 새로고침으로 다시 확인해 주세요.';
    }
  }

  async function saveDeveloperSettings(event){
    event.preventDefault();
    if(developerSaving||!developerCanEdit)return;
    developerSaving=true;developerRequest++;
    const button=$('#developerSave'),status=$('#developerSaveStatus');
    const settings={retryMinutes:Number($('#developerRetryMinutes').value),maxRetries:Number($('#developerMaxRetries').value)};
    button.disabled=true;
    status.textContent='저장하는 중입니다.';
    try{
      const response=await fetch('/api/developer/settings',{
        method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(settings),signal:AbortSignal.timeout(8000),
      });
      const data=await response.json();
      if(!response.ok)throw Error(data.error||'설정을 저장하지 못했습니다.');
      developerDirty=false;renderQuotaSettings(data);
      status.textContent='설정을 저장했습니다.';
    }catch(error){
      status.textContent=error.message||'설정을 저장하지 못했습니다.';
    }finally{
      developerSaving=false;button.disabled=false;
    }
  }

  function init(){
    $$('[data-icon]').forEach(e=>e.innerHTML=icon(e.dataset.icon));applyTheme(theme);$('#thresholdSelect').value=threshold;
    try{map=new window.TashuMap('liveMap',id=>{if(tab==='overview')map.showStationPopup(id);else showStation(id);});}catch(e){$('#mapConnectionNote').hidden=false;$('#mapConnectionNote').textContent='지도 초기화 실패: '+e.message;}
    for(const [id,k] of [['#modelHorizon','horizonMinutes'],['#modelDistrict','district']])if(savedSettings?.[k]!==undefined)$(id).value=savedSettings[k];
    restoreJob();
    $$('[data-nav]').forEach(b=>b.onclick=()=>switchTab(b.dataset.nav));
    $('#themeToggle').onclick=()=>applyTheme(theme==='dark'?'light':'dark');$('#themeSelect').onchange=e=>applyTheme(e.target.value);
    const refresh = () => {
      if(tab==='developer'){showDeveloperSection(true);return;}
      loadStations();
      if (tab === 'overview') loadTodayActivity();
    };
    $('#refreshBtn').onclick=refresh;$('#historyBtn').onclick=showHistory;$('#settingsBtn').onclick=()=>openDialog('#settingsDialog');$('#helpBtn').onclick=()=>openDialog('#helpDialog');$('#goToRisk').onclick=()=>switchTab('risk');
    $('#eventsBtn').onclick = () => openEvents();
    $('#briefingBtn').onclick = () => openAssistant('briefing');
    $('#workSummaryBtn').onclick = () => openAssistant('work_summary');
    $('#rebalanceChatForm').onsubmit = askAssistant;
    $('#developerSnapshotKind').onchange=()=>loadDeveloperSnapshots(true);
    $('#developerMore').onclick=()=>loadDeveloperSnapshots(false);
    $('#developerQuotaForm').oninput=()=>{developerDirty=true;$('#developerSaveStatus').textContent='';};
    $('#developerQuotaForm').onsubmit=saveDeveloperSettings;
    $('#assistantDialog').addEventListener('close', () => cancelAssistant('dialog'));
    $('#detailDialog').addEventListener('close', () => cancelAssistant('station'));
    $('#eventDaily').onchange = updateEventPeriod;
    $('#eventMonthly').onchange = updateEventPeriod;
    $('#eventSearchForm').onsubmit = submitEventSearch;
    $('#thresholdSelect').onchange=e=>{threshold=Number(e.target.value);write('threshold',threshold);updateMonitor();renderMap();};
    $('#stationSearch').oninput=e=>{query=e.target.value.trim().toLowerCase();renderMap(true);};$('#districtSelect').onchange=e=>{district=e.target.value;updateMonitor();renderMap(true);};
    $$('[data-status]').forEach(b=>b.onclick=()=>{status=b.dataset.status;$$('[data-status]').forEach(el=>{el.classList.toggle('active',el===b);el.setAttribute('aria-pressed',el===b);});renderMap(true);});
    $('#fitMap').onclick=()=>{if(tab==='rebalance'&&job?.plan?.mapRoute)map?.setRoute(job.plan.mapRoute);else map?.fitStations(visibleStations());};$('#zoomIn').onclick=()=>map?.zoomIn();$('#zoomOut').onclick=()=>map?.zoomOut();
    $$('#modelForm input,#modelForm select').forEach(el=>el.onchange=conditionsChanged);
    $('#riskPrev').onclick=()=>{page--;renderAssessment();};$('#riskNext').onclick=()=>{page++;renderAssessment();};$('#prepareJob').onclick=prepareJob;$('#calculateRoute').onclick=calculateJob;
    $$('.execution-settings input,.execution-settings select').forEach(el=>el.onchange=executionEdited);
    $('#startJob').onclick=()=>transition('start');$('#completeStep').onclick=()=>transition('advance');$('#pauseJob').onclick=()=>transition('pause');$('#resumeJob').onclick=()=>transition('resume');$('#cancelJob').onclick=()=>transition('cancel');
    $('#resetJob').onclick=resetJob;
    document.addEventListener('change',e=>{const id=e.target.dataset.select;if(!id)return;if(e.target.checked){if(selected.size>=4){e.target.checked=false;toast('한 작업안에 최대 4개 대여소를 선택하세요.');return;}selected.add(id);}else selected.delete(id);renderSelection();});
    document.addEventListener('click',e=>{const close=e.target.closest('.close-dialog');if(close)close.closest('dialog').close();const s=e.target.closest('[data-station]');if(s)showStation(s.dataset.station);const remove=e.target.closest('[data-remove]');if(remove){selected.delete(remove.dataset.remove);renderSelection();renderAssessment();}const step=e.target.closest('[data-focus-step]');if(step&&job){map?.highlightStep(job.steps[Number(step.dataset.focusStep)],true);}});
    $$('dialog').forEach(d=>d.addEventListener('click',e=>{if(e.target===d){const r=d.getBoundingClientRect();if(e.clientX<r.left||e.clientX>r.right||e.clientY<r.top||e.clientY>r.bottom)d.close();}}));
    document.addEventListener('keydown',e=>{if(e.key==='/'&&tab==='overview'&&!['INPUT','SELECT','TEXTAREA'].includes(document.activeElement.tagName)&&!document.querySelector('dialog[open]')){e.preventDefault();$('#stationSearch').focus();}});
    conditionsDirty=false;
    $('#ragTopK').addEventListener('change',()=>{if(ragReport)renderRagTest(ragReport);});
    $$('[data-developer-section]').forEach(link=>link.addEventListener('click',event=>{
      if(event.button!==0||event.metaKey||event.ctrlKey||event.shiftKey||event.altKey)return;
      event.preventDefault();
      if(location.hash!==link.hash)history.pushState(null,'',link.hash);
      showDeveloperSection();
    }));
    window.addEventListener('hashchange',()=>{
      if(developerSections.has(location.hash)){
        if(tab==='developer')showDeveloperSection();
        else switchTab('developer');
      }else if(tab==='developer'&&!location.hash)showDeveloperSection();
    });
    switchTab(developerSections.has(location.hash)?'developer':'overview');
    if(tab!=='developer')refresh();
    setInterval(updateFreshness,15000);
    setInterval(()=>{
      if(tab!=='developer')refresh();
      else if(activeDeveloperSection()==='#developerOperations')refreshDeveloper(false);
    },60000);
  }
  init();
})();
