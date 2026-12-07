import tempfile, unittest, time
from pathlib import Path
from unittest.mock import patch
import numpy as np
from fastapi.testclient import TestClient
from entry_check import EntryCheck
import app as hg
import admin_auth as auth

SHAPE=(480,640,3)
def result(*classes,box=(250,100,390,240)):
    return {'heads':classes.count(0),'helmets':classes.count(1),'detections':[{'class':c,'box':list(box),'confidence':.9,'label':'head' if c==0 else 'helmet'} for c in classes],'inference_ms':12.0}

class EntryRules(unittest.TestCase):
    def test_confirmation_and_rearming(self):
        e=EntryCheck(); self.assertFalse(e.update(result(1),SHAPE,0)); self.assertEqual(e.state,'checking')
        self.assertFalse(e.update(result(1),SHAPE,.5)); self.assertTrue(e.update(result(1),SHAPE,1)); self.assertEqual(e.state,'allowed'); self.assertEqual(e.event,1)
        self.assertFalse(e.update(result(1),SHAPE,1.5)); self.assertEqual(e.event,1)
        self.assertFalse(e.update(result(0),SHAPE,2)); self.assertEqual(e.state,'checking')
        self.assertTrue(e.update(result(0),SHAPE,2.5)); self.assertEqual(e.state,'denied'); self.assertEqual(e.event,2)
        for t in (3,4,5,6):
            self.assertFalse(e.update(result(),SHAPE,t)); self.assertEqual(e.state,'denied')
        e.update(result(),SHAPE,7); self.assertEqual(e.state,'waiting')
        e.update(result(0),SHAPE,7.2); self.assertTrue(e.update(result(0),SHAPE,7.6)); self.assertEqual(e.event,3)
    def test_intermittent_head_and_stable_helmet(self):
        e=EntryCheck()
        e.update(result(0),SHAPE,0); e.update(result(),SHAPE,.4)
        self.assertEqual(e.state,'checking')
        self.assertTrue(e.update(result(0),SHAPE,.8)); self.assertEqual(e.state,'denied')
        self.assertEqual(e.snapshot(.9)['event_kind'],'denied')
        for t,classes in [(1.2,()),(1.6,(0,1)),(2,(0,)),(2.4,())]:
            self.assertFalse(e.update(result(*classes),SHAPE,t)); self.assertEqual(e.state,'denied')
        self.assertEqual(e.event,1)
        e.update(result(1),SHAPE,2.8); e.update(result(),SHAPE,3.2)
        e.update(result(1),SHAPE,3.6); e.update(result(1),SHAPE,4.1)
        self.assertNotEqual(e.state,'allowed')
        self.assertTrue(e.update(result(1),SHAPE,4.6)); self.assertEqual(e.state,'allowed')
        e.update(result(),SHAPE,5); self.assertNotEqual(e.state,'allowed')
    def test_isolated_or_expired_heads_not_confirmed(self):
        e=EntryCheck(); e.update(result(0),SHAPE,0)
        for t in (1,2,3,3.5): e.update(result(),SHAPE,t)
        self.assertFalse(e.update(result(0),SHAPE,4)); self.assertEqual(e.event,0)
        self.assertFalse(e.snapshot(8)['fresh'])
    def test_uncertain_and_stale(self):
        e=EntryCheck()
        for t in (0,.5,1): e.update(result(1),SHAPE,t)
        self.assertEqual(e.snapshot(1)['decision'],'allowed'); self.assertEqual(e.snapshot(4.1)['decision'],'waiting')
        for classes in [(0,1),(1,1),(0,0)]:
            for t in (5,5.5,6): self.assertFalse(e.update(result(*classes),SHAPE,t))
            self.assertEqual(e.state,'uncertain')
        e.update(result(1,box=(0,0,20,20)),SHAPE,7); self.assertEqual(e.state,'uncertain')
    def test_gap_resets_confirmation(self):
        e=EntryCheck(); e.update(result(1),SHAPE,0); e.update(result(1),SHAPE,.5); e.update(result(1),SHAPE,4); self.assertEqual(e.state,'checking')
        e.update(result(1),SHAPE,4.5); self.assertTrue(e.update(result(1),SHAPE,5))

class FakeCapture:
    def __init__(self,*args): pass
    def isOpened(self): return True
    def set(self,*args): return True
    def read(self): time.sleep(.18); return True,np.zeros(SHAPE,np.uint8)
    def getBackendName(self): return 'TEST'
    def release(self): pass

class EntryAPI(unittest.TestCase):
    def test_entrance_api(self):
        with patch.dict('os.environ', {'HELMETGUARD_DB':'sqlite'}), tempfile.TemporaryDirectory() as tmp, patch.object(hg,'DATA',Path(tmp)):
            hg.settings=hg.Settings(confidence=.8,image_size=416); hg.work.update(kind=None,id=None)
            hg.camera.update(state='idle',mode=None,error=None); hg.entry_check.reset()
            observed=[]
            def predict(frame,cfg):
                observed.append((cfg['confidence'],cfg['image_size'])); return frame.copy(),result(0)
            with patch.object(hg.detector,'load'),patch.object(hg.detector,'predict',side_effect=predict),patch.object(hg.cv2,'VideoCapture',FakeCapture),TestClient(hg.app) as c:
                self.assertIn('Helmet detection in real time',c.get('/').text)
                self.assertEqual(c.get('/admin',follow_redirects=False).status_code,303)
                auth.create_first(hg.DATA,'tester','test-only-password-123')
                self.assertEqual(c.post('/api/auth/login',json={'username':'tester','password':'test-only-password-123'}).status_code,200)
                self.assertIn('Incident history',c.get('/admin').text)
                for k in ('allowed','denied'): self.assertTrue(c.get('/audio/'+k+'.wav').content.startswith(b'RIFF'))
                self.assertEqual(c.get('/api/entry/status').json()['decision'],'waiting')
                r=c.post('/api/entry/start'); self.assertEqual(r.status_code,200,r.text); session=r.json()['session']
                self.assertEqual(c.post('/api/camera/start').status_code,409)
                try:
                    for _ in range(50):
                        s=c.get('/api/entry/status').json()
                        if s['decision']=='denied': break
                        time.sleep(.1)
                    self.assertEqual(s['decision'],'denied',s); self.assertTrue(s['fresh']); self.assertEqual(s['event'],1)
                    self.assertEqual(c.get('/api/entry/frame',params={'session':session}).status_code,200)
                    self.assertEqual(c.get('/api/entry/frame',params={'session':'wrong'}).status_code,404)
                    time.sleep(.5)
                    rows=c.get('/api/incidents').json(); self.assertEqual(len(rows),1); self.assertEqual(rows[0]['source'],'entry')
                    self.assertTrue(all(x==(.4,640) for x in observed))
                finally:
                    c.post('/api/entry/stop')
                    for _ in range(50):
                        if hg.work['kind'] is None: break
                        time.sleep(.1)
                self.assertEqual(c.get('/api/entry/status').json()['decision'],'waiting')
                self.assertEqual(c.get('/api/entry/frame',params={'session':session}).status_code,404)

if __name__=='__main__': unittest.main()
