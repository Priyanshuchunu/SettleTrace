// Dependency-free DOM contract smoke test (not a browser or visual rendering test).
const fs=require('fs'),vm=require('vm'),assert=require('assert'),cp=require('child_process');
const html=fs.readFileSync('index.html','utf8');
const snapshot=JSON.parse(cp.execFileSync('python',['-c',`
import tempfile,json
from pathlib import Path
from settle import Store
from intelligence import enrich,suggestions
with tempfile.TemporaryDirectory() as t:
 s=Store(Path(t)/'test.db')
 key,_=s.import_batch(Path('examples/orders_advanced.csv').read_text(),Path('examples/bank_advanced.csv').read_text())
 b=enrich(s.detail(key))
 print(json.dumps({'batch':b,'batches':s.batches(),'history':s.history(),'suggestions':suggestions(b,s.sources(key))}))
`],{encoding:'utf8'}));
class E {
  constructor(tag='div',txt=''){this.tagName=tag;this.children=[];this._text=txt;this.style={};this.dataset={};this.hidden=false;this.className='';this.disabled=false;this.nodeType=1;this.value='';this.selectedIndex=0;this.open=false;this.scrollHeight=100;this.classList={contains:x=>this.className.split(' ').includes(x),toggle:(x,on)=>{if(on)this.className+=' '+x;},remove:x=>{}};}
  get textContent(){return this._text+this.children.map(c=>c.textContent??String(c)).join('');}
  set textContent(t){this._text=String(t);this.children=[];}
  append(...nodes){this.children.push(...nodes);}
  replaceChildren(...nodes){this._text='';this.children=nodes;}
  setAttribute(k,v){this[k]=v;}
  removeAttribute(k){delete this[k];}
  querySelectorAll(){return [];}
  showModal(){this.open=true;}
  close(){this.open=false;}
  focus(){}
  remove(){}
  click(){this.onclick?.();}
  getContext(){return {clearRect(){},beginPath(){},arc(){},stroke(){},fillText(){}};}
}
const ids=new Map();
for(const m of html.matchAll(/<([\w-]+)\b[^>]*\bid="([^"]+)"/g)){assert(!ids.has(m[2]),'Duplicate ID: '+m[2]);ids.set(m[2],new E(m[1]));}
for(const m of fs.readFileSync('dashboard.js','utf8').matchAll(/\$\('([^']+)'\)/g)){assert(ids.has(m[1]),'JS required element missing: '+m[1]);}
const nav=Array.from(html.matchAll(/data-view="([^"]+)"/g),m=>{let e=new E('button');e.dataset.view=m[1];return e;});
const views=[...ids.entries()].filter(([k])=>k.startsWith('view-')).map(([k,v])=>{v.id=k;return v;});
let requested=[];
const doc={documentElement:new E('html'),body:new E('body'),getElementById:id=>{assert(ids.has(id),id);return ids.get(id);},createElement:t=>new E(t),createTextNode:t=>new E('text',t),querySelectorAll:q=>q==='.view'?views:q==='[data-view]'?nav:[]};
let data=snapshot;
const context=vm.createContext({document:doc,window:{scrollTo(){}},localStorage:{getItem(){return null;},setItem(){}},Option:function(text,value){const x=new E('option',text);x.value=value;return x;},getComputedStyle:()=>({getPropertyValue:()=> '#000'}),console,URLSearchParams,fetch:async(path,opt={})=>{
 requested.push([path,opt.body]);
 let value=path==='/api/session'?{user:{username:'admin',role:'admin'},demo:true}:path==='/api/batches'?data.batches:path==='/api/history'?data.history:path==='/api/users'?[{username:'admin',role:'admin'},{username:'reviewer',role:'reviewer'}]:path.endsWith('/suggestions')?data.suggestions:path.includes('/api/batches/')?data.batch:path==='/api/ask'?{answer:'Grounded answer'}:{saved:true};
 return {ok:true,json:async()=>value};
}});
vm.runInContext(fs.readFileSync('dashboard.js','utf8'),context);
(async()=>{
  // Wait for actual startup's async calls; verify real Store snapshot rendering.
  await new Promise(r=>setTimeout(r,40));
  assert(ids.get('metrics').textContent.includes('Gross discrepancy'));
  assert(ids.get('metrics').textContent.includes('₹'));
  assert(ids.get('metrics').textContent.includes('11 orders'));
  vm.runInContext("showView('reconciliation')",context);
  assert(ids.get('reconContainer').textContent.includes('INV-201'));
  vm.runInContext("filters.reconciliation.q='INV-205';renderTable('reconciliation')",context);
  assert(ids.get('reconContainer').textContent.includes('INV-205'));
  assert(!ids.get('reconContainer').textContent.includes('INV-201'));
  vm.runInContext("showView('cases');openCase(batch.items.find(i=>i.reference==='INV-203'))",context);
  assert(ids.get('caseDialog').open);assert(ids.get('caseEvidence').textContent.includes('PAY-204'));assert(ids.get('caseRisk').textContent.includes('Risk'));
  vm.runInContext("showView('matching')",context);
  await ids.get('findMatches').onclick();
  assert(ids.get('matches').textContent.includes('INV412'));
  vm.runInContext("showView('risk')",context);
  assert(ids.get('riskTable').textContent.includes('Risk')||ids.get('riskTable').textContent.includes('repeated settlement ID'));
  await vm.runInContext("ask('Which payments are missing?')",context);
  assert(ids.get('chat').textContent.includes('Grounded answer'));
  assert(requested.some(r=>r[0]==='/api/ask'));
  console.log('PASS: frontend DOM contracts, live-data snapshot rendering, filtering, evidence, matching, risk and assistant handlers (mock DOM/API; no visual rendering).');
})().catch(e=>{console.error(e);process.exitCode=1;});
