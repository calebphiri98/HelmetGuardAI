// Actual browser script with simulated DOM, audio, camera, clock and server.
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm'),path=require('node:path');
const nodes=new Map(),timers=new Map(),sources=[],frames=[];let clock=100,id=0,starts=0,stops=0,reply=null,tick,failAudio=false;
const pen={drawImage(){},clearRect(){},strokeRect(){},fillRect(){},fillText(){},measureText(){return {width:30}}};
function node(k){if(!nodes.has(k))nodes.set(k,{hidden:true,dataset:{},textContent:'',readyState:2,videoWidth:640,videoHeight:480,srcObject:null,play:async()=>{},classList:{toggle(){}},getContext(){return pen}});return nodes.get(k)}
const track={stop(){stops++},addEventListener(){}};const camera={getTracks(){return [track]},getVideoTracks(){return [track]}};
const document={getElementById:node,createElement(){return {getContext(){return pen},toBlob(cb){cb({})}}},addEventListener(){}};
class AudioContext {constructor(){this.state='suspended';this.destination={}}resume(){if(failAudio)return Promise.reject(Error('blocked'));this.state='running';return Promise.resolve()}decodeAudioData(){return Promise.resolve({duration:2})}createBufferSource(){const s={connect(){},disconnect(){},start(){if(failAudio)throw Error('audio failure');this.started=true},stop(){this.stopped=true},finish(){this.onended?.()}};sources.push(s);return s}}
const response=(body,status=200)=>({ok:status===200,status,json:async()=>body,arrayBuffer:async()=>new ArrayBuffer(4)});
async function fetch(url,options={}){
 if(url.startsWith('/audio/'))return response({});
 if(url.endsWith('/config'))return response({code_required:false,save_incidents:false,max_session_seconds:null});
 if(url.endsWith('/start')){assert.deepEqual(JSON.parse(options.body),{consent:true});return response({session:'test-token'})}
 if(url.endsWith('/stop'))return response({ok:true});
 if(url.endsWith('/frame')){frames.push(options.headers['X-Checkpoint-Round']);return new Promise(resolve=>{reply=resolve})}
 throw Error('Unexpected '+url)
}
const sandbox={document,window:{AudioContext,addEventListener(){}},navigator:{mediaDevices:{getUserMedia:async()=>{starts++;return camera}}},fetch,AbortController,performance:{now:()=>clock},setTimeout(fn,ms){timers.set(++id,{fn,at:clock+ms});return id},clearTimeout(i){timers.delete(i)},setInterval(fn){tick=fn},console};
vm.createContext(sandbox);vm.runInContext(fs.readFileSync(path.join(__dirname,'../static/browser-entry.js'),'utf8'),sandbox);
const run=s=>vm.runInContext(s,sandbox),flush=()=>new Promise(r=>setImmediate(r));
async function advance(ms){const end=clock+ms;while(true){const next=[...timers].filter(([,t])=>t.at<=end).sort((a,b)=>a[1].at-b[1].at)[0];if(!next)break;clock=next[1].at;timers.delete(next[0]);next[1].fn();await flush()}clock=end;tick();await flush()}
function result(decision,seq,round){return {fresh:true,decision,seq,round,event:1,event_kind:decision,heads:decision==='denied'?1:0,helmets:decision==='allowed'?1:0,width:640,height:480,detections:[]}}
async function answer(decision,seq,round,age=1000){await advance(age);reply(response(result(decision,seq,round)));await flush()}
(async()=>{
 await flush();await node('start').onclick();await flush();assert.deepEqual(frames,['0']);assert.equal(node('capture').hidden,false);assert.equal(starts,1);
 await advance(4500);reply(response({detail:'busy'},503));await flush();assert.equal(node('capture').hidden,false);assert.match(node('detection-status').textContent,/Retrying/);await advance(1400);
 await answer('allowed',1,0,7000);assert.notEqual(run('currentDecision'),'allowed');assert.equal(sources.length,0);await advance(500);
 await answer('allowed',2,0);assert.equal(run('currentDecision'),'allowed');assert.equal(sources[0].started,true);assert.equal(run('phase'),'announcing');const before=frames.length;
 await advance(1000);assert.equal(frames.length,before);sources[0].finish();await flush();assert.equal(run('phase'),'pause');await advance(1999);assert.equal(frames.length,before);await advance(1);assert.equal(frames.at(-1),'1');assert.equal(frames.length,before+1);assert.equal(starts,1);assert.equal(stops,0);
 await answer('denied',3,1);assert.equal(run('currentDecision'),'denied');assert.equal(sources[1].started,true);await advance(1000);assert.equal(sources[1].stopped,undefined);sources[1].finish();await flush();await advance(2000);assert.equal(frames.at(-1),'2');
 await answer('denied',4,2);assert.equal(sources[2].started,true);sources[2].finish();await flush();await advance(2000);
 failAudio=true;await answer('denied',5,3);assert.equal(node('sound').hidden,false);assert.match(node('error').textContent,/Sound unavailable/);await advance(2000);assert.equal(frames.at(-1),'4');
 failAudio=false;await node('sound').onclick();assert.equal(node('sound').hidden,true);
 await answer('allowed',6,4);assert.equal(sources.at(-1).started,true);node('stop').onclick();await flush();assert.equal(sources.at(-1).stopped,true);assert.equal(stops,1);assert.equal(node('capture').hidden,true);await advance(3000);assert.equal(run('active'),false);
 console.log('Browser camera, complete voice, fresh rounds, two-second pause, failure recovery and stop tests passed.');
})().catch(e=>{console.error(e);process.exitCode=1});
