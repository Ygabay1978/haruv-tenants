const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
class Element{constructor(){this.textContent='';this.style={setProperty(){}};this.dataset={};}getAttribute(){return '/family-image'}addEventListener(){}replaceChildren(...nodes){this.textContent=nodes.map(n=>typeof n==='string'?n:n.textContent).join('');}}
const nodes={};const context={Intl,Date,Set,Object,Array,document:{getElementById:id=>nodes[id]||=(new Element()),createElement:()=>new Element()},window:{HARUV_TRANSLATIONS:{},HaruvI18n:{language:'he',locale:'he-IL',t:s=>s},addEventListener(){}}};vm.createContext(context);let source=fs.readFileSync(__dirname+'/../static/app.js','utf8');source=source.slice(0,source.indexOf('\nconst $='));vm.runInContext(source,context);
const design=context.window.HaruvDesign,greeting=()=>nodes['resident-greeting'].textContent;
design.setResident([{data:{residentGreetingName:{name:'גבאי יניב',isFirstName:false}}}]);assert.ok(greeting().endsWith('יניב'));
const apartment={data:{owners:['בני כהן'],tenants:['שרית שקד','ליאור שקד']}};
design.setResident([apartment],{role:'tenant'});assert.ok(greeting().endsWith('שרית וליאור'));assert.ok(!greeting().includes('יניב'));
design.setResident([apartment],{role:'owner'});assert.ok(greeting().endsWith('בני'));assert.ok(!greeting().includes('שרית'));
design.setResident([{data:{owners:['אורי כהן'],tenants:['מני בכר']}}]);assert.ok(!greeting().includes('אורי'));assert.ok(!greeting().includes('בני'));
for(const [language,locale,ori,yaniv] of [['en','en-IL','Ori Cohen','Yaniv Gabay'],['ar','ar-IL','أوري كوهين','يانيف غاباي'],['ru','ru-IL','Ори Коэн','Янив Габай']]){context.window.HaruvI18n.language=language;context.window.HaruvI18n.locale=locale;assert.equal(design.localizedName('אורי כהן'),ori);assert.equal(design.localizedName('יניב גבאי'),yaniv);design.setResident([{data:{residentGreetingName:{name:'יניב',isFirstName:true}}}]);assert.ok(!/[א-ת]/.test(greeting()));}
design.clear();assert.ok(!greeting().includes('Янив'));console.log('Passed authenticated identity, owner and tenant previews, plural names, no stale identity, logout and support names in three languages.');
