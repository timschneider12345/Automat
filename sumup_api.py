"""Official SumUp Solo Cloud API, server-side only."""
import json, urllib.request, urllib.error, urllib.parse
from decimal import Decimal
import extras
DEFAULT={'merchant':'','api_key':'','app_id':'','affiliate_key':'','reader':'','name':'WeinXpress 01','sandbox':True}
class APIError(ValueError):
    def __init__(self,status): self.status=status; super().__init__('SumUp API: '+str(status))
def config(c):return dict(DEFAULT,**extras.setting(c,'sumup',{}))
def public(c):
    m=config(c);m['configured']=bool(m['api_key'] and m['merchant']);m['affiliate_configured']=bool(m['affiliate_key']);m.pop('api_key');m.pop('affiliate_key');return m
def save(c,d):
    old=config(c);m=old.copy()
    for k in ('merchant','api_key','app_id','affiliate_key','name'):
        v=d.get(k,old[k])
        if not isinstance(v,str) or len(v)>512 or any(x in v for x in '\r\n'):raise ValueError('Ungültige Zugangsdaten')
        m[k]=v.strip() if v or k not in ('api_key','affiliate_key') else old[k]
    if type(d.get('sandbox'))!=bool:raise ValueError('Umgebung auswählen')
    m['sandbox']=d['sandbox']
    # SumUp uses the same API host for sandbox and live; the account/key determines environment.
    if m['api_key'].startswith('sup_sk_test_') and not m['sandbox']:raise ValueError('Test-Key nur im Sandbox-Modus')
    if m['api_key'].startswith('sup_sk_live_') and m['sandbox']:raise ValueError('Live-Key nicht im Sandbox-Modus')
    if m['sandbox'] and m['api_key'] and not m['api_key'].startswith('sup_sk_test_'):raise ValueError('Sandbox benötigt einen sup_sk_test_ API-Key')
    if m['api_key'] and not m['api_key'].startswith('sup_sk_'):raise ValueError('Geheimen SumUp API-Key (sup_sk_) verwenden')
    if any(m[k]!=old[k] for k in ('merchant','api_key','sandbox')):m['reader']=''
    extras.put(c,'sumup',m)
def q(v):return urllib.parse.quote(str(v),safe='')
def call(m,method,path,body=None):
    if not m['merchant'] or not m['api_key']:raise ValueError('SumUp nicht konfiguriert')
    req=urllib.request.Request('https://api.sumup.com'+path,data=json.dumps(body).encode() if body is not None else None,headers={'Authorization':'Bearer '+m['api_key'],'Content-Type':'application/json','Accept':'application/json'},method=method)
    try:
        with urllib.request.urlopen(req,timeout=8) as r:
            raw=r.read(1024*1024);return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as e:raise APIError(e.code) from None
    except (OSError,ValueError):raise APIError('Verbindung unklar') from None
def readers(m):return '/v0.1/merchants/'+q(m['merchant'])+'/readers'
def reader(m):
    if not m['reader']:raise ValueError('Zahlungsterminal nicht verbunden')
    return readers(m)+'/'+q(m['reader'])
def pair(c,code):
    m=config(c)
    if m['reader']:raise ValueError('Vorhandenes Terminal zuerst trennen')
    if not isinstance(code,str) or not code.strip() or len(code)>64:raise ValueError('Kopplungscode fehlt')
    r=call(m,'POST',readers(m),{'pairing_code':code.strip(),'name':m['name']})
    m['reader']=r['id'];extras.put(c,'sumup',m);return public(c)
def start(m,amount,token):
    if not m['app_id'] or not m['affiliate_key']:raise ValueError('Affiliate-Zugang fehlt')
    r=call(m,'POST',reader(m)+'/checkout',{'total_amount':{'currency':'EUR','minor_unit':2,'value':amount},'affiliate':{'app_id':m['app_id'],'key':m['affiliate_key'],'foreign_transaction_id':token}})
    return r['data']['client_transaction_id']
def transaction(m,client,token):
    query={'client_transaction_id':client} if client else {'foreign_transaction_id':token}
    try:return call(m,'GET','/v2.1/merchants/'+q(m['merchant'])+'/transactions?'+urllib.parse.urlencode(query))
    except APIError as e:
        if e.status==404:return None
        raise
def verified(m,t,cents):
    return t.get('status')=='SUCCESSFUL' and t.get('merchant_code')==m['merchant'] and t.get('currency')=='EUR' and Decimal(str(t.get('amount')))*100==cents and bool(t.get('id')) and t.get('payment_type')=='POS'
def pending(c):return extras.setting(c,'payment_pending',None)
def set_pending(c,p):extras.put(c,'payment_pending',p);c.commit()
