"""Local advertising video storage; all mutations run under server.LOCK."""
import base64
import binascii
import json
import os
import re
import secrets
import time
from pathlib import Path

ROOT=Path(__file__).resolve().parent/'advertising'
META=ROOT/'settings.json'
LIMIT=50*1024*1024
CHUNK=128*1024
UPLOADS={}
TYPES={'mp4':'video/mp4','webm':'video/webm'}

def config():
    if not META.exists(): return {'enabled':False,'name':'','size':0,'version':'','format':''}
    return json.loads(META.read_text(encoding='utf-8'))

def write_config(data):
    ROOT.mkdir(mode=0o700,parents=True,exist_ok=True)
    tmp=ROOT/'.settings.tmp'
    tmp.write_text(json.dumps(data,ensure_ascii=False),encoding='utf-8')
    os.replace(tmp,META)

def path_for(meta):
    if not re.fullmatch(r'[0-9a-f]{32}',meta.get('version','')) or meta.get('format') not in TYPES: return None
    return ROOT/(meta['version']+'.'+meta['format'])

def status():
    m=config(); p=path_for(m)
    return dict(m,available=bool(p and p.is_file()),max_bytes=LIMIT,idle_seconds=60)

def cleanup():
    ROOT.mkdir(mode=0o700,parents=True,exist_ok=True)
    keep=path_for(config()); now=time.time()
    for p in ROOT.iterdir():
        if p==keep: continue
        if p.suffix in ('.mp4','.webm','.part') and now-p.stat().st_mtime>3600:
            try: p.unlink()
            except FileNotFoundError: pass
    for key,u in list(UPLOADS.items()):
        if now-u['updated']>3600: UPLOADS.pop(key,None)

def begin(data,owner):
    cleanup()
    name=data.get('name',''); size=data.get('size')
    if not isinstance(name,str) or not name or len(name)>200 or any(ord(x)<32 for x in name): raise ValueError('Ungültiger Dateiname')
    name=name.replace('\\','/').rsplit('/',1)[-1]
    ext=name.rsplit('.',1)[-1].lower()
    if ext not in TYPES: raise ValueError('Nur MP4 oder WebM sind erlaubt')
    if type(size)!=int or not 1<=size<=LIMIT: raise ValueError('Maximal 50 MiB pro Video')
    if len(UPLOADS)>=2: raise ValueError('Es laufen bereits zwei Uploads. Bitte zuerst abschließen oder abbrechen.')
    token=secrets.token_hex(16); p=ROOT/(token+'.part')
    with p.open('xb'): pass
    UPLOADS[token]={'name':name,'size':size,'format':ext,'owner':owner,'offset':0,'updated':time.time(),'path':p}
    return {'upload':token,'chunk_bytes':CHUNK}

def upload(data,owner):
    key=data.get('upload')
    if not isinstance(key,str) or key not in UPLOADS or UPLOADS[key]['owner']!=owner: raise ValueError('Upload abgelaufen oder unbekannt')
    return key,UPLOADS[key]

def chunk(data,owner):
    key,u=upload(data,owner)
    offset=data.get('offset')
    if type(offset)!=int or offset!=u['offset']: raise ValueError('Upload-Reihenfolge ungültig')
    raw=data.get('data')
    if not isinstance(raw,str) or len(raw)>4*((CHUNK+2)//3): raise ValueError('Videoblock zu groß')
    try: b=base64.b64decode(raw,validate=True)
    except (ValueError,binascii.Error): raise ValueError('Videoblock ungültig')
    if not b or len(b)>CHUNK or offset+len(b)>u['size']: raise ValueError('Videoblock ungültig')
    # Reject mismatched containers early; decoding/codec compatibility is checked by Chromium.
    if offset==0:
        if u['format']=='mp4' and (len(b)<12 or b[4:8]!=b'ftyp'): raise ValueError('Keine unterstützte MP4-Datei')
        if u['format']=='webm' and not b.startswith(b'\x1a\x45\xdf\xa3'): raise ValueError('Keine unterstützte WebM-Datei')
    with u['path'].open('r+b') as f:
        f.seek(offset); f.write(b); f.truncate(offset+len(b))
    u['offset']+=len(b); u['updated']=time.time()
    return {'offset':u['offset']}

def finish(data,owner):
    key,u=upload(data,owner)
    if u['offset']!=u['size'] or u['path'].stat().st_size!=u['size']: raise ValueError('Upload noch nicht vollständig')
    old=config(); new={'enabled':old['enabled'],'name':u['name'],'size':u['size'],'format':u['format'],'version':key}
    dest=path_for(new)
    os.replace(u['path'],dest)
    try: write_config(new)
    except Exception:
        os.replace(dest,u['path']); raise
    UPLOADS.pop(key,None)
    prev=path_for(old)
    if prev and prev!=dest:
        try: prev.unlink()
        except OSError: pass
    return status()

def abort(data,owner):
    key,u=upload(data,owner)
    u['path'].unlink(missing_ok=True); UPLOADS.pop(key,None)
    return {'ok':True}

def enable(data):
    enabled=data.get('enabled')
    if type(enabled)!=bool: raise ValueError('Ungültiger Schalter')
    m=config()
    if enabled and not status()['available']: raise ValueError('Bitte zuerst ein Video hochladen')
    m['enabled']=enabled; write_config(m)
    return status()

def remove():
    old=config(); write_config({'enabled':False,'name':'','size':0,'version':'','format':''})
    p=path_for(old)
    if p:
        try: p.unlink()
        except OSError: pass
    return status()

def serve(handler):
    m=config(); p=path_for(m)
    if not p:
        handler.respond(404,{'error':'Kein Video vorhanden'}); return
    try: f=p.open('rb')
    except FileNotFoundError:
        handler.respond(404,{'error':'Kein Video vorhanden'}); return
    with f:
        size=os.fstat(f.fileno()).st_size
        start,end=0,size-1; code=200
        header=handler.headers.get('Range')
        if header:
            match=re.fullmatch(r'bytes=(\d*)-(\d*)',header.strip())
            if match:
                a,b=match.groups()
                if a:
                    start=int(a); end=min(int(b),size-1) if b else size-1
                elif b and int(b)>0:
                    start=max(0,size-int(b))
                else: start=size
            else: start=size
            if start>=size or start>end:
                handler.send_response(416); handler.send_header('Content-Range',f'bytes */{size}'); handler.send_header('Content-Length','0'); handler.end_headers(); return
            code=206
        handler.send_response(code)
        handler.send_header('Content-Type',TYPES[m['format']])
        handler.send_header('Content-Length',str(end-start+1))
        handler.send_header('Accept-Ranges','bytes')
        handler.send_header('Cache-Control','no-store')
        handler.send_header('X-Content-Type-Options','nosniff')
        if code==206: handler.send_header('Content-Range',f'bytes {start}-{end}/{size}')
        handler.end_headers()
        if handler.command=='HEAD': return
        f.seek(start); left=end-start+1
        try:
            while left:
                block=f.read(min(128*1024,left))
                if not block: break
                handler.wfile.write(block); left-=len(block)
        except (BrokenPipeError,ConnectionResetError): pass
