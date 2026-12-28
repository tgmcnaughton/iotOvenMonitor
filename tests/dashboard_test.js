// Node tests for the page's actual wire-format parser and history merge.
// No browser or Particle credentials required.
const fs=require('fs'),vm=require('vm'),assert=require('assert'),path=require('path');
const page=fs.readFileSync(path.join(__dirname,'../web/index.html'),'utf8');
const script=page.split('<script>')[1].split('</script>')[0];
const context=vm.createContext({console,Date,Map,JSON,Number,Math});
const parser=script.slice(0,script.indexOf('function key()'));
const sse=script.slice(script.indexOf('function consumeSSE('),script.indexOf('async function runStream('));
vm.runInContext(parser+sse,context);
const now=Math.floor(Date.now()/1000);
const sample={v:1,t:now,s:now-10,q:4,m:2,f:[0,1],d:[[2,3400,3000],[1,3410,3010],[0,3420,null]]};
context.sample=sample;context.now=now;
assert.equal(vm.runInContext('decode(sample).rows[2][1]',context),3420);
assert.equal(vm.runInContext('decode(sample).rows[2][2]',context),null);
assert.equal(vm.runInContext('decode(sample).rows[0][4]',context),2);
assert.equal(vm.runInContext('merge(decode(sample).rows,decode(sample).rows,now).length',context),3);
assert.equal(vm.runInContext('merge([[now-8*86400,700,700,1,1]],decode(sample).rows,now).length',context),3);
assert.throws(()=>vm.runInContext('decode({...sample,d:[[0,4000,0],[1,4000,0]]})',context));
assert.throws(()=>vm.runInContext('decode({...sample,d:[[0,4000,"bad"]]})',context));
assert.equal(vm.runInContext('decode({v:1,d:[]})',context),null);
context.frame='event: oven-data\r\ndata: '+JSON.stringify({data:JSON.stringify(sample)})+'\r\n\r\n';
assert.equal(vm.runInContext(`let received=[];let rest='';for(const chunk of frame.match(/.{1,7}|[\\r\\n]/gs)){rest=consumeSSE(rest+chunk,x=>received.push(JSON.parse(x)))};received.length`,context),1);
assert.equal(vm.runInContext('decode(received[0].data).rows.length',context),3);
assert.equal(vm.runInContext('decode({...sample,m:3}).m',context),3);
assert.equal(vm.runInContext('decode({...sample,m:4}).m',context),4);
assert.equal(vm.runInContext('INTERVAL[3]',context),300);
assert.equal(vm.runInContext('INTERVAL[4]',context),1800);
console.log('PASS: telemetry validation, null faults, sequence, overlapping merge, expiry, fragmented SSE');
