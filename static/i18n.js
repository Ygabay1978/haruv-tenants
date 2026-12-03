/* Haruv presentation translations. No translation service or resident data transmission. */
(() => {
 'use strict';
 const LANGS={he:{name:'עברית',dir:'rtl',locale:'he-IL'},en:{name:'English',dir:'ltr',locale:'en-IL'},ar:{name:'العربية',dir:'rtl',locale:'ar-IL-u-nu-latn'},ru:{name:'Русский',dir:'ltr',locale:'ru-IL'}};
 const KEY='haruv.portal.language';
 let saved;try{saved=localStorage.getItem(KEY)}catch{}
 const requested=document.documentElement.dataset.portalLanguage||new URLSearchParams(location.search).get('lang')||saved;
 let language=Object.hasOwn(LANGS,requested)?requested:'he';
 const index=()=>['en','ar','ru'].indexOf(language);
 const normalize=s=>String(s).replace(/\u00a0/g,' ').replace(/[\u200e\u200f]/g,'').replace(/\\"/g,'״').replace(/["״]/g,'״').replace(/[ \t]+/g,' ').trim();
 let dictionary={},templates=[],observer,scheduled=false;
 const originals=new WeakMap(),attributes=new WeakMap();
 const protectedSelector='script,style,textarea,input,[contenteditable=true],[data-no-translate],.person-name,.person-contact,.access-names:not(.access-unavailable),.picker-owner-names,.picker-tenant-names:not(.picker-no-tenants),.service-card h3,.service-phone,.haruv-file-name,.receipt-number,.help-contact strong,.help-contact a,.permission-names';
 const escape=s=>s.replace(/[.*+?^${}()|[\]\\]/g,'\\$&');
 function prepare(){
  const raw=window.HARUV_TRANSLATIONS||{};
  dictionary=Object.fromEntries(Object.entries(raw).map(([k,v])=>[normalize(k),v]));
  templates=Object.entries(dictionary).filter(([k])=>/\{\d+\}/.test(k)).map(([source,values])=>{
   const keys=[];let last=0,pattern='^';
   for(const m of source.matchAll(/\{(\d+)\}/g)){pattern+=escape(source.slice(last,m.index))+'(.+?)';keys.push(Number(m[1]));last=m.index+m[0].length;}
   return {regex:new RegExp(pattern+escape(source.slice(last))+'$'),keys,values};
  });
 }
 function t(value,depth=0){
  if(language==='he'||typeof value!=='string'||depth>5)return value;
  const key=normalize(value),i=index();
  if(!/[א-ת]/.test(key))return value;
  if(dictionary[key])return dictionary[key][i];
  for(const p of templates){const m=key.match(p.regex);if(m){let out=p.values[i];p.keys.forEach((n,j)=>out=out.replaceAll('{'+n+'}',t(m[j+1],depth+1)));return out;}}
  // Compose known labels without translating proper names or arbitrary free text.
  if(key.includes(' · '))return key.split(' · ').map(p=>t(p,depth+1)).join(' · ');
  if(key.includes('\n'))return key.split('\n').map(p=>t(p,depth+1)).join('\n');
  const colon=key.indexOf(': ');
  if(colon>0&&dictionary[key.slice(0,colon)])return t(key.slice(0,colon),depth+1)+': '+t(key.slice(colon+2),depth+1);
  const range=key.split(/[–]/);
  if(range.length===2&&range.every(p=>dictionary[p.trim()]))return range.map(p=>t(p.trim(),depth+1)).join(' – ');
  const monthYear=key.match(/^([^\d]+) (\d{4})$/);
  if(monthYear&&dictionary[monthYear[1]])return t(monthYear[1],depth+1)+' '+monthYear[2];
  return value;
 }
 function setNode(node){
  const parent=node.parentElement;if(!parent||parent.closest(protectedSelector))return;
  let record=originals.get(node);
  if(!record||node.nodeValue!==record.rendered)record={source:node.nodeValue};
  const translated=language==='he'?record.source:t(record.source);
  const next=translated===record.source?record.source:record.source.match(/^\s*/)[0]+translated+record.source.match(/\s*$/)[0];
  record.rendered=next;originals.set(node,record);if(node.nodeValue!==next)node.nodeValue=next;
 }
 function apply(root=document.body){
  if(!root)return;
  observer?.disconnect();
  const walker=document.createTreeWalker(root,NodeFilter.SHOW_TEXT);let node;
  while(node=walker.nextNode())setNode(node);
  for(const el of root.querySelectorAll('[aria-label],[title],[placeholder],[alt]')){
   if(el.closest('[data-no-translate]'))continue;
   let records=attributes.get(el)||{};
   for(const attr of ['aria-label','title','placeholder','alt']){
    if(!el.hasAttribute(attr))continue;
    const value=el.getAttribute(attr);let r=records[attr];if(!r||r.rendered!==value)r={source:value};
    r.rendered=language==='he'?r.source:t(r.source);records[attr]=r;if(value!==r.rendered)el.setAttribute(attr,r.rendered);
   }attributes.set(el,records);
  }
  for(const sidebar of root.querySelectorAll('.portal-sidebar'))sidebar.dataset.sidebarLabel=t('חרוב.')+'\n'+t('הבית שלכם, במקום אחד');
  for(const select of document.querySelectorAll('[data-language-select]')){select.value=language;select.setAttribute('aria-label',{he:'בחירת שפה',en:'Choose language',ar:'اختيار اللغة',ru:'Выбрать язык'}[language]);}
  for(const label of document.querySelectorAll('[data-language-label]'))label.textContent={he:'שפה',en:'Language',ar:'اللغة',ru:'Язык'}[language];
  document.title=t(document.querySelector('meta[name=haruv-original-title]')?.content||originalTitle);
  observer?.observe(document.body,{subtree:true,childList:true,characterData:true,attributes:true,attributeFilter:['aria-label','title','placeholder','alt']});
 }
 const originalTitle=document.title;
 function syncFrames(){for(const frame of document.querySelectorAll('iframe'))frame.contentWindow?.postMessage({type:'haruv-language',language},'*');}
 function setLanguage(lang,{persist=true,notify=true}={}){
  if(!Object.hasOwn(LANGS,lang))return;
  const changed=language!==lang;language=lang;
  document.documentElement.lang=lang;document.documentElement.dir=LANGS[lang].dir;
  if(persist){try{localStorage.setItem(KEY,lang)}catch{}}
  apply();syncFrames();
  if(changed&&notify)window.dispatchEvent(new CustomEvent('haruv:languagechange',{detail:{language:lang}}));
 }
 window.HaruvI18n={t,apply,setLanguage,addTranslations(entries){if(!entries||typeof entries!=='object')return;for(const [source,values] of Object.entries(entries)){if(Array.isArray(values)&&values.length===3&&values.every(v=>typeof v==='string'))dictionary[normalize(source)]=values;}},clearPrivateTranslations(){prepare();},get language(){return language},get locale(){return LANGS[language].locale},languages:LANGS};
 document.documentElement.lang=language;document.documentElement.dir=LANGS[language].dir;
 window.addEventListener('message',event=>{if(event.source===window.parent&&window.parent!==window&&event.data?.type==='haruv-language')setLanguage(event.data.language,{persist:false});});
 window.addEventListener('storage',event=>{if(event.key===KEY&&event.newValue)setLanguage(event.newValue,{persist:false});});
 function start(){
  prepare();
  for(const host of document.querySelectorAll('[data-language-picker]')){
   const label=document.createElement('label');label.className='language-picker';
   const caption=document.createElement('span');caption.dataset.languageLabel='';label.appendChild(caption);
   const select=document.createElement('select');select.dataset.languageSelect='';select.dir='auto';
   for(const [code,meta] of Object.entries(LANGS)){const option=document.createElement('option');option.value=code;option.lang=code;option.textContent=meta.name;select.appendChild(option);}
   select.addEventListener('change',()=>setLanguage(select.value));label.appendChild(select);host.appendChild(label);
  }
  observer=new MutationObserver(()=>{if(!scheduled){scheduled=true;queueMicrotask(()=>{scheduled=false;apply();});}});
  setLanguage(language,{persist:false,notify:false});
  for(const frame of document.querySelectorAll('iframe'))frame.addEventListener('load',syncFrames);
 }
 if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',start,{once:true});else start();
})();
