const fs=require('node:fs'), path=require('node:path'), crypto=require('node:crypto');
const root=__dirname, pub=path.join(root,'public'), dest=path.join(root,'dist');
const model=path.join(pub,'models','helmet_detector.onnx');
const expected='a3d3f1c684f1d3dbf4acef68d68761bfe41744c5ea81e91d5b10e613283a0705';
if(!fs.existsSync(model))throw Error('Missing verified ONNX model. See VERCEL_SETUP.md.');
if(crypto.createHash('sha256').update(fs.readFileSync(model)).digest('hex')!==expected)throw Error('ONNX fingerprint mismatch.');
const mobile=path.join(pub,'models','helmet_detector_320.onnx'), manifest=path.join(pub,'models','mobile-model.json');
if(fs.existsSync(mobile)!==fs.existsSync(manifest))throw Error('Mobile model and manifest must be provided together.');
if(fs.existsSync(mobile)){
 const m=JSON.parse(fs.readFileSync(manifest,'utf8'));
 if(m.size!==320||m.parent_sha256!=='eb0bafac892bbe26385e57e8e006a82d95be7cb138b32230a6621863f3f73033'||crypto.createHash('sha256').update(fs.readFileSync(mobile)).digest('hex')!==m.sha256)throw Error('Mobile model fingerprint mismatch.');
 console.log('Mobile model fingerprint verified.');
}else console.log('Mobile model not yet exported; mobile visitors can use online detection.');
const runtime=path.join(root,'node_modules','onnxruntime-web','dist');
for(const n of ['ort.wasm.min.js','ort-wasm-simd-threaded.mjs','ort-wasm-simd-threaded.wasm'])if(!fs.existsSync(path.join(runtime,n)))throw Error('Missing runtime '+n);
fs.rmSync(dest,{recursive:true,force:true});fs.cpSync(pub,dest,{recursive:true});
fs.mkdirSync(path.join(dest,'runtime'),{recursive:true});
for(const n of fs.readdirSync(runtime))if(n==='ort.wasm.min.js'||/^ort-wasm-simd-threaded(?:\.[\w-]+)?\.(?:mjs|wasm)$/.test(n))fs.copyFileSync(path.join(runtime,n),path.join(dest,'runtime',n));
for(const name of ['LICENSE','ThirdPartyNotices.txt','ThirdPartyNotices']){const p=path.join(root,'node_modules','onnxruntime-web',name);if(fs.existsSync(p))fs.copyFileSync(p,path.join(dest,'runtime',name));}
console.log('Static build ready; model fingerprint verified.');
