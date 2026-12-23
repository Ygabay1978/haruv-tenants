'use strict';
const $=id=>document.getElementById(id);
const [id,proof]=location.hash.slice(1).split('.');
const base={id,proof};
const form=$('signing'),canvas=$('signature'),context=canvas.getContext('2d');
let signed=false,activePointer=null, installer=false;
function message(text,error=false){
 $('status').textContent=text;
 $('status').classList.toggle('error',error);
}
async function call(action,body,binary=false){
 const response=await fetch('/api/charging/'+action,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
 if(!response.ok){const error=await response.json();throw new Error(error.error||'לא ניתן לבצע את הפעולה')}
 return binary?response.blob():response.json();
}
context.strokeStyle='#17263b';context.lineWidth=4;context.lineCap='round';context.lineJoin='round';
function position(e){const r=canvas.getBoundingClientRect();return [(e.clientX-r.left)*canvas.width/r.width,(e.clientY-r.top)*canvas.height/r.height]}
canvas.onpointerdown=e=>{if(activePointer!==null||e.button!==0)return;e.preventDefault();activePointer=e.pointerId;canvas.setPointerCapture(e.pointerId);context.beginPath();context.moveTo(...position(e))};
canvas.onpointermove=e=>{if(activePointer!==e.pointerId)return;context.lineTo(...position(e));context.stroke();signed=true};
for(const kind of ['pointerup','pointercancel','lostpointercapture'])canvas.addEventListener(kind,e=>{if(e.pointerId===activePointer)activePointer=null});
$('clear').onclick=()=>{context.clearRect(0,0,canvas.width,canvas.height);signed=false};
form.onsubmit=async e=>{
 e.preventDefault();
 if(!signed){message('יש לצייר חתימה לפני האישור.',true);return}
 $('submit').disabled=true;
 try{
  const install=installer?Object.fromEntries(new FormData(form)):{};
  const result=await call('submit',{...base,consent:$('consent').checked,ink:canvas.toDataURL('image/png').split(',')[1],installer:install});
  form.hidden=true;
  message(result.mailFailed?'החתימה נשמרה. הוועד יטפל בשליחה החוזרת של המייל.':result.complete?'החתימה נשמרה וההסכם הושלם. העותק החתום נשלח לכל החותמים.':'החתימה נשמרה. הבקשה עוברת לחותם הבא.');
 }catch(e){message(e.message,true)}finally{$('submit').disabled=false}
};
(async()=>{
 try{
  if(!/^[a-f0-9]{32}$/.test(id||'')||!/^[a-f0-9]{64}$/.test(proof||''))throw new Error('יש לפתוח את הקישור האישי שנשלח בדוא״ל');
  const details=await call('info',base);
  if(details.state==='cancelled'){
   message('ועד הבית הפסיק את סבב החתימות. אין צורך בפעולה נוספת.');
   return;
  }
  if(!details.canSign){
   const when=details.signedAt?' בתאריך '+details.signedAt:'';
   message('החתימה שלך נשמרה'+when+(details.state==='complete'?'. סבב החתימות הושלם.':'. הסבב ממתין כעת לחתימת '+details.waitingFor+'.'));
   return;
  }
  const pdf=await call('document',base,true);
  $('agreement').href=URL.createObjectURL(pdf);
  $('title').textContent='חותם '+details.step+' מתוך '+details.total+' · '+details.role;
  $('details').textContent=details.name+' · דירה '+details.apt+' · חניה '+details.parking+' · מפלס '+details.level;
  installer=details.installer;
  $('installer-fields').hidden=!installer;
  for(const input of $('installer-fields').querySelectorAll('input'))input.required=installer;
  form.hidden=false;message('');
 }catch(e){message(e.message,true)}
})();
