'use strict';
document.getElementById('translation-form').addEventListener('submit',async event=>{
 event.preventDefault();const status=document.getElementById('translation-status'),button=event.target.querySelector('button');button.disabled=true;
 try{const data=JSON.parse(document.getElementById('translation-json').value);if(!Array.isArray(data.translations))throw Error('נדרשת רשימת תרגומים');const response=await fetch('/api/admin/translations',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data),cache:'no-store'});const result=await response.json();if(!response.ok)throw Error(result.error||'השמירה נכשלה');status.textContent='נשמרו '+result.saved+' תרגומים. לא נשלחו הודעות או מיילים.';}catch(error){status.textContent=error.message;}finally{button.disabled=false;}
});
