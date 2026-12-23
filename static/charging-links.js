'use strict';
(()=>{
 const link=document.getElementById('charging-committee-link');
 const pane=document.getElementById('regulations-pane');
 const picker=document.getElementById('viewer-apt');
 if(!link||!pane)return;
 let card, ledger;
 const role=document.getElementById('viewer-role');
 async function checkAccess(){
  try{
   const response=await fetch('/api/admin/charging/access',{cache:'no-store'});
   link.hidden=!response.ok;
   if(card){if(!response.ok){card.hidden=true;ledger.hidden=true;ledger.style.display='none'}return}
   if(!response.ok||!picker)return;
   card=document.createElement('a');
   card.textContent='הסכמי טעינה בכרטסת הדירה';
   card.target='_blank';
   card.rel='noopener';
   card.className='admin-back';
   ledger=document.createElement('a');
   ledger.textContent='הורדת כרטסת תשלומים';
   ledger.className='admin-back';
   ledger.style.cssText='align-items:center;min-height:44px;margin:6px 8px;padding:10px 14px;border-radius:8px;background:#224d78;color:white;font-weight:700;text-decoration:none';
   ledger.hidden=true;
   ledger.style.display='none';
   function update(){
    card.hidden=!/^\d+$/.test(picker.value);
    if(!card.hidden)card.href='/charging/admin?apt='+encodeURIComponent(picker.value);
    ledger.hidden=card.hidden||role?.value!=='committee';
    ledger.style.display=ledger.hidden?'none':'inline-flex';
    if(!ledger.hidden)ledger.href='/api/admin/payment-ledger?apt='+encodeURIComponent(picker.value);
   }
   const form=document.getElementById('viewer-form');
   if(form)form.after(ledger,card);
   role?.addEventListener('change',update);
   picker.addEventListener('change',update);
   new MutationObserver(update).observe(picker,{childList:true});
   update();
  }catch{link.hidden=true}
 }
 new MutationObserver(()=>{if(!pane.hidden)checkAccess()}).observe(pane,{attributes:true,attributeFilter:['hidden']});
 document.getElementById('viewer-apt-picker')?.addEventListener('click',checkAccess,{once:true});
 const viewer=document.getElementById('viewer-controls');
 if(viewer){
  new MutationObserver(()=>{if(!viewer.hidden)checkAccess()}).observe(viewer,{attributes:true,attributeFilter:['hidden']});
 }
 if(!pane.hidden||viewer&&!viewer.hidden)checkAccess();
})();

// Payment cards use a consistent visual order in the RTL portal.
(() => {
  const apartment = document.getElementById('apartment-pane');
  if (!apartment) return;
  const totals = '.metric-monthly strong, .metric-paid strong, .metric-due strong, .metric-ev strong';
  function formatTotals() {
    for (const amount of apartment.querySelectorAll(totals)) {
      const current = amount.textContent;
      if (!current.includes('₪')) continue;
      const number = current.replace(/[₪\p{Bidi_Control}]/gu, '').trim();
      const formatted = '₪\u00a0' + number;
      if (current !== formatted) amount.textContent = formatted;
      amount.dir = 'ltr';
    }
  }
  new MutationObserver(formatTotals).observe(apartment, { childList: true, subtree: true, characterData: true });
  formatTotals();
})();

