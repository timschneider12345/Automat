"""Independent lighting output and persistent product categories."""
import datetime as dt
import re
from zoneinfo import ZoneInfo
TZ=ZoneInfo('Europe/Berlin')
DEFAULT={'enabled':False,'pin':None,'active_low':True,'mode':'off','start':'17:00','end':'07:00','after':120}
def normalize_light(d):
    if not isinstance(d,dict):raise ValueError('Ungültige Lichtkonfiguration')
    m=dict(DEFAULT,**{k:d[k] for k in DEFAULT if k in d})
    if type(m['enabled']) is not bool or type(m['active_low']) is not bool:raise ValueError('Ungültiger Schalter')
    if m['pin'] is not None and (type(m['pin']) is not int or not 2<=m['pin']<=27):raise ValueError('Licht-GPIO: BCM 2 bis 27')
    if m['enabled'] and m['pin'] is None:raise ValueError('Licht-GPIO zuweisen')
    if m['mode'] not in ('off','on','timer','auto'):raise ValueError('Ungültige Lichtbetriebsart')
    for k in ('start','end'):
        if not isinstance(m[k],str) or not re.fullmatch(r'(?:[01][0-9]|2[0-3]):[0-5][0-9]',m[k]):raise ValueError('Uhrzeit HH:MM eingeben')
    if m['start']==m['end'] and m['mode']=='timer':raise ValueError('Ein- und Ausschaltzeit müssen verschieden sein')
    if type(m['after']) is not int or not 1<=m['after']<=86400:raise ValueError('Nachleuchtzeit: 1 bis 86400 Sekunden')
    return m
def check_pin(m,pins):
    if m['pin'] is not None and m['pin'] in pins:raise ValueError('Licht-GPIO doppelt belegt: '+str(m['pin']))
def desired(m,wall,monotonic,last_activity,busy=False):
    if not m['enabled']:return False
    mode=m['mode']
    if mode=='on':return True
    if mode=='off':return False
    if mode=='auto':return busy or (last_activity is not None and 0<=monotonic-last_activity<m['after'])
    now=wall.astimezone(TZ).strftime('%H:%M');start=m['start'];end=m['end']
    return start<=now<end if start<end else now>=start or now<end
def category_name(name):
    if not isinstance(name,str):raise ValueError('Kategoriename eingeben')
    name=name.strip()
    if not name or len(name)>60 or any(ord(x)<32 for x in name):raise ValueError('Kategoriename: 1 bis 60 Zeichen')
    return name
def migrate_categories(c):
    c.execute('CREATE TABLE IF NOT EXISTS categories(name TEXT PRIMARY KEY NOT NULL)')
    c.execute("UPDATE products SET category='Ohne Kategorie' WHERE trim(category)=''")
    c.execute('INSERT OR IGNORE INTO categories(name) SELECT DISTINCT category FROM products')
def categories(c):
    return [r[0] for r in c.execute('SELECT name FROM categories ORDER BY name COLLATE NOCASE')]
def category_create(c,name):
    name=category_name(name)
    if any(n.casefold()==name.casefold() for n in categories(c)):raise ValueError('Kategorie existiert bereits')
    c.execute('INSERT INTO categories(name) VALUES(?)',(name,))
def category_rename(c,old,new):
    new=category_name(new)
    if old not in categories(c):raise ValueError('Kategorie nicht gefunden')
    if old==new:return
    if any(n!=old and n.casefold()==new.casefold() for n in categories(c)):raise ValueError('Kategorie existiert bereits')
    c.execute('UPDATE categories SET name=? WHERE name=?',(new,old))
    c.execute('UPDATE products SET category=? WHERE category=?',(new,old))
def category_delete(c,name):
    if name not in categories(c):raise ValueError('Kategorie nicht gefunden')
    if c.execute('SELECT 1 FROM products WHERE category=? LIMIT 1',(name,)).fetchone():raise ValueError('Kategorie enthält noch Produkte. Zuerst verschieben.')
    c.execute('DELETE FROM categories WHERE name=?',(name,))
