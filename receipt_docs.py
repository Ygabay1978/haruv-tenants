"""Immutable receipt PDF rendering from the stored issue-time snapshot."""
from io import BytesIO
from decimal import Decimal,ROUND_HALF_UP
from pathlib import Path
import re
import base64
import threading
from html import escape
from reportlab.pdfgen import canvas
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4
from bidi.algorithm import get_display
pdfmetrics.registerFont(TTFont('Num','/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf'))
pdfmetrics.registerFont(TTFont('NumBold','/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf'))
W,H=A4
ink='#37271F';oak='#886342';line='#DDD1BF';muted='#756B60';green='#315F4C';cream='#F5EFE5'
months=['ינואר','פברואר','מרץ','אפריל','מאי','יוני','יולי','אוגוסט','ספטמבר','אוקטובר','נובמבר','דצמבר']
short=['ינו׳','פבר׳','מרץ','אפר׳','מאי','יוני','יולי','אוג׳','ספט׳','אוק׳','נוב׳','דצמ׳']
_preview_lock=threading.Lock()

def rounded_money(value):return format(Decimal(str(value)).quantize(Decimal('1'),rounding=ROUND_HALF_UP),',.0f')

def preview_html(raw,number,url):
 """Display the issued PDF as page images, independent of browser PDF settings."""
 import pypdfium2 as pdfium
 images=[]
 # PDFium is not thread-safe. Keep all native work within one process lock.
 with _preview_lock:
  document=pdfium.PdfDocument(raw)
  try:
   for index in range(len(document)):
    page=document[index]
    try:
     bitmap=page.render(scale=2)
     try:
      stream=BytesIO();bitmap.to_pil().save(stream,format='PNG')
      images.append('<img alt="קבלה '+escape(number)+' · עמוד '+str(index+1)+'" src="data:image/png;base64,'+base64.b64encode(stream.getvalue()).decode()+'">')
     finally:bitmap.close()
    finally:page.close()
  finally:document.close()
 return '''<!doctype html><html lang="he" dir="rtl"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>צפייה בקבלה '''+escape(number)+'''</title>
<style>*{box-sizing:border-box}body{margin:0;background:#f5f0e7;color:#38291e;font-family:Arial,sans-serif}header{position:sticky;top:0;z-index:1;background:#fffdf9;border-bottom:1px solid #dccdb7;padding:12px 16px;text-align:center}h1{font-size:20px;margin:0 0 12px}nav{display:flex;flex-wrap:wrap;justify-content:center;gap:8px}button,a{font:inherit;font-weight:bold;min-height:44px;padding:10px 16px;border:1px solid #806044;border-radius:8px;color:#38291e;background:#eee4d5;text-decoration:none;cursor:pointer}a{background:#61472f;color:white}button:focus-visible,a:focus-visible{outline:3px solid #27804f;outline-offset:2px}main{overflow:auto;padding:16px 8px;direction:ltr}.pages{width:100%;max-width:850px;margin:auto}.pages img{display:block;width:100%;height:auto;background:white;margin-bottom:16px;box-shadow:0 2px 12px #38291e20}@media(max-width:480px){header{padding:10px 8px}h1{font-size:17px}button,a{padding:10px 12px;font-size:14px}}</style></head><body>
<header><h1>קבלה <bdi>'''+escape(number)+'''</bdi></h1><nav aria-label="כלי צפייה בקבלה"><button type="button" id="zoom-in">הגדלה +</button><button type="button" id="zoom-out">הקטנה −</button><button type="button" id="fit">התאמה למסך</button><a href="'''+escape(url,quote=True)+'''/download" download>הורדת PDF</a></nav></header>
<main aria-label="תצוגת הקבלה"><div class="pages">'''+''.join(images)+'''</div></main>
<script>const pages=document.querySelector('.pages');let width=0;document.getElementById('zoom-in').onclick=()=>{width=Math.min(2400,(width||pages.getBoundingClientRect().width)*1.25);pages.style.maxWidth='none';pages.style.width=width+'px'};document.getElementById('zoom-out').onclick=()=>{width=Math.max(280,(width||pages.getBoundingClientRect().width)/1.25);pages.style.maxWidth='none';pages.style.width=width+'px'};document.getElementById('fit').onclick=()=>{width=0;pages.style.width='100%';pages.style.maxWidth='850px'};</script></body></html>'''

def render(e):
 d=e['snapshot'];apt=e['apt'];ev=d.get('electricVehicle') if e['kind']=='ev' else None
 stream=BytesIO();c=canvas.Canvas(stream,pagesize=A4,invariant=1);c.setTitle('קבלה '+e['number']);c.setAuthor('ועד הבית חרוב')
 def rect(x,y,w,h,fill=cream,stroke=None,r=8):
  c.setFillColor(HexColor(fill))
  c.setStrokeColor(HexColor(stroke or fill))
  c.roundRect(x,y,w,h,r,fill=1,stroke=bool(stroke))
 def txt(t,x,y,size=10,color=ink,bold=False,align='right'):
  c.setFillColor(HexColor(color));c.setFont('NumBold' if bold else 'Num',size)
  t=get_display(str(t))
  getattr(c,{'right':'drawRightString','left':'drawString','center':'drawCentredString'}[align])(x,y,t)
 def num(t,x,y,size=10,color=ink,bold=False,align='right'):
  c.setFillColor(HexColor(color));c.setFont('NumBold' if bold else 'Num',size)
  getattr(c,{'right':'drawRightString','left':'drawString','center':'drawCentredString'}[align])(x,y,str(t))
 def rule(y):
  c.setStrokeColor(HexColor(line));c.setLineWidth(.6);c.line(36,y,W-36,y)
 def chart(title,values,labels,x,y,w,h,unit,color):
  # y is bottom, labels under baseline; null is absent.
  txt(title,x+w,y+h+22,10,bold=True)
  maxv=max([v for v in values if v is not None] or [1])*1.20
  c.setLineWidth(.4)
  for n in range(3):
   gy=y+h*n/2
   c.setStrokeColor(HexColor(line));c.line(x,gy,x+w,gy)
   num(f'{maxv*n/2:,.0f}',x-5,gy-3,6,muted,align='right')
  step=w/12
  for i,v in enumerate(values):
   bx=x+w-(i+1)*step+step*.18
   if v is not None:
    c.setFillColor(HexColor(color));c.roundRect(bx,y,step*.64,max(1,h*v/maxv),2,fill=1,stroke=0)
    num(f'{v:g}',bx+step*.32,y+h*v/maxv+4,5.6,ink,align='center')
   else:
    num('-',bx+step*.32,y+5,7,muted,align='center')
   txt(labels[i],bx+step*.32,y-12,6,muted,align='center')
  txt(unit,x,y+h+22,7,muted,align='left')
 c.setFillColor(HexColor('#FFFFFF'));c.rect(0,0,W,H,fill=1,stroke=0)
 txt('בס״ד',W-36,H-23,7,muted)
 c.drawImage(str(Path(__file__).parent/'static/receipt-logo.png'),W-106,H-101,width=70,height=57,preserveAspectRatio=True,anchor='c')
 txt('ועד הבית ״חרוב״',W-123,H-57,18,bold=True);txt('שתולים 57, תל אביב',W-123,H-77,9,muted)
 txt('קבלה',36,H-57,18,bold=True,align='left');txt('שנת '+str(e['year']),36,H-77,8,muted,align='left');rule(H-112)
 rect(36,704,W-72,18,fill='#EEE0C9',r=3);txt('אישור קבלת תשלום לוועד הבית',W/2,710,8,oak,True,'center')
 def card(label,value,x,y,accent):
  width=(W-84)/2;rect(x,y,width,48,fill='#F5EFE5',r=5);rect(x,y+45,width,3,fill=accent,r=1)
  txt(label,x+width/2,y+31,8,muted,align='center');txt(value,x+width/2,y+11,10,bold=True,align='center')
 card('לכבוד',e['payer'],W/2+6,642,oak);card('מספר קבלה',e['number'],36,642,green)
 card('מועד התשלום',e['date'],W/2+6,584,oak);card('אמצעי התשלום',e['method'],36,584,green)
 # Dedicated information strip, outside the cards.
 contacts=d['tenantContacts'] if d['tenants'] else d['ownerContacts'];contact=next((v for v in contacts if v['name'] in e['payer']),contacts[0]);phone=contact.get('phone','');phone=phone if '@' not in phone else '';mail=contact.get('email','')
 rect(36,544,W-72,27,fill='#FAF6EF',r=3);txt(' | '.join(filter(None,[f'דירה {apt}',f'קומה {d["floor"]}',phone,mail])),W/2,554,8,muted,align='center')
 # One amount only; no balances or credit boxes.
 rect(36,471,W-72,60,fill='#F0E7D8',r=6)
 description=e['description']
 txt(description,W-50,509,10,bold=True);txt(e['reference'] or 'ללא אסמכתא בנקאית',W-50,489,8,muted)
 txt(f'{rounded_money(e["amount"])} ש״ח',53,493,23,bold=True,align='left')
 txt('פירוט התשלומים בשנת '+str(e['year']),W-36,448,13,bold=True)
 txt(f'ועד בית שנרשם כשולם השנה: {rounded_money(d["paid"])} ש״ח',36,449,8,muted,align='left')
 rect(36,415,W-72,22,fill='#E9DFD0',r=2)
 cols=[506,377,245,111] if ev else [475,300,110]
 heads=['חודש','ועד בית | ש״ח','טעינה | ש״ח','קוט״ש'] if ev else ['חודש','ועד בית | ש״ח','תאריך תשלום']
 for t,x in zip(heads,cols):txt(t,x,423,8,bold=True,align='center')
 kwh=[]
 for i in range(12):
  y=400-i*14
  if i%2==0:rect(36,y-4,W-72,14,fill='#FAF6EF',r=0)
  txt(months[i],cols[0],y,8,bold=True,align='center');v=d['monthlyPayments'][i];num(rounded_money(v),cols[1],y,8,green if v else '#B7312D',align='center')
  if ev:
   val=ev['months'][i];note=ev['monthNotes'][i] or '';m=re.match(r'\s*([\d.]+)',note);kw=float(m[1]) if m else None;kwh.append(kw)
   num(rounded_money(val) if val is not None else '-',cols[2],y,8,green if val is not None and not ev['monthUnpaid'][i] else muted,align='center');num(f'{kw:g}' if kw is not None else '-',cols[3],y,8,align='center')
  else:
   note=e['date'] if i+1 in e['months'] else '-';txt(note,cols[2],y,7,muted,align='center')
 if ev:
  chart('חיובי טעינה לפי חודש',ev['months'],short,65,166,214,38,'ש״ח',green);chart('צריכת טעינה לפי חודש',kwh,short,335,166,214,38,'קוט״ש',green)
  txt('מיועד לבעלי הרכב בלבד, ללא העתק לבעלי הדירה.',W/2,131,8,muted,align='center')
  txt('התקבול מתייחס לחודש המפורט בראש הקבלה.',W/2,117,7.5,oak,align='center')
 else:
  rect(36,162,W-72,65,fill='#F5EFE5',r=4)
  if not d['tenants']:
   txt('פרטי התשלום',W/2,208,9,bold=True,align='center');txt(e['note'],W/2,188,8,muted,align='center')
  else:
   owner=d['ownerContacts'][0];txt('העתק לבעלי הדירה',W/2,208,9,bold=True,align='center');txt(' | '.join(filter(None,[owner['name'],owner.get('phone'),owner.get('email')])),W/2,188,8,muted,align='center');txt(e['note'],W/2,172,8,muted,align='center')
  txt('סכומי החודשים משקפים את הרישום בכרטסת; סכום התקבול מוצג בראש המסמך.',W/2,136,7.5,muted,align='center')
 rule(25);txt('הופק ב-'+e['issueDate']+' · ועד הבית חרוב · שתולים 57 תל אביב',W/2,13,7,muted,align='center');c.save()
 return stream.getvalue()




def payment_ledger(apt,data):
    """Shareable building dues ledger for one apartment and reporting year."""
    import math
    from datetime import datetime
    from zoneinfo import ZoneInfo
    from reportlab.lib import colors
    from reportlab.lib.utils import simpleSplit
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
    from reportlab.lib.styles import ParagraphStyle

    def rtl(value):
        return get_display(str(value),base_dir='R')

    def amount(value):
        if isinstance(value,(int,float)) and math.isfinite(value):
            return f'₪ {value:,.2f}'
        return '—'

    year=data.get('collection',{}).get('year',data.get('year',2026))
    output=BytesIO()
    doc=SimpleDocTemplate(output,pagesize=A4,rightMargin=38,leftMargin=38,topMargin=39,bottomMargin=39,
                          title=f'כרטסת תשלומי ועד הבית | דירה {apt}')
    heading=ParagraphStyle('LedgerHeading',fontName='NumBold',fontSize=17,leading=24,alignment=2,textColor=HexColor('#172e47'))
    body=ParagraphStyle('LedgerText',fontName='Num',fontSize=10,leading=15,alignment=2,textColor=HexColor('#172e47'))

    def para(value,style=body):
        return Paragraph(escape(rtl(value)),style)

    story=[para('ועד בניין חרוב | שתולים 57, תל אביב'),Spacer(1,12),
           para('כרטסת תשלומי ועד הבית',heading),Spacer(1,6),
           para(f'דירה {apt} | שנת {year}'),Spacer(1,5),
           para('הופק ביום '+datetime.now(ZoneInfo('Asia/Jerusalem')).strftime('%d/%m/%Y')),
           Spacer(1,14)]
    summary=[('יתרה שנתית',data.get('due')),('שולם השנה',data.get('paid')),('חיוב חודשי',data.get('monthly'))]
    overview=Table([[rtl(label) for label,_ in summary],[amount(value) for _,value in summary]],colWidths=[172]*3)
    overview.setStyle(TableStyle([('FONTNAME',(0,0),(-1,-1),'Num'),('ALIGN',(0,0),(-1,-1),'CENTER'),
                                  ('BACKGROUND',(0,0),(-1,-1),HexColor('#edf3f9')),
                                  ('TOPPADDING',(0,0),(-1,-1),8),('BOTTOMPADDING',(0,0),(-1,-1),8)]))
    story.extend([overview,Spacer(1,18)])
    rows=[[rtl(x) for x in ('פרטי תשלום','מספר קבלה','שולם','חודש')]]
    payments=data.get('monthlyPayments') or []
    history=data.get('paymentHistory2026') or []
    notes=data.get('paymentNotes') or {}
    files=data.get('receiptFiles') or []
    references=data.get('monthlyReceipts') or []
    for month,label in enumerate(months,1):
        value=payments[month-1] if month<=len(payments) else None
        numbers=[str(item['number']) for item in files if item.get('kind')=='dues' and item.get('year')==year and month in item.get('months',[])]
        if not numbers and month<=len(references) and references[month-1]:
            numbers=[str(references[month-1])]
        note=notes.get(str(month),notes.get(month,'')) if isinstance(notes,dict) else ''
        if not note:
            dates=[]
            for md,start,end,kind in history:
                if kind!=7 and start<=month<=end and isinstance(md,int):
                    date=f'{md%100:02d}/{md//100:02d}/{year}'
                    if date not in dates:dates.append(date)
            note=' · '.join(dates)
        wrapped='\n'.join(rtl(line) for line in simpleSplit(str(note or '—'),'Num',9,226))
        rows.append([wrapped,'\n'.join(numbers) or '—',amount(value),rtl(label)])
    table=Table(rows,colWidths=[240,100,96,80],repeatRows=1)
    table.setStyle(TableStyle([('FONTNAME',(0,0),(-1,-1),'Num'),('FONTNAME',(0,0),(-1,0),'NumBold'),
                               ('FONTSIZE',(0,0),(-1,-1),9),('LEADING',(0,0),(-1,-1),13),
                               ('ALIGN',(0,0),(-1,-1),'RIGHT'),('VALIGN',(0,0),(-1,-1),'TOP'),
                               ('BACKGROUND',(0,0),(-1,0),HexColor('#224d78')),
                               ('TEXTCOLOR',(0,0),(-1,0),colors.white),
                               ('ROWBACKGROUNDS',(0,1),(-1,-1),[colors.white,HexColor('#f4f7fa')]),
                               ('BOTTOMPADDING',(0,0),(-1,-1),7),('TOPPADDING',(0,0),(-1,-1),7)]))
    story.extend([table,Spacer(1,13),para('הכרטסת מפרטת את דמי ועד הבית. חיובי טעינת רכב מופיעים בנפרד בפורטל.')])
    doc.build(story)
    return output.getvalue()
