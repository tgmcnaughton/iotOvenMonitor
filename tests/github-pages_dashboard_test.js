'use strict';
// Execute the actual dashboard script with mock DOM, storage and Particle transport.
const fs = require('fs'), path = require('path'), vm = require('vm'), assert = require('assert');
const html = fs.readFileSync(path.join(__dirname,'../github-pages/docs/index.html'),'utf8');
const script = html.split('<script>')[1].split('</script>')[0];
const id = 'a'.repeat(24);
const config = {product_id:'oven-123',device_id:id,access_token:'test-read-only-token'};
const now = Math.floor(Date.now()/1000);
const payload = {v:1,t:now,s:now-15,q:3,m:2,f:[0,1],d:[[2,3400,3000],[1,3410,3010],[0,3420,null]]};
const other = {...payload, d:[[2,1000,1000],[1,1000,1000],[0,1000,1000]]};
const encoder = new TextEncoder();
const frame = (coreid, packet) => 'event: oven-data\r\ndata: '+JSON.stringify({coreid,data:JSON.stringify(packet)})+'\r\n\r\n';
const chunks = encoder.encode(frame('b'.repeat(24),other)+frame(id,payload)+frame(id,payload));
const nodes = new Map(), storage = new Map(), requests = [];
const element = name => {
 if(!nodes.has(name))nodes.set(name,{
  textContent:'',className:'',disabled:false,style:{},clientWidth:0,clientHeight:0,
  classList:{toggle(){}},addEventListener(){},querySelectorAll(){return [];}
 });
 return nodes.get(name);
};
let abortSeen=false;
const context = vm.createContext({
 console,Date,JSON,Number,Math,Map,TextDecoder,TextEncoder,AbortController,URL,
 setTimeout,clearTimeout,setInterval:()=>0,clearInterval:()=>{},
 ResizeObserver:class {observe(){}},
 document:{getElementById:element},window:{devicePixelRatio:1},
 localStorage:{getItem:k=>storage.get(k)||null,setItem:(k,v)=>storage.set(k,v)},
 fetch:async (url,options)=>{
  requests.push({url,options});
  if(url==='./config.json')return {ok:true,json:async()=>config};
  if(url!=='https://api.particle.io/v1/products/oven-123/events/oven-data')throw Error('Unexpected API call');
  let pos=0;
  return {ok:true,body:{getReader:()=>({
   read:()=>{if(pos<chunks.length){const value=chunks.slice(pos,pos+7);pos+=7;return Promise.resolve({value,done:false})}
    return new Promise(resolve=>{const done=()=>{abortSeen=true;resolve({done:true})};if(options.signal.aborted)done();else options.signal.addEventListener('abort',done,{once:true})});
   },cancel:async()=>{}
  })}};
 }
});
(async()=>{
 vm.runInContext(script,context);
 await new Promise(r=>setTimeout(r,40));
 assert.equal(element('temp0').textContent,'342.0');
 assert.equal(element('temp1').textContent,'—');
 assert.equal(element('fault1').textContent,'Open thermocouple');
 assert.equal(element('count').textContent,'3 stored samples');
 assert.equal(element('status').textContent,'Live');
 assert.equal(requests.length,2);
 assert.equal(requests[1].options.method,'GET');
 assert.equal(requests[1].options.headers.Authorization,'Bearer '+config.access_token);
 assert.equal(requests[0].options.headers,undefined);
 assert(!JSON.stringify([...storage]).includes(config.access_token));
 assert.equal(JSON.parse(storage.get('iotOvenMonitor:v1:'+id)).length,3);
 assert.throws(()=>vm.runInContext('parseConfig({product_id:"REPLACE_WITH_PRODUCT_ID",device_id:"a".repeat(24),access_token:"REPLACE_WITH_TOKEN"})',context));
 assert.throws(()=>vm.runInContext('parseConfig({product_id:"../bad",device_id:"a".repeat(24),access_token:"test"})',context));
 assert.equal(vm.runInContext('parseEnvelope(JSON.stringify({data:"bad",coreid:"b".repeat(24)}),"a".repeat(24))',context),null);
 element('disconnect').onclick();
 await new Promise(r=>setTimeout(r,10));
 assert.equal(abortSeen,true);
 assert.equal(element('status').textContent,'Disconnected · history');
 console.log('PASS: automatic config load, restricted event endpoint, Authorization header, split SSE frames, device filtering, overlapping history, faults, no token persistence, disconnect');
})().catch(e=>{console.error(e);process.exitCode=1;});
