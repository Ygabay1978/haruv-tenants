'use strict';
const $=id=>document.getElementById(id);
const roles={tenant:'השוכר',owner:'בעל הדירה',installer:'המתקין'};
const form=$('packet'),apt=$('apt');
let requestId=crypto.randomUUID().replaceAll('-',''), listing=0, showAll=true, rendered='';
let contacts={}, installer={}, draft={}, selected={}, profileRequest=0;
const personFields=['name','email','id','phone'];
const settingsForm=$('installer-default-form');
function notice(text,error=false){
 $('status').textContent=text;
 $('status').classList.toggle('error',error);
}
async function api(path,body){
 const r=await fetch(path,body?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}:{cache:'no-store'});
 const data=await r.json();
 if(!r.ok)throw new Error(data.error||'לא ניתן לבצע את הפעולה');
 return data;
}
function put(tag,text,target){
 const n=document.createElement(tag);n.textContent=text;target.append(n);return n;
}
function saveDraft(){
 for(const input of $('signers').querySelectorAll('input'))draft[input.name]=input.value;
}
function updateRoles(){
 const box=$('signers');
 box.replaceChildren();
 const order=$('rented').value==='yes'?['tenant','owner','installer']:['owner','installer'];
 order.forEach((role,i)=>{
  const fieldset=put('fieldset','',box);
  put('legend','חותם '+(i+1)+' · '+roles[role],fieldset);
  const choices=contacts[role]||[];
  if(choices.length>1){
   const label=put('label','בחירת איש קשר מהכרטסת',fieldset);
   const select=put('select','',label);
   choices.forEach((person,index)=>{put('option',person.name,select).value=String(index)});
   select.value=String(selected[role]??0);
   select.onchange=()=>{
    saveDraft();
    selected[role]=Number(select.value);
    for(const key of personFields)delete draft[role+'_'+key];
    $('verified').checked=false;
    updateRoles();
   };
  }
  const person=role==='installer'?installer:choices[selected[role]??0]||{};
  const fields=role==='installer'?[['name','שם מלא','text'],['email','דוא״ל','email']]:
   [['name','שם מלא','text'],['email','דוא״ל','email'],['id','תעודת זהות','text'],['phone','טלפון','tel']];
  for(const [key,title,type] of fields){
   const label=put('label',title,fieldset);
   const input=put('input','',label);input.type=type;input.name=role+'_'+key;input.dir='auto';
   input.required=true;input.maxLength={email:254,id:16,phone:30,name:90}[key];
   input.value=draft[input.name]??person[key]??'';
  }
 });
}
async function loadContacts(){
 const generation=++profileRequest, number=apt.value;
 contacts={};selected={};draft={};
 form.elements.parking.value='';form.elements.level.value='';
 $('rented').value='no';
 $('verified').checked=false;
 $('send').disabled=true;
 $('signers').replaceChildren();
 try{
  const result=await api('/api/admin/charging/defaults'+(number?'?apt='+encodeURIComponent(number):''));
  if(generation!==profileRequest)return;
  contacts=result;installer=result.installer;
  settingsForm.elements.email.value=installer.email;
  $('rented').value=contacts.tenant?.length?'yes':'no';
  for(const role of ['owner','tenant']){
   const index=(contacts[role]||[]).findIndex(person=>person.email);
   selected[role]=index<0?0:index;
  }
 }finally{
  if(generation===profileRequest){updateRoles();$('send').disabled=!number}
 }
}
settingsForm.onsubmit=async event=>{
 event.preventDefault();
 const button=settingsForm.querySelector('button');
 button.disabled=true;
 try{
  const result=await api('/api/admin/charging/installer-default',{email:settingsForm.elements.email.value});
  saveDraft();
  installer=result.installer;
  delete draft.installer_name;delete draft.installer_email;
  settingsForm.elements.email.value=installer.email;
  $('verified').checked=false;
  updateRoles();
  $('installer-status').textContent='ברירת המחדל נשמרה.';
 }catch(error){$('installer-status').textContent=error.message}
 finally{button.disabled=false}
};
async function refresh(quiet=false){
 const generation=++listing;
 const pick=showAll?'':apt.value;
 if(!quiet)$('empty').textContent='טוען מצב חתימות…';
 const result=await api('/api/admin/charging/packets'+(pick?'?apt='+encodeURIComponent(pick):''));
 if(generation!==listing)return;
 $('empty').textContent=(pick?'דירה '+pick:'כל הדירות')+
  (result.packets.length?' · '+result.packets.length+' סבבים':' · לא נמצאו סבבי חתימה');
 const fingerprint=JSON.stringify(result.packets);
 if(fingerprint===rendered)return;
 rendered=fingerprint;
 $('packets').replaceChildren();
 for(const item of result.packets){
  const row=put('article','',$('packets'));row.className='item';
  const finished=item.state==='complete', cancelled=item.state==='cancelled', current=item.signers[item.step];
  const activeMail=item.mail['invite:'+item.step];
  const title=finished?'הסכם חתום':cancelled?'הסבב הופסק':
   activeMail==='failed'?'המייל לחותם הבא לא נשלח':
   activeMail==='accepted'?'ממתין לחתימת '+(current?.role||'החותם הבא'):'ממתין לשליחת הבקשה לחותם הבא';
  put('strong','דירה '+item.apt+' · '+title,row);
  const list=put('ol','',row);
  item.signers.forEach((signer,i)=>{
   let state=signer.signedAt?'חתם ב־'+signer.signedAt:
    i<item.step?'חתם, מועד לא זמין':
    cancelled?'הסבב הופסק':
    i>item.step?'טרם הגיע תורו':
    activeMail==='failed'?'שגיאת שליחה':
    activeMail==='accepted'?'ממתין לחתימה':'ממתין לשליחת המייל';
   put('li',signer.role+' · '+signer.name+' · '+state,list);
  });
  const pending=Object.entries(item.mail).some(([key,state])=>state!=='accepted'&&(finished?key.startsWith('final:'):key==='invite:'+item.step));
  if(finished)put('p',pending?'ההסכם חתום. שליחת עותקים עדיין לא הושלמה.':'נשלחו עותקים לחותמים.',row);
  const actions=put('div','',row);actions.className='actions';
  if(finished){
   const a=put('a','הורדת ההסכם החתום',actions);a.href=item.download;a.className='button secondary';
  }
  if(finished&&pending){
   const retry=put('button','ניסיון שליחה חוזר',actions);retry.type='button';retry.className='secondary';
   retry.onclick=()=>action(retry,'retry',item.id);
  }
  const remove=put('button','מחיקת סבב',actions);remove.type='button';remove.className='secondary';
  remove.onclick=()=>{
   if(confirm('להסיר את סבב החתימות של דירה '+item.apt+' מהמעקב? קישורי הסבב ייסגרו.'))action(remove,'delete',item.id);
  };
  if(item.state==='open'){
   const recipient=put('p','הבקשה מיועדת לכתובת ',row);recipient.className='muted';
   put('bdi',current.email,recipient);
   const resend=put('button','שליחה חוזרת לחותם הנוכחי',actions);resend.type='button';resend.className='secondary';
   resend.onclick=()=>{
    if(confirm('לשלוח שוב לדירה '+item.apt+' לכתובת '+current.email+'?'))
     action(resend,'resend',item.id,{step:item.step,email:current.email});
   };
   const cancel=put('button','הפסקת הסבב',actions);cancel.type='button';cancel.className='secondary';
   cancel.onclick=()=>{if(confirm('להפסיק את הסבב? לא ניתן יהיה לחתום אחרי ההפסקה.'))action(cancel,'cancel',item.id)};
  }
 }
}
async function action(button,kind,id,fields={}){
 button.disabled=true;
 try{
  const result=await api('/api/admin/charging/'+kind,{id,...fields});
  if(kind==='resend'){
   const accepted=result.mail['invite:'+fields.step]==='accepted';
   notice(accepted?'הבקשה נשלחה שוב והתקבלה אצל ספק הדוא״ל.':'השליחה החוזרת נכשלה.',!accepted);
   await refresh();
   return;
  }
  notice(kind==='delete'?'הסבב הוסר מהמעקב.':kind==='cancel'?'הסבב בוטל.':Object.values(result.mail).includes('failed')?'יש מייל שטרם נשלח.': 'הבקשה עודכנה.');
  await refresh();
 }catch(e){notice(e.message,true)}finally{button.disabled=false}
}
$('rented').onchange=()=>{saveDraft();$('verified').checked=false;updateRoles()};
apt.onchange=()=>{
 showAll=!apt.value;
 Promise.all([loadContacts(),refresh()]).catch(error=>notice(error.message,true));
};
$('all-packets').onclick=()=>{showAll=true;refresh().catch(e=>notice(e.message,true))};
$('refresh-packets').onclick=()=>refresh().catch(e=>notice(e.message,true));
form.onsubmit=async e=>{
 e.preventDefault();
 const data=new FormData(form),rented=data.get('rented')==='yes';
 const body={apt:Number(data.get('apt')),parking:data.get('parking'),level:data.get('level'),rented,request_id:requestId,verified_recipient:$('verified').checked};
 for(const role of (rented?['tenant','owner','installer']:['owner','installer'])){
  body[role]=Object.fromEntries(['name','email','id','phone'].map(key=>[key,data.get(role+'_'+key)||'']));
 }
 const first=rented?body.tenant:body.owner;
 if(!confirm('לשלוח בקשת חתימה ראשונה לדירה '+body.apt+' לכתובת '+first.email+'?'))return;
 $('send').disabled=true;
 try{
  const result=await api('/api/admin/charging/start',body);
  notice(result.mail['invite:0']==='accepted'?'בקשת החתימה הראשונה נשלחה לספק הדוא״ל.':'הסבב נשמר. יש לנסות לשלוח את המייל שוב מכרטסת הדירה.',result.mail['invite:0']!=='accepted');
  requestId=crypto.randomUUID().replaceAll('-','');
  $('verified').checked=false;
  await refresh();
 }catch(e){notice(e.message,true)}finally{$('send').disabled=false}
};
(async()=>{
 try{
  const data=await api('/api/admin/context');
  for(const row of data.apartments){const option=put('option','דירה '+row.apt,apt);option.value=row.apt}
  const initial=new URLSearchParams(location.search).get('apt');
  if(initial){apt.value=initial;showAll=!apt.value}
  form.hidden=false;$('registry').hidden=false;$('installer-settings').hidden=false;
  await Promise.all([loadContacts(),refresh()]);
  setInterval(()=>{if(!document.hidden)refresh(true).catch(()=>{})},30000);
 }catch(e){notice(e.message,true)}
})();
