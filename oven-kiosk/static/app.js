(function(){
"use strict";
var $=function(id){return document.getElementById(id);};
var minutes=30,state=null,busy=false,queued=false,offline=true,dirty={"1":false,"2":false},saving={"1":false,"2":false};
var colors={"1":"#ffab55","2":"#78bbff"};
function connection(kind,message){$("connection").className="connection "+kind;$("connection-text").textContent=message;}
function fmt(x){return typeof x==="number"&&isFinite(x)?x.toFixed(1):"—";}
function localTime(t){return new Date(t*1000).toLocaleTimeString([], {hour:"numeric",minute:"2-digit",second:"2-digit"});}
function feedback(o,msg,error){var e=$("feedback"+o);e.textContent=msg;e.className="feedback"+(error?" error":"");}
function activeTarget(o){if(!state)return 0;return state.ovens.filter(function(x){return x.oven===o;})[0].target;}
function edit(o){dirty[o]=true;$("save"+o).classList.add("pending");feedback(o,"",false);}
function render(){
 if(!state)return;
 var unhealthy=0;
 state.ovens.forEach(function(o){
   var id=o.oven, val=o.latest&&o.latest[1], age=o.latest?Math.max(0,state.now-o.latest[0]+((Date.now()/1000)-state.received)):null;
   var status=o.status;if(status==="live"&&age>(o.stale_seconds||270))status="stale";
   if(offline)status="offline";
   $("temp"+id).textContent=fmt(val);
   var label=status==="live"?"":status==="fault"?"Probe fault":status==="stale"?"Stale · "+Math.floor(age/60)+"m":status==="offline"?"Offline":"No data";
   if(status!=="live")unhealthy++;
   $("probe"+id).textContent=label;
   $("probe"+id).className="probe"+(status!=="live"?" bad":"");
   $("oven"+id).classList.toggle("unreliable",status!=="live");
   var err=typeof val==="number"&&o.target>0?val-o.target:null;
   if(status!=="live")$("delta"+id).textContent=o.target>0?"Target "+fmt(o.target)+"° · reading unreliable":"Reading unavailable";
   else $("delta"+id).textContent=err===null?"No target set":(err>=0?"+":"")+fmt(err)+"° from "+fmt(o.target)+"°";
   if(!dirty[id]&&!saving[id]&&document.activeElement!==$("target"+id))$("target"+id).value=o.target;
 });
 if(offline)connection("warn","Reconnecting");else if(state.demo)connection("demo","Demo");else if(unhealthy)connection("warn","Check readings");else connection("live","Live");
 var latest=state.ovens.map(function(o){return o.latest?o.latest[0]:0;});
 $("last-update").textContent=Math.max.apply(null,latest)>0?"Last sample "+localTime(Math.max.apply(null,latest)):"Waiting for temperatures";
 draw();
}
function refresh(){
 if(busy){queued=true;return;}
 busy=true;var requested=minutes;
 fetch("/api/dashboard?minutes="+requested,{cache:"no-store",credentials:"same-origin"}).then(function(r){if(!r.ok)throw Error("Read failed");return r.json();}).then(function(data){
   if(requested!==minutes){queued=true;return;}
   state=data;state.received=Date.now()/1000;offline=false;render();
 }).catch(function(){offline=true;connection("warn","Reconnecting");if(state)render();}).finally(function(){busy=false;if(queued){queued=false;refresh();}});
}
function write(o){
 if(saving[o])return;
 var input=$("target"+o), value=Number(input.value);
 if(input.value.trim()===""||!isFinite(value)||value<0||value>600||(value>0&&value<100)){feedback(o,"Enter 100–600°F or 0 for off.",true);return;}
 saving[o]=true;$("save"+o).disabled=true;feedback(o,"Saving…",false);
 fetch("/api/setpoint",{method:"POST",credentials:"same-origin",headers:{"Content-Type":"application/json"},body:JSON.stringify({oven:o,target_f:value})}).then(function(r){if(!r.ok)throw Error("Write failed");return r.json();}).then(function(result){
   dirty[o]=false;input.value=result.target_f;$("save"+o).classList.remove("pending");feedback(o,"",false);
   if(state){var x=state.ovens.filter(function(v){return v.oven===o;})[0];x.target=result.target_f;render();}
   refresh();
 }).catch(function(){feedback(o,"Not saved. Try again.",true);}).finally(function(){saving[o]=false;$("save"+o).disabled=false;});
}
["1","2"].forEach(function(o){
 $("target"+o).addEventListener("input",function(){edit(o);});
 $("form"+o).addEventListener("submit",function(e){e.preventDefault();write(o);});
});
Array.prototype.forEach.call(document.querySelectorAll("[data-step]"),function(b){
 b.addEventListener("click",function(){var id=b.dataset.oven, step=Number(b.dataset.step),input=$("target"+id),v=Number(input.value)||0;
 if(v===0&&step>0)v=350;else if(v===100&&step<0)v=0;else v=Math.max(0,Math.min(600,v+step));
 if(v>0&&v<100)v=100;
 input.value=v;edit(id);});
});
Array.prototype.forEach.call(document.querySelectorAll("[data-range]"),function(b){
 b.setAttribute("aria-pressed",b.classList.contains("active")?"true":"false");
 b.addEventListener("click",function(){
  minutes=Number(b.dataset.range);
  Array.prototype.forEach.call(document.querySelectorAll("[data-range]"),function(p){p.classList.toggle("active",p===b);p.setAttribute("aria-pressed",p===b?"true":"false");});
  refresh();
 });
});
$("show-targets").addEventListener("change",draw);
$("fullscreen").addEventListener("click",function(){if(document.fullscreenElement){if(document.exitFullscreen)document.exitFullscreen();}else if(document.documentElement.requestFullscreen){document.documentElement.requestFullscreen().catch(function(){});}});
function draw(){
 var node=$("chart");if(!state||!window.d3)return;
 var width=node.clientWidth||600,height=Math.max(90,node.clientHeight||230);
 var margin={top:8,right:13,bottom:25,left:43},w=Math.max(20,width-margin.left-margin.right),h=Math.max(30,height-margin.top-margin.bottom);
 var show=$("show-targets").checked, values=[];
 state.ovens.forEach(function(o){o.series.forEach(function(p){if(p[1]!==null)values.push(p[1]);});if(show)o.targets.forEach(function(p){if(p[1]>0)values.push(p[1]);});});
 var min=values.length?d3.min(values):0,max=values.length?d3.max(values):500;
 var pad=Math.max(10,(max-min)*.09), domain=[Math.floor((min-pad)/10)*10,Math.ceil((max+pad)/10)*10];
 if(domain[1]-domain[0]<40)domain=[domain[0]-10,domain[1]+10];
 var x=d3.scaleTime().domain([new Date(state.start*1000),new Date(state.now*1000)]).range([0,w]);
 var y=d3.scaleLinear().domain(domain).nice(5).range([h,0]);
 d3.select(node).selectAll("*").remove();
 var svg=d3.select(node).append("svg").attr("viewBox","0 0 "+width+" "+height).attr("width",width).attr("height",height);
 var g=svg.append("g").attr("transform","translate("+margin.left+","+margin.top+")");
 var ticks=Math.max(2,Math.floor(w/93));
 g.append("g").attr("class","grid").call(d3.axisLeft(y).ticks(h<130?3:5).tickSize(-w).tickFormat(""));
 g.append("g").attr("class","axis").call(d3.axisLeft(y).ticks(h<130?3:5).tickFormat(function(v){return v+"°";}).tickSize(0).tickPadding(6));
 g.append("g").attr("class","axis").attr("transform","translate(0,"+h+")").call(d3.axisBottom(x).ticks(ticks).tickFormat(d3.timeFormat("%-I:%M")).tickSize(0).tickPadding(9));
 var clip=svg.append("defs").append("clipPath").attr("id","chart-clip");clip.append("rect").attr("width",w).attr("height",h);
 var plot=g.append("g").attr("clip-path","url(#chart-clip)");
 var line=d3.line().defined(function(p){return p[1]!==null;}).x(function(p){return x(new Date(p[0]*1000));}).y(function(p){return y(p[1]);});
 state.ovens.forEach(function(o){
   var data=[],prev=null;
   o.series.forEach(function(p){if(prev&&(o.gaps?o.gaps.indexOf(p[0])>=0:p[0]-prev[0]>270))data.push([p[0],null]);data.push(p);prev=p;});
   plot.append("path").datum(data).attr("d",line).attr("fill","none").attr("stroke",colors[o.oven]).attr("stroke-width",2.5).attr("stroke-linejoin","round");
   if(o.latest&&o.latest[1]!==null)plot.append("circle").attr("cx",x(new Date(o.latest[0]*1000))).attr("cy",y(o.latest[1])).attr("r",3).attr("fill",colors[o.oven]);
   if(show)o.targets.forEach(function(p,i){
     var a=Math.max(state.start,p[0]),b=Math.min(state.now,i+1<o.targets.length?o.targets[i+1][0]:state.now);
     if(p[1]>0&&b>a)plot.append("line").attr("x1",x(new Date(a*1000))).attr("x2",x(new Date(b*1000))).attr("y1",y(p[1])).attr("y2",y(p[1])).attr("stroke",colors[o.oven]).attr("stroke-width",1.4).attr("stroke-dasharray","6 5").attr("opacity",.7);
   });
 });
 var guide=g.append("line").attr("y1",0).attr("y2",h).attr("stroke","#8a9299").attr("stroke-dasharray","3 3").style("display","none");
 var tip=d3.select(node).append("div").attr("class","tooltip").attr("hidden",true);
 function inspect(pos){var xx=Math.max(0,Math.min(w,pos[0])),t=x.invert(xx).getTime()/1000;guide.attr("x1",xx).attr("x2",xx).style("display",null);tip.attr("hidden",null).text(localTime(t));
  state.ovens.forEach(function(o){var best=null,dist=Infinity;o.series.forEach(function(p){var d=Math.abs(p[0]-t);if(d<dist){dist=d;best=p;}});tip.append("div").style("color",colors[o.oven]).text((o.oven==="1"?"Upper ":"Lower ")+(best&&dist<135&&best[1]!==null?fmt(best[1])+"°F":"—"));});
  tip.style("left",Math.min(Math.max(0,xx+margin.left+8),Math.max(0,width-133))+"px").style("top","8px");}
 g.append("rect").attr("width",w).attr("height",h).attr("fill","transparent").on("mousemove",function(){inspect(d3.mouse(this));}).on("mouseleave",function(){guide.style("display","none");tip.attr("hidden",true);}).on("touchstart",function(){var pos=d3.touches(this);if(pos.length)inspect(pos[0]);}).on("touchend",function(){guide.style("display","none");tip.attr("hidden",true);});
}
var resizeTimer;window.addEventListener("resize",function(){clearTimeout(resizeTimer);resizeTimer=setTimeout(draw,100);});
if (window.ResizeObserver) { new ResizeObserver(function(){ clearTimeout(resizeTimer); resizeTimer=setTimeout(draw,60); }).observe($("chart")); }
document.addEventListener("fullscreenchange",function(){setTimeout(draw,100);});
refresh();setInterval(refresh,5000);
})();
