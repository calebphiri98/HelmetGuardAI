// Exercise the complete browser script with fake camera, network, and DOM.
const assert=require('node:assert/strict');
const fs=require('node:fs');const vm=require('node:vm');const path=require('node:path');
const nodes=new Map();let clock=100,stops=0,starts=0,requestCount=0,frameReply=null,tick=null;
const pen={drawImage(){},clearRect(){},strokeRect(){},fillRect(){},fillText(){},measureText(){return {width:30}}};
function node(id){if(!nodes.has(id))nodes.set(id,{hidden:true,dataset:{},textContent:'',checked:id==='consent',readyState:2,videoWidth:640,videoHeight:480,srcObject:null,play:async()=>{},setAttribute(){},classList:{toggle(){}},getContext(){return pen}});return nodes.get(id)}
const track={stop(){stops++},addEventListener(){}};const camera={getTracks(){return [track]},getVideoTracks(){return [track]}};
const document={getElementById:node,createElement(){return {getContext(){return pen},toBlob(cb){cb({})}}},addEventListener(){}};
const response=(body,status=200)=>({ok:status===200,status,json:async()=>body});
async function fetch(url,options={}){
  if(url.endsWith('/config'))return response({code_required:false,save_incidents:false,max_session_seconds:null});
  if(url.endsWith('/start')){assert.deepEqual(JSON.parse(options.body),{consent:true});return response({session:'test-token',max_session_seconds:null})}
  if(url.endsWith('/stop'))return response({ok:true});
  if(url.endsWith('/frame')){requestCount++;return new Promise(resolve=>{frameReply=resolve})}
  throw Error('Unexpected URL '+url);
}
const sandbox={document,window:{addEventListener(){}},navigator:{mediaDevices:{getUserMedia:async()=>{starts++;return camera}}},fetch,AbortController,performance:{now:()=>clock},setTimeout(){return 1},clearTimeout(){},setInterval(cb){tick=cb},console};
vm.createContext(sandbox);vm.runInContext(fs.readFileSync(path.join(__dirname,'../static/browser-entry.js'),'utf8'),sandbox);
const run=s=>vm.runInContext(s,sandbox);const flush=()=>new Promise(resolve=>setImmediate(resolve));
const result=(decision,seq,event=0)=>({fresh:true,decision,seq,event,event_kind:decision,heads:decision==='denied'?1:0,helmets:decision==='allowed'?1:0,width:640,height:480,detections:[]});
(async()=>{
  await flush();run('sound=false');await node('start').onclick();await flush();
  assert.equal(starts,1);assert.equal(requestCount,1);assert.equal(node('capture').hidden,false);assert.equal(node('placeholder').hidden,true);
  clock+=4500;frameReply(response(result('checking',1)));await flush();assert.equal(node('capture').hidden,false);assert.equal(node('detection-overlay').hidden,true);
  let work=run('capture(epoch)');await flush();clock+=4000;frameReply(response({detail:'busy'},503));await work;
  assert.equal(node('capture').hidden,false);assert.equal(stops,0);assert.match(node('detection-status').textContent,/Retrying/);
  work=run('capture(epoch)');await flush();clock+=4400;frameReply(response(result('denied',2,1)));await work;
  assert.equal(node('decision-panel').dataset.state,'denied');assert.equal(node('capture').hidden,false);
  work=run('capture(epoch)');await flush();clock+=1000;frameReply(response({detail:'busy'},429));await work;
  assert.equal(node('decision-panel').dataset.state,'denied');assert.equal(node('capture').hidden,false);
  work=run('capture(epoch)');await flush();clock+=7000;frameReply(response(result('allowed',3,2)));await work;
  assert.notEqual(node('decision-panel').dataset.state,'allowed');assert.equal(node('capture').hidden,false);
  work=run('capture(epoch)');await flush();clock+=1000;frameReply(response(result('allowed',4,2)));await work;
  assert.equal(node('decision-panel').dataset.state,'allowed');assert.equal(node('detection-overlay').hidden,false);
  clock+=6000;run('expireDecision()');assert.notEqual(node('decision-panel').dataset.state,'allowed');assert.equal(node('capture').hidden,false);
  // Keep the same camera stream through the old two-minute deadline.
  clock+=125000;tick();assert.equal(run('active'),true);assert.equal(node('capture').hidden,false);assert.equal(stops,0);
  work=run('capture(epoch)');await flush();clock+=1000;frameReply(response(result('denied',5,3)));await work;assert.equal(node('decision-panel').dataset.state,'denied');assert.equal(starts,1);
  node('stop').onclick();assert.equal(node('capture').hidden,true);assert.equal(stops,1);assert.equal(starts,1);
  console.log('Public browser preview, retries, freshness and stop checks passed.');
})().catch(e=>{console.error(e);process.exitCode=1});
