import tempfile, unittest, time
from pathlib import Path
from unittest.mock import patch
import cv2, numpy as np
from fastapi.testclient import TestClient
import app as hg
import admin_auth as auth
from browser_sessions import BrowserSessions

class BrowserTests(unittest.TestCase):
    def test_isolation_and_bounds(self):
        registry=BrowserSessions()
        with patch('browser_sessions.time.monotonic',return_value=100):
            a,b=registry.create(),registry.create()
            s,code=registry.acquire(a); self.assertEqual(code,200)
            self.assertEqual(registry.acquire(a)[1],429)
            other,code=registry.acquire(b); self.assertEqual(code,200)
            self.assertIsNot(s.check,other.check)
            registry.finish(s); registry.finish(other)
            self.assertEqual(registry.acquire(a)[1],429)
            registry.create();registry.create();self.assertIsNone(registry.create())
        with patch('browser_sessions.time.monotonic',return_value=200):
            self.assertEqual(registry.acquire(a)[1],401)
            self.assertIsNotNone(registry.create())

    def test_browser_workflow(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict('os.environ',{'HELMETGUARD_DB':'sqlite'}), patch.object(hg,'DATA',Path(tmp)), patch.object(hg,'ACCESS_CODE','demo-only-code-123456'), patch.object(hg.browser_sessions,'MIN_INTERVAL',0), TestClient(hg.app) as c:
            self.assertEqual(c.get('/browser').status_code,200)
            self.assertEqual(c.get('/browser-entry.js').status_code,200)
            self.assertTrue(c.get('/api/browser/config').json()['code_required'])
            self.assertEqual(c.post('/api/browser/start',json={'consent':False}).status_code,400)
            self.assertEqual(c.post('/api/browser/start',json={'consent':True,'code':'bad'}).status_code,403)
            def start():
                r=c.post('/api/browser/start',json={'consent':True,'code':'demo-only-code-123456'}); self.assertEqual(r.status_code,200,r.text);return r.json()['session']
            a,b=start(),start()
            def headers(token):return {'Content-Type':'image/jpeg','X-Checkpoint-Session':token}
            raw=cv2.imencode('.jpg',np.zeros((80,80,3),np.uint8))[1].tobytes()
            self.assertEqual(c.post('/api/browser/frame',content=raw,headers=headers('bad')).status_code,401)
            self.assertEqual(c.post('/api/browser/frame',content=b'x'*(hg.BROWSER_MAX_BYTES+1),headers=headers(a)).status_code,413)
            self.assertEqual(c.post('/api/browser/frame',content=b'invalid',headers=headers(a)).status_code,400)
            def fake(frame,cfg):
                self.assertEqual(cfg['confidence'],.4); self.assertEqual(cfg['image_size'],640)
                return frame,{'heads':1,'helmets':0,'detections':[{'box':[25,20,55,55],'class':0,'label':'head','confidence':.9}],'inference_ms':1}
            with patch.object(hg.detector,'predict',side_effect=fake):
                r=c.post('/api/browser/frame',content=raw,headers=headers(a)); self.assertEqual(r.status_code,200,r.text);self.assertEqual(r.json()['decision'],'checking')
            time.sleep(.30)
            with patch.object(hg.detector,'predict',side_effect=fake):
                r=c.post('/api/browser/frame',content=raw,headers=headers(a));self.assertEqual(r.status_code,200,r.text);self.assertEqual(r.json()['decision'],'denied');self.assertEqual(r.json()['event'],1)
                r=c.post('/api/browser/frame',content=raw,headers=headers(b));self.assertEqual(r.status_code,200,r.text);self.assertEqual(r.json()['decision'],'checking');self.assertEqual(r.json()['event'],0)
            with hg.db() as db:self.assertEqual(db.execute('SELECT COUNT(*) AS n FROM incidents').fetchone()['n'],1)
            self.assertEqual(c.get('/api/incidents').status_code,401)
            self.assertEqual(c.post('/api/browser/stop',headers=headers(a)).status_code,200)
            self.assertEqual(c.post('/api/browser/frame',content=raw,headers=headers(a)).status_code,401)

    def test_production_boundary(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict('os.environ',{'HELMETGUARD_DB':'sqlite'}),patch.object(hg,'DATA',Path(tmp)),TestClient(hg.app) as c:
            auth.create_first(hg.DATA,'testadmin','long-test-password-2026')
            with patch.object(hg,'PRODUCTION',True),patch.object(hg,'ALLOWED_ORIGINS',{'https://example.test'}):
                origin={'Origin':'https://example.test'}
                self.assertIn('browser-entry.js',c.get('/').text)
                self.assertEqual(c.post('/api/entry/start',headers=origin).status_code,403)
                self.assertEqual(c.get('/api/entry/status').status_code,403)
                creds={'username':'testadmin','password':'long-test-password-2026'}
                self.assertEqual(c.post('/api/auth/login',json=creds).status_code,403)
                self.assertEqual(c.post('/api/auth/login',json=creds,headers={'Origin':'https://evil.test'}).status_code,403)
                r=c.post('/api/auth/login',json=creds,headers=origin);self.assertEqual(r.status_code,200);self.assertIn('Secure',r.headers['set-cookie']);self.assertIn('Strict-Transport-Security',r.headers)
                self.assertEqual(c.get('/api/incidents').status_code,401) # HTTP test client won't send Secure cookie
