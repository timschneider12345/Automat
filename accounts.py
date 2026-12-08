"""Local accounts and expiring sessions for WeinXpress."""
import hashlib
import json
import extras
import hmac
import re
import secrets
import sqlite3
import time
import threading
from http.cookies import SimpleCookie
from pathlib import Path
from getpass import getpass

SESSIONS={}
FAILURES={}
LOCK=threading.RLock()
TTL=8*3600
COOKIE='wx_session'
ROLES=('admin','staff')
class AccountError(ValueError): pass

def username(value):
    if not isinstance(value,str) or not re.fullmatch(r'[a-zA-Z0-9_.-]{1,32}',value):
        raise AccountError('Benutzername: 1–32 Zeichen (Buchstaben, Zahlen, Punkt, Unterstrich, Bindestrich)')
    return value.lower()

def password_hash(password, legacy=False):
    if not isinstance(password,str) or len(password)>256 or (not legacy and len(password)<8) or not password:
        raise AccountError('Passwort muss 8–256 Zeichen enthalten')
    salt=secrets.token_hex(16)
    digest=hashlib.pbkdf2_hmac('sha256',password.encode(),bytes.fromhex(salt),600000).hex()
    return salt+':'+digest

def verify(password, encoded):
    if not isinstance(password,str) or len(password)>256: return False
    salt,digest=encoded.split(':')
    return hmac.compare_digest(hashlib.pbkdf2_hmac('sha256',password.encode(),bytes.fromhex(salt),600000).hex(),digest)

def initialize(path,legacy_path):
    with sqlite3.connect(path) as c:
        c.execute("CREATE TABLE IF NOT EXISTS accounts (name TEXT PRIMARY KEY, hash TEXT NOT NULL, role TEXT NOT NULL CHECK(role IN ('admin','staff')))")
        if not c.execute("SELECT 1 FROM accounts WHERE name='admin'").fetchone():
            if not legacy_path.exists():
                raise RuntimeError('Kein Admin-Passwort vorhanden. Einmalig python3 accounts.py aufrufen.')
            c.execute('INSERT INTO accounts(name,hash,role) VALUES (?,?,?)',('admin',password_hash(legacy_path.read_text().strip(),legacy=True),'admin'))
    # Only remove the legacy plaintext after the transaction is committed.
    if legacy_path.exists(): legacy_path.unlink()

def lookup(c,name):
    return c.execute('SELECT name,hash,role FROM accounts WHERE name=?',(name,)).fetchone()

def cookie_token(headers):
    try:
        cookie=SimpleCookie(); cookie.load(headers.get('Cookie',''))
        return cookie[COOKIE].value if COOKIE in cookie else ''
    except Exception: return ''

def current(c,headers):
    token=cookie_token(headers)
    with LOCK:
        entry=SESSIONS.get(token)
        if not entry: return None
        name,version,expiry=entry
        if expiry<=time.monotonic():
            SESSIONS.pop(token,None); return None
    row=lookup(c,name)
    if row is None or row['hash']!=version:
        with LOCK: SESSIONS.pop(token,None)
        return None
    return {'name':row['name'],'role':row['role'],'rights':sorted(extras.RIGHTS) if row['role']=='admin' else extras.rights(c,name)}

def login(c,d,ip,headers):
    name=username(d.get('name','')); pw=d.get('password','')
    now=time.monotonic()
    with LOCK:
        for k in list(FAILURES):
            if FAILURES[k][1]<=now: FAILURES.pop(k,None)
        count,until=FAILURES.get(ip,(0,now+60))
        if count>=5: raise AccountError('Zu viele Anmeldeversuche. Bitte nach einer Minute erneut versuchen.')
        if len(FAILURES)>=1024 and ip not in FAILURES: raise AccountError('Anmeldung vorübergehend gesperrt')
        # Count before password verification; do not allow parallel attempts to bypass the limit.
        FAILURES[ip]=(count+1,until)
    row=lookup(c,name)
    # Perform the same expensive check even for unknown usernames.
    dummy='00'*16+':'+'00'*32
    valid=verify(pw,row['hash'] if row else dummy)
    if not row or not valid: raise AccountError('Benutzername oder Passwort falsch')
    with LOCK:
        FAILURES.pop(ip,None)
        SESSIONS.pop(cookie_token(headers),None)
        for t in list(SESSIONS):
            if SESSIONS[t][2]<=now: SESSIONS.pop(t,None)
        if len(SESSIONS)>=512: raise AccountError('Zu viele aktive Sitzungen')
        token=secrets.token_urlsafe(32)
        SESSIONS[token]=(row['name'],row['hash'],now+TTL)
    return token

def logout(headers):
    with LOCK: SESSIONS.pop(cookie_token(headers),None)

def list_users(c):
    return [dict(r,rights=sorted(extras.RIGHTS) if r['role']=='admin' else extras.rights(c,r['name'])) for r in c.execute('SELECT name,role FROM accounts ORDER BY name')]

def save_user(c,d):
    name=username(d['name']); role=d.get('role')
    if role not in ROLES: raise AccountError('Ungültige Rolle')
    if name=='admin' and role!='admin': raise AccountError('Hauptadministrator kann nicht herabgestuft werden')
    row=lookup(c,name); pw=d.get('password','')
    if row:
        if pw: c.execute('UPDATE accounts SET role=?,hash=? WHERE name=?',(role,password_hash(pw),name))
        else: c.execute('UPDATE accounts SET role=? WHERE name=?',(role,name))
    else: c.execute('INSERT INTO accounts(name,hash,role) VALUES (?,?,?)',(name,password_hash(pw),role))
    rights=d.get('rights',extras.DEFAULT)
    if not isinstance(rights,list) or any(not isinstance(x,str) or x not in extras.RIGHTS for x in rights): raise AccountError('Ungültige Berechtigungen')
    c.execute('UPDATE accounts SET permissions=? WHERE name=?',(json.dumps(sorted(set(rights))),name))

def delete_user(c,name,actor):
    name=username(name)
    if name in ('admin',actor): raise AccountError('Hauptadministrator und eigenes Konto können nicht gelöscht werden')
    if not c.execute('DELETE FROM accounts WHERE name=?',(name,)).rowcount: raise AccountError('Benutzer nicht gefunden')

def change_password(c,actor,d):
    row=lookup(c,actor)
    if row is None or not verify(d.get('old',''),row['hash']): raise AccountError('Bisheriges Passwort ist falsch')
    c.execute('UPDATE accounts SET hash=? WHERE name=?',(password_hash(d.get('password','')),actor))

if __name__=='__main__':
    # Local recovery; stop the service before using this command.
    p=getpass('Neues Passwort für admin: ')
    if p!=getpass('Passwort wiederholen: '): raise SystemExit('Passwörter stimmen nicht überein')
    try: hashed=password_hash(p)
    except AccountError as e: raise SystemExit(str(e))
    base=Path(__file__).resolve().parent
    with sqlite3.connect(base/'weinxpress.sqlite3') as c:
        c.execute("CREATE TABLE IF NOT EXISTS accounts (name TEXT PRIMARY KEY, hash TEXT NOT NULL, role TEXT NOT NULL CHECK(role IN ('admin','staff')))")
        c.execute("INSERT INTO accounts VALUES ('admin',?,'admin') ON CONFLICT(name) DO UPDATE SET hash=excluded.hash,role='admin'",(hashed,))
    print('Admin-Passwort gespeichert.')
