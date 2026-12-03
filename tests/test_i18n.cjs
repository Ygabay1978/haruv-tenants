const vm=require('node:vm'),fs=require('node:fs'),assert=require('node:assert/strict');
let onReady;
const document={readyState:'loading',title:'בניין חרוב · הדירה שלי',documentElement:{dataset:{}},body:null,querySelectorAll:()=>[],addEventListener:(event,fn)=>{onReady=fn}};
const context={document,location:{search:''},localStorage:{getItem:()=>null,setItem(){}},URLSearchParams,MutationObserver:class{observe(){}disconnect(){}},NodeFilter:{SHOW_TEXT:4},CustomEvent:class{},queueMicrotask,window:{addEventListener(){},dispatchEvent(){}}};context.window.parent=context.window;
vm.createContext(context);vm.runInContext(fs.readFileSync(__dirname+'/../static/i18n-catalog.js','utf8'),context);vm.runInContext(fs.readFileSync(__dirname+'/../static/i18n.js','utf8'),context);onReady();
const i18n=context.window.HaruvI18n,catalog=context.window.HARUV_TRANSLATIONS;
for(const [lang,index] of [['en',0],['ar',1],['ru',2]]){i18n.setLanguage(lang);assert.equal(document.documentElement.dir,lang==='ar'?'rtl':'ltr');for(const [key,values] of Object.entries(catalog)){if(!/\{\d+\}/.test(key))assert.equal(i18n.t(key),values[index],key)}assert.equal(i18n.t('052-1234567'),'052-1234567');assert.equal(i18n.t('₪1,260.00'),'₪1,260.00');assert.ok(i18n.t('דירה 50').includes('50'));assert.ok(!/[א-ת]/.test(i18n.t('ממוצע חודשי לפי 8 חודשי טעינה עם נתוני צריכה וחיוב.')));}
i18n.setLanguage('he');assert.equal(i18n.t('דירה 50'),'דירה 50');i18n.setLanguage('not-a-language');assert.equal(i18n.language,'he');
console.log('Passed catalog, directions, templates, numbers and language validation in all four languages.');
