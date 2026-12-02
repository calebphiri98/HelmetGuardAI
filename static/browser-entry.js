'use strict';
const $=id=>document.getElementById(id);
const views={waiting:['—','AWAITING CHECK','Ready to check','Stand alone, face the camera and keep your hard hat on your head.'],checking:['…','CHECK IN PROGRESS','Hold still','Please remain in position while we confirm the detection.'],uncertain:['!','NO ENTRY DECISION','Please try again','Only one person should stand in the centre. Make your head clearly visible.'],allowed:['✓','HELMET DETECTED','You can enter','Helmet detected. Follow the site supervisor’s instructions.'],denied:['×','HELMET REQUIRED','You cannot enter','You are not wearing a helmet. Put on your hard hat and try again.']};
let sound=true,ctx=null,buffers={},source=null,session=null,lastEvent=0,lastSeq=-1,frameURL=null,timer,active=false,requesting=false,stopping=false,epoch=0,lastFresh=0,voiceKind=null,pendingVoice=null,currentDecision="waiting";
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

let stream=null,token=null,controller=null,configReady=false,codeRequired=false;
const canvas=document.createElement('canvas');
async function request(path,options={}){
  const r=await fetch('/api/browser/'+path,{cache:'no-store',...options});
  if(!r.ok){let reason;try{reason=(await r.json()).detail}catch{}const e=Error(typeof reason==='string'?reason:'Request failed ('+r.status+')');e.status=r.status;throw e}
  return r.json();
}
function clearFrame(){if(frameURL)URL.revokeObjectURL(frameURL);frameURL=null;$('frame').hidden=true;$('frame').removeAttribute('src');$('placeholder').hidden=false;$('target').hidden=true;$('live-tag').hidden=true}
function buttons(){ $('start').disabled=!configReady||active||requesting||stopping;$('stop').disabled=!active&&!requesting; }
function cameraState(text,running=false){$('camera-state').textContent=text;$('camera-state').classList.toggle('running',running)}
function closeTracks(){if(stream)stream.getTracks().forEach(t=>t.stop());stream=null;$('capture').srcObject=null}
function endSession(old){if(old)fetch('/api/browser/stop',{method:'POST',headers:{'X-Checkpoint-Session':old},keepalive:true}).catch(()=>{})}
function stop(){epoch++;active=false;requesting=false;clearTimeout(timer);controller?.abort();controller=null;endSession(token);token=null;closeTracks();silence();show('waiting');clearFrame();cameraState('Camera off');buttons()}
function renderFrame(s){const bytes=Uint8Array.from(atob(s.jpeg),c=>c.charCodeAt(0));const next=URL.createObjectURL(new Blob([bytes],{type:'image/jpeg'}));if(frameURL)URL.revokeObjectURL(frameURL);frameURL=next;$('frame').src=next;$('frame').hidden=false;$('placeholder').hidden=true;$('target').hidden=false;$('live-tag').hidden=false;}
async function capture(version){
  if(!active||version!==epoch)return;
  try{
    const video=$('capture');if(video.readyState<2||!video.videoWidth)throw Error('Waiting for camera frames.');
    const scale=Math.min(1,640/Math.max(video.videoWidth,video.videoHeight));canvas.width=Math.round(video.videoWidth*scale);canvas.height=Math.round(video.videoHeight*scale);
    canvas.getContext('2d').drawImage(video,0,0,canvas.width,canvas.height);
    const blob=await new Promise(resolve=>canvas.toBlob(resolve,'image/jpeg',.78));
    if(!active||version!==epoch)return;
    if(!blob)throw Error('Could not encode camera frame.');
    const started=performance.now();const c=new AbortController();controller=c;const deadline=setTimeout(()=>c.abort(),12000);
    let s;try{s=await request('frame',{method:'POST',headers:{'Content-Type':'image/jpeg','X-Checkpoint-Session':token},body:blob,signal:c.signal})}finally{clearTimeout(deadline);if(controller===c)controller=null}
    if(!active||version!==epoch)return;
    if(!s.fresh||performance.now()-started>3000){show('waiting');clearFrame();cameraState('Checking connection');return}
    lastFresh=performance.now();show(s.decision);renderFrame(s);cameraState('Camera live',true);message('');
    if(s.event>lastEvent){lastEvent=s.event;if(s.event_age!==null&&s.event_age<=4&&s.event_kind===s.decision&&['allowed','denied'].includes(s.decision))announce(s.decision)}
  }catch(e){if(!active||version!==epoch)return;show('waiting');clearFrame();cameraState('Waiting for detection');message(e.status===409?'Detection engine busy. Retrying…':e.message);if(e.status===401){stop();message('Session expired. Start a new check.');return}}
  finally{if(active&&version===epoch)timer=setTimeout(()=>capture(version),500)}
}
$('start').onclick=async()=>{
  if(active||requesting||!configReady)return;
  if(!$('consent').checked){message('Please confirm the camera-processing notice.');return}
  if(codeRequired&&!$('checkpoint-code').value){message('Enter the checkpoint access code.');return}
  if(!navigator.mediaDevices?.getUserMedia){message('Camera access requires HTTPS or localhost.');return}
  requesting=true;buttons();const version=++epoch;message('');cameraState('Starting…');
  try{
    // Resume audio in the click gesture, then request camera access.
    const audio=prepareAudio();
    const local=await navigator.mediaDevices.getUserMedia({video:{width:{ideal:640},height:{ideal:480},facingMode:'user'},audio:false});
    if(version!==epoch){local.getTracks().forEach(t=>t.stop());return}
    stream=local;$('capture').srcObject=stream;await $('capture').play();await audio;
    if(version!==epoch)return;
    const s=await request('start',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({code:$('checkpoint-code').value,consent:true})});
    if(version!==epoch){endSession(s.session);return}
    token=s.session;lastEvent=0;lastFresh=0;active=true;requesting=false;$('checkpoint-code').value='';buttons();show('checking');capture(version);
  }catch(e){if(version===epoch){stop();message(e.message||'Camera permission denied.')}}
  finally{if(version===epoch){requesting=false;buttons()}}
};
$('stop').onclick=stop;
$('sound').onclick=async()=>{sound=!sound;$('sound').textContent=sound?'Sound on':'Sound off';$('sound').setAttribute('aria-pressed',String(sound));if(!sound)silence();else await prepareAudio()};
$('admin-link').onclick=()=>stop();window.addEventListener('pagehide',stop);
document.addEventListener('visibilitychange',()=>{if(document.hidden)stop()});
setInterval(()=>{if(lastFresh&&performance.now()-lastFresh>3000){show('waiting');clearFrame();cameraState('Waiting for fresh frame');lastFresh=0}},500);
buttons();request('config').then(s=>{configReady=true;codeRequired=s.code_required;$('code-label').hidden=!codeRequired;buttons()}).catch(e=>message('Cannot connect to the application. '+e.message));
