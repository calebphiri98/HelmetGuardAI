import tempfile, unittest, time, sqlite3
from pathlib import Path
from unittest.mock import patch
from fastapi.testclient import TestClient
import app as hg
import admin_auth as auth

class Access(unittest.TestCase):
    def test_admin_boundary(self):
        with patch.dict('os.environ', {'HELMETGUARD_DB':'sqlite'}), tempfile.TemporaryDirectory() as tmp, patch.object(hg,'DATA',Path(tmp)):
            with TestClient(hg.app) as c:
                # Simulate an existing installation: incident records survive migration/setup.
                with hg.db() as db:
                    db.execute("INSERT INTO incidents(id,created,source,heads,helmets,confidence,image) VALUES('existing','2026-01-01','entry',1,0,.4,'existing.jpg')")
                self.assertEqual(c.get('/').status_code,200)
                self.assertEqual(c.get('/entry').status_code,200)
                self.assertEqual(c.get('/api/entry/status').status_code,401)
                self.assertEqual(c.get('/api/entry/frame').status_code,401)
                self.assertEqual(c.post('/api/entry/start').status_code,401)
                self.assertEqual(c.post('/api/entry/stop').status_code,401)
                self.assertEqual(c.get('/audio/allowed.wav').status_code,200)
                for p in ['/admin','/admin/','/index.html']:
                    r=c.get(p,follow_redirects=False); self.assertEqual(r.status_code,303,p); self.assertEqual(r.headers['location'],'/login')
                for p in ['/api/status','/api/settings','/api/incidents','/api/model','/api/summary','/api/report.csv','/api/evidence/a.jpg','/api/output/a.jpg','/api/camera/status','/api/camera/frame','/api/video/status','/api/auth/me','/app.js','/openapi.json','/%69ndex.html']:
                    self.assertIn(c.get(p,follow_redirects=False).status_code,(401,303),p)
                for method,path in [('POST','/api/camera/start'),('POST','/api/camera/stop'),('POST','/api/image'),('POST','/api/video'),('POST','/api/video/stop'),('PUT','/api/settings'),('PATCH','/api/incidents/existing'),('DELETE','/api/incidents/existing')]:
                    self.assertEqual(c.request(method,path).status_code,401,path)
                auth.create_first(hg.DATA,'owner','long-test-password-2026')
                with self.assertRaises(ValueError): auth.create_first(hg.DATA,'other','long-test-password-2026')
                self.assertEqual(c.post('/api/auth/login',json={'username':'owner','password':'wrong'}).status_code,401)
                creds={'username':'owner','password':'long-test-password-2026'}
                self.assertEqual(c.post('/api/auth/login',json=creds,headers={'Origin':'https://evil.example'}).status_code,403)
                r=c.post('/api/auth/login',json=creds); self.assertEqual(r.status_code,200); self.assertIn('HttpOnly',r.headers['set-cookie']); self.assertIn('SameSite=strict',r.headers['set-cookie'])
                token=c.cookies[auth.COOKIE]
                self.assertEqual(c.get('/admin').status_code,200)
                self.assertEqual(c.get('/api/auth/me').json()['username'],'owner')
                self.assertEqual(c.get('/api/incidents').json()[0]['id'],'existing')
                with hg.db() as db:
                    self.assertNotEqual(db.execute('SELECT password_hash FROM admin_users').fetchone()[0],creds['password'])
                    self.assertNotEqual(db.execute('SELECT token_hash FROM admin_sessions').fetchone()[0],token)
                self.assertEqual(c.delete('/api/incidents/existing',headers={'Sec-Fetch-Site':'cross-site'}).status_code,403)
                self.assertEqual(c.post('/api/auth/logout').status_code,200)
                self.assertIsNone(auth.current_user(hg.DATA,token))
                self.assertEqual(c.get('/api/incidents').status_code,401)
                self.assertEqual(c.get('/').status_code,200)
                self.assertEqual(c.post('/api/auth/login',json=creds).status_code,200)
                token=c.cookies[auth.COOKIE]
                auth.reset(hg.DATA,'owner','new-long-password-2026')
                self.assertIsNone(auth.current_user(hg.DATA,token))
                self.assertEqual(c.get('/api/incidents').status_code,401)
                for i in range(5):
                    r=c.post('/api/auth/login',json=creds); self.assertEqual(r.status_code,429 if i==4 else 401)
                new={'username':'owner','password':'new-long-password-2026'}
                self.assertEqual(c.post('/api/auth/login',json=new).status_code,429)
                with hg.db() as db: db.execute('UPDATE admin_login_limit SET until_at=0')
                self.assertEqual(c.post('/api/auth/login',json=new).status_code,200)
                with hg.db() as db: db.execute('UPDATE admin_sessions SET expires_at=0')
                self.assertEqual(c.get('/api/incidents').status_code,401)
