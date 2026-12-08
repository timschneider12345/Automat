"""V2.5 reporting, permissions and mail. No payment provider integration."""
import csv, io, json, zipfile, smtplib, ssl, threading, datetime as dt
from email.message import EmailMessage
from xml.sax.saxutils import escape
from zoneinfo import ZoneInfo
TZ=ZoneInfo('Europe/Berlin')
GROUPS={'Fächer':{'slots':'Fächer anzeigen','refill':'Nachfüllen','open':'Verkaufsfächer öffnen','assign':'Fach / Produktzuordnung bearbeiten','tech':'Technikfach öffnen'},'Produkte':{'products':'Produkte anzeigen','edit':'Produkte bearbeiten','create':'Produkte erstellen','delete':'Produkte löschen','price':'Verkaufspreise ändern','cost':'Einkaufspreise einsehen und ändern'},'Buchhaltung':{'stats':'Statistiken einsehen','export':'Abrechnungen herunterladen','email':'Abrechnungen senden'},'Sonstiges':{'test':'Testbetrieb umschalten','ads':'Werbung verwalten','logs':'Protokoll einsehen'}}
RIGHTS={k for group in GROUPS.values() for k in group}
DEFAULT=['slots','refill','open','assign','products','edit','create','price']
MAIL={'host':'','port':587,'security':'starttls','username':'','password':'','sender':'','recipient':'','auto':False,'interval':'monthly','format':'csv'}
def can(user,key):
    return user['role']=='admin' or key in user.get('rights',[])
def rights(c,name):
    row=c.execute('SELECT permissions FROM accounts WHERE name=?',(name,)).fetchone()
    return json.loads(row[0]) if row and row[0] is not None else DEFAULT[:]
def migrate(c):
    for table,col,decl in [('accounts','permissions','TEXT'),('products','cost','INTEGER'),('sales','cost','INTEGER'),('sales','test','INTEGER NOT NULL DEFAULT 1'),('sales','fee','INTEGER'),('sales','payment_ref','TEXT')]:
        if col not in [r[1] for r in c.execute('PRAGMA table_info('+table+')')]:
            c.execute('ALTER TABLE '+table+' ADD COLUMN '+col+' '+decl)
def setting(c,key,default):
    r=c.execute('SELECT value FROM settings WHERE key=?',(key,)).fetchone()
    return json.loads(r[0]) if r else default
def put(c,key,val):
    c.execute('INSERT OR REPLACE INTO settings VALUES(?,?)',(key,json.dumps(val)))
def mail_settings(c):
    return dict(MAIL,**setting(c,'mail',{}))
def validate_mail(d,old):
    m={k:d.get(k,old[k]) for k in MAIL}
    if not m['password']: m['password']=old['password']
    if d.get('clear_password') is True: m['password']=''
    if type(m['port'])!=int or not 1<=m['port']<=65535 or m['security'] not in ('starttls','ssl') or m['interval'] not in ('daily','weekly','monthly') or m['format'] not in ('csv','xlsx','pdf') or type(m['auto'])!=bool: raise ValueError('Ungültige Mail-Einstellungen')
    for k in ('host','username','password','sender','recipient'):
        if not isinstance(m[k],str) or len(m[k])>512 or '\n' in m[k] or '\r' in m[k]: raise ValueError('Ungültiges Mail-Feld')
    for k in ('sender','recipient'):
        if m[k] and ('@' not in m[k] or ',' in m[k] or ';' in m[k]): raise ValueError('Bitte einzelne E-Mail-Adresse eingeben')
    if m['auto'] and not all(m[k] for k in ('host','sender','recipient')): raise ValueError('SMTP und Empfänger zuerst einrichten')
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
    ok=[r for r in rows if r['status'] in ('Testverkauf abgeschlossen','Verkauf abgeschlossen')]
    daily={}
    for r in ok: daily[r['created'][:10]]=daily.get(r['created'][:10],0)+r['cents']
    costs=sum(r['cost'] for r in ok) if show_cost and all(r.get('cost') is not None for r in ok) else None
    fees=sum(r['fee'] for r in ok) if all(r.get('fee') is not None for r in ok) else None
    total=sum(r['cents'] for r in ok)
    return dict(rows=rows,count=len(ok),total=total,cost=costs,fees=fees,gross=total-costs if costs is not None else None,daily=daily,test=d.get('test',False),start=str(start),end=str(end))
def matrix(r,show_cost=True):
    def eur(n): return '' if n is None else format(n/100,'.2f').replace('.',',')
    head=['Transaktion','Datum (DE)','Fach','Produkt','Betrag EUR','Status','Modus','Gebühr EUR','Zahlungsreferenz']
    if show_cost: head+=['Einkauf EUR','Rohertrag EUR']
    out=[head]
    for x in r['rows']:
        row=[x['token'],x['created'],str(x['slot']),x['name'],eur(x['cents']),x['status'],'TEST' if r['test'] else 'REAL',eur(x['fee']),x['payment_ref'] or '']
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
        lines=['WeinXpress | '+('TESTABRECHNUNG' if r['test'] else 'Abrechnung'),r['start']+' bis '+r['end'],'Abgeschlossene Verkäufe: '+str(r['count'])+' | Umsatz: '+format(r['total']/100,'.2f')+' EUR','Gebühren: '+(str(r['fees']/100)+' EUR' if r['fees'] is not None else 'nicht erfasst')]
        if show_cost: lines+=['Rohertrag: '+(str(r['gross']/100)+' EUR' if r['gross'] is not None else 'nicht erfasst')]
        lines+=[''] 
        for row in rows[1:]:
            import textwrap
            for part in (' | '.join(row[:5]),' | '.join(row[5:])):
                lines+=textwrap.wrap(part,100,break_long_words=True)
            lines+=['']
        objs=[b'',b'',b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>']; pages=[]
        for i in range(0,len(lines),45):
            stream=b'BT /F1 10 Tf 14 TL 35 800 Td\n'
            for line in lines[i:i+45]:
                v=line.encode('cp1252','replace').replace(b'\\',b'\\\\').replace(b'(',b'\\(').replace(b')',b'\\)')
                stream+=b'('+v+b') Tj T*\n'
            stream+=b'ET'; si=len(objs)+1;objs.append(b'<< /Length '+str(len(stream)).encode()+b' >>\nstream\n'+stream+b'\nendstream');pi=len(objs)+1;pages.append(pi);objs.append(f'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 3 0 R >> >> /Contents {si} 0 R >>'.encode())
        objs[0]=b'<< /Type /Catalog /Pages 2 0 R >>';objs[1]=('<< /Type /Pages /Count '+str(len(pages))+' /Kids ['+' '.join(str(p)+' 0 R' for p in pages)+'] >>').encode();out=b'%PDF-1.4\n';offsets=[0]
        for i,obj in enumerate(objs,1):offsets.append(len(out));out+=str(i).encode()+b' 0 obj\n'+obj+b'\nendobj\n'
        pos=len(out);out+=b'xref\n0 '+str(len(offsets)).encode()+b'\n0000000000 65535 f \n'+b''.join(f'{o:010d} 00000 n \n'.encode() for o in offsets[1:])+f'trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{pos}\n%%EOF\n'.encode()
        return name,'application/pdf',out
    raise ValueError('Unbekanntes Dateiformat')
def send(m,recipient,attachment=None):
    if not m['host'] or not m['sender'] or not recipient or '@' not in recipient or any(x in recipient for x in ('\r','\n',',',';')):raise ValueError('SMTP und gültige Empfängeradresse erforderlich')
    msg=EmailMessage();msg['From']=m['sender'];msg['To']=recipient;msg['Subject']='WeinXpress Abrechnung' if attachment else 'WeinXpress Test-E-Mail';msg.set_content('Die angeforderte Abrechnung ist beigefügt.' if attachment else 'SMTP-Verbindung erfolgreich.')
    if attachment:
        name,ctype,data=attachment;major,minor=ctype.split(';')[0].split('/');msg.add_attachment(data,maintype=major,subtype=minor,filename=name)
    ctx=ssl.create_default_context()
    with (smtplib.SMTP_SSL(m['host'],m['port'],timeout=15,context=ctx) if m['security']=='ssl' else smtplib.SMTP(m['host'],m['port'],timeout=15)) as smtp:
        if m['security']=='starttls':smtp.starttls(context=ctx)
        if m['username']:smtp.login(m['username'],m['password'])
        smtp.send_message(msg)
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
