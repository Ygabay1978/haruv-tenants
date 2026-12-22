'use strict';
const $=id=>document.getElementById(id);
const roles={tenant:'השוכר',owner:'בעל הדירה',installer:'המתקין'};
const form=$('packet'),apt=$('apt');
let requestId=crypto.randomUUID().replaceAll('-',''), listing=0;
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
   [['name','שם מלא','text'],['email','דוא״ל','email'],['id','תעודת זהות (רשות)','text'],['phone','טלפון (רשות)','tel']];
  for(const [key,title,type] of fields){
   const label=put('label',title,fieldset);
   const input=put('input','',label);input.type=type;input.name=role+'_'+key;input.dir='auto';
   input.required=key==='name'||key==='email';input.maxLength={email:254,id:16,phone:30,name:90}[key];
   input.value=old.get(input.name)||'';
  }
 });
}
async function refresh(){
 const generation=++listing;
 $('packets').replaceChildren();
 if(!apt.value){$('empty').textContent='בחרו דירה כדי לראות את ההסכמים שלה.';return}
 $('empty').textContent='טוען הסכמים…';
 const result=await api('/api/admin/charging/packets?apt='+encodeURIComponent(apt.value));
 if(generation!==listing)return;
 $('empty').textContent=result.packets.length?'':'טרם נפתחו הסכמי טעינה לדירה הזאת.';
 for(const item of result.packets){
  const row=put('article','',$('packets'));row.className='item';
  const finished=item.state==='complete', expired=item.state==='expired';
  put('strong',finished?'הסכם חתום':expired?'הסבב פג':item.state==='cancelled'?'סבב בוטל':'ממתין לחותם '+(item.step+1),row);
  const list=put('ol','',row);
  item.signers.forEach((signer,i)=>put('li',signer.role+' · '+signer.name+' · '+signer.email+(i<item.step?' · נחתם':''),list));
  const actions=put('div','',row);actions.className='actions';
  if(finished){
   const a=put('a','הורדת ההסכם החתום',actions);a.href=item.download;a.className='button secondary';
  }
  if(!expired&&item.state!=='cancelled'&&Object.values(item.mail).some(v=>v!=='accepted')){
   const retry=put('button','ניסיון שליחה חוזר',actions);retry.type='button';retry.className='secondary';
   retry.onclick=()=>action(retry,'retry',item.id);
  }
  if(item.state==='open'){
   const cancel=put('button','ביטול הסבב',actions);cancel.type='button';cancel.className='secondary';
   cancel.onclick=()=>{if(confirm('לבטל את סבב החתימה? הקישור שנשלח יפסיק לעבוד.'))action(cancel,'cancel',item.id)};
  }
 }
}
async function action(button,kind,id){
 button.disabled=true;
 try{
  const result=await api('/api/admin/charging/'+kind,{id});
  notice(kind==='cancel'?'הסבב בוטל.':Object.values(result.mail).includes('failed')?'יש מייל שטרם נשלח.': 'הבקשה עודכנה.');
  await refresh();
 }catch(e){notice(e.message,true)}finally{button.disabled=false}
}
$('rented').onchange=updateRoles;
apt.onchange=()=>refresh().catch(e=>notice(e.message,true));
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
  if(initial)apt.value=initial;
  updateRoles();form.hidden=false;$('registry').hidden=false;await refresh();
 }catch(e){notice(e.message,true)}
})();
