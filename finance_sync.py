"""Admin-only, reviewed financial summary and balance corrections.

This operation never issues receipts, sends mail, changes contacts or records payments.
"""
import hashlib,json,math,re,time
from decimal import Decimal,InvalidOperation

SUMMARY_KEYS=('fixedCosts','fixedCostsTotal','annualIncome','currentMonthlyIncome','totalPaid','totalDue','collectionPct','totalExpenses','variableExpensesTotal','months','monthlyIncome','monthlyExpenses')

def money(value):
    if type(value) not in (int,float) or not math.isfinite(value):raise ValueError('סכום לא תקין')
    try:
        n=Decimal(str(value))
        if abs(n)>Decimal('100000000') or n!=n.quantize(Decimal('.01')):raise ValueError('סכום לא תקין')
    except InvalidOperation:raise ValueError('סכום לא תקין')
    return float(n)

def normalize(body):
    if not isinstance(body,dict) or set(body)-{'sourceVersion','summary','balances','preview','expectedRevision'}:raise ValueError('שדות לא מורשים')
    version=body.get('sourceVersion','')
    if not isinstance(version,str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z',version):raise ValueError('יש לציין גרסת מקור')
    s=body.get('summary')
    if not isinstance(s,dict) or set(s)!=set(SUMMARY_KEYS):raise ValueError('סיכום כספי לא תקין')
    result={}
    for key in SUMMARY_KEYS:
        if key in ('fixedCosts','months','monthlyIncome','monthlyExpenses','collectionPct'):continue
        result[key]=money(s[key])
        if result[key]<0:raise ValueError('סכום הסיכום חייב להיות חיובי או אפס')
    if type(s['collectionPct']) not in (int,float) or not math.isfinite(s['collectionPct']) or not 0<=s['collectionPct']<=2:raise ValueError('אחוז גבייה לא תקין')
    result['collectionPct']=s['collectionPct']
    for key in ('monthlyIncome','monthlyExpenses'):
        if not isinstance(s[key],list) or len(s[key])!=12:raise ValueError('נדרשים שנים עשר חודשים')
        result[key]=[money(v) for v in s[key]]
        if any(v<0 for v in result[key]):raise ValueError('סכום חודשי לא תקין')
    if not isinstance(s['months'],list) or len(s['months'])!=12 or any(not isinstance(v,str) or not 1<=len(v)<=30 for v in s['months']):raise ValueError('שמות חודשים לא תקינים')
    result['months']=s['months']
    if not isinstance(s['fixedCosts'],list) or len(s['fixedCosts'])>100:raise ValueError('הוצאות קבועות לא תקינות')
    result['fixedCosts']=[]
    for row in s['fixedCosts']:
        if not isinstance(row,dict) or set(row)!={'name','amount'} or not isinstance(row['name'],str) or not 1<=len(row['name'])<=200:raise ValueError('פריט הוצאה לא תקין')
        amount=money(row['amount'])
        if amount<0:raise ValueError('פריט הוצאה לא תקין')
        result['fixedCosts'].append({'name':row['name'],'amount':amount})
    balances=body.get('balances',[])
    if not isinstance(balances,list) or len(balances)>100:raise ValueError('יתרות לא תקינות')
    seen=set();updates=[]
    for row in balances:
        if not isinstance(row,dict) or set(row)!={'apt','expectedPaid','due'} or type(row['apt']) is not int or not 1<=row['apt']<=999 or row['apt'] in seen:raise ValueError('דירה לא תקינה או כפולה')
        seen.add(row['apt']);paid=money(row['expectedPaid']);due=money(row['due'])
        if min(paid,due)<0:raise ValueError('יתרה לא תקינה')
        updates.append({'apt':row['apt'],'expectedPaid':paid,'due':due})
    updates.sort(key=lambda r:r['apt'])
    return {'sourceVersion':version,'summary':result,'balances':updates}

def encoded(value):return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'))
def apply(c,body,actor):
    if 'paymentReconciliation2026' in body:return apply_payment_reconciliation(c,body,actor)
    if 'history2026' in body:return apply_history(c,body,actor)
    data=normalize(body);ident=hashlib.sha256(encoded(data).encode()).hexdigest()
    preview=body.get('preview') is True
    with c.transaction(lock='finance-sync'):
        old=c.execute('SELECT id FROM finance_imports WHERE id=?',(ident,)).fetchone()
        if old:return {'ok':True,'unchanged':True,'id':ident}
        latest=c.execute('SELECT source_version FROM finance_imports ORDER BY source_version DESC LIMIT 1').fetchone()
        if latest and data['sourceVersion']<latest['source_version']:raise ValueError('גרסת המקור ישנה מהגרסה שכבר סונכרנה')
        suffix=' FOR UPDATE' if c.postgres else ''
        summary=c.execute('SELECT html FROM summary WHERE id=1'+suffix).fetchone()
        previous_summary=summary['html'] if summary else None
        rows=[];changes=[]
        for update in data['balances']:
            row=c.execute('SELECT payload FROM apartments WHERE apt=?'+suffix,(update['apt'],)).fetchone()
            if not row:raise ValueError('דירה אינה קיימת: '+str(update['apt']))
            payload=json.loads(row['payload'])
            if money(payload.get('paid'))!=update['expectedPaid']:raise ValueError('סך התשלום השתנה בדירה '+str(update['apt'])+'; יש לבדוק לפני הסנכרון')
            rows.append({'apt':update['apt'],'payload':row['payload']})
            changes.append({'apt':update['apt'],'before':payload.get('due'),'after':update['due']})
        revision=hashlib.sha256(encoded({'summary':previous_summary,'apartments':rows}).encode()).hexdigest()
        report={'ok':True,'revision':revision,'sourceVersion':data['sourceVersion'],'changes':changes,'totalExpenses':data['summary']['totalExpenses'],'totalPaid':data['summary']['totalPaid'],'fixedCostsTotal':data['summary']['fixedCostsTotal']}
        if preview:return report
        if body.get('expectedRevision')!=revision:raise ValueError('הנתונים השתנו או שלא בוצעה תצוגה מקדימה; יש לבדוק שוב')
        html='<script id="embedded-summary" type="application/json">'+encoded(data['summary']).replace('<','\\u003c')+'</script>'
        c.execute('INSERT INTO summary(id,html) VALUES(1,?) ON CONFLICT(id) DO UPDATE SET html=excluded.html',(html,))
        for row,update in zip(rows,data['balances']):
            payload=json.loads(row['payload']);payload['due']=update['due']
            c.execute('UPDATE apartments SET payload=? WHERE apt=?',(encoded(payload),row['apt']))
        audit={'before':{'summary':previous_summary,'apartments':rows},'after':data}
        c.execute('INSERT INTO finance_imports(id,source_version,actor,at,payload) VALUES(?,?,?,?,?)',(ident,data['sourceVersion'],actor,int(time.time()),encoded(audit)))
        return dict(report,id=ident,saved=True)

def apply_history(c,body,actor):
    from datetime import date
    source=body.get('history2026')
    if not isinstance(source,dict) or not source or not set(source)<=set(map(str,range(1,72))):
        raise ValueError('רשימת דירות לא תקינה')
    with c.transaction(lock='finance-sync'):
        changes=[]; skipped=[]; count=0
        for key,entries in source.items():
            apt=int(key)
            row=c.execute('SELECT payload FROM apartments WHERE apt=?'+(' FOR UPDATE' if c.postgres else ''),(apt,)).fetchone()
            if not row:raise ValueError('דירה חסרה')
            data=json.loads(row['payload'])
            if int(data.get('year',2026))!=2026:raise ValueError('שנת הדוח השתנתה')
            payments=data.get('monthlyPayments',[])
            saved=data.get('paymentHistory2026',[])
            merged=list(saved)
            for entry in entries:
                if not isinstance(entry,list) or len(entry)!=5 or not all(type(v) is int for v in entry):raise ValueError('רישום לא תקין')
                md,start,end,amount,flag=entry
                stamp=date(2026,md//100,md%100)
                if not (1<=start<=end<=12 and amount>0 and flag in (0,1,2,3,4,5,6,7)):raise ValueError('פרטי הפקדה לא תקינים')
                check=(data.get("electricVehicle") or {}).get("months",[]) if flag==7 else payments
                if any(m>len(check) or not check[m-1] or (flag!=7 and abs(float(check[m-1])-amount)>0.51) for m in range(start,end+1)):
                    skipped.append([apt,start,end]);continue
                item=[stamp.isoformat(),start,end,flag]
                if item not in merged:merged.append(item)
                count+=end-start+1
            if merged!=saved:changes.append((apt,row['payload'],merged))
        revision=hashlib.sha256(encoded([source,changes]).encode()).hexdigest()
        report=dict(history=True,revision=revision,count=count,units=len(changes),skipped=skipped,unchanged=not changes)
        if body.get('preview') is True:return report
        if not changes or body.get('expectedRevision')!=revision:raise ValueError('נדרשת בדיקה חוזרת')
        for apt,raw,items in changes:
            data=json.loads(raw);data['paymentHistory2026']=items
            c.execute('UPDATE apartments SET payload=? WHERE apt=?',(encoded(data),apt))
        return dict(report,saved=True)



def apply_payment_reconciliation(c, body, actor):
    """Apply a reviewed workbook allocation without recording a second transfer."""
    entry=body.get('paymentReconciliation2026')
    keys={'apt','month','expectedAmount','expectedPaid','expectedBalance','amount','balance','note'}
    if set(body)-{'paymentReconciliation2026','preview','expectedRevision'} or not isinstance(entry,dict) or set(entry)!=keys:
        raise ValueError('פרטי ההתאמה אינם תקינים')
    apt,month=entry['apt'],entry['month']
    if type(apt) is not int or not 1<=apt<=999 or type(month) is not int or not 1<=month<=12:
        raise ValueError('דירה או חודש לא תקינים')
    values={key:money(entry[key]) for key in ('expectedAmount','expectedPaid','expectedBalance','amount','balance')}
    if min(values.values())<0 or values['amount']<=values['expectedAmount']:
        raise ValueError('סכום ההתאמה אינו תקין')
    note=entry['note']
    if not isinstance(note,str) or not 1<=len(note.strip())<=600:
        raise ValueError('יש לפרט את מקור ההתאמה')
    prepared=dict(entry,**values,note=note.strip())
    ident=hashlib.sha256(encoded(prepared).encode()).hexdigest()
    with c.transaction(lock='finance-sync'):
        previous=c.execute('SELECT id FROM finance_imports WHERE id=?',(ident,)).fetchone()
        if previous:
            return {'paymentReconciliation':True,'unchanged':True,'apt':apt}
        row=c.execute('SELECT payload FROM apartments WHERE apt=?'+(' FOR UPDATE' if c.postgres else ''),(apt,)).fetchone()
        if not row:
            raise ValueError('דירה אינה קיימת')
        data=json.loads(row['payload'])
        months=data.get('monthlyPayments')
        if int(data.get('year',2026))!=2026 or not isinstance(months,list) or len(months)!=12:
            raise ValueError('כרטסת 2026 אינה זמינה')
        actual=(money(months[month-1] or 0),money(data.get('paid')),money(data.get('due')))
        expected=tuple(values[key] for key in ('expectedAmount','expectedPaid','expectedBalance'))
        if actual!=expected:
            raise ValueError('הכרטסת השתנתה מאז ההשוואה. יש לבדוק מחדש.')
        if abs((actual[2]-values['balance'])-(values['amount']-actual[0]))>0.02:
            raise ValueError('השינוי החודשי אינו תואם לשינוי ביתרה')
        months[month-1]=values['amount']
        paid=money(round(sum(value or 0 for value in months),2))
        if abs(paid-(actual[1]+values['amount']-actual[0]))>0.02:
            raise ValueError('סך התשלומים אינו תואם להתאמה')
        notes=dict(data.get('paymentNotes') or {})
        note=prepared['note']
        prior=str(notes.get(str(month)) or '').strip()
        notes[str(month)]=prior+'\n'+note if prior and prior!=note else note
        data.update(paid=paid,due=values['balance'],paymentNotes=notes)
        revision=hashlib.sha256(encoded([row['payload'],prepared]).encode()).hexdigest()
        report={'paymentReconciliation':True,'revision':revision,'apt':apt,'month':month,'amount':values['amount'],'paid':paid,'balance':values['balance']}
        if body.get('preview') is True:
            return report
        if body.get('expectedRevision')!=revision:
            raise ValueError('יש לבדוק תצוגה מקדימה מחדש')
        c.execute('UPDATE apartments SET payload=? WHERE apt=?',(encoded(data),apt))
        c.execute('INSERT INTO finance_imports(id,source_version,actor,at,payload) VALUES(?,?,?,?,?)',
                  (ident,'',actor,int(time.time()),encoded({'before':json.loads(row['payload']),'reconciliation':prepared})))
        return dict(report,saved=True)
