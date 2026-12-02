import os, tempfile, unittest, time
from pathlib import Path
from unittest.mock import patch
import cv2, numpy as np
from fastapi.testclient import TestClient
import app as hg
import admin_auth as auth

class Smoke(unittest.TestCase):
    def test_workflow(self):
        with patch.dict('os.environ', {'HELMETGUARD_DB':'sqlite'}), tempfile.TemporaryDirectory() as tmp, patch.object(hg,'DATA',Path(tmp)):
            hg.settings=hg.Settings(); hg.work.update(kind=None,id=None)
            def fake(frame,cfg):
                return frame.copy(),{'heads':1,'helmets':0,'detections':[{'box':[1,1,10,10],'confidence':.9,'class':0,'label':'head'}],'inference_ms':10.0}
            with patch.object(hg.detector,'predict',side_effect=fake), TestClient(hg.app) as c:
                auth.create_first(hg.DATA,"tester","test-only-password-123")
                self.assertEqual(c.post("/api/auth/login",json={"username":"tester","password":"test-only-password-123"}).status_code,200)
                self.assertEqual(c.get('/').status_code,200)
                self.assertEqual(c.get('/app.js').status_code,200)
                self.assertTrue(c.get('/api/status').json()['model_present'])
                self.assertEqual(hg.sha(hg.locate_model()),hg.EXPECTED_HASH)
                self.assertEqual(c.get('/api/summary').json()['total'],0)
                self.assertEqual(c.get('/api/model').json()['test']['map50'],96.85)
                self.assertEqual(c.put('/api/settings',json={'image_size':123}).status_code,422)
                self.assertEqual(c.put('/api/settings',json={'image_size':416}).status_code,200)
                self.assertEqual(c.post('/api/image',files={'file':('bad.jpg',b'bad','image/jpeg')}).status_code,400)
                ok, jpg=cv2.imencode('.jpg',np.zeros((64,64,3),np.uint8)); self.assertTrue(ok)
                r=c.post('/api/image',files={'file':('test.jpg',jpg.tobytes(),'image/jpeg')}); self.assertEqual(r.status_code,200,r.text)
                result=r.json(); self.assertEqual(result['heads'],1); self.assertEqual(c.get(result['image_url']).status_code,200)
                event=c.get('/api/incidents').json()[0]; self.assertEqual(event['id'],result['incident_id'])
                self.assertEqual(c.get('/api/evidence/'+event['image']).status_code,200)
                self.assertEqual(c.patch('/api/incidents/'+event['id'],json={'status':'confirmed','note':'=1+1'}).status_code,200)
                self.assertIn("'=1+1",c.get('/api/report.csv').text)
                self.assertEqual(c.get('/api/summary').json()['confirmed'],1)
                self.assertEqual(c.delete('/api/incidents/'+event['id']).status_code,200)
                self.assertEqual(c.get('/api/summary').json()['total'],0)
                self.assertEqual(c.get('/api/evidence/'+event['image']).status_code,404)
                self.assertEqual(c.post('/api/camera/start',headers={'Origin':'https://example.com'}).status_code,403)
                src=Path(tmp)/'test.mp4'; writer=cv2.VideoWriter(str(src),cv2.VideoWriter_fourcc(*'mp4v'),10,(64,64)); self.assertTrue(writer.isOpened())
                for i in range(6):writer.write(np.zeros((64,64,3),np.uint8))
                writer.release()
                r=c.post('/api/video',files={'file':('test.mp4',src.read_bytes(),'video/mp4')},data={'max_frames':'4','stride':'2'}); self.assertEqual(r.status_code,200,r.text)
                for i in range(100):
                    job=c.get('/api/video/status').json()
                    if job['state'] not in ('starting','running'):break
                    time.sleep(.05)
                self.assertEqual(job['state'],'limit_reached',job); self.assertEqual(job['processed'],2)
                self.assertEqual(c.get(job['download']).status_code,200)
                self.assertEqual(c.get('/api/summary').json()['total'],1)
if __name__=='__main__':unittest.main()
