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
function resizeSignature(){
 const width=canvas.clientWidth,height=canvas.clientHeight;
 if(!width||!height)return;
 const scale=Math.min(2,1000/width,320/height);
 const w=Math.round(width*scale),h=Math.round(height*scale);
 if(w!==canvas.width||h!==canvas.height){
  const previous=document.createElement('canvas');
  if(signed){
   previous.width=canvas.width;previous.height=canvas.height;
   previous.getContext('2d').drawImage(canvas,0,0);
  }
  canvas.width=w;canvas.height=h;
  if(signed){
   const fit=Math.min(w/previous.width,h/previous.height);
   const inkWidth=previous.width*fit,inkHeight=previous.height*fit;
   context.drawImage(previous,(w-inkWidth)/2,(h-inkHeight)/2,inkWidth,inkHeight);
  }
 }
 context.strokeStyle='#17263b';context.lineWidth=2.5*scale;context.lineCap='round';context.lineJoin='round';
}
function position(event){
 const rect=canvas.getBoundingClientRect();
 const width=Math.max(1,canvas.clientWidth), height=Math.max(1,canvas.clientHeight);
 const x=Math.min(width,Math.max(0,event.clientX-rect.left-canvas.clientLeft));
 const y=Math.min(height,Math.max(0,event.clientY-rect.top-canvas.clientTop));
 return [x*canvas.width/width,y*canvas.height/height];
}
let agreementPage=1, agreementTotal=0, loadingPreview=false;
async function previewAgreement(page){
 if(loadingPreview)return;
 loadingPreview=true;
 $('previous-page').disabled=$('next-page').disabled=true;
 $('agreement-error').textContent='';
 try{
  const result=await call('document-preview',{...base,page});
  agreementPage=result.page;agreementTotal=result.total;
  const label='עמוד '+agreementPage+' מתוך '+agreementTotal;
  $('agreement-page').textContent=label;
  const image=$('agreement-image');
  image.src='data:image/jpeg;base64,'+result.image;
  image.alt=label+' בהסכם';
 }catch(error){$('agreement-error').textContent=error.message}
 finally{
  loadingPreview=false;
  $('previous-page').disabled=agreementPage<=1;
  $('next-page').disabled=agreementPage>=agreementTotal;
 }
}
$('agreement').onclick=()=>{
 const preview=$('agreement-preview');
 const opened=preview.hidden;
 preview.hidden=!opened;
 $('agreement').setAttribute('aria-expanded',String(opened));
 $('agreement').textContent=opened?'סגירת ההסכם':'צפייה בהסכם לחתימה';
 if(opened&&!agreementTotal)previewAgreement(1);
};
$('previous-page').onclick=()=>previewAgreement(agreementPage-1);
$('next-page').onclick=()=>previewAgreement(agreementPage+1);
$('zoom-agreement').onclick=event=>{
 const paper=$('agreement-image').parentElement;
 const enlarged=paper.classList.toggle('is-magnified');
 event.currentTarget.setAttribute('aria-pressed',String(enlarged));
 event.currentTarget.textContent=enlarged?'התאמה למסך':'הגדלה';
};
$('prepare-agreement').onclick=async()=>{
 const button=$('prepare-agreement');button.disabled=true;
 try{
  const pdf=await call('document',base,true);
  const link=$('agreement-download');
  link.href=URL.createObjectURL(pdf);
  link.hidden=false;button.hidden=true;link.focus();
 }catch(error){message(error.message,true)}
 finally{button.disabled=false}
};
canvas.onpointerdown=e=>{if(activePointer!==null||e.button!==0)return;e.preventDefault();resizeSignature();activePointer=e.pointerId;canvas.setPointerCapture(e.pointerId);context.beginPath();context.moveTo(...position(e))};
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
  $('title').textContent='חותם '+details.step+' מתוך '+details.total+' · '+details.role;
  $('details').textContent=details.name+' · דירה '+details.apt+' · חניה '+details.parking+' · מפלס '+details.level;
  installer=details.installer;
  $('installer-fields').hidden=!installer;
  for(const input of $('installer-fields').querySelectorAll('input'))input.required=installer;
  form.hidden=false;message('');
 }catch(e){message(e.message,true)}
})();

