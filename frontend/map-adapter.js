/* Leaflet presentation adapter. Coordinates and inventory are supplied by the app. */
(function (root) {
  'use strict';
  function escape(value) {
    return String(value === undefined || value === null ? '' : value).replace(/[&<>"']/g, function (c) {
      return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c];
    });
  }
  function validPoint(point) {
    return point && Number.isFinite(point.lat) && Number.isFinite(point.lng) && point.lat >= -90 && point.lat <= 90 && point.lng >= -180 && point.lng <= 180;
  }
  function quantity(station, horizon) {
    var value = horizon === 'now' ? station.stock : station['forecast' + horizon];
    return typeof value === 'number' && Number.isFinite(value) && value >= 0 ? value : null;
  }
  function stationPopupContent(station, inventoryLabel) {
    var stock=quantity(station,'now');
    var label=inventoryLabel==='마지막 저장 재고'?inventoryLabel:'대여 가능 자전거';
    var accessibleLabel=inventoryLabel&&inventoryLabel!=='현재 재고'?inventoryLabel:'대여소 현재 재고';
    return '<section class="station-map-card" aria-label="'+escape(accessibleLabel)+'">'+
      '<h3>'+escape(station.name)+'</h3><div class="station-map-stock">'+
      '<span>'+escape(label)+'</span><strong class="station-map-count'+(stock===0?' is-empty':'')+'">'+
      (stock===null?'확인 중':escape(stock)+'<span>대</span>')+'</strong></div></section>';
  }
  function TashuMap(elementId, onStationClick) {
    if (!root.L) throw new Error('실제 지도를 표시하려면 Leaflet을 먼저 불러와야 합니다.');
    this.L = root.L;
    this.onStationClick = typeof onStationClick === 'function' ? onStationClick : function () {};
    this.stations = [];
    this.mode = 'overview';
    this.stationPopup = null;
    this.popupStationId = null;
    // Daejeon service area, including the outermost Tashu stations and a margin.
    this.serviceBounds = this.L.latLngBounds([[36.24,127.27],[36.49,127.50]]);
    this.panBounds = this.serviceBounds.pad(0.15);
    this.map = this.L.map(elementId, {
      center:this.serviceBounds.getCenter(),zoom:12,maxZoom:19,zoomSnap:0.25,zoomDelta:0.5,
      maxBounds:this.panBounds,maxBoundsViscosity:1,
      zoomControl:false,preferCanvas:true,attributionControl:true
    });
    this.L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
      maxZoom:19,
      attribution:'&copy; <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap contributors</a>'
    }).addTo(this.map);
    this.map.attributionControl.setPrefix('<a href="https://leafletjs.com" target="_blank" rel="noopener">Leaflet</a>');
    this.stationLayer = this.L.layerGroup().addTo(this.map);
    this.routeLayer = this.L.layerGroup().addTo(this.map);
    this.canvas = this.L.canvas({padding:0.5});
    this.map.on('resize',this.limitArea,this);
    this.map.on('zoomend zoomlevelschange',this.syncZoomControls,this);
    var self=this;
    this.map.on('popupclose',function(event){
      if(event.popup===self.stationPopup){self.stationPopup=null;self.popupStationId=null;}
    });
    this.limitArea();
  }
  TashuMap.prototype.setMode = function (mode) {
    this.mode=['overview','risk','rebalance'].includes(mode)?mode:'overview';
    return this.limitArea();
  };
  TashuMap.prototype.limitArea = function () {
    var bounds=this.mode==='rebalance'?this.serviceBounds:this.panBounds;
    this.map.setMaxBounds(bounds);
    var size=this.map.getSize();
    if(size.x<=0 || size.y<=0){
      if(this.mode==='rebalance')this.map.setMinZoom(12);
      this.syncZoomControls();
      return this;
    }
    // Compute the fit zoom independently of the old minimum, so a narrower
    // viewport can still show every station after a resize or tab change.
    var sw=this.map.project(this.serviceBounds.getSouthWest(),0);
    var ne=this.map.project(this.serviceBounds.getNorthEast(),0);
    var scale=Math.min(Math.max(1,size.x-76)/Math.abs(ne.x-sw.x),Math.max(1,size.y-76)/Math.abs(ne.y-sw.y));
    var snap=this.map.options.zoomSnap;
    var minimum=Math.floor(this.map.getScaleZoom(scale,0)/snap)*snap;
    // A small viewport must not turn the operations map into a national map.
    if(this.mode==='rebalance')minimum=Math.max(12,minimum);
    this.map.setMinZoom(Math.min(this.map.getMaxZoom(),minimum));
    this.map.panInsideBounds(bounds,{animate:false});
    this.syncZoomControls();
    return this;
  };
  TashuMap.prototype.syncZoomControls = function () {
    var controls=this.map.getContainer().parentElement;
    var zoomOut=controls.querySelector('#zoomOut'),zoomIn=controls.querySelector('#zoomIn');
    if(zoomOut) zoomOut.disabled=this.map.getZoom()<=this.map.getMinZoom();
    if(zoomIn) zoomIn.disabled=this.map.getZoom()>=this.map.getMaxZoom();
    return this;
  };
  TashuMap.prototype.setStations = function (stations, horizon, threshold, options) {
    this.stations = Array.isArray(stations) ? stations.filter(validPoint) : [];
    this.inventoryLabel = options && options.inventoryLabel || '현재 재고';
    horizon = horizon || 'now';
    threshold = Number.isFinite(threshold) ? threshold : 3;
    this.stationLayer.clearLayers();
    var self=this, colors={unknown:'#8294a7',empty:'#ff8589',low:'#f0be70',normal:'#58d0b5'};
    this.stations.forEach(function (station) {
      var value=quantity(station,horizon);
      var status=value===null?'unknown':value===0?'empty':value<=threshold?'low':'normal';
      var caption=value===null?'예측 미연결':value+'대';
      var label=horizon==='now'?self.inventoryLabel:horizon+'분 후';
      var marker=self.L.circleMarker([station.lat,station.lng], {
        renderer:self.canvas,radius:status==='empty'?5.2:status==='low'?4.2:3.3,
        color:status==='empty'?'#ffd0d2':'#132a30',weight:status==='empty'?1.5:1,
        fillColor:colors[status],fillOpacity:status==='unknown'?0.5:0.76,
        bubblingMouseEvents:false
      });
      marker.bindTooltip('<strong>'+escape(station.name)+'</strong><br>'+escape(station.id)+' · '+escape(label)+' '+caption, {direction:'top',opacity:0.97});
      marker.on('click',function(){self.onStationClick(station.id);});
      self.stationLayer.addLayer(marker);
    });
    if(this.popupStationId!==null)this.showStationPopup(this.popupStationId);
    return this;
  };
  TashuMap.prototype.showStationPopup = function (id) {
    var station=this.stations.find(function(item){return String(item.id)===String(id);});
    if(!station)return this.closeStationPopup();
    this.popupStationId=station.id;
    if(!this.stationPopup)this.stationPopup=this.L.popup({
      className:'tashu-station-popup',minWidth:205,maxWidth:300,
      autoPanPadding:[20,20],closeButton:true,autoClose:true,closeOnClick:true
    });
    this.stationPopup.setLatLng([station.lat,station.lng]).setContent(stationPopupContent(station,this.inventoryLabel)).openOn(this.map);
    return this;
  };
  TashuMap.prototype.closeStationPopup = function () {
    if(this.stationPopup)this.map.closePopup(this.stationPopup);
    this.stationPopup=null;
    this.popupStationId=null;
    return this;
  };
  TashuMap.prototype.fitStations = function (stations) {
    var points=(Array.isArray(stations)?stations:this.stations).filter(validPoint).map(function(s){return [s.lat,s.lng];});
    if(points.length) this.map.fitBounds(this.L.latLngBounds(points),{padding:[38,38],maxZoom:15,animate:false});
    return this;
  };
  TashuMap.prototype.setRoute = function (route, options) {
    this.clearRoute();
    if(!route) return this;
    var geometry=route.geometry;
    var coordinates=geometry&&geometry.type==='LineString'?geometry.coordinates:route.coordinates;
    if(!Array.isArray(coordinates) || coordinates.length<2) return this;
    var points=coordinates.filter(function(p){return Array.isArray(p)&&p.length>=2&&validPoint({lat:p[1],lng:p[0]});}).map(function(p){return [p[1],p[0]];});
    if(points.length<2) return this;
    var self=this, estimated=!!route.estimated;
    this.L.polyline(points,{color:'#0d1c27',weight:9,opacity:0.8,interactive:false}).addTo(this.routeLayer);
    this.L.polyline(points,{color:'#43d9c0',weight:4,opacity:0.95,dashArray:estimated?'9 7':null})
      .bindTooltip(estimated?'이동 연결선 · 도로 경로 미확인':'도로 이동 경로 · 실시간 교통 미반영',{sticky:true})
      .addTo(this.routeLayer);
    var groups=[];
    (Array.isArray(route.steps)?route.steps:[]).filter(validPoint).forEach(function(step){
      var prev=groups[groups.length-1];
      if(prev && prev.lat===step.lat && prev.lng===step.lng){prev.steps.push(step);return;}
      groups.push({lat:step.lat,lng:step.lng,steps:[step]});
    });
    groups.forEach(function(group,index){
      var step=group.steps[group.steps.length-1];
      var action={start:'출발',pickup:'수거',dropoff:'공급'};
      var pickup=group.steps.some(function(s){return s.type==='pickup';});
      var dropoff=group.steps.some(function(s){return s.type==='dropoff';});
      var kind=pickup&&dropoff?'transfer':pickup?'pickup':dropoff?'dropoff':'start';
      var label=kind==='transfer'?'수거·공급':action[kind];
      var tooltip='<strong>'+(index+1)+'. '+escape(step.name)+'</strong><br>'+group.steps.map(function(s){
        var operation=action[s.type]||'경유';
        var amount=Number.isFinite(s.bikes)&&s.bikes>0?' '+s.bikes+'대':'';
        return operation+amount;
      }).join(' → ');
      if(Number.isFinite(step.etaMinutes))tooltip+='<br>추정 도착 +'+Math.round(step.etaMinutes)+'분';
      var node=self.L.marker([group.lat,group.lng],{
        icon:self.L.divIcon({className:'tashu-route-number route-'+kind,html:'<span class="route-stop-number">'+(index+1)+'</span><span class="route-stop-kind">'+label+'</span>',iconSize:[42,49],iconAnchor:[21,17]}),
        keyboard:true,title:(index+1)+'. '+label+' · '+String(step.name||''),zIndexOffset:1000
      }).bindTooltip(tooltip,{direction:'top',offset:[0,-13],opacity:0.97});
      if(step.stationId)node.on('click',function(){self.onStationClick(step.stationId);});
      node.addTo(self.routeLayer);
    });
    // A sparse directional arrow follows a segment near each quarter of the road line.
    [0.25,0.5,0.75].forEach(function(fraction){
      var index=Math.min(points.length-2,Math.max(0,Math.floor((points.length-1)*fraction)));
      var from=points[index],to=points[index+1];
      if(from[0]===to[0]&&from[1]===to[1])return;
      var middle=[(from[0]+to[0])/2,(from[1]+to[1])/2];
      var angle=Math.atan2(to[1]-from[1],-(to[0]-from[0]))*180/Math.PI;
      self.L.marker(middle,{
        interactive:false,keyboard:false,
        icon:self.L.divIcon({className:'tashu-route-arrow',html:'<span style="display:block;width:18px;height:18px;color:#a2ffe9;font:bold 19px/18px sans-serif;text-shadow:0 1px 4px #002820;transform:rotate('+angle+'deg)">▲</span>',iconSize:[18,18],iconAnchor:[9,9]})
      }).addTo(self.routeLayer);
    });
    if(!options||options.fit!==false)this.map.fitBounds(this.L.latLngBounds(points),{padding:[45,45],maxZoom:15,animate:false});
    return this;
  };
  TashuMap.prototype.clearRoute = function () {this.routeLayer.clearLayers();if(this.currentStepMarker){this.map.removeLayer(this.currentStepMarker);this.currentStepMarker=null;}return this;};
  TashuMap.prototype.highlightStep = function (step, focus) {
    if(this.currentStepMarker) this.map.removeLayer(this.currentStepMarker);
    this.currentStepMarker=null;
    if(!validPoint(step))return this;
    this.currentStepMarker=this.L.circleMarker([step.lat,step.lng],{radius:20,color:'#f3ba64',weight:3,fillOpacity:0,interactive:false}).addTo(this.map);
    if(focus)this.map.setView([step.lat,step.lng],Math.max(this.map.getZoom(),14),{animate:false});
    return this;
  };
  TashuMap.prototype.invalidate = function () {this.map.invalidateSize({animate:false});this.limitArea();return this;};
  TashuMap.prototype.zoomIn = function () {this.map.zoomIn();return this;};
  TashuMap.prototype.zoomOut = function () {if(this.map.getZoom()>this.map.getMinZoom())this.map.zoomOut();this.syncZoomControls();return this;};
  TashuMap.prototype.reset = function () {return this.fitStations(this.stations);};
  root.TashuMap=TashuMap;
}(typeof globalThis!=='undefined'?globalThis:this));
