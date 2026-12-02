"""Local administrator accounts. No default password or public registration."""
import argparse
import getpass
import hashlib
import hmac
import os
import re
import secrets
import sqlite3
import time
from pathlib import Path
from contextlib import contextmanager

COOKIE = 'hg_admin_session'
SESSION_SECONDS = 8 * 60 * 60
ROUNDS = 600_000
MAX_FAILURES = 5
LOCK_SECONDS = 300
ROOT = Path(__file__).resolve().parent

@contextmanager
def connect(data):
    Path(data).mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(Path(data)/'helmetguard.sqlite3', timeout=15)
    c.row_factory = sqlite3.Row
    c.execute('PRAGMA foreign_keys=ON')
    try:
        with c: yield c
    finally: c.close()

def init(c):
    c.execute('''CREATE TABLE IF NOT EXISTS admin_users (
      id INTEGER PRIMARY KEY, username TEXT NOT NULL UNIQUE COLLATE NOCASE,
      password_hash TEXT NOT NULL, salt TEXT NOT NULL, rounds INTEGER NOT NULL,
      role TEXT NOT NULL DEFAULT 'admin' CHECK(role='admin'), created_at INTEGER NOT NULL)''')
    c.execute('''CREATE TABLE IF NOT EXISTS admin_sessions (
      token_hash TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES admin_users(id) ON DELETE CASCADE,
      expires_at INTEGER NOT NULL)''')
    c.execute('''CREATE TABLE IF NOT EXISTS admin_login_limit (
      id INTEGER PRIMARY KEY CHECK(id=1), failures INTEGER NOT NULL, until_at INTEGER NOT NULL)''')
    c.execute('INSERT OR IGNORE INTO admin_login_limit VALUES(1,0,0)')

def derive(password, salt, rounds=ROUNDS):
    return hashlib.pbkdf2_hmac('sha256',password.encode('utf-8'),bytes.fromhex(salt),rounds).hex()

def validate(username,password):
    if not re.fullmatch(r'[A-Za-z0-9_.-]{3,32}',username):
        raise ValueError('Username must be 3–32 letters, digits, dots, underscores or hyphens.')
    if not 15<=len(password)<=128: raise ValueError('Password must contain 15–128 characters.')

def create_first(data, username, password):
    validate(username,password)
    salt=secrets.token_hex(16); digest=derive(password,salt)
    with connect(data) as c:
        init(c); c.commit(); c.execute('BEGIN IMMEDIATE')
        if c.execute('SELECT 1 FROM admin_users LIMIT 1').fetchone(): raise ValueError('An administrator already exists.')
        c.execute('INSERT INTO admin_users(username,password_hash,salt,rounds,created_at) VALUES(?,?,?,?,?)',(username,digest,salt,ROUNDS,int(time.time())))

def token_digest(token): return hashlib.sha256(token.encode('ascii')).hexdigest()

def valid_token(token): return isinstance(token,str) and re.fullmatch(r'[A-Za-z0-9_-]{43}',token) is not None

def authenticate(data,username,password):
    # Serialize login attempts to keep the lockout effective across concurrent requests.
    with connect(data) as c:
        c.execute('BEGIN IMMEDIATE'); now=int(time.time())
        limit=c.execute('SELECT failures,until_at FROM admin_login_limit WHERE id=1').fetchone()
        failures=limit['failures'] if limit['until_at']>now else 0
        if failures>=MAX_FAILURES: return None,'locked'
        row=c.execute('SELECT * FROM admin_users WHERE username=? AND role=?',(username,'admin')).fetchone()
        digest=derive(password,row['salt'] if row else '00'*16,row['rounds'] if row else ROUNDS)
        valid=hmac.compare_digest(digest,row['password_hash'] if row else '00'*32)
        if row is None or not valid:
            failures+=1
            c.execute('UPDATE admin_login_limit SET failures=?,until_at=? WHERE id=1',(failures,now+LOCK_SECONDS))
            return None,'locked' if failures>=MAX_FAILURES else 'invalid'
        c.execute('UPDATE admin_login_limit SET failures=0,until_at=0 WHERE id=1')
        c.execute('DELETE FROM admin_sessions WHERE expires_at<=?',(now,))
        token=secrets.token_urlsafe(32)
        c.execute('INSERT INTO admin_sessions VALUES(?,?,?)',(token_digest(token),row['id'],now+SESSION_SECONDS))
        return token,'ok'

def current_user(data,token):
    if not valid_token(token): return None
    with connect(data) as c:
        row=c.execute('''SELECT u.id,u.username,u.role FROM admin_sessions s JOIN admin_users u ON u.id=s.user_id WHERE s.token_hash=? AND s.expires_at>? AND u.role='admin' ''',(token_digest(token),int(time.time()))).fetchone()
        return dict(row) if row else None

def revoke(data,token):
    if valid_token(token):
        with connect(data) as c: c.execute('DELETE FROM admin_sessions WHERE token_hash=?',(token_digest(token),))

def reset(data,username,password):
    validate(username,password); salt=secrets.token_hex(16); digest=derive(password,salt)
    with connect(data) as c:
        c.execute('BEGIN IMMEDIATE')
        row=c.execute('SELECT id FROM admin_users WHERE username=?',(username,)).fetchone()
        if row is None: raise ValueError('Administrator not found.')
        c.execute('UPDATE admin_users SET password_hash=?,salt=?,rounds=? WHERE id=?',(digest,salt,ROUNDS,row['id']))
        c.execute('DELETE FROM admin_sessions WHERE user_id=?',(row['id'],))
        c.execute('UPDATE admin_login_limit SET failures=0,until_at=0 WHERE id=1')

def main():
    parser=argparse.ArgumentParser(description='Manage the local HelmetGuard administrator account.')
    parser.add_argument('action',choices=['setup','reset']); args=parser.parse_args()
    data=Path(os.getenv('HELMETGUARD_DATA',str(ROOT/'data'))).resolve()
    with connect(data) as c:
        init(c); existing=c.execute('SELECT username FROM admin_users ORDER BY id').fetchall()
    if args.action=='setup' and existing:
        print('Administrator account already configured.'); return
    if args.action=='reset' and not existing: raise SystemExit('No administrator exists. Run setup first.')
    print('\nHelmetGuard AI | Local administrator '+('setup' if args.action=='setup' else 'password reset'))
    if args.action=='reset': print('Existing administrator: '+', '.join(r['username'] for r in existing))
    print('Choose a private password of at least 15 characters. Input will be hidden.')
    try:
        username=input('Administrator username: ').strip()
        password=getpass.getpass('Password: '); confirmation=getpass.getpass('Confirm password: ')
        if password!=confirmation: raise ValueError('Passwords do not match. Run the command again.')
        (create_first if args.action=='setup' else reset)(data,username,password)
    except (ValueError,EOFError,KeyboardInterrupt) as e: raise SystemExit(str(e) or 'Cancelled. No password was changed.')
    print('Administrator account saved.' if args.action=='setup' else 'Password reset. All sessions for this administrator were revoked.')

if __name__=='__main__': main()
