"""HelmetGuard local and browser-camera monitoring prototype. No training."""
import os
os.environ.setdefault('OPENCV_VIDEOIO_PRIORITY_MSMF','0' if os.name=='nt' else '1000')
os.environ.setdefault('YOLO_OFFLINE','true')
os.environ.setdefault('YOLO_AUTOINSTALL','false')
import csv, hashlib, io, json, logging, math, threading, time, uuid
from urllib.parse import urlsplit
from datetime import datetime, timezone, timedelta
from pathlib import Path
from contextlib import asynccontextmanager
import cv2
import numpy as np
from fastapi import FastAPI, HTTPException, UploadFile, File, Form, Request
from fastapi.responses import FileResponse, Response, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware
from entry_check import EntryCheck
from starlette.concurrency import run_in_threadpool
import admin_auth as auth
import database as storage
from browser_sessions import BrowserSessions

ROOT = Path(__file__).resolve().parent
DATA = Path(os.getenv('HELMETGUARD_DATA',str(ROOT/'data'))).resolve()
MODELS = ROOT/'models'
EXPECTED_HASH = 'eb0bafac892bbe26385e57e8e006a82d95be7cb138b32230a6621863f3f73033'
MAX_UPLOAD = 100*1024*1024
log = logging.getLogger('helmetguard')
PRODUCTION = os.getenv('APP_ENV','local').lower() == 'production'
ORIGIN = os.getenv('APP_ORIGIN','').rstrip('/')
HOST = urlsplit(ORIGIN).netloc if ORIGIN else ''
# Public access: no access code. Public camera evidence is opt-in, not stored by default.
PUBLIC_INCIDENTS = os.getenv('HELMETGUARD_PUBLIC_INCIDENTS','false').strip().lower() == 'true'
if PRODUCTION:
    parsed = urlsplit(ORIGIN)
    if parsed.scheme != 'https' or not parsed.hostname or parsed.username or parsed.password or parsed.path or parsed.query or parsed.fragment or parsed.port:
        raise RuntimeError('Set APP_ORIGIN to the exact public HTTPS origin (no path or port).')
ALLOWED_ORIGINS = {ORIGIN} if PRODUCTION else {'http://127.0.0.1:8765','http://localhost:8765'}
BROWSER_MAX_BYTES = 512*1024
browser_sessions = BrowserSessions()

def now(): return datetime.now(timezone.utc).isoformat(timespec='seconds')
def uid(): return uuid.uuid4().hex

def db():
    return storage.connect(DATA)

def init_db():
    for p in ('evidence','uploads','outputs'): (DATA/p).mkdir(parents=True,exist_ok=True)
    with db() as c:
        c.lock_schema()
        if not c.postgres: c.execute('PRAGMA journal_mode=WAL')
        c.execute("""CREATE TABLE IF NOT EXISTS incidents(id TEXT PRIMARY KEY,created TEXT NOT NULL,source TEXT NOT NULL,heads INTEGER NOT NULL,helmets INTEGER NOT NULL,confidence DOUBLE PRECISION NOT NULL,image TEXT NOT NULL,status TEXT NOT NULL DEFAULT 'pending',note TEXT NOT NULL DEFAULT '')""")
        c.execute('CREATE INDEX IF NOT EXISTS incidents_created ON incidents(created)')
        if c.postgres:
            c.execute("""CREATE TABLE IF NOT EXISTS incident_evidence (
              incident_id TEXT PRIMARY KEY REFERENCES incidents(id) ON DELETE CASCADE,
              image_name TEXT NOT NULL UNIQUE, jpeg BYTEA NOT NULL)""")
            c.execute("""CREATE TABLE IF NOT EXISTS system_settings (
              id INTEGER PRIMARY KEY CHECK(id=1), config_json TEXT NOT NULL)""")
        auth.init(c)

def sha(path):
    with path.open('rb') as f: return hashlib.file_digest(f,'sha256').hexdigest()

def locate_model():
    candidates=[MODELS/'helmet_detector.pt', ROOT/'helmet_detector.pt', Path.home()/'Downloads'/'HelmetDetection'/'helmet_detector.pt']
    override=os.getenv('HELMETGUARD_MODEL')
    if override: candidates.insert(0,Path(override))
    return next((p.resolve() for p in candidates if p.is_file()),None)

class Settings(BaseModel):
    confidence: float=Field(default=.40,ge=.10,le=.90)
    image_size: int=640
    camera_index: int=Field(default=0,ge=0,le=9)
    incident_logging: bool=True
    incident_interval: int=Field(default=15,ge=5,le=300)
    cpu_threads: int=Field(default=2,ge=1,le=8)

settings=Settings()
settings_lock=threading.RLock()

def load_settings():
    global settings
    settings=Settings()
    if storage.database_mode()=='postgres':
        with db() as c:
            row=c.execute('SELECT config_json FROM system_settings WHERE id=1').fetchone()
        raw=row['config_json'] if row else None
    else:
        p=DATA/'settings.json'
        try: raw=p.read_text(encoding='utf-8') if p.exists() else None
        except OSError:
            log.warning('Could not read saved settings; defaults loaded'); raw=None
    if raw is not None:
        try:
            x=Settings(**json.loads(raw))
            if x.image_size in (320,416,640): settings=x
        except Exception: log.warning('Invalid saved settings; defaults loaded')

def persist_settings(value):
    if storage.database_mode()=='postgres':
        with db() as c:
            c.execute('INSERT INTO system_settings(id,config_json) VALUES(1,?) ON CONFLICT (id) DO UPDATE SET config_json=EXCLUDED.config_json',(value.model_dump_json(),))
    else:
        tmp=DATA/'settings.tmp'; tmp.write_text(value.model_dump_json(indent=2),encoding='utf-8'); tmp.replace(DATA/'settings.json')

def config():
    with settings_lock: return settings.model_dump()

class Detector:
    def __init__(self): self.model=None; self.lock=threading.Lock(); self.verified=False
    def load(self):
        if self.model is not None: return
        p=locate_model()
        if p is None: raise RuntimeError('Model missing. Copy helmet_detector.pt from your verified deployment ZIP into models/.')
        if sha(p)!=EXPECTED_HASH: raise RuntimeError('Model SHA256 does not match the trained baseline. Use the original deployment model.')
        from ultralytics import YOLO
        m=YOLO(str(p))
        if dict(m.names)!={0:'head',1:'helmet'}: raise RuntimeError('Unexpected model class mapping')
        self.model=m; self.verified=True
    def predict(self,frame,cfg):
        with self.lock:
            self.load()
            import torch
            if torch.get_num_threads()!=cfg['cpu_threads']: torch.set_num_threads(cfg['cpu_threads'])
            t=time.perf_counter()
            r=self.model.predict(frame,imgsz=cfg['image_size'],conf=cfg['confidence'],iou=.45,device='cpu',rect=False,verbose=False)[0]
            elapsed=(time.perf_counter()-t)*1000
            b=r.boxes
            detections=[]
            if b is not None:
                for xy,score,cls in zip(b.xyxy.cpu().tolist(),b.conf.cpu().tolist(),b.cls.cpu().tolist()):
                    detections.append({'box':[int(z) for z in xy],'confidence':round(float(score),4),'class':int(cls),'label':'head' if int(cls)==0 else 'helmet'})
        canvas=frame.copy()
        for d in detections:
            x1,y1,x2,y2=d['box']; color=(70,83,230) if d['class']==0 else (75,180,48)
            cv2.rectangle(canvas,(x1,y1),(x2,y2),color,2)
            label=f"{d['label']} {d['confidence']:.2f}"
            (w,h),_=cv2.getTextSize(label,cv2.FONT_HERSHEY_SIMPLEX,.55,1)
            y=max(y1,h+8); cv2.rectangle(canvas,(x1,y-h-8),(x1+w+8,y),color,-1)
            cv2.putText(canvas,label,(x1+4,y-4),cv2.FONT_HERSHEY_SIMPLEX,.55,(255,255,255),1,cv2.LINE_AA)
        return canvas,{'heads':sum(d['class']==0 for d in detections),'helmets':sum(d['class']==1 for d in detections),'detections':detections,'inference_ms':round(elapsed,1)}

detector=Detector()
state_lock=threading.RLock()
work={'kind':None,'id':None}
entry_check=EntryCheck()
entry_session=None
camera={'mode':None,'state':'idle','error':None,'heads':0,'helmets':0,'fps':0,'inference_ms':0,'frames':0,'seq':0,'backend':None,'detections':[]}
latest=None
stop_camera=threading.Event()
job=None
stop_video=threading.Event()

def claim(kind,ident=None):
    with state_lock:
        if work['kind']: raise HTTPException(409,f"Stop the active {work['kind']} task first.")
        work.update(kind=kind,id=ident)

def release():
    with state_lock: work.update(kind=None,id=None)

def jpg(frame):
    ok,encoded=cv2.imencode('.jpg',frame,[int(cv2.IMWRITE_JPEG_QUALITY),85])
    if not ok: raise RuntimeError('JPEG encoding failed')
    return encoded.tobytes()

def save_incident(source,result,frame,cfg):
    if not cfg['incident_logging'] or not result['heads']: return None
    ident=uid(); name=ident+'.jpg'; p=DATA/'evidence'/name
    params=(ident,now(),source,result['heads'],result['helmets'],cfg['confidence'],name)
    query='INSERT INTO incidents(id,created,source,heads,helmets,confidence,image) VALUES(?,?,?,?,?,?,?)'
    if storage.database_mode()=='postgres':
        # Keep private evidence small; originals and annotated videos are not uploaded.
        h,w=frame.shape[:2]
        if max(h,w)>1280:
            scale=1280/max(h,w); frame=cv2.resize(frame,(max(1,int(w*scale)),max(1,int(h*scale))),interpolation=cv2.INTER_AREA)
        encoded=jpg(frame)
        with db() as c:
            c.execute(query,params)
            c.execute('INSERT INTO incident_evidence(incident_id,image_name,jpeg) VALUES(?,?,?)',(ident,name,encoded))
    else:
        p.write_bytes(jpg(frame))
        try:
            with db() as c: c.execute(query,params)
        except Exception: p.unlink(missing_ok=True); raise
    return ident

def camera_worker(cfg,mode="camera"):
    global latest
    cap=None
    try:
        detector.load()
        options=[cv2.CAP_DSHOW,cv2.CAP_MSMF] if os.name=='nt' else [cv2.CAP_ANY]
        first=None
        for backend in options:
            if stop_camera.is_set(): return
            cap=cv2.VideoCapture(cfg['camera_index'],backend)
            if cap.isOpened():
                cap.set(cv2.CAP_PROP_FRAME_WIDTH,640); cap.set(cv2.CAP_PROP_FRAME_HEIGHT,480)
                for _ in range(3):
                    ok,frame=cap.read()
                    if ok and frame is not None: first=frame; break
            if first is not None: break
            cap.release(); cap=None
        if cap is None: raise RuntimeError('Camera did not deliver frames. Close other camera apps, check permissions or try camera index 1.')
        with state_lock: camera.update(state='running',backend=cap.getBackendName())
        last_event=-math.inf; start=time.perf_counter(); count=0
        frame=first; failures=0
        while not stop_camera.is_set():
            if frame is None:
                ok,frame=cap.read()
                if not ok or frame is None:
                    failures+=1
                    if failures>=5: raise RuntimeError('Camera disconnected or frame capture failed.')
                    time.sleep(.10); frame=None; continue
            failures=0
            canvas,result=detector.predict(frame,cfg); count+=1
            timestamp=time.monotonic()
            encoded=jpg(canvas)
            if stop_camera.is_set(): break
            changed=False; denied=False
            with state_lock:
                if mode=='entry':
                    changed=entry_check.update(result,frame.shape,timestamp)
                    denied=entry_check.state=='denied'
                latest=encoded
                camera.update(result); camera.update(frames=count,seq=camera['seq']+1,fps=round(count/max(time.perf_counter()-start,.001),1))
            if mode=='entry':
                if changed and denied and not stop_camera.is_set():
                    save_incident('entry',result,canvas,cfg)
            elif result['heads'] and timestamp-last_event>=cfg['incident_interval']:
                if save_incident('camera',result,canvas,cfg): last_event=timestamp
            frame=None
    except Exception as e:
        log.exception('Camera task failed')
        with state_lock: camera.update(state='error',error=str(e))
    finally:
        if cap is not None: cap.release()
        with state_lock:
            if camera['state']!='error': camera['state']='idle'
            camera.update(heads=0,helmets=0,detections=[])
        release()

@asynccontextmanager
async def lifespan(app):
    try:
        if PRODUCTION and storage.database_mode()!='postgres': raise RuntimeError('Production requires PostgreSQL.')
        init_db(); load_settings()
        if PRODUCTION:
            with db() as c:
                if not c.execute('SELECT 1 FROM admin_users LIMIT 1').fetchone(): raise RuntimeError('Create the administrator in Neon before hosting.')
            detector.load()
        log.info('Database mode: %s', storage.database_mode())
        yield
    finally:
        stop_camera.set(); stop_video.set(); browser_sessions.clear(); storage.close_pool()

app=FastAPI(title='HelmetGuard AI',lifespan=lifespan,docs_url=None,redoc_url=None,openapi_url=None)
@app.exception_handler(storage.DatabaseError)
async def database_unavailable(request, exc):
    return JSONResponse({'detail':'Database unavailable. Check the configured database connection.'},status_code=503)

app.add_middleware(TrustedHostMiddleware,allowed_hosts=[HOST] if PRODUCTION else ['localhost','127.0.0.1','[::1]','testserver'])

# Deny by default: only the worker interface and its specific API operations are public.
PUBLIC = {
    ('GET','/'), ('GET','/entry'), ('GET','/entry.html'),
    ('GET','/entry.css'), ('GET','/entry.js'),
    ('GET','/audio/allowed.wav'), ('GET','/audio/denied.wav'),
    ('GET','/login'), ('GET','/login.css'), ('GET','/login.js'),
    ('GET','/browser'), ('GET','/browser-entry.js'), ('GET','/api/browser/config'), ('GET','/health'),
    ('POST','/api/browser/start'), ('POST','/api/browser/frame'), ('POST','/api/browser/stop'),
    ('POST','/api/auth/login'), ('GET','/api/entry/status'),
    ('GET','/api/entry/frame'), ('POST','/api/entry/start'), ('POST','/api/entry/stop')
}

@app.middleware('http')
async def local_guard(request,call_next):
    path=request.scope.get('path',request.url.path)
    method=request.method
    key=('GET' if method=='HEAD' else method,path)
    if method not in ('GET','HEAD','OPTIONS') and (
        (request.headers.get('origin') and request.headers['origin'] not in ALLOWED_ORIGINS) or
        (PRODUCTION and request.headers.get('origin') not in ALLOWED_ORIGINS) or
        request.headers.get('sec-fetch-site')=='cross-site'):
        response=JSONResponse({'detail':'Cross-origin requests are disabled.'},403)
    elif PRODUCTION and (path.startswith('/api/entry/') or path.startswith('/api/camera/')):
        response=JSONResponse({'detail':'Use the browser camera in hosted mode.'},403)
    else:
        user=None
        if key not in PUBLIC:
            try:
                user=await run_in_threadpool(auth.current_user,DATA,request.cookies.get(auth.COOKIE))
            except storage.DatabaseError:
                return JSONResponse({'detail':'Database unavailable. Administrator access blocked.'},status_code=503,headers={'Cache-Control':'no-store'})
        request.state.admin=user
        if key not in PUBLIC and user is None:
            response=(RedirectResponse('/login',status_code=303) if path in ('/admin','/admin/','/index.html') else JSONResponse({'detail':'Administrator sign-in required.'},401))
        else: response=await call_next(request)
    response.headers['X-Content-Type-Options']='nosniff'
    response.headers['Referrer-Policy']='no-referrer'
    response.headers['Cache-Control']='no-store'
    response.headers['X-Frame-Options']='DENY'
    response.headers['Permissions-Policy']='camera=(self), microphone=(), geolocation=()'
    if PRODUCTION: response.headers['Strict-Transport-Security']='max-age=31536000'
    return response

class Login(BaseModel):
    username: str=Field(min_length=1,max_length=32)
    password: str=Field(min_length=1,max_length=128)

@app.get('/login')
def login_page(): return FileResponse(ROOT/'static'/'login.html')

@app.post('/api/auth/login')
def login(value:Login,request:Request):
    token,result=auth.authenticate(DATA,value.username.strip(),value.password)
    if result=='locked': raise HTTPException(429,'Too many attempts. Try again in five minutes.')
    if token is None: raise HTTPException(401,'Incorrect username or password.')
    auth.revoke(DATA,request.cookies.get(auth.COOKIE))
    response=JSONResponse({'ok':True})
    # HTTP loopback only; production HTTPS must use Secure cookies.
    response.set_cookie(auth.COOKIE,token,max_age=auth.SESSION_SECONDS,httponly=True,samesite='strict',secure=PRODUCTION or request.url.scheme=='https',path='/')
    return response

@app.get('/api/auth/me')
def me(request:Request): return request.state.admin

@app.post('/api/auth/logout')
def logout(request:Request):
    auth.revoke(DATA,request.cookies.get(auth.COOKIE))
    response=JSONResponse({'ok':True}); response.delete_cookie(auth.COOKIE,path='/',httponly=True,samesite='strict',secure=PRODUCTION or request.url.scheme=='https'); return response

@app.get('/api/status')
def status():
    p=locate_model()
    with state_lock: active=work.copy()
    return {'model_present':p is not None,'model_verified':detector.verified,'model_path':p.name if p else None,'production':PRODUCTION,'active':active,'device':'CPU','database':storage.database_mode(),'settings':config()}

@app.get('/api/settings')
def get_settings(): return config()

@app.put('/api/settings')
def set_settings(value:Settings):
    global settings
    if value.image_size not in (320,416,640): raise HTTPException(422,'Image size must be 320, 416 or 640.')
    with state_lock:
        if work['kind']: raise HTTPException(409,'Stop active detection before changing settings.')
        with settings_lock:
            persist_settings(value); settings=value
    return config()

def begin_camera(mode):
    if PRODUCTION: raise HTTPException(403,'Use browser camera mode.')
    global latest,entry_session
    with state_lock:
        claim('camera'); stop_camera.clear(); latest=None
        entry_check.reset(); entry_session=uid() if mode=='entry' else None
        camera.update(mode=mode,state='starting',error=None,heads=0,helmets=0,fps=0,inference_ms=0,frames=0,seq=0,backend=None,detections=[])
        cfg=config()
        if mode=='entry':
            # Freeze evaluated input settings; admin settings still control camera, logging and threads.
            cfg.update(confidence=.40,image_size=640)
        threading.Thread(target=camera_worker,args=(cfg,mode),daemon=True).start()
    return {'state':'starting','session':entry_session}

@app.post('/api/camera/start')
def start_camera(): return begin_camera('camera')

@app.post('/api/camera/stop')
def camera_stop():
    with state_lock:
        if work['kind']=='camera': stop_camera.set(); camera['state']='stopping'
        return {'state':camera['state']}

@app.post('/api/entry/start')
def start_entry(): return begin_camera('entry')

@app.post('/api/entry/stop')
def stop_entry():
    with state_lock:
        if work['kind']=='camera' and camera['mode']=='entry':
            stop_camera.set(); camera['state']='stopping'
        return {'ok':True}

@app.get('/api/entry/status')
def entry_status():
    with state_lock:
        if camera['mode']!='entry' or work['kind']!='camera':
            state='error' if camera['mode']=='entry' and camera['state']=='error' else 'idle'
            return {'state':state,'decision':'waiting','event':0,'session':entry_session,'seq':0,'error':camera['error'] if state=='error' else None,'busy':work['kind']}
        info=entry_check.snapshot(time.monotonic())
        if camera['state']!='running': info.update(decision='waiting',fresh=False)
        return {**info,'state':camera['state'],'session':entry_session,'seq':camera['seq'],'error':camera['error'],'busy':None}

@app.get('/api/entry/frame')
def entry_frame(session:str):
    with state_lock:
        if session!=entry_session or camera['mode']!='entry' or camera['state']!='running' or not entry_check.snapshot(time.monotonic())['fresh'] or latest is None:
            raise HTTPException(404,'No current entrance frame.')
        frame=latest
    return Response(frame,media_type='image/jpeg')

@app.get('/api/camera/status')
def camera_status():
    with state_lock: return camera.copy()

@app.get('/api/camera/frame')
def camera_frame():
    with state_lock: frame=latest
    if frame is None: raise HTTPException(404,'No frame available.')
    return Response(frame,media_type='image/jpeg')

def read_upload(upload,limit):
    raw=upload.file.read(limit+1)
    if len(raw)>limit: raise HTTPException(413,'Upload exceeds size limit.')
    if not raw: raise HTTPException(400,'Empty upload.')
    return raw

@app.post('/api/image')
def image_detect(file:UploadFile=File(...)):
    claim('image')
    try:
        if Path(file.filename or '').suffix.lower() not in {'.jpg','.jpeg','.png','.bmp','.webp'}: raise HTTPException(400,'Select a JPG, PNG, BMP or WebP image.')
        # Pillow validates dimensions before OpenCV decodes the file.
        from PIL import Image
        raw=read_upload(file,15*1024*1024)
        try:
            with Image.open(io.BytesIO(raw)) as im:
                if im.width*im.height>24_000_000: raise HTTPException(413,'Image exceeds 24 megapixels.')
        except HTTPException: raise
        except Exception: raise HTTPException(400,'Invalid image file.')
        frame=cv2.imdecode(np.frombuffer(raw,np.uint8),cv2.IMREAD_COLOR)
        if frame is None: raise HTTPException(400,'Invalid image file.')
        cfg=config(); canvas,result=detector.predict(frame,cfg); ident=uid(); (DATA/'outputs'/(ident+'.jpg')).write_bytes(jpg(canvas))
        result.update(image_url=f'/api/output/{ident}.jpg',incident_id=save_incident('image',result,canvas,cfg),settings=cfg)
        return result
    except HTTPException: raise
    except Exception as e: log.exception('Image detection failed'); raise HTTPException(500,str(e))
    finally: release()

def video_worker(ident,path,cfg,limit,stride):
    global job
    cap=None; writer=None; out=DATA/'outputs'/(ident+'.mp4'); thumb=DATA/'outputs'/(ident+'.jpg')
    frames=processed=head_frames=heads=helmets=0; t=time.perf_counter(); last_event=-math.inf; error=None; state='done'
    try:
        cap=cv2.VideoCapture(str(path))
        if not cap.isOpened(): raise RuntimeError('Cannot decode this video. Try an MP4 with H.264 encoding.')
        source_fps=cap.get(cv2.CAP_PROP_FPS); source_fps=source_fps if math.isfinite(source_fps) and 0<source_fps<=240 else 25
        total=cap.get(cv2.CAP_PROP_FRAME_COUNT)
        with state_lock: job.update(state='running',total=min(int(total),limit) if math.isfinite(total) and total>0 else None)
        while frames<limit and not stop_video.is_set():
            ok,frame=cap.read()
            if not ok: break
            frames+=1
            if (frames-1)%stride: continue
            canvas,result=detector.predict(frame,cfg); processed+=1; heads+=result['heads']; helmets+=result['helmets']; head_frames+=int(result['heads']>0)
            if writer is None:
                h,w=canvas.shape[:2]; writer=cv2.VideoWriter(str(out),cv2.VideoWriter_fourcc(*'mp4v'),source_fps/stride,(w,h))
                if not writer.isOpened(): raise RuntimeError('Could not create annotated MP4.')
            writer.write(canvas)
            if processed==1 or processed%5==0:
                temp=thumb.with_suffix('.tmp'); temp.write_bytes(jpg(canvas)); temp.replace(thumb)
            video_seconds=(frames-1)/source_fps
            if result['heads'] and video_seconds-last_event>=cfg['incident_interval']:
                if save_incident('video',result,canvas,cfg): last_event=video_seconds
            with state_lock: job.update(frames=frames,processed=processed,head_frames=head_frames,heads=heads,helmets=helmets,fps=round(processed/max(time.perf_counter()-t,.001),1),preview=f'/api/output/{ident}.jpg' if thumb.exists() else None)
        if not processed and not stop_video.is_set(): raise RuntimeError('No video frames could be processed.')
        if stop_video.is_set(): state='cancelled'
        elif frames>=limit: state='limit_reached'
    except Exception as e: log.exception('Video analysis failed'); error=str(e); state='error'
    finally:
        if cap is not None: cap.release()
        if writer is not None: writer.release()
        path.unlink(missing_ok=True)
        with state_lock:
            job.update(state=state,error=error,frames=frames,processed=processed,download=f'/api/output/{ident}.mp4?download=1' if processed and out.exists() and state!='error' else None)
        release()

@app.post('/api/video')
def video_start(file:UploadFile=File(...),max_frames:int=Form(600),stride:int=Form(1)):
    global job
    if not 1<=max_frames<=3000 or stride not in (1,2,3,5): raise HTTPException(422,'Invalid video frame limit or sampling interval.')
    ext=Path(file.filename or '').suffix.lower()
    if ext not in {'.mp4','.avi','.mov','.mkv','.webm'}: raise HTTPException(400,'Unsupported video extension.')
    ident=uid(); claim('video',ident); path=DATA/'uploads'/(ident+ext)
    try:
        with path.open('wb') as f:
            n=0
            while chunk:=file.file.read(1024*1024):
                n+=len(chunk)
                if n>MAX_UPLOAD: raise HTTPException(413,'Video exceeds 100 MiB.')
                f.write(chunk)
        if not n: raise HTTPException(400,'Empty video.')
        stop_video.clear()
        with state_lock: job={'id':ident,'state':'starting','frames':0,'processed':0,'total':None,'heads':0,'helmets':0,'head_frames':0,'fps':0,'error':None,'preview':None,'download':None,'stride':stride,'limit':max_frames}
        threading.Thread(target=video_worker,args=(ident,path,config(),max_frames,stride),daemon=True).start()
        return job.copy()
    except Exception:
        path.unlink(missing_ok=True); release(); raise

@app.get('/api/video/status')
def video_status():
    with state_lock: return job.copy() if job else {'state':'idle'}

@app.post('/api/video/stop')
def video_stop():
    with state_lock:
        if work['kind']=='video': stop_video.set()
    return {'ok':True}

def safe_file(directory,name,suffixes):
    p=Path(name)
    if p.name!=name or p.suffix.lower() not in suffixes or len(p.stem)!=32 or any(c not in '0123456789abcdef' for c in p.stem): raise HTTPException(404,'File not found.')
    path=directory/name
    if not path.is_file(): raise HTTPException(404,'File not found.')
    return path

@app.get('/api/output/{name}')
def output(name:str,download:bool=False):
    p=safe_file(DATA/'outputs',name,{'.jpg','.mp4'})
    return FileResponse(p,filename=p.name if download else None,media_type='image/jpeg' if p.suffix=='.jpg' else 'video/mp4')

@app.get('/api/evidence/{name}')
def evidence(name:str):
    if storage.database_mode()=='postgres':
        with db() as c:
            row=c.execute('SELECT jpeg FROM incident_evidence WHERE image_name=?',(name,)).fetchone()
        if row is None: raise HTTPException(404,'File not found.')
        return Response(bytes(row['jpeg']),media_type='image/jpeg')
    return FileResponse(safe_file(DATA/'evidence',name,{'.jpg'}),media_type='image/jpeg')

@app.get('/api/incidents')
def incidents(status:str='all',limit:int=200):
    if status not in ('all','pending','confirmed','dismissed'): raise HTTPException(422,'Invalid status.')
    limit=max(1,min(limit,1000))
    with db() as c:
        rows=c.execute('SELECT * FROM incidents '+('' if status=='all' else 'WHERE status=? ')+'ORDER BY created DESC,id DESC LIMIT ?', (limit,) if status=='all' else (status,limit)).fetchall()
    return [dict(r) for r in rows]

class Review(BaseModel):
    status:str
    note:str=Field(default='',max_length=1000)

@app.patch('/api/incidents/{ident}')
def review(ident:str,value:Review):
    if value.status not in ('pending','confirmed','dismissed'): raise HTTPException(422,'Invalid review status.')
    with db() as c:
        cur=c.execute('UPDATE incidents SET status=?,note=? WHERE id=?',(value.status,value.note,ident))
        if not cur.rowcount: raise HTTPException(404,'Incident not found.')
    return {'ok':True}

@app.delete('/api/incidents/{ident}')
def delete_incident(ident:str):
    with db() as c:
        r=c.execute('SELECT image FROM incidents WHERE id=?',(ident,)).fetchone()
        if not r: raise HTTPException(404,'Incident not found.')
        c.execute('DELETE FROM incidents WHERE id=?',(ident,))
    if storage.database_mode()=='sqlite': (DATA/'evidence'/r['image']).unlink(missing_ok=True)
    return {'ok':True}

@app.get('/api/summary')
def summary():
    with db() as c:
        counts={r['status']:r['n'] for r in c.execute('SELECT status,COUNT(*) n FROM incidents GROUP BY status')}
        days=[dict(r) for r in c.execute("SELECT substr(created,1,10) day, COUNT(*) count FROM incidents WHERE substr(created,1,10)>=? GROUP BY day ORDER BY day",((datetime.now(timezone.utc).date()-timedelta(days=6)).isoformat(),))]
        sources=[dict(r) for r in c.execute('SELECT source,COUNT(*) count FROM incidents GROUP BY source')]
    return {'total':sum(counts.values()),'pending':counts.get('pending',0),'confirmed':counts.get('confirmed',0),'dismissed':counts.get('dismissed',0),'days':days,'sources':sources}

@app.get('/api/report.csv')
def report():
    with db() as c: rows=c.execute('SELECT id,created,source,heads,helmets,confidence,status,note FROM incidents ORDER BY created DESC').fetchall()
    s=io.StringIO(); w=csv.writer(s); w.writerow(['event_id','timestamp_utc','source','head_detections','helmet_detections','confidence_threshold','review_status','note'])
    for r in rows:
        values=[r[k] for k in ('id','created','source','heads','helmets','confidence','status','note')]; values[-1]="'"+values[-1] if values[-1].lstrip().startswith(('=','+','-','@','\t','\r')) else values[-1]; w.writerow(values)
    return Response('\ufeff'+s.getvalue(),media_type='text/csv',headers={'Content-Disposition':'attachment; filename="helmetguard-incidents.csv"'})

@app.get('/api/model')
def model_metrics():
    return {'architecture':'YOLOv8n','epochs':47,'test_images':706,'validation':{'precision':94.61,'recall':93.06,'map50':96.39,'map75':77.09,'map50_95':65.07},'test':{'precision':94.44,'recall':94.81,'map50':96.85,'map75':78.42,'map50_95':65.68},'operational':{'head_precision':93.38,'head_recall':95.18,'helmet_precision':94.42,'helmet_recall':95.35,'fp':157,'fn':124},'confidence':.40,'iou':.45,'image_size':640,'gpu_median_ms':11.41,'sha256':EXPECTED_HASH}

@app.get('/health')
def health():
    return {'ok':True}

@app.get('/api/browser/config')
def browser_config():
    return {'production':PRODUCTION,'code_required':False,
            'save_incidents':not PRODUCTION or PUBLIC_INCIDENTS,
            'max_session_seconds':None}

class BrowserStart(BaseModel):
    consent:bool=False

@app.post('/api/browser/start')
def browser_start(value:BrowserStart):
    if not value.consent: raise HTTPException(400,'Consent to camera processing is required.')
    token=browser_sessions.create(public=PRODUCTION)
    if token is None: raise HTTPException(429,'Checkpoint capacity reached. Stop unused sessions and try again shortly.')
    return {'session':token,'expires_in':browser_sessions.TTL,
            'max_session_seconds':None}

def browser_token(request):
    token=request.headers.get('X-Checkpoint-Session','')
    if not auth.valid_token(token): raise HTTPException(401,'Start a new camera check.')
    return token

@app.post('/api/browser/stop')
def browser_stop(request:Request):
    browser_sessions.stop(browser_token(request))
    return {'ok':True}

def process_browser_frame(token, raw, round_id=None):
    s, status=browser_sessions.acquire(token)
    if s is None: raise HTTPException(status,'Camera session expired.' if status==401 else 'Please slow down and retry.')
    claimed=False
    try:
        from PIL import Image
        try:
            with Image.open(io.BytesIO(raw)) as im:
                if im.format!='JPEG' or im.width<64 or im.height<64 or max(im.size)>1280 or im.width*im.height>1_228_800:
                    raise ValueError('Invalid frame')
        except Exception: raise HTTPException(400,'Send a valid JPEG frame no larger than 1280 pixels.') from None
        frame=cv2.imdecode(np.frombuffer(raw,np.uint8),cv2.IMREAD_COLOR)
        if frame is None: raise HTTPException(400,'Invalid JPEG frame.')
        claim('browser'); claimed=True
        if round_id is not None:
            if round_id < s.round or round_id > s.round + 1:
                raise HTTPException(409,'Invalid check sequence. Restart the camera.')
            if round_id > s.round:
                s.check.reset()
                s.round = round_id
        cfg=config(); cfg.update(confidence=.40,image_size=640)
        canvas,result=detector.predict(frame,cfg)
        t=time.monotonic()
        changed=s.check.update(result,frame.shape,t)
        if (not s.public or PUBLIC_INCIDENTS) and changed and s.check.state=='denied' and t-s.last_incident>=cfg['incident_interval']:
            if save_incident('entry',result,canvas,cfg): s.last_incident=t
        s.seq+=1
        return {**s.check.snapshot(time.monotonic()),**result,'seq':s.seq,
                'width':int(frame.shape[1]),'height':int(frame.shape[0]),'round':s.round}
    except HTTPException: raise
    except storage.DatabaseError: raise
    except Exception:
        log.exception('Browser frame processing failed')
        raise HTTPException(503,'Detection unavailable. Retry or contact the administrator.') from None
    finally:
        if claimed: release()
        browser_sessions.finish(s)

@app.post('/api/browser/frame')
async def browser_frame(request:Request):
    token=browser_token(request)
    if request.headers.get('content-type','').split(';')[0]!='image/jpeg': raise HTTPException(415,'JPEG frames only.')
    raw=bytearray()
    async for chunk in request.stream():
        if len(raw)+len(chunk)>BROWSER_MAX_BYTES: raise HTTPException(413,'Camera frame exceeds 512 KiB.')
        raw.extend(chunk)
    if not raw: raise HTTPException(400,'Empty camera frame.')
    round_value=request.headers.get('X-Checkpoint-Round')
    if round_value is not None and (not round_value.isascii() or not round_value.isdecimal() or len(round_value)>9):
        raise HTTPException(400,'Invalid check sequence.')
    return await run_in_threadpool(process_browser_frame,token,bytes(raw),None if round_value is None else int(round_value))

@app.get('/browser')
def browser_page(): return FileResponse(ROOT/'static'/'browser-entry.html')

@app.get('/')
@app.get('/entry')
@app.get('/entry.html')
def entry_page(): return FileResponse(ROOT/'static'/('browser-entry.html' if PRODUCTION else 'entry.html'))

@app.get('/admin')
def admin_page(): return FileResponse(ROOT/'static'/'index.html')

app.mount('/',StaticFiles(directory=ROOT/'static',html=True),name='frontend')
