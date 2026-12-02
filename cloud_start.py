"""Production entry point: explicit configuration, verified private model provisioning."""
import hashlib
import os
import sys
import tempfile
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import urlopen

HASH = 'eb0bafac892bbe26385e57e8e006a82d95be7cb138b32230a6621863f3f73033'


def provision():
    p = Path(os.getenv('HELMETGUARD_MODEL',str(Path(__file__).resolve().parent/'models'/'helmet_detector.pt')))
    if p.is_file():
        with p.open('rb') as f:
            if hashlib.file_digest(f,'sha256').hexdigest()==HASH:
                os.environ['HELMETGUARD_MODEL']=str(p.resolve()); return
        raise RuntimeError('Existing model fingerprint mismatch.')
    url=os.getenv('HELMETGUARD_MODEL_URL','')
    if urlsplit(url).scheme!='https':
        raise RuntimeError('Supply the verified model file or a private HTTPS model URL.')
    p.parent.mkdir(parents=True,exist_ok=True)
    temp=None
    try:
        with tempfile.NamedTemporaryFile(dir=p.parent,delete=False) as out:
            temp=Path(out.name); digest=hashlib.sha256(); size=0
            with urlopen(url,timeout=30) as r:
                if urlsplit(r.geturl()).scheme!='https': raise ValueError('HTTPS required')
                while chunk:=r.read(1024*1024):
                    size+=len(chunk)
                    if size>20*1024*1024: raise ValueError('Too large')
                    digest.update(chunk);out.write(chunk)
        if digest.hexdigest()!=HASH: raise ValueError('Fingerprint mismatch')
        temp.replace(p); os.environ['HELMETGUARD_MODEL']=str(p.resolve())
    except Exception:
        raise RuntimeError('Private model provisioning failed; check access and original model hash.') from None
    finally:
        if temp: temp.unlink(missing_ok=True)


def main():
    if os.getenv('APP_ENV')!='production': raise RuntimeError('Set APP_ENV=production for cloud startup.')
    provision()
    import uvicorn
    uvicorn.run('app:app',host='0.0.0.0',port=int(os.getenv('PORT','10000')),workers=1,proxy_headers=False,limit_concurrency=24,timeout_keep_alive=5)

if __name__=='__main__':
    try: main()
    except RuntimeError as e: sys.exit(str(e))
