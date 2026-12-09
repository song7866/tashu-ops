/* Presentation contracts for map bounds and route actions; no browser or network. */
'use strict';
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

// Model only the Leaflet methods used by the adapter. Bounds fitting and zoom
// clamping follow Leaflet's public contract, while calls remain inspectable.
function leafletHarness() {
  const controls = {zoomIn:{disabled:false}, zoomOut:{disabled:false}};
  function bounds(points) {
    const latitudes=points.map(point=>point[0]), longitudes=points.map(point=>point[1]);
    const south=Math.min(...latitudes), north=Math.max(...latitudes);
    const west=Math.min(...longitudes), east=Math.max(...longitudes);
    return {
      getSouthWest:()=>({lat:south,lng:west}),
      getNorthEast:()=>({lat:north,lng:east}),
      getCenter:()=>({lat:(south+north)/2,lng:(west+east)/2}),
      pad:ratio=>bounds([[south-(north-south)*ratio,west-(east-west)*ratio],
        [north+(north-south)*ratio,east+(east-west)*ratio]])
    };
  }
  function project(point, zoom=0) {
    const scale=256*Math.pow(2,zoom), sin=Math.sin(point.lat*Math.PI/180);
    return {x:scale*(point.lng+180)/360,
      y:scale*(0.5-Math.log((1+sin)/(1-sin))/(4*Math.PI))};
  }
  function layer(kind, points, options) {
    return {kind,points,options,handlers:{},
      bindTooltip(html,settings){this.tooltip=html;this.tooltipOptions=settings;return this;},
      on(event,handler){this.handlers[event]=handler;return this;},
      addTo(target){target.addLayer(this);return this;}};
  }
  let map;
  const L={
    latLngBounds:bounds, canvas:options=>options, divIcon:options=>options,
    tileLayer:()=>({addTo:()=>{}}),
    layerGroup:()=>({layers:[],addTo(){return this;},
      addLayer(item){this.layers.push(item);return this;},clearLayers(){this.layers=[];return this;}}),
    marker:(points,options)=>layer('marker',points,options),
    circleMarker:(points,options)=>layer('circleMarker',points,options),
    polyline:(points,options)=>layer('polyline',points,options),
    map(id,options) {
      const handlers=new Map();
      map={id,options:{...options},size:{x:0,y:0},zoom:options.zoom,
        minZoom:options.minZoom??0,maxBounds:options.maxBounds,fitCalls:[],zoomOutCalls:0,
        attributionControl:{setPrefix(){}},
        on(events,handler,owner){
          for(const event of events.split(' ')) {
            if(!handlers.has(event))handlers.set(event,[]);
            handlers.get(event).push(()=>handler.call(owner));
          }
          return this;
        },
        fire(event){for(const handler of handlers.get(event)||[])handler();return this;},
        getSize(){return this.size;},project,
        getScaleZoom:scale=>Math.log2(scale),
        getZoom(){return this.zoom;},getMinZoom(){return this.minZoom;},
        getMaxZoom(){return this.options.maxZoom;},
        setZoom(value){this.zoom=Math.max(this.minZoom,Math.min(this.getMaxZoom(),value));this.fire('zoomend');return this;},
        setMinZoom(value){this.minZoom=value;this.setZoom(this.zoom);this.fire('zoomlevelschange');return this;},
        setMaxBounds(value){this.maxBounds=value;return this;},
        panInsideBounds(value){this.lastPanBounds=value;return this;},
        getContainer:()=>({parentElement:{querySelector:selector=>controls[selector.slice(1)]||null}}),
        fitBounds(value,settings){
          this.fitCalls.push({bounds:value,settings,minZoom:this.minZoom});
          const sw=project(value.getSouthWest()), ne=project(value.getNorthEast());
          const pad=settings.padding||[0,0];
          const scale=Math.min((this.size.x-2*pad[0])/Math.max(1e-9,Math.abs(ne.x-sw.x)),
            (this.size.y-2*pad[1])/Math.max(1e-9,Math.abs(ne.y-sw.y)));
          return this.setZoom(Math.min(settings.maxZoom,Math.log2(Math.max(1e-9,scale))));
        },
        zoomOut(){this.zoomOutCalls++;return this.setZoom(this.zoom-this.options.zoomDelta);},
        zoomIn(){return this.setZoom(this.zoom+this.options.zoomDelta);},
        invalidateSize(){return this;},addLayer(){return this;},removeLayer(){return this;}
      };
      return map;
    }
  };
  return {L,controls,get map(){return map;}};
}

module.exports = async function run() {
  let passed=0;
  const assert=(ok,name)=>{if(!ok)throw new Error(name);passed++;};
  const harness=leafletHarness(), clicked=[];
  const context=vm.createContext({L:harness.L,console});
  vm.runInContext(fs.readFileSync(path.join(__dirname,'..','frontend','map-adapter.js'),'utf8'),context);
  const adapter=new context.TashuMap('map',id=>clicked.push(id));
  const map=harness.map;

  // Tab switches happen while the map may still have no measured size.
  assert(adapter.setMode('rebalance')===adapter,'Mode changes preserve the fluent map API');
  assert(map.getMinZoom()>=12,'Hidden rebalance map immediately has the Daejeon zoom floor');
  assert(map.maxBounds===adapter.serviceBounds,'Rebalance panning uses the Daejeon bounds');
  map.size={x:360,y:280};
  adapter.invalidate();
  assert(map.getMinZoom()>=12,'Small viewport cannot weaken the rebalance zoom floor');
  assert(map.lastPanBounds===adapter.serviceBounds,'Rebalance resize keeps panning inside Daejeon');
  map.setZoom(map.getMinZoom());
  assert(harness.controls.zoomOut.disabled,'Zoom-out control is disabled at the lower limit');
  const callsAtLimit=map.zoomOutCalls;
  adapter.zoomOut();
  assert(map.zoomOutCalls===callsAtLimit,'Zoom-out is a no-op at the lower limit');
  map.setZoom(map.getMinZoom()+1);
  assert(!harness.controls.zoomOut.disabled,'Zoom-out control re-enables above the lower limit');
  adapter.zoomOut();
  assert(map.zoomOutCalls===callsAtLimit+1,'Zoom-out still works within the allowed range');
  map.setZoom(map.getMaxZoom());
  assert(harness.controls.zoomIn.disabled,'Zoom-in control respects the upper limit');

  adapter.setMode('overview');
  assert(map.getMinZoom()<12,'Overview retains responsive fitting on small screens');
  assert(map.maxBounds===adapter.panBounds,'Overview restores its padded panning bounds');
  adapter.setMode('risk');
  assert(map.getMinZoom()<12,'Risk mode also retains responsive fitting');
  adapter.setMode('rebalance');
  map.size={x:3600,y:2400};
  map.fire('resize');
  assert(map.getMinZoom()>12,'Large screens use a tighter Daejeon fit when needed');
  map.size={x:800,y:600};
  adapter.invalidate();
  assert(map.getMinZoom()>=12,'Returning to a smaller screen preserves the city limit');
  adapter.fitStations([{lat:33,lng:125},{lat:39,lng:130}]);
  assert(map.fitCalls.at(-1).minZoom>=12&&map.getZoom()>=12,'Fit-to-stations cannot zoom beyond the city limit');

  const step=(type,position,name,bikes,extra={})=>({type,lat:36.35+position*.001,
    lng:127.35+position*.001,name,bikes,stationId:'S'+position,...extra});
  const route={coordinates:[[125,33],[130,39]],steps:[
    step('start',0,'차고지',0),
    step('pickup',1,'수거 <img src=x onerror="bad()"> & \'A\'',3),
    step('dropoff',2,'공급지',2),
    step('start',3,'출발 겸 수거',0),step('pickup',3,'출발 겸 수거',1),
    step('start',4,'출발 겸 공급',0),step('dropoff',4,'출발 겸 공급',1),
    step('pickup',5,'혼합 작업',4),step('dropoff',5,'혼합 작업',2,{etaMinutes:12.4}),
    // A later revisit stays separate so its displayed number follows the route.
    step('dropoff',1,'수거지 재방문',1),
    {type:'pickup',lat:NaN,lng:127.35,name:'잘못된 위치'}
  ]};
  adapter.setRoute(route);
  const markers=adapter.routeLayer.layers.filter(item=>item.options?.icon?.className?.includes('tashu-route-number'));
  assert(markers.length===7,'Only consecutive colocated route steps are grouped; invalid locations are omitted');
  for(const [index,kind,label] of [[0,'start','출발'],[1,'pickup','수거'],[2,'dropoff','공급'],
    [3,'pickup','수거'],[4,'dropoff','공급'],[5,'transfer','수거·공급'],[6,'dropoff','공급']]) {
    const marker=markers[index], icon=marker.options.icon;
    assert(icon.className.split(/\s+/).includes('route-'+kind),'Route stop '+(index+1)+' has the '+kind+' visual class');
    assert(icon.html.includes('route-stop-kind')&&icon.html.includes(label),'Route stop '+(index+1)+' carries an explicit action label');
    assert(icon.html.includes('route-stop-number')&&icon.html.includes(String(index+1)),'Route stop '+(index+1)+' carries its visit order');
  }
  assert(markers[1].tooltip.includes('&lt;img')&&!markers[1].tooltip.includes('<img'),'Station names cannot inject HTML into route tooltips');
  assert(markers[1].tooltip.includes('&amp;')&&markers[1].tooltip.includes('&#39;'),'Route tooltips escape ampersands and quotes');
  assert(markers[5].tooltip.includes('수거 4대')&&markers[5].tooltip.includes('공급 2대'),'A colocated transfer preserves both quantities');
  assert(markers[5].tooltip.includes('추정 도착 +12분'),'Grouped stops preserve their final arrival estimate');
  markers[1].handlers.click();
  assert(clicked.join(',')==='S1','Action markers keep station selection working');
  assert(map.fitCalls.at(-1).minZoom>=12&&map.getZoom()>=12,'Fit-to-route cannot bypass the city zoom floor');
  const fitCount=map.fitCalls.length;
  adapter.setRoute(route,{fit:false});
  assert(map.fitCalls.length===fitCount,'Refreshing a route without fitting preserves the camera');
  assert(adapter.routeLayer.layers.filter(item=>item.options?.icon?.className?.includes('tashu-route-number')).length===7,
    'Redrawing replaces markers rather than duplicating them');
  adapter.clearRoute();
  assert(adapter.routeLayer.layers.length===0,'Clearing a route removes all route overlays');
  return passed;
};

if(require.main===module)module.exports().then(count=>console.log('PASS '+count+' map adapter checks')).catch(error=>{console.error(error);process.exitCode=1;});
