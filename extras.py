"""V2.5 reporting, permissions and mail. No payment provider integration."""
import csv, io, json, zipfile, smtplib, ssl, threading, datetime as dt
from email.message import EmailMessage
import report_pdf
from xml.sax.saxutils import escape
from zoneinfo import ZoneInfo
TZ=ZoneInfo('Europe/Berlin')
GROUPS={'Fächer':{'slots':'Fächer anzeigen','refill':'Nachfüllen','open':'Verkaufsfächer öffnen','assign':'Fach / Produktzuordnung bearbeiten','tech':'Technikfach öffnen'},'Produkte':{'products':'Produkte anzeigen','edit':'Produkte bearbeiten','create':'Produkte erstellen','delete':'Produkte löschen','price':'Verkaufspreise ändern','cost':'Einkaufspreise einsehen und ändern'},'Buchhaltung':{'stats':'Statistiken einsehen','export':'Abrechnungen herunterladen','email':'Abrechnungen senden'},'Sonstiges':{'test':'Testbetrieb umschalten','ads':'Werbung verwalten','logs':'Protokoll einsehen'}}
RIGHTS={k for group in GROUPS.values() for k in group}
DEFAULT=['slots','refill','open','assign','products','edit','create','price']
MAIL={'host':'','port':587,'security':'starttls','username':'','password':'','sender':'','recipient':'','auto':False,'interval':'monthly','format':'csv','sale_notify':False,'sale_recipient':'','sale_test':False}
def can(user,key):
    return user['role']=='admin' or key in user.get('rights',[])
def rights(c,name):
    row=c.execute('SELECT permissions FROM accounts WHERE name=?',(name,)).fetchone()
    return json.loads(row[0]) if row and row[0] is not None else DEFAULT[:]
def migrate(c):
    for table,col,decl in [('accounts','permissions','TEXT'),('products','cost','INTEGER'),('sales','cost','INTEGER'),('sales','test','INTEGER NOT NULL DEFAULT 1'),('sales','fee','INTEGER'),('sales','payment_ref','TEXT'),('sales','category','TEXT'),('sales','paid','INTEGER NOT NULL DEFAULT 0')]:
        if col not in [r[1] for r in c.execute('PRAGMA table_info('+table+')')]:
            c.execute('ALTER TABLE '+table+' ADD COLUMN '+col+' '+decl)
    c.execute('CREATE TABLE IF NOT EXISTS sale_mail_queue(token TEXT PRIMARY KEY, attempts INTEGER NOT NULL DEFAULT 0, next_try INTEGER NOT NULL DEFAULT 0, state TEXT NOT NULL DEFAULT "pending")')
def setting(c,key,default):
    r=c.execute('SELECT value FROM settings WHERE key=?',(key,)).fetchone()
    return json.loads(r[0]) if r else default
def put(c,key,val):
    c.execute('INSERT OR REPLACE INTO settings VALUES(?,?)',(key,json.dumps(val)))
def mail_settings(c):
    return dict(MAIL,**setting(c,'mail',{}))
def validate_mail(d,old):
    old=dict(MAIL,**old)
    m={k:d.get(k,old[k]) for k in MAIL}
    if not m['password']: m['password']=old['password']
    if d.get('clear_password') is True: m['password']=''
    if type(m['port'])!=int or not 1<=m['port']<=65535 or m['security'] not in ('starttls','ssl') or m['interval'] not in ('daily','weekly','monthly') or m['format'] not in ('csv','xlsx','pdf') or any(type(m[k]) is not bool for k in ('auto','sale_notify','sale_test')): raise ValueError('Ungültige Mail-Einstellungen')
    for k in ('host','username','password','sender','recipient','sale_recipient'):
        if not isinstance(m[k],str) or len(m[k])>512 or '\n' in m[k] or '\r' in m[k]: raise ValueError('Ungültiges Mail-Feld')
    for k in ('sender','recipient','sale_recipient'):
        if m[k] and ('@' not in m[k] or ',' in m[k] or ';' in m[k]): raise ValueError('Bitte einzelne E-Mail-Adresse eingeben')
    if m['auto'] and not all(m[k] for k in ('host','sender','recipient')): raise ValueError('SMTP und Empfänger zuerst einrichten')
    if m['sale_notify'] and (not m['host'] or not m['sender'] or not (m['sale_recipient'] or m['recipient'])): raise ValueError('SMTP und Empfänger für Verkaufsbenachrichtigungen einrichten')
    return m
def bounds(d):
    start=dt.date.fromisoformat(d['from']); end=dt.date.fromisoformat(d['to'])
    if end<start or (end-start).days>3660: raise ValueError('Ungültiger Zeitraum (maximal 10 Jahre)')
    return start,end
def report(c,d,show_cost=True):
    start,end=bounds(d)
    if type(d.get('test',False))!=bool: raise ValueError('Ungültiger Modus')
    utc=lambda day: dt.datetime.combine(day,dt.time.min,TZ).astimezone(dt.timezone.utc).strftime('%Y-%m-%d %H:%M:%S')
    rows=[dict(r) for r in c.execute('SELECT * FROM sales WHERE test=? AND created>=? AND created<? ORDER BY created,token',(int(d.get('test',False)),utc(start),utc(end+dt.timedelta(days=1))))]
    for r in rows:
        r['created']=dt.datetime.fromisoformat(r['created']).replace(tzinfo=dt.timezone.utc).astimezone(TZ).strftime('%Y-%m-%d %H:%M:%S')
        if not show_cost:r.pop('cost',None)
    ok=[r for r in rows if r['paid'] or r['status'] in ('Testverkauf abgeschlossen','Verkauf abgeschlossen')]
    daily={}
    for r in ok: daily[r['created'][:10]]=daily.get(r['created'][:10],0)+r['cents']
    costs=sum(r['cost'] for r in ok) if show_cost and all(r.get('cost') is not None for r in ok) else None
    fees=sum(r['fee'] for r in ok) if all(r.get('fee') is not None for r in ok) else None
    total=sum(r['cents'] for r in ok)
    return dict(rows=rows,count=len(ok),total=total,cost=costs,fees=fees,gross=total-costs if costs is not None else None,daily=daily,test=d.get('test',False),start=str(start),end=str(end))
def dashboard_report(c,today,test,show_cost):
    period={'from':str(today.replace(day=1)),'to':str(today),'test':test}
    dashboard=report(c,period,show_cost)
    dashboard.pop('rows',None)
    week=report(c,{'from':str(today-dt.timedelta(days=6)),'to':str(today),'test':test},False)
    dashboard['week']={str(today-dt.timedelta(days=i)):week['daily'].get(str(today-dt.timedelta(days=i)),0) for i in range(6,-1,-1)}
    day=report(c,{'from':str(today),'to':str(today),'test':test},show_cost)
    dashboard['today_count']=day['count']
    if show_cost:
        dashboard['today_gross']=day['gross']
    else:
        dashboard.pop('cost',None)
        dashboard.pop('gross',None)
    return dashboard
def matrix(r,show_cost=True):
    def eur(n): return '' if n is None else format(n/100,'.2f').replace('.',',')
    head=['Verkaufstag','Produkt','Kategorie','Verkauf EUR','Uhrzeit','Fach','Status','Modus','Gebühr EUR','Transaktion','Zahlungsreferenz']
    if show_cost: head+=['Einkauf EUR','Rohertrag EUR']
    out=[head]
    for x in r['rows']:
        row=[x['created'][:10],x['name'],x.get('category') or 'Nicht erfasst',eur(x['cents']),x['created'][11:],str(x['slot']),x['status'],'TEST' if r['test'] else 'REAL',eur(x['fee']),x['token'],x['payment_ref'] or '']
        if show_cost: row += [eur(x.get('cost')),eur(x['cents']-x['cost']) if x.get('cost') is not None else '']
        out.append(row)
    return out
def safe_cell(s):
    s=str(s)
    return "'"+s if s.lstrip().startswith(('=','+','-','@')) else s
def export(r,fmt,show_cost=True):
    rows=matrix(r,show_cost)
    name='WeinXpress-'+('TEST-' if r['test'] else '')+r['start']+'-'+r['end']+'.'+fmt
    if fmt=='csv':
        b=io.StringIO();csv.writer(b,delimiter=';').writerows([[safe_cell(x) for x in row] for row in rows]);return name,'text/csv; charset=utf-8',b.getvalue().encode('utf-8-sig')
    if fmt=='xlsx':
        b=io.BytesIO()
        with zipfile.ZipFile(b,'w',zipfile.ZIP_DEFLATED) as z:
            z.writestr('[Content_Types].xml','<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/></Types>')
            z.writestr('_rels/.rels','<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>')
            z.writestr('xl/workbook.xml','<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="Abrechnung" sheetId="1" r:id="rId1"/></sheets></workbook>')
            z.writestr('xl/_rels/workbook.xml.rels','<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/></Relationships>')
            def cell(x,j,i):
                x=''.join(ch for ch in str(x) if ord(ch)>=32 or ch in '\t\n\r')
                return '<c r="'+chr(65+j)+str(i)+'" t="inlineStr"><is><t xml:space="preserve">'+escape(x)+'</t></is></c>'
            z.writestr('xl/worksheets/sheet1.xml','<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>'+''.join('<row r="'+str(i)+'">'+''.join(cell(x,j,i) for j,x in enumerate(row))+'</row>' for i,row in enumerate(rows,1))+'</sheetData></worksheet>')
        return name,'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',b.getvalue()
    if fmt=='pdf':
        return name,'application/pdf',report_pdf.render(r)
    raise ValueError('Unbekanntes Dateiformat')
def send(m,recipient,attachment=None,*,subject=None,body=None):
    if not m['host'] or not m['sender'] or not recipient or '@' not in recipient or any(x in recipient for x in ('\r','\n',',',';')):raise ValueError('SMTP und gültige Empfängeradresse erforderlich')
    msg=EmailMessage();msg['From']=m['sender'];msg['To']=recipient;msg['Subject']=subject if subject is not None else ('WeinXpress Abrechnung' if attachment else 'WeinXpress Test-E-Mail');msg.set_content(body if body is not None else ('Die angeforderte Abrechnung ist beigefügt.' if attachment else 'SMTP-Verbindung erfolgreich.'))
    if attachment:
        name,ctype,data=attachment;major,minor=ctype.split(';')[0].split('/');msg.add_attachment(data,maintype=major,subtype=minor,filename=name)
    ctx=ssl.create_default_context()
    with (smtplib.SMTP_SSL(m['host'],m['port'],timeout=15,context=ctx) if m['security']=='ssl' else smtplib.SMTP(m['host'],m['port'],timeout=15)) as smtp:
        if m['security']=='starttls':smtp.starttls(context=ctx)
        if m['username']:smtp.login(m['username'],m['password'])
        refused=smtp.send_message(msg)
        if refused: raise smtplib.SMTPRecipientsRefused(refused)
def previous_period(interval):
    today=dt.datetime.now(TZ).date()
    if interval=='daily':start=end=today-dt.timedelta(days=1)
    elif interval=='weekly':end=today-dt.timedelta(days=today.weekday()+1);start=end-dt.timedelta(days=6)
    else:end=today.replace(day=1)-dt.timedelta(days=1);start=end.replace(day=1)
    return dict(**{'from':str(start),'to':str(end)},test=False)
def scheduler(db,stop):
    while not stop.wait(30):
        try:
            with db() as c:
                m=mail_settings(c)
                if not m['auto']:continue
                d=previous_period(m['interval']);key=m['interval']+':'+d['to']
                if setting(c,'mail_last','')==key:continue
                # only send completed periods; first activation sends last completed period
                attachment=export(report(c,d),m['format'])
            send(m,m['recipient'],attachment)
            with db() as c:put(c,'mail_last',key);c.execute('INSERT INTO events(slot,message) VALUES(0,?)',('Automatische Abrechnung versendet: '+key,))
        except Exception as e:
            print('Automatische Abrechnung fehlgeschlagen:',type(e).__name__,flush=True)
            if stop.wait(600):break


def queue_sale_mail(c,token):
    """Call inside the transaction that records the sale; no SMTP here."""
    m=mail_settings(c)
    if not m['sale_notify']:return
    row=c.execute('SELECT test,paid,status FROM sales WHERE token=?',(token,)).fetchone()
    if not row or (row['test'] and not m['sale_test']):return
    if not row['paid'] and row['status']!='Testverkauf abgeschlossen':return
    c.execute('INSERT OR IGNORE INTO sale_mail_queue(token) VALUES(?)',(token,))

def sale_mail_content(c,row):
    def euro(n):
        return 'nicht erfasst' if n is None else f'{n/100:,.2f}'.replace(',','X').replace('.',',').replace('X','.')+' €'
    when=dt.datetime.fromisoformat(row['created']).replace(tzinfo=dt.timezone.utc).astimezone(TZ)
    day=str(when.date())
    daily=report(c,{'from':day,'to':day,'test':bool(row['test'])},True)
    is_test=bool(row['test'])
    subject='WeinXpress – '+('TESTVERKAUF' if is_test else 'Neuer Verkauf')+' – '+euro(row['cents'])
    status=row['status']
    headline=('Testverkauf erfasst.' if is_test else 'Zahlung bestätigt.') if status not in ('Testverkauf abgeschlossen','Verkauf abgeschlossen') else ('Testverkauf abgeschlossen.' if is_test else 'Ein Produkt wurde erfolgreich verkauft.')
    body='\n'.join([
        'WeinXpress – '+('Testverkauf' if is_test else 'Neuer Verkauf'), '',headline,'',
        'Datum: '+when.strftime('%d.%m.%Y'),'Uhrzeit: '+when.strftime('%H:%M')+' Uhr',
        'Fach: '+str(row['slot']).zfill(2),'Produkt: '+row['name'],'Kategorie: '+(row['category'] or 'Nicht erfasst'),
        'Verkaufspreis: '+euro(row['cents']),'Einkaufspreis: '+euro(row['cost']),
        'Rohertrag: '+euro(row['cents']-row['cost'] if row['cost'] is not None else None),
        'Status: '+status,'',
        ('Tagesübersicht (Testverkäufe)' if is_test else 'Tagesübersicht (Echtverkäufe)'),
        'Tageseinnahmen: '+euro(daily['total']),'Tagesgewinn (Rohertrag): '+euro(daily['gross']),
        'Stand: Versandzeitpunkt, bezogen auf den Verkaufstag. Vor weiteren Kosten und Steuern.','',
        'Automatische Benachrichtigung von WeinXpress'])
    return subject,body

def sale_mail_once(db):
    """Single worker, durable queue. Never holds a DB transaction during SMTP."""
    now=int(dt.datetime.now(dt.timezone.utc).timestamp())
    with db() as c:
        m=mail_settings(c)
        if not m['sale_notify']:return False
        # A paid sale with a running door job waits for the final status.
        row=c.execute("""SELECT s.*, q.attempts FROM sale_mail_queue q JOIN sales s ON s.token=q.token
                         WHERE q.state='pending' AND q.next_try<=? AND s.status NOT IN ('Vorbereitung','Entriegelung läuft')
                         ORDER BY q.next_try,s.created,s.token LIMIT 1""",(now,)).fetchone()
        if row is None:return False
        token=row['token']
        if row['test'] and not m['sale_test']:
            c.execute("UPDATE sale_mail_queue SET state='cancelled' WHERE token=?",(token,));return True
        recipient=m['sale_recipient'] or m['recipient']
        subject,body=sale_mail_content(c,row)
        slot=row['slot']; attempts=row['attempts']
    try:
        send(m,recipient,subject=subject,body=body)
    except Exception as exc:
        # Keep the transaction independent of delivery; retry later.
        with db() as c:
            c.execute("UPDATE sale_mail_queue SET attempts=attempts+1,next_try=? WHERE token=? AND state='pending'",(now+min(600,60*2**min(attempts,4)),token))
            if attempts==0:c.execute('INSERT INTO events(slot,message) VALUES(?,?)',(slot,'Verkaufs-E-Mail fehlgeschlagen – erneuter Versuch folgt'))
        print('Verkaufs-E-Mail fehlgeschlagen:',type(exc).__name__,flush=True)
    else:
        with db() as c:
            c.execute("UPDATE sale_mail_queue SET state='sent' WHERE token=?",(token,))
            c.execute('INSERT INTO events(slot,message) VALUES(?,?)',(slot,'Verkaufs-E-Mail versendet'))
    return True

def sale_mail_worker(db,stop):
    while not stop.is_set():
        try:
            if sale_mail_once(db):
                if stop.wait(.2):break
                continue
        except Exception as exc:
            print('Verkaufsbenachrichtigung:',type(exc).__name__,flush=True)
        if stop.wait(3):break

def save_mail_settings(c,d):
    m=validate_mail(d,mail_settings(c))
    put(c,'mail',m)
    # Disabling notifications discards outstanding unsent messages; never backfill.
    if not m['sale_notify']:
        c.execute("UPDATE sale_mail_queue SET state='cancelled' WHERE state='pending'")
    elif not m['sale_test']:
        c.execute("UPDATE sale_mail_queue SET state='cancelled' WHERE state='pending' AND token IN (SELECT token FROM sales WHERE test=1)")
