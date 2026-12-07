/* YOLOv8 detection postprocessing and independent entry verification. */
(function(root){
'use strict';
const SIZE=640,CONF=.40,IOU=.45;
function geometry(w,h,size=SIZE){if(![320,640].includes(size))throw Error("Unsupported input size");if(!Number.isFinite(w)||!Number.isFinite(h)||w<=0||h<=0)throw Error('Invalid image dimensions');const r=Math.min(size/w,size/h),rw=Math.round(w*r),rh=Math.round(h*r);return {w,h,r,rw,rh,left:Math.max(0,Math.round((size-rw)/2-.1)),top:Math.max(0,Math.round((size-rh)/2-.1))}}
function tensorFromRGBA(rgba,size=SIZE){if(![320,640].includes(size)||rgba.length!==size*size*4)throw Error('Invalid input');const n=size*size,a=new Float32Array(n*3);for(let i=0;i<n;i++){a[i]=rgba[4*i]/255;a[i+n]=rgba[4*i+1]/255;a[i+2*n]=rgba[4*i+2]/255}return a}
function overlap(a,b){const x=Math.max(0,Math.min(a[2],b[2])-Math.max(a[0],b[0])),y=Math.max(0,Math.min(a[3],b[3])-Math.max(a[1],b[1]));const z=x*y;return z/Math.max(1e-9,(a[2]-a[0])*(a[3]-a[1])+(b[2]-b[0])*(b[3]-b[1])-z)}
function decode(data,dims,g,size=SIZE){const expected=[320,640].includes(size)?21*(size/32)**2:0;if(!expected||dims.length!==3||dims[0]!==1||dims[1]!==6||dims[2]!==expected||data.length!==6*expected)throw Error('Unexpected ONNX output shape');const n=dims[2],candidates=[];
 for(let i=0;i<n;i++){const h=data[4*n+i],p=data[5*n+i],cls=p>h?1:0,score=Math.max(h,p),x=data[i],y=data[n+i],w=data[2*n+i],hh=data[3*n+i];if(![score,x,y,w,hh].every(Number.isFinite)||score<=CONF||w<=0||hh<=0)continue;candidates.push({class:cls,confidence:score,box:[x-w/2,y-hh/2,x+w/2,y+hh/2]})}
 candidates.sort((a,b)=>b.confidence-a.confidence);const kept=[];for(const c of candidates){if(kept.some(k=>k.class===c.class&&overlap(k.box,c.box)>IOU))continue;kept.push(c);if(kept.length>=300)break}
 return kept.map(d=>({...d,box:d.box.map((v,i)=>Math.trunc(Math.max(0,Math.min(i%2?g.h:g.w,(v-(i%2?g.top:g.left))/g.r))))})).filter(d=>d.box[2]>d.box[0]&&d.box[3]>d.box[1]);
}
function classify(d,w,h){if(!d.length)return 'waiting';if(d.length!==1)return 'uncertain';const [x1,y1,x2,y2]=d[0].box,cx=(x1+x2)/(2*w),cy=(y1+y2)/(2*h);if(cx<.25||cx>.75||cy<.10||cy>.85||x2-x1<.08*w||y2-y1<.08*h)return 'uncertain';return d[0].class===1?'allowed':d[0].class===0?'denied':'uncertain'}
// A phone may need several seconds per inference. Keep the observation
// spacing separate from the maximum age of each individual result (UI).
const MAX_GAP=8000,MAX_ROUND=15000;
class Check{
 constructor(){this.reset()}
 reset(){this.last=null;this.since=null;this.hits=0;this.head=[]}
 update(d,w,h,t){
  if(this.last!==null&&(t<=this.last||t-this.last>MAX_GAP))this.reset();
  this.last=t;const k=classify(d,w,h);this.head=this.head.filter(a=>t-a<=MAX_GAP);
  if(k==='allowed'){
   // A long round cannot accumulate indefinitely; contradictory evidence resets it.
   this.head=[];
   if(this.since===null||t-this.since>MAX_ROUND){this.since=t;this.hits=1}else this.hits++;
   if(this.hits>=3&&t-this.since>=1000)return 'allowed';
  }else{this.since=null;this.hits=0}
  if(k==='uncertain')this.head=[];
  if(k==='denied'){this.head.push(t);if(this.head.length>=2&&t-this.head[0]>=250)return 'denied'}
  return k==='uncertain'?'uncertain':'checking';
 }
}
const api={SIZE,geometry,tensorFromRGBA,decode,classify,Check,overlap};if(typeof module!=='undefined'&&module.exports)module.exports=api;else root.HelmetCore=api;
})(typeof self!=='undefined'?self:globalThis);
