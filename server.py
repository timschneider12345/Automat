#!/usr/bin/env python3
import argparse, json, os, secrets, signal, sqlite3, threading, time
import accounts
import advertising
import extras
import v252
import sumup_api as sumup
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
BASE=Path(__file__).resolve().parent
DB=BASE/'weinxpress.sqlite3'
LOCK=threading.RLock(); STOP=threading.Event(); orders={}; jobs={}; outputs={}; inputs={}
PINS=[17,27,22,23,24,25,12,13,16,19,20,21]
SENSORS=[4,5,6,7,8,9,10,11,14,15,18,26]
MODE='simulate'; hardware_error=''; active_settings={}
light_device=None; light_on=False; light_error=''; light_activity=None
class Problem(Exception): pass
@contextmanager
def db():
    c=sqlite3.connect(DB); c.row_factory=sqlite3.Row
    try:
        with c: yield c
    finally: c.close()
def init():
    with db() as c:
        c.executescript('''CREATE TABLE IF NOT EXISTS products(id INTEGER PRIMARY KEY,name TEXT NOT NULL,category TEXT NOT NULL,cents INTEGER NOT NULL,age INTEGER NOT NULL); CREATE TABLE IF NOT EXISTS slots(id INTEGER PRIMARY KEY,product INTEGER REFERENCES products(id),full INTEGER NOT NULL,price INTEGER,relay INTEGER NOT NULL,enabled INTEGER NOT NULL,sensor INTEGER NOT NULL); CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY,value TEXT NOT NULL); CREATE TABLE IF NOT EXISTS sales(token TEXT PRIMARY KEY,slot INTEGER,cents INTEGER,name TEXT,status TEXT,created TEXT DEFAULT CURRENT_TIMESTAMP); CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY,slot INTEGER,message TEXT,created TEXT DEFAULT CURRENT_TIMESTAMP);''')
        if not c.execute('SELECT 1 FROM slots LIMIT 1').fetchone():
            c.executemany('INSERT INTO products(id,name,category,cents,age) VALUES(?,?,?,?,?)',[(1,'Riesling trocken','Weißwein',790,16),(2,'Grauburgunder','Weißwein',890,16),(3,'Spätburgunder','Rotwein',990,16)])
            c.executemany('INSERT INTO slots VALUES(?,?,?,?,?,?,?)',[(i,(i-1)%3+1,int(i!=2),None,PINS[i-1],int(i<=2),SENSORS[i-1]) for i in range(1,13)])
        for k,v in {'monitor':False,'active_low':True,'closed_low':True,'pulse':10,'tech_slot':0,'light':v252.DEFAULT,'age_enabled':False,'test_enabled':True,'tech':{'enabled':False,'relay':2,'sensor':3,'monitor':False,'pulse':10}}.items(): c.execute('INSERT OR IGNORE INTO settings VALUES(?,?)',(k,json.dumps(v)))
        v252.migrate_categories(c)
        c.execute("UPDATE sales SET status='Unterbrochen – Bestand prüfen' WHERE status IN ('Entriegelung läuft','Vorbereitung')")
def settings(c): return {r['key']:json.loads(r['value']) for r in c.execute('SELECT * FROM settings')}
def slots(c): return [dict(r) for r in c.execute('SELECT s.*,p.name,p.category,p.age,p.cost,p.cents AS product_cents,COALESCE(s.price,p.cents) AS cents FROM slots s LEFT JOIN products p ON s.product=p.id ORDER BY s.id')]
def log(c,i,msg): c.execute('INSERT INTO events(slot,message) VALUES(?,?)',(i,msg))
def close_hardware():
    global light_device,light_on
    if light_device is not None:
        try: light_device.off()
        except Exception: pass
        finally:
            try: light_device.close()
            except Exception: pass
            light_device=None
    light_on=False
    for device in outputs.values():
        try: device.off(); device.close()
        except Exception: pass
    for device in inputs.values():
        try: device.close()
        except Exception: pass
    outputs.clear(); inputs.clear()
def configure():
    global active_settings,hardware_error
    close_hardware(); hardware_error=''
    with db() as c: active_settings=settings(c); rows=slots(c)

    configure_light(rows)
    if MODE=='simulate': return
    try:
        from gpiozero import OutputDevice, DigitalInputDevice
        for s in rows:
            if s['enabled']:
                outputs[s['id']]=OutputDevice(s['relay'],active_high=not active_settings['active_low'],initial_value=False)
        for s in rows:
            if s['enabled'] and monitored(s['id']):
                inputs[s['id']]=DigitalInputDevice(s['sensor'],pull_up=active_settings['closed_low'])
    except Exception as e:
        hardware_error=str(e); close_hardware(); configure_light(rows); print('GPIO FEHLER:',e,flush=True)
def configure_light(rows):
    global light_device,light_error,light_on
    light_error=''; light_on=False
    try:
        m=v252.normalize_light(active_settings.get('light',v252.DEFAULT))
        v252.check_pin(m,{s[k] for s in rows for k in ('relay','sensor')})
        if m['enabled'] and MODE=='gpio':
            from gpiozero import OutputDevice
            light_device=OutputDevice(m['pin'],active_high=not m['active_low'],initial_value=False)
        update_light()
    except Exception as e: light_error=str(e); print('LICHT GPIO FEHLER:',e,flush=True)
def update_light():
    global light_on,light_error
    m=active_settings.get('light',v252.DEFAULT)
    wanted=v252.desired(m,v252.dt.datetime.now(v252.TZ),time.monotonic(),light_activity,bool(jobs))
    if wanted==light_on:return
    if MODE=='gpio' and light_device is None:
        if wanted: light_error=light_error or 'Lichtrelais nicht verfügbar'
        return
    try:
        if light_device is not None:
            if wanted: light_device.on()
            else: light_device.off()
        light_on=wanted; light_error=''
    except Exception as e: light_error=str(e)
def light_loop():
    while not STOP.wait(.5):
        with LOCK:
            try: update_light()
            except Exception as e: print('LICHT FEHLER:',e,flush=True)
def touch_light():
    global light_activity
    light_activity=time.monotonic()
    update_light()
def monitored(i): return active_settings['monitor']
def pulse(i): return active_settings['pulse']
def closed(i):
    if not monitored(i): return None
    if MODE=='simulate': return True
    if i not in inputs: raise Problem('Türsensor nicht verfügbar')
    # With pull-up, contact closed to GND makes is_active True; pull-down contact to 3.3V also True.
    return bool(inputs[i].is_active)
def ready(i):
    if hardware_error: raise Problem('GPIO-Fehler: '+hardware_error)
    if jobs: raise Problem('Ein Fach ist gerade in Bearbeitung')
    if MODE=='gpio' and i not in outputs: raise Problem('Relais für dieses Fach noch nicht aktiviert')
    if monitored(i) and not closed(i): raise Problem('Tür ist nicht geschlossen')
def worker(i,token,start):
    result='Testverkauf abgeschlossen' if token else 'Serviceöffnung beendet'
    observed_open=False; observed_close=False; device=outputs.get(i)
    try:
        while not STOP.is_set() and time.monotonic()-start<max(15,pulse(i)+5):
            elapsed=time.monotonic()-start
            if device and elapsed>=pulse(i): device.off()
            if monitored(i):
                state=closed(i) if MODE=='gpio' else not (1<elapsed<3)
                if not state: observed_open=True; observed_close=False
                elif observed_open: observed_close=True
            if elapsed>=pulse(i) and (not monitored(i) or observed_close): break
            STOP.wait(.05)
        if STOP.is_set(): result='Unterbrochen – Bestand prüfen'
        elif monitored(i) and not observed_open: result='Keine Türöffnung erkannt – Bestand prüfen'
        elif monitored(i) and not observed_close: result='Tür nicht wieder geschlossen – Bestand prüfen'
    except Exception as e: result='GPIO/Sensorfehler – Bestand prüfen: '+str(e)
    finally:
        if device:
            try: device.off()
            except Exception as e: result='Relais AUS fehlgeschlagen: '+str(e)
        with LOCK,db() as c:
            if token:
                sale=c.execute('SELECT test FROM sales WHERE token=?',(token,)).fetchone()
                if sale and not sale['test'] and result=='Testverkauf abgeschlossen': result='Verkauf abgeschlossen'
                c.execute('UPDATE sales SET status=? WHERE token=?',(result,token))
            log(c,i,result); jobs.pop(i,None)
def start_open(c,i,token=None):
    ready(i)
    device=outputs.get(i)
    try:
        if device: device.on()
        start=time.monotonic()
        if token:
            c.execute('UPDATE slots SET full=0 WHERE id=?',(i,))
            c.execute("UPDATE sales SET status='Entriegelung läuft' WHERE token=?",(token,))
        log(c,i,f'Relais EIN ({pulse(i)} s)' if device else 'SIMULATION: Entriegelung')
        c.commit()
        jobs[i]=threading.Thread(target=worker,args=(i,token,start),daemon=True); jobs[i].start()
    except Exception:
        if device: device.off()
        jobs.pop(i,None); raise

def payment_result(c,token,allow_open):
    p=sumup.pending(c)
    if not p or p['token']!=token: raise Problem('Zahlungsvorgang nicht gefunden')
    m=sumup.config(c)
    try: t=sumup.transaction(m,p.get('client'),token)
    except sumup.APIError: return {'state':'pending'}
    if not t or t.get('status')=='PENDING': return {'state':'pending'}
    if t.get('status') in ('FAILED','CANCELLED'):
        sumup.set_pending(c,None); orders.pop(token,None); log(c,p['id'],'SumUp Zahlung fehlgeschlagen oder abgebrochen'); return {'state':'failed'}
    if not sumup.verified(m,t,p['cents']): return {'state':'review'}
    ref=t['id']; i=p['id']
    if c.execute('SELECT 1 FROM sales WHERE payment_ref=?',(ref,)).fetchone():
        sumup.set_pending(c,None); return {'state':'review'}
    c.execute('INSERT INTO sales(token,slot,cents,name,status,cost,test,category,payment_ref,paid) VALUES(?,?,?,?,?,?,?,?,?,1)',(token,i,p['cents'],p['name'],'Bezahlt – Ausgabe prüfen',p['cost'],int(p['sandbox']),p['category'],ref))
    sumup.set_pending(c,None)
    if not allow_open or p.get('cancelled') or token not in orders or orders[token]['expiry']<time.monotonic():
        orders.pop(token,None); log(c,i,'SumUp bezahlt – keine automatische Ausgabe, manuell klären'); return {'state':'review'}
    orders.pop(token,None)
    try:
        row=next(x for x in slots(c) if x['id']==i)
        if not row['enabled'] or not row['full'] or row['product']!=p['product'] or row['cents']!=p['cents'] or i==settings(c)['tech_slot']:raise Problem('Fach geändert')
        check_age(c,row); start_open(c,i,token)
    except Exception:
        c.execute('UPDATE sales SET status=? WHERE token=?',('Bezahlt – Ausgabe prüfen',token)); log(c,i,'Zahlung bestätigt, Ausgabe fehlgeschlagen'); return {'state':'review'}
    return dict(state='done',id=i,mode=MODE,duration=max(15,pulse(i)+5))
def integer(v,lo,hi):
    if type(v)!=int or not lo<=v<=hi: raise Problem('Ungültiger Zahlenwert')
    return v
def boolean(v):
    if type(v)!=bool: raise Problem('Ungültiger Schalterwert')
    return v
def age_enabled(c):
    return settings(c).get('age_enabled',False) is True

def check_age(c,slot):
    # No verifier integrated yet. Never treat a button or a test payment as age proof.
    if age_enabled(c) and slot.get('age') != 0:
        raise Problem('Altersprüfung noch nicht verfügbar – bitte anderes Fach wählen')

def require(user,key):
    if not extras.can(user,key): raise Problem('Keine Berechtigung: '+key)
def product_save(c,d,user):
    name=str(d['name']).strip(); category=str(d['category']).strip(); cents=integer(d['cents'],1,100000)
    if not name or len(name)>100 or len(category)>60: raise Problem('Ungültiges Produkt')
    category=v252.category_name(category)
    if category not in v252.categories(c): raise Problem('Kategorie zuerst in der Produktverwaltung anlegen')
    i=None if d.get('id') is None else integer(d['id'],1,2**31-1)
    old=c.execute('SELECT * FROM products WHERE id=?',(i,)).fetchone() if i is not None else None
    if i is not None and old is None: raise Problem('Produkt nicht gefunden')
    require(user,'create' if i is None else 'edit')
    if i is None or cents!=old['cents']: require(user,'price')
    cost=old['cost'] if old is not None else None
    if 'cost' in d:
        require(user,'cost'); cost=None if d['cost'] is None else integer(d['cost'],0,10000000)
    if age_enabled(c) and 'age' in d:
        age=integer(d['age'],0,18)
        if age not in (0,16,18): raise Problem('Ungültiges Mindestalter')
    else:
        age=old['age'] if old is not None else 18
    if i is None: return c.execute('INSERT INTO products(name,category,cents,age,cost) VALUES(?,?,?,?,?)',(name,category,cents,age,cost)).lastrowid
    c.execute('UPDATE products SET name=?,category=?,cents=?,age=?,cost=? WHERE id=?',(name,category,cents,age,cost,i))
    return i

class Handler(BaseHTTPRequestHandler):
    def respond(self,status,data,ctype='application/json; charset=utf-8',headers=None):
        b=data if isinstance(data,bytes) else json.dumps(data,ensure_ascii=False).encode()
        self.send_response(status); self.send_header('Content-Type',ctype); self.send_header('Content-Length',str(len(b))); self.send_header('Cache-Control','no-store'); self.send_header('X-Content-Type-Options','nosniff'); self.send_header('X-Frame-Options','DENY')
        for k,v in (headers or {}).items(): self.send_header(k,v)
        self.end_headers(); self.wfile.write(b)
    def local(self): return getattr(self.server,'kiosk',False) and self.client_address[0] in ('127.0.0.1','::1')
    def do_HEAD(self):
        if self.path.split('?')[0]=='/advertising/video' and self.ad_access():
            advertising.serve(self)
        else:
            self.send_response(404); self.send_header('Content-Length','0'); self.end_headers()
    def ad_access(self):
        if self.local(): return True
        with LOCK,db() as c:
            user=accounts.current(c,self.headers)
            return bool(user and extras.can(user,'ads'))
    def do_GET(self):
        p=self.path.split('?')[0]
        if p=='/api/mode':
            with LOCK,db() as c: self.respond(200,{'test_enabled':settings(c)['test_enabled']}); return
        if p=='/display' and not self.local():
            self.respond(303,{'ok':False},headers={'Location':f'http://localhost:{self.server.server_port+1}/display'}); return
        if p in ('/advertising/video','/api/advertising/status'):
            if not self.ad_access(): self.respond(403,{'error':'Keine Berechtigung'}); return
            if p=='/advertising/video': advertising.serve(self); return
            with LOCK: self.respond(200,dict(advertising.status(),busy=bool(jobs)))
            return
        if p in ('/','/admin','/api/state'):
            with LOCK,db() as c: user=accounts.current(c,self.headers)
            if not user:
                if p=='/api/state': self.respond(401,{'error':'Anmeldung erforderlich'})
                else: self.respond(303,{'ok':False},headers={'Location':'/login'})
                return
        if p=='/login':
            self.respond(200,(BASE/'login.html').read_bytes(),'text/html; charset=utf-8'); return
        if p=='/display' and not self.local(): self.respond(403,{'error':'Kundendisplay nur lokal'}); return
        if p in ('/','/admin','/display'):
            self.respond(200,(BASE/('display.html' if p=='/display' else 'admin.html')).read_bytes(),'text/html; charset=utf-8'); return
        if p=='/api/state':
            with LOCK,db() as c:
                rows=slots(c)
                for s in rows:
                    try: s['closed']=closed(s['id']) if s['enabled'] else None
                    except Exception: s['closed']=None
                    s['busy']=s['id'] in jobs
                user=accounts.current(c,self.headers)
                if not user: self.respond(401,{'error':'Anmeldung erforderlich'}); return
                admin=user['role']=='admin'
                cfg=settings(c); m=extras.mail_settings(c); m.pop('password',None)
                cfg.pop('mail',None); cfg.pop('mail_last',None); cfg.pop('sumup',None); cfg.pop('payment_pending',None)
                age_on=age_enabled(c)
                products=[dict(r) for r in c.execute('SELECT * FROM products ORDER BY name')]
                if not age_on:
                    for item in rows+products: item.pop('age',None)
                if not extras.can(user,'cost'):
                    for item in rows+products: item.pop('cost',None)
                tech_id=cfg['tech_slot']; sales_slots=[x for x in rows if x['id']!=tech_id]
                today=extras.dt.datetime.now(extras.TZ).date(); period={'from':str(today.replace(day=1)),'to':str(today),'test':cfg['test_enabled']}
                dashboard=extras.report(c,period,False) if extras.can(user,'stats') else {}; dashboard.pop('rows',None)
                if extras.can(user,'stats'):
                    week=extras.report(c,{'from':str(today-extras.dt.timedelta(days=6)),'to':str(today),'test':cfg['test_enabled']},False)
                    dashboard['week']={str(today-extras.dt.timedelta(days=i)):week['daily'].get(str(today-extras.dt.timedelta(days=i)),0) for i in range(6,-1,-1)}
                    dashboard['today_count']=sum(1 for x in week['rows'] if x['created'][:10]==str(today) and (x['paid'] or x['status'] in ('Testverkauf abgeschlossen','Verkauf abgeschlossen')))
                sale_rows=[dict(r) for r in c.execute('SELECT * FROM sales ORDER BY rowid DESC LIMIT 200')] if admin else []
                self.respond(200,dict(test_enabled=cfg['test_enabled'],age_enabled=age_on,advertising=advertising.status() if extras.can(user,'ads') else {},user=user,permission_groups=extras.GROUPS,users=accounts.list_users(c) if admin else [],slots=rows if admin else sales_slots if extras.can(user,'slots') else [],products=products if extras.can(user,'products') or extras.can(user,'assign') else [],categories=v252.categories(c) if extras.can(user,'products') or extras.can(user,'assign') or admin else [],light_status={'on':light_on,'error':light_error} if admin else {},settings=cfg if admin else {},tech_enabled=any(x['id']==tech_id and x['enabled'] for x in rows),tech_slot=tech_id,dashboard=dashboard,sumup=sumup.public(c) if admin else {},payment_pending=bool(sumup.pending(c)) if admin else False,mail=m if admin else {'recipient':m['recipient']} if extras.can(user,'email') else {},sales=sale_rows,events=[dict(r) for r in c.execute('SELECT * FROM events ORDER BY id DESC LIMIT 100')] if extras.can(user,'logs') else [],mode=MODE,error=hardware_error,busy=bool(jobs))); return
        self.respond(404,{'error':'Nicht gefunden'})
    def do_POST(self):
        p=self.path
        kiosk=p in ('/api/select','/api/cancel','/api/pay-test','/api/pay-start','/api/pay-status','/api/pay-cancel','/api/light-activity')
        if kiosk and not self.local(): self.respond(403,{'error':'Nur am lokalen Testdisplay'}); return
        if self.headers.get('Content-Type','').split(';')[0]!='application/json' or self.headers.get('Sec-Fetch-Site') not in (None,'same-origin','none') or (self.headers.get('Origin') and self.headers['Origin']!='http://'+self.headers.get('Host','')): self.respond(403,{'error':'Anfrage abgelehnt'}); return
        try:
            n=int(self.headers.get('Content-Length','0'))
            limit=200000 if p=='/api/advertising/chunk' else 32768
            if not 0<n<=limit: raise Problem('Ungültige Anfrage')
            d=json.loads(self.rfile.read(n)); now=time.monotonic()
            if p=='/api/light-activity':
                with LOCK: touch_light()
                self.respond(200,{'ok':True}); return
            if p in ('/api/report','/api/export','/api/report-mail','/api/mail-test'):
                with LOCK,db() as c:
                    user=accounts.current(c,self.headers)
                    if not user: self.respond(401,{'error':'Anmeldung erforderlich'}); return
                    if p=='/api/mail-test':
                        if user['role']!='admin': raise Problem('Keine Berechtigung')
                        m=extras.mail_settings(c); attachment=None
                    else:
                        require(user,'stats')
                        if p=='/api/export': require(user,'export')
                        if p=='/api/report-mail': require(user,'email')
                        cost=extras.can(user,'cost'); r=extras.report(c,d,cost)
                        if p=='/api/report': self.respond(200,r); return
                        attachment=extras.export(r,d['format'],cost)
                        if p=='/api/export':
                            name,ctype,data=attachment; self.respond(200,data,ctype,{'Content-Disposition':'attachment; filename="'+name+'"'}); return
                        m=extras.mail_settings(c)
                try: extras.send(m,d.get('recipient') or m['recipient'],attachment)
                except Exception: raise Problem('E-Mail-Versand fehlgeschlagen – SMTP-Einstellungen prüfen')
                with LOCK,db() as c: log(c,0,'E-Mail versendet durch '+user['name'])
                self.respond(200,{'ok':True}); return
            with LOCK,db() as c:
                if p=='/api/login':
                    token=accounts.login(c,d,self.client_address[0],self.headers)
                    self.respond(200,{'ok':True},headers={'Set-Cookie':f'{accounts.COOKIE}={token}; Path=/; HttpOnly; SameSite=Strict; Max-Age={accounts.TTL}'}); return
                if not kiosk:
                    user=accounts.current(c,self.headers)
                    if not user: self.respond(401,{'error':'Anmeldung erforderlich'}); return
                    if p=='/api/logout':
                        accounts.logout(self.headers)
                        self.respond(200,{'ok':True},headers={'Set-Cookie':f'{accounts.COOKIE}=; Path=/; HttpOnly; SameSite=Strict; Max-Age=0'}); return
                    if user['role']!='admin':
                        needed={'/api/edit':'assign','/api/refill':'refill','/api/open':'open','/api/product-delete':'delete','/api/test-mode':'test','/api/tech-open':'tech'}
                        if p in needed: require(user,needed[p])
                        elif p.startswith('/api/advertising/'): require(user,'ads')
                        elif p not in ('/api/product','/api/password'): self.respond(403,{'error':'Keine Berechtigung'}); return
                    if p in ('/api/category-create','/api/category-rename','/api/category-delete'):
                        if user['role']!='admin': raise Problem('Keine Berechtigung')
                        if sumup.pending(c): raise Problem('Offene SumUp-Zahlung zuerst klären')
                        if p=='/api/category-create': v252.category_create(c,d['name'])
                        elif p=='/api/category-rename': v252.category_rename(c,d['old'],d['name'])
                        else: v252.category_delete(c,d['name'])
                        orders.clear(); log(c,0,'Produktkategorie bearbeitet durch '+user['name']); c.commit(); self.respond(200,{'ok':True}); return
                    if p.startswith('/api/sumup-'):
                        if user['role']!='admin': raise Problem('Keine Berechtigung')
                        m=sumup.config(c)
                        if p=='/api/sumup-review':
                            pending=sumup.pending(c)
                            result=payment_result(c,pending['token'],False) if pending else {'state':'none'}
                        elif p=='/api/sumup-check':
                            result=sumup.call(m,'GET',sumup.reader(m)+'/status' if m['reader'] else sumup.readers(m))
                        else:
                            if jobs or sumup.pending(c): raise Problem('Zuerst laufende Zahlung beenden')
                            if p=='/api/sumup-save': sumup.save(c,d); result=sumup.public(c)
                            elif p=='/api/sumup-pair': result=sumup.pair(c,d['code'])
                            elif p=='/api/sumup-unpair':
                                sumup.call(m,'DELETE',sumup.reader(m)); m['reader']=''; extras.put(c,'sumup',m); result=sumup.public(c)
                            else: raise Problem('Unbekannte Aktion')
                            orders.clear()
                        c.commit(); self.respond(200,result); return
                    if sumup.pending(c) and p in ('/api/test-mode','/api/age-settings','/api/edit','/api/refill','/api/open','/api/product','/api/product-delete','/api/settings','/api/tech-open','/api/tech-settings'): raise Problem('Offene SumUp-Zahlung zuerst klären')
                    if p=='/api/test-mode':
                        enabled=boolean(d['enabled'])
                        for t in list(orders):
                            if orders[t]['expiry']<now: orders.pop(t)
                        if jobs or orders: raise Problem('Zuerst laufenden Kaufvorgang beenden')
                        extras.put(c,'test_enabled',enabled); log(c,0,'Testbetrieb '+('aktiviert' if enabled else 'deaktiviert')+' durch '+user['name']); c.commit()
                        self.respond(200,{'ok':True}); return
                    if p=='/api/mail-settings':
                        extras.put(c,'mail',extras.validate_mail(d,extras.mail_settings(c))); c.commit(); self.respond(200,{'ok':True}); return
                    if p=='/api/tech-open':
                        i=settings(c)['tech_slot']
                        row=next((x for x in slots(c) if x['id']==i),None)
                        if not row or not row['enabled']: raise Problem('Technikfach nicht zugeordnet oder deaktiviert')
                        ready(i); log(c,i,'Technikfach entriegelt durch '+user['name']); start_open(c,i); self.respond(200,{'ok':True}); return
                    if p.startswith('/api/advertising/'):
                        action=p.rsplit('/',1)[-1]; owner=accounts.cookie_token(self.headers)
                        if action=='begin': result=advertising.begin(d,owner)
                        elif action=='chunk': result=advertising.chunk(d,owner)
                        elif action=='finish': result=advertising.finish(d,owner); log(c,0,'Werbevideo hochgeladen: '+user['name'])
                        elif action=='abort': result=advertising.abort(d,owner)
                        elif action=='enable': result=advertising.enable(d); log(c,0,'Werbung '+('aktiviert' if d['enabled'] else 'deaktiviert'))
                        elif action=='remove': result=advertising.remove(); log(c,0,'Werbevideo gelöscht: '+user['name'])
                        else: self.respond(404,{'error':'Nicht gefunden'}); return
                        c.commit(); self.respond(200,result); return
                    if p=='/api/age-settings':
                        enabled=boolean(d['enabled'])
                        if jobs: raise Problem('Zuerst laufende Entriegelung abwarten')
                        c.execute('INSERT OR REPLACE INTO settings(key,value) VALUES(?,?)',('age_enabled',json.dumps(enabled)))
                        c.commit(); orders.clear()
                        self.respond(200,{'ok':True}); return
                    if p=='/api/password':
                        accounts.change_password(c,user['name'],d); log(c,0,'Passwort geändert: '+user['name']); c.commit(); accounts.logout(self.headers)
                        self.respond(200,{'ok':True},headers={'Set-Cookie':f'{accounts.COOKIE}=; Path=/; HttpOnly; SameSite=Strict; Max-Age=0'}); return
                    if p=='/api/user-save':
                        name=accounts.username(d['name'])
                        if name==user['name']: raise Problem('Eigenes Passwort bitte unter Mein Konto ändern')
                        if boolean(d['create']) != (accounts.lookup(c,name) is None): raise Problem('Benutzer existiert bereits oder wurde gelöscht')
                        accounts.save_user(c,d); log(c,0,'Benutzer bearbeitet: '+name+' durch '+user['name']); c.commit()
                        self.respond(200,{'ok':True}); return
                    if p=='/api/user-delete':
                        name=accounts.username(d['name']); accounts.delete_user(c,name,user['name']); log(c,0,'Benutzer gelöscht: '+name+' durch '+user['name']); c.commit()
                        self.respond(200,{'ok':True}); return
                for t in list(orders):
                    if orders[t]['expiry']<now: orders.pop(t)
                rows={s['id']:s for s in slots(c)}
                cfg=settings(c); tech_id=cfg['tech_slot']
                if p=='/api/select':
                    touch_light()
                    i=integer(d['id'],0,99); s=rows.get(i)
                    if not s or not s['enabled'] or i==tech_id: self.respond(200,{'state':'missing'}); return
                    if sumup.pending(c): raise Problem('Zahlung in Klärung – bitte später erneut versuchen')
                    if not s['full'] or s['product'] is None: self.respond(200,{'state':'empty'}); return
                    check_age(c,s); ready(i); token=secrets.token_urlsafe(24); orders[token]=dict(id=i,cents=s['cents'],product=s['product'],expiry=now+180,test=cfg['test_enabled'])
                    self.respond(200,dict(state='pay',token=token,id=i,cents=s['cents'],name=s['name'],test=cfg['test_enabled'],terminal=bool(sumup.config(c)['reader']),sandbox=sumup.config(c)['sandbox'])); return
                if p=='/api/pay-start':
                    token=str(d['token']); o=orders.get(token); m=sumup.config(c)
                    if cfg['test_enabled'] or not o or o['test'] or sumup.pending(c): raise Problem('Zahlung nicht möglich')
                    if not m['reader'] or not m['api_key']: raise Problem('Zahlungsterminal nicht verfügbar')
                    i=o['id']; s=rows[i]
                    if i==tech_id or not s['enabled'] or not s['full'] or s['product']!=o['product'] or s['cents']!=o['cents']:raise Problem('Fach geändert')
                    check_age(c,s); ready(i)
                    if not m['sandbox'] and (MODE!='gpio' or s['age']!=0): raise Problem('Live-Zahlung nicht freigegeben: Hardware bzw. Altersprüfung fehlt')
                    if not m['app_id'] or not m['affiliate_key']: raise Problem('SumUp Affiliate-Zugang fehlt')
                    pending=dict(token=token,id=i,product=s['product'],cents=s['cents'],name=s['name'],category=s['category'],cost=s['cost'],sandbox=m['sandbox'],client=None,cancelled=False)
                    sumup.set_pending(c,pending)
                    try:
                        pending['client']=sumup.start(m,s['cents'],token)
                        sumup.set_pending(c,pending)
                    except sumup.APIError as e:
                        if e.status in (400,401,403,404,409,422): sumup.set_pending(c,None); orders.pop(token,None); raise Problem('Zahlungsterminal nicht verfügbar')
                        pending['cancelled']=True; sumup.set_pending(c,pending); raise Problem('Zahlungsstatus unklar – bitte Service kontaktieren')
                    except Exception:
                        pending['cancelled']=True; sumup.set_pending(c,pending); raise Problem('Zahlungsstatus unklar – bitte Service kontaktieren')
                    self.respond(200,{'state':'pending'}); return
                elif p=='/api/pay-status':
                    self.respond(200,payment_result(c,str(d['token']),True)); return
                elif p=='/api/pay-cancel':
                    pending=sumup.pending(c); token=str(d['token'])
                    if pending and pending['token']==token:
                        pending['cancelled']=True; sumup.set_pending(c,pending)
                        try:
                            m=sumup.config(c); sumup.call(m,'POST',sumup.reader(m)+'/terminate',{})
                        except Exception: pass
                        self.respond(200,payment_result(c,token,False)); return
                    orders.pop(token,None)
                elif p=='/api/cancel': orders.pop(str(d['token']),None)
                elif p=='/api/pay-test':
                    if not settings(c)['test_enabled']: raise Problem('Testbetrieb deaktiviert')
                    token=str(d['token']); o=orders.pop(token,None)
                    if not o or not o['test'] or sumup.pending(c): raise Problem('Vorgang abgelaufen oder bereits verarbeitet')
                    i=o['id']; s=rows[i]
                    if i==tech_id or not s['enabled'] or not s['full'] or s['cents']!=o['cents'] or s['product']!=o['product']: raise Problem('Fach geändert – bitte neu wählen')
                    check_age(c,s); ready(i)
                    c.execute('INSERT INTO sales(token,slot,cents,name,status,cost,test,category) VALUES(?,?,?,?,?,?,1,?)',(token,i,s['cents'],s['name'],'Vorbereitung',s['cost'],s['category'])); c.commit()
                    try: start_open(c,i,token)
                    except Exception as e:
                        c.execute('UPDATE sales SET status=? WHERE token=?',('Entriegelung fehlgeschlagen – Bestand prüfen',token)); c.commit(); raise Problem('Entriegelung fehlgeschlagen: '+str(e))
                    self.respond(200,{'ok':True,'id':i,'mode':MODE,'duration':max(15,pulse(i)+5)}); return
                elif p=='/api/edit':
                    i=integer(d['id'],1,12)
                    if i==tech_id: raise Problem('Technikfach ist kein Verkaufsfach')
                    if i in jobs: raise Problem('Fach wird gerade geöffnet')
                    pid=product_save(c,d['edit_product'],user) if d.get('edit_product') is not None else d.get('product')
                    if pid is not None and not c.execute('SELECT 1 FROM products WHERE id=?',(integer(pid,1,2**31-1),)).fetchone(): raise Problem('Produkt unbekannt')
                    full=boolean(d['full']); price=d.get('price')
                    if price is not None: integer(price,1,100000)
                    if price!=rows[i]['price']: require(user,'price')
                    if full!=bool(rows[i]['full']): require(user,'refill')
                    if full and pid is None: raise Problem('Bitte Produkt zuweisen')
                    c.execute('UPDATE slots SET product=?,full=?,price=? WHERE id=?',(pid,int(full),price,i)); log(c,i,'Fach bearbeitet / Bestand '+('befüllt' if full else 'leer')); orders.clear()
                elif p=='/api/product': product_save(c,d,user); orders.clear()
                elif p=='/api/product-delete':
                    pid=integer(d['id'],1,2**31-1)
                    if c.execute('SELECT 1 FROM slots WHERE product=?',(pid,)).fetchone(): raise Problem('Produkt ist noch einem Fach zugeordnet')
                    c.execute('DELETE FROM products WHERE id=?',(pid,)); orders.clear()
                elif p=='/api/refill':
                    ids=set(integer(i,1,12) for i in d['ids'])
                    if any(i==tech_id or i in jobs or rows[i]['product'] is None for i in ids): raise Problem('Fach in Bearbeitung oder ohne Produkt')
                    for i in ids: c.execute('UPDATE slots SET full=1 WHERE id=?',(i,)); log(c,i,'Nachgefüllt')
                    orders.clear()
                elif p=='/api/open':
                    i=integer(d['id'],1,12)
                    if i==tech_id or not rows[i]['enabled']: raise Problem('Kein aktives Verkaufsfach')
                    start_open(c,i)
                elif p=='/api/settings':
                    if jobs: raise Problem('Zuerst laufende Entriegelung abwarten')
                    config=d['slots']; seen=set(); pins=set(); monitor=boolean(d['monitor']); active_low=boolean(d['active_low']); closed_low=boolean(d['closed_low'])
                    for s in config:
                        i=integer(s['id'],1,12); relay=integer(s['relay'],2,27); sensor=integer(s['sensor'],2,27); enabled=boolean(s['enabled'])
                        if i in seen: raise Problem('Doppeltes Fach')
                        seen.add(i)
                        for pin in (relay,sensor):
                            if pin in pins: raise Problem('GPIO doppelt belegt: '+str(pin))
                            pins.add(pin)
                        c.execute('UPDATE slots SET relay=?,sensor=?,enabled=? WHERE id=?',(relay,sensor,int(enabled),i))
                    if len(seen)!=12: raise Problem('Alle 12 Fächer erforderlich')
                    light=v252.normalize_light(d.get('light',cfg.get('light',v252.DEFAULT))); v252.check_pin(light,pins)
                    extras.put(c,'light',light)
                    new_tech=integer(d.get('tech_slot',tech_id),0,12); new_pulse=integer(d.get('pulse',cfg['pulse']),1,30)
                    if new_tech and new_tech!=tech_id:
                        if rows[new_tech]['full']: raise Problem('Technikfach zuerst leeren und als leer markieren')
                        c.execute('UPDATE slots SET full=0,product=NULL,price=NULL WHERE id=?',(new_tech,))
                    extras.put(c,'tech_slot',new_tech); extras.put(c,'pulse',new_pulse)
                    for k,v in dict(monitor=monitor,active_low=active_low,closed_low=closed_low).items(): c.execute('UPDATE settings SET value=? WHERE key=?',(json.dumps(v),k))
                    c.commit(); orders.clear(); configure(); log(c,0,'Hardwareeinstellungen geändert')
                else: self.respond(404,{'error':'Nicht gefunden'}); return
                c.commit(); self.respond(200,{'ok':True,'error':hardware_error or None})
        except (Problem,ValueError,TypeError,KeyError,AttributeError,sqlite3.Error) as e: self.respond(400,{'error':str(e) or 'Ungültige Eingabe'})
        except Exception as e: self.respond(500,{'error':'Interner Fehler: '+str(e)})
if __name__=='__main__':
    os.umask(0o077)
    parser=argparse.ArgumentParser(); group=parser.add_mutually_exclusive_group(required=True); group.add_argument('--gpio',action='store_true'); group.add_argument('--simulate',action='store_true'); parser.add_argument('--port',type=int,default=8080); parser.add_argument('--host',default='0.0.0.0',help='Verwaltung im lokalen Netzwerk; 127.0.0.1 nur lokal'); a=parser.parse_args(); MODE='gpio' if a.gpio else 'simulate'; init()
    accounts.initialize(DB,BASE/'.admin-password')
    with db() as c:
        extras.migrate(c)
        pending=sumup.pending(c)
        if pending: pending['cancelled']=True; sumup.set_pending(c,pending)
    configure()
    threading.Thread(target=light_loop,daemon=True).start()
    threading.Thread(target=extras.scheduler,args=(db,STOP),daemon=True).start()
    print(f'WeinXpress V2.5.5 {MODE}\nDisplay: http://localhost:{a.port}/display\nAdmin: http://localhost:{a.port}/admin',flush=True)
    server=ThreadingHTTPServer((a.host,a.port),Handler)
    kiosk_server=ThreadingHTTPServer(('127.0.0.1',a.port+1),Handler); kiosk_server.kiosk=True
    threading.Thread(target=kiosk_server.serve_forever,daemon=True).start()
    def halt(*_): STOP.set(); threading.Thread(target=server.shutdown,daemon=True).start()
    signal.signal(signal.SIGTERM,halt); signal.signal(signal.SIGINT,halt)
    try: server.serve_forever()
    finally:
        STOP.set()
        for t in list(jobs.values()): t.join(timeout=2)
        close_hardware(); kiosk_server.shutdown(); kiosk_server.server_close(); server.server_close()
