'use strict';
importScripts('/runtime/ort.wasm.min.js','/detection-core.js?v=stable-3');
// Restore the configuration that worked on desktop. No nested WASM threads.
ort.env.wasm.numThreads=1;ort.env.wasm.wasmPaths=new URL('/runtime/',self.location.href).href;
let session=null,loading=null,size=640;
const expected='a3d3f1c684f1d3dbf4acef68d68761bfe41744c5ea81e91d5b10e613283a0705';
async function load(preferMobile){if(session)return;if(!loading)loading=(async()=>{
 let url='/models/helmet_detector.onnx',hash=expected;
 if(preferMobile){const r=await fetch('/models/mobile-model.json',{cache:'no-cache'});if(!r.ok)throw Error('Mobile model unavailable');const meta=await r.json();if(meta.size!==320||!/^[a-f0-9]{64}$/.test(meta.sha256)||meta.parent_sha256!=='eb0bafac892bbe26385e57e8e006a82d95be7cb138b32230a6621863f3f73033')throw Error('Invalid mobile model manifest');size=320;url='/models/helmet_detector_320.onnx';hash=meta.sha256;}
 const r=await fetch(url);if(!r.ok)throw Error('Model download failed');const bytes=await r.arrayBuffer();const digest=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',bytes)),v=>v.toString(16).padStart(2,'0')).join('');if(digest!==hash)throw Error('Model integrity check failed');
 session=await ort.InferenceSession.create(bytes,{executionProviders:['wasm'],graphOptimizationLevel:'all'});if(session.inputNames.length!==1||session.outputNames.length!==1)throw Error('Unexpected model contract');
 })();try{await loading}catch(e){loading=null;session=null;throw e}}
self.onmessage=async({data:m})=>{try{await load(m.preferMobile);if(m.type==='load'){postMessage({id:m.id,ready:true,size});return}if(m.type!=='infer')throw Error('Unknown operation');const input=new ort.Tensor('float32',new Float32Array(m.input),[1,3,size,size]);const started=performance.now();const result=await session.run({[session.inputNames[0]]:input});const output=result[session.outputNames[0]];const detections=HelmetCore.decode(output.data,output.dims,m.geometry,size);postMessage({id:m.id,detections,inferenceMs:Math.round(performance.now()-started)});}catch(e){postMessage({id:m.id,error:String(e.message||e)})}};
