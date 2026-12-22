(()=>{
const $=id=>document.getElementById(id);let editing=null,kind='message',selectedAttachments=[],showDeleted=false;
function text(tag,value,parent,cls){const el=document.createElement(tag);el.textContent=value;if(cls)el.className=cls;parent.appendChild(el);return el}
function status(value,error=false){$('admin-status').textContent=value;$('admin-status').className=error?'error':''}
async function api(path,body){if(window.haruvDashboardApi)return window.haruvDashboardApi(path,body);const r=await fetch(path,{method:body?'POST':'GET',headers:body?{'Content-Type':'application/json'}:{},body:body?JSON.stringify(body):undefined,cache:'no-store'});const d=await r.json();if(!r.ok){if(r.status===401){location.replace('/?admin=1');throw new Error('יש להתחבר')}throw new Error(d.error||'אירעה שגיאה')}return d}
function setKind(value){kind=value;$('kind-note').className=value==='note'?'selected':'secondary';$('kind-message').className=value==='message'?'selected':'secondary';$('editor-title').textContent=(editing?'עריכת ':'')+(value==='note'?'הערה לדירה':'הודעה')}
function renderAttachments(){const list=$('notice-attachments');list.replaceChildren();for(const attachment of selectedAttachments){const row=document.createElement('div');row.className='attachment-row';const open=text('button',attachment.filename,row,'secondary');open.type='button';open.onclick=()=>openAttachment(attachment);const remove=text('button','הסרת קובץ',row,'danger');remove.type='button';remove.onclick=()=>{selectedAttachments=selectedAttachments.filter(a=>a.id!==attachment.id);renderAttachments()};list.appendChild(row)}}
async function openAttachment(attachment){if(window.haruvDashboardOpenFile){try{await window.haruvDashboardOpenFile(attachment)}catch(e){status(e.message,true)}return}window.open('/api/admin/attachments/'+attachment.id+'/view','_blank','noopener')}
function deliveryMode(){
 return $('notice-delivery').value;
}
function publishState(){
  const mode=deliveryMode();$('notice-active').checked=mode==='portal'||mode==='portal_only';
  $('notice-save').textContent={portal:'פרסום בפורטל ושליחת התראה במייל',portal_only:'פרסום בפורטל בלבד',email:'שליחה במייל בלבד — ללא פרסום בפורטל',draft:'שמירת טיוטה — ללא פרסום וללא מייל'}[mode];
  let hint=$('notice-publish-hint');
  if(!hint){hint=document.createElement('p');hint.id='notice-publish-hint';hint.setAttribute('role','status');$('notice-save').before(hint)}
  hint.textContent={portal:'ההודעה תופיע לקהל היעד שנבחר ותישלח התראת מייל. שמירה ללא שינוי אינה שולחת מייל נוסף.',portal_only:'ההודעה תופיע בפורטל לקהל היעד שנבחר. לא יישלח מייל.',email:'כל תוכן ההודעה וקישור לפורטל יישלחו למיילים הרשומים בקהל היעד. ההודעה לא תוצג בפורטל. לא ניתן לצרף קבצים במצב זה.',draft:'מצב טיוטה: ההודעה לא תופיע לדיירים ולא יישלח מייל.'}[mode];
  hint.style.fontWeight='700';hint.style.color=mode==='draft'?'#a12b21':'#315742';
}
const noticeEditor=window.HaruvNoticeEditor.create($('notice-body'));

const primary=$('notice-apt'),aud=$('notice-audience'),extra=document.createElement('details');
primary.after(extra);
const caption=text('summary','',extra),search=document.createElement('input'),list=document.createElement('div');
caption.style.cssText='cursor:pointer;font-weight:bold;padding:12px 0';
search.type='search';search.placeholder='חיפוש לפי שם או מספר דירה';search.setAttribute('aria-label',search.placeholder);
list.style.cssText='max-height:225px;overflow:auto;padding:6px;border:1px solid #ccc;border-radius:8px';
extra.append(search,list);
const picked=()=>Array.from(list.querySelectorAll('input:checked'),x=>x.value);
function targets(clear=false){
 if(clear){extra.open=false;search.value='';list.replaceChildren();
 for(const opt of primary.options){
 if(!opt.value)continue;
 const row=document.createElement('label'),box=document.createElement('input');
 row.style.cssText='display:flex;align-items:center;gap:10px;padding:8px;margin:0;cursor:pointer';
 box.type='checkbox';box.value=opt.value;box.style.cssText='width:18px;height:18px;min-height:18px;flex:none';
 row.append(box,opt.textContent);list.append(row);
 }}
 const ids=picked(),specific=!!primary.value||ids.length>0;
 aud.disabled=specific;
 for(const el of [aud,document.querySelector('label[for="notice-audience"]')])el.style.setProperty('display',specific?'none':'','important');
 caption.textContent=specific?'דירות שנבחרו ('+(ids.length+(primary.value?1:0))+') · '+[primary.value,...ids].filter(Boolean).join(', ')+' · שינוי בחירה':'בחירת מספר דירות';
 primary.options[0].textContent=ids.length?'דירות מסומנות בלבד':'כל הדירות';
 for(const row of list.children)row.style.display=row.firstChild.value===primary.value||!row.textContent.includes(search.value.trim())?'none':'flex';
}
primary.onchange=()=>{for(const b of list.querySelectorAll('input'))if(b.value===primary.value)b.checked=false;targets()};
search.oninput=list.onchange=()=>targets();
function reset(){editing=null;selectedAttachments=[];$('notice-form').reset();targets(true);noticeEditor.set();setKind(kind);publishState();renderAttachments()}
function edit(n){editing=n;setKind(n.kind);$('notice-apt').value=n.apt===null?'':String(n.apt);$('notice-audience').value=n.audience;targets(true);$('notice-expires').value=n.expires_on||'';$('notice-title').value=n.title;noticeEditor.set(n);$('notice-delivery').value=n.email_only?'email':n.portal_only?'portal_only':n.active?'portal':'draft';selectedAttachments=[...(n.attachments||[])];renderAttachments();publishState();$('notice-title').focus()}
function notificationText(n){if(!n)return '';return {accepted:'הועברו '+(n.recipients||0)+' מיילים לשליחה',failed:'שליחת המייל נכשלה. ניתן לנסות שוב בלי לשנות את ההודעה.',unknown:'מצב שליחת המייל אינו ודאי. בדקו את יומן השליחות לפני שליחה נוספת.',sending:'שליחת המייל בתהליך',pending:'המייל ממתין לשליחה',empty:'לא נמצאו כתובות מייל פעילות לקהל היעד',cancelled:'השליחה בוטלה בעקבות שינוי ההודעה',portal_only:'לא נשלח מייל.',not_published:'נשמר ללא פרסום וללא שליחת מייל',unchanged:'נשמר ללא שינוי וללא מייל נוסף'}[n.state]||''}
async function refresh(){const result=await api(showDeleted?'/api/admin/notices/deleted':'/api/admin/notices');const list=$('notice-list');list.replaceChildren();$('notice-trash').textContent=showDeleted?'חזרה להודעות הפעילות':'הודעות שנמחקו';if(!result.notices.length)text('p',showDeleted?'אין הודעות שנמחקו.':'עדיין לא נשמרו הודעות או הערות.',list);for(const n of result.notices){const card=document.createElement('article');card.className='notice';const role={all:'בעלים ושוכרים',owner:'בעלים בלבד',tenant:'שוכרים בלבד',residents:'דיירים שגרים בבניין בלבד'}[n.audience];text('small',(n.kind==='note'?'הערה':'הודעה')+' · '+(n.apt===null?'כל הדירות':'דירה '+n.apt)+' · '+role+' · '+(n.archived?'נמחקה':n.email_only?'מייל בלבד':n.expired?'פג תוקף — הוסרה מהפורטל':n.active?'מוצגת':'טיוטה'),card);if(n.expires_on)text('small','תפוגה: '+n.expires_on.split('-').reverse().join('.')+' · תחילת היום, שעון ישראל',card);text('h3',n.title,card);window.HaruvNoticeEditor.show(card,n);for(const attachment of n.attachments||[]){const open=text('button','📎 '+attachment.filename,card,'secondary');open.type='button';open.onclick=()=>openAttachment(attachment)}
if(n.archived){const restore=text('button','שחזור כטיוטה',card,'secondary');restore.type='button';restore.onclick=()=>act(restore,async()=>{await api('/api/admin/notices/restore',{id:n.id,version:n.version});status('ההודעה שוחזרה כטיוטה, ללא שליחת מייל.');await refresh()})}
else{if(n.portal_only){text('p','פורסם בפורטל בלבד',card,'notification-status')}else if(n.notification){text('p',notificationText(n.notification),card,'notification-status');if(['failed','pending'].includes(n.notification.state)){const retry=text('button','ניסיון נוסף לשליחת המייל',card,'secondary');retry.type='button';retry.onclick=()=>act(retry,async()=>{const r=await api('/api/admin/notifications/retry',{id:n.id,version:n.notification.version});status(notificationText(r.notification),r.notification.state==='failed');await refresh()})}}const b=text('button','עריכה',card,'secondary');b.type='button';b.onclick=()=>edit(n);const remove=text('button','מחיקה',card,'danger');remove.type='button';remove.onclick=()=>act(remove,async()=>{await api('/api/admin/notices/delete',{id:n.id,version:n.version});if(editing?.id===n.id)reset();status('ההודעה הוסרה מהדיירים. אפשר לשחזר דרך הודעות שנמחקו.');await refresh()})}list.appendChild(card)}}
async function act(button,operation){button.disabled=true;try{await operation()}catch(e){status(e.message,true)}finally{button.disabled=false}}
const deliveryLabel=document.createElement('label');deliveryLabel.htmlFor='notice-delivery';deliveryLabel.textContent='אופן פרסום ושליחה';
const deliverySelect=document.createElement('select');deliverySelect.id='notice-delivery';
for(const [value,label] of [['portal','פורטל + התראת מייל'],['portal_only','פורטל בלבד — ללא מייל'],['email','מייל בלבד — ללא פרסום בפורטל'],['draft','טיוטה — ללא פרסום וללא מייל']]){const option=text('option',label,deliverySelect);option.value=value}
const expiryLabel=document.createElement('label');expiryLabel.htmlFor='notice-expires';expiryLabel.textContent='תאריך תפוגה בפורטל (לא חובה)';
const expiryInput=document.createElement('input');expiryInput.type='date';expiryInput.id='notice-expires';expiryInput.min='2026-01-01';expiryInput.max='2100-12-31';
const expiryHint=document.createElement('small');expiryHint.textContent='ההודעה תוסר בתחילת התאריך שנבחר, לפי שעון ישראל. שדה ריק = ללא תפוגה. שינוי תאריך בלבד אינו שולח מייל נוסף.';
$('notice-body').after(expiryLabel,expiryInput,expiryHint);
const oldLabel=$('notice-active').closest('label');oldLabel.before(deliveryLabel,deliverySelect);oldLabel.hidden=true;
const legacyHint=oldLabel.nextElementSibling;if(legacyHint?.tagName==='SMALL')legacyHint.hidden=true;
deliverySelect.onchange=publishState;publishState();
$('kind-message').onclick=()=>{reset();setKind('message')};$('kind-note').onclick=()=>{reset();setKind('note')};$('notice-new').onclick=()=>reset();$('notice-refresh').onclick=()=>refresh().catch(e=>status(e.message,true));$('notice-trash').onclick=()=>{showDeleted=!showDeleted;refresh().catch(e=>status(e.message,true))};
$('notice-files').onchange=async e=>{const input=e.target;const files=[...input.files];if(selectedAttachments.length+files.length>5){status('אפשר לצרף עד 5 קבצים להודעה.',true);input.value='';return}input.disabled=true;$('notice-save').disabled=true;try{for(const file of files){if(file.size>5*1024*1024)throw new Error('גודל הקובץ המרבי הוא 5 MB');const data=await new Promise((resolve,reject)=>{const reader=new FileReader();reader.onload=()=>resolve(reader.result.split(',')[1]);reader.onerror=()=>reject(new Error('קריאת הקובץ נכשלה'));reader.readAsDataURL(file)});const attachment=await api('/api/admin/attachments/upload',{filename:file.name,data});selectedAttachments.push(attachment);renderAttachments()}status('הקבצים מוכנים. שמרו את ההודעה כדי לצרף אותם.')}catch(error){status(error.message,true)}finally{input.value='';input.disabled=false;$('notice-save').disabled=false}};
$('notice-form').onsubmit=async e=>{e.preventDefault();const message=noticeEditor.get();if(!message.body||message.body.length>3000){status('יש להזין תוכן להודעה, עד 3,000 תווים.',true);noticeEditor.focus();return}if(deliveryMode()==='email'&&selectedAttachments.length){status('במייל בלבד יש להסיר את הקבצים המצורפים לפני השליחה.',true);return}await act($('notice-save'),async()=>{
const ids=[primary.value,...picked()].filter(Boolean);
if(!ids.length){if(!confirm('ההודעה מיועדת לכל הדירות לפי קהל היעד שנבחר. להמשיך?'))return;ids.push('')}
if(ids.length>1&&!confirm('שמירת עותק נפרד לכל דירה שנבחרה: '+ids.join(', ')+' לתשומת לבך, כל בעלי הדירה והשוכרים בכל דירה שנבחרה כלולים. להמשיך?'))return;
const payload={kind,expires_on:$('notice-expires').value,delivery:deliveryMode(),title:$('notice-title').value,...message,active:$('notice-active').checked?1:0};
const files=selectedAttachments.map(a=>a.id),done=[],failed=[];
const original=editing;
let source;
$('notice-form').inert=true;
try{
 for(const apt of ids){
 const first=!done.length;
 const result=await api('/api/admin/notices',{...payload,id:first?original?.id:undefined,version:first?original?.version:undefined,apt,audience:apt?(first&&String(original?.apt)===apt?original.audience:'all'):aud.value,attachments:first?files:[],copyFrom:first||!files.length?undefined:source,copyIds:first?undefined:files});
 if(first)source=result.id;
 done.push(apt);
 if(['failed','unknown','empty'].includes(result.notification?.state))failed.push(apt||'כל הדירות');
 }
 status('נשמר בהצלחה עבור '+(ids[0]?'דירות '+done.join(', '):'קהל היעד שנבחר')+(failed.length?' · יש לבדוק משלוח מייל עבור '+failed.join(', '):''),!!failed.length);
 reset();showDeleted=false;await refresh()
}catch(err){status(err.message+' · נשמרו עד כה: '+(done.join(', ')||'אין')+' · יש לבדוק את הרשימה לפני ניסיון נוסף',true)}
finally{$('notice-form').inert=false}
})};
async function start(){try{const context=await api('/api/admin/context');const select=$('notice-apt');select.replaceChildren();const all=text('option','כל הדירות',select);all.value='';for(const a of context.apartments){const option=text('option','דירה '+a.apt+' · '+[...a.owners,...a.tenants].join(' / '),select);option.value=a.apt}const params=new URLSearchParams(location.search);if(['note','message'].includes(params.get('kind')))setKind(params.get('kind'));if(params.get('apt'))select.value=params.get('apt');targets(true);await refresh();$('admin-workspace').hidden=false}catch(e){status(e.message,true);throw e}}
window.startHaruvNoticeManagement=start;if(!window.haruvEmbeddedDashboard)start().catch(()=>{});
})();
