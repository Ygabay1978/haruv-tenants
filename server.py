"""Private tenant portal. Run behind HTTPS with gunicorn server:app."""
import os, json, sqlite3, secrets, hashlib, time, re, hmac, logging, base64
from http.cookies import SimpleCookie
from html import escape
from urllib.request import Request, urlopen
from urllib.parse import urlencode, quote, parse_qs
from urllib.error import HTTPError, URLError
from pathlib import Path

ROOT = Path(__file__).parent
DB = os.environ.get('PORTAL_DB', '/data/portal.sqlite3')
ORIGIN = os.environ.get('PORTAL_ORIGIN', '')
DASHBOARD_ORIGIN = 'https://haruv-building-private.spiffydog258.chatgpt.site'
import storage
import charging_workflow as charging
import finance_sync
import receipt_mail
import notice_reads, notice_format
import translation_store
import tenant_summary, portal_rules, notice_mail, attachments, telemetry, directory_update, services, receipts

def connect():
    return storage.connect(DB)

def phone(value):
    s = re.sub(r'[\s()\-]', '', str(value or ''))
    if s.startswith('00972'): s = '+' + s[2:]
    if re.fullmatch(r'05\d{8}', s): s = '+972' + s[1:]
    if re.fullmatch(r'9725\d{8}', s): s = '+' + s
    if not re.fullmatch(r'\+9725\d{8}', s): raise ValueError('מספר נייד ישראלי אינו תקין')
    return s

def email(value):
    value = str(value or '').strip().lower()
    if len(value)>254 or not re.fullmatch(r"[a-z0-9.!#$%&'*+/=?^_`{|}~-]+@[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?\.[a-z]{2,63}", value):
        raise ValueError('כתובת המייל אינה תקינה')
    return value

def allowed(c, p):
    return c.execute('SELECT 1 FROM email_memberships WHERE email=? AND active=1 LIMIT 1', (p,)).fetchone() is not None

def email_configured():
    return bool(os.environ.get('BREVO_API_KEY') and os.environ.get('EMAIL_FROM') and len(os.environ.get('OTP_SECRET',''))>=32)

def otp_digest(address, nonce, code):
    return hmac.new(os.environ['OTP_SECRET'].encode(), (address+'\n'+nonce+'\n'+code).encode(), hashlib.sha256).hexdigest()

def limit(c, key, maximum, seconds):
    now = int(time.time())
    with c.transaction(lock='rate:'+key):
        row = c.execute('SELECT count(*) AS total FROM attempts WHERE key=? AND at>?', (key,now-seconds)).fetchone()
        if row['total'] >= maximum: return False
        c.execute('INSERT INTO attempts VALUES(?,?)',(key,now))
        c.execute('DELETE FROM attempts WHERE at<?',(now-86400,))
    return True

def photo_bytes(photo):
    if not isinstance(photo,str) or len(photo)>4000000:
        raise ValueError('Invalid image')
    match = re.fullmatch(r'data:(image/(?:jpeg|png|webp));base64,([A-Za-z0-9+/=]+)', photo)
    if not match: raise ValueError('Invalid image')
    raw = base64.b64decode(match[2],validate=True)
    if not ((match[1]=='image/jpeg' and raw.startswith(b'\xff\xd8\xff')) or
            (match[1]=='image/png' and raw.startswith(b'\x89PNG\r\n\x1a\n')) or
            (match[1]=='image/webp' and raw.startswith(b'RIFF') and raw[8:12]==b'WEBP')):
        raise ValueError('Invalid image')
    return raw, match[1]

def delivery_event(event, http_status=None, reason=None):
    # Fixed categories only: never log recipient, OTP, API key or raw provider text.
    logging.getLogger('portal.delivery').warning(json.dumps({
        'event':event, 'http_status':http_status, 'reason':reason}))

def provider_reason(error):
    try:
        body = json.loads(error.read(8192))
        code = body.get('code')
        message = str(body.get('message','')).lower()
        if 'ip' in message and any(v in message for v in ('unrecogn', 'authoriz', 'whitelist', 'allowlist')):
            return 'provider_ip_restriction'
        if 'sender' in message: return 'provider_sender_rejected'
        if 'activat' in message or 'suspend' in message: return 'provider_account_restricted'
        if code in ('unauthorized','permission_denied','invalid_parameter','missing_parameter','not_enough_credits','account_under_validation','too_many_requests','duplicate_parameter'):
            return code
    except Exception:
        pass
    return 'provider_rejected'

def rtl_email_html(title,body):
    import html
    return ('<!doctype html><html lang="he" dir="rtl"><head><meta charset="utf-8"></head>'
        '<body dir="rtl" style="margin:0;padding:20px;background:#f6f1e9;direction:rtl;text-align:right">'
        '<table role="presentation" width="100%" dir="rtl" style="direction:rtl;text-align:right"><tr>'
        '<td align="right" dir="rtl" style="direction:rtl;text-align:right">'
        '<table role="presentation" width="100%" dir="rtl" style="max-width:640px;direction:rtl;text-align:right;background:#fffdf9;border:1px solid #e3d6c3;border-radius:12px">'
        '<tr><td dir="rtl" align="right" style="padding:28px;font-family:Arial,sans-serif;font-size:16px;line-height:1.7;color:#38281f;direction:rtl;text-align:right">'
        '<h2 dir="rtl" style="margin:0 0 18px;text-align:right;direction:rtl">'+html.escape(title)+'</h2>'
        +body+'</td></tr></table></td></tr></table></body></html>')

def rtl_email_text(value):
    return '\n'.join('\u200f'+line if line else '' for line in value.split('\n'))

def send_email(address, code):
    import html
    otp_body=('<p dir="rtl" style="text-align:right;direction:rtl">קוד הכניסה שלך:</p>'
        '<p dir="rtl" style="text-align:right"><span dir="ltr" style="display:inline-block;direction:ltr;unicode-bidi:isolate;font-size:32px;font-weight:bold;letter-spacing:5px">'
        +html.escape(str(code))+'</span></p>'
        '<p dir="rtl" style="text-align:right;direction:rtl">הקוד תקף ל־10 דקות ולשימוש אחד. אין להעביר אותו לאחרים.</p>'
        '<p dir="rtl" style="text-align:right;direction:rtl">אם לא ביקשת קוד כניסה, אפשר להתעלם מההודעה.</p>')
    payload = {'sender':{'name':'בניין חרוב','email':email(os.environ['EMAIL_FROM'])},
               'to':[{'email':address}], 'subject':'קוד כניסה לפורטל בניין חרוב',
               'textContent':f'קוד הכניסה שלך: {code}\nהקוד תקף ל-10 דקות ולשימוש אחד. אין להעביר אותו לאחרים.\nאם לא ביקשת קוד כניסה, אפשר להתעלם מההודעה.'}
    payload['htmlContent']=rtl_email_html('קוד כניסה לפורטל בניין חרוב',otp_body)
    payload['textContent']=rtl_email_text(payload['textContent'].replace(str(code),'\u2066'+str(code)+'\u2069',1))
    req = Request('https://api.brevo.com/v3/smtp/email',data=json.dumps(payload).encode(),
                  headers={'api-key':os.environ['BREVO_API_KEY'],'Content-Type':'application/json','Accept':'application/json'})
    try:
        with urlopen(req,timeout=12) as response:
            if response.status != 201:
                delivery_event('email_delivery_failed', response.status, 'unexpected_provider_status')
                raise RuntimeError('Email delivery failed')
        delivery_event('email_provider_accepted', 201)
    except HTTPError as error:
        delivery_event('email_delivery_failed', error.code, provider_reason(error))
        raise RuntimeError('Email delivery failed') from None
    except (URLError, TimeoutError, OSError):
        delivery_event('email_delivery_failed', reason='provider_connection_failed')
        raise RuntimeError('Email delivery failed') from None

def send_charging_email(address,apt,link,pdf,key):
    from uuid import NAMESPACE_URL, uuid5
    if not email_configured():
        delivery_event('charging_email_failed', reason='email_not_configured')
        raise RuntimeError('Email not configured')
    if link:
        title='בקשת חתימה על הסכם להתקנת עמדת טעינה לרכב חשמלי'
        message=f'הגיע תורך לחתום על הסכם ההתקנה של דירה {apt}. הקישור אישי ונשאר זמין כל עוד הוועד לא ביטל את הסבב. אם כבר חתמת, הקישור יציג את סטטוס החתימה שלך.'
        html_body=f'<p>{escape(message)}</p><p><a href="{escape(link,quote=True)}">פתיחת ההסכם לחתימה</a></p>'
        text_body=message+'\n'+link
    else:
        title='הסכם חתום להתקנת עמדת טעינה לרכב חשמלי'
        text_body=f'הושלם סבב החתימות עבור דירה {apt}. עותק ההסכם החתום מצורף.'
        html_body='<p>'+escape(text_body)+'</p>'
    payload={'sender':{'name':'ועד בניין חרוב','email':email(os.environ['EMAIL_FROM'])},'to':[{'email':address}],
             'subject':title,'textContent':text_body,'htmlContent':rtl_email_html(title,html_body),'headers':{'idempotencyKey':str(uuid5(NAMESPACE_URL, ORIGIN.rstrip('/')+'/'+key))}}
    if pdf:payload['attachment']=[{'name':f'הסכם להתקנת עמדת טעינה לרכב חשמלי - דירה {apt}.pdf','content':pdf}]
    req=Request('https://api.brevo.com/v3/smtp/email',data=json.dumps(payload).encode(),
                headers={'api-key':os.environ['BREVO_API_KEY'],'Content-Type':'application/json','Accept':'application/json'})
    try:
        with urlopen(req,timeout=8) as response:
            if response.status!=201:
                delivery_event('charging_email_failed', response.status, 'unexpected_provider_status')
                raise RuntimeError('Email not accepted')
        delivery_event('charging_email_provider_accepted', 201)
    except HTTPError as error:
        reason=provider_reason(error)
        if reason=='duplicate_parameter':
            delivery_event('charging_email_already_accepted', error.code, reason)
            return
        delivery_event('charging_email_failed',error.code,reason)
        raise RuntimeError('Email not confirmed') from None
    except (URLError, TimeoutError, OSError):
        delivery_event('charging_email_failed',reason='provider_connection_failed')
        raise RuntimeError('Email not confirmed') from None

def send_notice_emails(notice,addresses,key):
    import html
    if not email_configured():raise notice_mail.Rejected()
    title=re.sub(r'\s+',' ',notice['title']).strip()
    link=ORIGIN.rstrip('/')+'/'
    text=f'הודעה חדשה מחכה לך מוועד הבניין בנוגע ל־{title}.\n\nלצפייה בהודעה, היכנסו לפורטל: {link}\nהכניסה באמצעות קוד אישי למייל הרשום במערכת.\n\nועד בניין חרוב · שתולים 57 תל אביב'
    content=f'<html lang="he" dir="rtl"><body style="font-family:Arial,sans-serif;background:#f6f1e9;color:#38281f;padding:28px"><h2>בניין חרוב</h2><p>הודעה חדשה מחכה לך מוועד הבניין בנוגע ל־<strong>{html.escape(title)}</strong>.</p><p><a href="{html.escape(link,quote=True)}" style="display:inline-block;background:#866141;color:white;padding:14px 24px;text-decoration:none;border-radius:5px">כניסה לפורטל וצפייה בהודעה</a></p><p>הכניסה באמצעות קוד אישי למייל הרשום במערכת.</p><small>שתולים 57 תל אביב · ועד הבית</small></body></html>'
    if notice.get('email_only'):
        notice=notice_format.public(notice)
        text=notice['body']+'\n\nלכניסה לפורטל הדיירים: '+link+'\n\nועד בניין חרוב · שתולים 57 תל אביב'
        content='<html lang="he" dir="rtl"><body style="font-family:Arial,sans-serif;color:#38281f;padding:24px"><h2>'+html.escape(title)+'</h2><div style="white-space:pre-wrap">'+(notice.get('body_html') or html.escape(notice['body']))+'</div><p><a href="'+html.escape(link,quote=True)+'">כניסה לפורטל הדיירים</a></p><small>ועד בניין חרוב · שתולים 57 תל אביב</small></body></html>'
    inner=re.search(r'<body[^>]*>(.*?)</body>',content,re.S).group(1)
    inner=re.sub(r'^<h2>.*?</h2>','',inner,count=1,flags=re.S)
    inner=inner.replace('<div style="white-space:pre-wrap">','<div dir="rtl" style="white-space:pre-wrap;direction:rtl;text-align:right">')
    content=rtl_email_html(title,inner)
    text=rtl_email_text(text)
    payload={'sender':{'name':'ועד בניין חרוב','email':email(os.environ['EMAIL_FROM'])},'subject':'הודעה חדשה מוועד הבניין: '+title,'textContent':text,'htmlContent':content,'headers':{'idempotencyKey':key},'messageVersions':[{'to':[{'email':email(a)}]} for a in addresses]}
    if len(addresses)>1000:raise notice_mail.Rejected()
    req=Request('https://api.brevo.com/v3/smtp/email',data=json.dumps(payload).encode(),headers={'api-key':os.environ['BREVO_API_KEY'],'Content-Type':'application/json','Accept':'application/json'})
    try:
        with urlopen(req,timeout=12) as response:
            if response.status!=201:raise notice_mail.Uncertain()
        delivery_event('notice_email_provider_accepted',201)
    except HTTPError as error:
        reason=provider_reason(error)
        delivery_event('notice_email_failed',error.code,reason)
        if reason=='duplicate_parameter':return
        if 400<=error.code<500:raise notice_mail.Rejected() from None
        raise notice_mail.Uncertain() from None
    except (URLError,TimeoutError,OSError):
        delivery_event('notice_email_failed',reason='provider_connection_failed')
        raise notice_mail.Uncertain() from None

def is_admin(c,address):
    return c.execute('SELECT 1 FROM administrators a JOIN committee_account o ON o.email=a.email AND o.id=1 WHERE a.email=? AND a.active=1',(address,)).fetchone() is not None

def can_preview(c,address):
    return is_admin(c,address) or c.execute('SELECT 1 FROM resident_viewers v JOIN committee_account o ON o.email=v.email AND o.id=1 WHERE v.email=? AND v.active=1',(address,)).fetchone() is not None

def set_contact_routing(c,body):
    apt=body.get('apt')
    if type(apt) is not int or not 1<=apt<=999:raise ValueError('מספר דירה אינו תקין')
    name, copy_name=body.get('contact'),body.get('copy')
    if any(not isinstance(n,str) or not n.strip() or len(n)>160 for n in (name,copy_name)):
        raise ValueError('יש להזין את שמות שני אנשי הקשר')
    new=email(body.get('email'))
    with c.transaction(lock='directory-update'):
        row=c.execute('SELECT payload FROM apartments WHERE apt=?',(apt,)).fetchone()
        if not row:raise ValueError('הדירה לא נמצאה')
        data=json.loads(row['payload'])
        group=data.get('tenantContacts',[])
        def resolve(value):
            keys=directory_update.tokens(value)
            found=[item for item in group if keys and keys<=directory_update.tokens(item.get('name',''))]
            if len(found)!=1:raise ValueError('השם חסר או מופיע יותר מפעם אחת ברשימת השוכרים')
            return found[0]
        target,other=resolve(name),resolve(copy_name)
        if target is other:raise ValueError('יש להזין שני אנשי קשר שונים')
        companion=email(other.get('email'))
        if new==companion:raise ValueError('לשני הנמענים צריך להיות מייל שונה')
        previous=str(target.get('email') or '').strip().lower()
        target['email']=new
        c.execute('UPDATE apartments SET payload=? WHERE apt=?',(json.dumps(data,ensure_ascii=False),apt))
        for address in (new,companion):
            c.execute("""INSERT INTO email_memberships(email,apt,role,active) VALUES(?,?,'tenant',1)
                ON CONFLICT(email,apt,role) DO UPDATE SET active=1""",(address,apt))
            c.execute("""INSERT INTO receipt_copy_recipients(apt,email,role,starts) VALUES(?,?,'tenant',?)
                ON CONFLICT(apt,email,role) DO NOTHING""",(apt,address,int(time.time())))
        if previous and previous!=new and not any(str(item.get('email') or '').strip().lower()==previous for item in group):
            c.execute("UPDATE email_memberships SET active=0 WHERE apt=? AND email=? AND role='tenant'",(apt,previous))
            c.execute("DELETE FROM receipt_copy_recipients WHERE apt=? AND email=? AND role='tenant'",(apt,previous))
    return {'apt':apt,'contacts':[{'name':target['name'],'email':new},{'name':other['name'],'email':companion}]}

def preview_roles(payload):
    data=json.loads(payload) if isinstance(payload,str) else payload
    return ['committee','owner']+(['tenant'] if portal_rules.has_recorded_tenants(data) else [])

BANK_DETAILS_TITLE = 'פרטי חשבון הבנק של ועד בניין חרוב'

def visible_notices(c,apt,roles):
    candidates=c.execute("""SELECT id,kind,title,body,updated,version,audience FROM notices
        WHERE active=1 AND NOT EXISTS (SELECT 1 FROM notice_expirations e
        WHERE e.notice_id=notices.id AND e.expires_at<=?)
        AND (apt IS NULL OR apt=?) AND (apt IS NOT NULL OR title<>?)
        ORDER BY updated DESC,id""",(int(time.time()),apt,BANK_DETAILS_TITLE)).fetchall()
    owner_lives_here='owner' in roles and 'tenant' not in roles and any(
        n['audience']=='residents' for n in candidates) and portal_rules.apartment_has_resident_owner(c,apt)
    return [dict(notice_format.public({k:n[k] for k in ('id','kind','title','body','updated','version')}),
        **portal_rules.notice_expiry_fields(c,n['id']),attachments=attachments.list_for(c,n['id']))
        for n in candidates if 'committee' in roles or any(
            portal_rules.notice_audience_matches(n['audience'],role,owner_lives_here) for role in roles)]

def resident_notices(c,address,apt):
    roles=[m['role'] for m in c.execute(
        'SELECT role FROM email_memberships WHERE email=? AND apt=? AND active=1',(address,apt)).fetchall()]
    return visible_notices(c,apt,roles)

def app(env, start):
    status, headers = '200 OK', []
    c=None
    def respond(body, code='200 OK', kind='application/json; charset=utf-8', extra=()):
        if isinstance(body,dict) and env.get('PATH_INFO') in ('/api/apartments','/api/preview','/api/services','/api/regulations') and c is not None:
            body=translation_store.scoped(c,body)
        raw = body if isinstance(body,bytes) else body.encode() if isinstance(body,str) else json.dumps(body,ensure_ascii=False).encode()
        cors=[('Access-Control-Allow-Origin',DASHBOARD_ORIGIN),('Vary','Origin'),('Access-Control-Allow-Methods','GET, POST, OPTIONS'),('Access-Control-Allow-Headers','Content-Type, Authorization')] if env.get('HTTP_ORIGIN')==DASHBOARD_ORIGIN else []
        start(code,[*cors,('Content-Type',kind),('Content-Length',str(len(raw))),('Cache-Control','no-store'),('X-Content-Type-Options','nosniff'),('Referrer-Policy','no-referrer'),('X-Frame-Options','SAMEORIGIN'),('Content-Security-Policy',"default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; font-src https://fonts.gstatic.com; img-src 'self' data:; frame-src 'self'; frame-ancestors 'self'; base-uri 'none'; form-action 'self'"),*extra])
        return [raw]
    path, method = env.get('PATH_INFO','/'), env.get('REQUEST_METHOD','GET')
    if method=='OPTIONS' and path.startswith('/api/'):
        return respond({}) if env.get('HTTP_ORIGIN')==DASHBOARD_ORIGIN else respond({'error':'מקור לא מורשה'},'403 Forbidden')
    if method=='GET' and path in ('/charging.css','/charging-admin.js','/charging-recipient.js','/charging-links.js','/charging-logo.png','/charging/sign'):
        asset='charging-recipient.html' if path=='/charging/sign' else path[1:]
        mime={'css':'text/css; charset=utf-8','js':'application/javascript; charset=utf-8','png':'image/png','html':'text/html; charset=utf-8'}[asset.rsplit('.',1)[-1]]
        return respond((ROOT/'static'/asset).read_bytes(),kind=mime)
    if method=='GET' and path in ('/notice-editor.js','/notice-rich.css','/i18n.js','/i18n-catalog.js','/i18n.css','/language-admin.js'):
        mime='text/css' if path.endswith('.css') else 'application/javascript'
        return respond((ROOT/'static'/path[1:]).read_text(),kind=mime+'; charset=utf-8')
    if method=='GET' and path=='/language-admin':return respond((ROOT/'static'/'language-admin.html').read_text(),kind='text/html; charset=utf-8')
    if method == 'GET' and path in ('/','/admin','/app.js','/admin.js','/style.css','/dashboard-connect','/dashboard-connect.js','/receipt-issue','/receipts.js'):
        name = {'/receipt-issue':'receipts.html','/receipts.js':'receipts.js','/':'index.html','/admin':'admin.html','/app.js':'app.js','/admin.js':'admin.js','/style.css':'style.css','/dashboard-connect':'dashboard-connect.html','/dashboard-connect.js':'dashboard-connect.js'}[path]
        kind = {'/receipt-issue':'text/html','/receipts.js':'application/javascript','/':'text/html','/admin':'text/html','/app.js':'application/javascript','/admin.js':'application/javascript','/style.css':'text/css','/dashboard-connect':'text/html','/dashboard-connect.js':'application/javascript'}[path]
        return respond((ROOT/'static'/name).read_text(),kind=kind+'; charset=utf-8')
    if path == '/building-photo' and method=='GET':
        db = None
        try:
            db = connect()
            row = db.execute('SELECT photo FROM presentation WHERE id=1').fetchone()
            if not row: return respond({'error':'לא נמצאה תמונה'},'404 Not Found')
            raw, kind = photo_bytes(row['photo'])
            return respond(raw,kind=kind)
        except Exception:
            return respond({'error':'התמונה אינה זמינה'},'404 Not Found')
        finally:
            if db: db.close()
    if path == '/api/support' and method=='GET':
        db = None
        try:
            db = connect()
            row = db.execute('SELECT payload FROM apartments ORDER BY apt LIMIT 1').fetchone()
            source = json.loads(row['payload']).get('support',[]) if row else []
            contacts = [{k:str(c.get(k,'')) for k in ('name','topics','phone')} for c in source[:2] if isinstance(c,dict)]
            return respond({'contacts':contacts})
        except Exception:
            return respond({'contacts':[]})
        finally:
            if db: db.close()
    if path == '/health': return respond({'ok': True})
    if path == '/api/status' and method == 'GET':
        db = None
        try:
            db = connect()
            ready = db.execute('SELECT 1 FROM apartments LIMIT 1').fetchone() is not None
            grants = db.execute('SELECT 1 FROM email_memberships WHERE active=1 LIMIT 1').fetchone() is not None
            return respond({'database':'connected','data_ready':ready,'email_access_ready':grants,'email_configured':email_configured(),'version':'residence-v4'})
        except Exception:
            return respond({'database':'unavailable','data_ready':False,'email_configured':False,'version':'residence-v4'}, '503 Service Unavailable')
        finally:
            if db: db.close()
    if method=='GET' and path in ('/finance-import','/finance-import.js'):
        filename='finance-import.html' if path=='/finance-import' else 'finance-import.js'
        return respond((ROOT/'static'/filename).read_text(),kind=('text/html' if path=='/finance-import' else 'application/javascript')+'; charset=utf-8')
    if not path.startswith('/api/') and not (method=='GET' and path=='/charging/admin'):
        return respond({'error':'לא נמצא'},'404 Not Found')
    if method not in ('GET','POST'): return respond({'error':'פעולה לא מורשית'},'405 Method Not Allowed')
    if method == 'POST' and (not ORIGIN or not (env.get('HTTP_ORIGIN')==ORIGIN or (env.get('HTTP_ORIGIN')==DASHBOARD_ORIGIN and path.startswith('/api/admin/')))):
        return respond({'error':'בקשה לא מורשית'},'403 Forbidden')
    try:
        n = int(env.get('CONTENT_LENGTH') or 0)
        if n < 0 or n > (7500000 if path=='/api/admin/attachments/upload' else 1000000 if path=='/api/admin/translations' else 250000 if path=='/api/admin/directory/import' else 200000 if path=='/api/charging/submit' else 100000 if path=='/api/admin/notices' else 20000): raise ValueError()
        body = json.loads(env['wsgi.input'].read(n) or b'{}') if method=='POST' else {}
        if not isinstance(body,dict): raise ValueError()
    except (ValueError,TypeError): return respond({'error':'בקשה לא תקינה'},'400 Bad Request')
    c = None
    try:
        c = connect()
        if method=='POST' and path in ('/api/charging/info','/api/charging/document','/api/charging/document-preview','/api/charging/submit'):
            try:
                ident, proof=body.get('id'),body.get('proof')
                if path.endswith(('/info','/document','/document-preview')):
                    row,index=charging.signing_access(c,ident,proof,os.environ['OTP_SECRET'])
                    if path.endswith('/info'):return respond(charging.signer_info(row,index))
                    if row['state']!='open' or index!=row['step']:
                        return respond({'error':'הקישור זמין למעקב בלבד בשלב זה'},'403 Forbidden')
                    raw=base64.b64decode(row['template'])
                    if path.endswith('/document-preview'):
                        requested=body.get('page',1)
                        if type(requested) is not int or not 1<=requested<=100:
                            raise ValueError('מספר העמוד אינו תקין')
                        page,total,picture=attachments.pdf_preview(raw,requested)
                        return respond({'page':page,'total':total,'image':picture})
                    return respond(raw,kind='application/pdf')
                done=charging.sign(c,ident,proof,os.environ['OTP_SECRET'],body)
                mail=charging.deliver(c,ident,os.environ['OTP_SECRET'],ORIGIN,send_charging_email)
                return respond({'complete':done,'mailFailed':'failed' in mail.values()})
            except ValueError as e:return respond({'error':str(e)},'400 Bad Request')
        if path in ('/api/send-code','/api/verify-code') and method=='POST':
            try: p = email(body.get('email'))
            except ValueError: return respond({'error':'יש להזין כתובת מייל תקינה'},'400 Bad Request')
            if not email_configured(): raise RuntimeError('Email is not configured')
            if path == '/api/send-code':
                if not limit(c,'email-day',200,86400) or not limit(c,'email-send-global',50,3600) or not limit(c,'email-send:'+p,1,60) or not limit(c,'email-hour:'+p,5,3600):
                    return respond({'error':'נא להמתין לפני ניסיון נוסף'},'429 Too Many Requests')
                if allowed(c,p):
                    code = f'{secrets.randbelow(1000000):06d}'
                    nonce = secrets.token_urlsafe(24)
                    with c.transaction(lock='email-otp:'+p):
                        c.execute('DELETE FROM email_challenges WHERE expires<?',(int(time.time()),))
                        c.execute('INSERT INTO email_challenges VALUES(?,?,?,?,0) ON CONFLICT(email) DO UPDATE SET digest=excluded.digest,nonce=excluded.nonce,expires=excluded.expires,ready=0',
                                  (p,otp_digest(p,nonce,code),nonce,int(time.time())+600))
                    try:
                        send_email(p,code)
                        telemetry.record(c,p,'otp_accepted',env=env)
                        c.execute('UPDATE email_challenges SET ready=1 WHERE email=? AND nonce=?',(p,nonce));c.commit()
                    except Exception:
                        telemetry.record(c,p,'otp_failed',env=env)
                        c.execute('DELETE FROM email_challenges WHERE email=? AND nonce=?',(p,nonce));c.commit()
                        # Same public response prevents account enumeration on delivery errors.
                else:
                    delivery_event('email_request_skipped', reason='no_active_membership')
                return respond({'message':'אם המייל מורשה, נשלח אליו קוד כניסה. בדקו גם בתיקיית הספאם.'})
            if not limit(c,'email-verify-global',1000,600) or not limit(c,'email-verify:'+p,5,600):
                return respond({'error':'יותר מדי ניסיונות; יש להמתין'},'429 Too Many Requests')
            code = str(body.get('code',''))
            token = secrets.token_urlsafe(32)
            with c.transaction(lock='email-otp:'+p):
                challenge = c.execute('SELECT * FROM email_challenges WHERE email=? AND ready=1 AND expires>?',(p,int(time.time()))).fetchone()
                valid = bool(re.fullmatch(r'[0-9]{6}',code) and challenge and allowed(c,p) and hmac.compare_digest(challenge['digest'],otp_digest(p,challenge['nonce'],code)))
                if valid:
                    c.execute('DELETE FROM email_challenges WHERE email=?',(p,))
                    c.execute('DELETE FROM email_sessions WHERE expires<?',(int(time.time()),))
                    c.execute('INSERT INTO email_sessions VALUES(?,?,?)',(hashlib.sha256(token.encode()).hexdigest(),p,int(time.time())+3600))
            if not valid: return respond({'error':'הקוד או פרטי הגישה אינם תקינים'},'401 Unauthorized')
            telemetry.record(c,p,'login',digest=hashlib.sha256(token.encode()).hexdigest(),env=env)
            return respond({'ok':True},extra=[('Set-Cookie',f'__Host-session={token}; Path=/; Secure; HttpOnly; SameSite=Strict; Max-Age=3600')])
        authorization=env.get('HTTP_AUTHORIZATION','')
        dashboard_auth=bool(authorization) or env.get('HTTP_ORIGIN')==DASHBOARD_ORIGIN
        if dashboard_auth:
            if env.get('HTTP_ORIGIN')!=DASHBOARD_ORIGIN or not re.fullmatch(r'Bearer [A-Za-z0-9_-]{43}',authorization):return respond({'error':'יש לחבר את חשבון הוועד'},'403 Forbidden')
            if not path.startswith('/api/admin/') or path=='/api/admin/dashboard-session':return respond({'error':'הרשאה זו מיועדת לניהול הודעות בלבד'},'403 Forbidden')
            digest=hashlib.sha256(authorization[7:].encode()).hexdigest()
            session=c.execute('SELECT d.email,d.expires FROM dashboard_sessions d JOIN email_sessions s ON s.digest=d.parent_digest AND s.email=d.email WHERE d.digest=? AND d.expires>? AND s.expires>?',(digest,int(time.time()),int(time.time()))).fetchone()
        else:
            cookies = SimpleCookie()
            try: cookies.load(env.get('HTTP_COOKIE',''))
            except Exception: return respond({'error':'יש להתחבר'},'401 Unauthorized')
            token = cookies.get('__Host-session')
            digest = hashlib.sha256((token.value if token else '').encode()).hexdigest()
            session = c.execute('SELECT email,expires FROM email_sessions WHERE digest=? AND expires>?',(digest,int(time.time()))).fetchone()
        if not session or not allowed(c,session['email']):return respond({'error':'יש להתחבר מחדש'},'401 Unauthorized')
        p=session['email']
        if path in ('/charging/admin','/api/regulations/managed-charging-sign','/api/admin/charging/access') and method=='GET':
            if not is_admin(c,p):return respond({'error':'פתיחת סבב חתימה זמינה לוועד בלבד'},'403 Forbidden')
            if path.endswith('/access'):return respond({'ok':True})
            return respond((ROOT/'static'/'charging-admin.html').read_bytes(),kind='text/html; charset=utf-8')
        if path in ('/api/regulations/charging-preview','/api/regulations/charging-preview/download') and method=='GET':
            raw=charging.TEMPLATE.read_bytes()
            title='הסכם להתקנת עמדת טעינה לרכב חשמלי'
            if path.endswith('/download'):
                return respond(raw,kind='application/pdf',extra=[('Content-Disposition',"attachment; filename*=UTF-8''"+quote(title+'.pdf'))])
            requested=parse_qs(env.get('QUERY_STRING','')[:120]).get('page',['1'])[0]
            page=int(requested) if re.fullmatch(r'[0-9]{1,5}',requested) else 1
            number,total,picture=attachments.pdf_preview(raw,page)
            previous=f'<a class="button secondary" href="?page={number-1}">עמוד קודם</a>' if number>1 else ''
            following=f'<a class="button secondary" href="?page={number+1}">עמוד הבא</a>' if number<total else ''
            view=(f'<!doctype html><html lang="he" dir="rtl"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{title}</title>'
                  '<link rel="stylesheet" href="/charging.css"><header><div class="brand"><img src="/charging-logo.png" alt=""><div><strong>ועד בניין חרוב</strong><small>שתולים 57, תל אביב</small></div></div></header>'
                  f'<main><h1>{title}</h1><nav class="actions"><a class="button" href="/api/regulations/charging-preview/download" download>הורדת ההסכם</a>{previous}<span>עמוד {number} מתוך {total}</span>{following}</nav>'
                  f'<img style="display:block;max-width:100%;margin:20px auto;border:1px solid #d5dfe9" alt="עמוד {number} מתוך {total}" src="data:image/jpeg;base64,{picture}"></main></html>')
            return respond(view,kind='text/html; charset=utf-8')
        if path.startswith('/api/receipts/') and method=='GET':
            download=path.endswith('/download')
            viewing=path.endswith('/view')
            ident=path.rsplit('/',2)[-2] if download or viewing else path.rsplit('/',1)[-1]
            if not re.fullmatch(r'[0-9a-f]{32}',ident):return respond({'error':'הקבלה לא נמצאה'},'404 Not Found')
            row=c.execute('SELECT * FROM receipts WHERE id=?',(ident,)).fetchone()
            permitted=False
            if row:
                roles=[m['role'] for m in c.execute('SELECT role FROM email_memberships WHERE email=? AND apt=? AND active=1',(p,row['apt'])).fetchall()]
                permitted=can_preview(c,p) or bool(roles and receipts.permitted(row['kind'],row['apt'],roles))
            if not permitted:return respond({'error':'הקבלה לא נמצאה'},'404 Not Found')
            if not download and not viewing:
                number=escape(row['number'])
                url='/api/receipts/'+ident
                return respond('''<!doctype html><html lang="he" dir="rtl"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>קבלה '''+number+'''</title>
<style>body{margin:0;background:#f5f0e7;color:#38291e;font-family:Arial,sans-serif;display:grid;place-items:center;min-height:100dvh}main{box-sizing:border-box;width:min(92%,480px);background:#fffdf9;padding:32px 24px;text-align:center;border:1px solid #dccdb7;border-radius:16px}h1{font-size:24px}p{line-height:1.6}nav{display:flex;gap:12px;justify-content:center;flex-wrap:wrap}a{box-sizing:border-box;display:block;padding:15px 24px;border:1px solid #745638;border-radius:8px;color:#fff;background:#61472f;font-weight:bold;text-decoration:none;min-width:160px}a:last-child{background:#eee4d5;color:#38291e}a:focus-visible{outline:3px solid #27804f;outline-offset:4px}</style><link rel="stylesheet" href="/i18n.css?v=20261203"><script src="/i18n-catalog.js?v=20261203" defer></script><script src="/i18n.js?v=20261203" defer></script></head>
<body><main><h1>קבלה <bdi>'''+number+'''</bdi></h1><p>בחרו כיצד לפתוח את הקבלה</p><nav aria-label="אפשרויות קבלה"><a href="'''+url+'''/view" target="_blank" rel="noopener">צפייה בקבלה</a><a href="'''+url+'''/download" download>הורדת הקבלה</a></nav></main></body></html>''',kind='text/html; charset=utf-8')
            raw=base64.b64decode(row['pdf'])
            if hashlib.sha256(raw).hexdigest()!=row['sha256']:raise ValueError('Receipt integrity failure')
            if viewing:
                return respond(receipts.receipt_docs.preview_html(raw,row['number'],'/api/receipts/'+ident),kind='text/html; charset=utf-8')
            return respond(raw,kind='application/pdf',extra=[('Content-Disposition',('attachment' if download else 'inline')+'; filename="'+row['number']+'.pdf"')])
        if path=='/api/services' and method=='GET':
            return respond({'disclaimer':services.DISCLAIMER,'providers':[dict(r) for r in c.execute('SELECT id,name,category,phone,url,notes FROM service_providers WHERE active=1 ORDER BY category,name').fetchall()]})
        if path=='/api/notices/view' and method=='POST':
            ident=body.get('id');version=body.get('version');apt=body.get('apt')
            if not isinstance(ident,str) or not re.fullmatch(r'[0-9a-f]{32}',ident) or type(version) is not int or version<1 or type(apt) is not int:
                return respond({'error':'אירוע לא תקין'},'400 Bad Request')
            if not limit(c,'notice-view:'+p,600,3600):return respond({'error':'נא להמתין'},'429 Too Many Requests')
            if not notice_reads.record(c,p,ident,version,apt):return respond({'error':'הודעה אינה זמינה'},'404 Not Found')
            return respond({'ok':True})
        if path=='/api/usage' and method=='POST':
            page=body.get('page');apt=body.get('apt')
            if page not in (*telemetry.PAGES,'active') or (apt is not None and type(apt) is not int):return respond({'error':'אירוע לא תקין'},'400 Bad Request')
            if apt is not None and not c.execute('SELECT 1 FROM email_memberships WHERE email=? AND apt=? AND active=1',(p,apt)).fetchone():return respond({'error':'גישה לדירה אינה מורשית'},'403 Forbidden')
            event='active' if page=='active' else 'view';stamp=int(time.time());key=telemetry.session_key(digest)
            recent=c.execute('SELECT 1 FROM usage_events WHERE session_key=? AND page=? AND COALESCE(apt,0)=? AND at>?',(key,page,apt or 0,stamp-(55 if event=='active' else 30))).fetchone()
            if recent:return respond({'ok':True,'recorded':False})
            if not limit(c,'usage:'+key,180,3600):return respond({'error':'נא להמתין'},'429 Too Many Requests')
            telemetry.record(c,p,event,page,apt,digest,env)
            return respond({'ok':True})
        if path == '/api/logout' and method=='POST':
            telemetry.record(c,p,'logout',digest=digest,env=env)
            c.execute('DELETE FROM email_sessions WHERE digest=?',(digest,)); c.commit()
            return respond({'ok':True},extra=[('Set-Cookie','__Host-session=; Path=/; Secure; HttpOnly; SameSite=Strict; Max-Age=0')])
        if (path.startswith('/api/attachments/') or path.startswith('/api/admin/attachments/')) and method=='GET':
            if path.startswith('/api/admin/') and not is_admin(c,p):return respond({'error':'גישה לוועד בלבד'},'403 Forbidden')
            download=path.endswith('/download')
            viewing=path.endswith('/view')
            value=path.rsplit('/',2)[-2] if download or viewing else path.rsplit('/',1)[-1]
            if not re.fullmatch(r'[0-9a-f]{32}',value):return respond({'error':'הקובץ לא נמצא'},'404 Not Found')
            file=c.execute('SELECT * FROM notice_attachments WHERE id=?',(value,)).fetchone()
            permitted=bool(file and can_preview(c,p))
            if file and not permitted and file['notice_id']:
                own=c.execute('SELECT DISTINCT apt FROM email_memberships WHERE email=? AND active=1',(p,)).fetchall()
                permitted=any(any(n['id']==file['notice_id'] for n in resident_notices(c,p,a['apt'])) for a in own)
            if not permitted:return respond({'error':'הקובץ לא נמצא'},'404 Not Found')
            raw=base64.b64decode(file['data'])
            if viewing:
                query=env.get('QUERY_STRING','')
                requested=parse_qs(query[:120]).get('page',['1'])[0]
                page=int(requested) if re.fullmatch(r'[0-9]{1,5}',requested) else 1
                return respond(attachments.preview_html(raw,file['filename'],file['mime'],path[:-5],page),kind='text/html; charset=utf-8')
            if download:telemetry.record(c,p,'download','attachments',digest=digest,env=env)
            disposition='inline' if not download and (file['mime'].startswith('image/') or file['mime']=='application/pdf') else 'attachment'
            return respond(raw,kind=file['mime'],extra=[('Content-Disposition',disposition+"; filename*=UTF-8''"+quote(file['filename'])),('Content-Security-Policy',"default-src 'none'; sandbox")])
        if path in ('/api/viewer/context','/api/preview'):
            if not can_preview(c,p):return respond({'error':'צפייה זו זמינה לוועד בלבד'},'403 Forbidden')
            if path=='/api/viewer/context' and method=='GET':
                rows=c.execute('SELECT apt,payload FROM apartments ORDER BY apt').fetchall()
                return respond({'apartments':[{'apt':r['apt'],'owners':json.loads(r['payload']).get('owners',[]),'tenants':json.loads(r['payload']).get('tenants',[]),'availableRoles':preview_roles(r['payload'])} for r in rows]})
            if path=='/api/preview' and method=='POST':
                apt=body.get('apt');role=body.get('role')
                if type(apt) is not int or role not in ('owner','tenant','committee'):return respond({'error':'יש לבחור דירה וסוג דייר'},'400 Bad Request')
                row=c.execute('SELECT apt,payload FROM apartments WHERE apt=?',(apt,)).fetchone()
                if not row:return respond({'error':'הדירה לא נמצאה'},'404 Not Found')
                if role not in preview_roles(row['payload']):return respond({'error':'לא רשומים שוכרים בדירה זו. יש לבחור צפייה כבעל/ת דירה או כוועד'},'400 Bad Request')
                notices=visible_notices(c,apt,[role])
                return respond({'canPreview':True,'preview':{'apt':apt,'role':role},'apartments':[{'apt':apt,'roles':[role],'data':receipts.add_to(c,apt,[role],portal_rules.add_ev_benchmark(c,apt,portal_rules.resident_payload(row['payload'],apt,[role]))),'notices':notices}]})
            return respond({'error':'פעולה לא מורשית'},'405 Method Not Allowed')
        if path.startswith('/api/admin/'):
            if not is_admin(c,p):return respond({'error':'גישה לוועד בלבד'},'403 Forbidden')
            if path.startswith('/api/admin/charging/'):
                if dashboard_auth:return respond({'error':'יש להתחבר ישירות לפורטל'},'403 Forbidden')
                action=path.rsplit('/',1)[-1]
                try:
                    query=parse_qs(env.get('QUERY_STRING','')[:200])
                    if action=='defaults' and method=='GET':
                        apt_value=query.get('apt',[''])[0]
                        data={'installer':charging.installer_defaults(c)}
                        if apt_value:
                            if not re.fullmatch(r'[0-9]{1,3}',apt_value):raise ValueError('יש לבחור דירה')
                            data.update(charging.signer_defaults(c,int(apt_value)))
                        return respond(data)
                    if action=='packets' and method=='GET':
                        apt_value=query.get('apt',[''])[0]
                        if apt_value and not re.fullmatch(r'[0-9]{1,3}',apt_value):raise ValueError('יש לבחור דירה')
                        return respond({'packets':charging.list_packets(c,int(apt_value) if apt_value else None)})
                    if action=='download' and method=='GET':
                        row=charging.packet(c,query.get('id',[''])[0])
                        if row['state']!='complete':raise ValueError('ההסכם טרם הושלם')
                        title=f"הסכם להתקנת עמדת טעינה לרכב חשמלי - דירה {row['apt']}.pdf"
                        return respond(base64.b64decode(row['final_pdf']),kind='application/pdf',extra=[('Content-Disposition',"attachment; filename*=UTF-8''"+quote(title))])
                    if method!='POST':return respond({'error':'פעולה לא זמינה'},'405 Method Not Allowed')
                    if not limit(c,'charging-admin:'+p,40,3600):return respond({'error':'נא להמתין לפני ניסיון נוסף'},'429 Too Many Requests')
                    if action=='installer-default':
                        return respond({'installer':charging.set_installer(c,body.get('email'),email)})
                    if action=='resend':
                        if not email_configured() or not ORIGIN:raise ValueError('שירות הדוא״ל אינו זמין כרגע')
                        mail=charging.resend_invitation(c,body.get('id'),body.get('step'),email(body.get('email')),
                                                        os.environ['OTP_SECRET'],ORIGIN,send_charging_email)
                        return respond({'mail':mail})
                    if action=='delete':
                        charging.delete_packet(c,body.get('id'))
                        return respond({'ok':True})
                    if action=='cancel':
                        charging.cancel(c,body.get('id'))
                        return respond({'ok':True})
                    if action in ('start','retry'):
                        if not email_configured() or not ORIGIN:raise ValueError('שירות הדוא״ל אינו זמין כרגע')
                        ident=charging.create(c,body,p,email) if action=='start' else body.get('id')
                        return respond({'id':ident,'mail':charging.deliver(c,ident,os.environ['OTP_SECRET'],ORIGIN,send_charging_email,retry=action=='retry')})
                    return respond({'error':'לא נמצא'},'404 Not Found')
                except ValueError as e:return respond({'error':str(e)},'400 Bad Request')
            if path=='/api/admin/resident-updates':
                if dashboard_auth:return respond({'error':'יש להתחבר ישירות לפורטל'},'403 Forbidden')
                if method=='POST':
                    try:
                        if body.get('action')=='directory':
                            return respond(directory_update.apply(c,body.get('directory'),email,sync_memberships=True))
                        if body.get('action')=='receipt' and body.get('mailTo'):
                            return respond(receipt_mail.issue(c,body,p,send_notice_emails))
                        raise ValueError('פעולה לא מוכרת')
                    except ValueError as error:return respond({'error':str(error)},'400 Bad Request')
                return respond('''<!doctype html><html lang="he" dir="rtl"><meta charset="utf-8"><title>עדכוני דיירים וקבלות</title><link rel="stylesheet" href="/charging.css">
<main><h1>עדכוני דיירים וקבלות</h1><form><label>נתוני עדכון<textarea required rows="12" dir="ltr"></textarea></label><button>שמירת עדכון</button></form><p role="status"></p></main>
<script>document.querySelector('form').onsubmit=async e=>{
e.preventDefault();const f=e.currentTarget,s=document.querySelector('[role=status]'),b=f.querySelector('button');b.disabled=true;
try{const data=JSON.parse(f.querySelector('textarea').value);const r=await fetch(location.pathname,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)});const o=await r.json();s.textContent=JSON.stringify(o);}
catch(err){s.textContent=err.message}finally{b.disabled=false}
};</script></html>''',kind='text/html; charset=utf-8')
            if path=='/api/admin/contact-routing':
                if dashboard_auth:return respond({'error':'יש להתחבר ישירות לפורטל'},'403 Forbidden')
                if method=='POST':
                    try:return respond(set_contact_routing(c,body))
                    except ValueError as error:return respond({'error':str(error)},'400 Bad Request')
                return respond("""<!doctype html><html lang="he" dir="rtl"><meta charset="utf-8">
<title>עדכון מייל ונמענים לדירה</title><link rel="stylesheet" href="/charging.css">
<main><h1>עדכון מייל ונמענים לדירה</h1><form class="card">
<label>מספר דירה<input name="apt" type="number" min="1" max="999" required></label>
<label>שם השוכר לעדכון<input name="contact" required maxlength="160"></label>
<label>מייל חדש<input name="email" type="email" required maxlength="254"></label>
<label>שם הנמען הנוסף לקבלות<input name="copy" required maxlength="160"></label>
<p>השמירה מעדכנת את אנשי הקשר והכניסה לפורטל, ומגדירה את שני הנמענים לקבלות עתידיות.</p>
<button>שמירת עדכון</button></form><p role="status"></p></main>
<script>document.querySelector('form').onsubmit=async e=>{
e.preventDefault();const form=e.currentTarget,button=form.querySelector('button'),status=document.querySelector('[role=status]');
button.disabled=true;try{
const body=Object.fromEntries(new FormData(form));body.apt=Number(body.apt);
const response=await fetch(location.pathname,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
const data=await response.json();if(!response.ok)throw Error(data.error||'העדכון נכשל');
status.textContent='עודכנו לדירה '+data.apt+' — '+data.contacts.map(x=>x.name+' ('+x.email+')').join(' · ');
}catch(error){status.textContent=error.message}finally{button.disabled=false}};
</script></html>""",kind='text/html; charset=utf-8')
            if path=='/api/admin/payment-ledger' and method=='GET':
                params=parse_qs(env.get('QUERY_STRING','')[:100])
                value=params.get('apt',[''])[0]
                if not re.fullmatch(r'[0-9]{1,3}',value):return respond({'error':'יש לבחור דירה'},'400 Bad Request')
                apt=int(value)
                row=c.execute('SELECT payload FROM apartments WHERE apt=?',(apt,)).fetchone()
                if not row:return respond({'error':'הדירה לא נמצאה'},'404 Not Found')
                data=portal_rules.resident_payload(row['payload'],apt,['committee'])
                data['paymentNotes']=json.loads(row['payload']).get('paymentNotes',{})
                data=receipts.add_to(c,apt,['committee'],data)
                raw=receipts.receipt_docs.payment_ledger(apt,data,ORIGIN)
                name=f"כרטסת תשלומים דירה {apt} שנת {data.get('collection',{}).get('year',2026)}.pdf"
                return respond(raw,kind='application/pdf',extra=[('Content-Disposition',"attachment; filename*=UTF-8''"+quote(name))])
            if path=='/api/admin/finance/import' and method=='POST':
                if dashboard_auth:return respond({'error':'יש להתחבר ישירות לפורטל לצורך סנכרון כספי'},'403 Forbidden')
                try:return respond(finance_sync.apply(c,body,p))
                except ValueError as e:return respond({'error':str(e)},'400 Bad Request')
            if path=='/api/admin/translations' and method=='POST':
                try:return respond(translation_store.save(c,body))
                except ValueError as error:return respond({'error':str(error)},'400 Bad Request')
            if path=='/api/admin/receipts/reference' and method=='POST':
                try:return respond(receipts.amend_reference(c,body,p))
                except ValueError as error:return respond({'error':str(error)},'400 Bad Request')
            if path=='/api/admin/receipts/notify' and method=='POST':
                ident=body.get('id')
                if not isinstance(ident,str) or not re.fullmatch(r'[0-9a-f]{32}',ident):return respond({'error':'פרטי קבלה לא תקינים'},'400 Bad Request')
                if not limit(c,'receipt-notify:'+p,30,3600):return respond({'error':'נא להמתין לפני ניסיון נוסף'},'429 Too Many Requests')
                try:return respond({'notification':receipt_mail.deliver(c,ident,send_notice_emails)})
                except ValueError as error:return respond({'error':str(error)},'400 Bad Request')
            if path=='/api/admin/receipts/issue' and method=='POST':
                try:return respond(receipt_mail.issue(c,body,p,send_notice_emails))
                except ValueError as error:return respond({'error':str(error)},'400 Bad Request')
            if path=='/api/admin/receipts' and method=='GET':
                return respond({'receipts':[dict(receipts.metadata(r),apt=r['apt'],reference=json.loads(r['payload'])['reference'],notification=receipt_mail.latest(c,r['id'])) for r in c.execute('SELECT id,number,apt,kind,payload,issued FROM receipts ORDER BY issued DESC,number DESC').fetchall()]})
            if path=='/api/admin/services' and method=='GET':
                return respond({'providers':[dict(r) for r in c.execute('SELECT * FROM service_providers ORDER BY active DESC,category,name').fetchall()]})
            if path=='/api/admin/services' and method=='POST':
                try:values=services.values(body)
                except ValueError:return respond({'error':'יש להשלים שם, תחום ופרטים תקינים'},'400 Bad Request')
                ident=body.get('id');version=body.get('version');stamp=int(time.time())
                if ident:
                    if not isinstance(ident,str) or not re.fullmatch(r'[0-9a-f]{32}',ident) or type(version) is not int:return respond({'error':'פרטי רשומה לא תקינים'},'400 Bad Request')
                    with c.transaction(lock='service:'+ident):
                        row=c.execute('SELECT version FROM service_providers WHERE id=?',(ident,)).fetchone()
                        if not row or row['version']!=version:return respond({'error':'הרשומה השתנתה; יש לרענן'},'409 Conflict')
                        c.execute('UPDATE service_providers SET name=?,category=?,phone=?,url=?,notes=?,active=?,version=version+1,updated=? WHERE id=?',(*values,stamp,ident))
                else:
                    ident=secrets.token_hex(16);c.execute('INSERT INTO service_providers VALUES(?,?,?,?,?,?,?,1,?)',(ident,*values,stamp));c.commit()
                return respond({'ok':True})
            if path=='/api/admin/directory/import' and method=='POST':
                try:return respond(directory_update.apply(c,body.get('directory'),email))
                except (ValueError,TypeError):return respond({'error':'עדכון המאגר לא בוצע. בדקו שמות, מיילים ודירות ושמרו את גישת הוועד'},'400 Bad Request')
            if path=='/api/admin/monitoring' and method=='POST':
                days=body.get('days',30);include=body.get('includeCommittee',False)
                if type(days) is not int or days not in (1,7,30,90) or type(include) is not bool:return respond({'error':'תקופה לא תקינה'},'400 Bad Request')
                data=telemetry.report(c,days,include)
                data['notices']=notice_reads.report(c,include)
                return respond(data)
            if path=='/api/admin/attachments/upload' and method=='POST':
                if not limit(c,'attachment-upload:'+p,40,3600):return respond({'error':'נא להמתין לפני העלאת קבצים נוספים'},'429 Too Many Requests')
                try:name,mime,raw=attachments.decode(body)
                except ValueError as error:return respond({'error':str(error)},'400 Bad Request')
                ident=secrets.token_hex(16)
                c.execute('DELETE FROM notice_attachments WHERE notice_id IS NULL AND created<?',(int(time.time())-86400,))
                c.execute('INSERT INTO notice_attachments VALUES(?,NULL,?,?,?,?,?)',(ident,name,mime,base64.b64encode(raw).decode(),len(raw),int(time.time())));c.commit()
                return respond({'id':ident,'filename':name,'mime':mime,'size':len(raw)})
            if path=='/api/admin/dashboard-session' and method=='POST':
                if dashboard_auth:return respond({'error':'יש להתחבר לפורטל'},'403 Forbidden')
                if not limit(c,'dashboard-connect:'+p,20,3600):return respond({'error':'נא להמתין לפני חיבור נוסף'},'429 Too Many Requests')
                raw=secrets.token_urlsafe(32);expires=min(session['expires'],int(time.time())+1800)
                c.execute('DELETE FROM dashboard_sessions WHERE expires<?',(int(time.time()),))
                c.execute('INSERT INTO dashboard_sessions VALUES(?,?,?,?)',(hashlib.sha256(raw.encode()).hexdigest(),p,digest,expires));c.commit()
                return respond({'token':raw,'expires':expires,'origin':DASHBOARD_ORIGIN})
            if path in ('/api/admin/notices/delete','/api/admin/notices/restore') and method=='POST':
                ident=body.get('id');version=body.get('version');restoring=path.endswith('/restore')
                if not isinstance(ident,str) or not re.fullmatch(r'[0-9a-f]{32}',ident) or type(version) is not int:return respond({'error':'פרטי הודעה לא תקינים'},'400 Bad Request')
                with c.transaction(lock='notice:'+ident):
                    row=c.execute('SELECT version FROM notices WHERE id=?',(ident,)).fetchone()
                    if not row or row['version']!=version:return respond({'error':'ההודעה השתנתה. רעננו לפני הפעולה'},'409 Conflict')
                    c.execute('UPDATE notices SET active=0,version=version+1,updated=? WHERE id=?',(int(time.time()),ident))
                    if restoring:c.execute('DELETE FROM notice_archives WHERE notice_id=?',(ident,))
                    else:c.execute('INSERT INTO notice_archives VALUES(?,?) ON CONFLICT(notice_id) DO NOTHING',(ident,int(time.time())))
                return respond({'ok':True})
            if path=='/api/admin/notices/deleted' and method=='GET':
                return respond({'notices':[dict(notice_format.public(r),archived=True,attachments=attachments.list_for(c,r['id'])) for r in c.execute('SELECT n.* FROM notices n JOIN notice_archives a ON a.notice_id=n.id ORDER BY a.deleted DESC').fetchall()]})
            if path=='/api/admin/context' and method=='GET':
                rows=c.execute('SELECT apt,payload FROM apartments ORDER BY apt').fetchall()
                return respond({'apartments':[{'apt':r['apt'],'owners':json.loads(r['payload']).get('owners',[]),'tenants':json.loads(r['payload']).get('tenants',[])} for r in rows]})
            def is_portal_only(row):
                if not row['active']:return False
                marker=c.execute('SELECT 1 FROM notice_portal_only WHERE notice_id=? AND version=?',(row['id'],row['version'])).fetchone()
                return marker is not None or notice_mail.latest(c,row['id']) is None
            if path=='/api/admin/notices' and method=='GET':
                return respond({'notices':[dict(notice_format.public(r),**portal_rules.notice_expiry_fields(c,r['id']),email_only=c.execute('SELECT 1 FROM notice_email_only WHERE notice_id=? AND version=?',(r['id'],r['version'])).fetchone() is not None,portal_only=is_portal_only(r),notification=notice_mail.latest(c,r['id']),attachments=attachments.list_for(c,r['id'])) for r in c.execute('SELECT n.* FROM notices n WHERE NOT EXISTS (SELECT 1 FROM notice_archives a WHERE a.notice_id=n.id) ORDER BY n.updated DESC,n.id').fetchall()]})
            if path=='/api/admin/notifications/retry' and method=='POST':
                ident=body.get('id');version=body.get('version')
                if not isinstance(ident,str) or not re.fullmatch(r'[0-9a-f]{32}',ident) or type(version) is not int or version<1:return respond({'error':'פרטי הודעה לא תקינים'},'400 Bad Request')
                if not limit(c,'notice-retry:'+p,30,3600):return respond({'error':'נא להמתין לפני ניסיון נוסף'},'429 Too Many Requests')
                return respond({'notification':notice_mail.deliver(c,ident,version,send_notice_emails)})
            if path=='/api/admin/notices' and method=='POST':
                if not limit(c,'admin-change:'+p,200,3600):return respond({'error':'נא להמתין לפני ניסיון נוסף'},'429 Too Many Requests')
                delivery=body.get('delivery')
                if delivery is not None and delivery not in ('portal','portal_only','email','draft'):return respond({'error':'מצב שליחה לא תקין'},'400 Bad Request')
                email_only=delivery=='email'
                portal_only=delivery=='portal_only'
                if delivery is not None:body={**body,'active':int(delivery in ('portal','portal_only'))}
                try:
                    values=portal_rules.notice_input(body,c)
                    if body.get('body_html'):
                        values=(*values[:4],notice_format.pack(values[4],body['body_html']),values[5])
                except (ValueError,TypeError):return respond({'error':'יש להשלים כותרת, תוכן וקהל יעד תקינים'},'400 Bad Request')
                try:expiry=portal_rules.notice_expiry(body.get('expires_on')) if 'expires_on' in body else None
                except (ValueError,TypeError):return respond({'error':'תאריך תפוגה אינו תקין'},'400 Bad Request')
                ident=body.get('id');stamp=int(time.time());changed=True;version=1
                try:chosen=attachments.validate_selection(c,body['attachments'],ident) if 'attachments' in body else None
                except (ValueError,TypeError):return respond({'error':'יש לבחור עד 5 קבצים תקינים להודעה זו'},'400 Bad Request')
                if email_only and (chosen or (chosen is None and ident and attachments.list_for(c,ident))):return respond({'error':'בשליחה במייל בלבד יש להסיר קבצים מצורפים. תוכן ההודעה והקישור לפורטל יישלחו במייל.'},'400 Bad Request')
                if ident:
                    if not isinstance(ident,str) or not re.fullmatch(r'[0-9a-f]{32}',ident):return respond({'error':'מזהה לא תקין'},'400 Bad Request')
                    requested=body.get('version')
                    if type(requested) is not int or requested<1:return respond({'error':'גרסה לא תקינה'},'400 Bad Request')
                    with c.transaction(lock='notice:'+ident):
                        old=c.execute('SELECT * FROM notices WHERE id=?',(ident,)).fetchone()
                        if not old or old['version']!=requested:return respond({'error':'ההודעה השתנתה. רעננו לפני שמירה'},'409 Conflict')
                        if c.execute('SELECT 1 FROM notice_archives WHERE notice_id=?',(ident,)).fetchone():return respond({'error':'יש לשחזר את ההודעה לפני עריכה'},'409 Conflict')
                        old_email_only=c.execute('SELECT 1 FROM notice_email_only WHERE notice_id=? AND version=?',(ident,requested)).fetchone() is not None
                        old_portal_only=is_portal_only(old)
                        if delivery is None and values[-1]:portal_only=old_portal_only
                        changed=old_email_only!=email_only or old_portal_only!=portal_only or tuple(old[k] for k in ('apt','audience','kind','title','body','active'))!=tuple(values) or (chosen is not None and sorted(chosen)!=sorted(a['id'] for a in attachments.list_for(c,ident)))
                        expiry_changed='expires_on' in body and portal_rules.notice_expiry_fields(c,ident)['expires_on']!=(expiry['expires_on'] if expiry else None)
                        version=requested+int(changed or expiry_changed)
                        c.execute('UPDATE notices SET apt=?,audience=?,kind=?,title=?,body=?,active=?,updated=?,version=? WHERE id=?',(*values,stamp,version,ident))
                        if 'expires_on' in body:portal_rules.save_notice_expiry(c,ident,expiry)
                        if chosen is not None:attachments.bind(c,ident,chosen)
                        if email_only:c.execute('INSERT INTO notice_email_only VALUES(?,?) ON CONFLICT(notice_id,version) DO NOTHING',(ident,version))
                        if portal_only:c.execute('INSERT INTO notice_portal_only VALUES(?,?) ON CONFLICT(notice_id,version) DO NOTHING',(ident,version))
                        if changed and not portal_only and (values[-1] or email_only):notice_mail.queue(c,ident,version)
                else:
                    ident=secrets.token_hex(16)
                    with c.transaction(lock='notice:'+ident):
                        if body.get('copyFrom'):
                            src=body['copyFrom']
                            wanted=body.get('copyIds')
                            if not values[0] or email_only or chosen or not isinstance(src,str) or not isinstance(wanted,list) or not 1<=len(wanted)<=5:
                                return respond({'error':'בחירת קבצים שגויה'},'400 Bad Request')
                            rows=c.execute('SELECT * FROM notice_attachments WHERE notice_id=?',(src,)).fetchall()
                            if sorted(str(x) for x in wanted)!=sorted(r['id'] for r in rows):
                                return respond({'error':'הקבצים השתנו'},'409 Conflict')
                            chosen=[]
                            for row in rows:
                                key=secrets.token_hex(16)
                                c.execute('INSERT INTO notice_attachments VALUES(?,NULL,?,?,?,?,?)',(key,row['filename'],row['mime'],row['data'],row['size'],stamp))
                                chosen.append(key)
                        c.execute('INSERT INTO notices VALUES(?,?,?,?,?,?,?,?,1)',(ident,*values,stamp))
                        if 'expires_on' in body:portal_rules.save_notice_expiry(c,ident,expiry)
                        if chosen is not None:attachments.bind(c,ident,chosen)
                        if email_only:c.execute('INSERT INTO notice_email_only VALUES(?,?) ON CONFLICT(notice_id,version) DO NOTHING',(ident,version))
                        if portal_only:c.execute('INSERT INTO notice_portal_only VALUES(?,?) ON CONFLICT(notice_id,version) DO NOTHING',(ident,version))
                        if not portal_only and (values[-1] or email_only):notice_mail.queue(c,ident,version)
                notification=notice_mail.deliver(c,ident,version,send_notice_emails) if changed and not portal_only and (values[-1] or email_only) else {'state':'portal_only' if portal_only else 'not_published' if not values[-1] and not email_only else 'unchanged','recipients':0}
                return respond({'ok':True,'id':ident,'notification':notification})
            return respond({'error':'לא נמצא'},'404 Not Found')
        if path == '/api/apartments' and method=='GET':
            rows = c.execute('SELECT a.apt,a.payload,group_concat(m.role) AS roles FROM apartments a JOIN email_memberships m ON a.apt=m.apt WHERE m.email=? AND m.active=1 GROUP BY a.apt ORDER BY a.apt',(p,)).fetchall()
            return respond({'canPreview':can_preview(c,p),'apartments':[{'apt':r['apt'],'roles':r['roles'].split(','),'data':receipts.add_to(c,r['apt'],r['roles'].split(','),portal_rules.add_ev_benchmark(c,r['apt'],portal_rules.resident_payload(r['payload'],r['apt'],r['roles'].split(','))),viewer_email=p),'notices':resident_notices(c,p,r['apt'])} for r in rows]})
        if path == '/api/regulations/managed-charging.pdf' and method=='GET':
            return respond((ROOT/'static/HaruvManagedCharging.pdf').read_bytes(),kind='application/pdf',extra=[('Content-Disposition','inline; filename="HaruvManagedCharging.pdf"')])
        if path == '/api/regulations' and method=='GET':
            row = c.execute('SELECT content FROM regulations WHERE id=1').fetchone()
            return respond({'blocks':json.loads(row['content']) if row else []})
        if path == '/api/bank-details' and method=='GET':
            row=c.execute("""SELECT n.body FROM notices n JOIN notice_portal_only p
                ON p.notice_id=n.id AND p.version=n.version
                WHERE n.apt IS NULL AND n.title=? AND n.active=1 AND n.audience='all'
                AND NOT EXISTS (SELECT 1 FROM notice_archives a WHERE a.notice_id=n.id)
                ORDER BY n.updated DESC,n.id LIMIT 1""",(BANK_DETAILS_TITLE,)).fetchone()
            data=notice_format.public(dict(row)) if row else None
            return respond({'details':data['body'] if data else ''})
        if path == '/api/summary' and method=='GET':
            row = c.execute('SELECT html FROM summary WHERE id=1').fetchone()
            html = tenant_summary.render(row['html']) if row else '<p dir="rtl">טרם הועלה סיכום</p>'
            return respond(html,kind='text/html; charset=utf-8')
        return respond({'error':'לא נמצא'},'404 Not Found')
    except Exception:
        # No codes, phones, tokens or provider response bodies in logs.
        return respond({'error':'השירות אינו זמין כרגע. נא לפנות לוועד'},'503 Service Unavailable')
    finally:
        if c: c.close()







