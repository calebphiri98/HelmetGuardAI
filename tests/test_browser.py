import tempfile, unittest, time
from pathlib import Path
from unittest.mock import patch
import cv2, numpy as np
from fastapi.testclient import TestClient
import app as hg
import admin_auth as auth
from browser_sessions import BrowserSessions, BrowserEntryCheck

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
        with tempfile.TemporaryDirectory() as tmp, patch.dict('os.environ',{'HELMETGUARD_DB':'sqlite'}), patch.object(hg,'DATA',Path(tmp)), patch.object(hg.browser_sessions,'MIN_INTERVAL',0), TestClient(hg.app) as c:
            self.assertEqual(c.get('/browser').status_code,200)
            self.assertEqual(c.get('/browser-entry.js').status_code,200)
            self.assertFalse(c.get('/api/browser/config').json()['code_required'])
            self.assertNotIn('Checkpoint access code',c.get('/browser').text)
            self.assertNotIn('type="checkbox"',c.get('/browser').text)
            self.assertIn('Start Camera',c.get('/browser').text)
            self.assertEqual(c.post('/api/browser/start',json={'consent':False}).status_code,400)
            def start():
                r=c.post('/api/browser/start',json={'consent':True}); self.assertEqual(r.status_code,200,r.text);return r.json()['session']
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
                r=c.post('/api/browser/frame',content=raw,headers=headers(a)); self.assertEqual(r.status_code,200,r.text);self.assertEqual(r.json()['decision'],'checking');self.assertNotIn('jpeg',r.json());self.assertEqual(r.json()['width'],80)
            time.sleep(.30)
            with patch.object(hg.detector,'predict',side_effect=fake):
                r=c.post('/api/browser/frame',content=raw,headers=headers(a));self.assertEqual(r.status_code,200,r.text);self.assertEqual(r.json()['decision'],'denied');self.assertEqual(r.json()['event'],1)
                r=c.post('/api/browser/frame',content=raw,headers=headers(b));self.assertEqual(r.status_code,200,r.text);self.assertEqual(r.json()['decision'],'checking');self.assertEqual(r.json()['event'],0)
            # A new round uses the same token but no previous confirmation evidence.
            with patch.object(hg.detector,'predict',side_effect=fake):
                h={**headers(a),'X-Checkpoint-Round':'1'}
                r=c.post('/api/browser/frame',content=raw,headers=h);self.assertEqual(r.status_code,200,r.text)
                self.assertEqual(r.json()['round'],1);self.assertEqual(r.json()['decision'],'checking');self.assertEqual(r.json()['event'],0)
                self.assertEqual(c.post('/api/browser/frame',content=raw,headers={**h,'X-Checkpoint-Round':'0'}).status_code,409)
                self.assertEqual(c.post('/api/browser/frame',content=raw,headers={**h,'X-Checkpoint-Round':'3'}).status_code,409)
                self.assertEqual(c.post('/api/browser/frame',content=raw,headers={**h,'X-Checkpoint-Round':'oops'}).status_code,400)
                time.sleep(.30)
                r=c.post('/api/browser/frame',content=raw,headers=h);self.assertEqual(r.json()['decision'],'denied');self.assertEqual(r.json()['event'],1)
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

    def test_public_session_lifetime(self):
        registry=BrowserSessions()
        with patch('browser_sessions.time.monotonic',return_value=100):
            token=registry.create(public=True)
        for t in range(150, 701, 50):
            with patch('browser_sessions.time.monotonic',return_value=t):
                s,code=registry.acquire(token);self.assertEqual(code,200);registry.finish(s)
        with patch('browser_sessions.time.monotonic',return_value=791):
            self.assertEqual(registry.acquire(token)[1],401)
            self.assertIsNotNone(registry.create(public=True))

    def test_slow_browser_confirmation(self):
        check=BrowserEntryCheck(); shape=(80,80,3)
        def detection(cls):
            return {'detections':[{'class':cls,'box':[25,20,55,55]}]}
        check.update(detection(0),shape,0);check.update({'detections':[]},shape,4)
        self.assertTrue(check.update(detection(0),shape,8));self.assertEqual(check.state,'denied')
        check.update(detection(1),shape,12);check.update(detection(1),shape,16)
        self.assertTrue(check.update(detection(1),shape,20));self.assertEqual(check.state,'allowed')
        check.update({'detections':[]},shape,24);self.assertNotEqual(check.state,'allowed')
        check.reset();check.update(detection(1),shape,0);check.update(detection(1),shape,4)
        check.update(detection(1),shape,17);self.assertNotEqual(check.state,'allowed')

    def test_public_production_no_code_or_incident(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict('os.environ',{'HELMETGUARD_DB':'sqlite','HELMETGUARD_CHECKPOINT_CODE':'old-value-ignored'}), patch.object(hg,'DATA',Path(tmp)), patch.object(hg.browser_sessions,'MIN_INTERVAL',0), TestClient(hg.app) as c:
            with patch.object(hg,'PRODUCTION',True),patch.object(hg,'PUBLIC_INCIDENTS',False),patch.object(hg,'ALLOWED_ORIGINS',{'https://example.test'}):
                headers={'Origin':'https://example.test'}
                config=c.get('/api/browser/config').json();self.assertFalse(config['code_required']);self.assertFalse(config['save_incidents']);self.assertIsNone(config['max_session_seconds'])
                self.assertEqual(c.post('/api/browser/start',json={'consent':True}).status_code,403)
                self.assertEqual(c.post('/api/browser/start',json={'consent':False},headers=headers).status_code,400)
                r=c.post('/api/browser/start',json={'consent':True},headers=headers);self.assertEqual(r.status_code,200,r.text);self.assertIsNone(r.json()['max_session_seconds'])
                headers.update({'Content-Type':'image/jpeg','X-Checkpoint-Session':r.json()['session']})
                raw=cv2.imencode('.jpg',np.zeros((80,80,3),np.uint8))[1].tobytes()
                def fake(frame,cfg):
                    return frame,{'heads':1,'helmets':0,'detections':[{'box':[25,20,55,55],'class':0,'label':'head','confidence':.9}],'inference_ms':1}
                with patch.object(hg.detector,'predict',side_effect=fake):
                    self.assertEqual(c.post('/api/browser/frame',content=raw,headers=headers).json()['decision'],'checking');time.sleep(.30)
                    self.assertEqual(c.post('/api/browser/frame',content=raw,headers=headers).json()['decision'],'denied')
                with hg.db() as db:self.assertEqual(db.execute('SELECT COUNT(*) AS n FROM incidents').fetchone()['n'],0)
                self.assertEqual(c.get('/api/incidents').status_code,401)
                self.assertEqual(c.get('/admin',follow_redirects=False).status_code,303)
