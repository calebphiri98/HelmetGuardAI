import tempfile, unittest
from pathlib import Path
from unittest.mock import patch
from fastapi.testclient import TestClient
import app as hg

class EntranceRoutes(unittest.TestCase):
    def test_browser_is_default_in_both_modes(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict('os.environ', {'HELMETGUARD_DB':'sqlite'}), patch.object(hg,'DATA',Path(tmp)), TestClient(hg.app) as c:
            for production in (False, True):
                with patch.object(hg,'PRODUCTION',production):
                    expected=c.get('/browser').text
                    for path in ('/','/entry','/entry.html','/browser'):
                        r=c.get(path)
                        self.assertEqual(r.status_code,200,path)
                        self.assertEqual(r.text,expected,path)
                        self.assertIn('browser-entry.js',r.text)
                        self.assertIn('Start Camera',r.text)
                        self.assertIn('consent-text',r.text)
                        for removed in ('SAFETY CHECKPOINT','Safety starts here.','Use browser camera instead'):
                            self.assertNotIn(removed,r.text)
                    self.assertEqual(c.get('/api/entry/status').status_code,403 if production else 401)
                    self.assertEqual(c.get('/admin',follow_redirects=False).status_code,303)
                    self.assertEqual(c.get('/login').status_code,200)
                    for asset in ('/login.css','/login.js','/browser-entry.js','/entry.css'):
                        self.assertEqual(c.get(asset).status_code,200,asset)

    def test_login_hooks_and_minimal_content(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict('os.environ', {'HELMETGUARD_DB':'sqlite'}), patch.object(hg,'DATA',Path(tmp)), TestClient(hg.app) as c:
            text=c.get('/login').text
            for key in ('login-form','username','password','show-password','submit','error'):
                self.assertIn('id="'+key+'"',text)
            for removed in ('SAFETY OPERATIONS / MANAGEMENT','Secure your','LOCAL WORKSPACE','Sign Up','Private by default'):
                self.assertNotIn(removed,text)
            self.assertIn('href="/entry"',text)
