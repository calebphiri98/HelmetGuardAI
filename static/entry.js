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
async function api(path,method='GET'){const r=await fetch('/api/'+path,{method,cache:'no-store',signal:AbortSignal.timeout(6000)});if(!r.ok){let s;try{s=(await r.json()).detail}catch{}throw Error(s||r.statusText)}return r.json()}
function clearFrame(){if(frameURL)URL.revokeObjectURL(frameURL);frameURL=null;lastSeq=-1;$('frame').hidden=true;$('frame').removeAttribute('src');$('placeholder').hidden=false;$('target').hidden=true;$('live-tag').hidden=true}
function buttons(){ $('start').disabled=active||requesting||stopping;$('stop').disabled=!active||requesting||stopping; }
async function poll(){const version=epoch;try{const s=await api('entry/status');if(version!==epoch)return;active=['starting','running','stopping'].includes(s.state);buttons();$('camera-state').textContent=s.state==='running'?'Camera live':s.state==='starting'?'Starting…':s.state==='stopping'?'Stopping…':'Camera off';$('camera-state').classList.toggle('running',s.state==='running'&&s.fresh);if(s.session!==session){silence();session=s.session;lastEvent=0;clearFrame()}
if(s.state!=='running'||!s.fresh){show('waiting');if(!active)silence();clearFrame();if(s.error)message(s.error);else if(s.busy)message('The admin dashboard is using the detection engine. Stop its active task first.');return}
lastFresh=performance.now();show(s.decision);
if(s.event>lastEvent){lastEvent=s.event;if(s.event_age!==null&&s.event_age<=4&&s.event_kind===s.decision&&['allowed','denied'].includes(s.decision))announce(s.decision)}
if(s.seq!==lastSeq){const r=await fetch('/api/entry/frame?session='+encodeURIComponent(s.session),{cache:'no-store',signal:AbortSignal.timeout(4000)});if(version!==epoch)return;if(!r.ok)throw Error('Camera frame unavailable');const blob=await r.blob();if(version!==epoch)return;const next=URL.createObjectURL(blob);if(frameURL)URL.revokeObjectURL(frameURL);frameURL=next;$('frame').src=next;$('frame').hidden=false;$('placeholder').hidden=true;$('target').hidden=false;$('live-tag').hidden=false;lastSeq=s.seq}

}catch(e){if(version!==epoch)return;show('waiting');clearFrame();message('Camera connection unavailable. '+e.message)}finally{timer=setTimeout(poll,350)}}
$('start').onclick=async()=>{if(requesting)return;requesting=true;buttons();epoch++;message('');await prepareAudio();try{const s=await api('entry/start','POST');session=s.session;lastEvent=0;active=true;show('waiting')}catch(e){message(e.message)}finally{requesting=false;buttons()}};
$('stop').onclick=async()=>{stopping=true;epoch++;buttons();silence();show('waiting');clearFrame();try{await api('entry/stop','POST')}catch(e){message(e.message)}finally{stopping=false;buttons()}};
$('sound').onclick=async()=>{sound=!sound;$('sound').textContent=sound?'Sound on':'Sound off';$('sound').setAttribute('aria-pressed',String(sound));if(!sound)silence();else{message('');await prepareAudio();}};
$('admin-link').onclick=async e=>{e.preventDefault();if(active){try{await api('entry/stop','POST')}catch(err){message('Could not stop camera: '+err.message);return}}location.href='/admin'};
// The server owns the camera; explicitly stop before closing the page. Best-effort pagehide cleanup.
window.addEventListener('pagehide',()=>{clearTimeout(timer);silence();if(active&&!stopping)fetch('/api/entry/stop',{method:'POST',keepalive:true}).catch(()=>{})});
setInterval(()=>{if(lastFresh&&performance.now()-lastFresh>3000){show('waiting');clearFrame();lastFresh=0}},500);
poll();
