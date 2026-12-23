'use strict';
const $=id=>document.getElementById(id);
const roles={tenant:'השוכר',owner:'בעל הדירה',installer:'המתקין'};
const form=$('packet'),apt=$('apt');
let requestId=crypto.randomUUID().replaceAll('-',''), listing=0, showAll=true, rendered='';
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
function updateRoles(){
 const box=$('signers');
 const old=new FormData(form);
 box.replaceChildren();
 const order=$('rented').value==='yes'?['tenant','owner','installer']:['owner','installer'];
 order.forEach((role,i)=>{
  const fieldset=put('fieldset','',box);
  put('legend','חותם '+(i+1)+' · '+roles[role],fieldset);
  const fields=role==='installer'?[['name','שם מלא','text'],['email','דוא״ל','email']]:
   [['name','שם מלא','text'],['email','דוא״ל','email'],['id','תעודת זהות','text'],['phone','טלפון','tel']];
  for(const [key,title,type] of fields){
   const label=put('label',title,fieldset);
   const input=put('input','',label);input.type=type;input.name=role+'_'+key;input.dir='auto';
   input.required=true;input.maxLength={email:254,id:16,phone:30,name:90}[key];
   input.value=old.get(input.name)||'';
  }
 });
}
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
  if(!cancelled&&pending){
   const retry=put('button','ניסיון שליחה חוזר',actions);retry.type='button';retry.className='secondary';
   retry.onclick=()=>action(retry,'retry',item.id);
  }
  const remove=put('button','מחיקת סבב',actions);remove.type='button';remove.className='secondary';
  remove.onclick=()=>{
   if(confirm('להסיר את סבב החתימות של דירה '+item.apt+' מהמעקב? קישורי הסבב ייסגרו.'))action(remove,'delete',item.id);
  };
  if(item.state==='open'){
   const cancel=put('button','הפסקת הסבב',actions);cancel.type='button';cancel.className='secondary';
   cancel.onclick=()=>{if(confirm('להפסיק את הסבב? לא ניתן יהיה לחתום אחרי ההפסקה.'))action(cancel,'cancel',item.id)};
  }
 }
}
async function action(button,kind,id){
 button.disabled=true;
 try{
  const result=await api('/api/admin/charging/'+kind,{id});
  notice(kind==='delete'?'הסבב הוסר מהמעקב.':kind==='cancel'?'הסבב בוטל.':Object.values(result.mail).includes('failed')?'יש מייל שטרם נשלח.': 'הבקשה עודכנה.');
  await refresh();
 }catch(e){notice(e.message,true)}finally{button.disabled=false}
}
$('rented').onchange=updateRoles;
apt.onchange=()=>{showAll=!apt.value;refresh().catch(e=>notice(e.message,true))};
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
  updateRoles();form.hidden=false;$('registry').hidden=false;await refresh();
  setInterval(()=>{if(!document.hidden)refresh(true).catch(()=>{})},30000);
 }catch(e){notice(e.message,true)}
})();
