'use strict';
const $=id=>document.getElementById(id);
const views={waiting:['—','Ready to check','Start the camera to check your helmet.'],checking:['…','Checking…','Hold still and face the camera.'],uncertain:['!','Please try again','Stand alone and keep your head clearly visible.'],allowed:['✓','You can enter','Helmet detected.'],denied:['×','You cannot enter','You are not wearing a helmet.']};
const MAX_APPROVAL_AGE=6000,MAX_OVERLAY_AGE=2500,ROUND_PAUSE=2000;
let stream=null,worker=null,configReady=true,active=false,requesting=false,epoch=0,timer=null;
let pending=null,job=0,lastTiming='',lastHint='',inputSize=640,slowCount=0;const check=new HelmetCore.Check();
let overlayUntil=0,validUntil=0,currentDecision='waiting',phase='idle';
let ctx=null,buffers={},audioLoad=null,source=null,audioFinish=null,voiceProblem=false;
const canvas=document.createElement('canvas');
function show(state){currentDecision=state;const v=views[state]||views.waiting;$('decision-panel').dataset.state=state;['decision-icon','decision-title','decision-text'].forEach((k,i)=>$(k).textContent=v[i])}
function message(text){$('error').textContent=text||'';$('error').hidden=!text}
function status(text){if(text)console.debug('[HelmetGuard]',text)}
function fallback(on){$('online-fallback').hidden=!on}
function isMobile(){return navigator.userAgentData?.mobile===true||/Android|iPhone|iPad|iPod|Mobile/i.test(navigator.userAgent||'')||(navigator.platform==='MacIntel'&&navigator.maxTouchPoints>1)}
function buttons(){ $('start').hidden=active||requesting;$('start').disabled=!configReady||active||requesting;$('stop').hidden=!active&&!requesting;$('sound').hidden=!voiceProblem; }
function cameraState(text,running=false){$('camera-state').textContent=text;$('camera-state').classList.toggle('running',running)}
function clearOverlay(){ $('detection-overlay').hidden=true;overlayUntil=0; }
function preview(on){$('capture').hidden=!on;$('placeholder').hidden=on;$('live-tag').hidden=!on;if(!on)clearOverlay()}
function closeTracks(){if(stream)stream.getTracks().forEach(t=>t.stop());stream=null;$('capture').srcObject=null}
function closeWorker(reason='Check stopped'){if(worker){worker.terminate();worker=null}if(pending){const p=pending;pending=null;clearTimeout(p.timer);p.reject(Error(reason))}}
function workerCall(type,fields={},transfer=[]){if(!worker)return Promise.reject(Error('AI engine not running'));if(pending)return Promise.reject(Error('Inference already running'));return new Promise((resolve,reject)=>{const id=++job;const timer=setTimeout(()=>{closeWorker('AI processing timed out. Try again or use another device.')},type==='load'?90000:30000);pending={id,resolve,reject,timer};try{worker.postMessage({id,type,...fields},transfer)}catch(e){clearTimeout(timer);pending=null;reject(e)}})}
function openWorker(){worker=new Worker('/inference-worker.js?v=stable-3');worker.onmessage=({data:m})=>{if(!pending||m.id!==pending.id)return;if(m.progress){status(m.progress);return}const p=pending;pending=null;clearTimeout(p.timer);m.error?p.reject(Error(m.error)):p.resolve(m)};worker.onerror=e=>closeWorker(e.message||'AI engine could not start in this browser. Try current Chrome or Safari.');worker.onmessageerror=()=>closeWorker('AI engine response could not be read.')}
async function initializeWorker(version){
  openWorker();return await workerCall('load',{preferMobile:isMobile()});
}
function stopVoice(){if(audioFinish)audioFinish(false);else if(source){try{source.stop()}catch{}source=null}}
function stop(){epoch++;active=false;requesting=false;phase='idle';lastTiming='';lastHint='';slowCount=0;fallback(false);clearTimeout(timer);closeWorker();check.reset();closeTracks();stopVoice();show('waiting');preview(false);validUntil=0;cameraState('Camera off');status('');buttons()}
function audioProblem(){voiceProblem=true;buttons();message('Sound is off. Tap Enable sound to hear the result.')}
function bounded(p,ms){let id;return Promise.race([p,new Promise((_,reject)=>{id=setTimeout(()=>reject(Error('Timed out')),ms)})]).finally(()=>clearTimeout(id))}
// Call resume synchronously from the Start Camera / Enable sound gesture.
async function prepareAudio(){
  try{
    ctx ||= new (window.AudioContext||window.webkitAudioContext)();
    const resumed=ctx.resume();
    if(!audioLoad){audioLoad=Promise.all(['allowed','denied'].map(async k=>{if(!buffers[k]){const r=await fetch('/audio/'+k+'.wav');if(!r.ok)throw Error('Voice clip missing');buffers[k]=await ctx.decodeAudioData(await r.arrayBuffer())}})).catch(e=>{audioLoad=null;throw e})}
    await bounded(Promise.all([resumed,audioLoad]),8000);
    if(ctx.state!=='running')throw Error('Audio suspended');
    voiceProblem=false;buttons();message('');return true;
  }catch{audioProblem();return false}
}
async function announce(state,version,deadline){
  if(!active||version!==epoch)return false;
  if(!ctx||!buffers[state]||ctx.state!=='running'){
    if(!await prepareAudio())return false;
  }
  if(!active||version!==epoch)return false;
  if(state==='allowed'&&performance.now()>=deadline)return false;
  return new Promise(resolve=>{
    let node,watchdog,settled=false;
    const finish=ok=>{if(settled)return;settled=true;clearTimeout(watchdog);if(node){node.onended=null;if(!ok)try{node.stop()}catch{}try{node.disconnect()}catch{}}if(source===node)source=null;if(audioFinish===finish)audioFinish=null;resolve(ok)};
    try{node=ctx.createBufferSource();source=node;audioFinish=finish;node.buffer=buffers[state];node.connect(ctx.destination);node.onended=()=>finish(true);watchdog=setTimeout(()=>finish(false),Math.max(3000,(node.buffer.duration||4)*1000+1500));node.start()}catch{finish(false)}
  });
}
function renderOverlay(s,age){
  clearOverlay();
  // Do not paint boxes from an old image onto a newer moving live feed.
  if(age>=MAX_OVERLAY_AGE||!s.width||!s.height||!Array.isArray(s.detections))return;
  const el=$('detection-overlay');el.width=s.width;el.height=s.height;
  const pen=el.getContext('2d');pen.clearRect(0,0,el.width,el.height);pen.lineWidth=2;pen.font='14px sans-serif';
  for(const d of s.detections){if(!Array.isArray(d.box)||d.box.length!==4)continue;const [x1,y1,x2,y2]=d.box;
    if(![x1,y1,x2,y2].every(Number.isFinite))continue;
    const color=d.class===0?'#e45346':'#24ae69';pen.strokeStyle=color;pen.fillStyle=color;pen.strokeRect(x1,y1,x2-x1,y2-y1);
    const label=(d.class===0?'head':'helmet')+' '+Number(d.confidence).toFixed(2);const y=Math.max(18,y1);pen.fillRect(x1,y-18,pen.measureText(label).width+8,18);pen.fillStyle='#fff';pen.fillText(label,x1+4,y-4);
  }
  el.hidden=false;overlayUntil=performance.now()+Math.min(1200,MAX_OVERLAY_AGE-age);
}

function expireDecision(){if(validUntil&&performance.now()>=validUntil){validUntil=0;show('checking')}}
function transient(text){validUntil=0;show('checking');clearOverlay();status(text)}
function schedule(version,delay){if(active&&version===epoch){clearTimeout(timer);timer=setTimeout(()=>capture(version),delay)}}
async function completeRound(state,started,version){
  phase='announcing';validUntil=state==='allowed'?started+MAX_APPROVAL_AGE:0;show(state);status(lastTiming);
  const spoken=await announce(state,version,validUntil);
  if(!active||version!==epoch)return;
  if(!spoken){if(state==='allowed'&&performance.now()>=validUntil){show('checking')}else audioProblem()}
  // No new inference during playback or the two-second pause. The camera stays live.
  phase='pause';timer=setTimeout(()=>{if(!active||version!==epoch)return;check.reset();validUntil=0;clearOverlay();show('checking');status(lastTiming);phase='checking';capture(version)},ROUND_PAUSE);
}
async function capture(version){
 if(!active||version!==epoch||phase!=='checking')return;
 try{
  const video=$('capture');if(video.readyState<2||!video.videoWidth){transient('Waiting for camera frames…');schedule(version,500);return}
  const scale=Math.min(1,640/Math.max(video.videoWidth,video.videoHeight));const w=Math.round(video.videoWidth*scale),h=Math.round(video.videoHeight*scale);
  const g=HelmetCore.geometry(w,h,inputSize),started=performance.now();status('Analyzing…'+(lastTiming?' '+lastTiming+' · '+lastHint:''));canvas.width=canvas.height=inputSize;const pen=canvas.getContext('2d',{willReadFrequently:true});pen.fillStyle='rgb(114,114,114)';pen.fillRect(0,0,inputSize,inputSize);pen.drawImage(video,g.left,g.top,g.rw,g.rh);
  const input=HelmetCore.tensorFromRGBA(pen.getImageData(0,0,inputSize,inputSize).data,inputSize);
  const s=await workerCall('infer',{input:input.buffer,geometry:g},[input.buffer]);if(!active||version!==epoch)return;
  const age=performance.now()-started;
  const detections=Array.isArray(s.detections)?s.detections:[];
  lastTiming='Last check: '+(age/1000).toFixed(1)+'s · '+inputSize+'px';
  if(age>=MAX_APPROVAL_AGE){check.reset();lastHint='Stale result discarded';transient(lastTiming+' · '+lastHint);if(++slowCount>=2){stop();fallback(true);message('This check is taking too long. Try online detection.');}return}slowCount=0;
  renderOverlay({width:w,height:h,detections:s.detections},age);
  const state=check.update(detections,w,h,started);
  const kind=HelmetCore.classify(detections,w,h);
  const hint=kind==='waiting'?'No confident head or helmet detected.':kind==='uncertain'?'Center one head in the camera view.':kind==='allowed'?'Helmet detected; confirming…':'Head detected; confirming…';
  lastHint=hint;status(lastTiming+' · '+hint);
  if(state==='allowed'||state==='denied')await completeRound(state,started,version);else show(state);
 }catch(e){if(active&&version===epoch){console.warn('[HelmetGuard]',e);stop();fallback(true);message('Unable to complete the check. Try again or use online detection.')}}finally{if(active&&version===epoch&&phase==='checking')schedule(version,450)}
}
$('start').onclick=async()=>{
  if(active||requesting||!configReady)return;
  if(!navigator.mediaDevices?.getUserMedia){message('Camera access requires HTTPS or localhost.');return}
  requesting=true;buttons();const version=++epoch;message('');fallback(false);cameraState('Starting…');
  try{
    const audio=prepareAudio();
    const local=await navigator.mediaDevices.getUserMedia({video:{width:{ideal:640},height:{ideal:480},facingMode:'user'},audio:false});
    if(version!==epoch){local.getTracks().forEach(t=>t.stop());return}
    stream=local;const video=$('capture');video.srcObject=stream;preview(true);await video.play();if(version!==epoch)return;
    for(const track of local.getVideoTracks())track.addEventListener('ended',()=>{if(version===epoch){stop();message('Camera disconnected. Start Camera again.')}});
    cameraState('Camera live',true);status('Loading AI model on this device…');show('checking');
    const info=await initializeWorker(version);if(version!==epoch)return;inputSize=info.size||640;if(![320,640].includes(inputSize))throw Error('Unsupported model input');
    check.reset();validUntil=0;active=true;requesting=false;phase='checking';buttons();show('checking');status('');await audio;if(active&&version===epoch)capture(version);
  }catch(e){if(version===epoch){console.warn('[HelmetGuard]',e);stop();if(e.name==='NotAllowedError'||e.name==='NotFoundError'){message('Camera unavailable. Check your camera permissions and try again.')}else{fallback(true);message('Unable to start the check. Try again or use online detection.')}}}finally{if(version===epoch){requesting=false;buttons()}}
};
$('stop').onclick=stop;
$('sound').onclick=()=>prepareAudio();
$('admin-link').onclick=()=>stop();window.addEventListener('pagehide',stop);
document.addEventListener('visibilitychange',()=>{if(document.hidden&&(active||requesting)){stop();message('Camera stopped when the page was hidden. Click Start Camera to resume.')}});
setInterval(()=>{if(active){expireDecision();if(overlayUntil&&performance.now()>overlayUntil)clearOverlay()}},250);
buttons();
