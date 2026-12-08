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
    for table,col,decl in [('accounts','permissions','TEXT'),('products','cost','INTEGER'),('sales','cost','INTEGER'),('sales','test','INTEGER NOT NULL DEFAULT 1'),('sales','fee','INTEGER'),('sales','payment_ref','TEXT'),('sales','category','TEXT'),('sales','paid','INTEGER NOT NULL DEFAULT 0')]:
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
    ok=[r for r in rows if r['paid'] or r['status'] in ('Testverkauf abgeschlossen','Verkauf abgeschlossen')]
    daily={}
    for r in ok: daily[r['created'][:10]]=daily.get(r['created'][:10],0)+r['cents']
    costs=sum(r['cost'] for r in ok) if show_cost and all(r.get('cost') is not None for r in ok) else None
    fees=sum(r['fee'] for r in ok) if all(r.get('fee') is not None for r in ok) else None
    total=sum(r['cents'] for r in ok)
    return dict(rows=rows,count=len(ok),total=total,cost=costs,fees=fees,gross=total-costs if costs is not None else None,daily=daily,test=d.get('test',False),start=str(start),end=str(end))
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
        def euro(n):return '–' if n is None else f'{n/100:,.2f}'.replace(',','X').replace('.',',').replace('X','.')+' EUR'
        def counted(x):return x.get('paid') or x['status'] in ('Testverkauf abgeschlossen','Verkauf abgeschlossen')
        objs=[b'',b'',b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>',b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>']; pages=[]; commands=[]; y=0
        def rect(x,y,w,h,color):commands.append(f'{color} rg {x} {y} {w} {h} re f')
        def txt(x,y,text,size=10,bold=False,color='0.19 0.14 0.16'):
            v=str(text).encode('cp1252','replace').replace(b'\\',b'\\\\').replace(b'(',b'\\(').replace(b')',b'\\)').replace(b'\n',b' ').replace(b'\r',b' ')
            commands.append(f'{color} rg BT /F{2 if bold else 1} {size} Tf {x} {y} Td '.encode()+b'('+v+b') Tj ET')
        def finish():
            rect(35,42,525,1,'0.8 0.76 0.77');txt(35,27,'WeinXpress | Automatisch erstellter Bericht',8);txt(505,27,'Seite '+str(len(pages)+1),8)
            stream=b'\n'.join(x.encode() if isinstance(x,str) else x for x in commands)
            si=len(objs)+1;objs.append(b'<< /Length '+str(len(stream)).encode()+b' >>\nstream\n'+stream+b'\nendstream');pi=len(objs)+1;pages.append(pi);objs.append(f'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> /Contents {si} 0 R >>'.encode());commands.clear()
        def header(first=False):
            nonlocal y
            rect(0,760,595,82,'0.408 0.157 0.243');txt(35,801,'WeinXpress',27,True,'1 1 1');txt(36,780,'VINOTHEK  |  24/7',11,False,'1 1 1')
            txt(35,730,'TESTABRECHNUNG' if r['test'] else 'Verkaufsabrechnung',20,True);txt(35,710,r['start']+' bis '+r['end'],11)
            y=680
            if first:
                cards=[('Umsatz',euro(r['total'])),('Verkäufe',r['count']),('Wareneinsatz',euro(r['cost']))] if show_cost else [('Umsatz',euro(r['total'])),('Verkäufe',r['count'])]
                for i,(k,v) in enumerate(cards):rect(35+i*177,620,165,65,'0.96 0.93 0.92');txt(45+i*177,663,k,10);txt(45+i*177,638,v,16,True)
                if show_cost:txt(35,598,'Rohertrag: '+euro(r['gross'])+'   |   Gebühren: '+euro(r['fees'])+'   |   Nach Gebühren: '+euro(r['gross']-r['fees'] if r['gross'] is not None and r['fees'] is not None else None),10)
                y=575
            rect(35,y-24,525,24,'0.408 0.157 0.243')
            for x,label in [(42,'Produkt'),(260,'Kategorie'),(375,'Verkauf')]+([(440,'Einkauf'),(505,'Ertrag')] if show_cost else []):txt(x,y-16,label,9,True,'1 1 1')
            y-=32
        def room(n):
            if y-n<65:finish();header()
        header(True)
        groups={}
        for x in r['rows']:groups.setdefault(x['created'][:10],[]).append(x)
        for day,items in groups.items():
            room(45);rect(35,y-20,525,20,'0.92 0.87 0.89');txt(42,y-14,day[8:10]+'.'+day[5:7]+'.'+day[:4],11,True);y-=25
            total=0; costs=[]
            for j,x in enumerate(items):
                room(40)
                if j%2==0:rect(35,y-18,525,18,'0.98 0.97 0.96')
                txt(42,y-12,x['name'][:38],9);txt(260,y-12,(x.get('category') or 'Nicht erfasst')[:20],9);txt(375,y-12,euro(x['cents']),9)
                if show_cost:txt(440,y-12,euro(x.get('cost')),9);txt(505,y-12,euro(x['cents']-x['cost'] if x.get('cost') is not None else None),9)
                y-=20
                if counted(x):total+=x['cents'];costs.append(x.get('cost'))
                if x['status'] not in ('Testverkauf abgeschlossen','Verkauf abgeschlossen'):
                    room(16);txt(42,y-10,x['status'][:88],8);y-=14
            room(25);rect(35,y-19,525,19,'0.94 0.91 0.92');txt(42,y-13,'Tagessumme',10,True);txt(375,y-13,euro(total),9,True)
            if show_cost:
                cost=sum(costs) if all(v is not None for v in costs) else None;txt(440,y-13,euro(cost),9,True);txt(505,y-13,euro(total-cost if cost is not None else None),9,True)
            y-=30
        room(42);rect(35,y-28,525,28,'0.408 0.157 0.243');txt(45,y-18,'Gesamtumsatz',12,True,'1 1 1');txt(375,y-18,euro(r['total']),12,True,'1 1 1');y-=38
        finish()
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
