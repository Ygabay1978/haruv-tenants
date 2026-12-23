"""Apartment charging agreements with sequential, email-link based signatures."""

import base64
import hashlib
import hmac
import json
import re
import secrets
import time
from datetime import datetime
from io import BytesIO
from pathlib import Path
from zoneinfo import ZoneInfo

from bidi.algorithm import get_display
from pypdf import PdfReader, PdfWriter
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

ROOT = Path(__file__).parent
TEMPLATE = ROOT / 'static' / 'HaruvManagedCharging.pdf'
ROLES = {'tenant': 'השוכר', 'owner': 'בעל הדירה', 'installer': 'המתקין'}
INSTALLER_FIELDS = ('license', 'panel', 'circuit', 'serial')
MAIL_PENDING = 'pending'
MAIL_ACCEPTED = 'accepted'
MAIL_FAILED = 'failed'


def write_json(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'))


def field(value, label, maximum=90, required=True):
    if not isinstance(value, str):
        raise ValueError('יש למלא את השדה ' + label)
    value = value.strip()
    if (required and not value) or len(value) > maximum or any(ord(x) < 32 for x in value):
        raise ValueError('ערך לא תקין בשדה ' + label)
    return value


def packet(c, ident):
    if not isinstance(ident, str) or not re.fullmatch(r'[a-f0-9]{32}', ident):
        raise ValueError('ההסכם לא נמצא')
    row = c.execute('SELECT * FROM charging_packets WHERE id=?', (ident,)).fetchone()
    if row is None:
        raise ValueError('ההסכם לא נמצא')
    return row


def token(secret, ident, step):
    return hmac.new(secret.encode(), f'charging-sign-v1:{ident}:{step}'.encode(), hashlib.sha256).hexdigest()


def status(c, row):
    data = json.loads(row['details'])
    signed={record['step']:time_label(record['at']) for record in json.loads(row['signatures'])}
    return {
        'id': row['id'], 'apt': row['apt'], 'state': row['state'], 'step': row['step'],
        'created': row['created'], 'signers': [
            {'role': ROLES[signer['role']], 'name': signer['name'], 'email': signer['email'],
             'signedAt': signed.get(i)}
            for i,signer in enumerate(data['signers'])
        ], 'mail': json.loads(row['mail_state']),
        'download': f"/api/admin/charging/download?id={row['id']}" if row['state']=='complete' else None,
    }


def list_packets(c, apt=None):
    sql="SELECT id,apt,details,state,step,created,mail_state,signatures FROM charging_packets WHERE state<>'deleted'"
    if apt is not None:sql+=' AND apt=?'
    rows=c.execute(sql+' ORDER BY created DESC,id DESC',() if apt is None else (apt,)).fetchall()
    return [status(c,row) for row in rows]


def installer_defaults(c):
    row = c.execute('SELECT installer_email FROM charging_settings WHERE id=1').fetchone()
    return {'name':'EVAR','email':row['installer_email'] if row else ''}


def set_installer(c, address, validate_email):
    address = validate_email(address)
    with c.transaction(lock='charging-settings'):
        c.execute('INSERT INTO charging_settings(id,installer_email) VALUES(1,?) '
                  'ON CONFLICT(id) DO UPDATE SET installer_email=excluded.installer_email',(address,))
    return installer_defaults(c)


def signer_defaults(c, apt):
    row = c.execute('SELECT payload FROM apartments WHERE apt=?',(apt,)).fetchone()
    if not row:
        raise ValueError('יש לבחור דירה קיימת')
    payload = json.loads(row['payload'])
    result = {}
    for role, contacts, names in [('owner','ownerContacts','owners'),('tenant','tenantContacts','tenants')]:
        people = payload.get(contacts) or [{'name':name} for name in payload.get(names) or []]
        result[role] = [{key: str(person.get(key) or '').strip()
                         for key in ('name','email','phone','id')}
                        for person in people if isinstance(person,dict) and person.get('name')]
    return result


def create(c, body, actor, validate_email):
    apt = body.get('apt')
    if type(apt) is not int or not c.execute('SELECT 1 FROM apartments WHERE apt=?', (apt,)).fetchone():
        raise ValueError('יש לבחור דירה קיימת')
    rented = body.get('rented') is True
    roles = ['tenant', 'owner', 'installer'] if rented else ['owner', 'installer']
    signers = []
    for role in roles:
        data = body.get(role, {})
        if not isinstance(data, dict):
            raise ValueError('חסרים פרטי חותם')
        name = field(data.get('name'), 'שם ' + ROLES[role])
        address = validate_email(data.get('email'))
        if role in ('tenant','owner'):
            matches = c.execute('SELECT 1 FROM email_memberships WHERE apt=? AND email=? AND role=? AND active=1',
                                (apt,address,role)).fetchone()
            if not matches:
                # A committee member may explicitly use another address after verifying it.
                if body.get('verified_recipient') is not True:
                    raise ValueError('אחד המיילים אינו רשום לדירה בתפקיד שנבחר. יש לבדוק את הכתובת לפני השליחה.')
        signers.append({'role':role, 'name':name, 'email':address,
                        'id':field(data.get('id',''),'תעודת זהות',16) if role!='installer' else '',
                        'phone':field(data.get('phone',''),'טלפון',30) if role!='installer' else ''})
    if len({s['email'] for s in signers}) != len(signers):
        raise ValueError('לכל חותם בסבב נדרשת כתובת מייל משלו')
    details = {
        'rented':rented,'signers':signers,
        'parking':field(body.get('parking'),'מספר חניה',25),
        'level':field(body.get('level'),'מפלס',25),
    }
    ident = body.get('request_id')
    if not isinstance(ident,str) or not re.fullmatch(r'[a-f0-9]{32}',ident):
        raise ValueError('יש לפתוח מחדש את טופס הבקשה')
    raw = TEMPLATE.read_bytes()
    now = int(time.time())
    with c.transaction(lock=f'charging-apt:{apt}'):
        existing = c.execute('SELECT * FROM charging_packets WHERE id=?',(ident,)).fetchone()
        if existing:
            if existing['actor']!=actor or existing['apt']!=apt or existing['details']!=write_json(details):
                raise ValueError('מזהה הבקשה כבר בשימוש')
            return ident
        if c.execute("SELECT 1 FROM charging_packets WHERE apt=? AND state='open'",(apt,)).fetchone():
            raise ValueError('כבר יש לדירה סבב חתימה פעיל')
        c.execute('INSERT INTO charging_packets VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
                  (ident,apt,actor,now,'open',0,write_json(details),'[]',base64.b64encode(raw).decode(),
                   hashlib.sha256(raw).hexdigest(),'',
                   write_json({'invite:0':MAIL_PENDING})))
    return ident


def signing_access(c, ident, proof, secret):
    row=packet(c,ident)
    if row['state']=='deleted':raise ValueError('הסבב הוסר על ידי ועד הבית')
    if not isinstance(proof,str) or not re.fullmatch(r'[a-f0-9]{64}',proof):
        raise ValueError('יש לפתוח את הקישור האישי שנשלח במייל')
    signers=json.loads(row['details'])['signers']
    allowed=range(min(row['step']+1,len(signers)))
    index=next((i for i in allowed if hmac.compare_digest(proof,token(secret,ident,i))),None)
    if index is None:
        raise ValueError('יש לפתוח את הקישור האישי שנשלח במייל')
    return row,index


def authenticated(c, ident, proof, secret):
    row,index=signing_access(c,ident,proof,secret)
    if row['state']=='cancelled':
        raise ValueError('הוועד הפסיק את סבב החתימות')
    if row['state']!='open' or index!=row['step']:
        raise ValueError('החתימה שלך כבר נשמרה')
    return row


def signer_info(row, index=None):
    info=json.loads(row['details'])
    index=row['step'] if index is None else index
    signer=info['signers'][index]
    signature=next((r for r in json.loads(row['signatures']) if r['step']==index),None)
    return {'apt':row['apt'],'name':signer['name'],'email':signer['email'],
            'role':ROLES[signer['role']],'installer':signer['role']=='installer',
            'parking':info['parking'],'level':info['level'],'step':index+1,
            'total':len(info['signers']),'state':row['state'],
            'signedAt':time_label(signature['at']) if signature else None,
            'canSign':row['state']=='open' and index==row['step'],
            'waitingFor':ROLES[info['signers'][row['step']]['role']] if row['state']=='open' else None}


def validate_ink(encoded):
    import struct
    from PIL import Image
    if not isinstance(encoded,str) or len(encoded)>180000:
        raise ValueError('נא לצייר חתימה מחדש')
    try:
        raw=base64.b64decode(encoded,validate=True)
        if raw[:8]!=b'\x89PNG\r\n\x1a\n' or raw[12:16]!=b'IHDR':
            raise ValueError()
        w,h=struct.unpack('>II',raw[16:24])
        if not 1<=w<=1000 or not 1<=h<=320:
            raise ValueError()
        image=Image.open(BytesIO(raw))
        image.load()
        if image.mode!='RGBA' or image.getchannel('A').getbbox() is None:
            raise ValueError()
    except (ValueError,OSError,struct.error,Image.DecompressionBombError):
        raise ValueError('החתימה לא נקלטה. נא לצייר חתימה מחדש') from None
    return encoded


def time_label(stamp):
    return datetime.fromtimestamp(stamp,ZoneInfo('Asia/Jerusalem')).strftime('%d/%m/%Y %H:%M:%S')


def final_pdf(row, details, signed):
    source = base64.b64decode(row['template'])
    if hashlib.sha256(source).hexdigest()!=row['template_hash']:
        raise ValueError('גרסת ההסכם אינה תקינה')
    base = PdfReader(BytesIO(source))
    packet_id = row['id']
    writer = PdfWriter()
    for page in list(base.pages)[:-1]:
        writer.add_page(page)
    form_layer=BytesIO()
    form=canvas.Canvas(form_layer,pagesize=(595,842))
    form.setFillColorRGB(.09,.16,.26)
    def value(text,left,bottom,right):
        from reportlab.pdfbase.pdfmetrics import stringWidth
        displayed=get_display(str(text),base_dir='R')
        size=min(11,11*max(1,right-left-4)/max(1,stringWidth(displayed,'Num',11)))
        form.setFont('Num',size)
        form.drawRightString(right-2,842-bottom+4,displayed)
    def mark(record,left,bottom,right):
        image=ImageReader(BytesIO(base64.b64decode(record['ink'])))
        form.drawImage(image,left,842-bottom+2,right-left,29,mask='auto',preserveAspectRatio=True,anchor='e')
    primary=details['signers'][0]
    value(primary['name'],310,221,552)
    value(primary['id'],43,221,285)
    value(primary['phone'],310,269,552)
    value(primary['email'],43,269,285)
    value(row['apt'],390,317,552)
    value(details['parking'],216,317,367)
    value(details['level'],43,317,193)
    value(time_label(signed[0]['at'])[:10],43,365,245)
    mark(signed[0],270,365,552)
    if details['rented']:
        owner=details['signers'][1]
        value(owner['name'],310,472,552)
        value(owner['id'],43,472,285)
        value(owner['phone'],310,519,552)
        value(owner['email'],43,519,285)
        mark(signed[1],270,565,552)
    value(details['signers'][-1]['name'],310,669,552)
    installer=signed[-1]['installer']
    value(installer['license'],43,669,285)
    value(installer['panel'],414,713,552)
    value(installer['circuit'],265,713,393)
    value(installer['serial'],43,713,244)
    mark(signed[-1],270,772,552)
    form.showPage()
    form.save()
    form_layer.seek(0)
    last=base.pages[-1]
    last.merge_page(PdfReader(form_layer).pages[0])
    writer.add_page(last)
    for record, signer in zip(signed, details['signers']):
        # Keep all original contract pages. The completed signing record replaces
        # the blank signature lines as the signing evidence in the same PDF.
        raw = BytesIO()
        doc = canvas.Canvas(raw, pagesize=(595,842))
        doc.setFillColorRGB(.09,.16,.26)
        def label(text, y, size=12):
            doc.setFont('Num', size)
            doc.drawRightString(545,y,get_display(text,base_dir='R'))
        label('ועד בניין חרוב | עמדה מנוהלת לרכב חשמלי', 788, 18)
        label(f'רישום חתימה {record["step"]+1} מתוך {len(signed)}', 748, 15)
        label(f'דירה {row["apt"]} | חניה {details["parking"]} | מפלס {details["level"]}', 711)
        label(ROLES[signer['role']]+' | '+signer['name'], 676)
        label('דוא״ל', 653)
        doc.setFont('Num',11)
        doc.drawRightString(545,634,signer['email'])
        if signer['id']: label('תעודת זהות '+signer['id'],610)
        if signer['phone']: label('טלפון '+signer['phone'],587)
        label('מועד החתימה לפי שעון ישראל · '+time_label(record['at']), 553)
        label('החותם אישר שקרא את ההסכם והסכים לתנאיו.', 523)
        if signer['role']=='installer':
            for n,(key,title) in enumerate(zip(INSTALLER_FIELDS,('מספר רישיון','מספר לוח','מספר מעגל','מספר סידורי של העמדה'))):
                label(title+' · '+record['installer'][key], 486-n*23)
        signature=ImageReader(BytesIO(base64.b64decode(record['ink'])))
        doc.drawImage(signature,300,248,245,135,mask='auto',preserveAspectRatio=True,anchor='e')
        doc.setStrokeColorRGB(.63,.69,.77)
        doc.line(300,242,545,242)
        label('חתימה שנמסרה בקישור האישי לכתובת הדוא״ל לעיל', 223, 10)
        doc.setFont('Num',8)
        doc.drawString(50,60,'Agreement ID: '+packet_id)
        doc.drawString(50,42,'Original PDF SHA-256: '+row['template_hash'])
        doc.showPage()
        doc.save()
        raw.seek(0)
        writer.add_page(PdfReader(raw).pages[0])
    output=BytesIO()
    writer.write(output)
    return base64.b64encode(output.getvalue()).decode()


def sign(c, ident, proof, secret, body):
    if body.get('consent') is not True:
        raise ValueError('יש לאשר קריאה והסכמה להסכם')
    ink = validate_ink(body.get('ink'))
    with c.transaction(lock='charging-packet:'+ident):
        row = authenticated(c, ident, proof, secret)
        details = json.loads(row['details'])
        step = row['step']
        signatures = json.loads(row['signatures'])
        record = {'step':step,'at':int(time.time()),'ink':ink}
        if details['signers'][step]['role']=='installer':
            data=body.get('installer',{})
            if not isinstance(data,dict): raise ValueError('חסרים פרטי המתקין')
            record['installer']={key:field(data.get(key),'פרטי המתקין',48) for key in INSTALLER_FIELDS}
        signatures.append(record)
        next_step=step+1
        mail=json.loads(row['mail_state'])
        if next_step==len(details['signers']):
            pdf=final_pdf(row,details,signatures)
            mail.update({f'final:{i}':MAIL_PENDING for i in range(next_step)})
            state='complete'
        else:
            pdf=''
            mail[f'invite:{next_step}']=MAIL_PENDING
            state='open'
        c.execute('UPDATE charging_packets SET state=?,step=?,signatures=?,final_pdf=?,mail_state=? WHERE id=?',
                  (state,next_step,write_json(signatures),pdf,write_json(mail),ident))
    return state=='complete'


def deliver(c, ident, secret, origin, mailer, retry=False):
    row=packet(c,ident)
    signers=json.loads(row['details'])['signers']
    step=row['step']
    if row['state']=='open':
        targets=[('invite:'+str(step),step)]
    elif row['state']=='complete':
        targets=[('final:'+str(i),i) for i in range(len(signers))]
    else:
        return json.loads(row['mail_state'])
    for key,i in targets:
        with c.transaction(lock='charging-packet:'+ident):
            current=packet(c,ident)
            if current['state']!=row['state'] or current['step']!=step: break
            mail=json.loads(current['mail_state'])
            if mail.get(key) not in ((MAIL_PENDING,MAIL_FAILED) if retry else (MAIL_PENDING,)): continue
            done=key.startswith('final:')
            link='' if done else origin.rstrip('/')+f'/charging/sign#{ident}.{token(secret,ident,step)}'
            try:
                mailer(signers[i]['email'],row['apt'],link,current['final_pdf'] if done else '',
                       'charging-'+ident+'-'+key.replace(':','-'))
                mail[key]=MAIL_ACCEPTED
            except (OSError,RuntimeError):
                mail[key]=MAIL_FAILED
            c.execute('UPDATE charging_packets SET mail_state=? WHERE id=?',(write_json(mail),ident))
    return json.loads(packet(c,ident)['mail_state'])


def resend_invitation(c, ident, step, address, secret, origin, mailer):
    if type(step) is not int:
        raise ValueError('שלב חתימה לא תקין')
    packet(c,ident)
    key = f'invite:{step}'
    with c.transaction(lock='charging-packet:'+ident):
        row = packet(c,ident)
        if row['state']!='open' or row['step']!=step:
            raise ValueError('שלב החתימה השתנה. יש לרענן את הרשימה.')
        signer = json.loads(row['details'])['signers'][step]
        if signer['email']!=address:
            raise ValueError('כתובת החותם השתנתה. יש לרענן את הרשימה.')
        mail = json.loads(row['mail_state'])
        stamp = int(time.time())
        if stamp - mail.get('resentAt:'+key,0) < 60:
            raise ValueError('יש להמתין דקה בין שליחות חוזרות.')
        link = origin.rstrip('/') + f'/charging/sign#{ident}.{token(secret,ident,step)}'
        try:
            mailer(address,row['apt'],link,'',f'charging-{ident}-{key}-resend-{stamp}')
            mail[key] = MAIL_ACCEPTED
        except (OSError, RuntimeError):
            mail[key] = MAIL_FAILED
        mail['resentAt:'+key] = stamp
        c.execute('UPDATE charging_packets SET mail_state=? WHERE id=?',(write_json(mail),ident))
    return mail


def cancel(c, ident):
    with c.transaction(lock='charging-packet:'+ident):
        row=packet(c,ident)
        if row['state']!='open':
            raise ValueError('רק סבב פתוח ניתן לביטול')
        c.execute("UPDATE charging_packets SET state='cancelled' WHERE id=?",(ident,))


def delete_packet(c, ident):
    # Retain the historical record while closing access and removing it from tracking.
    packet(c,ident)
    with c.transaction(lock='charging-packet:'+ident):
        c.execute("UPDATE charging_packets SET state='deleted' WHERE id=?",(ident,))
