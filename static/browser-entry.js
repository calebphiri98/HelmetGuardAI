'use strict';
const $=id=>document.getElementById(id);
const views={waiting:['—','AWAITING CHECK','Ready to check','Stand alone, face the camera and keep your hard hat on your head.'],checking:['…','CHECK IN PROGRESS','Hold still','Please remain in position while we confirm the detection.'],uncertain:['!','NO ENTRY DECISION','Please try again','Only one person should stand in the centre. Make your head clearly visible.'],allowed:['✓','HELMET DETECTED','You can enter','Helmet detected. Follow the site supervisor’s instructions.'],denied:['×','HELMET REQUIRED','You cannot enter','You are not wearing a helmet. Put on your hard hat and try again.']};
let sound=true,ctx=null,buffers={},source=null,lastEvent=0,timer,active=false,requesting=false,epoch=0,lastFresh=0,voiceKind=null,pendingVoice=null,currentDecision="waiting";
function show(state){
  currentDecision=state;
  // A warning must finish even when a later frame is missed. A green voice
  // must not keep playing after approval is withdrawn.
  if(state!=='allowed'){
    if(pendingVoice==='allowed')pendingVoice=null;
    if(voiceKind==='allowed')stopVoice();
  }
  const v=views[state]||views.waiting;const panel=$('decision-panel');
  if(panel.dataset.state===state&&$('decision-title').textContent===v[2])return;
  panel.dataset.state=state;
  ['decision-icon','decision-kicker','decision-title','decision-text'].forEach((k,i)=>$(k).textContent=v[i]);
}
function message(s){$('error').textContent=s||''}
function stopVoice(){const old=source;source=null;voiceKind=null;if(old){old.onended=null;try{old.stop()}catch{}}}
function silence(){pendingVoice=null;stopVoice()}
async function prepareAudio(){if(!sound)return;try{ctx ||= new (window.AudioContext||window.webkitAudioContext)();await ctx.resume();await Promise.all(['allowed','denied'].map(async k=>{if(!buffers[k]){const r=await fetch('/audio/'+k+'.wav');if(!r.ok)throw Error('Voice clip missing');buffers[k]=await ctx.decodeAudioData(await r.arrayBuffer())}}))}catch(e){message('Voice could not be enabled. Check browser audio or use the on-screen decision.')}}
function announce(state){
  if(!sound)return;
  if(state==='allowed'&&(currentDecision!=='allowed'||performance.now()-lastFresh>3000))return;
  if(!ctx||!buffers[state]||ctx.state!=='running'){message('Voice unavailable. Read the on-screen decision or toggle Sound to enable audio.');return}
  if(source){
    if(voiceKind==='denied'){pendingVoice=state;return}
    stopVoice();
  }
  const current=ctx.createBufferSource();source=current;voiceKind=state;
  current.buffer=buffers[state];current.connect(ctx.destination);
  current.onended=()=>{
    if(source!==current)return;
    source=null;voiceKind=null;
    const next=pendingVoice;pendingVoice=null;
    if(next&&active&&sound)announce(next);
  };
  current.start();
}

let stream=null,token=null,controller=null,configReady=false,config=null;
let validUntil=0,overlayUntil=0,sessionUntil=0,failures=0,lastSeq=-1;
const MAX_APPROVAL_AGE=6000, MAX_RESPONSE_AGE=15000, MAX_OVERLAY_AGE=2500;
const canvas=document.createElement('canvas');
async function request(path,options={}){
  const r=await fetch('/api/browser/'+path,{cache:'no-store',...options});
  if(!r.ok){let reason;try{reason=(await r.json()).detail}catch{}const e=Error(typeof reason==='string'?reason:'Request failed ('+r.status+')');e.status=r.status;throw e}
  return r.json();
}
function status(text){const el=$('detection-status');if(el.textContent!==text)el.textContent=text}
function buttons(){ $('start').disabled=!configReady||active||requesting;$('stop').disabled=!active&&!requesting; }
function cameraState(text,running=false){$('camera-state').textContent=text;$('camera-state').classList.toggle('running',running)}
function clearOverlay(){const el=$('detection-overlay');el.hidden=true;overlayUntil=0;}
function preview(on){$('capture').hidden=!on;$('placeholder').hidden=on;$('target').hidden=!on;$('live-tag').hidden=!on;if(!on)clearOverlay();}
function closeTracks(){if(stream)stream.getTracks().forEach(t=>t.stop());stream=null;$('capture').srcObject=null}
function endSession(old){if(old)fetch('/api/browser/stop',{method:'POST',headers:{'X-Checkpoint-Session':old},keepalive:true}).catch(()=>{})}
function stop(){epoch++;active=false;requesting=false;clearTimeout(timer);controller?.abort();controller=null;endSession(token);token=null;closeTracks();silence();show('waiting');preview(false);validUntil=0;lastFresh=0;sessionUntil=0;cameraState('Camera off');status('Waiting for camera.');buttons()}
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
function expireDecision(){if(validUntil&&performance.now()>validUntil){validUntil=0;show('checking');status('Waiting for a fresh AI result. Hold still.')}}
function transient(text){
  // Keep the real camera stream visible. Never keep an approval through an error.
  if(currentDecision==='allowed'||currentDecision!=='denied'||!validUntil||performance.now()>validUntil){validUntil=0;show('checking')}
  clearOverlay();cameraState('Camera live',true);status(text);
}
function consume(s,started){
  const age=performance.now()-started;
  if(!s.fresh||age>MAX_RESPONSE_AGE||!Number.isFinite(s.seq)||s.seq<=lastSeq){transient('AI response delayed. Waiting for a fresh result.');return}
  lastSeq=s.seq;lastFresh=performance.now();renderOverlay(s,age);
  const counts=`Latest check: ${s.heads??0} head(s), ${s.helmets??0} helmet(s) · ${(age/1000).toFixed(1)} s response.`;
  if(s.decision==='allowed'&&age>=MAX_APPROVAL_AGE){transient('AI response too slow to confirm entry safely. Hold still.');return}
  const state=Object.hasOwn(views,s.decision)?s.decision:'checking';
  validUntil=state==='allowed'?started+MAX_APPROVAL_AGE:state==='denied'?performance.now()+8000:0;
  show(state);cameraState('Camera live',true);status(counts);message('');
  if(s.event>lastEvent&&s.event_kind===state&&['allowed','denied'].includes(state)){
    lastEvent=s.event;announce(state);
  }
}
async function capture(version){
  if(!active||version!==epoch)return;
  let delay=500;
  try{
    if(sessionUntil&&performance.now()>=sessionUntil){stop();message('Demo session ended. Click Start check to try again.');return}
    const video=$('capture');if(video.readyState<2||!video.videoWidth){transient('Waiting for camera frames…');delay=750;return}
    const scale=Math.min(1,640/Math.max(video.videoWidth,video.videoHeight));canvas.width=Math.round(video.videoWidth*scale);canvas.height=Math.round(video.videoHeight*scale);
    const started=performance.now();canvas.getContext('2d').drawImage(video,0,0,canvas.width,canvas.height);
    const blob=await new Promise(resolve=>canvas.toBlob(resolve,'image/jpeg',.72));
    if(!active||version!==epoch)return;
    if(!blob)throw Error('Could not encode camera frame.');
    const c=new AbortController();controller=c;const deadline=setTimeout(()=>c.abort(),20000);
    let s;try{s=await request('frame',{method:'POST',headers:{'Content-Type':'image/jpeg','X-Checkpoint-Session':token},body:blob,signal:c.signal})}finally{clearTimeout(deadline);if(controller===c)controller=null}
    if(!active||version!==epoch)return;
    if(sessionUntil&&performance.now()>=sessionUntil){stop();message('Demo session ended. Click Start check to try again.');return}
    failures=0;consume(s,started);
  }catch(e){
    if(!active||version!==epoch)return;
    if(e.status===401){stop();message('Session ended. Click Start check to try again.');return}
    failures++;delay=Math.min(3000,700*2**Math.min(failures,2));
    transient([409,429,503].includes(e.status)?'AI server busy. Retrying automatically…':'AI connection delayed. Retrying automatically…');
  }finally{if(active&&version===epoch)timer=setTimeout(()=>capture(version),delay)}
}
$('start').onclick=async()=>{
  if(active||requesting||!configReady)return;
  if(!$('consent').checked){message('Please confirm the camera-processing notice.');return}
  if(!navigator.mediaDevices?.getUserMedia){message('Camera access requires HTTPS or localhost.');return}
  requesting=true;buttons();const version=++epoch;message('');cameraState('Starting…');
  try{
    const audio=prepareAudio();
    const local=await navigator.mediaDevices.getUserMedia({video:{width:{ideal:640},height:{ideal:480},facingMode:'user'},audio:false});
    if(version!==epoch){local.getTracks().forEach(t=>t.stop());return}
    stream=local;const video=$('capture');video.srcObject=stream;preview(true);await video.play();
    if(version!==epoch)return;
    for(const track of local.getVideoTracks())track.addEventListener('ended',()=>{if(version===epoch){stop();message('Camera disconnected. Start another check.')}});
    cameraState('Camera live',true);status('Connecting to the AI engine…');
    const c=new AbortController();controller=c;const deadline=setTimeout(()=>c.abort(),20000);
    let s;try{s=await request('start',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({consent:true}),signal:c.signal})}finally{clearTimeout(deadline);if(controller===c)controller=null}
    if(version!==epoch){endSession(s.session);return}
    token=s.session;lastEvent=0;lastSeq=-1;lastFresh=0;validUntil=0;failures=0;sessionUntil=s.max_session_seconds?performance.now()+s.max_session_seconds*1000:0;active=true;requesting=false;buttons();show('checking');status('AI checking. Hold still briefly.');
    await audio;if(version===epoch&&active)capture(version);
  }catch(e){if(version===epoch){stop();message(e.status===429?'Demo capacity reached. Please try again shortly.':e.message||'Camera permission denied.')}}
  finally{if(version===epoch){requesting=false;buttons()}}
};
$('stop').onclick=stop;
$('sound').onclick=async()=>{sound=!sound;$('sound').textContent=sound?'Sound on':'Sound off';$('sound').setAttribute('aria-pressed',String(sound));if(!sound)silence();else await prepareAudio()};
$('admin-link').onclick=()=>stop();window.addEventListener('pagehide',stop);
document.addEventListener('visibilitychange',()=>{if(document.hidden&&(active||requesting)){stop();message('Camera stopped when this page was hidden. Click Start check to resume.')}});
setInterval(()=>{
  if(!active)return;
  if(sessionUntil&&performance.now()>=sessionUntil){stop();message('Demo session ended. Click Start check to try again.');return}
  expireDecision();if(overlayUntil&&performance.now()>overlayUntil)clearOverlay();
},250);
buttons();request('config').then(s=>{config=s;configReady=true;$('consent-text').textContent=s.save_incidents?'I agree to camera processing. Sampled frames are sent to the application server; potential violation photographs may be saved for administrator review.':'I agree to camera processing. Sampled frames are sent to the application server for analysis; this public demo does not save incident photographs or records.';if(s.max_session_seconds)status('Public demo · up to '+s.max_session_seconds+' seconds per check.');buttons()}).catch(e=>message('Cannot connect to the application. '+e.message));
