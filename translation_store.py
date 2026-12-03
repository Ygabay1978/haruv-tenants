"""Private, curated presentation translations. Never included in public static assets."""
import hashlib,re,time,json
from html.parser import HTMLParser

def normalize(value):
    return re.sub(r'[ \t]+',' ',str(value).replace('\xa0',' ').replace('\u200e','').replace('\u200f','')).strip()
def key(value):return hashlib.sha256(normalize(value).encode()).hexdigest()
def ensure(c):
    c.execute('CREATE TABLE IF NOT EXISTS portal_translations (source_hash TEXT PRIMARY KEY, source TEXT NOT NULL, en TEXT NOT NULL, ar TEXT NOT NULL, ru TEXT NOT NULL, updated_at INTEGER NOT NULL)')
class Texts(HTMLParser):
    def __init__(self):super().__init__();self.values=[]
    def handle_data(self,data):self.values.append(data)
def candidates(value):
    if isinstance(value,dict):
        for item in value.values():yield from candidates(item)
    elif isinstance(value,list):
        for item in value:yield from candidates(item)
    elif isinstance(value,str):
        yield normalize(value)
        if '<' in value and '>' in value:
            parser=Texts();parser.feed(value)
            for text in parser.values:yield normalize(text)
        for line in value.splitlines():yield normalize(line)
def scoped(c,payload):
    wanted={key(v):v for v in candidates(payload) if re.search('[א-ת]',v)}
    if not wanted:return payload
    # Only look up strings in the already authorized response. No apartment queries here.
    found={}
    try:
        digests=list(wanted)
        for offset in range(0,len(digests),300):
            batch=digests[offset:offset+300]
            rows=c.execute('SELECT source_hash,source,en,ar,ru FROM portal_translations WHERE source_hash IN ('+','.join('?' for _ in batch)+')',batch).fetchall()
            for row in rows:
                if normalize(row['source'])==wanted[row['source_hash']]:found[row['source']]=[row['en'],row['ar'],row['ru']]
    except Exception:
        # Missing translation storage cannot interrupt sign in or payment information.
        return payload
    return dict(payload,_translations=found) if found else payload

def save(c,body):
    rows=body.get('translations')
    if not isinstance(rows,list) or not 1<=len(rows)<=400:raise ValueError('נדרשת רשימת תרגומים תקינה')
    clean=[]
    for row in rows:
        if not isinstance(row,dict):raise ValueError('רשומת תרגום אינה תקינה')
        values=[normalize(row.get(lang,'')) for lang in ('he','en','ar','ru')]
        if any(not x or len(x)>16000 for x in values):raise ValueError('יש להשלים את כל ארבע השפות')
        if not re.search('[א-ת]',values[0]):raise ValueError('נדרש טקסט מקור בעברית')
        if any('<script' in x.lower() or '\x00' in x for x in values):raise ValueError('התרגום חייב להיות טקסט בלבד')
        clean.append((key(values[0]),*values,int(time.time())))
    ensure(c)
    with c.transaction():
        for values in clean:c.execute('INSERT INTO portal_translations (source_hash,source,en,ar,ru,updated_at) VALUES(?,?,?,?,?,?) ON CONFLICT(source_hash) DO UPDATE SET source=excluded.source,en=excluded.en,ar=excluded.ar,ru=excluded.ru,updated_at=excluded.updated_at',values)
    return {'ok':True,'saved':len(clean)}
