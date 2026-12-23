"""Resident scoping, collection warning calculation and notice validation."""
from datetime import datetime
from zoneinfo import ZoneInfo
import json,math,re

def collection_status(data, now=None):
    now=now or datetime.now(ZoneInfo('Asia/Jerusalem'))
    year=int(data.get('year',2026));months=0 if now.year<year else 12 if now.year>year else now.month
    monthly=float(data.get('monthly') or 0)
    payments=data.get('monthlyPayments') or []
    arrears=max(0,monthly*months-sum(float(v or 0) for v in payments[:months]))
    if data.get('due') is not None:arrears=min(arrears,max(0,float(data['due'])))
    level='legal' if monthly>0 and arrears>monthly*3+0.01 else 'payment' if monthly>0 and arrears>monthly*2+0.01 else None
    return {'level':level,'amount':round(arrears,2),'throughMonth':months,'year':year}

def short_payment_note(value):
    raw=str(value or '').strip()
    if not raw:return ''
    # Keep exceptional debt/repair notes intact; only condense payment records.
    if any(word in raw for word in ('תשלום חסר','סולאר','לתשלום בגין')):return raw
    date=re.search(r'(?<![0-9])([0-9]{1,2}[./][0-9]{1,2}(?:[./][0-9]{2,4})?)(?![0-9])',raw)
    method=next((v for v in ('מזומן','העברה בנקאית','הוראת קבע') if v in raw),None)
    names=('ינואר','פברואר','מרץ','אפריל','מאי','יוני','יולי','אוגוסט','ספטמבר','אוקטובר','נובמבר','דצמבר')
    found=list(dict.fromkeys(re.findall('|'.join(names),raw)))
    parts=[date.group(1)] if date else []
    if method:parts.append(method)
    if len(found)>1:
        indices=[names.index(n) for n in found]
        ranged=bool(re.search(r'[-–—־]',raw)) or sorted(indices)==list(range(min(indices),max(indices)+1))
        parts.append(found[0]+'–'+found[-1] if ranged else ', '.join(found))
    return ' · '.join(parts) if date and (method or len(found)>1) else raw

def resident_payload(raw, apt, roles):
    data=json.loads(raw)
    keys=('year','monthly','annual','paid','due','monthlyPayments','owners','tenants','ownerContacts','tenantContacts','access','floor','rooms','parking','storage','electricVehicle','support','monthlyReceipts','paymentNotes','solarRepairDue')
    result={k:data[k] for k in keys if k in data}
    if 'monthlyReceipts' in result:result['monthlyReceipts']=[str(v)[:80] if v is not None else '' for v in result['monthlyReceipts'][:12]] if isinstance(result['monthlyReceipts'],list) else []
    required_role='owner' if apt in (45,50) else 'tenant'
    result['hasElectricVehicle']=bool(data.get('electricVehicle') and data['electricVehicle'].get('active',True))
    result['canViewElectricVehicle']=required_role in roles or 'committee' in roles
    if not result['canViewElectricVehicle']:result.pop('electricVehicle',None)
    elif int(data.get('year',2026))==2026 and isinstance(result.get('electricVehicle'),dict):
        ev=result['electricVehicle']
        notes=ev.get('sourceNotes')
        if isinstance(notes,list):
            # December amounts in the legacy source text are from December 2025.
            legacy=re.compile(r'דצמבר(?:\s+2025)?\s*[-–—:]\s*(?:₪\s*)?[\d,.]+\s*(?:₪|ש["״]ח)?')
            result['electricVehicle']={**ev,'sourceNotes':[
                note for note in notes if not isinstance(note,str) or not legacy.fullmatch(note.strip())
            ]}
    if isinstance(result.get('paymentNotes'),dict):result['paymentNotes']={k:short_payment_note(v) for k,v in result['paymentNotes'].items()}
    if int(data.get('year',2026))==2026 and data.get('paymentHistory2026'):
        result['paymentHistory2026']=[x for x in data['paymentHistory2026'] if x[3]!=7 or (result.get('electricVehicle') and result['canViewElectricVehicle'])]
    result['collection']=collection_status(result)
    return result

def ev_monthly_average(ev, limit):
    if not isinstance(ev,dict):return None
    months=(ev.get('months') or [])[:limit]
    notes=(ev.get('monthNotes') or [])[:limit]
    def positive(v):
        return type(v) in (int,float) and math.isfinite(v) and v>0
    last_charge=max((i for i,v in enumerate(months) if positive(v)),default=-1)
    last_sale=max((i for i,v in enumerate(notes) if re.search('מכר.*רכב',str(v or ''))),default=-1)
    if last_sale>=0 and last_sale>=last_charge:return None
    active=[]
    for amount,note in zip(months,notes):
        if not positive(amount):continue
        match=re.fullmatch(r"""([0-9,]+(?:[.][0-9]+)?)[\s]*(?:קוט["״”׳']?ש)?""",str(note or '').strip())
        if not match:continue
        try:kwh=float(match[1].replace(',',''))
        except ValueError:continue
        if positive(kwh):active.append((kwh,amount))
    if not active:return None
    count=ev.get('averagingMonths')
    if type(count) is not int or not len(active)<=count<=12:count=len(active)
    return tuple(sum(col)/count for col in zip(*active))

def add_ev_benchmark(c, apt, data):
    ev=data.get('electricVehicle')
    if not ev or not data['canViewElectricVehicle']:return data
    period=data['collection']
    averages=[]
    for row in c.execute('SELECT payload FROM apartments WHERE apt<>?',(apt,)).fetchall():
        other=json.loads(row['payload'])
        if int(other.get('year',2026))!=period['year']:continue
        average=ev_monthly_average(other.get('electricVehicle'),period['throughMonth'])
        if average is not None:averages.append(average)
    if len(averages)>=3:
        data['electricVehicle']={**ev,'peerAverage':{
            key:round(sum(values)/len(averages),2)
            for key,values in zip(('kwh','amount'),zip(*averages))
        }}
    return data

def has_recorded_tenants(data):
    def named(value):
        return isinstance(value,str) and value.strip() not in ('','-','אין')
    return any(named(n) for n in data.get('tenants') or []) or any(
        isinstance(contact,dict) and named(contact.get('name'))
        for contact in data.get('tenantContacts') or [])

def resident_owner(raw, has_tenant_account):
    if raw is None or has_tenant_account:
        return False
    data=json.loads(raw) if isinstance(raw,str) else raw
    return isinstance(data,dict) and isinstance(data.get('tenants'),list) and isinstance(data.get('tenantContacts'),list) and not has_recorded_tenants(data)

def apartment_has_resident_owner(c,apt):
    row=c.execute("""SELECT a.payload, EXISTS(SELECT 1 FROM email_memberships m
        WHERE m.apt=a.apt AND m.role='tenant' AND m.active=1) AS has_tenant
        FROM apartments a WHERE a.apt=?""",(apt,)).fetchone()
    return bool(row and resident_owner(row['payload'],row['has_tenant']))

def notice_audience_matches(audience,role,owner_lives_here=False):
    return audience=='all' or audience==role or (
        audience=='residents' and (role=='tenant' or (role=='owner' and owner_lives_here)))

def notice_input(body,c):
    kind=body.get('kind','message');audience=body.get('audience','all');apt=body.get('apt')
    if kind not in ('note','message') or audience not in ('all','owner','tenant','residents'):raise ValueError()
    if apt in ('',None):apt=None
    else:
        if isinstance(apt,bool) or not str(apt).isdigit():raise ValueError()
        apt=int(apt)
        if not c.execute('SELECT 1 FROM apartments WHERE apt=?',(apt,)).fetchone():raise ValueError()
    title=str(body.get('title','')).strip();text=str(body.get('body','')).strip()
    if not title or not text or len(title)>120 or len(text)>3000:raise ValueError()
    active=body.get('active',1)
    if active not in (0,1) or isinstance(active,str):raise ValueError()
    return apt,audience,kind,title,text,int(active)


def notice_expiry(value, now=None):
    """An optional ISO date expires at the START of that day in Israel."""
    if value in (None,''):return None
    if not isinstance(value,str) or not re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}',value):raise ValueError()
    end=datetime.strptime(value,'%Y-%m-%d').replace(tzinfo=ZoneInfo('Asia/Jerusalem'))
    if end.year<2026 or end.year>2100:raise ValueError()
    return {'expires_on':value,'expires_at':int(end.timestamp())}

def notice_expiry_fields(c,ident):
    row=c.execute('SELECT expires_on,expires_at FROM notice_expirations WHERE notice_id=?',(ident,)).fetchone()
    if not row:return {'expires_on':None,'expires_at':None,'expired':False}
    import time
    return dict(row,expired=row['expires_at']<=int(time.time()))

def save_notice_expiry(c,ident,expiry):
    if expiry is None:c.execute('DELETE FROM notice_expirations WHERE notice_id=?',(ident,))
    else:c.execute('INSERT INTO notice_expirations VALUES(?,?,?) ON CONFLICT(notice_id) DO UPDATE SET expires_on=excluded.expires_on,expires_at=excluded.expires_at',(ident,expiry['expires_on'],expiry['expires_at']))

